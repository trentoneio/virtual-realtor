import pytest
from pydantic import ValidationError

from realtor.domain.criteria import (
    Commute,
    Criteria,
    Direction,
    Finance,
    KeywordCriterion,
    Mode,
    NumericCriterion,
)


def make_criteria(**kw):
    return Criteria(
        locations=["Boise, ID"], finance=Finance(down_payment_percent=20), **kw
    )


def make_commute(label="Work"):
    return Commute(
        label=label,
        address="1 Main St",
        lat=43.6,
        lon=-116.2,
        travel_mode="drive",
        criterion=NumericCriterion(
            mode="preference", ideal=20, still_ok=40, direction="lower"
        ),
    )


def test_defaults_ignore_everything():
    c = make_criteria()
    assert c.price.mode == Mode.ignore
    assert c.price.direction == Direction.lower
    assert c.beds.direction == Direction.higher
    assert c.stories.direction == Direction.lower


def test_preference_requires_ideal_and_still_ok():
    with pytest.raises(ValidationError):
        NumericCriterion(
            mode="preference", importance=3, still_ok=40, direction="lower"
        )


def test_dealbreaker_requires_still_ok():
    with pytest.raises(ValidationError):
        NumericCriterion(mode="dealbreaker", direction="lower")


def test_ideal_on_wrong_side_rejected():
    with pytest.raises(ValidationError):
        NumericCriterion(
            mode="preference", ideal=40, still_ok=20, direction="lower"
        )
    with pytest.raises(ValidationError):
        NumericCriterion(
            mode="preference", ideal=2, still_ok=3, direction="higher"
        )


@pytest.mark.parametrize("n", [0, 6])
def test_importance_bounds(n):
    with pytest.raises(ValidationError):
        NumericCriterion(mode="ignore", importance=n)


def test_finance_requires_exactly_one_down_payment():
    with pytest.raises(ValidationError):
        Finance(down_payment_amount=1000, down_payment_percent=20)
    with pytest.raises(ValidationError):
        Finance()


def test_locations_required():
    fin = Finance(down_payment_percent=20)
    with pytest.raises(ValidationError):
        Criteria(locations=[], finance=fin)
    with pytest.raises(ValidationError):
        Criteria(locations=["  "], finance=fin)


def test_stories_direction_user_selectable():
    c = make_criteria(
        stories=NumericCriterion(
            mode="dealbreaker", still_ok=2, direction="higher"
        )
    )
    assert c.stories.direction == Direction.higher


def test_fixed_direction_rejected_for_other_criteria():
    with pytest.raises(ValidationError):
        make_criteria(
            price=NumericCriterion(
                mode="dealbreaker", still_ok=500000, direction="higher"
            )
        )


def test_commute_direction_must_be_lower():
    with pytest.raises(ValidationError):
        Commute(
            label="Work",
            address="x",
            lat=1,
            lon=1,
            travel_mode="drive",
            criterion=NumericCriterion(
                mode="dealbreaker", still_ok=30, direction="higher"
            ),
        )


def test_commute_labels_unique():
    with pytest.raises(ValidationError):
        make_criteria(commutes=[make_commute("Work"), make_commute("Work")])


def test_keyword_must_be_non_empty_and_active():
    with pytest.raises(ValidationError):
        KeywordCriterion(keyword="   ", mode="preference")
    with pytest.raises(ValidationError):
        KeywordCriterion(keyword="pool", mode="ignore")


def test_omitted_direction_takes_field_default():
    c = Criteria.model_validate(
        {
            "locations": ["Boise, ID"],
            "finance": {"down_payment_percent": 20},
            "beds": {"mode": "dealbreaker", "still_ok": 3},
        }
    )
    assert c.beds.direction == Direction.higher


def test_criteria_round_trips_json():
    c = make_criteria(
        commutes=[make_commute()],
        keywords=[KeywordCriterion(keyword="pool", mode="preference")],
    )
    assert Criteria.model_validate_json(c.model_dump_json()) == c


@pytest.mark.parametrize(
    "field,value",
    [
        ("term_years", 0),
        ("term_years", 51),
        ("interest_rate_percent", -1),
        ("interest_rate_percent", 101),
        ("property_tax_rate_percent", -0.1),
        ("property_tax_rate_percent", 100.5),
        ("pmi_rate_percent", -1),
        ("pmi_rate_percent", 101),
        ("down_payment_percent", -5),
        ("down_payment_percent", 101),
        ("insurance_annual", -1),
    ],
)
def test_finance_bounds(field, value):
    with pytest.raises(ValidationError):
        Finance(**{"down_payment_percent": 20, field: value})


def test_finance_bounds_down_payment_amount():
    with pytest.raises(ValidationError):
        Finance(down_payment_amount=-1)
    assert Finance(down_payment_amount=0).down_payment_amount == 0
