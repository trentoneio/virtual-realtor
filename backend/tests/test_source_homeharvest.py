import json
import math
from pathlib import Path

import pandas as pd
import pytest
from homeharvest.exceptions import (
    AuthenticationError,
    HomeHarvestWarning,
    NetworkError,
    RateLimitError,
)

from realtor.domain.listing import HomeType, Listing
from realtor.sources.base import FetchResult, SourceBlocked, SourceError
from realtor.sources.homeharvest import HomeHarvestSource, to_listing

FIXTURE = Path(__file__).parent / "fixtures" / "homeharvest_sample.json"


@pytest.fixture
def records() -> list[dict]:
    return json.loads(FIXTURE.read_text())


def fake_scrape(records, calls=None):
    def scrape(**kwargs):
        if calls is not None:
            calls.append(kwargs)
        return pd.DataFrame(records)

    return scrape


def test_maps_fields(records):
    listing = to_listing(records[3])
    assert listing == Listing(
        source_id="1000000004",
        address="103 Cedar Hollow Dr, Boise, ID 83704",
        price=785000,
        beds=4,
        baths=2.5,
        sqft=2972,
        lot_sqft=15246,
        year_built=records[3]["year_built"],
        stories=2,
        parking_spaces=2,
        hoa_monthly=31,
        home_type=HomeType.house,
        description=records[3]["text"],
        lat=records[3]["latitude"],
        lon=records[3]["longitude"],
        photo_url=records[3]["primary_photo"],
        url=records[3]["property_url"],
        annual_tax=None,
    )
    assert isinstance(listing.price, int)
    assert isinstance(listing.parking_spaces, int)
    assert isinstance(listing.hoa_monthly, float)


def test_tax_maps_to_annual_tax(records):
    records[0]["tax"] = 4321
    assert to_listing(records[0]).annual_tax == 4321.0


@pytest.mark.parametrize(
    "style,expected",
    [
        ("SINGLE_FAMILY", HomeType.house),
        ("TOWNHOMES", HomeType.townhome),
        ("TOWNHOUSE", HomeType.townhome),
        ("CONDOS", HomeType.condo),
        ("CONDO", HomeType.condo),
        ("CONDO_TOWNHOME", HomeType.condo),
        ("CONDO_TOWNHOME_ROWHOME_COOP", HomeType.condo),
        ("MULTI_FAMILY", HomeType.multi_family),
        ("MOBILE", HomeType.mobile),
        ("LAND", HomeType.land),
        ("FARM", HomeType.other),
        (None, None),
        (float("nan"), None),
        ("", None),
    ],
)
def test_style_mapping(records, style, expected):
    records[0]["style"] = style
    assert to_listing(records[0]).home_type == expected


def test_missing_style_key_is_none(records):
    assert to_listing(records[7]).home_type is None


def test_nan_becomes_none(records):
    row = dict(records[0])
    for key in ("list_price", "beds", "sqft", "lot_sqft", "hoa_fee", "text"):
        row[key] = float("nan")
    row["half_baths"] = pd.NA
    row["parking_garage"] = pd.NaT
    listing = to_listing(row)
    assert listing.price is None
    assert listing.beds is None
    assert listing.sqft is None
    assert listing.lot_sqft is None
    assert listing.hoa_monthly is None
    assert listing.description is None
    assert listing.parking_spaces is None
    assert listing.baths == 2.0


def test_null_price_record_kept(records):
    listing = to_listing(records[6])
    assert listing is not None
    assert listing.price is None


def test_baths_none_when_no_bath_data(records):
    row = dict(records[0], full_baths=None, half_baths=None)
    assert to_listing(row).baths is None


def test_row_without_property_id_dropped(records):
    assert to_listing(dict(records[0], property_id=None)) is None
    assert to_listing(dict(records[0], property_id=math.nan)) is None
    row = dict(records[0])
    del row["property_id"]
    assert to_listing(row) is None


def test_dataframe_nan_roundtrip(records):
    row = pd.DataFrame(records).to_dict("records")[0]
    listing = to_listing(row)
    assert listing.parking_spaces is None
    assert listing.annual_tax is None
    assert listing.baths == 2.0


def test_dedupes_across_locations(records):
    source = HomeHarvestSource(
        0, scrape=fake_scrape(records[:1]), sleep=lambda s: None
    )
    result = source.fetch(["Boise, ID", "Meridian, ID"], None)
    assert [x.source_id for x in result] == ["1000000001"]


def test_dedupes_within_fixture(records):
    source = HomeHarvestSource(0, scrape=fake_scrape(records), sleep=lambda s: None)
    result = source.fetch(["Boise, ID"], None)
    assert len(result) == 7
    assert len({x.source_id for x in result}) == 7


def test_passes_recency_window(records):
    calls = []
    source = HomeHarvestSource(
        0, scrape=fake_scrape(records[:1], calls), sleep=lambda s: None
    )
    source.fetch(["Boise, ID"], 4)
    source.fetch(["Boise, ID"], None)
    # Sequential pages let HomeHarvest stop paginating once the
    # last_update_date sort leaves the window.
    assert calls[0] == {
        "location": "Boise, ID",
        "listing_type": "for_sale",
        "updated_in_past_hours": 4,
        "parallel": False,
        "limit": 10_000,
    }
    assert calls[1] == {
        "location": "Boise, ID",
        "listing_type": "for_sale",
        "parallel": False,
        "limit": 10_000,
    }


@pytest.mark.parametrize(
    "exc", [AuthenticationError("403", response=None), RateLimitError("429")]
)
def test_block_raises_source_blocked(exc):
    def scrape(**kwargs):
        raise exc

    source = HomeHarvestSource(0, scrape=scrape, sleep=lambda s: None)
    with pytest.raises(SourceBlocked):
        source.fetch(["Boise, ID"], None)


@pytest.mark.parametrize(
    "exc",
    [NetworkError("down"), ValueError("bad"), OSError("x")],
)
def test_other_error_raises_source_error(exc):
    def scrape(**kwargs):
        raise exc

    source = HomeHarvestSource(0, scrape=scrape, sleep=lambda s: None)
    with pytest.raises(SourceError):
        source.fetch(["Boise, ID"], None)


def test_incomplete_results_warning_raises_source_error(records):
    import warnings

    def scrape(**kwargs):
        warnings.warn("page failed", HomeHarvestWarning)
        return pd.DataFrame(records)

    source = HomeHarvestSource(0, scrape=scrape, sleep=lambda s: None)
    with pytest.raises(SourceError):
        source.fetch(["Boise, ID"], None)


def test_failure_on_later_location_returns_nothing(records):
    def scrape(location, **kwargs):
        if location == "Meridian, ID":
            raise NetworkError("down")
        return pd.DataFrame(records[:1])

    source = HomeHarvestSource(0, scrape=scrape, sleep=lambda s: None)
    with pytest.raises(SourceError):
        source.fetch(["Boise, ID", "Meridian, ID"], None)


def test_sleeps_between_locations(records):
    sleeps = []
    source = HomeHarvestSource(
        2.5, scrape=fake_scrape(records[:1]), sleep=sleeps.append
    )
    source.fetch(["Boise, ID", "Meridian, ID"], None)
    assert sleeps == [2.5]


def test_bad_record_skipped_and_logged(records, monkeypatch, caplog):
    import realtor.sources.homeharvest as hh

    real = hh.to_listing

    def flaky(row):
        if row["property_id"] == records[0]["property_id"]:
            raise ValueError("cannot convert")
        return real(row)

    monkeypatch.setattr(hh, "to_listing", flaky)
    source = HomeHarvestSource(0, scrape=fake_scrape(records), sleep=lambda s: None)
    result = source.fetch(["Boise, ID"], None)
    assert len(result) == 6
    assert records[0]["property_id"] not in {x.source_id for x in result}
    assert "skipping" in caplog.text


def test_every_record_bad_raises_source_error(records, monkeypatch):
    import realtor.sources.homeharvest as hh

    def broken(row):
        raise ValueError("cannot convert")

    monkeypatch.setattr(hh, "to_listing", broken)
    source = HomeHarvestSource(0, scrape=fake_scrape(records), sleep=lambda s: None)
    with pytest.raises(SourceError):
        source.fetch(["Boise, ID"], None)


def by_location(rows_for):
    def scrape(location, **kwargs):
        return pd.DataFrame(rows_for[location])

    return scrape


def test_result_near_cap_marks_sweep_incomplete(records, caplog):
    # Within 200 rows of the cap counts as capped.
    source = HomeHarvestSource(
        0,
        scrape=by_location({"Boise, ID": records[:3], "Meridian, ID": records[3:4]}),
        sleep=lambda s: None,
        result_cap=203,
    )
    with caplog.at_level("WARNING"):
        result = source.fetch(["Boise, ID", "Meridian, ID"], None)

    assert isinstance(result, FetchResult)
    assert result.incomplete == [("Boise, ID", "result limit reached")]
    assert len(result) == 4  # homes are still returned
    assert "Boise, ID: result limit reached" in caplog.text


def test_result_below_cap_margin_is_complete(records):
    source = HomeHarvestSource(
        0, scrape=fake_scrape(records[:2]), sleep=lambda s: None, result_cap=203
    )
    assert source.fetch(["Boise, ID"], None).incomplete == []


def test_empty_location_beside_others_marks_incomplete(records, caplog):
    source = HomeHarvestSource(
        0,
        scrape=by_location({"Boise, ID": records[:2], "Meridian, ID": []}),
        sleep=lambda s: None,
    )
    with caplog.at_level("WARNING"):
        result = source.fetch(["Boise, ID", "Meridian, ID"], None)
    assert result.incomplete == [("Meridian, ID", "no homes returned")]
    assert len(result) == 2
    assert "Meridian, ID" in caplog.text


def test_every_location_empty_is_not_incomplete():
    source = HomeHarvestSource(
        0,
        scrape=by_location({"Boise, ID": [], "Meridian, ID": []}),
        sleep=lambda s: None,
    )
    result = source.fetch(["Boise, ID", "Meridian, ID"], None)
    assert list(result) == [] and result.incomplete == []


def test_malformed_record_marks_incomplete(records, monkeypatch):
    import realtor.sources.homeharvest as hh

    real = hh.to_listing

    def flaky(row):
        if row["property_id"] == records[1]["property_id"]:
            raise ValueError("cannot convert")
        return real(row)

    monkeypatch.setattr(hh, "to_listing", flaky)
    source = HomeHarvestSource(
        0, scrape=fake_scrape(records[:3]), sleep=lambda s: None
    )
    result = source.fetch(["Boise, ID"], None)
    assert len(result) == 2
    assert result.incomplete == [("Boise, ID", "1 listing(s) unreadable")]


def test_record_without_id_marks_incomplete(records):
    rows = [records[0], dict(records[1], property_id=None)]
    source = HomeHarvestSource(0, scrape=fake_scrape(rows), sleep=lambda s: None)
    result = source.fetch(["Boise, ID"], None)
    assert len(result) == 1
    assert result.incomplete == [("Boise, ID", "1 listing(s) unreadable")]


def test_clean_fetch_is_complete(records):
    source = HomeHarvestSource(
        0, scrape=fake_scrape(records[:5]), sleep=lambda s: None
    )
    assert source.fetch(["Boise, ID"], None).incomplete == []


def test_records_the_first_location_returning_each_home(records):
    source = HomeHarvestSource(
        0,
        scrape=by_location(
            {"Boise, ID": records[1:3], "Meridian, ID": records[0:2]}
        ),
        sleep=lambda s: None,
    )
    result = source.fetch(["Boise, ID", "Meridian, ID"], None)
    ids = [r["property_id"] for r in records[:3]]
    assert result.location_of == {
        ids[0]: "Meridian, ID",
        ids[1]: "Boise, ID",  # both returned it: the first in order wins
        ids[2]: "Boise, ID",
    }
