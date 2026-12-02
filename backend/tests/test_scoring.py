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
    assert r.passed and r.score == 83.3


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
    assert r.score == 100.0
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
