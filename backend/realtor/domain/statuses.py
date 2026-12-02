"""Listing status and price-drop rules (pure, no I/O)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

PRICE_TAG_DAYS = 14


class Status(StrEnum):
    new = "new"
    seen = "seen"
    favorited = "favorited"
    ruled_out = "ruled_out"


@dataclass
class Tracking:
    """Per-listing tracking state; mirrors the database row."""

    status: Status
    baseline_price: int | None
    price_drop_amount: int | None
    price_drop_at: datetime | None
    resurfaced: bool
    off_market: bool


@dataclass
class PriceEvent:
    kind: Literal["resurfaced", "favorite_drop", "drop"]
    amount: int


def apply_price(
    t: Tracking,
    old_price: int | None,
    new_price: int | None,
    threshold: int,
    now: datetime,
) -> PriceEvent | None:
    """Update `t` for a price observation and return the event, if any."""
    if old_price is None or new_price is None:
        return None
    if (
        t.status == Status.ruled_out
        and threshold > 0
        and t.baseline_price is not None
        and t.baseline_price - new_price > threshold
    ):
        t.status = Status.new
        t.resurfaced = True
        t.price_drop_amount = t.baseline_price - new_price
        t.price_drop_at = now
        return PriceEvent("resurfaced", t.price_drop_amount)
    if new_price < old_price:
        t.price_drop_amount = old_price - new_price
        t.price_drop_at = now
        kind = "favorite_drop" if t.status == Status.favorited else "drop"
        return PriceEvent(kind, t.price_drop_amount)
    return None


def rule_out(t: Tracking, current_price: int | None) -> None:
    t.status = Status.ruled_out
    t.baseline_price = current_price
    t.resurfaced = False


def set_status(t: Tracking, status: Status, current_price: int | None) -> None:
    if status == Status.ruled_out:
        rule_out(t, current_price)
        return
    t.status = status
    t.resurfaced = False


def price_tag(t: Tracking, now: datetime) -> int | None:
    """Drop amount to display, while the drop is within PRICE_TAG_DAYS."""
    if t.price_drop_at is None or t.price_drop_amount is None:
        return None
    if now - t.price_drop_at <= timedelta(days=PRICE_TAG_DAYS):
        return t.price_drop_amount
    return None
