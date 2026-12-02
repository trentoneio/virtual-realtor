from datetime import datetime, timedelta, timezone

from realtor.domain.schedule import due_check, quick_window_hours

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def ago(hours: float) -> datetime:
    return NOW - timedelta(hours=hours)


def test_never_swept_is_sweep():
    assert due_check(ago(1), None, 4, 24, NOW) == "sweep"


def test_sweep_due_after_interval():
    assert due_check(ago(1), ago(25), 4, 24, NOW) == "sweep"


def test_quick_due_after_interval():
    assert due_check(ago(5), ago(10), 4, 24, NOW) == "quick"


def test_quick_measured_from_latest_of_quick_and_sweep():
    assert due_check(ago(10), ago(2), 4, 24, NOW) is None


def test_never_quick_uses_sweep_time():
    assert due_check(None, ago(5), 4, 24, NOW) == "quick"


def test_nothing_due():
    assert due_check(ago(1), ago(2), 4, 24, NOW) is None


def test_quick_window_rounds_up_with_margin():
    assert quick_window_hours(NOW - timedelta(hours=2.2), NOW) == 4
