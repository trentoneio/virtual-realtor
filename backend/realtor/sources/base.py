from collections.abc import Iterable, Mapping
from typing import Protocol

from realtor.domain.listing import Listing


class SourceBlocked(Exception):
    """The listing source refused the request (e.g. HTTP 403)."""


class SourceError(Exception):
    """The listing source failed for any other reason."""


class FetchResult(list[Listing]):
    """Listings from one fetch.

    `incomplete` says why homes may be missing, one (location, reason)
    pair per problem, e.g. ("Boise, ID", "result limit reached"): a
    location near the result cap, a location with no results while
    others had some, or unreadable records. A sweep with any entry must not treat an absent home as
    off market.
    """

    def __init__(
        self,
        listings: Iterable[Listing] = (),
        incomplete: Iterable[tuple[str, str]] = (),
        location_of: Mapping[str, str] | None = None,
    ):
        super().__init__(listings)
        self.incomplete: list[tuple[str, str]] = list(incomplete)
        # source_id -> the first search location (in order) returning it.
        self.location_of: dict[str, str] = dict(location_of or {})


class ListingSource(Protocol):
    def fetch(
        self, locations: list[str], updated_in_past_hours: int | None
    ) -> FetchResult:
        """Return every listing found, or raise.

        Anything that may have left homes out is reported in
        `FetchResult.incomplete`. Raises SourceBlocked or SourceError.
        """
        ...
