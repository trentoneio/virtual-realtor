"""Login endpoints and the guard that closes /api when login is on."""

import hashlib
import ipaddress
import logging
import secrets
import sys
import threading
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from realtor.api.routes_searches import get_session
from realtor.auth.lockout import LOCK_FAILURES, Blocked, Lockout
from realtor.auth.store import User, UserExists, UserStore, verify_password
from realtor.db.models import AuthSession, utcnow

log = logging.getLogger("realtor.auth")
if not log.handlers:
    # Uvicorn configures only its own loggers; make sure the setup code
    # reaches `docker logs` (propagation stays on for tests).
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("%(levelname)s:  %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)

# Over HTTPS the cookie gets the __Host- prefix (browser-enforced: Secure,
# Path=/, no Domain); plain-HTTP LAN visits use the bare name.
COOKIE = "vr_session"
SECURE_COOKIE = "__Host-vr_session"
# At most this many argon2 computations at once; more are turned away so a
# flood of sign-ins can't exhaust the Pi's CPU and memory.
HASH_SLOTS = threading.BoundedSemaphore(2)
SESSION_DAYS = 30
SESSION_SECONDS = SESSION_DAYS * 24 * 60 * 60
LAST_SEEN_EVERY = timedelta(minutes=5)
MIN_PASSWORD = 12
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I

# Paths open without a session when login is on.
OPEN_PATHS = frozenset(
    {"/healthz", "/api/auth/status", "/api/auth/login", "/api/auth/setup"}
)
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

NOT_SIGNED_IN = "Sign in to continue."
WRONG_LOGIN = "Wrong username or password."
WRONG_CODE = "That setup code is wrong. Check `docker logs realtor-api` on the Pi."
CSRF_REFUSED = "Request refused: missing X-Requested-With header."
BUSY = "Too many sign-in attempts right now — try again shortly."
TUNNEL_WITHOUT_LOGIN = "Login is off. Set AUTH_ENABLED=true before using the domain."


class AuthState:
    def __init__(self, enabled: bool, directory: str) -> None:
        self.enabled = enabled
        self.store = UserStore(directory)
        self.lockout = Lockout()
        self.setup_code: str | None = None
        self._lock = threading.Lock()

    def ensure_setup_code(self) -> None:
        """Issue (and log) a setup code while no account exists."""
        with self._lock:
            if self.setup_code is not None or self.store.load() is not None:
                return
            raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
            self.setup_code = f"{raw[:4]}-{raw[4:]}"
            log.warning("Virtual Realtor setup code: %s", self.setup_code)

    def take_setup_code(self, given: str) -> bool:
        with self._lock:
            code = self.setup_code
            ok = code is not None and secrets.compare_digest(
                _norm_code(given).encode(), _norm_code(code).encode()
            )
            return ok

    def clear_setup_code(self) -> None:
        with self._lock:
            self.setup_code = None


def _norm_code(code: str) -> str:
    return "".join(code.split()).replace("-", "").upper()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# nginx sets this to "1" on its tunnel listener (8081, reachable only from
# the realtor-proxy network) and always overwrites it on the LAN listener,
# so a LAN client cannot claim to be tunnel traffic.
TUNNEL_HEADER = "x-realtor-tunnel"


def client_ip(request: Request) -> str:
    """Cloudflare's visitor address for tunnel traffic, else nginx's peer."""
    headers = [request.headers.get("x-real-ip", "")]
    if _is_tunnel(request):
        headers.insert(0, request.headers.get("cf-connecting-ip", ""))
    for value in headers:
        value = value.strip()
        if value:
            return _client_key(value[:64])
    return _client_key(request.client.host) if request.client else "unknown"


def _client_key(addr: str) -> str:
    """IPv6 clients are keyed by their /64 (one home or host gets many)."""
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return addr
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def _is_tunnel(request: Request) -> bool:
    return request.headers.get(TUNNEL_HEADER) == "1"


def _token(request: Request) -> str | None:
    return request.cookies.get(SECURE_COOKIE) or request.cookies.get(COOKIE)


def _https(request: Request) -> bool:
    return request.headers.get("x-forwarded-proto", "").lower() == "https"


def _state(request: Request) -> AuthState:
    return request.app.state.auth


def current_user(request: Request, session: Session) -> User | None:
    """The user if the request carries a live session for the current account."""
    token = _token(request)
    if not token:
        return None
    user = _state(request).store.load()
    if user is None:
        return None
    row = session.scalar(
        select(AuthSession).where(AuthSession.token_hash == _hash(token))
    )
    now = utcnow()
    if (
        row is None
        or row.expires_at <= now
        or not secrets.compare_digest(row.user_created_at, user.created_at)
    ):
        return None
    if now - row.last_seen > LAST_SEEN_EVERY:
        row.last_seen = now
        session.commit()
    return user


def _csrf_ok(request: Request) -> bool:
    if request.method in SAFE_METHODS:
        return True
    if request.headers.get("x-requested-with"):
        return True
    ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
    return ctype == "application/json"


def guard(request: Request, session: Session = Depends(get_session)) -> None:
    """App-wide dependency: with login on, /api needs a session."""
    auth = _state(request)
    if not auth.enabled:
        # Fail closed: an open app must not be served to the internet.
        if _is_tunnel(request) and request.scope["path"] != "/healthz":
            raise HTTPException(403, TUNNEL_WITHOUT_LOGIN)
        return
    if not _csrf_ok(request):
        raise HTTPException(403, CSRF_REFUSED)
    if request.scope["path"] in OPEN_PATHS:
        return
    if current_user(request, session) is None:
        raise HTTPException(401, NOT_SIGNED_IN)


def _require_enabled(request: Request) -> AuthState:
    auth = _state(request)
    if not auth.enabled:
        raise HTTPException(404, "Login is turned off.")
    return auth


def _log_failure(what: str, ip: str, failures: int) -> None:
    """Log a failed guess by address only (never the username or secret)."""
    if failures >= LOCK_FAILURES:
        log.warning("%s; sign-in locked for 15 minutes: %s", what, ip)
    else:
        log.warning("%s from %s (%d in a row)", what, ip, failures)


def _blocked_response(exc: Blocked) -> JSONResponse:
    return JSONResponse(
        {"detail": str(exc)},
        status_code=429,
        headers={"Retry-After": str(exc.retry_after)},
    )


def _start_session(
    request: Request, response: Response, session: Session, user: User
) -> None:
    now = utcnow()
    session.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    token = secrets.token_urlsafe(32)
    session.add(
        AuthSession(
            token_hash=_hash(token),
            user_created_at=user.created_at,
            created_at=now,
            expires_at=now + timedelta(days=SESSION_DAYS),
            last_seen=now,
        )
    )
    session.commit()
    https = _https(request)
    response.set_cookie(
        SECURE_COOKIE if https else COOKIE,
        token,
        max_age=SESSION_SECONDS,
        path="/",
        httponly=True,
        samesite="lax",
        secure=https,
    )


class StatusOut(BaseModel):
    enabled: bool
    setup_required: bool
    authenticated: bool
    username: str | None


class SetupIn(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=1024)
    confirm: str = Field(max_length=1024)
    code: str = Field(max_length=64)


class LoginIn(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=1024)


class UserOut(BaseModel):
    username: str


class OkOut(BaseModel):
    ok: Literal[True] = True


router = APIRouter(prefix="/api/auth")


@router.get("/status", response_model=StatusOut)
def status(request: Request, session: Session = Depends(get_session)):
    auth = _state(request)
    if not auth.enabled:
        return StatusOut(
            enabled=False, setup_required=False, authenticated=True, username=None
        )
    user = auth.store.load()
    if user is None:
        auth.ensure_setup_code()
        return StatusOut(
            enabled=True, setup_required=True, authenticated=False, username=None
        )
    current = current_user(request, session)
    return StatusOut(
        enabled=True,
        setup_required=False,
        authenticated=current is not None,
        username=current.username if current else None,
    )


@router.post("/setup", response_model=UserOut)
def setup(
    body: SetupIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    auth: AuthState = Depends(_require_enabled),
):
    ip = client_ip(request)
    try:
        auth.lockout.check(ip)
    except Blocked as exc:
        return _blocked_response(exc)
    if auth.store.load() is not None:
        raise HTTPException(409, "A login already exists. Sign in instead.")
    try:
        failures = auth.lockout.reserve(ip)
    except Blocked as exc:
        return _blocked_response(exc)
    if not auth.take_setup_code(body.code):
        _log_failure("Wrong setup code", ip, failures)
        raise HTTPException(403, WRONG_CODE)
    auth.lockout.success(ip)
    username = body.username.strip()
    if not username or len(username) > 64 or not username.isprintable():
        raise HTTPException(400, "Pick a username of 1–64 ordinary characters.")
    if len(body.password) < MIN_PASSWORD:
        raise HTTPException(
            400, f"Use a password of at least {MIN_PASSWORD} characters."
        )
    if body.password != body.confirm:
        raise HTTPException(400, "The two passwords don't match.")
    if not HASH_SLOTS.acquire(blocking=False):
        raise HTTPException(429, BUSY)
    try:
        user = auth.store.create(username, body.password)
    except UserExists:
        raise HTTPException(409, "A login already exists. Sign in instead.")
    finally:
        HASH_SLOTS.release()
    auth.clear_setup_code()
    log.warning("Virtual Realtor login created for %r", username)
    _start_session(request, response, session, user)
    return UserOut(username=user.username)


@router.post("/login", response_model=UserOut)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    auth: AuthState = Depends(_require_enabled),
):
    ip = client_ip(request)
    try:
        auth.lockout.check(ip)
    except Blocked as exc:
        return _blocked_response(exc)
    user = auth.store.load()
    if user is None:
        raise HTTPException(409, "Create your login first.")
    if not HASH_SLOTS.acquire(blocking=False):
        raise HTTPException(429, BUSY)
    try:
        try:
            failures = auth.lockout.reserve(ip)
        except Blocked as exc:
            return _blocked_response(exc)
        ok = verify_password(user, body.username.strip(), body.password)
    finally:
        HASH_SLOTS.release()
    if not ok:
        _log_failure("Failed sign-in", ip, failures)
        raise HTTPException(401, WRONG_LOGIN)
    auth.lockout.success(ip)
    _start_session(request, response, session, user)
    return UserOut(username=user.username)


@router.post("/logout", response_model=OkOut)
def logout(
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    _auth: AuthState = Depends(_require_enabled),
):
    token = _token(request)
    if token:
        session.execute(
            delete(AuthSession).where(AuthSession.token_hash == _hash(token))
        )
        session.commit()
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax")
    if _https(request):
        response.delete_cookie(
            SECURE_COOKIE, path="/", httponly=True, samesite="lax", secure=True
        )
    return OkOut()
