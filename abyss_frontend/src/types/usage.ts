export type UsageRunStatus = "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED";

/** Tokens and cost of one part of a run's work. Cache reads/writes are part
 *  of input_tokens; reasoning tokens are part of output_tokens. */
export interface UsagePart {
  input_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  cost_usd: number | null;
  /** Model calls, and the largest one call's input (null for older runs). */
  calls?: number | null;
  largest_call_input_tokens?: number | null;
}

/** Where a run's work went: the agent itself, its specialists, and background
 *  calls (thread title, conversation summary, visual repair). */
export type UsagePartName = "main" | "specialists" | "background";

export interface UsageSummary {
  total_spent_usd: number;
  total_threads: number;
  total_runs: number;
  total_agents: number;
  /** Prompt caching across every run: hit rate = cache_read_tokens / input_tokens. */
  input_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  cache_saved_usd: number;
  /** Spend per part across every run (parts with no spend left out). */
  spend_by_part: Partial<Record<UsagePartName, number>>;
}

export interface UsageRun {
  stream_id: string;
  thread_id: string;
  agent_id: string;
  agent_name: string;
  status: UsageRunStatus;
  input_tokens: number | null;
  cache_read_tokens: number | null;
  /** Tokens written to the provider's cache (Claude only); part of input_tokens. */
  cache_write_tokens: number | null;
  output_tokens: number | null;
  /** Output tokens the model spent reasoning; part of output_tokens. */
  reasoning_tokens: number | null;
  total_tokens: number | null;
  cost_usd: number | null;
  /** What caching saved on this run (negative when writes cost more than reads saved). */
  cache_saved_usd: number | null;
  /** Where the run's work went; a run from before the breakdown has only "main". */
  parts: Partial<Record<UsagePartName, UsagePart>>;
  llm_source: string | null;
  provider: string | null;
  model: string | null;
  created_at: string;
  // Not shown null in any confirmed example, but a still-RUNNING run has no completion time yet.
  completed_at: string | null;
}

export interface UsageRunsQuery {
  agent_id?: string;
  start_date?: string;
  end_date?: string;
  provider?: string;
  model?: string;
  status?: UsageRunStatus;
  cursor?: string;
  limit?: number;
}

export interface UsageRunsResponse {
  items: UsageRun[];
  total: number;
  /** The next (older) page's cursor; null on the last page. */
  next_cursor: string | null;
}

/** Tokens of a set of model calls. input_tokens = uncached_input_tokens +
 * cache_read_tokens + cache_write_tokens; output_tokens includes
 * reasoning_tokens; total_tokens = input_tokens + output_tokens. */
export interface TokenTally {
  input_tokens: number;
  uncached_input_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cost_usd: number;
  /** Model calls, where recorded. */
  calls: number;
}

export interface TokenUsageDay extends TokenTally {
  /** YYYY-MM-DD (UTC). */
  date: string;
}

export interface TokenUsageModel extends TokenTally {
  provider: string | null;
  model: string;
}

/** USD per 1M tokens, as Abyss prices them (a cache write is 1.25x input). */
export interface TokenPrices {
  input: number | null;
  cache_read: number | null;
  cache_write: number | null;
  output: number | null;
}

export interface TokenUsageProviderModel extends TokenTally {
  model: string;
  /** Null: a model the price table doesn't list. */
  prices: TokenPrices | null;
}

/** One provider's usage on one key: "byok" is the user's own key, "default" Abyss's. */
export interface TokenUsageProvider extends TokenTally {
  provider: string;
  source: "byok" | "default" | string;
  models: TokenUsageProviderModel[];
}

export interface TokenUsageResponse {
  /** Null: all time. */
  days: number | null;
  model: string | null;
  runs: number;
  totals: TokenTally;
  by_day: TokenUsageDay[];
  /** Every model in the period (unfiltered), most tokens first. */
  by_model: TokenUsageModel[];
  /** Per provider and key, for `model` alone when given: adds up to totals. */
  by_provider: TokenUsageProvider[];
}
