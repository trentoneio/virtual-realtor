import logging
import time
from collections.abc import Callable

import httpx

from realtor.domain.criteria import TravelMode
from realtor.routing.base import GeoPoint, RoutingError, RoutingRateLimited

logger = logging.getLogger(__name__)

PROFILES = {
    TravelMode.drive: "driving-car",
    TravelMode.cycle: "cycling-regular",
    TravelMode.walk: "foot-walking",
}
CHUNK_SIZE = 50
CHUNK_DELAY_SECONDS = 1.5  # stay well under the free plan's per-minute cap
TIMEOUT_SECONDS = 20.0


class OrsProvider:
    def __init__(
        self,
        api_key: str,
        base_url: str,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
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
            if exc.response.status_code == 429:
                raise RoutingRateLimited("ORS request failed with HTTP 429") from None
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
            label = (features[0].get("properties") or {}).get("label") or ""
            return GeoPoint(lat=lat, lon=lon, label=label)
        except (KeyError, TypeError, ValueError) as exc:
            raise RoutingError("ORS geocode response malformed") from exc

    def durations(
        self, origins: list[GeoPoint], destination: GeoPoint, mode: TravelMode
    ) -> list[float | None]:
        """Route in paced chunks; a failed chunk leaves only its origins None.

        Raises RoutingError only when no chunk succeeded. After a 429 no
        further chunks are sent.
        """
        results: list[float | None] = []
        first_error: RoutingError | None = None
        succeeded = False
        for start in range(0, len(origins), CHUNK_SIZE):
            chunk = origins[start : start + CHUNK_SIZE]
            if isinstance(first_error, RoutingRateLimited):
                results.extend([None] * len(chunk))
                continue
            if start > 0:
                self._sleep(CHUNK_DELAY_SECONDS)
            try:
                results.extend(self._chunk(chunk, destination, mode))
                succeeded = True
            except RoutingError as exc:
                logger.warning(
                    "ORS matrix chunk of %d origins failed: %s", len(chunk), exc
                )
                if first_error is None or isinstance(exc, RoutingRateLimited):
                    first_error = exc
                results.extend([None] * len(chunk))
        if first_error is not None and not succeeded:
            raise first_error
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
