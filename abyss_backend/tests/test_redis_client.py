"""Redis is optional (utils/redis_client.py): off without a url, skipped while
failing, counting every command it sends and sending none of its own. No Redis
server needed: an in-memory one (conftest.fake_redis) or a stand-in."""
import asyncio
import logging

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from utils import redis_client, redis_usage


def test_keys_share_one_scheme(monkeypatch):
    assert redis_client.key("mcp", "tools", "conn-1") == "abyss:mcp:tools:conn-1"
    assert redis_client.key("rate", "chat", 42) == "abyss:rate:chat:42"
    for given, used in ((None, "abyss"), ("", "abyss"), (" staging: ", "staging"), (":", "abyss")):
        monkeypatch.setattr(redis_client, "config", {"REDIS": {"prefix": given}})
        assert redis_client._configured_prefix() == used


@pytest.mark.parametrize(
    ("url", "used"),
    [
        ("rediss://default:secret@abc.upstash.io:6379", "rediss://default:secret@abc.upstash.io:6379"),
        (" redis://localhost:6380 ", "redis://localhost:6380"),
        ("", None),
        ("https://abc.upstash.io", None),  # the REST address: not this client's
    ],
)
def test_only_a_redis_address_turns_it_on(monkeypatch, url, used):
    monkeypatch.setattr(redis_client, "config", {"REDIS": {"url": url}})
    assert redis_client._configured_url() == used
    monkeypatch.setattr(redis_client, "config", {})
    assert redis_client._configured_url() is None


async def test_without_a_url_nothing_is_sent():
    assert not redis_client.enabled()  # tests start with Redis off (conftest)
    assert await redis_client.call(lambda r: r.ping()) is None
    assert await redis_client.run_script("return 1", [], []) is None
    assert not redis_client._clients


async def test_commands_scripts_and_blocking_reads(fake_redis):
    assert redis_client.enabled()
    assert await redis_client.call(lambda r: r.set("k", "v", ex=60)) is True
    assert await redis_client.call(lambda r: r.get("k")) == "v"
    script = "return redis.call('INCRBY', KEYS[1], ARGV[1])"
    assert await redis_client.run_script(script, ["n"], [2]) == 2
    assert await redis_client.run_script(script, ["n"], [3]) == 5  # loaded once, then EVALSHA
    # A blocking read uses its own pool and returns once something is there.
    await redis_client.call(lambda r: r.xadd("s", {"x": "1"}))
    got = await redis_client.call(lambda r: r.xread({"s": "0-0"}, block=100), blocking=True)
    assert got[0][1][0][1] == {"x": "1"}
    assert set(redis_client._clients) == {False, True}


async def test_a_failing_redis_falls_back_then_is_skipped(fake_redis, caplog):
    attempts = []

    async def down(r):
        attempts.append(1)
        raise RedisConnectionError("password=secret refused")

    with caplog.at_level(logging.WARNING):
        results = [await redis_client.call(down) for _ in range(5)]
    assert results == [None] * 5  # the caller does without it
    assert len(attempts) == redis_client.FAILURES_TO_OPEN  # then the circuit opens: no more tries
    assert "falling back: ConnectionError" in caplog.text and "secret" not in caplog.text
    assert await redis_client.call(lambda r: r.ping()) is None  # skipped while open


async def test_startup_says_whether_redis_answers(monkeypatch, fake_redis, caplog):
    with caplog.at_level(logging.INFO):
        await redis_client.check_redis()
    assert "Redis: connected (fake)" in caplog.text
    caplog.clear()
    monkeypatch.setattr(redis_client, "URL", None)
    with caplog.at_level(logging.INFO):
        await redis_client.check_redis()  # never raises: the app starts either way
    assert "Redis: not configured" in caplog.text


async def test_listen_hands_over_each_message_and_survives_a_bad_handler(fake_redis):
    got = []

    async def on_message(data):
        got.append(data)
        if data == "boom":
            raise RuntimeError("handler bug")

    listener = asyncio.create_task(redis_client.listen("chan", on_message))
    try:
        for _ in range(50):  # until it has subscribed
            if await redis_client.call(lambda r: r.publish("chan", "first")):
                break
            await asyncio.sleep(0.02)
        await redis_client.call(lambda r: r.publish("chan", "boom"))
        await redis_client.call(lambda r: r.publish("chan", "after"))
        for _ in range(100):
            if "after" in got:
                break
            await asyncio.sleep(0.02)
    finally:
        listener.cancel()
        with pytest.raises(asyncio.CancelledError):
            await listener
    assert got == ["first", "boom", "after"]  # a failing handler doesn't stop the listener


async def test_every_command_sent_is_counted(monkeypatch):
    sent = []

    async def send(self, *args, **options):
        sent.append(args[0])
        return "OK"

    monkeypatch.setattr(Redis, "execute_command", send)
    redis_usage._pending.clear()
    client = redis_client.new_client("redis://localhost:6380")
    try:
        await client.set("a", 1)
        await client.get("a")
        assert sent == ["SET", "GET"] and sum(redis_usage._pending.values()) == 2
    finally:
        redis_usage._pending.clear()
        await client.aclose()


async def test_the_clients_spend_no_commands_of_their_own():
    for blocking in (False, True):
        real = redis_client.new_client("rediss://default:secret@abc.upstash.io:6379", blocking=blocking)
        try:
            settings = real.connection_pool.connection_kwargs
            assert settings["health_check_interval"] == 0  # no PING before commands
            assert "driver_info" in settings and settings["driver_info"] is None  # no CLIENT SETINFO on connect
            assert settings["socket_connect_timeout"] == redis_client.TIMEOUT_SECONDS
            assert real.get_retry().get_retries() == 1  # one immediate retry, then fall back
            if blocking:  # a blocking read may wait the whole block, plus a margin
                assert settings["socket_timeout"] > redis_client.BLOCK_SECONDS
                assert real.connection_pool.max_connections == redis_client.MAX_BLOCKING_CONNECTIONS
            else:
                assert settings["socket_timeout"] == redis_client.TIMEOUT_SECONDS
                assert real.connection_pool.max_connections == redis_client.MAX_CONNECTIONS
        finally:
            await real.aclose()
