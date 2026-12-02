from collections.abc import Iterable
from typing import Protocol

from realtor.domain.listing import Listing


class SourceBlocked(Exception):
    """The listing source refused the request (e.g. HTTP 403)."""


class SourceError(Exception):
    """The listing source failed for any other reason."""


class FetchResult(list[Listing]):
    """Listings from one fetch.

    `truncated` names the locations whose results reached the source's
    result cap: homes there may be missing, so a sweep must not treat
    an absent home as off market.
    """

    def __init__(
        self, listings: Iterable[Listing] = (), truncated: Iterable[str] = ()
    ):
        super().__init__(listings)
        self.truncated: list[str] = list(truncated)


class ListingSource(Protocol):
    def fetch(
        self, locations: list[str], updated_in_past_hours: int | None
    ) -> FetchResult:
        """Return every listing found, or raise.

        Never partial except where the source's result cap was reached,
        which `FetchResult.truncated` reports. Raises SourceBlocked or
        SourceError.
        """
        ...
