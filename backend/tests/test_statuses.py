from datetime import datetime, timedelta, timezone

from realtor.domain.statuses import (
    PriceEvent,
    Status,
    Tracking,
    apply_price,
    price_tag,
    rule_out,
    set_status,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def make(status=Status.new, baseline=None) -> Tracking:
    return Tracking(
        status=status,
        baseline_price=baseline,
        price_drop_amount=None,
        price_drop_at=None,
        resurfaced=False,
        off_market=False,
    )


def test_resurfaces_when_drop_exceeds_threshold():
    t = make(Status.ruled_out, 400_000)
    ev = apply_price(t, 400_000, 385_000, 10_000, NOW)
    assert ev == PriceEvent("resurfaced", 15_000)
    assert t.status == Status.new
    assert t.resurfaced is True
    assert t.price_drop_amount == 15_000
    assert t.price_drop_at == NOW


def test_cumulative_small_cuts_resurface():
    t = make(Status.ruled_out, 400_000)
    first = apply_price(t, 400_000, 395_000, 10_000, NOW)
    assert first == PriceEvent("drop", 5_000)
    assert t.status == Status.ruled_out
    second = apply_price(t, 395_000, 389_000, 10_000, NOW)
    assert second == PriceEvent("resurfaced", 11_000)
    assert t.status == Status.new


def test_threshold_zero_disables():
    t = make(Status.ruled_out, 400_000)
    ev = apply_price(t, 400_000, 100_000, 0, NOW)
    assert ev is not None and ev.kind == "drop"
    assert t.status == Status.ruled_out
    assert t.resurfaced is False


def test_rule_out_again_resets_baseline():
    t = make(Status.ruled_out, 400_000)
    apply_price(t, 400_000, 385_000, 10_000, NOW)
    rule_out(t, 385_000)
    assert t.baseline_price == 385_000
    assert t.status == Status.ruled_out
    assert t.resurfaced is False


def test_favorite_drop_event():
    t = make(Status.favorited)
    assert apply_price(t, 300_000, 290_000, 10_000, NOW) == PriceEvent(
        "favorite_drop", 10_000
    )


def test_price_tag_expires_after_14_days():
    t = make()
    apply_price(t, 300_000, 290_000, 0, NOW)
    assert price_tag(t, NOW + timedelta(days=13)) == 10_000
    assert price_tag(t, NOW + timedelta(days=15)) is None


def test_price_increase_no_event():
    t = make()
    assert apply_price(t, 300_000, 310_000, 10_000, NOW) is None
    assert t.price_drop_amount is None


def test_missing_prices_change_nothing():
    t = make(Status.ruled_out, 400_000)
    assert apply_price(t, None, 300_000, 10_000, NOW) is None
    assert apply_price(t, 400_000, None, 10_000, NOW) is None
    assert t.status == Status.ruled_out


def test_set_status_clears_resurfaced_and_rules_out():
    t = make()
    t.resurfaced = True
    set_status(t, Status.seen, 300_000)
    assert t.status == Status.seen and t.resurfaced is False
    set_status(t, Status.ruled_out, 300_000)
    assert t.baseline_price == 300_000
