"""Shared test setup."""
import pytest

from utils import circuit_breaker, rate_limit, redis_client


@pytest.fixture(autouse=True)
def _no_redis(monkeypatch):
    """Tests never reach a real Redis, whatever the local config holds: Redis is
    off unless a test plugs in a fake one (tests/test_redis_features.py)."""
    monkeypatch.setattr(redis_client, "URL", None)
    redis_client._clients.clear()
    redis_client._scripts.clear()
    monkeypatch.setattr(redis_client, "_breaker", circuit_breaker.CircuitBreaker(
        failures_to_open=redis_client.FAILURES_TO_OPEN, cooldown=redis_client.COOLDOWN_SECONDS,
    ))


class FakeRedisServer:
    """An in-memory Redis for one test (fakeredis): the app's clients talk to it
    as to a real one, and every command they send is counted (`commands`)."""

    def __init__(self) -> None:
        import fakeredis

        self.server = fakeredis.FakeServer()
        self.commands = 0
        owner = self

        class Client(fakeredis.FakeAsyncRedis):
            async def execute_command(self, *args, **options):
                owner.commands += 1
                return await super().execute_command(*args, **options)

        self.client_class = Client

    def client(self, url: str = "", *, blocking: bool = False):
        return self.client_class(server=self.server, decode_responses=True)


@pytest.fixture
def fake_redis(monkeypatch):
    """Redis on, backed by a fresh in-memory server."""
    fake = FakeRedisServer()
    monkeypatch.setattr(redis_client, "URL", "redis://fake:6379")
    monkeypatch.setattr(redis_client, "new_client", fake.client)
    redis_client._clients.clear()
    redis_client._scripts.clear()
    yield fake
    redis_client._clients.clear()
    redis_client._scripts.clear()


@pytest.fixture(autouse=True)
def _fresh_counters():
    """Each test starts with every host's circuit closed and no rate-limit counts."""
    circuit_breaker.reset_all()
    rate_limit.reset_all()
    yield
    circuit_breaker.reset_all()
    rate_limit.reset_all()


@pytest.fixture(autouse=True)
def _no_web_image_search(monkeypatch):
    """Tests never reach the real Brave API, whatever key the local config holds;
    the web image tests turn it on themselves with a fake key."""
    from abyss_agents import web_images

    monkeypatch.setattr(web_images, "brave_api_key", lambda: None)


@pytest.fixture(autouse=True)
def _offline_image_checks(monkeypatch):
    """The visual repair never asks Wikimedia whether an image exists in tests:
    every address exists unless a test says otherwise."""
    from abyss_agents import visual_repair

    async def nothing_missing(srcs):
        return set()

    monkeypatch.setattr(visual_repair, "_missing", nothing_missing)


@pytest.fixture(autouse=True)
def _offline_image_sites(monkeypatch):
    """The image-site filter never reaches a database in tests: nothing is
    skipped or recorded (its best-effort path), whatever database is configured."""
    from abyss_agents import image_sites

    def no_database():
        raise RuntimeError("no database in tests")

    monkeypatch.setattr(image_sites, "_sessions", no_database)
    monkeypatch.setattr(image_sites, "_loaded_at", 0.0)
    image_sites._skipped.clear()
    image_sites._failing.clear()
