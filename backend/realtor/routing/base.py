from dataclasses import dataclass
from typing import Protocol

from realtor.domain.criteria import TravelMode


@dataclass(frozen=True)
class GeoPoint:
    lat: float
    lon: float
    label: str = ""


class RoutingError(Exception):
    """Quota, HTTP, network or malformed-response failure."""


class RoutingRateLimited(RoutingError):
    """The routing service answered 429: stop sending requests."""


class RoutingProvider(Protocol):
    def geocode(self, address: str) -> GeoPoint | None: ...

    def durations(
        self, origins: list[GeoPoint], destination: GeoPoint, mode: TravelMode
    ) -> list[float | None]:
        """Minutes per origin, same order; None means no route.

        Raises RoutingError on quota, HTTP or network failure.
        """
        ...
