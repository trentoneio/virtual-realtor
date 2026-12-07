from realtor.config import Settings
from realtor.notify.base import Notifier, Summary
from realtor.notify.email import EmailNotifier
from realtor.notify.ntfy import NtfyNotifier


NOTHING_NEW_MESSAGE = "Check done · nothing new to report"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def build_summary(
    search_name: str,
    search_id: int,
    new_matches: int,
    top_score: float | None,
    resurfaced: int,
    favorite_drops: int,
    base_url: str,
) -> Summary:
    parts: list[str] = []
    if new_matches > 0:
        parts.append(_plural(new_matches, "new home", "new homes"))
        if top_score is not None:
            parts.append(f"top score {round(top_score)}")
    if resurfaced > 0:
        parts.append(
            _plural(
                resurfaced,
                "ruled-out home dropped in price",
                "ruled-out homes dropped in price",
            )
        )
    if favorite_drops > 0:
        parts.append(
            _plural(
                favorite_drops,
                "price drop on your shortlist",
                "price drops on your shortlist",
            )
        )
    return Summary(
        title=f"Virtual Realtor: {search_name}",
        message=" · ".join(parts) or NOTHING_NEW_MESSAGE,
        click_url=f"{base_url}/searches/{search_id}",
        quiet=not parts,
    )


def notifiers_for(
    ntfy_topic: str | None, email_to: str | None, settings: Settings
) -> list[Notifier]:
    out: list[Notifier] = []
    if ntfy_topic:
        out.append(NtfyNotifier(settings.ntfy_server, ntfy_topic))
    if email_to and settings.smtp_host:
        out.append(EmailNotifier(settings, email_to))
    return out
