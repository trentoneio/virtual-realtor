from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from realtor.db.models import (
    CommuteCache,
    Job,
    ListingRow,
    PriceHistory,
    Search,
    SearchListing,
)
from realtor.domain.listing import HomeType, Listing
from realtor.domain.statuses import Status

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def make_listing(**overrides) -> Listing:
    base = Listing(
        source_id="rdc-1",
        address="1 Main St, Springfield, IL 62701",
        price=400_000,
        beds=3,
        baths=2.5,
        sqft=1800,
        lot_sqft=6000,
        year_built=1995,
        stories=2,
        parking_spaces=2,
        hoa_monthly=None,
        home_type=HomeType.house,
        description="Nice",
        lat=39.8,
        lon=-89.6,
        photo_url="http://x/p.jpg",
        url="http://x/1",
        annual_tax=5000.0,
    )
    return replace(base, **overrides)


def make_search(session, name="s1") -> Search:
    search = Search(name=name, criteria={})
    session.add(search)
    session.flush()
    return search


def test_upsert_returns_previous_price_and_records_history(db_session):
    row, previous = ListingRow.upsert(db_session, make_listing(), T0)
    assert previous is None
    assert row.first_seen_at == T0

    row2, previous = ListingRow.upsert(
        db_session, make_listing(price=380_000), T1
    )
    assert row2.id == row.id
    assert previous == 400_000
    assert row2.last_seen_at == T1
    assert row2.first_seen_at == T0

    # Unchanged price adds no history row.
    ListingRow.upsert(db_session, make_listing(price=380_000), T1)
    db_session.flush()
    prices = db_session.scalars(
        select(PriceHistory.price).order_by(PriceHistory.id)
    ).all()
    assert prices == [400_000, 380_000]
    assert row2.to_listing() == make_listing(price=380_000)


def test_search_delete_cascades(db_session):
    search = make_search(db_session)
    row, _ = ListingRow.upsert(db_session, make_listing(), T0)
    db_session.add(SearchListing(search_id=search.id, listing_id=row.id,
                                 first_seen_at=T0))
    db_session.add(Job(search_id=search.id, kind="quick"))
    db_session.commit()

    db_session.delete(search)
    db_session.commit()

    assert db_session.scalar(select(func.count()).select_from(SearchListing)) == 0
    assert db_session.scalar(select(func.count()).select_from(Job)) == 0
    assert db_session.scalar(select(func.count()).select_from(ListingRow)) == 1


def test_tracking_round_trip(db_session):
    search = make_search(db_session)
    row, _ = ListingRow.upsert(db_session, make_listing(), T0)
    sl = SearchListing(search_id=search.id, listing_id=row.id, first_seen_at=T0)
    db_session.add(sl)
    db_session.commit()
    db_session.refresh(sl)

    t = sl.tracking()
    assert t.status == Status.new
    assert not t.resurfaced and not t.off_market

    t.status = Status.ruled_out
    t.baseline_price = 400_000
    t.price_drop_amount = 20_000
    t.price_drop_at = T1
    t.resurfaced = True
    t.off_market = True
    sl.apply_tracking(t)
    db_session.commit()
    db_session.refresh(sl)

    assert sl.tracking() == t
    assert sl.status == "ruled_out"


def test_commute_cache_unique(db_session):
    row, _ = ListingRow.upsert(db_session, make_listing(), T0)
    kwargs = dict(listing_id=row.id, dest_lat=1.0, dest_lon=2.0,
                  travel_mode="drive", raw_minutes=12.5, computed_at=T0)
    db_session.add(CommuteCache(**kwargs))
    db_session.commit()

    db_session.add(CommuteCache(**kwargs))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    db_session.add(CommuteCache(**{**kwargs, "travel_mode": "walk"}))
    db_session.commit()


def test_datetimes_are_utc(db_session):
    search = make_search(db_session)
    job = Job(search_id=search.id, kind="quick")
    db_session.add(job)
    db_session.commit()
    db_session.refresh(search)
    db_session.refresh(job)
    assert search.created_at.utcoffset() == timedelta(0)
    assert job.created_at.utcoffset() == timedelta(0)
