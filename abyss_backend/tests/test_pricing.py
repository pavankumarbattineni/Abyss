"""Run costs from the bundled price table (replaced litellm)."""
import json

import pytest

from database.seed import CATALOG
from utils.pricing import _PRICES_FILE, cache_savings_usd, cache_usage, compute_cost_usd


@pytest.mark.parametrize(
    ("provider", "model", "tokens", "expected"),
    [
        # Reference values computed with litellm.cost_per_token before removal.
        ("openai", "gpt-5-mini", (9200, 1900, 8600), 0.019072),
        ("anthropic", "claude-sonnet-4-5", (12000, 3000, 900), 0.0414),
        ("google", "gemini-2.5-flash", (5000, 0, 2000), 0.0065),
    ],
)
def test_matches_litellm(provider, model, tokens, expected):
    assert compute_cost_usd(provider, model, *tokens) == expected


def test_unknown_cost_is_none_not_zero():
    assert compute_cost_usd("openai", "no-such-model", 10, 0, 10) is None
    assert compute_cost_usd(None, "gpt-5-mini", 10, 0, 10) is None
    assert compute_cost_usd("openai", "gpt-5-mini", 0, 0, 0) is None


def test_provider_prefix_and_cross_provider_lookup():
    assert compute_cost_usd("google", "gemini/gemini-2.5-flash", 5000, 0, 2000) == 0.0065
    assert compute_cost_usd("other", "gpt-5-mini", 9200, 1900, 8600) == 0.019072


def test_every_seeded_model_has_a_price():
    prices = json.loads(_PRICES_FILE.read_text(encoding="utf-8"))
    for provider, (_, models) in CATALOG.items():
        for model_name, _ in models:
            assert model_name in prices[provider], f"{provider}/{model_name} has no price"


def test_claude_cache_writes_cost_more_and_reads_less():
    # claude-sonnet-4-6: input $3, output $15, cache read $0.30 per million tokens.
    # 10,000 input = 2,000 plain + 6,000 read from cache + 2,000 written to it.
    cost = compute_cost_usd("anthropic", "claude-sonnet-4-6", 10_000, 6_000, 1_000, 2_000)
    assert cost == pytest.approx(0.006 + 0.0018 + 0.0075 + 0.015)
    # Against every input token at full price ($0.045): caching saved the difference.
    assert cache_savings_usd("anthropic", "claude-sonnet-4-6", 10_000, 6_000, 1_000, 2_000) == pytest.approx(0.0147)
    # A first turn only writes: it costs more than no cache (paid back on later hits).
    assert cache_savings_usd("anthropic", "claude-sonnet-4-6", 10_000, 0, 1_000, 8_000) == pytest.approx(-0.006)


def test_cache_tokens_are_read_however_langchain_reports_them():
    def usage(**details):
        return {"input_token_details": details}

    assert cache_usage(usage(cache_read=5, cache_creation=3)) == (5, 3)
    # Split by cache length (LangChain then zeroes cache_creation).
    assert cache_usage(usage(cache_read=5, cache_creation=0, ephemeral_5m_input_tokens=7)) == (5, 7)
    assert cache_usage(usage(cache_read=None)) == (0, 0) and cache_usage({}) == (0, 0)
