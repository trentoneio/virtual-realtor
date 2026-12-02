from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Summary:
    title: str
    message: str
    click_url: str


class Notifier(Protocol):
    def send(self, summary: Summary) -> None: ...
