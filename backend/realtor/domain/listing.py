from dataclasses import dataclass
from enum import StrEnum


class HomeType(StrEnum):
    house = "house"
    townhome = "townhome"
    condo = "condo"
    multi_family = "multi_family"
    mobile = "mobile"
    land = "land"
    other = "other"


@dataclass(frozen=True)
class Listing:
    source_id: str
    address: str
    price: int | None
    beds: float | None
    baths: float | None
    sqft: int | None
    lot_sqft: int | None
    year_built: int | None
    stories: int | None
    parking_spaces: int | None
    hoa_monthly: float | None
    home_type: HomeType | None
    description: str | None
    lat: float | None
    lon: float | None
    photo_url: str | None
    url: str | None
    annual_tax: float | None
