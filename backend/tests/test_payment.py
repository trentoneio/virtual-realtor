from dataclasses import replace

import pytest

from realtor.domain.criteria import Finance
from realtor.domain.listing import Listing
from realtor.domain.payment import estimate_payment


def make_listing(**kw):
    base = dict(
        source_id="1",
        address="1 Main St",
        price=400_000,
        beds=3,
        baths=2,
        sqft=1800,
        lot_sqft=None,
        year_built=2000,
        stories=None,
        parking_spaces=None,
        hoa_monthly=None,
        home_type=None,
        description=None,
        lat=None,
        lon=None,
        photo_url=None,
        url=None,
        annual_tax=None,
    )
    base.update(kw)
    return Listing(**base)


def make_finance(**kw):
    base = dict(
        down_payment_percent=20,
        interest_rate_percent=6.5,
        term_years=30,
        property_tax_rate_percent=1.0,
        insurance_annual=1500,
        pmi_rate_percent=0.5,
    )
    base.update(kw)
    return Finance(**base)


def test_standard_30yr():
    p = estimate_payment(make_listing(), make_finance())
    assert p.principal_interest == pytest.approx(2022.62, abs=0.01)
    assert p.tax == pytest.approx(333.33, abs=0.01)
    assert p.insurance == 125
    assert p.pmi == 0
    assert p.hoa == 0
    assert p.total == pytest.approx(2480.95, abs=0.02)


def test_pmi_below_20_percent():
    p = estimate_payment(make_listing(), make_finance(down_payment_percent=10))
    assert p.pmi == pytest.approx(150.0)


def test_no_pmi_at_exactly_20_percent_despite_float_rounding():
    p = estimate_payment(make_listing(price=300_001), make_finance())
    assert p.pmi == 0


def test_listing_tax_overrides_rate():
    p = estimate_payment(make_listing(annual_tax=6000), make_finance())
    assert p.tax == 500


def test_hoa_added():
    base = estimate_payment(make_listing(), make_finance())
    p = estimate_payment(make_listing(hoa_monthly=250), make_finance())
    assert p.hoa == 250
    assert p.total == pytest.approx(base.total + 250)


def test_zero_interest():
    p = estimate_payment(make_listing(), make_finance(interest_rate_percent=0))
    assert p.principal_interest == pytest.approx(320_000 / 360)


def test_down_payment_amount_clamped_to_price():
    finance = make_finance(down_payment_percent=None, down_payment_amount=900_000)
    p = estimate_payment(make_listing(), finance)
    assert p.principal_interest == 0
    assert p.pmi == 0


def test_no_price_returns_none():
    assert estimate_payment(make_listing(price=None), make_finance()) is None
    assert estimate_payment(replace(make_listing(), price=0), make_finance()) is None
