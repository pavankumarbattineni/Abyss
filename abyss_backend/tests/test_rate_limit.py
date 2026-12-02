"""utils/rate_limit.py: a sliding window per (limit, who); over it, a 429 with Retry-After."""
import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from utils import rate_limit
from utils.rate_limit import Limit, _Windows, enforce, per_ip


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def test_allows_the_limit_then_says_how_long_to_wait():
    clock = Clock(0)
    windows = _Windows(clock)
    assert all(windows.hit("k", 3, 60) is None for _ in range(3))
    clock.now = 15
    assert windows.hit("k", 3, 60) == 45  # until this window ends
    assert windows.hit("other", 3, 60) is None  # each key counts alone


def test_the_window_slides_instead_of_resetting_at_once():
    clock = Clock(0)
    windows = _Windows(clock)
    for _ in range(4):
        assert windows.hit("k", 4, 60) is None
    clock.now = 75  # 15 s into the next window: 3/4 of the last 4 still count
    assert windows.hit("k", 4, 60) is None  # 3 + 1 = 4: allowed
    assert windows.hit("k", 4, 60) is not None  # 3 + 2 > 4
    clock.now = 125  # two windows later: nothing left
    assert windows.hit("k", 4, 60) is None


async def test_enforce_raises_a_429_with_retry_after():
    limit = Limit("test", 1)
    await enforce(limit, "u1")
    with pytest.raises(HTTPException) as caught:
        await enforce(limit, "u1")
    assert caught.value.status_code == 429 and int(caught.value.headers["Retry-After"]) >= 1
    assert "Try again in" in caught.value.detail


def test_a_limited_route_answers_429_with_retry_after_per_ip():
    app = FastAPI()

    @app.get("/x", dependencies=[Depends(per_ip(Limit("x", 2)))])
    async def x():
        return {"ok": True}

    client = TestClient(app)
    assert [client.get("/x").status_code for _ in range(2)] == [200, 200]
    over = client.get("/x")
    assert over.status_code == 429 and over.headers["Retry-After"].isdigit()
    assert over.json()["detail"].startswith("Too many requests")
    rate_limit.reset_all()
    assert client.get("/x").status_code == 200
