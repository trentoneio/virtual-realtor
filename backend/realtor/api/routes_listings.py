from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from realtor.api.routes_searches import _get_or_404, get_session
from realtor.api.schemas import (
    ListingOut,
    ListingsOut,
    MarkSeenOut,
    StatusIn,
    TabCounts,
    TagOut,
)
from realtor.db.models import SearchListing, utcnow
from realtor.domain.statuses import Status, price_tag, set_status

router = APIRouter()

Tab = Literal["new", "all", "shortlist", "ruled_out"]
TABS: tuple[Tab, ...] = ("new", "all", "shortlist", "ruled_out")
NOT_IN_SEARCH = "Home not found in this search."
PAGE_SIZE = 10
MAX_PAGE_SIZE = 50
MAX_KEEP = 500
# Comma-separated ids of at most 10 digits each (count checked apart:
# a bounded repeat of 500 makes too large a regex).
KEEP_PATTERN = r"^(\d{1,10}(,\d{1,10})*)?$"
TOO_MANY_KEPT = f"keep lists at most {MAX_KEEP} homes."


def get_now() -> datetime:
    return utcnow()


def _in_tab(sl: SearchListing, tab: Tab) -> bool:
    if tab == "new":
        return sl.passed and sl.status == Status.new and not sl.off_market
    if tab == "all":
        return (
            sl.passed and sl.status != Status.ruled_out and not sl.off_market
        )
    if tab == "shortlist":
        return sl.status == Status.favorited
    return sl.status == Status.ruled_out


def _since_ruled_out(sl: SearchListing) -> int | None:
    """Total drop since the rule-out, not the latest step drop."""
    price = sl.listing.price
    if sl.baseline_price is not None and price is not None:
        return sl.baseline_price - price
    return sl.price_drop_amount


def _tags(sl: SearchListing, now: datetime) -> list[TagOut]:
    tags: list[TagOut] = []
    if sl.status == Status.new:
        tags.append(TagOut(kind="new"))
    if sl.resurfaced:
        tags.append(TagOut(kind="resurfaced", amount=_since_ruled_out(sl)))
    else:
        drop = price_tag(sl.tracking(), now)
        if drop is not None:
            tags.append(TagOut(kind="price_drop", amount=drop))
    if sl.off_market:
        tags.append(TagOut(kind="off_market"))
    return tags


def _out(sl: SearchListing, now: datetime) -> ListingOut:
    row = sl.listing
    return ListingOut(
        listing_id=sl.listing_id,
        address=row.address,
        price=row.price,
        payment=sl.payment,  # type: ignore[arg-type]
        beds=row.beds,
        baths=row.baths,
        sqft=row.sqft,
        home_type=row.home_type,
        photo_url=row.photo_url,
        url=row.url,
        lat=row.lat,
        lon=row.lon,
        score=sl.score,
        breakdown=sl.breakdown or [],  # type: ignore[arg-type]
        notes=sl.notes or [],
        commutes=sl.commutes or [],  # type: ignore[arg-type]
        status=sl.status,
        off_market=sl.off_market,
        tags=_tags(sl, now),
    )


def _sort_key(sl: SearchListing) -> tuple:
    """Score desc with unscored last, then price asc (unknown last)."""
    price = sl.listing.price
    return (
        sl.score is None,
        -(sl.score or 0.0),
        price is None,
        price or 0,
    )


@router.get("/api/searches/{search_id}/listings", response_model=ListingsOut)
def list_listings(
    search_id: int,
    tab: Tab = "new",
    page: int = Query(1, ge=1),
    page_size: int = Query(PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    keep: str = Query("", pattern=KEEP_PATTERN),
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    """One page of a tab, best first; a page past the end is the last.

    `keep` lists homes (comma-separated ids) whose status the client
    changed while viewing this tab: they stay in its list and total as
    if they still matched, so later pages do not shift. The tab counts
    stay true.
    """
    _get_or_404(session, search_id)
    rows = session.scalars(
        select(SearchListing)
        .where(SearchListing.search_id == search_id)
        .options(joinedload(SearchListing.listing))
    ).all()
    counts = TabCounts(**{t: sum(_in_tab(r, t) for r in rows) for t in TABS})
    kept_ids = [int(i) for i in keep.split(",") if i]
    if len(kept_ids) > MAX_KEEP:
        raise HTTPException(422, TOO_MANY_KEPT)
    kept = set(kept_ids)
    shown = sorted(
        (r for r in rows if _in_tab(r, tab) or r.listing_id in kept),
        key=_sort_key,
    )
    last_page = max(1, -(-len(shown) // page_size))
    page = min(page, last_page)
    start = (page - 1) * page_size
    return ListingsOut(
        counts=counts,
        listings=[_out(r, now) for r in shown[start : start + page_size]],
        page=page,
        page_size=page_size,
        total=len(shown),
    )


@router.post(
    "/api/searches/{search_id}/listings/{listing_id}/status",
    response_model=ListingOut,
)
def set_listing_status(
    search_id: int,
    listing_id: int,
    body: StatusIn,
    session: Session = Depends(get_session),
    now: datetime = Depends(get_now),
):
    _get_or_404(session, search_id)
    sl = session.get(SearchListing, (search_id, listing_id))
    if sl is None:
        raise HTTPException(404, NOT_IN_SEARCH)
    t = sl.tracking()
    set_status(t, Status(body.status), sl.listing.price)
    sl.apply_tracking(t)
    session.commit()
    return _out(sl, now)


@router.post(
    "/api/searches/{search_id}/mark-all-seen", response_model=MarkSeenOut
)
def mark_all_seen(search_id: int, session: Session = Depends(get_session)):
    _get_or_404(session, search_id)
    rows = session.scalars(
        select(SearchListing)
        .where(
            SearchListing.search_id == search_id,
            SearchListing.status == Status.new.value,
            SearchListing.passed.is_(True),
            SearchListing.off_market.is_(False),
        )
        .options(joinedload(SearchListing.listing))
    ).all()
    for sl in rows:
        t = sl.tracking()
        set_status(t, Status.seen, sl.listing.price)
        sl.apply_tracking(t)
    session.commit()
    return MarkSeenOut(updated=len(rows))
