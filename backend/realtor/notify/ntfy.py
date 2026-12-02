import httpx

from realtor.notify.base import Summary

TIMEOUT_SECONDS = 10.0


class NtfyNotifier:
    def __init__(self, server: str, topic: str, client: httpx.Client | None = None):
        self._server = server.rstrip("/")
        self._topic = topic
        self._client = client  # injected clients are closed by their owner

    def send(self, summary: Summary) -> None:
        client = self._client or httpx.Client(timeout=TIMEOUT_SECONDS)
        try:
            self._post(client, summary)
        finally:
            if self._client is None:
                client.close()

    def _post(self, client: httpx.Client, summary: Summary) -> None:
        # JSON publish API keeps non-ASCII titles out of HTTP headers.
        try:
            resp = client.post(
                f"{self._server}/",
                json={
                    "topic": self._topic,
                    "title": summary.title,
                    "message": summary.message,
                    "click": summary.click_url,
                    "tags": ["house"],
                },
            )
            resp.raise_for_status()
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            raise RuntimeError(f"ntfy publish failed: HTTP {code}") from None
        except httpx.HTTPError as e:
            raise RuntimeError(f"ntfy publish failed: {type(e).__name__}") from None
