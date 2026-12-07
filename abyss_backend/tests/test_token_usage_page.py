"""The Token Usage page's numbers (services/usage_service.py token_usage)."""
from datetime import datetime
from types import SimpleNamespace

from services.usage_service import _finish, run_calls, token_usage
from utils.pricing import compute_cost_usd


def record(day, *, breakdown=None, model="gpt-6-luna", provider="openai", cost=None, **tokens):
    base = dict(input_tokens=0, cache_read_tokens=0, cache_write_tokens=0, output_tokens=0, reasoning_tokens=0)
    return SimpleNamespace(created_at=datetime(2026, 12, day, 6), usage_breakdown=breakdown,
                           llm_provider=provider, llm_model=model, cost_usd=cost, **{**base, **tokens})


def entry(part, model, provider="openai", calls=1, **tokens):
    return {"part": part, "provider": provider, "model": model, "calls": calls, **tokens}


TURN = record(7, input_tokens=1000, cache_read_tokens=600, cache_write_tokens=100, output_tokens=200,
              reasoning_tokens=50, breakdown=[
                  entry("main", "gpt-6-luna", calls=3, input_tokens=900, cache_read_tokens=600,
                        cache_write_tokens=100, output_tokens=180, reasoning_tokens=50),
                  entry("background", "gpt-6-luna-mini", input_tokens=100, output_tokens=20),
              ])
OLD = record(1, input_tokens=500, output_tokens=40, cost=0.01, model="claude-haiku-5-5", provider="anthropic")


def test_categories_add_up_to_the_run_totals():
    runs, totals, days, _ = token_usage([TURN], None)
    out = _finish(totals)
    assert runs == 1
    assert out["input_tokens"] == 1000 and out["output_tokens"] == 200 and out["total_tokens"] == 1200
    assert out["uncached_input_tokens"] + out["cache_read_tokens"] + out["cache_write_tokens"] == out["input_tokens"]
    assert out["reasoning_tokens"] == 50 and out["calls"] == 4
    assert list(days) == ["2026-12-07"]


def test_each_part_counts_at_its_own_model():
    _, _, _, models = token_usage([TURN], None)
    assert models["gpt-6-luna"]["input_tokens"] == 900
    assert models["gpt-6-luna-mini"]["input_tokens"] == 100


def test_model_filter_narrows_totals_and_days_but_lists_every_model():
    runs, totals, days, models = token_usage([TURN, OLD], "claude-haiku-5-5")
    assert runs == 1 and totals["input_tokens"] == 500 and list(days) == ["2026-12-01"]
    assert set(models) == {"gpt-6-luna", "gpt-6-luna-mini", "claude-haiku-5-5"}


def test_a_run_without_a_breakdown_keeps_its_saved_cost():
    [(provider, model, count, cost, calls)] = run_calls(OLD)
    assert (provider, model, count.input_tokens, cost, calls) == ("anthropic", "claude-haiku-5-5", 500, 0.01, 0)


def test_breakdown_costs_use_the_price_table():
    calls = {model: cost for _, model, _, cost, _ in run_calls(TURN)}
    assert calls["gpt-6-luna"] == compute_cost_usd("openai", "gpt-6-luna", 900, 600, 180, 100)
