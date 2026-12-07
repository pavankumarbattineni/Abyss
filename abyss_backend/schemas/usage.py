from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel


class UsagePart(BaseModel):
    """Tokens and cost of one part of a run's work."""
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: Optional[float] = None
    # Model calls, and the largest one call's input: input_tokens adds up every
    # call (each resends the conversation), this is the context one call carried.
    # Unknown (None) for runs from before they were recorded.
    calls: Optional[int] = None
    largest_call_input_tokens: Optional[int] = None


class UsageRunItem(BaseModel):
    """One agent run's token usage and cost — one row per StreamRecord.

    total_tokens is input + output (cache_read_tokens and cache_write_tokens
    are subsets of input_tokens, not additive). cache_saved_usd is what the
    provider's prompt cache saved on this run (negative when cache writes cost
    more than reads saved; None when the price isn't known). cost_usd is None (never 0) whenever the
    model's pricing isn't known to LiteLLM, distinct from a genuinely free
    model. Token/cost fields are also None for a run that never reached a
    completed LLM call (e.g. failed before resolving an agent).
    """
    stream_id: str
    thread_id: str
    agent_id: str
    agent_name: str
    status: str
    input_tokens: Optional[int] = None
    cache_read_tokens: Optional[int] = None
    cache_write_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    # Output tokens spent reasoning (part of output_tokens).
    reasoning_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    cost_usd: Optional[float] = None
    cache_saved_usd: Optional[float] = None
    # Where the run's work went: "main" (the agent), "specialists",
    # "background" (title, summary, visual repair). A run from before the
    # breakdown has only "main".
    parts: dict[str, UsagePart] = {}
    llm_source: Optional[Literal["default", "byok"]] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


class UsageRunListResponse(BaseModel):
    items: list[UsageRunItem]
    total: int
    # Pass back as `cursor` for the next (older) page; null on the last page.
    next_cursor: Optional[str] = None


class UsageSummaryResponse(BaseModel):
    """Overall usage summary for the authenticated user.

    total_threads/total_runs count every thread/run ever created, including
    ones later soft-deleted — the interaction (and any cost) already
    happened. total_agents counts only currently-active, top-level agents
    (sub-agents excluded) — an agent you've deleted isn't one you "have"
    anymore, unlike a historical thread or run.
    """
    total_spent_usd: float
    total_threads: int
    total_runs: int
    total_agents: int
    # Prompt caching across every run: the hit rate is cache_read_tokens /
    # input_tokens; cache_saved_usd is what it saved (runs with known prices).
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cache_saved_usd: float = 0.0
    # Spend per part across every run ("main", "specialists", "background").
    spend_by_part: dict[str, float] = {}


class TokenTally(BaseModel):
    """Tokens of a set of model calls. input_tokens = uncached_input_tokens +
    cache_read_tokens + cache_write_tokens; output_tokens includes
    reasoning_tokens; total_tokens = input_tokens + output_tokens."""
    input_tokens: int = 0
    uncached_input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    # Model calls, where recorded (runs from before that count none).
    calls: int = 0


class TokenUsageDay(TokenTally):
    date: str  # YYYY-MM-DD (UTC)


class TokenUsageModel(TokenTally):
    provider: Optional[str] = None
    model: str


class TokenPrices(BaseModel):
    """USD per 1M tokens, as Abyss prices them (utils/model_prices.json; a
    cache write is 1.25x input)."""
    input: Optional[float] = None
    cache_read: Optional[float] = None
    cache_write: Optional[float] = None
    output: Optional[float] = None


class TokenUsageProviderModel(TokenTally):
    model: str
    prices: Optional[TokenPrices] = None  # None: a model the price table doesn't list


class TokenUsageProvider(TokenTally):
    """One provider's usage on one key: source "byok" is the user's own key
    (what that provider's dashboard shows), "default" Abyss's platform key."""
    provider: str
    source: str
    models: list[TokenUsageProviderModel]


class TokenUsageResponse(BaseModel):
    """Token usage over a period (days=None: all time), optionally for one model."""
    days: Optional[int] = None
    model: Optional[str] = None
    runs: int
    totals: TokenTally
    by_day: list[TokenUsageDay]
    # Every model used in the period (unfiltered), most tokens first: the
    # filter's choices, and the per-model chart.
    by_model: list[TokenUsageModel]
    # Per provider and key, for `model` alone when given: adds up to totals.
    by_provider: list[TokenUsageProvider] = []
