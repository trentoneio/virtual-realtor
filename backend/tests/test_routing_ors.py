import json

import httpx
import pytest
import respx

from realtor.domain.criteria import TravelMode
from realtor.routing.base import GeoPoint, RoutingError
from realtor.routing.ors import OrsProvider

BASE = "https://ors.test"


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def provider(sleeps):
    p = OrsProvider(api_key="k", base_url=BASE, sleep=sleeps.append)
    yield p
    p.close()


@respx.mock
def test_geocode_parses_lon_lat_order(provider):
    route = respx.get(f"{BASE}/geocode/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    {
                        "geometry": {"coordinates": [-122.4, 37.7]},
                        "properties": {"label": "SF, CA"},
                    }
                ]
            },
        )
    )
    assert provider.geocode("1 Main St") == GeoPoint(37.7, -122.4, "SF, CA")
    params = route.calls[0].request.url.params
    assert params["boundary.country"] == "US"
    assert params["size"] == "1"
    assert params["text"] == "1 Main St"
    assert params["api_key"] == "k"


@respx.mock
def test_geocode_null_properties_has_empty_label(provider):
    respx.get(f"{BASE}/geocode/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    {"geometry": {"coordinates": [-122.4, 37.7]}, "properties": None}
                ]
            },
        )
    )
    assert provider.geocode("1 Main St") == GeoPoint(37.7, -122.4, "")


@respx.mock
def test_geocode_no_match_returns_none(provider):
    respx.get(f"{BASE}/geocode/search").mock(
        return_value=httpx.Response(200, json={"features": []})
    )
    assert provider.geocode("nowhere") is None


@respx.mock
def test_geocode_http_error_raises(provider):
    respx.get(f"{BASE}/geocode/search").mock(return_value=httpx.Response(500))
    with pytest.raises(RoutingError):
        provider.geocode("x")


@respx.mock
def test_geocode_error_does_not_leak_api_key():
    p = OrsProvider(api_key="SECRET-KEY", base_url=BASE)
    respx.get(f"{BASE}/geocode/search").mock(return_value=httpx.Response(500))
    with pytest.raises(RoutingError) as info:
        p.geocode("x")
    p.close()
    assert "SECRET-KEY" not in str(info.value)
    assert "500" in str(info.value)


@respx.mock
def test_durations_converts_seconds_and_nulls(provider):
    route = respx.post(f"{BASE}/v2/matrix/driving-car").mock(
        return_value=httpx.Response(200, json={"durations": [[600.0], [None]]})
    )
    out = provider.durations(
        [GeoPoint(1, 2), GeoPoint(3, 4)], GeoPoint(5, 6), TravelMode.drive
    )
    assert out == [10.0, None]
    req = route.calls[0].request
    assert req.headers["Authorization"] == "k"
    body = json.loads(req.content)
    assert body["locations"] == [[2, 1], [4, 3], [6, 5]]
    assert body["sources"] == [0, 1]
    assert body["destinations"] == [2]
    assert body["metrics"] == ["duration"]


@respx.mock
@pytest.mark.parametrize(
    "mode,profile",
    [
        (TravelMode.drive, "driving-car"),
        (TravelMode.cycle, "cycling-regular"),
        (TravelMode.walk, "foot-walking"),
    ],
)
def test_profile_per_mode(provider, mode, profile):
    route = respx.post(f"{BASE}/v2/matrix/{profile}").mock(
        return_value=httpx.Response(200, json={"durations": [[60.0]]})
    )
    assert provider.durations([GeoPoint(1, 2)], GeoPoint(3, 4), mode) == [1.0]
    assert route.called


@respx.mock
def test_chunks_origins(provider):
    seen = []

    def handler(request):
        body = json.loads(request.content)
        k = len(body["sources"])
        seen.append((k, body["destinations"], len(body["locations"])))
        # origin i (lon == i) takes i minutes; destination is last
        return httpx.Response(
            200, json={"durations": [[loc[0] * 60.0] for loc in body["locations"][:k]]}
        )

    route = respx.post(f"{BASE}/v2/matrix/driving-car").mock(side_effect=handler)
    origins = [GeoPoint(0, i) for i in range(120)]
    out = provider.durations(origins, GeoPoint(0, 999), TravelMode.drive)
    assert route.call_count == 3
    assert out == [float(i) for i in range(120)]
    assert seen == [(50, [50], 51), (50, [50], 51), (20, [20], 21)]


def test_empty_origins_makes_no_request(provider):
    with respx.mock:
        assert provider.durations([], GeoPoint(0, 0), TravelMode.drive) == []


@respx.mock
def test_quota_raises_routing_error(provider):
    respx.post(f"{BASE}/v2/matrix/driving-car").mock(return_value=httpx.Response(429))
    with pytest.raises(RoutingError):
        provider.durations([GeoPoint(1, 2)], GeoPoint(3, 4), TravelMode.drive)


@respx.mock
def test_transport_error_raises_routing_error(provider):
    respx.post(f"{BASE}/v2/matrix/driving-car").mock(
        side_effect=httpx.ConnectTimeout("t")
    )
    with pytest.raises(RoutingError):
        provider.durations([GeoPoint(1, 2)], GeoPoint(3, 4), TravelMode.drive)


@respx.mock
def test_malformed_body_raises_routing_error(provider):
    respx.post(f"{BASE}/v2/matrix/driving-car").mock(
        return_value=httpx.Response(200, json={"nope": 1})
    )
    with pytest.raises(RoutingError):
        provider.durations([GeoPoint(1, 2)], GeoPoint(3, 4), TravelMode.drive)


def _minutes_handler(fail_calls: dict[int, int]):
    """Origin i (lon == i) takes i minutes; listed call numbers fail."""
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] in fail_calls:
            return httpx.Response(fail_calls[calls["n"]])
        body = json.loads(request.content)
        k = len(body["sources"])
        return httpx.Response(
            200, json={"durations": [[loc[0] * 60.0] for loc in body["locations"][:k]]}
        )

    return handler


@respx.mock
def test_failed_chunk_keeps_other_chunks(provider):
    respx.post(f"{BASE}/v2/matrix/driving-car").mock(
        side_effect=_minutes_handler({2: 500})
    )
    origins = [GeoPoint(0, i) for i in range(120)]
    out = provider.durations(origins, GeoPoint(0, 999), TravelMode.drive)
    assert out[:50] == [float(i) for i in range(50)]
    assert out[50:100] == [None] * 50
    assert out[100:] == [float(i) for i in range(100, 120)]


@respx.mock
def test_rate_limit_stops_remaining_chunks(provider):
    route = respx.post(f"{BASE}/v2/matrix/driving-car").mock(
        side_effect=_minutes_handler({2: 429})
    )
    origins = [GeoPoint(0, i) for i in range(120)]
    out = provider.durations(origins, GeoPoint(0, 999), TravelMode.drive)
    assert route.call_count == 2
    assert out[:50] == [float(i) for i in range(50)]
    assert out[50:] == [None] * 70


@respx.mock
def test_chunks_are_paced(provider, sleeps):
    respx.post(f"{BASE}/v2/matrix/driving-car").mock(side_effect=_minutes_handler({}))
    origins = [GeoPoint(0, i) for i in range(120)]
    provider.durations(origins, GeoPoint(0, 999), TravelMode.drive)
    assert sleeps == [1.5, 1.5]  # between chunks only
