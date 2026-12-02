"""The Redis side of a live answer, so any server can follow, stop or replay a
generation that runs on another one -- or that ran before a restart.

The process running a generation keeps its chunks in memory and serves its own
listeners from there (utils/stream_manager.py: no Redis on that path). Here:

- Relay: its chunks also go to a Redis stream, in batches -- one entry
  (one command) per FLUSH_SECONDS of output, so a long answer costs a few
  commands a second, not one per chunk. The entry ending a run (finished, or
  paused for a tool approval) is marked `ended`. Kept RUN_KEEP_SECONDS while
  running, then as long as stream_manager keeps its own buffer.
- Lease: while it runs, a key that expires LEASE_SECONDS after the last
  renewal (renewed every LEASE_RENEW_SECONDS): whether a generation is alive
  anywhere. Without it, a run left behind by a restart looks just like a
  run on another server.
- Stop: a stop request published to every server; the one running it stops it.

Readers (utils/sse.py) replay the entries, then wait for new ones with a
blocking read. All of it is optional: with Redis off or failing, a stream is
served by the process running it, as before.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable

from utils import redis_client
from utils.redis_client import key

logger = logging.getLogger(__name__)

FLUSH_SECONDS = 0.25
RUN_KEEP_SECONDS = 3600
LEASE_SECONDS = 30
LEASE_RENEW_SECONDS = 10
STOP_CHANNEL = key("stop")
# This process, as the holder of its leases.
PROCESS_ID = uuid.uuid4().hex[:12]

# Adds one entry (a batch of chunks; `e` 1 when the run ends with it) and keeps the stream alive.
_ADD = """
local id = redis.call('XADD', KEYS[1], '*', 'c', ARGV[1], 'e', ARGV[2])
redis.call('PEXPIRE', KEYS[1], ARGV[3])
return id
"""


def _stream_key(stream_id: str) -> str:
    return key("stream", stream_id)


def _lease_key(stream_id: str) -> str:
    return key("run", stream_id)


def enabled() -> bool:
    return redis_client.enabled()


# --- Relay (the writing side) -------------------------------------------------


class _Writer:
    """Writes one run's chunks in order, a batch per FLUSH_SECONDS."""

    def __init__(self, stream_id: str) -> None:
        self.stream_id = stream_id
        self.pending: list[dict] = []
        self.ended = False
        self.wake = asyncio.Event()
        self.task = asyncio.create_task(self._run())

    def add(self, chunk: dict) -> None:
        self.pending.append(chunk)
        self.wake.set()

    def end(self) -> None:
        self.ended = True
        self.wake.set()

    async def _run(self) -> None:
        try:
            while True:
                await self.wake.wait()
                if not self.ended:
                    await asyncio.sleep(FLUSH_SECONDS)  # let the batch fill
                self.wake.clear()
                batch, self.pending, ended = self.pending, [], self.ended
                if batch or ended:
                    written = await redis_client.run_script(
                        _ADD, [_stream_key(self.stream_id)],
                        [json.dumps(batch, separators=(",", ":")), int(ended), RUN_KEEP_SECONDS * 1000],
                    )
                    if written is None:
                        # Redis failed: stop relaying this run rather than leave gaps
                        # (its own server still serves it; others fall back to the database).
                        logger.warning("Stream %s: relay stopped (Redis unavailable)", self.stream_id)
                        return
                if ended:
                    return
        finally:
            if _writers.get(self.stream_id) is self:
                del _writers[self.stream_id]


_writers: dict[str, _Writer] = {}


def relay(stream_id: str, chunk: dict) -> None:
    """Queue a chunk for the stream's Redis copy."""
    if not enabled():
        return
    writer = _writers.get(stream_id)
    if writer is None or writer.ended:
        writer = _writers[stream_id] = _Writer(stream_id)
    writer.add(chunk)


def end(stream_id: str) -> None:
    """The run ended (finished, stopped, or paused for an approval): flush and mark it."""
    if not enabled():
        return
    writer = _writers.get(stream_id)
    if writer is None or writer.ended:
        writer = _writers[stream_id] = _Writer(stream_id)
    writer.end()


async def keep_for(stream_id: str, seconds: float) -> None:
    """After a finished run, keep its Redis copy only as long as its local buffer."""
    writer = _writers.get(stream_id)
    if writer is not None:
        await asyncio.wait({writer.task}, timeout=5)  # its last batch first
    await redis_client.call(lambda r: r.expire(_stream_key(stream_id), max(1, int(seconds))))


# --- Lease (is it running anywhere?) ------------------------------------------


async def hold_lease(stream_id: str, task: asyncio.Task) -> None:
    """Hold the stream's lease while `task` runs, then release it."""
    lease = _lease_key(stream_id)
    try:
        while not task.done():
            await redis_client.call(lambda r: r.set(lease, PROCESS_ID, ex=LEASE_SECONDS))
            await asyncio.wait({task}, timeout=LEASE_RENEW_SECONDS)
    finally:
        await redis_client.call(lambda r: r.delete(lease))


def track(stream_id: str, task: asyncio.Task) -> None:
    """Called as a generation starts (stream_manager.register_task)."""
    if enabled():
        asyncio.create_task(hold_lease(stream_id, task))


async def alive(stream_id: str) -> bool | None:
    """Whether a generation for the stream runs on some server; None when
    Redis can't tell (off or failing)."""
    found = await redis_client.call(lambda r: r.exists(_lease_key(stream_id)))
    return None if found is None else bool(found)


async def alive_among(stream_ids: list[str]) -> set[str] | None:
    """Which of these streams run somewhere (one command); None when Redis can't tell."""
    if not stream_ids:
        return set()
    held = await redis_client.call(lambda r: r.mget([_lease_key(s) for s in stream_ids]))
    return None if held is None else {s for s, holder in zip(stream_ids, held) if holder}


# --- Reading ----------------------------------------------------------------------


Entry = tuple[str, list[dict], bool]  # (entry id, chunks, ended)


def _entries(raw: list) -> list[Entry]:
    out: list[Entry] = []
    for entry_id, fields in raw or []:
        try:
            chunks = json.loads(fields.get("c") or "[]")
        except ValueError:
            chunks = []
        out.append((entry_id, chunks, fields.get("e") == "1"))
    return out


async def read_all(stream_id: str) -> list[Entry] | None:
    """Every entry so far; None when Redis can't be read."""
    raw = await redis_client.call(lambda r: r.xrange(_stream_key(stream_id)))
    return None if raw is None else _entries(raw)


async def read_after(stream_id: str, last_id: str, block_seconds: float) -> list[Entry] | None:
    """Entries after `last_id`, waiting up to `block_seconds` for one ([] if none came)."""
    stream = _stream_key(stream_id)

    async def read(r) -> list:
        return await r.xread({stream: last_id}, block=int(block_seconds * 1000)) or []  # nothing new: []

    raw = await redis_client.call(read, blocking=True)
    if raw is None:
        return None
    return _entries(raw[0][1]) if raw else []


# --- Stop ---------------------------------------------------------------------------


async def request_stop(stream_id: str) -> None:
    """Ask every server to stop the stream (the one running it does)."""
    await redis_client.call(lambda r: r.publish(STOP_CHANNEL, stream_id))


async def listen_for_stops(on_stop: Callable[[str], Awaitable[None]]) -> None:
    """Runs for the app's lifetime (main.py): `on_stop(stream_id)` per request."""
    await redis_client.listen(STOP_CHANNEL, on_stop)
