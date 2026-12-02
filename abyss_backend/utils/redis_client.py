"""Redis: state and caches shared by every server process and kept across
restarts -- Upstash in production, the Compose service locally (compose.yaml).

ABYSS_CONFIG.REDIS::

    {"url": "rediss://default:<password>@<host>.upstash.io:6379",   # production
     "daily_command_budget": 16000,                                # optional: warn near it (redis_usage.py)
     "prefix": "abyss"}                                            # optional: keys' first part (default abyss)
    {"url": "redis://localhost:6380"}                               # docker compose up -d redis

The prefix lets environments share one Redis without touching each other's
keys (e.g. "abyss-staging"); every key and channel starts with it.

Optional by design: with no url, or while Redis is failing, `call` returns None
and each feature keeps its in-process fallback, so Redis is never a single
point of failure. A circuit breaker stops trying a failing Redis on every
request: after a few failures in a row it is skipped for a cooldown, then one
trial call decides.

Commands are what a hosted Redis bills (and Upstash's free tier caps), so the
client sends none of its own -- no health-check PINGs, no client name or
library info on connect -- and retries once at once instead of backing off: a
request never waits on a struggling Redis, it falls back. Every command sent is
counted (redis_usage.py).

Two connection pools: one for ordinary commands (short timeouts) and one for
blocking reads (a stream's next chunks), whose replies can take as long as the
block. Pub/sub listeners hold one connection each (`listen`).

Keys: key("area", id) -> "abyss:area:id"; every write gives an expiry, and the
server evicts the least recently used keys when full.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar
from urllib.parse import urlsplit

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.commands.core import AsyncScript
from redis.exceptions import RedisError

from config import config
from utils import redis_usage
from utils.circuit_breaker import CircuitBreaker

logger = logging.getLogger(__name__)
T = TypeVar("T")

DEFAULT_PREFIX = "abyss"
# A command answers in milliseconds from the same region: past this, fall back.
TIMEOUT_SECONDS = 2.0
MAX_CONNECTIONS = 50
# Blocking reads wait at most this long server-side; their socket allows a margin.
BLOCK_SECONDS = 15.0
MAX_BLOCKING_CONNECTIONS = 200
FAILURES_TO_OPEN = 3
COOLDOWN_SECONDS = 30.0
# A pub/sub listener checks its connection this often (one PING) and, when it
# drops, connects again after this pause.
LISTEN_HEALTH_SECONDS = 300
LISTEN_RECONNECT_SECONDS = 5.0


def _configured_url() -> str | None:
    """REDIS.url when it is a redis:// or rediss:// address; otherwise None (said once)."""
    url = ((config.get("REDIS") or {}).get("url") or "").strip()
    if not url:
        return None
    if urlsplit(url).scheme not in ("redis", "rediss"):
        logger.warning("ABYSS_CONFIG.REDIS.url isn't a redis:// or rediss:// address: Redis stays off")
        return None
    return url


def _configured_prefix() -> str:
    """REDIS.prefix without stray colons; DEFAULT_PREFIX when unset or empty."""
    prefix = str((config.get("REDIS") or {}).get("prefix") or "").strip().strip(":")
    return prefix or DEFAULT_PREFIX


class _CountingRedis(Redis):
    """Counts every command it sends (scripts included: one EVALSHA each)."""

    async def execute_command(self, *args: Any, **options: Any) -> Any:
        redis_usage.count()
        return await super().execute_command(*args, **options)


URL = _configured_url()
PREFIX = _configured_prefix()
_clients: dict[bool, Redis] = {}  # blocking? -> client
_scripts: dict[tuple[int, str], AsyncScript] = {}
_breaker = CircuitBreaker(failures_to_open=FAILURES_TO_OPEN, cooldown=COOLDOWN_SECONDS)


def new_client(url: str, *, blocking: bool = False) -> Redis:
    """A client with the shared settings (one pool of connections)."""
    timeout = BLOCK_SECONDS + 5 if blocking else TIMEOUT_SECONDS
    return _CountingRedis.from_url(
        url,
        decode_responses=True,
        socket_timeout=timeout,
        socket_connect_timeout=TIMEOUT_SECONDS,
        max_connections=MAX_BLOCKING_CONNECTIONS if blocking else MAX_CONNECTIONS,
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


def _client(blocking: bool) -> Redis:
    client = _clients.get(blocking)
    if client is None:
        client = _clients[blocking] = new_client(URL, blocking=blocking)
    return client


async def call(command: Callable[[Redis], Awaitable[T]], *, blocking: bool = False) -> T | None:
    """`command` run on the shared client -- e.g. ``await call(lambda r: r.get(k))``.

    None when Redis is off, its circuit is open, or the command fails (logged):
    the caller then does without it. A command that returns None itself (a
    missing key) reads the same -- for a cache, a miss either way. `blocking`:
    a command that waits server-side (XREAD BLOCK), on its own pool.
    """
    if URL is None or not _breaker.allow():
        return None
    try:
        result = await command(_client(blocking))
    except (RedisError, OSError) as exc:
        _breaker.record(False)
        logger.warning("Redis command failed, falling back: %s", type(exc).__name__)
        return None
    _breaker.record(True)
    return result


async def run_script(source: str, keys: list[str], args: list[Any]) -> Any | None:
    """A Lua script (several steps, one command, atomic): EVALSHA, loaded on
    first use. None as for `call`."""
    def run(client: Redis) -> Awaitable[Any]:
        script = _scripts.get((id(client), source))
        if script is None:
            script = _scripts[(id(client), source)] = client.register_script(source)
        return script(keys=keys, args=args)

    return await call(run)


async def listen(channel: str, on_message: Callable[[str], Awaitable[None]]) -> None:
    """Hand each message published on `channel` to `on_message`, until cancelled.

    One connection for as long as it runs; a lost connection is opened again
    after a pause (messages published meanwhile are missed: listeners must
    tolerate that). Runs only when Redis is configured.
    """
    if URL is None:
        return
    while True:
        pubsub = None
        try:
            pubsub = _client(True).pubsub()
            await pubsub.subscribe(channel)
            redis_usage.count()
            last_check = asyncio.get_running_loop().time()
            while True:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=60)
                if message and message.get("type") == "message":
                    try:
                        await on_message(message["data"])
                    except Exception:
                        logger.exception("Redis listener on %s failed on a message", channel)
                now = asyncio.get_running_loop().time()
                if now - last_check >= LISTEN_HEALTH_SECONDS:
                    await pubsub.ping()
                    redis_usage.count()
                    last_check = now
        except asyncio.CancelledError:
            raise
        except (RedisError, OSError) as exc:
            logger.warning("Redis listener on %s lost its connection (%s); reconnecting", channel, type(exc).__name__)
        finally:
            if pubsub is not None:
                try:
                    await pubsub.aclose()
                except (RedisError, OSError):
                    pass
        await asyncio.sleep(LISTEN_RECONNECT_SECONDS)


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
    """Close the clients' connections (app shutdown)."""
    clients = list(_clients.values())
    _clients.clear()
    _scripts.clear()
    for client in clients:
        await client.aclose()
