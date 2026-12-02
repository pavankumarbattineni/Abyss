"""Request rate limits: how often one user, IP address or API key may do
something, so a script or a stuck client can't flood the app.

A sliding window per (limit, who): this minute's count plus the share of the
previous minute's still inside the window -- smooth at window edges, two
numbers per key. Over the limit, the request gets a 429 with Retry-After.

Shared limits are counted in Redis, so every server counts the same requests:
one atomic script per request (one command). Without Redis, or while it fails,
each process counts on its own (_Windows) -- exact while one server runs. The
image proxy is counted per process anyway: it is hit once for every image a
page shows, and a per-process count is enough to stop a flood.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status

from utils import redis_client


@dataclass(frozen=True)
class Limit:
    name: str
    requests: int
    per_seconds: float = 60.0
    # Counted across all servers (Redis); False: per process only.
    shared: bool = True


# Sending a chat message (a send or a new chat with its first message), per user.
CHAT = Limit("chat", 20)
# Signing in and refreshing tokens, per IP address (attempts count, failed or not).
SIGN_IN = Limit("sign_in", 10)
# Images shown through the image proxy, per IP address.
IMAGE_PROXY = Limit("image_proxy", 120, shared=False)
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

# KEYS: this window's count, the previous window's. ARGV: the limit, the share
# of the previous window still inside the sliding window, the counts' lifetime (ms).
# 1 when the request is counted, 0 when it is over the limit.
_HIT = """
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local previous = tonumber(redis.call('GET', KEYS[2]) or '0')
if previous * tonumber(ARGV[2]) + current + 1 > tonumber(ARGV[1]) then
  return 0
end
redis.call('INCR', KEYS[1])
redis.call('PEXPIRE', KEYS[1], ARGV[3])
return 1
"""
_UNKNOWN = object()  # Redis couldn't count it


async def _shared_hit(limit: Limit, who: str, clock: Callable[[], float] = time.time) -> int | None | object:
    """As _Windows.hit, counted in Redis (wall-clock windows, the same on every
    server); _UNKNOWN when Redis can't count it."""
    now = clock()
    index, into = int(now // limit.per_seconds), (now % limit.per_seconds) / limit.per_seconds
    # One hash tag per (limit, who): both keys live together on a Redis cluster too.
    tag = "{" + f"{limit.name}:{who}" + "}"
    counted = await redis_client.run_script(
        _HIT,
        [redis_client.key("rate", tag, index), redis_client.key("rate", tag, index - 1)],
        [limit.requests, 1 - into, int(limit.per_seconds * 2 * 1000)],
    )
    if counted is None:
        return _UNKNOWN
    return None if counted else max(1, math.ceil((1 - into) * limit.per_seconds))


async def enforce(limit: Limit, who: str) -> None:
    """Count a request against `limit` for `who`; raise a 429 when over it."""
    wait = await _shared_hit(limit, who) if limit.shared and redis_client.enabled() else _UNKNOWN
    if wait is _UNKNOWN:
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
        await enforce(limit, client_ip(request))
    return dependency


def per_user(limit: Limit):
    """A route dependency: `limit` per signed-in user (JWT or API key)."""
    from utils.auth import get_current_user_flexible  # utils.auth uses enforce: imported here, not at the top

    async def dependency(user_id: str = Depends(get_current_user_flexible)) -> None:
        await enforce(limit, user_id)
    return dependency


def reset_all() -> None:
    """Forget every count kept in this process (tests)."""
    _windows._counts.clear()
