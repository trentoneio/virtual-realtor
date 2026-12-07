import json

import httpx
import pytest
import respx

from realtor.config import Settings
from realtor.notify.base import Summary
from realtor.notify.email import EmailNotifier
from realtor.notify.ntfy import NtfyNotifier
from realtor.notify.summary import build_summary, notifiers_for

BASE = "http://home.lan:8095"


def test_summary_copy():
    s = build_summary("Austin", 7, 3, 87.4, 1, 0, BASE)
    assert s.title == "Virtual Realtor: Austin"
    assert s.message == "3 new homes · top score 87 · 1 ruled-out home dropped in price"
    assert s.click_url == f"{BASE}/searches/7"


def test_summary_singular():
    s = build_summary("A", 1, 1, None, 0, 1, BASE)
    assert s.message == "1 new home · 1 price drop on your shortlist"
    s = build_summary("A", 1, 0, 90.0, 2, 2, BASE)
    assert s.message == (
        "2 ruled-out homes dropped in price · 2 price drops on your shortlist"
    )


def test_summary_nothing_new_is_a_quiet_notice():
    s = build_summary("A", 1, 0, None, 0, 0, BASE)
    assert s.title == "Virtual Realtor: A"
    assert s.message == "Check done · nothing new to report"
    assert s.click_url == f"{BASE}/searches/1"
    assert s.quiet is True
    assert build_summary("A", 1, 1, None, 0, 0, BASE).quiet is False


@respx.mock
def test_ntfy_posts_headers():
    route = respx.post("https://ntfy.example/").mock(return_value=httpx.Response(200))
    summary = Summary("Virtual Realtor: Café", "3 new homes", f"{BASE}/searches/7")
    NtfyNotifier("https://ntfy.example/", "my topic").send(summary)
    body = json.loads(route.calls.last.request.content)
    assert body == {
        "topic": "my topic",
        "title": "Virtual Realtor: Café",
        "message": "3 new homes",
        "click": f"{BASE}/searches/7",
        "tags": ["house"],
    }


@respx.mock
def test_ntfy_quiet_summary_sends_low_priority():
    route = respx.post("https://ntfy.example/").mock(return_value=httpx.Response(200))
    NtfyNotifier("https://ntfy.example", "t").send(
        Summary("t", "m", "c", quiet=True)
    )
    assert json.loads(route.calls.last.request.content)["priority"] == 2


@respx.mock
def test_ntfy_error_raises_without_url():
    respx.post("https://ntfy.example/").mock(return_value=httpx.Response(500))
    with pytest.raises(RuntimeError) as e:
        NtfyNotifier("https://ntfy.example", "secret-topic").send(
            Summary("t", "m", "c")
        )
    assert "secret-topic" not in str(e.value)
    assert "ntfy.example" not in str(e.value)


class FakeSMTP:
    instances: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port
        self.calls = []
        self.sent = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, pw):
        self.calls.append(("login", user, pw))

    def send_message(self, msg):
        self.sent.append(msg)


def test_email_sends():
    FakeSMTP.instances.clear()
    st = Settings(
        smtp_host="mail", smtp_port=587, smtp_user="u", smtp_password="p",
        smtp_from="from@x.com", _env_file=None,
    )
    EmailNotifier(st, "to@x.com", smtp_factory=FakeSMTP).send(
        Summary("Virtual Realtor: Café", "3 new homes", f"{BASE}/searches/7")
    )
    smtp = FakeSMTP.instances[0]
    assert smtp.calls == ["starttls", ("login", "u", "p")]
    msg = smtp.sent[0]
    assert msg["Subject"] == "Virtual Realtor: Café"
    assert msg["To"] == "to@x.com" and msg["From"] == "from@x.com"
    assert msg.get_content().strip() == f"3 new homes\n\n{BASE}/searches/7"


def test_email_skips_login_without_user():
    FakeSMTP.instances.clear()
    st = Settings(smtp_host="mail", smtp_from="f@x.com", _env_file=None)
    EmailNotifier(st, "to@x.com", smtp_factory=FakeSMTP).send(Summary("t", "m", "c"))
    assert FakeSMTP.instances[0].calls == ["starttls"]


def test_notifiers_for_selects_channels():
    on = Settings(smtp_host="mail", _env_file=None)
    off = Settings(smtp_host="", _env_file=None)
    assert notifiers_for(None, None, on) == []
    assert notifiers_for("", "", on) == []
    kinds = [type(n) for n in notifiers_for("t", "a@b.com", on)]
    assert kinds == [NtfyNotifier, EmailNotifier]
    assert [type(n) for n in notifiers_for("t", "a@b.com", off)] == [NtfyNotifier]
    assert [type(n) for n in notifiers_for(None, "a@b.com", on)] == [EmailNotifier]


@pytest.mark.parametrize("status", [200, 500])
def test_ntfy_closes_its_client(monkeypatch, status):
    closed = []
    real_close = httpx.Client.close

    def close(self):
        closed.append(self)
        real_close(self)

    monkeypatch.setattr(httpx.Client, "close", close)
    with respx.mock:
        respx.post("https://ntfy.example/").mock(return_value=httpx.Response(status))
        try:
            NtfyNotifier("https://ntfy.example", "t").send(
                Summary("t", "m", "http://x")
            )
        except RuntimeError:
            pass
    assert len(closed) == 1
