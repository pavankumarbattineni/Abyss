export type TraceStatus = "success" | "error" | "pending";
export type TraceKind = "agent_turn" | "thread_title";
export type SpanType = "chain" | "llm" | "tool" | "retriever" | "prompt" | "parser" | "embedding" | string;

export interface TraceSummary {
  id: string;
  kind: TraceKind;
  name: string;
  status: TraceStatus;
  error: string | null;
  thread_id: string | null;
  agent_id: string | null;
  start_time: string;
  end_time: string | null;
  latency_ms: number | null;
  /** ms from the start to the first streamed token (null: nothing streamed). */
  first_token_ms: number | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  /** Prompt tokens read from / written to the provider's cache (part of prompt_tokens). */
  cache_read_tokens: number;
  cache_write_tokens: number;
  /** Output tokens spent reasoning (part of completion_tokens). */
  reasoning_tokens: number;
  total_cost: number | null;
  span_count: number;
  llm_calls: number;
  tool_calls: number;
  error_count: number;
  models: string[];
  input_preview: string | null;
  output_preview: string | null;
  complete: boolean;
}

export interface TraceListResponse {
  items: TraceSummary[];
  total: number;
  /** The next (older) page's cursor; null on the last page. */
  next_cursor: string | null;
  /** False when LangSmith tracing isn't configured on the server. */
  enabled: boolean;
  last_synced_at: string | null;
}

export interface TraceListQuery {
  days: number;
  status?: TraceStatus;
  kind?: TraceKind;
  q?: string;
  cursor?: string;
  limit?: number;
}

/** A message as stored for LLM spans (normalised from LangChain's formats). */
export interface TraceMessage {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  name?: string;
  tool_calls?: { name: string | null; args: unknown }[];
}

export interface TraceSpan {
  id: string;
  parent_id: string | null;
  position: number;
  depth: number;
  name: string;
  run_type: SpanType;
  status: TraceStatus;
  error: string | null;
  start_time: string;
  end_time: string | null;
  latency_ms: number | null;
  /** ms from the start to the first streamed token (null: nothing streamed). */
  first_token_ms: number | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  /** Prompt tokens read from / written to the provider's cache (part of prompt_tokens). */
  cache_read_tokens: number;
  cache_write_tokens: number;
  /** Output tokens spent reasoning (part of completion_tokens). */
  reasoning_tokens: number;
  total_cost: number | null;
  model: string | null;
  /** LLM spans: { messages: TraceMessage[] }. Trimmed payloads: { _truncated: string }. */
  inputs: unknown;
  outputs: unknown;
  inputs_truncated: boolean;
  outputs_truncated: boolean;
  meta: Record<string, unknown> | null;
}

/** One conversation's traces in the period. */
export interface TraceThreadSummary {
  thread_id: string;
  /** Null when the thread has been deleted since. */
  title: string | null;
  agent_id: string | null;
  /** Agent turns (title calls aren't turns). */
  turns: number;
  traces: number;
  errors: number;
  first_input: string | null;
  last_output: string | null;
  first_start: string;
  last_start: string;
  p50_latency_ms: number | null;
  p99_latency_ms: number | null;
  /** The latest failed trace's error, if any failed. */
  last_error: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cache_read_tokens: number;
  total_cost: number | null;
}

export interface TraceThreadListResponse {
  items: TraceThreadSummary[];
  total: number;
  next_cursor: string | null;
  enabled: boolean;
  last_synced_at: string | null;
}

export interface TraceThreadDetail extends TraceThreadSummary {
  /** The thread's traces, oldest first (spans: traceService.get). */
  items: TraceSummary[];
}

export interface TraceDetail extends TraceSummary {
  spans: TraceSpan[];
}

export interface TraceDayStat {
  date: string;
  traces: number;
  errors: number;
  p50_latency_ms: number | null;
  total_tokens: number;
  total_cost: number;
  prompt_tokens: number;
  cache_read_tokens: number;
}

export interface TraceModelStat {
  model: string;
  calls: number;
  total_tokens: number;
  total_cost: number;
  avg_latency_ms: number | null;
  prompt_tokens: number;
  cache_read_tokens: number;
}

export interface TraceStats {
  days: number;
  traces: number;
  errors: number;
  error_rate: number;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  total_tokens: number;
  total_cost: number;
  /** The cache-hit rate is cache_read_tokens / prompt_tokens. */
  prompt_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  /** Output tokens spent reasoning (part of completion_tokens). */
  reasoning_tokens: number;
  by_day: TraceDayStat[];
  by_model: TraceModelStat[];
}

export interface TraceSyncResponse {
  enabled: boolean;
  synced: number;
}
