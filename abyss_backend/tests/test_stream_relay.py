"""A live answer through Redis (utils/stream_relay.py, utils/sse.py): chunks
relayed in batches, the run's lease, stops across servers, and a listener on
another server following, replaying, or told the run died. An in-memory Redis
(conftest.fake_redis) stands in; "another server" is a stream this process
holds no buffer or task for."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

import utils.stream_manager as stream_manager
from constants import STREAM_STATUS_COMPLETED, STREAM_STATUS_RUNNING
from utils import redis_client, sse, stream_relay


def chunk(index, event="token", **data):
    return {"index": index, "event_type": event, "data": data or {"content": f"t{index}"}}


@pytest.fixture
def fast(monkeypatch):
    """Short waits, so following a stream takes milliseconds."""
    monkeypatch.setattr(stream_relay, "FLUSH_SECONDS", 0.02)
    monkeypatch.setattr(redis_client, "BLOCK_SECONDS", 0.2)
    monkeypatch.setattr(sse, "SSE_HEARTBEAT_TIMEOUT_SECONDS", 0.2)


async def settle(stream_id):
    writer = stream_relay._writers.get(stream_id)
    if writer is not None:
        await asyncio.wait_for(writer.task, 2)


async def test_chunks_go_to_redis_in_batches_and_the_run_end_is_marked(fake_redis, fast):
    before = fake_redis.commands
    for i in range(50):
        stream_manager.append_chunk("s1", chunk(i))
    stream_manager.signal_done("s1")
    await settle("s1")
    entries = await stream_relay.read_all("s1")
    assert [c["index"] for _, chunks, _ in entries for c in chunks] == list(range(50))  # all, in order
    assert entries[-1][2] and not any(ended for _, _, ended in entries[:-1])
    assert len(entries) <= 2 and fake_redis.commands - before <= 4  # not one command per chunk
    ttl = await redis_client.call(lambda r: r.ttl(redis_client.key("stream", "s1")))
    assert ttl > stream_relay.RUN_KEEP_SECONDS - 60
    await stream_relay.keep_for("s1", 300)  # finished: kept as long as the local buffer
    assert 0 < await redis_client.call(lambda r: r.ttl(redis_client.key("stream", "s1"))) <= 300
    stream_manager.cleanup_stream("s1")


async def test_a_paused_run_then_its_resumption_continue_one_stream(fake_redis, fast):
    stream_manager.append_chunk("s2", chunk(0))
    stream_manager.append_chunk("s2", chunk(1, "tool_approval_required"))
    stream_manager.signal_done("s2")  # paused for an approval
    await settle("s2")
    stream_manager.append_chunk("s2", chunk(2))  # the resumed run (same stream id)
    stream_manager.signal_done("s2")
    await settle("s2")
    entries = await stream_relay.read_all("s2")
    assert [c["index"] for _, chunks, _ in entries for c in chunks] == [0, 1, 2]
    assert [ended for _, _, ended in entries] == [True, True]
    stream_manager.cleanup_stream("s2")


async def test_a_run_holds_its_lease_while_it_runs(fake_redis, monkeypatch):
    monkeypatch.setattr(stream_relay, "LEASE_RENEW_SECONDS", 0.05)
    release = asyncio.Event()
    task = asyncio.create_task(release.wait())
    stream_manager.register_task("s3", task)
    await asyncio.sleep(0.1)
    assert await stream_relay.alive("s3") is True
    assert await stream_relay.alive_among(["s3", "gone"]) == {"s3"}
    held = await redis_client.call(lambda r: r.get(redis_client.key("run", "s3")))
    assert held == stream_relay.PROCESS_ID
    release.set()
    await asyncio.sleep(0.1)
    assert await stream_relay.alive("s3") is False  # released when the run ends
    stream_manager.cleanup_stream("s3")


async def test_without_redis_nothing_is_relayed_or_leased():
    stream_manager.append_chunk("s4", chunk(0))
    stream_manager.signal_done("s4")
    stream_manager.register_task("s4", asyncio.create_task(asyncio.sleep(0)))
    assert not stream_relay._writers
    assert await stream_relay.alive("s4") is None and await stream_relay.alive_among(["s4"]) is None
    assert stream_manager.get_buffer("s4")  # its own process still serves it
    stream_manager.cleanup_stream("s4")


async def test_a_stop_reaches_the_server_running_the_answer(fake_redis):
    stopped = []

    async def on_stop(stream_id):
        stopped.append(stream_id)

    listener = asyncio.create_task(stream_relay.listen_for_stops(on_stop))
    try:
        for _ in range(100):
            await stream_relay.request_stop("s5")
            if stopped:
                break
            await asyncio.sleep(0.02)
    finally:
        listener.cancel()
        with pytest.raises(asyncio.CancelledError):
            await listener
    assert stopped and set(stopped) == {"s5"}


async def test_stop_on_a_server_not_running_it_asks_the_one_that_is(fake_redis, monkeypatch):
    from services import chat_service

    published, waited, saved = [], [], []
    monkeypatch.setattr(chat_service.stream_relay, "request_stop", lambda sid: _record(published, sid))
    monkeypatch.setattr(chat_service, "_wait_until_saved", lambda sid, t: _record(waited, sid))
    monkeypatch.setattr(chat_service, "_save_stopped_on_behalf", lambda sid: _record(saved, sid, False))
    await redis_client.call(lambda r: r.set(redis_client.key("run", "s6"), "other-server", ex=30))
    await chat_service.stop_stream("s6")
    assert published == waited == saved == ["s6"]  # asked, waited, then saved only if still running
    published.clear()
    await chat_service.stop_stream("s7")  # runs nowhere (lost in a restart): saved here at once
    assert not published and saved[-1] == "s7"


async def _record(into, value, result=None):
    into.append(value)
    return result


async def _collect(generator, limit=200):
    frames = []
    async for frame in generator:
        frames.append(frame)
        if len(frames) >= limit:
            break
    return frames


async def test_a_listener_on_another_server_follows_the_answer(fake_redis, fast, monkeypatch):
    async def still_running(stream_id):
        return None

    monkeypatch.setattr(sse, "_recheck_stream_status", still_running)
    await redis_client.call(lambda r: r.set(redis_client.key("run", "r1"), "other", ex=30))
    stream_relay.relay("r1", chunk(0))
    await asyncio.sleep(0.05)

    async def the_other_server():
        await asyncio.sleep(0.1)
        stream_relay.relay("r1", chunk(1))
        stream_relay.relay("r1", chunk(2, "done", total_chunks=3))
        stream_relay.end("r1")

    writer = asyncio.create_task(the_other_server())
    frames = await asyncio.wait_for(_collect(sse.sse_generator("r1", STREAM_STATUS_RUNNING, None, 1)), 5)
    await writer
    assert [f.split("\n")[0] for f in frames if f.startswith("id:")] == ["id: 1", "id: 2"]  # from Last-Event-ID on
    assert "event: done" in frames[-1]


async def test_a_finished_answer_replays_as_it_was_sent(fake_redis, fast):
    for i in range(3):
        stream_relay.relay("r2", chunk(i))
    stream_relay.relay("r2", chunk(3, "done", total_chunks=4))
    stream_relay.end("r2")
    await settle("r2")
    frames = await _collect(sse.sse_generator("r2", STREAM_STATUS_COMPLETED, "full text", 0))
    assert [f.split("\n")[1] for f in frames] == ["event: token"] * 3 + ["event: done"]  # the real chunks, not a rebuild


async def test_a_listener_is_told_when_the_run_died(fake_redis, fast, monkeypatch):
    async def still_running(stream_id):
        return None

    monkeypatch.setattr(sse, "_recheck_stream_status", still_running)
    stream_relay.relay("r3", chunk(0))
    await asyncio.sleep(0.05)  # no server holds its lease: lost in a restart
    frames = await asyncio.wait_for(_collect(sse.sse_generator("r3", STREAM_STATUS_RUNNING, None, 0)), 5)
    assert "id: 0" in frames[0] and "Stream interrupted" in frames[-1]


async def test_a_listener_finishes_from_the_database_if_the_run_ended_without_a_last_batch(fake_redis, fast, monkeypatch):
    async def completed(stream_id):
        return STREAM_STATUS_COMPLETED, "The answer", None

    monkeypatch.setattr(sse, "_recheck_stream_status", completed)
    frames = await asyncio.wait_for(_collect(sse.sse_generator("r4", STREAM_STATUS_RUNNING, None, 0)), 5)
    assert any('"content": "The answer"' in f for f in frames) and "event: done" in frames[-1]


async def test_startup_fails_only_runs_no_server_holds(fake_redis, monkeypatch):
    import main

    statements = []

    class Session:
        async def execute(self, statement):
            statements.append(statement)
            if len(statements) == 1:
                return SimpleNamespace(scalars=lambda: iter(["alive-elsewhere", "lost"]))
            return SimpleNamespace(rowcount=1)

        async def commit(self):
            pass

    @asynccontextmanager
    async def sessions():
        yield Session()

    monkeypatch.setattr(main, "async_session_maker", sessions)
    await redis_client.call(lambda r: r.set(redis_client.key("run", "alive-elsewhere"), "other", ex=30))
    await main._mark_orphaned_streams()
    marked = statements[1].compile().params
    assert [v for v in marked.values() if isinstance(v, list) and "lost" in v] == [["lost"]]
