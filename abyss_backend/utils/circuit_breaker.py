"""Circuit breakers for external hosts (Brave, Wikimedia and the other public
image APIs): after FAILURES_TO_OPEN failures in a row a host is skipped for
COOLDOWN_SECONDS, so an answer never waits on a service that is down -- its
images just come from the other sources. Then one trial call goes through:
success closes the circuit, failure opens it for another cooldown.

Per process and in memory: each server learns on its own, which is enough to
stop hammering a host that is down.
"""
from __future__ import annotations

import time
from collections.abc import Callable

FAILURES_TO_OPEN = 5
COOLDOWN_SECONDS = 60.0


class CircuitBreaker:
    def __init__(self, failures_to_open: int = FAILURES_TO_OPEN, cooldown: float = COOLDOWN_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._failures_to_open = failures_to_open
        self._cooldown = cooldown
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None
        self._trial = False  # the one call let through after a cooldown, while it runs

    def allow(self) -> bool:
        """Whether a call may go out now."""
        if self._opened_at is None:
            return True
        if self._trial or self._clock() - self._opened_at < self._cooldown:
            return False
        self._trial = True
        return True

    def record(self, ok: bool) -> None:
        """The outcome of an allowed call."""
        if ok:
            self._failures, self._opened_at, self._trial = 0, None, False
            return
        if self._opened_at is not None:  # the trial failed: wait another cooldown
            self._opened_at, self._trial = self._clock(), False
            return
        self._failures += 1
        if self._failures >= self._failures_to_open:
            self._opened_at, self._failures = self._clock(), 0


_breakers: dict[str, CircuitBreaker] = {}


def breaker_for(host: str) -> CircuitBreaker:
    """The host's breaker (made on first use)."""
    return _breakers.setdefault(host, CircuitBreaker())


def reset_all() -> None:
    """Forget every host's state (tests)."""
    _breakers.clear()
