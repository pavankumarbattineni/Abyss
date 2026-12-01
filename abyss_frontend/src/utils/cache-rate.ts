import { formatTokens } from "@/lib/trace-format";

/**
 * Prompt-cache hit rate: the share of input tokens the provider read from its
 * cache instead of processing in full (cached tokens are billed at a fraction).
 * Null when nothing was sent, so "no data" never reads as 0%.
 */
export function cacheHitRate(cacheRead: number | null | undefined, input: number | null | undefined): number | null {
  if (!input || input <= 0) return null;
  return Math.min(1, Math.max(0, (cacheRead ?? 0) / input));
}

export function formatRate(rate: number | null): string {
  if (rate == null) return "—";
  return `${Math.round(rate * 100)}%`;
}

/** "85% cached" for a token count's detail line, or undefined when nothing was cached. */
export function cachedHint(cacheRead: number | null | undefined, input: number | null | undefined): string | undefined {
  const rate = cacheHitRate(cacheRead, input);
  return rate ? `${formatRate(rate)} cached` : undefined;
}

/** A saving in dollars, signed: caching can cost a little more on a first turn (cache writes). */
export function formatSaved(usd: number | null | undefined): string {
  if (usd == null) return "—";
  const sign = usd < 0 ? "−" : "";
  return `${sign}$${Math.abs(usd).toFixed(4)}`;
}

/** "12K in · 800 out (600 reasoning) · 85% cached" for a trace or one model call. */
export function tokenDetail(t: {
  prompt_tokens: number;
  completion_tokens: number;
  cache_read_tokens?: number;
  reasoning_tokens?: number;
}): string {
  const out = `${formatTokens(t.completion_tokens)} out${t.reasoning_tokens ? ` (${formatTokens(t.reasoning_tokens)} reasoning)` : ""}`;
  const parts = [`${formatTokens(t.prompt_tokens)} in`, out];
  const cached = cachedHint(t.cache_read_tokens, t.prompt_tokens);
  return (cached ? [...parts, cached] : parts).join(" · ");
}
