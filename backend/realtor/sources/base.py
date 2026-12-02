from typing import Protocol

from realtor.domain.listing import Listing


class SourceBlocked(Exception):
    """The listing source refused the request (e.g. HTTP 403)."""


class SourceError(Exception):
    """The listing source failed for any other reason."""


class ListingSource(Protocol):
    def fetch(
        self, locations: list[str], updated_in_past_hours: int | None
    ) -> list[Listing]:
        """Return a complete list of listings or raise; never partial.

        Raises SourceBlocked or SourceError.
        """
        ...
