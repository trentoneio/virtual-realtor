"""The one account, kept as a password hash in AUTH_DIR/user.json."""

import json
import logging
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

log = logging.getLogger("realtor.auth")

_hasher = PasswordHasher()  # argon2id with the library's current defaults
# Verified against when the username is wrong, so both failures take as long.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


@dataclass(frozen=True)
class User:
    username: str
    password_hash: str
    created_at: str


class UserExists(Exception):
    pass


class UserStore:
    def __init__(self, directory: str | Path) -> None:
        self.dir = Path(directory)
        self.path = self.dir / "user.json"
        self._reported_corrupt = False

    def load(self) -> User | None:
        """The account, or None if there is none (or the file is unreadable)."""
        try:
            data = json.loads(self.path.read_text())
            user = User(
                username=str(data["username"]),
                password_hash=str(data["password_hash"]),
                created_at=str(data["created_at"]),
            )
            self._reported_corrupt = False
            return user
        except FileNotFoundError:
            self._reported_corrupt = False
            return None
        except (ValueError, KeyError, TypeError) as exc:
            # Garbled contents: treated as no account, so setup (which still
            # needs the code) replaces it. Reported once, not per request.
            if not self._reported_corrupt:
                log.error(
                    "Login file %s is unreadable (%s); create the login again.",
                    self.path,
                    exc.__class__.__name__,
                )
                self._reported_corrupt = True
            return None
        except OSError as exc:
            # Can't read it at all (permissions, a directory in the way):
            # fail closed rather than offer setup to whoever asks first.
            log.error(
                "Cannot read login file %s (%s); fix its owner or mode "
                "(the api runs as uid 10001).",
                self.path,
                exc.__class__.__name__,
            )
            raise

    def create(self, username: str, password: str) -> User:
        """Write user.json atomically (0600); refuse if one already exists."""
        user = User(
            username=username,
            password_hash=_hasher.hash(password),
            created_at=datetime.now(UTC).isoformat(),
        )
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / f".user.json.{secrets.token_hex(8)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w") as f:
                os.fchmod(f.fileno(), 0o600)
                json.dump(user.__dict__, f)
                f.flush()
                os.fsync(f.fileno())
            try:
                # link() fails if user.json exists: no clobbering a racing setup.
                os.link(tmp, self.path)
            except FileExistsError:
                if self.load() is not None:
                    raise UserExists() from None
                os.replace(tmp, self.path)  # the existing file was corrupt
        finally:
            tmp.unlink(missing_ok=True)
        return user


def verify_password(user: User | None, username: str, password: str) -> bool:
    """Constant-ish time check of a username and password against the user."""
    name_ok = user is not None and secrets.compare_digest(
        user.username.encode(), username.encode()
    )
    target = user.password_hash if user is not None else _DUMMY_HASH
    try:
        pw_ok = _hasher.verify(target, password)
    except (VerificationError, InvalidHashError):
        pw_ok = False
    return name_ok and pw_ok
