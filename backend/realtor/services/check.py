"""Check pipeline: fetch, upsert, track, route, score and notify."""

import logging
import math
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from realtor.db.models import CommuteCache, ListingRow, Search, SearchListing
from realtor.domain.criteria import Commute, Criteria, TravelMode
from realtor.domain.payment import estimate_payment
from realtor.domain.schedule import quick_window_hours
from realtor.domain.scoring import passes_known_dealbreakers, score_listing
from realtor.domain.statuses import Status, apply_price
from realtor.notify.base import Notifier, Summary
from realtor.notify.summary import build_summary
from realtor.routing.base import GeoPoint, RoutingError, RoutingProvider
from realtor.sources.base import (
    FetchResult,
    ListingSource,
    SourceBlocked,
    SourceError,
)

logger = logging.getLogger(__name__)

BLOCKED_MESSAGE = (
    "Last check failed: blocked by the listing site — will retry at the "
    "next scheduled check"
)
EMPTY_SWEEP_MESSAGE = "The listing site returned no homes for this area"
UNEXPECTED_MESSAGE = "unexpected error, see worker log"

# (round(lat, 6), round(lon, 6), travel mode): one routed destination.
_DestKey = tuple[float, float, str]


@dataclass
class CheckResult:
    new_matches: int
    top_score: float | None
    resurfaced: int
    favorite_drops: int
    notified: bool


def commute_display(
    raw_minutes: float | None, travel_mode: TravelMode, padding_percent: float
) -> dict:
    """Displayed commute: rush-hour padding applies to driving only."""
    if raw_minutes is None:
        return {"minutes": None, "estimated": True, "padded": False}
    padded = travel_mode == TravelMode.drive and padding_percent > 0
    minutes = raw_minutes * (1 + padding_percent / 100) if padded else raw_minutes
    whole = float(math.floor(minutes + 0.5))  # round half up
    return {"minutes": whole, "estimated": True, "padded": padded}


def _dest_key(commute: Commute) -> _DestKey:
    return (round(commute.lat, 6), round(commute.lon, 6), commute.travel_mode.value)


def _raw_commutes(
    session: Session,
    commutes: list[Commute],
    rows: list[ListingRow],
    router: RoutingProvider,
    now: datetime,
) -> dict[int, dict[str, float | None]]:
    """Raw minutes per listing id and commute label.

    Cached results are reused; all uncached origins for a destination go
    to the router in one batch. Routing failures leave the commute
    unavailable (None) and are not cached.
    """
    out: dict[int, dict[str, float | None]] = {row.id: {} for row in rows}
    if not rows:
        return out
    by_key: dict[_DestKey, list[Commute]] = {}
    for commute in commutes:
        by_key.setdefault(_dest_key(commute), []).append(commute)
    ids = [row.id for row in rows]

    for key, same_dest in by_key.items():
        lat, lon, mode = key
        known: dict[int, float] = dict(
            session.execute(
                select(CommuteCache.listing_id, CommuteCache.raw_minutes).where(
                    CommuteCache.listing_id.in_(ids),
                    CommuteCache.dest_lat == lat,
                    CommuteCache.dest_lon == lon,
                    CommuteCache.travel_mode == mode,
                )
            ).all()
        )
        missing = [
            row
            for row in rows
            if row.id not in known and row.lat is not None and row.lon is not None
        ]
        if missing:
            try:
                minutes = router.durations(
                    [GeoPoint(row.lat, row.lon) for row in missing],
                    GeoPoint(lat, lon, same_dest[0].label),
                    TravelMode(mode),
                )
            except RoutingError as exc:
                logger.warning(
                    "Routing failed for %d listings (%s): %s",
                    len(missing),
                    mode,
                    exc,
                )
                minutes = [None] * len(missing)
            for row, value in zip(missing, minutes, strict=True):
                if value is None:
                    continue
                known[row.id] = value
                session.add(
                    CommuteCache(
                        listing_id=row.id,
                        dest_lat=lat,
                        dest_lon=lon,
                        travel_mode=mode,
                        raw_minutes=value,
                        computed_at=now,
                    )
                )
        for row in rows:
            for commute in same_dest:
                out[row.id][commute.label] = known.get(row.id)
    return out


def _score_rows(
    session: Session,
    criteria: Criteria,
    pairs: list[tuple[SearchListing, ListingRow]],
    router: RoutingProvider,
    now: datetime,
) -> None:
    """Hard-filter, route (passing rows only) and score each pair."""
    prepared = []
    passing_rows: list[ListingRow] = []
    for sl, row in pairs:
        listing = row.to_listing()
        payment = estimate_payment(listing, criteria.finance)
        passes = passes_known_dealbreakers(listing, criteria, payment)
        prepared.append((sl, row, listing, payment, passes))
        if passes:
            passing_rows.append(row)

    raw = _raw_commutes(session, criteria.commutes, passing_rows, router, now)
    padding = criteria.rush_hour_padding_percent

    for sl, row, listing, payment, passes in prepared:
        sl.payment = asdict(payment) if payment is not None else None
        if not passes:
            sl.passed = False
            sl.score = None
            sl.breakdown = []
            sl.notes = []
            sl.commutes = []
            continue
        displayed = [
            {
                "label": c.label,
                **commute_display(raw[row.id].get(c.label), c.travel_mode, padding),
            }
            for c in criteria.commutes
        ]
        result = score_listing(
            listing,
            criteria,
            payment,
            {d["label"]: d["minutes"] for d in displayed},
        )
        sl.passed = result.passed
        sl.score = result.score
        sl.breakdown = [asdict(item) for item in result.breakdown]
        sl.notes = list(result.notes)
        sl.commutes = displayed


def _fetch_window(search: Search, kind: str, now: datetime) -> int | None:
    if kind == "sweep":
        return None
    previous = [t for t in (search.last_quick_at, search.last_sweep_at) if t]
    if not previous:
        return None
    return quick_window_hours(max(previous), now)


def _record_failure(
    session: Session, search_id: int, exc: Exception, now: datetime
) -> None:
    session.rollback()
    search = session.get(Search, search_id)
    if search is None:  # deleted meanwhile: nothing to record
        return
    if isinstance(exc, SourceBlocked):
        search.last_error = BLOCKED_MESSAGE
    elif isinstance(exc, SourceError):
        search.last_error = f"Last check failed: {exc}"
    else:
        search.last_error = f"Last check failed: {UNEXPECTED_MESSAGE}"
    search.last_error_at = now
    session.commit()


_KEPT_STATUSES = (Status.favorited.value, Status.ruled_out.value)
# A home is off market once this many full sweeps in a row missed it.
OFF_MARKET_MISSES = 2


def _mark_seen(
    rows: dict[int, SearchListing], seen: set[int], now: datetime
) -> None:
    """Rows a sweep returned are on the market and in the area."""
    for listing_id in seen:
        sl = rows[listing_id]
        sl.off_market = False
        sl.out_of_area = False
        sl.missed_sweeps = 0
        sl.last_sweep_seen_at = now


def _mark_off_market(
    rows: dict[int, SearchListing],
    seen: set[int],
    now: datetime,
    partial: bool,
) -> None:
    """After a successful sweep: count misses, mark off market at two.

    A row is off market once OFF_MARKET_MISSES full sweeps in a row did
    not return it, so one flaky sweep cannot hide a home. A partial
    sweep (see FetchResult.incomplete) may have missed homes that are
    still for sale, so its misses do not count.
    """
    _mark_seen(rows, seen, now)
    for listing_id, sl in rows.items():
        if listing_id not in seen and not sl.out_of_area and not partial:
            sl.missed_sweeps = (sl.missed_sweeps or 0) + 1
            if sl.missed_sweeps >= OFF_MARKET_MISSES:
                sl.off_market = True


def _rebaseline(
    session: Session,
    rows: dict[int, SearchListing],
    seen: set[int],
    now: datetime,
    locations: list[str],
    complete: bool,
) -> bool:
    """First sweep after a location change; True when it is finished.

    Settled by where each home was found, not by what the new area
    returned, so an empty or incomplete result still finishes it:

    - Homes from a removed location are never called off market:
      unmarked ones stop being tracked, while favorites and rule-outs
      are kept as they are and flagged out of area.
    - Homes from a location still in the search follow the normal
      two-miss rules (no misses count if the result is incomplete).
    - Rows from before locations were recorded are treated like removed
      ones on a complete, non-empty result or when already off market;
      otherwise they are kept and the re-baseline stays pending.
    """
    _mark_seen(rows, seen, now)
    finished = True
    still_in_area: dict[int, SearchListing] = {}
    for listing_id, sl in rows.items():
        if listing_id in seen or sl.out_of_area:
            continue
        if sl.location in locations:
            still_in_area[listing_id] = sl
            continue
        # A legacy row already off market is gone from its area either
        # way, so it cannot hold the re-baseline open.
        if sl.location is None and not complete and not sl.off_market:
            finished = False
            continue
        if sl.status in _KEPT_STATUSES:
            sl.out_of_area = True
        else:
            session.delete(sl)
    _mark_off_market(still_in_area, set(), now, partial=not complete)
    return finished


def _describe(incomplete: list[tuple[str, str]]) -> str:
    return "; ".join(f"{location}: {reason}" for location, reason in incomplete)


def incomplete_warning(incomplete: list[tuple[str, str]]) -> str | None:
    """The search's warning for an incomplete sweep, or None."""
    if not incomplete:
        return None
    areas = "; ".join(f"{location} ({reason})" for location, reason in incomplete)
    return f"Some areas returned incomplete results: {areas}"


def _locations_unchanged(
    session: Session, search_id: int, fetched: list[str]
) -> bool:
    """True if the stored locations are still the ones just fetched.

    Locks the search row, so a concurrent edit either committed before
    (and is seen here) or waits until this check commits. This is also
    the compare in compare-and-clear for the re-baseline flag.
    """
    stored = session.scalar(
        select(Search.criteria).where(Search.id == search_id).with_for_update()
    )
    return (stored or {}).get("locations") == fetched


def _send(notifiers: list[Notifier], summary: Summary, search_id: int) -> None:
    if not notifiers:
        logger.info(
            "search %d has no ntfy topic or email; nothing sent: %s",
            search_id,
            summary.message,
        )
    for notifier in notifiers:
        name = type(notifier).__name__
        try:
            notifier.send(summary)
        except Exception:
            logger.exception(
                "%s failed to send the notification for search %d: %s",
                name,
                search_id,
                summary.message,
            )
        else:
            logger.info(
                "%s sent the notification for search %d: %s",
                name,
                search_id,
                summary.message,
            )


def _apply_check(
    session: Session,
    search: Search,
    criteria: Criteria,
    kind: Literal["quick", "sweep"],
    listings: FetchResult,
    router: RoutingProvider,
    notifiers: list[Notifier],
    base_url: str,
    now: datetime,
) -> CheckResult:
    """Steps after a successful fetch; commits once at the end."""
    search_id = search.id
    rows_by_listing: dict[int, SearchListing] = {
        sl.listing_id: sl
        for sl in session.scalars(
            select(SearchListing).where(SearchListing.search_id == search_id)
        )
    }
    resurfaced = favorite_drops = 0
    fetched: list[tuple[SearchListing, ListingRow]] = []
    new_ids: set[int] = set()

    unique = {listing.source_id: listing for listing in listings}
    for listing in unique.values():
        # upsert's previous price is global; drops are tracked per search
        # against the row's last_price instead.
        row, _ = ListingRow.upsert(session, listing, now)
        sl = rows_by_listing.get(row.id)
        if sl is None:
            sl = SearchListing(
                search_id=search_id,
                listing_id=row.id,
                status=Status.new.value,
                resurfaced=False,
                off_market=False,
                missed_sweeps=0,
                passed=False,
                notified=False,
                breakdown=[],
                notes=[],
                commutes=[],
                first_seen_at=now,
            )
            session.add(sl)
            rows_by_listing[row.id] = sl
            new_ids.add(row.id)
        else:
            tracking = sl.tracking()
            event = apply_price(
                tracking,
                sl.last_price,
                listing.price,
                search.price_drop_threshold,
                now,
            )
            sl.apply_tracking(tracking)
            if event is not None and event.kind == "resurfaced":
                resurfaced += 1
            elif event is not None and event.kind == "favorite_drop":
                favorite_drops += 1
        if listing.price is not None:  # keep the last known price
            sl.last_price = listing.price
        location = listings.location_of.get(listing.source_id)
        if location is not None:
            sl.location = location
        # Seen by a check, quick or sweep: on the market again.
        sl.missed_sweeps = 0
        sl.off_market = False
        fetched.append((sl, row))

    _score_rows(session, criteria, fetched, router, now)
    rebaseline = bool(search.rebaseline_pending)
    if kind == "sweep":
        seen = {row.id for _, row in fetched}
        if not _locations_unchanged(session, search_id, criteria.locations):
            # The locations were edited while this sweep ran (possible
            # even before the first sweep, when an edit sets no flag):
            # its result covers the old area, so count no misses, drop
            # nothing, and re-baseline on the next sweep.
            logger.warning(
                "locations of search %d changed during its sweep; "
                "re-baselining on the next sweep",
                search_id,
            )
            _mark_seen(rows_by_listing, seen, now)
            search.rebaseline_pending = True
            rebaseline = True  # also keeps its new homes silent
        elif rebaseline:
            complete = bool(listings) and not listings.incomplete
            if not complete:
                logger.warning(
                    "re-baseline of search %d on a partial result (%s): "
                    "no misses counted",
                    search_id,
                    _describe(listings.incomplete) or "no homes returned",
                )
            if _rebaseline(
                session,
                rows_by_listing,
                seen,
                now,
                criteria.locations,
                complete,
            ):
                search.rebaseline_pending = False
        else:
            partial = bool(listings.incomplete)
            if partial:
                logger.warning(
                    "sweep of search %d is partial (%s): no home is "
                    "marked off market",
                    search_id,
                    _describe(listings.incomplete),
                )
            _mark_off_market(rows_by_listing, seen, now, partial)

    new_matches = [
        rows_by_listing[i]
        for i in new_ids
        if rows_by_listing[i].passed and not rows_by_listing[i].notified
    ]
    scores = [sl.score for sl in new_matches if sl.score is not None]
    top_score = max(scores) if scores else None

    # The first check would announce everything; its homes are treated as
    # already announced instead. After a location change (until the
    # re-baselining sweep) new homes are likewise added silently.
    # Every later check sends a summary, a quiet one when nothing is new.
    first_check = search.last_sweep_at is None
    summary = None
    if first_check:
        logger.info("first check of search %d: no notification", search_id)
    else:
        summary = build_summary(
            search.name,
            search_id,
            0 if rebaseline else len(new_matches),
            top_score,
            resurfaced,
            favorite_drops,
            base_url,
        )
        _send(notifiers, summary, search_id)
    for sl in new_matches:
        sl.notified = True

    search.last_quick_at = now
    if kind == "sweep":
        search.last_sweep_at = now
        search.last_warning = incomplete_warning(listings.incomplete)
    search.last_error = None
    search.last_error_at = None
    session.commit()
    return CheckResult(
        new_matches=len(new_matches),
        top_score=top_score,
        resurfaced=resurfaced,
        favorite_drops=favorite_drops,
        notified=summary is not None and bool(notifiers),
    )


def _has_rows(session: Session, search_id: int) -> bool:
    return (
        session.scalar(
            select(SearchListing.listing_id)
            .where(SearchListing.search_id == search_id)
            .limit(1)
        )
        is not None
    )


def run_check(
    session: Session,
    search_id: int,
    kind: Literal["quick", "sweep"],
    source: ListingSource,
    router: RoutingProvider,
    notifiers: list[Notifier],
    base_url: str,
    now: datetime,
) -> CheckResult:
    """Run one check as a single transaction.

    Any failure rolls back, records the error on the search (so the
    scheduler backs off), changes nothing else and re-raises so the job
    is marked failed.
    """
    try:
        search = session.get_one(Search, search_id)
        criteria = Criteria.model_validate(search.criteria)
        listings = source.fetch(
            criteria.locations, _fetch_window(search, kind, now)
        )
        if (
            kind == "sweep"
            and not listings
            and not search.rebaseline_pending
            and _has_rows(session, search_id)
        ):
            # Likely a soft block; trusting it would mark everything off
            # market. After a location change the new area may simply
            # have no homes for sale, so an empty result is accepted
            # there (the re-baseline goes by where each home was found).
            raise SourceError(EMPTY_SWEEP_MESSAGE)
        return _apply_check(
            session,
            search,
            criteria,
            kind,
            listings,
            router,
            notifiers,
            base_url,
            now,
        )
    except Exception as exc:
        if not isinstance(exc, (SourceBlocked, SourceError)):
            logger.exception("check of search %d failed unexpectedly", search_id)
        _record_failure(session, search_id, exc, now)
        raise


def rescore_search(
    session: Session, search_id: int, router: RoutingProvider, now: datetime
) -> None:
    """Re-score every row of a search from stored listings (no fetch).

    Only commutes missing from the cache are routed.
    """
    search = session.get_one(Search, search_id)
    criteria = Criteria.model_validate(search.criteria)
    rows = session.scalars(
        select(SearchListing)
        .where(SearchListing.search_id == search_id)
        .options(selectinload(SearchListing.listing))
    ).all()
    try:
        _score_rows(
            session, criteria, [(sl, sl.listing) for sl in rows], router, now
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
