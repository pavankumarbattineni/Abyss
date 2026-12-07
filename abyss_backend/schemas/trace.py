from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class TraceSummary(BaseModel):
    id: str
    kind: str
    name: str
    status: str
    error: Optional[str] = None
    thread_id: Optional[str] = None
    agent_id: Optional[str] = None
    start_time: datetime
    end_time: Optional[datetime] = None
    latency_ms: Optional[int] = None
    # From the start to the first streamed token.
    first_token_ms: Optional[int] = None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    # Prompt tokens read from / written to the provider's cache (part of prompt_tokens).
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    # Output tokens spent reasoning (part of completion_tokens).
    reasoning_tokens: int = 0
    total_cost: Optional[float] = None
    span_count: int
    llm_calls: int
    tool_calls: int
    error_count: int
    models: list[str]
    input_preview: Optional[str] = None
    output_preview: Optional[str] = None
    complete: bool

    model_config = {"from_attributes": True}


class TraceListResponse(BaseModel):
    items: list[TraceSummary]
    total: int
    # Pass back as `cursor` for the next (older) page; null on the last page.
    next_cursor: Optional[str] = None
    # False when LangSmith tracing isn't configured for this deployment.
    enabled: bool
    last_synced_at: Optional[datetime] = None


class TraceSpanOut(BaseModel):
    id: str
    parent_id: Optional[str] = None
    position: int
    depth: int
    name: str
    run_type: str
    status: str
    error: Optional[str] = None
    start_time: datetime
    end_time: Optional[datetime] = None
    latency_ms: Optional[int] = None
    # From the start to the first streamed token.
    first_token_ms: Optional[int] = None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    # Prompt tokens read from / written to the provider's cache (part of prompt_tokens).
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    # Output tokens spent reasoning (part of completion_tokens).
    reasoning_tokens: int = 0
    total_cost: Optional[float] = None
    model: Optional[str] = None
    inputs: Optional[Any] = None
    outputs: Optional[Any] = None
    inputs_truncated: bool
    outputs_truncated: bool
    meta: Optional[dict] = None

    model_config = {"from_attributes": True}


class TraceDetail(TraceSummary):
    spans: list[TraceSpanOut]


class TraceThreadSummary(BaseModel):
    """One conversation's traces, in the period: its turns and what they took."""
    thread_id: str
    # The thread's title; null when the thread has been deleted since.
    title: Optional[str] = None
    agent_id: Optional[str] = None
    turns: int  # agent turns (title calls aren't turns)
    traces: int
    errors: int
    first_input: Optional[str] = None
    last_output: Optional[str] = None
    first_start: datetime
    last_start: datetime
    p50_latency_ms: Optional[int] = None
    p99_latency_ms: Optional[int] = None
    # The latest failed trace's error, if any trace failed.
    last_error: Optional[str] = None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cache_read_tokens: int = 0
    total_cost: Optional[float] = None


class TraceThreadListResponse(BaseModel):
    items: list[TraceThreadSummary]
    total: int
    next_cursor: Optional[str] = None
    enabled: bool
    last_synced_at: Optional[datetime] = None


class TraceThreadDetail(TraceThreadSummary):
    """A thread's summary and its traces, oldest first (spans: GET /traces/{id})."""
    items: list[TraceSummary]


class TraceDayStat(BaseModel):
    date: str
    traces: int
    errors: int
    p50_latency_ms: Optional[int] = None
    total_tokens: int
    total_cost: float
    prompt_tokens: int = 0
    cache_read_tokens: int = 0


class TraceModelStat(BaseModel):
    model: str
    calls: int
    total_tokens: int
    total_cost: float
    prompt_tokens: int = 0
    cache_read_tokens: int = 0
    avg_latency_ms: Optional[int] = None


class TraceStats(BaseModel):
    days: int
    traces: int
    errors: int
    error_rate: float
    p50_latency_ms: Optional[int] = None
    p95_latency_ms: Optional[int] = None
    total_tokens: int
    total_cost: float
    # The cache-hit rate is cache_read_tokens / prompt_tokens.
    prompt_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    # Output tokens spent reasoning (part of completion_tokens).
    reasoning_tokens: int = 0
    by_day: list[TraceDayStat]
    by_model: list[TraceModelStat]


class TraceSyncResponse(BaseModel):
    enabled: bool
    synced: int
