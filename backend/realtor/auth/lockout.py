"""Per-client-IP guessing limits for login and the setup code.

Kept in memory: the api runs as a single process, and a restart only
forgets counts (the nginx rate limit still applies).

After FREE_FAILURES failures each further attempt must wait
2**(failures - FREE_FAILURES) seconds; after LOCK_FAILURES the address
is locked for LOCK_SECONDS. A success clears the address.

Callers reserve() an attempt before checking the password: the attempt is
counted as a failure up front and cleared by success(), so a burst of
parallel guesses from one address cannot all slip past the check.
"""

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

FREE_FAILURES = 5
LOCK_FAILURES = 10
LOCK_SECONDS = 15 * 60
# Entries untouched this long are dropped when the table gets big.
FORGET_SECONDS = 24 * 60 * 60
MAX_TRACKED = 10_000


@dataclass
class _Entry:
    failures: int = 0
    blocked_until: float = 0.0
    last: float = 0.0


class Blocked(Exception):
    def __init__(self, retry_after: int, locked: bool) -> None:
        self.retry_after = retry_after
        self.locked = locked
        if locked:
            msg = (
                "Too many failed attempts. Sign-in is locked for 15 minutes "
                "from this address."
            )
        else:
            unit = "second" if retry_after == 1 else "seconds"
            msg = f"Too many failed attempts. Try again in {retry_after} {unit}."
        super().__init__(msg)


class Lockout:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._entries: dict[str, _Entry] = {}
        self._lock = threading.Lock()

    def check(self, ip: str) -> None:
        """Raise Blocked when this address must wait before trying again."""
        with self._lock:
            self._check(ip)

    def reserve(self, ip: str) -> int:
        """Atomically check and count an attempt; returns the failure count.

        Raises Blocked if the address must wait.
        """
        with self._lock:
            self._check(ip)
            return self._record(ip)

    def failure(self, ip: str) -> int:
        with self._lock:
            return self._record(ip)

    def _check(self, ip: str) -> None:
        entry = self._entries.get(ip)
        now = self.clock()
        if entry is None or now >= entry.blocked_until:
            return
        raise Blocked(
            max(1, math.ceil(entry.blocked_until - now)),
            entry.failures >= LOCK_FAILURES,
        )

    def _record(self, ip: str) -> int:
        now = self.clock()
        if len(self._entries) >= MAX_TRACKED:
            self._prune(now)
        entry = self._entries.setdefault(ip, _Entry())
        if entry.failures >= LOCK_FAILURES and now >= entry.blocked_until:
            entry.failures = 0  # lock served: start counting afresh
        entry.failures += 1
        entry.last = now
        if entry.failures >= LOCK_FAILURES:
            entry.blocked_until = now + LOCK_SECONDS
        elif entry.failures >= FREE_FAILURES:
            entry.blocked_until = now + 2 ** (entry.failures - FREE_FAILURES)
        return entry.failures

    def success(self, ip: str) -> None:
        with self._lock:
            self._entries.pop(ip, None)

    def is_tracked(self, ip: str) -> bool:
        with self._lock:
            return ip in self._entries

    def _prune(self, now: float) -> None:
        stale = [
            ip
            for ip, e in self._entries.items()
            if now >= e.blocked_until and now - e.last > FORGET_SECONDS
        ]
        for ip in stale:
            del self._entries[ip]
        if len(self._entries) >= MAX_TRACKED:
            # Still full (e.g. a flood from many addresses): drop the least
            # recently seen entries, blocked or not, down to 3/4 of the cap.
            # Memory stays bounded; an evicted address just starts afresh.
            oldest = sorted((e.last, ip) for ip, e in self._entries.items())
            excess = len(self._entries) - (MAX_TRACKED * 3) // 4
            for _, ip in oldest[:excess]:
                del self._entries[ip]
