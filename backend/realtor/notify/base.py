from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Summary:
    title: str
    message: str
    click_url: str
    # Nothing new: sent at low priority so it does not buzz the phone.
    quiet: bool = False


class Notifier(Protocol):
    def send(self, summary: Summary) -> None: ...
