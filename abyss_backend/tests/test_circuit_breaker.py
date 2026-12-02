"""utils/circuit_breaker.py and abyss_agents/http_retry.get_with_retry: a host
that keeps failing is skipped for a while; retries wait with jittered backoff."""
import asyncio

import httpx
import pytest

from abyss_agents import http_retry
from utils.circuit_breaker import CircuitBreaker


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_opens_after_failures_in_a_row_then_lets_one_trial_through():
    clock = Clock()
    breaker = CircuitBreaker(failures_to_open=3, cooldown=60, clock=clock)
    for _ in range(3):
        assert breaker.allow()
        breaker.record(False)
    assert not breaker.allow()  # open: skipped
    clock.now = 61
    assert breaker.allow()  # the trial
    assert not breaker.allow()  # only one at a time
    breaker.record(True)
    assert breaker.allow() and breaker.allow()  # closed again


def test_a_failed_trial_waits_another_cooldown_and_a_success_resets_the_count():
    clock = Clock()
    breaker = CircuitBreaker(failures_to_open=2, cooldown=10, clock=clock)
    breaker.record(False)
    breaker.record(True)  # a success in between: the count starts again
    breaker.record(False)
    assert breaker.allow()
    breaker.record(False)
    assert not breaker.allow()
    clock.now = 11
    assert breaker.allow()
    breaker.record(False)  # the trial failed
    clock.now = 15
    assert not breaker.allow()
    clock.now = 22
    assert breaker.allow()


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_retries_wait_with_jittered_backoff_and_a_host_that_keeps_failing_is_skipped(monkeypatch):
    waits, calls = [], []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(http_retry.asyncio, "sleep", no_sleep)

    def down(request):
        calls.append(request.url.host)
        return httpx.Response(503)

    async def run():
        async with _client(down) as client:
            for _ in range(5):
                with pytest.raises(httpx.HTTPStatusError):
                    await http_retry.get_with_retry(client, "https://down.example/api", {})
            with pytest.raises(http_retry.CircuitOpen):
                await http_retry.get_with_retry(client, "https://down.example/api", {})
            # Another host is unaffected.
            with pytest.raises(httpx.HTTPStatusError):
                await http_retry.get_with_retry(client, "https://other.example/api", {})

    asyncio.run(run())
    assert calls.count("down.example") == 15  # 5 calls x 3 tries, then none while open
    first_two = waits[:2]
    assert 0.3 <= first_two[0] <= 0.6 and 0.6 <= first_two[1] <= 1.2  # jittered, growing


def test_a_client_error_is_not_a_failing_host_and_retry_after_is_honoured(monkeypatch):
    waits = []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(http_retry.asyncio, "sleep", no_sleep)
    answers = iter([httpx.Response(429, headers={"retry-after": "2"}), httpx.Response(200, json={"ok": True})])

    async def run():
        async with _client(lambda request: httpx.Response(404)) as client:
            for _ in range(8):
                with pytest.raises(httpx.HTTPStatusError):
                    await http_retry.get_with_retry(client, "https://up.example/x", {})
            # Still allowed: 404s mean the host is up.
        async with _client(lambda request: next(answers)) as client:
            return (await http_retry.get_with_retry(client, "https://up.example/x", {})).json()

    assert asyncio.run(run()) == {"ok": True}
    assert waits == [2.0]
