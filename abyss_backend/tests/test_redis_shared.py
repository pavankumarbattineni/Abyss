"""What Redis shares between servers, with an in-memory Redis (conftest.fake_redis):
command counting (utils/redis_usage.py), the two-level cache (utils/cache.py)
for the model catalog and image searches, and the shared rate limits.
"""
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from utils import cache, rate_limit, redis_client, redis_usage


# --- Command usage ------------------------------------------------------------------


@pytest.fixture
def usage(monkeypatch):
    redis_usage._pending.clear()
    redis_usage._warned.clear()
    yield redis_usage
    redis_usage._pending.clear()
    redis_usage._warned.clear()


async def test_each_process_adds_its_count_to_a_shared_daily_total(fake_redis, usage):
    usage.count(120)
    await usage.flush()
    usage.count(30)  # another minute (or another server)
    await usage.flush()
    totals = dict(await usage.daily_totals(3))
    assert totals[usage.today()] == 150 and len(totals) == 3
    assert not usage._pending  # all added
    ttl = await redis_client.call(lambda r: r.ttl(redis_client.key("usage", "commands", usage.today())))
    assert 0 < ttl <= usage.KEEP_DAYS * 86400
    before = fake_redis.commands
    await usage.flush()  # nothing sent since: no command
    assert fake_redis.commands == before


async def test_a_warning_as_the_day_passes_80_and_100_percent_of_the_budget(monkeypatch, fake_redis, usage, caplog):
    monkeypatch.setattr(redis_usage, "config", {"REDIS": {"daily_command_budget": 1000}})
    with caplog.at_level(logging.WARNING):
        usage.count(700)
        await usage.flush()
        assert "budget" not in caplog.text
        usage.count(150)
        await usage.flush()
        assert "85% of the daily budget (1,000)" in caplog.text
        caplog.clear()
        usage.count(10)
        await usage.flush()
        assert not caplog.text  # 80% said once
        usage.count(200)
        await usage.flush()
        assert "106% of the daily budget" in caplog.text


async def test_counts_wait_while_redis_is_off(usage):
    usage.count(5)
    await usage.flush()  # Redis off (conftest): kept for later
    assert sum(usage._pending.values()) == 5
    assert await usage.daily_totals() == []


# --- The two-level cache ------------------------------------------------------------


def test_local_cache_expires_and_drops_the_least_recently_used():
    now = [0.0]
    local = cache.LocalCache(2, ttl=10, clock=lambda: now[0])
    local.set("a", 1)
    local.set("b", 2)
    assert local.get("a") == 1  # a is now the most recent
    local.set("c", 3)  # over the limit: b goes
    assert (local.get("a"), local.get("b"), local.get("c")) == (1, None, 3)
    now[0] = 11
    assert local.get("a") is None and len(local) == 1  # expired, removed on read
    local.set("d", 4, ttl=1)
    now[0] = 13
    assert local.get("d") is None


async def test_shared_values_round_trip_and_miss_cleanly(fake_redis):
    await cache.set_json("abyss:t:1", {"x": [1, 2]}, 60)
    assert await cache.get_json("abyss:t:1") == {"x": [1, 2]}
    assert cache.missing(await cache.get_json("abyss:t:none"))
    await redis_client.call(lambda r: r.set("abyss:t:bad", "not json"))
    assert cache.missing(await cache.get_json("abyss:t:bad"))
    many = await cache.get_many_json(["abyss:t:1", "abyss:t:none"])
    assert many[0] == {"x": [1, 2]} and cache.missing(many[1])
    await cache.delete("abyss:t:1")
    assert cache.missing(await cache.get_json("abyss:t:1"))
    assert await cache.get_many_json([]) == []


async def test_without_redis_reads_miss_and_writes_are_skipped():
    await cache.set_json("k", 1, 60)
    assert cache.missing(await cache.get_json("k"))
    assert all(cache.missing(v) for v in await cache.get_many_json(["k", "j"]))


async def test_the_model_catalog_is_read_from_the_database_once(monkeypatch, fake_redis):
    from schemas.llm_credential import CatalogModelEntry, ProviderCatalogEntry
    from services import llm_credential_service as module

    loads = []
    entries = [ProviderCatalogEntry(provider_id="p", provider="openai", display_name="OpenAI", models=[
        CatalogModelEntry(id="m", model_name="gpt-6-luna", display_name="GPT-6 Luna", supports_effort=True),
    ])]

    async def load(self, session):
        loads.append(1)
        return entries

    monkeypatch.setattr(module.LlmCredentialService, "_load_catalog", load)
    service = module.LlmCredentialService()
    await module.forget_catalog()
    assert await service.list_catalog(None) == entries
    commands = fake_redis.commands
    assert await service.list_catalog(None) == entries  # this process: no Redis, no database
    assert fake_redis.commands == commands and len(loads) == 1
    module._catalog_local.clear()  # another server, or after a restart
    assert await service.list_catalog(None) == entries
    assert len(loads) == 1  # from Redis
    await module.forget_catalog()  # seeded: read again
    assert await service.list_catalog(None) == entries and len(loads) == 2


async def test_an_image_search_one_server_did_serves_the_others(fake_redis):
    from abyss_agents import images

    searched = []

    async def search(client, query, limit):
        searched.append(query)
        return [{"src": f"https://img/{query}.jpg", "title": query}]

    source = SimpleNamespace(name="commons", search=search, cache_seconds=3 * 86400)
    gate = images.asyncio.Semaphore(1)
    images._cache.clear()
    first = await images._cached(source, None, gate, "Kidney")
    assert searched == ["Kidney"]
    images._cache.clear()  # another server
    before = fake_redis.commands
    await images._load_shared([(source, "kidney"), (source, "liver")])
    assert fake_redis.commands == before + 1  # one MGET for the whole turn
    assert await images._cached(source, None, gate, "kidney") == first and searched == ["Kidney"]
    await images._load_shared([(source, "kidney")])  # already here: nothing to ask
    assert fake_redis.commands == before + 1


async def test_image_searches_are_kept_for_their_sources_time_and_misses_briefly(fake_redis):
    from abyss_agents import images
    from utils import redis_client

    depths = []

    async def search(client, query, limit):
        depths.append(limit)
        return [] if query == "nothing" else [{"src": f"https://img/{query}.jpg", "title": query}]

    source = SimpleNamespace(name="commons", search=search, cache_seconds=3 * 86400)
    gate = images.asyncio.Semaphore(1)
    images._cache.clear()
    await images._cached(source, None, gate, "Kidney")
    await images._cached(source, None, gate, "nothing")

    async def ttl(query):
        return await redis_client.call(lambda r: r.ttl(redis_client.key("img", images._cache_key(source, query))))

    assert 2 * 86400 < await ttl("kidney") <= 3 * 86400
    assert 0 < await ttl("nothing") <= images._EMPTY_CACHE_SECONDS
    # Searched at one depth whatever the limit, so one cached search serves every limit.
    assert depths == [images._SEARCH_DEPTH, images._SEARCH_DEPTH]


# --- Rate limits --------------------------------------------------------------------


async def test_a_shared_limit_counts_every_servers_requests(fake_redis):
    limit = rate_limit.Limit("test", 3)
    for _ in range(2):
        await rate_limit.enforce(limit, "u1")
    rate_limit.reset_all()  # another server: nothing counted in its own memory
    await rate_limit.enforce(limit, "u1")
    with pytest.raises(HTTPException) as caught:
        await rate_limit.enforce(limit, "u1")
    assert caught.value.status_code == 429 and int(caught.value.headers["Retry-After"]) >= 1
    await rate_limit.enforce(limit, "u2")  # each caller counts alone
    assert not rate_limit._windows._counts  # nothing counted locally while Redis answers


async def test_the_shared_window_slides(fake_redis):
    limit = rate_limit.Limit("slide", 4)
    clock = lambda: 0.0  # noqa: E731
    for _ in range(4):
        assert await rate_limit._shared_hit(limit, "u", clock) is None
    assert await rate_limit._shared_hit(limit, "u", clock) == 60
    later = lambda: 75.0  # noqa: E731 -- 15 s into the next window: 3/4 of the last 4 still count
    assert await rate_limit._shared_hit(limit, "u", later) is None
    assert await rate_limit._shared_hit(limit, "u", later) == 45
    keys = await redis_client.call(lambda r: r.keys("abyss:rate:*"))
    assert all("{slide:u}" in k for k in keys)  # one hash tag: both windows on the same cluster slot


async def test_without_redis_each_process_counts_and_per_process_limits_never_ask(monkeypatch, fake_redis):
    limit = rate_limit.Limit("proxy-like", 2, shared=False)
    before = fake_redis.commands
    await rate_limit.enforce(limit, "ip")
    await rate_limit.enforce(limit, "ip")
    with pytest.raises(HTTPException):
        await rate_limit.enforce(limit, "ip")
    assert fake_redis.commands == before  # the image proxy's kind: memory only
    assert rate_limit.IMAGE_PROXY.shared is False and rate_limit.CHAT.shared is True

    monkeypatch.setattr(redis_client, "URL", None)  # Redis gone: shared limits count locally
    shared = rate_limit.Limit("chat-like", 1)
    await rate_limit.enforce(shared, "u")
    with pytest.raises(HTTPException):
        await rate_limit.enforce(shared, "u")
