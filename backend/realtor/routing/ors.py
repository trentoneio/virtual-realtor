import httpx

from realtor.domain.criteria import TravelMode
from realtor.routing.base import GeoPoint, RoutingError

PROFILES = {
    TravelMode.drive: "driving-car",
    TravelMode.cycle: "cycling-regular",
    TravelMode.walk: "foot-walking",
}
CHUNK_SIZE = 50
TIMEOUT_SECONDS = 20.0


class OrsProvider:
    def __init__(
        self, api_key: str, base_url: str, client: httpx.Client | None = None
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=TIMEOUT_SECONDS)
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _request(self, method: str, url: str, **kwargs) -> dict:
        try:
            resp = self._client.request(method, url, **kwargs)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPStatusError as exc:
            # Never interpolate exc: its text includes the URL (and api_key).
            raise RoutingError(
                f"ORS request failed with HTTP {exc.response.status_code}"
            ) from None
        except httpx.HTTPError as exc:
            raise RoutingError(
                f"ORS request failed: {type(exc).__name__}"
            ) from None
        except ValueError:
            raise RoutingError("ORS returned a non-JSON response") from None
        if not isinstance(data, dict):
            raise RoutingError("ORS returned an unexpected response body")
        return data

    def geocode(self, address: str) -> GeoPoint | None:
        data = self._request(
            "GET",
            f"{self._base_url}/geocode/search",
            params={
                "api_key": self._api_key,
                "text": address,
                "boundary.country": "US",
                "size": 1,
            },
        )
        try:
            features = data.get("features") or []
            if not features:
                return None
            lon, lat = features[0]["geometry"]["coordinates"][:2]
            label = features[0].get("properties", {}).get("label", "")
            return GeoPoint(lat=lat, lon=lon, label=label)
        except (KeyError, TypeError, ValueError) as exc:
            raise RoutingError("ORS geocode response malformed") from exc

    def durations(
        self, origins: list[GeoPoint], destination: GeoPoint, mode: TravelMode
    ) -> list[float | None]:
        results: list[float | None] = []
        for start in range(0, len(origins), CHUNK_SIZE):
            results.extend(
                self._chunk(origins[start : start + CHUNK_SIZE], destination, mode)
            )
        return results

    def _chunk(
        self, origins: list[GeoPoint], destination: GeoPoint, mode: TravelMode
    ) -> list[float | None]:
        k = len(origins)
        body = {
            "locations": [[o.lon, o.lat] for o in origins]
            + [[destination.lon, destination.lat]],
            "sources": list(range(k)),
            "destinations": [k],
            "metrics": ["duration"],
        }
        data = self._request(
            "POST",
            f"{self._base_url}/v2/matrix/{PROFILES[mode]}",
            json=body,
            headers={"Authorization": self._api_key},
        )
        try:
            rows = data["durations"]
            if len(rows) != k:
                raise ValueError("row count mismatch")
            return [None if row[0] is None else row[0] / 60 for row in rows]
        except (KeyError, TypeError, IndexError, ValueError) as exc:
            raise RoutingError("ORS matrix response malformed") from exc
