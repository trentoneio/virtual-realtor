from datetime import datetime, timedelta, timezone

from realtor.domain.schedule import due_check, next_check_at, quick_window_hours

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


class FakeSearch:
    def __init__(self, quick=None, sweep=None, error=None, qh=4, sh=24):
        self.last_quick_at = quick
        self.last_sweep_at = sweep
        self.last_error_at = error
        self.quick_interval_hours = qh
        self.sweep_interval_hours = sh


def test_next_check_never_swept_is_now():
    assert next_check_at(FakeSearch(), NOW) == NOW


def test_next_check_sweep_due_is_last_sweep_plus_interval():
    s = FakeSearch(quick=ago(1), sweep=ago(30))
    assert next_check_at(s, NOW) == ago(30) + timedelta(hours=24)


def test_next_check_quick_from_latest_check():
    s = FakeSearch(quick=ago(1), sweep=ago(10))
    assert next_check_at(s, NOW) == ago(1) + timedelta(hours=4)


def test_next_check_never_quick_uses_sweep():
    s = FakeSearch(sweep=ago(2))
    assert next_check_at(s, NOW) == ago(2) + timedelta(hours=4)


def test_next_check_recent_error_backs_off():
    s = FakeSearch(quick=ago(10), sweep=ago(10), error=ago(1))
    assert next_check_at(s, NOW) == ago(1) + timedelta(hours=4)


def test_next_check_old_error_ignored():
    s = FakeSearch(quick=ago(10), sweep=ago(10), error=ago(5))
    assert next_check_at(s, NOW) == ago(10) + timedelta(hours=4)
