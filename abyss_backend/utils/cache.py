"""Caching in two levels, the same way for every cached thing (image searches,
the model catalog, MCP servers' tool lists):

- LocalCache: this process's memory -- no network, bounded (least recently used
  entries go first) and short-lived, so memory follows what is in use now and
  a change made on another server shows within its lifetime.
- Redis (JSON values with an expiry): shared by every server and kept across
  restarts. One command per read or write; several keys are read in one MGET.

Redis is optional (utils/redis_client.py): when it is off or failing, reads
miss and writes are skipped, and the local level still works.
"""
from __future__ import annotations

import json
import time
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any, Generic, TypeVar

from utils import redis_client

V = TypeVar("V")
_MISSING = object()


class LocalCache(Generic[V]):
    """At most `max_entries` values, each for `ttl` seconds after it was set."""

    def __init__(self, max_entries: int, ttl: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._max = max_entries
        self._ttl = ttl
        self._clock = clock
        self._entries: OrderedDict[Hashable, tuple[float, V]] = OrderedDict()

    def get(self, key: Hashable, default: Any = None) -> V | Any:
        entry = self._entries.get(key)
        if entry is None:
            return default
        if entry[0] <= self._clock():
            del self._entries[key]
            return default
        self._entries.move_to_end(key)
        return entry[1]

    def set(self, key: Hashable, value: V, ttl: float | None = None) -> None:
        self._entries[key] = (self._clock() + (self._ttl if ttl is None else ttl), value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)

    def pop(self, key: Hashable) -> None:
        self._entries.pop(key, None)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


def _loads(raw: str | None) -> Any:
    if raw is None:
        return _MISSING
    try:
        return json.loads(raw)
    except ValueError:
        return _MISSING


async def get_json(key: str) -> Any:
    """The value stored at `key`, or MISSING (absent, unreadable, or Redis off)."""
    return _loads(await redis_client.call(lambda r: r.get(key)))


async def get_many_json(keys: list[str]) -> list[Any]:
    """The values at `keys` in one command, MISSING where there is none."""
    if not keys:
        return []
    raw = await redis_client.call(lambda r: r.mget(keys))
    return [_loads(value) for value in raw] if raw is not None else [_MISSING] * len(keys)


async def set_json(key: str, value: Any, ttl_seconds: int) -> None:
    """Store `value` (JSON) at `key` for `ttl_seconds`."""
    data = json.dumps(value, separators=(",", ":"))
    await redis_client.call(lambda r: r.set(key, data, ex=ttl_seconds))


async def delete(*keys: str) -> None:
    if keys:
        await redis_client.call(lambda r: r.delete(*keys))


def missing(value: Any) -> bool:
    """Whether a get returned nothing."""
    return value is _MISSING
