from datetime import time
from enum import StrEnum
from typing import Annotated

from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from realtor.domain.listing import HomeType

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Mode(StrEnum):
    ignore = "ignore"
    dealbreaker = "dealbreaker"
    preference = "preference"


class Direction(StrEnum):
    lower = "lower"
    higher = "higher"


class TravelMode(StrEnum):
    drive = "drive"
    cycle = "cycle"
    walk = "walk"


Importance = Annotated[int, Field(ge=1, le=5)]


class NumericCriterion(BaseModel):
    mode: Mode = Mode.ignore
    importance: Importance = 3
    ideal: float | None = None
    still_ok: float | None = None
    direction: Direction = Direction.lower

    @model_validator(mode="after")
    def _check(self):
        if self.mode != Mode.ignore and self.still_ok is None:
            raise ValueError("still_ok is required unless mode is ignore")
        if self.mode == Mode.preference and self.ideal is None:
            raise ValueError("ideal is required for a preference")
        if self.ideal is not None and self.still_ok is not None:
            if self.direction == Direction.lower and self.ideal > self.still_ok:
                raise ValueError("ideal must be <= still_ok when lower is better")
            if self.direction == Direction.higher and self.ideal < self.still_ok:
                raise ValueError("ideal must be >= still_ok when higher is better")
        return self


def _numeric(direction: Direction):
    return Field(default_factory=lambda: NumericCriterion(direction=direction))


class HomeTypeCriterion(BaseModel):
    mode: Mode = Mode.ignore
    importance: Importance = 3
    accepted: list[HomeType] = Field(default_factory=list)


class KeywordCriterion(BaseModel):
    keyword: NonEmptyStr
    mode: Mode
    importance: Importance = 3

    @field_validator("mode")
    @classmethod
    def _not_ignore(cls, v: Mode) -> Mode:
        if v == Mode.ignore:
            raise ValueError("a keyword criterion cannot be ignore")
        return v


class Commute(BaseModel):
    label: NonEmptyStr
    address: str
    lat: float
    lon: float
    travel_mode: TravelMode
    arrival_time: time | None = None
    criterion: NumericCriterion = Field(
        default_factory=lambda: NumericCriterion(direction=Direction.lower)
    )

    @field_validator("criterion")
    @classmethod
    def _minutes_lower(cls, v: NumericCriterion) -> NumericCriterion:
        if v.direction != Direction.lower:
            raise ValueError("commute criterion direction must be lower")
        return v


class Finance(BaseModel):
    down_payment_amount: float | None = Field(default=None, ge=0)
    down_payment_percent: float | None = Field(default=None, ge=0, le=100)
    interest_rate_percent: float = Field(default=6.5, ge=0, le=100)
    term_years: int = Field(default=30, ge=1, le=50)
    property_tax_rate_percent: float = Field(default=1.0, ge=0, le=100)
    insurance_annual: float = Field(default=1500, ge=0)
    pmi_rate_percent: float = Field(default=0.5, ge=0, le=100)

    @model_validator(mode="after")
    def _one_down_payment(self):
        if (self.down_payment_amount is None) == (self.down_payment_percent is None):
            raise ValueError(
                "set exactly one of down_payment_amount, down_payment_percent"
            )
        return self


# Fixed directions for numeric criteria; stories is user-selectable.
_FIXED_DIRECTIONS: dict[str, Direction] = {
    "price": Direction.lower,
    "monthly_payment": Direction.lower,
    "max_hoa": Direction.lower,
    "beds": Direction.higher,
    "baths": Direction.higher,
    "sqft": Direction.higher,
    "lot_sqft": Direction.higher,
    "year_built": Direction.higher,
    "parking_spaces": Direction.higher,
}


class Criteria(BaseModel):
    locations: list[NonEmptyStr] = Field(min_length=1)
    price: NumericCriterion = _numeric(Direction.lower)
    monthly_payment: NumericCriterion = _numeric(Direction.lower)
    beds: NumericCriterion = _numeric(Direction.higher)
    baths: NumericCriterion = _numeric(Direction.higher)
    sqft: NumericCriterion = _numeric(Direction.higher)
    lot_sqft: NumericCriterion = _numeric(Direction.higher)
    year_built: NumericCriterion = _numeric(Direction.higher)
    stories: NumericCriterion = _numeric(Direction.lower)
    parking_spaces: NumericCriterion = _numeric(Direction.higher)
    max_hoa: NumericCriterion = _numeric(Direction.lower)
    home_type: HomeTypeCriterion = Field(default_factory=HomeTypeCriterion)
    commutes: list[Commute] = Field(default_factory=list)
    rush_hour_padding_percent: float = Field(default=0, ge=0, le=200)
    keywords: list[KeywordCriterion] = Field(default_factory=list)
    finance: Finance

    @model_validator(mode="before")
    @classmethod
    def _default_directions(cls, data):
        # A criterion given without a direction takes its field's direction.
        if isinstance(data, dict):
            data = dict(data)
            for name, direction in {**_FIXED_DIRECTIONS, "stories": Direction.lower}.items():
                v = data.get(name)
                if isinstance(v, dict) and "direction" not in v:
                    data[name] = {**v, "direction": direction}
        return data

    @model_validator(mode="after")
    def _check(self):
        for name, direction in _FIXED_DIRECTIONS.items():
            if getattr(self, name).direction != direction:
                raise ValueError(f"{name} direction must be {direction.value}")
        labels = [c.label for c in self.commutes]
        if len(labels) != len(set(labels)):
            raise ValueError("commute labels must be unique")
        return self


CRITERION_LABELS: dict[str, str] = {
    "price": "Price",
    "monthly_payment": "Monthly payment",
    "beds": "Bedrooms",
    "baths": "Bathrooms",
    "sqft": "Square footage",
    "lot_sqft": "Lot size",
    "year_built": "Year built",
    "stories": "Stories",
    "parking_spaces": "Parking",
    "max_hoa": "HOA",
    "home_type": "Home type",
}
