import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
import stat
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import realtor.api.auth as auth_mod
from realtor.api.app import create_app
from realtor.api.auth import client_ip
from realtor.auth import lockout as lockout_mod
from realtor.auth.lockout import Blocked, Lockout
from realtor.api.routes_searches import get_session
from realtor.config import Settings
from realtor.db.models import AuthSession, utcnow

PASSWORD = "correct horse battery"
CSRF = {"X-Requested-With": "XMLHttpRequest"}


def make_client(db_session, monkeypatch, tmp_path, enabled=True):
    settings = Settings(auth_enabled=enabled, auth_dir=str(tmp_path / "auth"))
    monkeypatch.setattr("realtor.api.app.get_settings", lambda: settings)
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    return app


@pytest.fixture
def app(db_session, monkeypatch, tmp_path):
    return make_client(db_session, monkeypatch, tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def setup_code(app):
    return app.state.auth.setup_code


def do_setup(client, app, username="household", password=PASSWORD, **extra):
    body = {
        "username": username,
        "password": password,
        "confirm": password,
        "code": setup_code(app),
    }
    body.update(extra)
    return client.post("/api/auth/setup", json=body)


def login(client, username="household", password=PASSWORD, headers=None):
    return client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers=headers or {},
    )


def signed_up(client, app):
    assert do_setup(client, app).status_code == 200
    client.cookies.clear()


# --- auth off -------------------------------------------------------------


def test_auth_off_leaves_api_open(db_session, monkeypatch, tmp_path):
    app = make_client(db_session, monkeypatch, tmp_path, enabled=False)
    with TestClient(app) as c:
        assert c.get("/api/searches").status_code == 200
        # No CSRF header needed either: behaviour unchanged.
        resp = c.post("/api/searches/1/check")
        assert resp.status_code == 404
        status = c.get("/api/auth/status").json()
        assert status == {
            "enabled": False,
            "setup_required": False,
            "authenticated": True,
            "username": None,
        }
        assert c.post("/api/auth/login", json={}).status_code == 404
    assert app.state.auth.setup_code is None
    assert not (tmp_path / "auth").exists()


# --- setup ----------------------------------------------------------------


def test_setup_code_logged_at_startup(db_session, monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="realtor.auth")
    app = make_client(db_session, monkeypatch, tmp_path)
    with TestClient(app):
        code = app.state.auth.setup_code
    assert code and len(code) == 9 and code[4] == "-"
    assert f"Virtual Realtor setup code: {code}" in caplog.text


def test_setup_code_regenerated_each_start(db_session, monkeypatch, tmp_path):
    codes = set()
    for _ in range(3):
        app = make_client(db_session, monkeypatch, tmp_path)
        with TestClient(app):
            codes.add(app.state.auth.setup_code)
    assert len(codes) == 3


def test_status_before_setup(client):
    assert client.get("/api/auth/status").json() == {
        "enabled": True,
        "setup_required": True,
        "authenticated": False,
        "username": None,
    }


def test_api_closed_before_setup(client):
    assert client.get("/api/searches").status_code == 401


def test_setup_creates_user_file_and_logs_in(client, app, tmp_path):
    resp = do_setup(client, app)
    assert resp.status_code == 200
    assert resp.json()["username"] == "household"
    path = tmp_path / "auth" / "user.json"
    data = json.loads(path.read_text())
    assert set(data) == {"username", "password_hash", "created_at"}
    assert data["username"] == "household"
    assert data["password_hash"].startswith("$argon2id$")
    assert PASSWORD not in path.read_text()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    # No temp files left behind.
    assert sorted(p.name for p in path.parent.iterdir()) == ["user.json"]
    # The setup session works straight away and the code is spent.
    assert client.get("/api/searches").status_code == 200
    assert app.state.auth.setup_code is None
    status = client.get("/api/auth/status").json()
    assert status["authenticated"] is True
    assert status["setup_required"] is False


def test_setup_code_accepts_lowercase_without_dash(client, app):
    code = setup_code(app).replace("-", "").lower()
    resp = do_setup(client, app, code=code)
    assert resp.status_code == 200


def test_setup_wrong_code_rejected(client, app, tmp_path):
    resp = do_setup(client, app, code="AAAA-AAAA")
    assert resp.status_code == 403
    assert "setup code" in resp.json()["detail"].lower()
    assert not (tmp_path / "auth" / "user.json").exists()


def test_setup_password_rules(client, app):
    short = do_setup(client, app, password="short pass1", confirm="short pass1")
    assert short.status_code == 400
    assert "12" in short.json()["detail"]
    mismatch = do_setup(client, app, confirm=PASSWORD + "x")
    assert mismatch.status_code == 400
    assert "match" in mismatch.json()["detail"]
    blank = do_setup(client, app, username="   ")
    assert blank.status_code == 400


def test_setup_refused_once_user_exists(client, app):
    code = setup_code(app)
    signed_up(client, app)
    resp = client.post(
        "/api/auth/setup",
        json={
            "username": "intruder",
            "password": PASSWORD,
            "confirm": PASSWORD,
            "code": code,
        },
    )
    assert resp.status_code == 409


def test_no_setup_code_when_user_exists_at_start(
    db_session, monkeypatch, tmp_path, caplog
):
    app = make_client(db_session, monkeypatch, tmp_path)
    with TestClient(app) as c:
        signed_up(c, app)
    caplog.set_level(logging.WARNING, logger="realtor.auth")
    caplog.clear()
    app2 = make_client(db_session, monkeypatch, tmp_path)
    with TestClient(app2):
        assert app2.state.auth.setup_code is None
    assert "setup code" not in caplog.text


# --- login / sessions -----------------------------------------------------


def test_login_sets_session_cookie(client, app, db_session):
    signed_up(client, app)
    resp = login(client)
    assert resp.status_code == 200
    cookie = resp.headers["set-cookie"]
    assert cookie.startswith("vr_session=")
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie or "samesite=lax" in cookie.lower()
    assert "Path=/" in cookie
    assert "Secure" not in cookie
    assert "Max-Age=2592000" in cookie
    assert client.get("/api/searches").status_code == 200
    # Only a hash of the token is stored.
    token = client.cookies["vr_session"]
    digest = hashlib.sha256(token.encode()).hexdigest()
    row = db_session.scalars(
        select(AuthSession).where(AuthSession.token_hash == digest)
    ).one()
    assert token not in row.token_hash
    assert row.expires_at - row.created_at == timedelta(days=30)


def test_secure_cookie_only_over_https(client, app):
    signed_up(client, app)
    resp = login(client, headers={"X-Forwarded-Proto": "https"})
    cookie = resp.headers["set-cookie"]
    assert cookie.startswith("__Host-vr_session=")
    assert "Secure" in cookie and "Path=/" in cookie and "Domain" not in cookie
    resp = login(client, headers={"X-Forwarded-Proto": "http"})
    assert resp.headers["set-cookie"].startswith("vr_session=")
    assert "Secure" not in resp.headers["set-cookie"]


def test_host_prefixed_cookie_is_accepted(client, app):
    signed_up(client, app)
    resp = login(client, headers={"X-Forwarded-Proto": "https"})
    token = resp.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    client.cookies.clear()  # the test client won't send Secure cookies over http
    ok = client.get("/api/searches", headers={"Cookie": f"__Host-vr_session={token}"})
    assert ok.status_code == 200
    out = client.post(
        "/api/auth/logout",
        headers={**CSRF, "Cookie": f"__Host-vr_session={token}", "X-Forwarded-Proto": "https"},
    )
    assert out.status_code == 200
    assert "__Host-vr_session=" in out.headers["set-cookie"]
    again = client.get("/api/searches", headers={"Cookie": f"__Host-vr_session={token}"})
    assert again.status_code == 401


def test_wrong_password_and_unknown_user(client, app):
    signed_up(client, app)
    bad = login(client, password=PASSWORD + "!")
    assert bad.status_code == 401
    other = login(client, username="someone")
    assert other.status_code == 401
    assert bad.json()["detail"] == other.json()["detail"]
    assert "set-cookie" not in bad.headers
    assert client.get("/api/searches").status_code == 401


def test_login_before_setup_is_409(client):
    assert login(client).status_code == 409


def test_logout_ends_session(client, app, db_session):
    signed_up(client, app)
    login(client)
    token = client.cookies["vr_session"]
    digest = hashlib.sha256(token.encode()).hexdigest()
    resp = client.post("/api/auth/logout", headers=CSRF)
    assert resp.status_code == 200
    assert 'vr_session=""' in resp.headers["set-cookie"] or (
        "Max-Age=0" in resp.headers["set-cookie"]
    )
    hashes = db_session.scalars(select(AuthSession.token_hash)).all()
    assert digest not in hashes
    # The old token is useless even if replayed.
    client.cookies.clear()
    client.cookies.set("vr_session", token)
    assert client.get("/api/searches").status_code == 401


def test_expired_session_rejected(client, app, db_session):
    signed_up(client, app)
    login(client)
    db_session.expire_all()
    for row in db_session.scalars(select(AuthSession)):
        row.expires_at = utcnow() - timedelta(seconds=1)
    db_session.commit()
    assert client.get("/api/searches").status_code == 401
    assert client.get("/api/auth/status").json()["authenticated"] is False


def test_garbage_cookie_rejected(client, app):
    signed_up(client, app)
    client.cookies.set("vr_session", "not-a-real-token")
    assert client.get("/api/searches").status_code == 401


def test_deleting_user_file_logs_everyone_out(client, app, tmp_path):
    signed_up(client, app)
    login(client)
    assert client.get("/api/searches").status_code == 200
    (tmp_path / "auth" / "user.json").unlink()
    assert client.get("/api/searches").status_code == 401
    status = client.get("/api/auth/status").json()
    assert status["setup_required"] is True
    assert status["authenticated"] is False
    # A fresh setup code is issued for the new account.
    assert app.state.auth.setup_code


def test_recreated_user_invalidates_old_sessions(client, app, tmp_path):
    signed_up(client, app)
    login(client)
    old = client.cookies["vr_session"]
    (tmp_path / "auth" / "user.json").unlink()
    client.get("/api/auth/status")  # issues a new code
    assert do_setup(client, app).status_code == 200
    client.cookies.clear()
    client.cookies.set("vr_session", old)
    assert client.get("/api/searches").status_code == 401


def test_healthz_and_status_open_without_session(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/api/auth/status").status_code == 200


# --- CSRF belt ------------------------------------------------------------


def test_state_change_needs_json_or_header(client, app, db_session):
    signed_up(client, app)
    login(client)
    # A plain form-style POST (no JSON, no X-Requested-With) is refused.
    resp = client.post(
        "/api/searches",
        content="name=x",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert resp.status_code == 403
    resp = client.post("/api/auth/logout")
    assert resp.status_code == 403
    assert db_session.scalars(select(AuthSession)).all() != []
    # JSON content type or the custom header passes the belt.
    assert client.post("/api/searches/999/check", headers=CSRF).status_code == 404
    resp = client.post(
        "/api/searches",
        json={
            "name": "Boise",
            "criteria": {
                "locations": ["Boise, ID"],
                "finance": {"down_payment_percent": 20},
            },
        },
    )
    assert resp.status_code == 201
    # Reads are not affected.
    assert client.get("/api/searches").status_code == 200


# --- lockout --------------------------------------------------------------


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock(app):
    c = Clock()
    app.state.auth.lockout.clock = c
    return c


def tunnel(ip):
    """Headers nginx's tunnel listener (8081) sends for a Cloudflare visitor."""
    return {"CF-Connecting-IP": ip, "X-Realtor-Tunnel": "1", "X-Real-IP": "172.20.0.9"}


def fail(client, ip="203.0.113.5", header=None):
    headers = {header: ip} if header else tunnel(ip)
    return login(client, password="wrong password!!", headers=headers)


def test_backoff_after_five_failures(client, app, clock):
    signed_up(client, app)
    for _ in range(5):
        assert fail(client).status_code == 401
    resp = fail(client)
    assert resp.status_code == 429
    assert resp.json()["detail"] == (
        "Too many failed attempts. Try again in 1 second."
    )
    assert resp.headers["retry-after"] == "1"
    # Even the right password is refused while waiting.
    right = login(client, headers=tunnel("203.0.113.5"))
    assert right.status_code == 429
    clock.now += 1
    assert fail(client).status_code == 401
    # Delay grows.
    clock.now += 1
    resp = fail(client)
    assert resp.status_code == 429
    clock.now += 1
    assert fail(client).status_code == 401


def test_lockout_after_ten_failures(client, app, clock):
    signed_up(client, app)
    for _ in range(10):
        clock.now += 600  # past any back-off delay
        assert fail(client).status_code == 401
    resp = login(client, headers=tunnel("203.0.113.5"))
    assert resp.status_code == 429
    assert "15 minutes" in resp.json()["detail"]
    clock.now += 14 * 60
    assert login(
        client, headers=tunnel("203.0.113.5")
    ).status_code == 429
    clock.now += 61
    ok = login(client, headers=tunnel("203.0.113.5"))
    assert ok.status_code == 200
    # Success resets the count.
    assert fail(client).status_code == 401


def test_lockout_is_per_client_ip(client, app, clock):
    signed_up(client, app)
    for _ in range(10):
        fail(client, ip="203.0.113.5")
        clock.now += 600
    assert fail(client, ip="203.0.113.5").status_code == 429
    assert login(
        client, headers=tunnel("198.51.100.7")
    ).status_code == 200


def test_cf_connecting_ip_preferred_over_real_ip(client, app, clock):
    signed_up(client, app)
    for _ in range(10):
        login(
            client,
            password="nope nope nope",
            headers={**tunnel("203.0.113.5"), "X-Real-IP": "10.0.0.2"},
        )
        clock.now += 600
    # Same tunnel peer, different visitor: not locked.
    assert login(
        client, headers={**tunnel("198.51.100.7"), "X-Real-IP": "10.0.0.2"}
    ).status_code == 200
    # X-Real-IP is used when no CF header is present.
    for _ in range(10):
        fail(client, ip="192.168.1.20", header="X-Real-IP")
        clock.now += 600
    assert fail(client, ip="192.168.1.20", header="X-Real-IP").status_code == 429
    assert app.state.auth.lockout.is_tracked("203.0.113.5")
    assert not app.state.auth.lockout.is_tracked("10.0.0.2")


def test_wrong_setup_code_counts_toward_lockout(client, app, clock):
    real = setup_code(app)
    for _ in range(10):
        assert do_setup(client, app, code="AAAA-AAAA").status_code == 403
        clock.now += 600
    resp = client.post(
        "/api/auth/setup",
        json={
            "username": "household",
            "password": PASSWORD,
            "confirm": PASSWORD,
            "code": real,
        },
    )
    assert resp.status_code == 429


def test_cf_header_ignored_without_tunnel_marker(client, app, clock):
    """A LAN client (nginx 8080) can't pick its lockout key with CF-Connecting-IP."""
    signed_up(client, app)
    for i in range(10):
        clock.now += 600
        resp = login(
            client,
            password="wrong password!!",
            headers={"CF-Connecting-IP": f"198.51.100.{i}", "X-Real-IP": "192.168.1.30"},
        )
        assert resp.status_code == 401
    # Every spoofed attempt counted against the real LAN address.
    assert app.state.auth.lockout.is_tracked("192.168.1.30")
    assert not app.state.auth.lockout.is_tracked("198.51.100.0")
    resp = login(
        client, headers={"CF-Connecting-IP": "203.0.113.77", "X-Real-IP": "192.168.1.30"}
    )
    assert resp.status_code == 429
    # A marker value other than "1" is not trusted either.
    assert login(
        client,
        headers={
            "CF-Connecting-IP": "203.0.113.78",
            "X-Realtor-Tunnel": "yes",
            "X-Real-IP": "192.168.1.30",
        },
    ).status_code == 429


# --- review fixes ---------------------------------------------------------


def test_reservation_counts_before_the_outcome():
    """A burst can't all run: each attempt is recorded before verifying."""
    lock = Lockout(clock=lambda: 0.0)
    for _ in range(5):
        lock.reserve("203.0.113.5")  # none has reported success or failure yet
    with pytest.raises(Blocked):
        lock.reserve("203.0.113.5")
    lock.success("203.0.113.5")
    lock.reserve("203.0.113.5")


def test_only_two_password_checks_at_once(client, app, monkeypatch):
    signed_up(client, app)
    inside = []
    peak = []
    gate = threading.Lock()

    def slow_verify(user, username, password):
        with gate:
            inside.append(1)
            peak.append(len(inside))
        time.sleep(0.5)
        with gate:
            inside.pop()
        return False

    monkeypatch.setattr(auth_mod, "verify_password", slow_verify)

    def attempt(i):
        return fail(client, ip=f"203.0.113.{i}")

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(attempt, range(6)))
    codes = sorted(r.status_code for r in results)
    assert max(peak) <= 2
    assert codes.count(401) == 2
    assert codes.count(429) == 4
    busy = [r for r in results if r.status_code == 429]
    assert busy[0].json()["detail"].startswith("Too many sign-in attempts right now")
    # Turned away for load, not counted as a guess.
    assert sum(app.state.auth.lockout.is_tracked(f"203.0.113.{i}") for i in range(6)) == 2


def test_ipv6_clients_keyed_by_64():
    class Req:
        def __init__(self, headers):
            self.headers = headers
            self.client = None

    a = client_ip(Req({"x-real-ip": "2001:db8:1:2:aaaa::1"}))
    b = client_ip(Req({"x-real-ip": "2001:db8:1:2:bbbb::9"}))
    c = client_ip(Req({"x-real-ip": "2001:db8:1:3::1"}))
    assert a == b == "2001:db8:1:2::/64"
    assert c != a
    t = client_ip(
        Req({"x-realtor-tunnel": "1", "cf-connecting-ip": "2001:db8:9:9:1:2:3:4"})
    )
    assert t == "2001:db8:9:9::/64"
    assert client_ip(Req({"x-real-ip": "198.51.100.7"})) == "198.51.100.7"


def test_lockout_table_stays_bounded_even_when_all_blocked(monkeypatch):
    monkeypatch.setattr(lockout_mod, "MAX_TRACKED", 50)
    now = [0.0]
    lock = Lockout(clock=lambda: now[0])
    for i in range(500):
        ip = f"10.0.{i // 256}.{i % 256}"
        for _ in range(10):
            try:
                lock.reserve(ip)
            except Blocked:
                pass
        now[0] += 0.001
    assert len(lock._entries) <= 50


def test_tunnel_traffic_refused_when_login_off(db_session, monkeypatch, tmp_path):
    app = make_client(db_session, monkeypatch, tmp_path, enabled=False)
    with TestClient(app) as c:
        for path in ("/api/searches", "/api/auth/status"):
            resp = c.get(path, headers=tunnel("203.0.113.5"))
            assert resp.status_code == 403
            assert resp.json()["detail"] == (
                "Login is off. Set AUTH_ENABLED=true before using the domain."
            )
        # LAN traffic is unaffected; health checks too.
        assert c.get("/api/searches").status_code == 200
        assert c.get("/healthz", headers=tunnel("203.0.113.5")).status_code == 200


def test_failures_and_lockouts_logged_with_ip_only(client, app, clock, caplog):
    signed_up(client, app)
    caplog.set_level(logging.WARNING, logger="realtor.auth")
    caplog.clear()
    for _ in range(10):
        clock.now += 600
        fail(client, ip="203.0.113.44")
    text = caplog.text
    assert "Failed sign-in from 203.0.113.44" in text
    assert "locked for 15 minutes: 203.0.113.44" in text
    assert "wrong password" not in text and "household" not in text
    caplog.clear()
    (app.state.auth.store.path).unlink()
    client.get("/api/auth/status")
    caplog.clear()
    client.post(
        "/api/auth/setup",
        json={"username": "u", "password": PASSWORD, "confirm": PASSWORD, "code": "ZZZZ-ZZZZ"},
        headers={"X-Real-IP": "192.168.1.77"},
    )
    assert "Wrong setup code from 192.168.1.77" in caplog.text
    assert "ZZZZ" not in caplog.text


def test_corrupt_user_file_means_setup_again(client, app, tmp_path, caplog):
    signed_up(client, app)
    path = tmp_path / "auth" / "user.json"
    path.write_text("{not json")
    caplog.set_level(logging.ERROR, logger="realtor.auth")
    status = client.get("/api/auth/status")
    assert status.status_code == 200
    assert status.json()["setup_required"] is True
    assert "user.json" in caplog.text
    # Setup still needs the (new) code, and then replaces the broken file.
    bad = do_setup(client, app, code="AAAA-AAAA")
    assert bad.status_code == 403
    assert do_setup(client, app).status_code == 200
    assert json.loads(path.read_text())["username"] == "household"


def test_parallel_guesses_from_one_address_are_reserved(client, app, monkeypatch):
    signed_up(client, app)
    for _ in range(4):
        app.state.auth.lockout.failure("203.0.113.60")
    calls = []

    def slow_verify(user, username, password):
        calls.append(1)
        time.sleep(0.5)
        return False

    monkeypatch.setattr(auth_mod, "verify_password", slow_verify)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: fail(client, ip="203.0.113.60"), range(2)))
    # The 5th guess was counted before verifying, so its twin had to wait.
    assert len(calls) == 1
    assert sorted(r.status_code for r in results) == [401, 429]


def test_corrupt_user_file_logged_once(client, app, tmp_path, caplog):
    signed_up(client, app)
    (tmp_path / "auth" / "user.json").write_text("{not json")
    caplog.set_level(logging.ERROR, logger="realtor.auth")
    caplog.clear()
    for _ in range(3):
        assert client.get("/api/auth/status").json()["setup_required"] is True
    assert caplog.text.count("unreadable") == 1


@pytest.mark.parametrize("breakage", ["permissions", "directory"])
def test_unreadable_user_file_fails_closed(app, tmp_path, caplog, breakage):
    from realtor.auth.store import UserStore

    store = UserStore(tmp_path / "broken")
    store.dir.mkdir(parents=True)
    if breakage == "permissions":
        store.path.write_text("{}")
        store.path.chmod(0)
        if os.access(store.path, os.R_OK):
            pytest.skip("running as root: permissions are not enforced")
    else:
        store.path.mkdir()
    caplog.set_level(logging.ERROR, logger="realtor.auth")
    with pytest.raises(OSError):
        store.load()
    assert "user.json" in caplog.text
    # Through the API: an error, never "no account, please set up".
    # (At startup the same error stops the api, which also fails closed.)
    with TestClient(app, raise_server_exceptions=False) as c:
        app.state.auth.store = store
        resp = c.get("/api/auth/status")
        assert resp.status_code == 500
        assert c.get("/api/searches").status_code in (401, 500)  # never open
    if breakage == "permissions":
        store.path.chmod(0o600)
