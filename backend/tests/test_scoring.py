import pytest

from realtor.domain.criteria import (
    Commute,
    Criteria,
    Direction,
    Finance,
    HomeTypeCriterion,
    KeywordCriterion,
    Mode,
    NumericCriterion,
)
from realtor.domain.listing import HomeType, Listing
from realtor.domain.scoring import passes_known_dealbreakers, score_listing, sub_score


def make_listing(**kw) -> Listing:
    base = dict(
        source_id="1", address="1 Main St", price=300_000, beds=3, baths=2,
        sqft=1800, lot_sqft=5000, year_built=1990, stories=2,
        parking_spaces=2, hoa_monthly=50.0, home_type=HomeType.house,
        description="Nice home", lat=1.0, lon=2.0, photo_url=None, url=None,
        annual_tax=None,
    )
    base.update(kw)
    return Listing(**base)


def make_criteria(**kw) -> Criteria:
    return Criteria(
        locations=["Denver, CO"],
        finance=Finance(down_payment_percent=20),
        **kw,
    )


def pref(ideal, ok, importance=3, direction=Direction.lower):
    return NumericCriterion(
        mode=Mode.preference, ideal=ideal, still_ok=ok,
        importance=importance, direction=direction,
    )


def dealbreaker(ok, direction=Direction.lower):
    return NumericCriterion(mode=Mode.dealbreaker, still_ok=ok, direction=direction)


def commute(label="Alex → office", criterion=None):
    return Commute(
        label=label, address="x", lat=0, lon=0, travel_mode="drive",
        criterion=criterion or pref(20, 40),
    )


def test_sub_score_lower_better():
    f = lambda v: sub_score(v, 20, 40, Direction.lower)
    assert [f(15), f(20), f(30), f(40), f(50)] == [1.0, 1.0, 0.5, 0.0, 0.0]


def test_sub_score_higher_better():
    f = lambda v: sub_score(v, 4, 2, Direction.higher)
    assert [f(3), f(5), f(1)] == [0.5, 1.0, 0.0]


def test_sub_score_step_when_equal():
    assert sub_score(3, 3, 3, Direction.higher) == 1.0
    assert sub_score(2, 3, 3, Direction.higher) == 0.0
    assert sub_score(4, 3, 3, Direction.lower) == 0.0
    assert sub_score(3, 3, 3, Direction.lower) == 1.0


def test_weighted_average():
    c = make_criteria(
        price=pref(300_000, 400_000, importance=5),
        beds=pref(5, 4, importance=1, direction=Direction.higher),
    )
    r = score_listing(make_listing(beds=3), c, None, {})
    assert r.passed and r.score == 81.7  # 0.98 * 83.3, no price edge


def test_dealbreaker_known_fail_filters():
    c = make_criteria(price=dealbreaker(400_000))
    r = score_listing(make_listing(price=410_000), c, None, {})
    assert r.passed is False
    assert passes_known_dealbreakers(make_listing(price=410_000), c, None) is False
    assert passes_known_dealbreakers(make_listing(price=390_000), c, None) is True


def test_missing_preference_ignored_with_note():
    c = make_criteria(
        price=pref(300_000, 400_000),
        lot_sqft=pref(5000, 2000, direction=Direction.higher),
    )
    r = score_listing(make_listing(lot_sqft=None), c, None, {})
    assert r.score == 98.0
    assert r.notes == ["⚠ Lot size not listed: ignored in this score"]
    item = next(i for i in r.breakdown if i.key == "lot_sqft")
    assert item.ignored and item.sub_score is None


def test_missing_dealbreaker_kept_with_note():
    c = make_criteria(max_hoa=dealbreaker(200))
    r = score_listing(make_listing(hoa_monthly=None), c, None, {})
    assert r.passed is True
    assert r.notes == ["⚠ Couldn't verify dealbreaker: HOA"]


def test_zero_price_is_missing():
    c = make_criteria(price=pref(300_000, 400_000))
    r = score_listing(make_listing(price=0), c, None, {})
    assert r.score is None
    assert r.notes == ["⚠ Price not listed: ignored in this score"]
    assert r.breakdown[0].ignored


def test_unscored_when_no_preference_data():
    c = make_criteria(sqft=pref(2000, 1000, direction=Direction.higher))
    assert score_listing(make_listing(sqft=None), c, None, {}).score is None
    assert score_listing(make_listing(), make_criteria(), None, {}).score is None


def test_commute_unavailable_is_missing():
    c = make_criteria(commutes=[commute()])
    r = score_listing(make_listing(), c, None, {"Alex → office": None})
    assert r.notes == ["⚠ Commute (Alex → office) not listed: ignored in this score"]
    assert r.score is None


def test_commute_scored_and_dealbreaker():
    c = make_criteria(commutes=[commute()])
    r = score_listing(make_listing(), c, None, {"Alex → office": 30})
    assert r.score == 50.0
    c = make_criteria(commutes=[commute(criterion=dealbreaker(40))])
    assert score_listing(make_listing(), c, None, {"Alex → office": 45}).passed is False
    r = score_listing(make_listing(), c, None, {"Alex → office": None})
    assert r.passed and r.notes == [
        "⚠ Couldn't verify dealbreaker: Commute (Alex → office)"
    ]


def test_home_type_and_keyword():
    c = make_criteria(
        home_type=HomeTypeCriterion(
            mode=Mode.preference, accepted=[HomeType.townhome]
        ),
        keywords=[KeywordCriterion(keyword="basement", mode=Mode.preference)],
    )
    r = score_listing(make_listing(description="Finished BASEMENT"), c, None, {})
    by_key = {i.key: i for i in r.breakdown}
    assert by_key["home_type"].sub_score == 0.0
    assert by_key["keyword:basement"].sub_score == 1.0
    assert r.score == 50.0


def test_empty_accepted_home_type_skipped():
    c = make_criteria(home_type=HomeTypeCriterion(mode=Mode.dealbreaker))
    r = score_listing(make_listing(), c, None, {})
    assert r.passed and r.breakdown == [] and r.notes == []


def test_notes_in_breakdown_order_and_deduplicated():
    kw = KeywordCriterion(keyword="basement", mode=Mode.preference)
    c = make_criteria(
        sqft=pref(2000, 1000, direction=Direction.higher),
        beds=pref(4, 2, direction=Direction.higher),
        keywords=[kw, kw],
    )
    r = score_listing(
        make_listing(sqft=None, beds=None, description=None), c, None, {}
    )
    assert r.notes == [
        "⚠ Bedrooms not listed: ignored in this score",
        "⚠ Square footage not listed: ignored in this score",
        '⚠ Feature: basement not listed: ignored in this score',
    ]


def test_breakdown_reports_mode_and_failure():
    c = make_criteria(
        beds=pref(4, 2, direction=Direction.higher),
        commutes=[commute(criterion=dealbreaker(30))],
    )
    r = score_listing(make_listing(), c, None, {"Alex → office": 45})
    by_key = {i.key: i for i in r.breakdown}
    assert (by_key["beds"].mode, by_key["beds"].failed) == ("preference", False)
    item = by_key["commute:Alex → office"]
    assert (item.mode, item.failed) == ("dealbreaker", True)
    assert r.passed is False


def test_passes_known_dealbreakers_ignores_commutes():
    c = make_criteria(commutes=[commute(criterion=dealbreaker(10))])
    assert passes_known_dealbreakers(make_listing(), c, None) is True


@pytest.mark.parametrize("desc", [None, ""])
def test_keyword_dealbreaker_missing_description(desc):
    c = make_criteria(
        keywords=[KeywordCriterion(keyword="basement", mode=Mode.dealbreaker)]
    )
    r = score_listing(make_listing(description=desc), c, None, {})
    assert r.passed and "Couldn't verify" in r.notes[0]


def _edge(result) -> float | None:
    item = next((i for i in result.breakdown if i.key == "price_edge"), None)
    return None if item is None else item.value


def _beds_criteria(price):
    return make_criteria(
        price=price, beds=pref(4, 2, direction=Direction.higher)
    )


def test_cheaper_identical_home_scores_higher():
    c = _beds_criteria(pref(400_000, 500_000))
    cheap = score_listing(make_listing(price=360_000, beds=3), c, None, {})
    dear = score_listing(make_listing(price=390_000, beds=3), c, None, {})
    # Fit 75 (beds 0.5, price 1.0): 0.98 * 75 = 73.5 plus the edge.
    assert cheap.score == 73.5 + 1.0  # 10% under ideal: half the edge
    assert dear.score == 73.8  # 2.5% under ideal: 0.25 points
    assert cheap.score > dear.score


def test_price_edge_capped_at_two_points():
    c = _beds_criteria(pref(400_000, 500_000))
    r = score_listing(make_listing(price=200_000, beds=4), c, None, {})
    assert r.score == 100.0
    assert _edge(r) == 2.0


def test_no_edge_at_or_above_reference():
    c = _beds_criteria(pref(400_000, 500_000))
    at = score_listing(make_listing(price=400_000, beds=4), c, None, {})
    above = score_listing(make_listing(price=450_000, beds=4), c, None, {})
    assert at.score == 98.0 and _edge(at) is None  # no zero-edge row
    assert above.score == 73.5  # fit 75, no edge
    assert _edge(above) is None


def test_dealbreaker_edge_uses_still_ok():
    c = _beds_criteria(dealbreaker(500_000))
    r = score_listing(make_listing(price=450_000, beds=4), c, None, {})
    assert r.passed and _edge(r) == 1.0  # 10% under still_ok
    assert r.score == 99.0


def test_price_ignored_has_no_edge():
    c = make_criteria(beds=pref(4, 2, direction=Direction.higher))
    cheap = score_listing(make_listing(price=200_000), c, None, {})
    dear = score_listing(make_listing(price=300_000), c, None, {})
    assert cheap.score == dear.score == 50.0  # fit only, unscaled
    assert _edge(cheap) is None


def test_unknown_price_has_no_edge():
    c = _beds_criteria(pref(400_000, 500_000))
    r = score_listing(make_listing(price=None, beds=4), c, None, {})
    # Scaled like any home under a price criterion, with no edge, so an
    # unpriced home cannot outrank an equally good priced one.
    assert r.score == 98.0 and _edge(r) is None
    priced = score_listing(make_listing(price=400_000, beds=4), c, None, {})
    assert priced.score == r.score


def test_price_edge_breakdown_item():
    c = _beds_criteria(pref(400_000, 500_000))
    r = score_listing(make_listing(price=340_000, beds=4), c, None, {})
    item = r.breakdown[-1]
    assert (item.key, item.label, item.weight, item.mode) == (
        "price_edge", "Price edge", 0, "bonus"
    )
    assert item.value == 1.5 and item.sub_score is None
    assert item.ignored is False and item.failed is False


def test_perfect_home_scores_100_when_price_ignored():
    c = make_criteria(beds=pref(3, 2, direction=Direction.higher))
    assert score_listing(make_listing(beds=3), c, None, {}).score == 100.0
