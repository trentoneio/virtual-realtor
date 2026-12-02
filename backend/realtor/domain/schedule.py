"""Check scheduling rules (pure, no I/O)."""

import math
from datetime import datetime, timedelta
from typing import Literal

MIN_QUICK_HOURS = 1
MIN_SWEEP_HOURS = 24


def due_check(
    last_quick_at: datetime | None,
    last_sweep_at: datetime | None,
    quick_hours: int,
    sweep_hours: int,
    now: datetime,
) -> Literal["sweep", "quick"] | None:
    """Which check is due now; a missing timestamp means never run."""
    if last_sweep_at is None or now >= last_sweep_at + timedelta(hours=sweep_hours):
        return "sweep"
    latest = max(t for t in (last_quick_at, last_sweep_at) if t is not None)
    if now >= latest + timedelta(hours=quick_hours):
        return "quick"
    return None


def quick_window_hours(last_check_at: datetime, now: datetime) -> int:
    """Hours to look back: time since the last check, rounded up, plus 1."""
    hours = (now - last_check_at).total_seconds() / 3600
    return math.ceil(hours) + 1
