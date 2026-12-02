from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
)

from realtor.domain.listing import HomeType, Listing
from realtor.domain.statuses import Status, Tracking

TZ = DateTime(timezone=True)

# Listing fields copied verbatim between Listing and ListingRow.
_LISTING_FIELDS = (
    "address",
    "price",
    "beds",
    "baths",
    "sqft",
    "lot_sqft",
    "year_built",
    "stories",
    "parking_spaces",
    "hoa_monthly",
    "description",
    "lat",
    "lon",
    "photo_url",
    "url",
    "annual_tax",
)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Search(Base):
    __tablename__ = "searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONB)
    quick_interval_hours: Mapped[int] = mapped_column(Integer, default=4)
    sweep_interval_hours: Mapped[int] = mapped_column(Integer, default=24)
    ntfy_topic: Mapped[str | None] = mapped_column(String)
    email_to: Mapped[str | None] = mapped_column(String)
    price_drop_threshold: Mapped[int] = mapped_column(Integer, default=0)
    last_quick_at: Mapped[datetime | None] = mapped_column(TZ)
    last_sweep_at: Mapped[datetime | None] = mapped_column(TZ)
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None] = mapped_column(TZ)
    # Set by a sweep whose result was incomplete; cleared by a complete one.
    last_warning: Mapped[str | None] = mapped_column(Text)
    # Locations changed: the next sweep re-baselines (see services.check).
    rebaseline_pending: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    created_at: Mapped[datetime] = mapped_column(TZ, default=utcnow)

    search_listings: Mapped[list["SearchListing"]] = relationship(
        back_populates="search",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    jobs: Mapped[list["Job"]] = relationship(
        back_populates="search",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ListingRow(Base):
    __tablename__ = "listings"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[str] = mapped_column(String, unique=True)
    address: Mapped[str] = mapped_column(String)
    price: Mapped[int | None] = mapped_column(BigInteger)
    beds: Mapped[float | None] = mapped_column(Float)
    baths: Mapped[float | None] = mapped_column(Float)
    sqft: Mapped[int | None] = mapped_column(Integer)
    lot_sqft: Mapped[int | None] = mapped_column(Integer)
    year_built: Mapped[int | None] = mapped_column(Integer)
    stories: Mapped[int | None] = mapped_column(Integer)
    parking_spaces: Mapped[int | None] = mapped_column(Integer)
    hoa_monthly: Mapped[float | None] = mapped_column(Float)
    home_type: Mapped[str | None] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[float | None] = mapped_column(Float)
    lon: Mapped[float | None] = mapped_column(Float)
    photo_url: Mapped[str | None] = mapped_column(String)
    url: Mapped[str | None] = mapped_column(String)
    annual_tax: Mapped[float | None] = mapped_column(Float)
    first_seen_at: Mapped[datetime] = mapped_column(TZ)
    last_seen_at: Mapped[datetime] = mapped_column(TZ)

    def to_listing(self) -> Listing:
        values = {f: getattr(self, f) for f in _LISTING_FIELDS}
        return Listing(
            source_id=self.source_id,
            home_type=HomeType(self.home_type) if self.home_type else None,
            **values,
        )

    @classmethod
    def upsert(
        cls, session: Session, listing: Listing, now: datetime
    ) -> tuple["ListingRow", int | None]:
        """Insert or update from `listing`.

        Returns the row and the previously stored price (None when the
        row is new or its price was unknown). A PriceHistory row is
        added on first sight and whenever the price changes.
        """
        row = session.scalar(
            select(cls).where(cls.source_id == listing.source_id)
        )
        home_type = str(listing.home_type) if listing.home_type else None
        if row is None:
            row = cls(
                source_id=listing.source_id,
                home_type=home_type,
                first_seen_at=now,
                last_seen_at=now,
                **{f: getattr(listing, f) for f in _LISTING_FIELDS},
            )
            session.add(row)
            session.flush()
            if listing.price is not None:
                session.add(
                    PriceHistory(
                        listing_id=row.id,
                        price=listing.price,
                        observed_at=now,
                    )
                )
            return row, None
        previous = row.price
        for f in _LISTING_FIELDS:
            setattr(row, f, getattr(listing, f))
        row.home_type = home_type
        row.last_seen_at = now
        if listing.price is not None and listing.price != previous:
            session.add(
                PriceHistory(
                    listing_id=row.id, price=listing.price, observed_at=now
                )
            )
        return row, previous


class PriceHistory(Base):
    __tablename__ = "price_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id", ondelete="CASCADE"), index=True
    )
    price: Mapped[int] = mapped_column(BigInteger)
    observed_at: Mapped[datetime] = mapped_column(TZ)


class SearchListing(Base):
    __tablename__ = "search_listings"

    search_id: Mapped[int] = mapped_column(
        ForeignKey("searches.id", ondelete="CASCADE"), primary_key=True
    )
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String, default=Status.new.value)
    baseline_price: Mapped[int | None] = mapped_column(BigInteger)
    # Price this search last saw; drops are detected per search against it.
    last_price: Mapped[int | None] = mapped_column(BigInteger)
    price_drop_amount: Mapped[int | None] = mapped_column(BigInteger)
    price_drop_at: Mapped[datetime | None] = mapped_column(TZ)
    resurfaced: Mapped[bool] = mapped_column(Boolean, default=False)
    off_market: Mapped[bool] = mapped_column(Boolean, default=False)
    # Kept favorite/rule-out whose location was removed from the search:
    # sweeps no longer return it, which must not mean off market.
    out_of_area: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
    # Consecutive full sweeps that did not return the home; it is off
    # market from the second (see services.check). Reset when seen.
    missed_sweeps: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    # Search location that last returned the home (first in the search's
    # order when several did); None for rows from before it was kept.
    location: Mapped[str | None] = mapped_column(String)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[float | None] = mapped_column(Float)
    breakdown: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    notes: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    payment: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # list of {label, minutes, estimated, padded}
    commutes: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(TZ)
    last_sweep_seen_at: Mapped[datetime | None] = mapped_column(TZ)

    search: Mapped[Search] = relationship(back_populates="search_listings")
    listing: Mapped[ListingRow] = relationship()

    def tracking(self) -> Tracking:
        return Tracking(
            status=Status(self.status),
            baseline_price=self.baseline_price,
            price_drop_amount=self.price_drop_amount,
            price_drop_at=self.price_drop_at,
            resurfaced=bool(self.resurfaced),
            off_market=bool(self.off_market),
        )

    def apply_tracking(self, t: Tracking) -> None:
        self.status = t.status.value
        self.baseline_price = t.baseline_price
        self.price_drop_amount = t.price_drop_amount
        self.price_drop_at = t.price_drop_at
        self.resurfaced = t.resurfaced
        self.off_market = t.off_market


class CommuteCache(Base):
    """Successful routing results only."""

    __tablename__ = "commute_cache"
    __table_args__ = (
        UniqueConstraint("listing_id", "dest_lat", "dest_lon", "travel_mode"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id", ondelete="CASCADE")
    )
    dest_lat: Mapped[float] = mapped_column(Float)
    dest_lon: Mapped[float] = mapped_column(Float)
    travel_mode: Mapped[str] = mapped_column(String)
    raw_minutes: Mapped[float] = mapped_column(Float)
    computed_at: Mapped[datetime] = mapped_column(TZ)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    search_id: Mapped[int] = mapped_column(
        ForeignKey("searches.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String)  # quick | sweep | rescore
    status: Mapped[str] = mapped_column(String, default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TZ, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(TZ)
    finished_at: Mapped[datetime | None] = mapped_column(TZ)

    search: Mapped[Search] = relationship(back_populates="jobs")


class AuthSession(Base):
    """A signed-in browser. Only a SHA-256 hash of the cookie token is kept."""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # created_at of the user.json the session was issued for; a deleted or
    # re-created account no longer matches, which ends the session.
    user_created_at: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(TZ, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(TZ, index=True)
    last_seen: Mapped[datetime] = mapped_column(TZ, default=utcnow)
