import hashlib
import json
import logging
import os
import stat
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from realtor.api.app import create_app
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
    assert "Secure" in resp.headers["set-cookie"]
    resp = login(client, headers={"X-Forwarded-Proto": "http"})
    assert "Secure" not in resp.headers["set-cookie"]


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
