"""Redis is optional (utils/redis_client.py): off without a url, skipped while
failing, and set up to spend no commands of its own. No Redis server needed:
the client is replaced by a stand-in."""
import logging

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from utils import redis_client
from utils.circuit_breaker import CircuitBreaker


class _Client:
    """Stands in for the Redis client: counts calls, fails while told to."""

    def __init__(self):
        self.calls, self.failing = 0, False

    async def ping(self):
        self.calls += 1
        if self.failing:
            raise RedisConnectionError("down")
        return True


@pytest.fixture
def client(monkeypatch):
    fake = _Client()
    made = []
    monkeypatch.setattr(redis_client, "URL", "redis://localhost:6380")
    monkeypatch.setattr(redis_client, "_client", None)
    monkeypatch.setattr(redis_client, "_breaker", CircuitBreaker(failures_to_open=3, cooldown=30))
    monkeypatch.setattr(redis_client, "new_client", lambda url: made.append(url) or fake)
    fake.made = made
    return fake


def test_keys_share_one_scheme():
    assert redis_client.key("tools", "conn-1") == "abyss:tools:conn-1"
    assert redis_client.key("rate", "chat", 42) == "abyss:rate:chat:42"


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


async def test_without_a_url_nothing_is_sent(monkeypatch, client):
    monkeypatch.setattr(redis_client, "URL", None)
    assert not redis_client.enabled()
    assert await redis_client.call(lambda r: r.ping()) is None
    assert client.calls == 0 and not client.made


async def test_one_client_made_on_first_use(client):
    assert redis_client.enabled()
    assert await redis_client.call(lambda r: r.ping()) is True
    assert await redis_client.call(lambda r: r.ping()) is True
    assert client.made == ["redis://localhost:6380"] and client.calls == 2


async def test_a_failing_redis_falls_back_then_is_skipped(client, caplog):
    client.failing = True
    with caplog.at_level(logging.WARNING):
        results = [await redis_client.call(lambda r: r.ping()) for _ in range(5)]
    assert results == [None] * 5  # the caller does without it
    assert client.calls == 3  # after 3 failures in a row the circuit opens: no more tries
    assert "falling back: ConnectionError" in caplog.text and "down" not in caplog.text


async def test_startup_says_whether_redis_answers(monkeypatch, client, caplog):
    with caplog.at_level(logging.INFO):
        await redis_client.check_redis()
    assert "Redis: connected (localhost)" in caplog.text
    client.failing = True
    caplog.clear()
    with caplog.at_level(logging.INFO):
        await redis_client.check_redis()  # never raises: the app starts either way
    assert "Redis: unreachable (localhost)" in caplog.text
    monkeypatch.setattr(redis_client, "URL", None)
    caplog.clear()
    with caplog.at_level(logging.INFO):
        await redis_client.check_redis()
    assert "Redis: not configured" in caplog.text


async def test_the_client_spends_no_commands_of_its_own():
    real = redis_client.new_client("rediss://default:secret@abc.upstash.io:6379")
    try:
        settings = real.connection_pool.connection_kwargs
        assert settings["health_check_interval"] == 0  # no PING before commands
        assert "driver_info" in settings and settings["driver_info"] is None  # no CLIENT SETINFO on connect
        assert settings["socket_timeout"] == settings["socket_connect_timeout"] == redis_client.TIMEOUT_SECONDS
        assert real.connection_pool.max_connections == redis_client.MAX_CONNECTIONS
        assert real.get_retry().get_retries() == 1  # one immediate retry, then fall back
    finally:
        await real.aclose()
