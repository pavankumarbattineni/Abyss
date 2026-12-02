"""Request rate limits: how often one user, IP address or API key may do
something, so a script or a stuck client can't flood the app.

A sliding window per (limit, who): this minute's count plus the share of the
previous minute's still inside the window -- smooth at window edges, two
numbers per key. Over the limit, the request gets a 429 with Retry-After.

Kept in memory, per process: exact while one server runs (as today). Running
several, _Windows is the one piece to back with a shared store (Redis).
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status


@dataclass(frozen=True)
class Limit:
    name: str
    requests: int
    per_seconds: float = 60.0


# Sending a chat message (a send or a new chat with its first message), per user.
CHAT = Limit("chat", 20)
# Signing in and refreshing tokens, per IP address (attempts count, failed or not).
SIGN_IN = Limit("sign_in", 10)
# Images shown through the image proxy, per IP address.
IMAGE_PROXY = Limit("image_proxy", 120)
# Every request made with an API key (the public API), per key.
API_KEY = Limit("api_key", 60)


class _Windows:
    """Sliding-window counters: key -> (window index, count in it, count in the one before)."""

    MAX_KEYS = 50_000  # past this, keys idle for two windows are dropped

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._counts: dict[str, tuple[int, int, int]] = {}

    def hit(self, key: str, requests: int, per_seconds: float) -> int | None:
        """Count one request; None if allowed, else the seconds to wait."""
        now = self._clock()
        index, into = int(now // per_seconds), (now % per_seconds) / per_seconds
        start, current, previous = self._counts.get(key, (index, 0, 0))
        if index != start:
            previous, current = (current if index == start + 1 else 0), 0
        used = previous * (1 - into) + current
        if used + 1 > requests:
            self._counts[key] = (index, current, previous)
            return max(1, math.ceil((1 - into) * per_seconds))
        self._counts[key] = (index, current + 1, previous)
        if len(self._counts) > self.MAX_KEYS:
            self._counts = {k: v for k, v in self._counts.items() if v[0] >= index - 1}
        return None


_windows = _Windows()


def enforce(limit: Limit, who: str) -> None:
    """Count a request against `limit` for `who`; raise a 429 when over it."""
    wait = _windows.hit(f"{limit.name}:{who}", limit.requests, limit.per_seconds)
    if wait is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many requests. Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )


def client_ip(request: Request) -> str:
    """The caller's address (uvicorn's proxy headers make it the real client behind Render)."""
    return request.client.host if request.client else "unknown"


def per_ip(limit: Limit):
    """A route dependency: `limit` per client IP address."""
    async def dependency(request: Request) -> None:
        enforce(limit, client_ip(request))
    return dependency


def per_user(limit: Limit):
    """A route dependency: `limit` per signed-in user (JWT or API key)."""
    from utils.auth import get_current_user_flexible  # utils.auth uses enforce: imported here, not at the top

    async def dependency(user_id: str = Depends(get_current_user_flexible)) -> None:
        enforce(limit, user_id)
    return dependency


def reset_all() -> None:
    """Forget every count (tests)."""
    _windows._counts.clear()
