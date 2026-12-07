import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from realtor.db.models import CommuteCache, ListingRow, Search, SearchListing
from realtor.domain.criteria import TravelMode
from realtor.domain.listing import HomeType, Listing
from realtor.domain.schedule import quick_window_hours
from realtor.domain.statuses import Status
from realtor.routing.base import GeoPoint, RoutingError
from realtor.routing.ors import OrsProvider
from realtor.services.check import commute_display, rescore_search, run_check
from realtor.sources.base import FetchResult, SourceBlocked, SourceError

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
T1 = T0 + timedelta(hours=4)
T2 = T0 + timedelta(hours=8)
BASE_URL = "http://realtor.lan"
COMMUTE = "Alex → office"


def make_listing(source_id: str = "rdc-1", **overrides) -> Listing:
    base = Listing(
        source_id=source_id,
        address=f"{source_id} Main St, Springfield, IL 62701",
        price=400_000,
        beds=3,
        baths=2.0,
        sqft=1800,
        lot_sqft=6000,
        year_built=1995,
        stories=2,
        parking_spaces=2,
        hoa_monthly=None,
        home_type=HomeType.house,
        description="Nice yard",
        lat=39.8,
        lon=-89.6,
        photo_url=None,
        url=None,
        annual_tax=5000.0,
    )
    return replace(base, **overrides)


def make_criteria(**overrides) -> dict:
    criteria = {
        "locations": ["Springfield, IL"],
        "finance": {"down_payment_percent": 20},
        "price": {"mode": "dealbreaker", "still_ok": 500_000},
        "beds": {"mode": "preference", "ideal": 4, "still_ok": 2},
        "commutes": [
            {
                "label": COMMUTE,
                "address": "1 Office Park",
                "lat": 39.78,
                "lon": -89.65,
                "travel_mode": "drive",
                "criterion": {"mode": "preference", "ideal": 15, "still_ok": 45},
            }
        ],
        "rush_hour_padding_percent": 25,
    }
    criteria.update(overrides)
    return criteria


def make_search(session, **kwargs) -> Search:
    search = Search(name="Springfield", criteria=make_criteria(), **kwargs)
    session.add(search)
    session.commit()
    return search


class FakeSource:
    def __init__(self, listings: list[Listing] | None = None):
        self.listings = listings or []
        self.incomplete: list[tuple[str, str]] = []
        # source_id -> location; default: the first location fetched.
        self.location_of: dict[str, str] = {}
        self.error: Exception | None = None
        self.calls: list[tuple[list[str], int | None]] = []

    def fetch(self, locations, updated_in_past_hours):
        self.calls.append((locations, updated_in_past_hours))
        if self.error is not None:
            raise self.error
        location_of = {
            listing.source_id: self.location_of.get(listing.source_id, locations[0])
            for listing in self.listings
        }
        return FetchResult(self.listings, self.incomplete, location_of)


class FakeRouter:
    def __init__(self, minutes: float = 20.0):
        self.minutes = minutes
        self.fail = False
        self.calls: list[tuple[list[GeoPoint], GeoPoint, TravelMode]] = []

    def geocode(self, address):
        return None

    def durations(self, origins, destination, mode):
        self.calls.append((origins, destination, mode))
        if self.fail:
            raise RoutingError("ORS quota exceeded")
        return [self.minutes for _ in origins]


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, summary):
        self.sent.append(summary)


def check(session, search, kind, source, router, notifiers=(), now=T0):
    return run_check(
        session,
        search.id,
        kind,
        source,
        router,
        list(notifiers),
        BASE_URL,
        now,
    )


def row_for(session, search, source_id) -> SearchListing:
    return session.scalar(
        select(SearchListing)
        .join(ListingRow)
        .where(
            SearchListing.search_id == search.id,
            ListingRow.source_id == source_id,
        )
    )


def test_first_sweep_stores_scores_without_notifying(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b", beds=4)])
    notifier = FakeNotifier()

    result = check(db_session, search, "sweep", source, FakeRouter(), [notifier])

    assert source.calls == [(["Springfield, IL"], None)]
    assert notifier.sent == []
    assert result.notified is False
    assert result.new_matches == 2
    a = row_for(db_session, search, "a")
    assert a.notified is True  # never announced later
    assert a.status == Status.new.value
    assert a.passed is True
    assert a.score is not None
    assert a.payment is not None and a.payment["total"] > 0
    assert a.commutes == [
        {"label": COMMUTE, "minutes": 25.0, "estimated": True, "padded": True}
    ]
    assert {item["key"] for item in a.breakdown} >= {"price", "beds"}
    assert row_for(db_session, search, "b").score > a.score
    db_session.refresh(search)
    assert search.last_sweep_at == T0
    assert search.last_quick_at == T0
    assert search.last_error is None


def test_second_check_notifies_new_matches_once(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    notifier = FakeNotifier()
    check(db_session, search, "sweep", source, FakeRouter(), [notifier])

    source.listings = [make_listing("a"), make_listing("b", beds=4)]
    result = check(db_session, search, "quick", source, FakeRouter(), [notifier], T1)

    assert len(notifier.sent) == 1
    summary = notifier.sent[0]
    assert summary.message.startswith("1 new home · top score ")
    assert summary.click_url == f"{BASE_URL}/searches/{search.id}"
    assert result.new_matches == 1
    assert result.top_score == row_for(db_session, search, "b").score
    assert result.notified is True
    assert row_for(db_session, search, "b").notified is True

    result = check(db_session, search, "quick", source, FakeRouter(), [notifier], T2)
    assert len(notifier.sent) == 2
    assert notifier.sent[1].message == "Check done · nothing new to report"
    assert notifier.sent[1].quiet is True
    assert result.new_matches == 0
    assert result.notified is True


def test_filtered_listing_not_counted(db_session):
    search = make_search(db_session)
    router = FakeRouter()
    notifier = FakeNotifier()
    check(db_session, search, "sweep", FakeSource(), router, [notifier])

    source = FakeSource([make_listing("pricey", price=600_000), make_listing("ok")])
    result = check(db_session, search, "quick", source, router, [notifier], T1)

    row = row_for(db_session, search, "pricey")
    assert row.passed is False
    assert row.score is None
    assert row.breakdown == [] and row.notes == [] and row.commutes == []
    assert row.notified is False
    assert [len(origins) for origins, _, _ in router.calls] == [1]  # "ok" only
    assert result.new_matches == 1
    assert notifier.sent[0].message.startswith("1 new home")


def test_resurfaced_ruled_out_home_notifies(db_session):
    search = make_search(db_session, price_drop_threshold=10_000)
    source = FakeSource([make_listing("a")])
    notifier = FakeNotifier()
    check(db_session, search, "sweep", source, FakeRouter(), [notifier])
    row = row_for(db_session, search, "a")
    row.status = Status.ruled_out.value
    row.baseline_price = 400_000
    db_session.commit()

    source.listings = [make_listing("a", price=385_000)]
    result = check(db_session, search, "quick", source, FakeRouter(), [notifier], T1)

    assert result.resurfaced == 1
    assert [s.message for s in notifier.sent] == ["1 ruled-out home dropped in price"]
    db_session.refresh(row)
    assert row.status == Status.new.value
    assert row.resurfaced is True
    assert row.price_drop_amount == 15_000


def test_favorite_price_drop_notifies(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    notifier = FakeNotifier()
    check(db_session, search, "sweep", source, FakeRouter(), [notifier])
    row_for(db_session, search, "a").status = Status.favorited.value
    db_session.commit()

    source.listings = [make_listing("a", price=390_000)]
    result = check(db_session, search, "quick", source, FakeRouter(), [notifier], T1)

    assert result.favorite_drops == 1
    assert [s.message for s in notifier.sent] == ["1 price drop on your shortlist"]


def test_sweep_marks_missing_off_market_and_back(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())
    row_for(db_session, search, "b").status = Status.favorited.value
    db_session.commit()

    source.listings = [make_listing("a")]
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)
    b = row_for(db_session, search, "b")
    assert b.off_market is False  # one miss is not enough
    assert b.missed_sweeps == 1

    check(db_session, search, "sweep", source, FakeRouter(), now=T2)
    assert b.off_market is True
    assert b.missed_sweeps == 2
    assert b.status == Status.favorited.value
    assert b.last_sweep_seen_at == T0
    assert row_for(db_session, search, "a").last_sweep_seen_at == T2

    source.listings = [make_listing("a"), make_listing("b")]
    later = T2 + timedelta(days=1)
    check(db_session, search, "sweep", source, FakeRouter(), now=later)

    db_session.refresh(b)
    assert b.off_market is False
    assert b.missed_sweeps == 0
    assert b.last_sweep_seen_at == later


def test_misses_must_be_consecutive(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())

    for now, listings in [
        (T1, ["a"]),
        (T2, ["a", "b"]),
        (T2 + timedelta(days=1), ["a"]),
    ]:
        source.listings = [make_listing(i) for i in listings]
        check(db_session, search, "sweep", source, FakeRouter(), now=now)

    b = row_for(db_session, search, "b")
    assert (b.off_market, b.missed_sweeps) == (False, 1)


def test_quick_checks_never_count_as_misses(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())

    source.listings = [make_listing("a")]
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)
    check(db_session, search, "quick", source, FakeRouter(), now=T2)

    b = row_for(db_session, search, "b")
    assert (b.off_market, b.missed_sweeps) == (False, 1)


def test_quick_check_sighting_clears_off_market(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())
    source.listings = [make_listing("a")]
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)
    check(db_session, search, "sweep", source, FakeRouter(), now=T2)
    assert row_for(db_session, search, "b").off_market is True

    source.listings = [make_listing("b")]
    later = T2 + timedelta(hours=4)
    check(db_session, search, "quick", source, FakeRouter(), now=later)

    b = row_for(db_session, search, "b")
    assert (b.off_market, b.missed_sweeps) == (False, 0)


def test_quick_check_sighting_resets_misses(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())
    source.listings = [make_listing("a")]
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    source.listings = [make_listing("b")]
    check(db_session, search, "quick", source, FakeRouter(), now=T2)
    source.listings = [make_listing("a")]
    later = T2 + timedelta(days=1)
    check(db_session, search, "sweep", source, FakeRouter(), now=later)

    b = row_for(db_session, search, "b")
    assert (b.off_market, b.missed_sweeps) == (False, 1)


def test_incomplete_sweep_marks_nothing_off_market(db_session, caplog):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())

    source.listings = [make_listing("a", price=390_000), make_listing("c")]
    source.incomplete = [("Springfield, IL", "result limit reached")]
    later = T1 + timedelta(days=1)
    with caplog.at_level("WARNING"):
        check(db_session, search, "sweep", source, FakeRouter(), now=T1)
        check(db_session, search, "sweep", source, FakeRouter(), now=later)

    b = row_for(db_session, search, "b")
    assert (b.off_market, b.missed_sweeps) == (False, 0)  # never counted
    assert "partial" in caplog.text
    # Homes it did return are still added and updated.
    assert row_for(db_session, search, "c") is not None
    assert row_for(db_session, search, "a").last_price == 390_000
    assert row_for(db_session, search, "a").last_sweep_seen_at == later
    db_session.refresh(search)
    assert search.last_sweep_at == later and search.last_error is None


def _rebaseline_setup(db_session):
    """Swept search with a seen, a favorited and a ruled-out home."""
    search = make_search(db_session)
    source = FakeSource(
        [make_listing("seen"), make_listing("fav"), make_listing("out")]
    )
    check(db_session, search, "sweep", source, FakeRouter())
    row_for(db_session, search, "seen").status = Status.seen.value
    row_for(db_session, search, "fav").status = Status.favorited.value
    row_for(db_session, search, "out").status = Status.ruled_out.value
    # The locations were edited, as a PUT does it.
    search.criteria = {**search.criteria, "locations": ["Shelbyville, IL"]}
    search.rebaseline_pending = True
    db_session.commit()
    return search, source


def test_rebaseline_sweep_adds_new_area_silently(db_session):
    search, source = _rebaseline_setup(db_session)
    notifier = FakeNotifier()
    source.listings = [make_listing("seen"), make_listing("new-area")]

    result = check(
        db_session, search, "sweep", source, FakeRouter(), [notifier], T1
    )

    # New-area homes are not announced; only the quiet notice goes out.
    assert [s.message for s in notifier.sent] == [
        "Check done · nothing new to report"
    ]
    new = row_for(db_session, search, "new-area")
    assert new.status == Status.new.value and new.notified is True
    db_session.refresh(search)
    assert search.rebaseline_pending is False


def test_rebaseline_sweep_drops_removed_area_rows(db_session):
    search, source = _rebaseline_setup(db_session)
    source.listings = [make_listing("new-area")]

    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    # Unmarked homes from the removed area stop being tracked ...
    assert row_for(db_session, search, "seen") is None
    # ... while the user's favorites and rule-outs are kept as they were.
    fav = row_for(db_session, search, "fav")
    out = row_for(db_session, search, "out")
    assert fav.status == Status.favorited.value and fav.off_market is False
    assert out.status == Status.ruled_out.value and out.off_market is False

    # Later sweeps do not call the removed area's homes off market either.
    check(db_session, search, "sweep", source, FakeRouter(), now=T2)
    db_session.expire_all()
    assert row_for(db_session, search, "fav").off_market is False
    assert row_for(db_session, search, "out").off_market is False


def test_rebaseline_flag_kept_if_locations_change_mid_sweep(db_session):
    search, source = _rebaseline_setup(db_session)
    source.listings = [make_listing("new-area")]
    real_fetch = source.fetch

    def fetch_while_user_edits(locations, hours):
        result = real_fetch(locations, hours)
        # Another request moves the search again while the fetch runs.
        with Session(db_session.get_bind()) as other:
            s = other.get(Search, search.id)
            s.criteria = {**s.criteria, "locations": ["Chatham, IL"]}
            s.rebaseline_pending = True
            other.commit()
        return result

    source.fetch = fetch_while_user_edits
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    db_session.expire_all()
    search = db_session.get(Search, search.id)
    assert search.criteria["locations"] == ["Chatham, IL"]
    # The sweep covered the previous area: the next one re-baselines.
    assert search.rebaseline_pending is True


def _assert_removed_area_settled(db_session, search):
    db_session.expire_all()
    assert row_for(db_session, search, "seen") is None  # untracked
    for source_id in ("fav", "out"):
        sl = row_for(db_session, search, source_id)
        assert sl.out_of_area and not sl.off_market
    search = db_session.get(Search, search.id)
    assert search.rebaseline_pending is False
    assert search.last_error is None
    assert search.last_sweep_at == T1


def test_empty_rebaseline_sweep_settles_removed_area(db_session):
    search, source = _rebaseline_setup(db_session)
    source.listings = []  # the new area has no homes for sale

    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    _assert_removed_area_settled(db_session, search)


def test_incomplete_rebaseline_sweep_settles_removed_area(db_session):
    search, source = _rebaseline_setup(db_session)
    source.listings = [make_listing("new-area")]
    source.incomplete = [("Shelbyville, IL", "1 listing(s) unreadable")]

    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    _assert_removed_area_settled(db_session, search)
    new = row_for(db_session, search, "new-area")
    assert new.location == "Shelbyville, IL" and new.notified is True


def _two_area_search(db_session):
    """Swept search over two areas; the first is then removed."""
    search = make_search(db_session)
    search.criteria = {
        **search.criteria,
        "locations": ["Springfield, IL", "Chatham, IL"],
    }
    db_session.commit()
    source = FakeSource([make_listing("gone"), make_listing("stay")])
    source.location_of = {"stay": "Chatham, IL"}
    check(db_session, search, "sweep", source, FakeRouter())
    search.criteria = {**search.criteria, "locations": ["Chatham, IL"]}
    search.rebaseline_pending = True
    db_session.commit()
    return search, source


def test_rebaseline_leaves_rows_of_kept_locations_to_normal_rules(db_session):
    search, source = _two_area_search(db_session)
    source.listings = [make_listing("other")]  # complete, "stay" missing

    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    db_session.expire_all()
    assert row_for(db_session, search, "gone") is None
    stay = row_for(db_session, search, "stay")
    assert (stay.off_market, stay.out_of_area, stay.missed_sweeps) == (
        False, False, 1
    )
    assert db_session.get(Search, search.id).rebaseline_pending is False
    check(db_session, search, "sweep", source, FakeRouter(), now=T2)
    assert row_for(db_session, search, "stay").off_market is True


def test_empty_rebaseline_counts_no_misses_in_kept_locations(db_session):
    search, source = _two_area_search(db_session)
    source.listings = []

    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    db_session.expire_all()
    assert row_for(db_session, search, "gone") is None
    stay = row_for(db_session, search, "stay")
    assert (stay.off_market, stay.missed_sweeps) == (False, 0)
    assert db_session.get(Search, search.id).rebaseline_pending is False


def test_legacy_rows_kept_until_a_complete_rebaseline_sweep(db_session):
    search, source = _rebaseline_setup(db_session)
    for source_id in ("seen", "fav", "out"):
        row_for(db_session, search, source_id).location = None  # pre-0005
    db_session.commit()

    source.listings = []
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)
    db_session.expire_all()
    for source_id in ("seen", "fav", "out"):
        sl = row_for(db_session, search, source_id)
        assert not sl.out_of_area and not sl.off_market
    assert db_session.get(Search, search.id).rebaseline_pending is True

    source.listings = [make_listing("new-area")]
    check(db_session, search, "sweep", source, FakeRouter(), now=T2)
    db_session.expire_all()
    assert row_for(db_session, search, "seen") is None
    assert row_for(db_session, search, "fav").out_of_area is True
    assert db_session.get(Search, search.id).rebaseline_pending is False


def test_off_market_legacy_rows_do_not_hold_a_rebaseline_open(db_session):
    search, source = _rebaseline_setup(db_session)
    for source_id in ("seen", "fav"):
        sl = row_for(db_session, search, source_id)
        sl.location = None  # pre-0005
        sl.off_market = True
    row_for(db_session, search, "out").location = None
    row_for(db_session, search, "out").off_market = True
    db_session.commit()

    source.listings = []
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    db_session.expire_all()
    assert row_for(db_session, search, "seen") is None
    assert row_for(db_session, search, "fav").out_of_area is True
    assert row_for(db_session, search, "out").out_of_area is True
    assert db_session.get(Search, search.id).rebaseline_pending is False


def _move_during_fetch(db_session, search, source, locations):
    """Make the next fetch commit a location edit, as a racing PUT
    would; like a PUT on a never-swept search, it sets no flag."""
    real_fetch = source.fetch

    def fetch(locs, hours):
        source.fetch = real_fetch
        result = real_fetch(locs, hours)
        with Session(db_session.get_bind()) as other:
            s = other.get(Search, search.id)
            s.criteria = {**s.criteria, "locations": locations}
            other.commit()
        return result

    source.fetch = fetch


def test_first_sweep_racing_a_location_edit_flags_rebaseline(db_session):
    search = make_search(db_session)  # never swept
    source = FakeSource([make_listing("old-a"), make_listing("old-b")])
    _move_during_fetch(db_session, search, source, ["Shelbyville, IL"])

    check(db_session, search, "sweep", source, FakeRouter())

    db_session.expire_all()
    search = db_session.get(Search, search.id)
    assert search.rebaseline_pending is True

    # The next sweeps fetch the new area: the old homes are never
    # called off market.
    source.listings = [make_listing("new-area")]
    for now in (T1, T2):
        check(db_session, search, "sweep", source, FakeRouter(), now=now)
    db_session.expire_all()
    assert row_for(db_session, search, "old-a") is None
    assert row_for(db_session, search, "old-b") is None
    assert db_session.get(Search, search.id).rebaseline_pending is False


def test_sweep_racing_a_location_edit_counts_no_misses(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())

    source.listings = [make_listing("a")]
    _move_during_fetch(db_session, search, source, ["Shelbyville, IL"])
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    db_session.expire_all()
    b = row_for(db_session, search, "b")
    assert (b.off_market, b.missed_sweeps) == (False, 0)
    assert db_session.get(Search, search.id).rebaseline_pending is True


def test_kept_row_seen_again_can_go_off_market(db_session):
    search, source = _rebaseline_setup(db_session)
    source.listings = [make_listing("new-area")]
    check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    # The area is added back: the favorite is tracked normally again.
    source.listings = [make_listing("new-area"), make_listing("fav")]
    check(db_session, search, "sweep", source, FakeRouter(), now=T2)
    source.listings = [make_listing("new-area")]
    for days in (1, 2):
        later = T2 + timedelta(days=days)
        check(db_session, search, "sweep", source, FakeRouter(), now=later)
    assert row_for(db_session, search, "fav").off_market is True


def test_quick_check_before_rebaseline_is_silent(db_session):
    search, source = _rebaseline_setup(db_session)
    notifier = FakeNotifier()
    source.listings = [make_listing("new-area")]

    check(db_session, search, "quick", source, FakeRouter(), [notifier], T1)

    assert [s.message for s in notifier.sent] == [
        "Check done · nothing new to report"
    ]
    assert row_for(db_session, search, "new-area").notified is True
    assert row_for(db_session, search, "seen") is not None  # quick: no removal
    db_session.refresh(search)
    assert search.rebaseline_pending is True  # the sweep still re-baselines


def test_rebaseline_still_reports_favorite_drop(db_session):
    search, source = _rebaseline_setup(db_session)
    notifier = FakeNotifier()
    source.listings = [make_listing("fav", price=390_000), make_listing("x")]

    check(db_session, search, "sweep", source, FakeRouter(), [notifier], T1)

    assert [s.message for s in notifier.sent] == ["1 price drop on your shortlist"]


def test_quick_check_never_marks_off_market(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())

    source.listings = [make_listing("a")]
    check(db_session, search, "quick", source, FakeRouter(), now=T1)

    b = row_for(db_session, search, "b")
    assert b.off_market is False
    assert b.last_sweep_seen_at == T0


def test_notifier_exception_is_swallowed(db_session, caplog):
    caplog.set_level(logging.INFO, logger="realtor.services.check")
    class BrokenNotifier:
        def send(self, summary):
            raise RuntimeError("SMTP down")

    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    check(db_session, search, "sweep", source, FakeRouter())
    working = FakeNotifier()

    source.listings = [make_listing("a"), make_listing("b")]
    result = check(
        db_session, search, "quick", source, FakeRouter(), [BrokenNotifier(), working], T1
    )

    assert result.notified is True
    assert len(working.sent) == 1
    assert row_for(db_session, search, "b").notified is True
    assert "BrokenNotifier failed to send" in caplog.text
    assert "FakeNotifier sent the notification" in caplog.text


def test_notifications_are_logged(db_session, caplog):
    caplog.set_level(logging.INFO, logger="realtor.services.check")
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    check(db_session, search, "sweep", source, FakeRouter(), [FakeNotifier()])
    assert f"first check of search {search.id}: no notification" in caplog.text

    caplog.clear()
    check(db_session, search, "quick", source, FakeRouter(), [FakeNotifier()], T1)
    assert (
        f"FakeNotifier sent the notification for search {search.id}: "
        "Check done · nothing new to report"
    ) in caplog.text

    caplog.clear()
    check(db_session, search, "quick", source, FakeRouter(), [], T2)
    assert f"search {search.id} has no ntfy topic or email" in caplog.text


def test_blocked_sweep_changes_nothing(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())
    fav = row_for(db_session, search, "b")
    fav.status = Status.favorited.value
    db_session.commit()

    source.listings = [make_listing("a", price=300_000)]
    source.error = SourceBlocked("HTTP 403")
    with pytest.raises(SourceBlocked):
        check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    db_session.expire_all()
    assert row_for(db_session, search, "b").status == Status.favorited.value
    assert row_for(db_session, search, "b").off_market is False
    assert row_for(db_session, search, "a").listing.price == 400_000
    search = db_session.get(Search, search.id)
    assert search.last_error == (
        "Last check failed: blocked by the listing site — will retry at the "
        "next scheduled check"
    )
    assert search.last_error_at == T1
    assert search.last_sweep_at == T0


def test_source_error_sets_message(db_session):
    search = make_search(db_session)
    source = FakeSource()
    source.error = SourceError("timed out")

    with pytest.raises(SourceError):
        check(db_session, search, "quick", source, FakeRouter())

    search = db_session.get(Search, search.id)
    assert search.last_error == "Last check failed: timed out"
    assert search.last_quick_at is None


def test_unexpected_fetch_error_records_generic_failure(db_session, caplog):
    search = make_search(db_session)
    source = FakeSource()
    source.error = ValueError("bad row")

    with pytest.raises(ValueError):
        check(db_session, search, "quick", source, FakeRouter())

    db_session.expire_all()
    search = db_session.get(Search, search.id)
    assert search.last_error == (
        "Last check failed: unexpected error, see worker log"
    )
    assert search.last_error_at == T0
    assert search.last_quick_at is None
    assert "bad row" in caplog.text  # traceback goes to the log


def test_invalid_stored_criteria_records_failure(db_session):
    search = make_search(db_session)
    search.criteria = {"locations": "not a list"}
    db_session.commit()

    with pytest.raises(Exception):
        check(db_session, search, "sweep", FakeSource(), FakeRouter())

    db_session.expire_all()
    assert db_session.get(Search, search.id).last_error_at == T0


def test_routing_failure_does_not_fail_check(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    router = FakeRouter()
    router.fail = True

    check(db_session, search, "sweep", source, router)

    row = row_for(db_session, search, "a")
    assert f"⚠ Commute ({COMMUTE}) not listed: ignored in this score" in row.notes
    assert row.commutes[0]["minutes"] is None
    assert db_session.scalar(select(func.count()).select_from(CommuteCache)) == 0

    router.fail = False
    check(db_session, search, "sweep", source, router, now=T1)

    db_session.refresh(row)
    assert row.commutes[0]["minutes"] == 25.0
    assert row.notes == []
    assert db_session.scalar(select(func.count()).select_from(CommuteCache)) == 1


@respx.mock
def test_failed_routing_chunk_keeps_good_chunk_cached(db_session, monkeypatch):
    monkeypatch.setattr("realtor.routing.ors.CHUNK_SIZE", 1)
    route = respx.post("https://ors.test/v2/matrix/driving-car").mock(
        side_effect=[
            httpx.Response(200, json={"durations": [[600.0]]}),
            httpx.Response(500),
        ]
    )
    router = OrsProvider("k", "https://ors.test", sleep=lambda s: None)
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b", lat=39.9)])

    check(db_session, search, "sweep", source, router)

    assert route.call_count == 2
    cached = db_session.scalars(select(CommuteCache.raw_minutes)).all()
    assert cached == [10.0]


def test_commutes_cached_between_checks(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    router = FakeRouter()

    check(db_session, search, "sweep", source, router)
    assert len(router.calls) == 1
    assert len(router.calls[0][0]) == 2  # both origins in one batch

    check(db_session, search, "quick", source, router, now=T1)
    assert len(router.calls) == 1
    cache = db_session.scalar(select(CommuteCache).limit(1))
    assert (cache.dest_lat, cache.dest_lon, cache.travel_mode) == (39.78, -89.65, "drive")
    assert cache.raw_minutes == 20.0


def test_quick_window_uses_latest_check(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    check(db_session, search, "sweep", source, FakeRouter())

    check(db_session, search, "quick", source, FakeRouter(), now=T1)

    assert source.calls[1] == (["Springfield, IL"], quick_window_hours(T0, T1))


def test_padding_applies_to_drive_only():
    assert commute_display(20, TravelMode.drive, 25) == {
        "minutes": 25,
        "estimated": True,
        "padded": True,
    }
    assert commute_display(20, TravelMode.cycle, 25) == {
        "minutes": 20,
        "estimated": True,
        "padded": False,
    }
    assert commute_display(20.4, TravelMode.drive, 0) == {
        "minutes": 20,
        "estimated": True,
        "padded": False,
    }
    assert commute_display(None, TravelMode.drive, 25) == {
        "minutes": None,
        "estimated": True,
        "padded": False,
    }


def test_rescore_after_criteria_change(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b", price=300_000)])
    router = FakeRouter()
    check(db_session, search, "sweep", source, router)
    assert row_for(db_session, search, "a").passed is True

    search.criteria = make_criteria(price={"mode": "dealbreaker", "still_ok": 350_000})
    db_session.commit()
    rescore_search(db_session, search.id, router, T1)

    assert len(source.calls) == 1
    assert len(router.calls) == 1  # commutes reused from the cache
    a = row_for(db_session, search, "a")
    assert a.passed is False and a.score is None
    assert row_for(db_session, search, "b").passed is True


def test_rescore_computes_only_missing_commutes(db_session):
    search = make_search(db_session)
    check(db_session, search, "sweep", FakeSource([make_listing("a")]), FakeRouter())
    criteria = make_criteria()
    criteria["commutes"].append(
        {
            "label": "Sam → school",
            "address": "2 School Rd",
            "lat": 39.7,
            "lon": -89.7,
            "travel_mode": "cycle",
        }
    )
    search.criteria = criteria
    db_session.commit()
    router = FakeRouter(minutes=30)

    rescore_search(db_session, search.id, router, T1)

    assert [(dest.label, len(origins)) for origins, dest, _ in router.calls] == [
        ("Sam → school", 1)
    ]
    assert row_for(db_session, search, "a").commutes == [
        {"label": COMMUTE, "minutes": 25.0, "estimated": True, "padded": True},
        {"label": "Sam → school", "minutes": 30.0, "estimated": True, "padded": False},
    ]


def test_price_drop_seen_by_each_search(db_session):
    north = Search(name="North", criteria=make_criteria(), price_drop_threshold=10_000)
    south = Search(name="South", criteria=make_criteria())
    db_session.add_all([north, south])
    db_session.commit()
    source = FakeSource([make_listing("a")])
    check(db_session, north, "sweep", source, FakeRouter())
    check(db_session, south, "sweep", source, FakeRouter())
    ruled_out = row_for(db_session, north, "a")
    ruled_out.status = Status.ruled_out.value
    ruled_out.baseline_price = 400_000
    row_for(db_session, south, "a").status = Status.favorited.value
    db_session.commit()

    source.listings = [make_listing("a", price=385_000)]
    north_result = check(db_session, north, "quick", source, FakeRouter(), now=T1)
    south_result = check(
        db_session, south, "quick", source, FakeRouter(), now=T1
    )

    assert north_result.resurfaced == 1
    assert south_result.favorite_drops == 1
    south_row = row_for(db_session, south, "a")
    assert south_row.price_drop_amount == 15_000
    assert south_row.last_price == 385_000


def test_unknown_price_keeps_last_known(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    check(db_session, search, "sweep", source, FakeRouter())
    row_for(db_session, search, "a").status = Status.favorited.value
    db_session.commit()

    source.listings = [make_listing("a", price=None)]
    check(db_session, search, "quick", source, FakeRouter(), now=T1)
    assert row_for(db_session, search, "a").last_price == 400_000

    source.listings = [make_listing("a", price=390_000)]
    result = check(db_session, search, "quick", source, FakeRouter(), now=T2)

    assert result.favorite_drops == 1
    assert row_for(db_session, search, "a").price_drop_amount == 10_000


def test_empty_sweep_does_not_mark_off_market(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    check(db_session, search, "sweep", source, FakeRouter())

    source.listings = []
    with pytest.raises(SourceError):
        check(db_session, search, "sweep", source, FakeRouter(), now=T1)

    db_session.expire_all()
    assert row_for(db_session, search, "a").off_market is False
    search = db_session.get(Search, search.id)
    assert search.last_error == (
        "Last check failed: The listing site returned no homes for this area"
    )
    assert search.last_error_at == T1
    assert search.last_sweep_at == T0


def test_empty_first_sweep_succeeds(db_session):
    search = make_search(db_session)

    check(db_session, search, "sweep", FakeSource(), FakeRouter())

    assert db_session.get(Search, search.id).last_sweep_at == T0


def _broken_scoring(*args, **kwargs):
    raise RuntimeError("scoring bug")


def test_failure_after_fetch_rolls_back(db_session, monkeypatch):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b")])
    check(db_session, search, "sweep", source, FakeRouter())
    row_for(db_session, search, "b").status = Status.favorited.value
    db_session.commit()

    monkeypatch.setattr("realtor.services.check.score_listing", _broken_scoring)
    source.listings = [make_listing("a", price=390_000), make_listing("c")]
    with pytest.raises(RuntimeError):
        check(db_session, search, "sweep", source, FakeRouter(), now=T1)
    db_session.commit()  # a caller reusing the session must commit nothing
    db_session.expire_all()

    a = row_for(db_session, search, "a")
    b = row_for(db_session, search, "b")
    assert a.last_price == 400_000 and a.listing.price == 400_000
    assert a.price_drop_amount is None and a.notified is True
    assert b.status == Status.favorited.value and b.off_market is False
    assert row_for(db_session, search, "c") is None
    search = db_session.get(Search, search.id)
    assert search.last_sweep_at == T0
    assert search.last_error_at == T1  # backs off instead of retrying


def test_failed_rescore_rolls_back(db_session, monkeypatch):
    search = make_search(db_session)
    source = FakeSource([make_listing("a"), make_listing("b", price=300_000)])
    check(db_session, search, "sweep", source, FakeRouter())

    search.criteria = make_criteria(
        price={"mode": "dealbreaker", "still_ok": 350_000}
    )
    db_session.commit()
    monkeypatch.setattr("realtor.services.check.score_listing", _broken_scoring)
    with pytest.raises(RuntimeError):
        rescore_search(db_session, search.id, FakeRouter(), T1)
    db_session.commit()
    db_session.expire_all()

    assert row_for(db_session, search, "a").passed is True


def _sorted_ids(db_session, search) -> list[str]:
    from realtor.api.routes_listings import _sort_key

    rows = db_session.scalars(
        select(SearchListing).where(SearchListing.search_id == search.id)
    ).all()
    return [sl.listing.source_id for sl in sorted(rows, key=_sort_key)]


def test_cheaper_identical_home_scores_higher_and_sorts_first(db_session):
    search = make_search(db_session)  # price dealbreaker: still OK 500k
    source = FakeSource(
        [make_listing("dear", price=440_000), make_listing("cheap", price=430_000)]
    )
    check(db_session, search, "sweep", source, FakeRouter())

    cheap = row_for(db_session, search, "cheap")
    dear = row_for(db_session, search, "dear")
    assert cheap.score > dear.score
    assert _sorted_ids(db_session, search) == ["cheap", "dear"]


def test_price_ignored_ties_and_sorts_cheaper_first(db_session):
    search = Search(
        name="Springfield",
        criteria=make_criteria(price={"mode": "ignore"}),
    )
    db_session.add(search)
    db_session.commit()
    source = FakeSource(
        [make_listing("dear", price=440_000), make_listing("cheap", price=430_000)]
    )
    check(db_session, search, "sweep", source, FakeRouter())

    cheap = row_for(db_session, search, "cheap")
    dear = row_for(db_session, search, "dear")
    assert cheap.score == dear.score
    assert "price_edge" not in {item["key"] for item in cheap.breakdown}
    assert _sorted_ids(db_session, search) == ["cheap", "dear"]


def test_rescore_restores_failed_commute_on_favorite(db_session):
    commute = make_criteria()["commutes"][0]
    tight = {**commute, "criterion": {"mode": "dealbreaker", "still_ok": 10}}
    search = Search(name="Springfield", criteria=make_criteria(commutes=[tight]))
    db_session.add(search)
    db_session.commit()
    check(db_session, search, "sweep", FakeSource([make_listing("a")]), FakeRouter())
    a = row_for(db_session, search, "a")
    a.status = Status.favorited.value
    # As stored before "failed" existed.
    a.breakdown = [
        {k: v for k, v in item.items() if k != "failed"} for item in a.breakdown
    ]
    db_session.commit()

    rescore_search(db_session, search.id, FakeRouter(), T1)

    db_session.refresh(a)
    item = next(i for i in a.breakdown if i["key"] == f"commute:{COMMUTE}")
    assert item["mode"] == "dealbreaker" and item["failed"] is True
    assert a.passed is False


def test_checks_record_the_location_that_returned_each_home(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    check(db_session, search, "sweep", source, FakeRouter())
    assert row_for(db_session, search, "a").location == "Springfield, IL"

    source.location_of = {"a": "Chatham, IL"}
    check(db_session, search, "quick", source, FakeRouter(), now=T1)
    assert row_for(db_session, search, "a").location == "Chatham, IL"


def test_incomplete_sweep_sets_a_warning_until_a_complete_one(db_session):
    search = make_search(db_session)
    source = FakeSource([make_listing("a")])
    source.incomplete = [
        ("Springfield, IL", "no homes returned"),
        ("Chatham, IL", "result limit reached"),
    ]
    check(db_session, search, "sweep", source, FakeRouter())
    db_session.refresh(search)
    assert search.last_warning == (
        "Some areas returned incomplete results: Springfield, IL "
        "(no homes returned); Chatham, IL (result limit reached)"
    )
    assert search.last_error is None

    source.incomplete = []
    check(db_session, search, "quick", source, FakeRouter(), now=T1)
    db_session.refresh(search)
    assert search.last_warning is not None  # only sweeps decide

    check(db_session, search, "sweep", source, FakeRouter(), now=T2)
    db_session.refresh(search)
    assert search.last_warning is None
