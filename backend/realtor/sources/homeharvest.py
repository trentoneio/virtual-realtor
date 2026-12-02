import logging
import time
import warnings
from collections.abc import Callable
from typing import Any

import homeharvest
import pandas as pd
from homeharvest.exceptions import (
    AuthenticationError,
    HomeHarvestWarning,
    RateLimitError,
)

from realtor.domain.listing import HomeType, Listing
from realtor.sources.base import FetchResult, SourceBlocked, SourceError

logger = logging.getLogger(__name__)

# HomeHarvest's maximum (and default) `limit` per search in 2.1.0.
RESULT_CAP = 10_000
# Results within this many of the cap are treated as capped: paging is
# 200 per page, so the last page may stop short of the exact cap.
CAP_MARGIN = 200

_STYLE_MAP = {
    "SINGLE_FAMILY": HomeType.house,
    "TOWNHOMES": HomeType.townhome,
    "TOWNHOUSE": HomeType.townhome,
    "CONDOS": HomeType.condo,
    "CONDO": HomeType.condo,
    "CONDO_TOWNHOME": HomeType.condo,
    "CONDO_TOWNHOME_ROWHOME_COOP": HomeType.condo,
    "MULTI_FAMILY": HomeType.multi_family,
    "MOBILE": HomeType.mobile,
    "LAND": HomeType.land,
}


def _clean(value: Any) -> Any:
    """Turn NaN / pd.NA / NaT / empty strings into None."""
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _int(value: Any) -> int | None:
    value = _clean(value)
    return None if value is None else int(value)


def _float(value: Any) -> float | None:
    value = _clean(value)
    return None if value is None else float(value)


def _str(value: Any) -> str | None:
    value = _clean(value)
    return None if value is None else str(value)


def _home_type(style: Any) -> HomeType | None:
    style = _str(style)
    if style is None:
        return None
    return _STYLE_MAP.get(style.upper(), HomeType.other)


def _address(row: dict) -> str:
    street = _str(row.get("full_street_line"))
    city = _str(row.get("city"))
    state = _str(row.get("state"))
    zip_code = _str(row.get("zip_code"))
    state_zip = " ".join(p for p in (state, zip_code) if p)
    return ", ".join(p for p in (street, city, state_zip) if p)


def to_listing(row: dict) -> Listing | None:
    property_id = _str(row.get("property_id"))
    if property_id is None:
        return None
    full = _float(row.get("full_baths"))
    half = _float(row.get("half_baths"))
    baths = None if full is None and half is None else (full or 0) + 0.5 * (half or 0)
    return Listing(
        source_id=property_id,
        address=_address(row),
        price=_int(row.get("list_price")),
        beds=_float(row.get("beds")),
        baths=baths,
        sqft=_int(row.get("sqft")),
        lot_sqft=_int(row.get("lot_sqft")),
        year_built=_int(row.get("year_built")),
        stories=_int(row.get("stories")),
        parking_spaces=_int(row.get("parking_garage")),
        hoa_monthly=_float(row.get("hoa_fee")),
        home_type=_home_type(row.get("style")),
        description=_str(row.get("text")),
        lat=_float(row.get("latitude")),
        lon=_float(row.get("longitude")),
        photo_url=_str(row.get("primary_photo")),
        url=_str(row.get("property_url")),
        annual_tax=_float(row.get("tax")),
    )


class HomeHarvestSource:
    def __init__(
        self,
        delay_seconds: float,
        scrape: Callable[..., pd.DataFrame] = homeharvest.scrape_property,
        sleep: Callable[[float], None] = time.sleep,
        result_cap: int = RESULT_CAP,
    ):
        self._delay = delay_seconds
        self._scrape = scrape
        self._sleep = sleep
        self._cap = result_cap

    def fetch(
        self, locations: list[str], updated_in_past_hours: int | None
    ) -> FetchResult:
        seen: dict[str, Listing] = {}
        location_of: dict[str, str] = {}
        incomplete: list[tuple[str, str]] = []
        empty: list[str] = []
        for i, location in enumerate(locations):
            if i > 0:
                self._sleep(self._delay)
            rows = self._scrape_one(location, updated_in_past_hours)
            if not rows:
                empty.append(location)
            if len(rows) >= self._cap - CAP_MARGIN:
                incomplete.append((location, "result limit reached"))
            listings, skipped = self._listings(location, rows)
            if skipped:
                incomplete.append((location, f"{skipped} listing(s) unreadable"))
            for listing in listings:
                if listing.source_id not in seen:
                    seen[listing.source_id] = listing
                    location_of[listing.source_id] = location
        if seen:
            # One location empty while others returned homes: likely a
            # failed page rather than an area with nothing for sale.
            incomplete += [(location, "no homes returned") for location in empty]
        for location, reason in incomplete:
            logger.warning("%s: %s; some homes may be missing", location, reason)
        return FetchResult(seen.values(), incomplete, location_of)

    def _listings(
        self, location: str, rows: list[dict]
    ) -> tuple[list[Listing], int]:
        """Map rows, returning the listings and how many were skipped.

        A malformed row or one without an id is skipped, but every row
        being malformed is an error.
        """
        listings: list[Listing] = []
        bad = 0
        for row in rows:
            try:
                listing = to_listing(row)
            except Exception:
                bad += 1
                logger.exception(
                    "%s: skipping a malformed listing record", location
                )
                continue
            if listing is not None:
                listings.append(listing)
        if rows and bad == len(rows):
            raise SourceError(f"{location}: every listing record was malformed")
        return listings, len(rows) - len(listings)

    def _scrape_one(self, location: str, hours: int | None) -> list[dict]:
        # Sequential pages: with a recency window HomeHarvest sorts by
        # last_update_date and stops paginating once results leave it.
        kwargs: dict[str, Any] = {
            "location": location,
            "listing_type": "for_sale",
            "parallel": False,
            "limit": self._cap,
        }
        if hours is not None:
            kwargs["updated_in_past_hours"] = hours
        try:
            # HomeHarvest reports incomplete pages as a warning; a partial
            # result must never be used, so promote it to an error.
            with warnings.catch_warnings():
                warnings.simplefilter("error", HomeHarvestWarning)
                df = self._scrape(**kwargs)
            return df.to_dict("records")
        except (AuthenticationError, RateLimitError) as e:
            raise SourceBlocked(f"{location}: blocked by listing source") from e
        except Exception as e:
            raise SourceError(f"{location}: {e}") from e
