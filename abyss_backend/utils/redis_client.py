"""Redis: state and caches shared by every server process and kept across
restarts -- Upstash in production, the Compose service locally (compose.yaml).

ABYSS_CONFIG.REDIS::

    {"url": "rediss://default:<password>@<host>.upstash.io:6379"}   # production
    {"url": "redis://localhost:6380"}                               # docker compose up redis

Optional by design: with no url, or while Redis is failing, `call` returns None
and each feature keeps its in-process fallback, so Redis is never a single
point of failure. A circuit breaker stops trying a failing Redis on every
request: after a few failures in a row it is skipped for a cooldown, then one
trial call decides.

Every command counts against the plan's budget (Upstash's free tier: 500K a
month), so the client sends none of its own: no health-check PINGs, no client
name or library info on connect, and one immediate retry instead of a backoff
(a request never waits on a struggling Redis -- it falls back).

Keys: key("area", id) -> "abyss:area:id"; every write gives an expiry, and the
server evicts the least recently used keys when full.
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar
from urllib.parse import urlsplit

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import RedisError

from config import config
from utils.circuit_breaker import CircuitBreaker

logger = logging.getLogger(__name__)
T = TypeVar("T")

PREFIX = "abyss"
# A command answers in milliseconds from the same region: past this, fall back.
TIMEOUT_SECONDS = 2.0
MAX_CONNECTIONS = 20
FAILURES_TO_OPEN = 3
COOLDOWN_SECONDS = 30.0


def _configured_url() -> str | None:
    """REDIS.url when it is a redis:// or rediss:// address; otherwise None (said once)."""
    url = ((config.get("REDIS") or {}).get("url") or "").strip()
    if not url:
        return None
    if urlsplit(url).scheme not in ("redis", "rediss"):
        logger.warning("ABYSS_CONFIG.REDIS.url isn't a redis:// or rediss:// address: Redis stays off")
        return None
    return url


URL = _configured_url()
_client: Redis | None = None
_breaker = CircuitBreaker(failures_to_open=FAILURES_TO_OPEN, cooldown=COOLDOWN_SECONDS)


def new_client(url: str) -> Redis:
    """A client with the shared settings (one pool of connections)."""
    return Redis.from_url(
        url,
        decode_responses=True,
        socket_timeout=TIMEOUT_SECONDS,
        socket_connect_timeout=TIMEOUT_SECONDS,
        max_connections=MAX_CONNECTIONS,
        retry=Retry(NoBackoff(), 1),
        health_check_interval=0,
        driver_info=None,  # no CLIENT SETINFO on each new connection
    )


def key(area: str, *parts: object) -> str:
    """The key for `parts` in `area`: abyss:<area>:<part>:..."""
    return ":".join((PREFIX, area, *(str(part) for part in parts)))


def enabled() -> bool:
    """Whether Redis is configured (it may still be failing)."""
    return URL is not None


async def call(command: Callable[[Redis], Awaitable[T]]) -> T | None:
    """`command` run on the shared client -- e.g. ``await call(lambda r: r.get(k))``.

    None when Redis is off, its circuit is open, or the command fails (logged):
    the caller then does without it. A command that returns None itself (a
    missing key) reads the same -- for a cache, a miss either way.
    """
    global _client
    if URL is None or not _breaker.allow():
        return None
    if _client is None:
        _client = new_client(URL)
    try:
        result = await command(_client)
    except (RedisError, OSError) as exc:
        _breaker.record(False)
        logger.warning("Redis command failed, falling back: %s", type(exc).__name__)
        return None
    _breaker.record(True)
    return result


async def check_redis() -> None:
    """At startup: say whether Redis is on (one PING), never failing the start."""
    if URL is None:
        logger.info("Redis: not configured -- in-process fallbacks only")
        return
    host = urlsplit(URL).hostname
    if await call(lambda r: r.ping()):
        logger.info("Redis: connected (%s)", host)
    else:
        logger.warning("Redis: unreachable (%s) -- in-process fallbacks until it answers", host)


async def close_redis() -> None:
    """Close the shared client's connections (app shutdown)."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
