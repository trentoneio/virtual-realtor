from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from realtor.domain.criteria import Criteria
from realtor.domain.schedule import MIN_QUICK_HOURS, MIN_SWEEP_HOURS


class SearchIn(BaseModel):
    name: str = Field(min_length=1)
    criteria: Criteria
    quick_interval_hours: int = Field(default=4, ge=MIN_QUICK_HOURS)
    sweep_interval_hours: int = Field(default=24, ge=MIN_SWEEP_HOURS)
    ntfy_topic: str | None = None
    email_to: str | None = None
    price_drop_threshold: int = Field(default=0, ge=0)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v

    @field_validator("ntfy_topic", "email_to")
    @classmethod
    def _blank_to_none(cls, v: str | None) -> str | None:
        return (v.strip() if v else v) or None


class GeocodeIn(BaseModel):
    address: str = Field(min_length=1)


class GeocodeOut(BaseModel):
    lat: float
    lon: float
    label: str


class CheckOut(BaseModel):
    job_id: int


class SearchOut(SearchIn):
    id: int
    last_quick_at: datetime | None
    last_sweep_at: datetime | None
    next_check_at: datetime
    last_error: str | None
    last_warning: str | None  # last sweep was incomplete (not an error)
    check_running: bool


class PaymentOut(BaseModel):
    total: float
    principal_interest: float
    tax: float
    insurance: float
    pmi: float
    hoa: float


class BreakdownOut(BaseModel):
    key: str
    label: str
    value: float | str | None
    sub_score: float | None
    weight: int
    ignored: bool
    mode: Literal["dealbreaker", "preference", "bonus"]
    # None for rows stored before "failed" existed: unknown, never a pass.
    # The worker rescores such searches when it starts.
    failed: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def _infer_legacy_mode(cls, data):
        # Rows scored before "mode" was stored: dealbreakers had weight 0
        # and no sub-score.
        if isinstance(data, dict) and "mode" not in data:
            legacy = data.get("weight") == 0 and data.get("sub_score") is None
            data = {**data, "mode": "dealbreaker" if legacy else "preference"}
        return data


class CommuteOut(BaseModel):
    label: str
    minutes: float | None
    estimated: bool
    padded: bool


class TagOut(BaseModel):
    kind: Literal["new", "price_drop", "resurfaced", "off_market"]
    amount: int | None = None


class ListingOut(BaseModel):
    listing_id: int
    address: str
    price: int | None
    payment: PaymentOut | None
    beds: float | None
    baths: float | None
    sqft: int | None
    home_type: str | None
    photo_url: str | None
    url: str | None
    lat: float | None
    lon: float | None
    score: float | None
    breakdown: list[BreakdownOut]
    notes: list[str]
    commutes: list[CommuteOut]
    status: str
    off_market: bool
    tags: list[TagOut]


class TabCounts(BaseModel):
    new: int
    all: int
    shortlist: int
    ruled_out: int


class ListingsOut(BaseModel):
    counts: TabCounts
    listings: list[ListingOut]  # the requested page only
    page: int  # 1-based; a page past the end is clamped to the last
    page_size: int
    total: int  # homes in the requested tab, plus any kept ones


class StatusIn(BaseModel):
    status: Literal["seen", "favorited", "ruled_out"]


class MarkSeenOut(BaseModel):
    updated: int
