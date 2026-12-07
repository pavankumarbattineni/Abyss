"""Per-run LLM cost from a bundled price table (utils/model_prices.json).

Replaces a runtime litellm import (~130 MB, ~15 s) that was only used for
this lookup. Refresh the table with scripts/update_model_prices.py.
"""
import json
from functools import lru_cache
from pathlib import Path

_PRICES_FILE = Path(__file__).with_name("model_prices.json")


@lru_cache(maxsize=1)
def _prices() -> dict[str, dict[str, list[float | None]]]:
    data = json.loads(_PRICES_FILE.read_text(encoding="utf-8"))
    return {provider: models for provider, models in data.items() if not provider.startswith("_")}


def _lookup(provider: str, model: str) -> list[float | None] | None:
    """The provider's own entry first; then any provider (a model string is
    usually unique, and the platform default may not name its provider the
    way the table does)."""
    name = model.split("/", 1)[1] if "/" in model else model
    tables = _prices()
    if provider in tables and name in tables[provider]:
        return tables[provider][name]
    for models in tables.values():
        if name in models:
            return models[name]
    return None


# Claude bills writing to its 5-minute cache (the only cache length Abyss asks
# for) at 1.25x the input price; reads at the table's cache-read price.
# OpenAI and Gemini cache automatically and report no writes.
CACHE_WRITE_PRICE_FACTOR = 1.25


def input_price(provider: str | None, model: str | None) -> float | None:
    """USD per input token for `model`, or None when the table doesn't list it."""
    price = _lookup(provider, model) if provider and model else None
    return price[0] if price else None


def unit_prices(provider: str | None, model: str | None) -> dict[str, float | None] | None:
    """USD per 1M tokens for `model` -- input, cache_read, cache_write, output
    -- as compute_cost_usd bills them; None when the table doesn't list it."""
    price = _lookup(provider, model) if provider and model else None
    if price is None:
        return None
    input_price, output_price, cache_price = price
    per_million = lambda value: round(value * 1_000_000, 6) if value is not None else None  # noqa: E731
    return {
        "input": per_million(input_price),
        "cache_read": per_million(cache_price if cache_price is not None else input_price),
        "cache_write": per_million(input_price * CACHE_WRITE_PRICE_FACTOR),
        "output": per_million(output_price),
    }


def compute_cost_usd(
    provider: str | None,
    model: str | None,
    input_tokens: int,
    cache_read_tokens: int,
    output_tokens: int,
    cache_write_tokens: int = 0,
) -> float | None:
    """USD cost of a run, or None (never a misleading 0) when it can't be
    known: no provider/model resolved, no tokens, or a model the table
    doesn't list. ``input_tokens`` includes the cache reads and writes
    (LangChain's usage_metadata convention): reads are billed at the
    cache-read price, writes at CACHE_WRITE_PRICE_FACTOR x the input price."""
    if not provider or not model or (input_tokens == 0 and output_tokens == 0):
        return None
    price = _lookup(provider, model)
    if price is None:
        return None
    input_price, output_price, cache_price = price
    cached = max(0, min(cache_read_tokens, input_tokens))
    written = max(0, min(cache_write_tokens, input_tokens - cached))
    cost = (
        (input_tokens - cached - written) * input_price
        + cached * (cache_price if cache_price is not None else input_price)
        + written * input_price * CACHE_WRITE_PRICE_FACTOR
        + output_tokens * output_price
    )
    return round(cost, 6)


def cache_savings_usd(
    provider: str | None,
    model: str | None,
    input_tokens: int,
    cache_read_tokens: int,
    output_tokens: int,
    cache_write_tokens: int = 0,
) -> float | None:
    """What caching saved: the cost with every input token at the full price,
    minus the real cost (negative when writes cost more than reads saved).
    None when the price isn't known."""
    actual = compute_cost_usd(provider, model, input_tokens, cache_read_tokens, output_tokens, cache_write_tokens)
    full = compute_cost_usd(provider, model, input_tokens, 0, output_tokens)
    if actual is None or full is None:
        return None
    return round(full - actual, 6)
