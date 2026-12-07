import { formatCost, formatTokens } from "@/lib/trace-format";
import type { UsagePart, UsagePartName } from "@/types";

/** The parts of a run's work, in the order they're listed. */
export const USAGE_PARTS: { name: UsagePartName; label: string; detail: string; colour: string }[] = [
  { name: "main", label: "Agent", detail: "Reading, thinking and writing the answer", colour: "var(--viz-1)" },
  { name: "specialists", label: "Specialists", detail: "Work handed to specialists", colour: "var(--viz-2)" },
  {
    name: "background",
    label: "Background",
    detail: "Thread title, conversation summary, visual repair",
    colour: "var(--viz-3)",
  },
];

/** "12k in (9k cached) · 900 out (600 reasoning)". */
function tokenLine(part: UsagePart): string {
  const cached = part.cache_read_tokens ? ` (${formatTokens(part.cache_read_tokens)} cached)` : "";
  const reasoning = part.reasoning_tokens ? ` (${formatTokens(part.reasoning_tokens)} reasoning)` : "";
  return `${formatTokens(part.input_tokens)} in${cached} · ${formatTokens(part.output_tokens)} out${reasoning}`;
}

/** "7 calls · largest 142k in": the input above adds up every call (each resends
 *  the conversation); this is how much one call carried. Unknown for older runs. */
function callsLine(part: UsagePart): string | null {
  if (!part.calls) return null;
  const calls = `${part.calls} ${part.calls === 1 ? "call" : "calls"}`;
  return part.largest_call_input_tokens ? `${calls} · largest ${formatTokens(part.largest_call_input_tokens)} in` : calls;
}

/** Where one run's tokens and cost went, part by part (an expanded row of the runs table). */
export function RunBreakdown({ parts }: { parts: Partial<Record<UsagePartName, UsagePart>> }) {
  const total = USAGE_PARTS.reduce((sum, { name }) => sum + (parts[name]?.cost_usd ?? 0), 0);
  return (
    <ul className="grid gap-2 sm:grid-cols-3">
      {USAGE_PARTS.filter(({ name }) => parts[name]).map(({ name, label, detail, colour }) => {
        const part = parts[name]!;
        const share = total > 0 && part.cost_usd != null ? Math.round((part.cost_usd / total) * 100) : null;
        return (
          <li key={name} className="rounded-lg border border-border-soft bg-background px-3 py-2.5 text-xs">
            <p className="flex items-center justify-between gap-2 text-sm text-foreground">
              <span className="flex items-center gap-1.5">
                <span className="size-2 shrink-0 rounded-full" style={{ background: colour }} aria-hidden="true" />
                {label}
              </span>
              <span className="tabular-nums">
                {formatCost(part.cost_usd)}
                {share != null && <span className="ml-1 text-muted-foreground">({share}%)</span>}
              </span>
            </p>
            <p className="mt-0.5 text-muted-foreground">{detail}</p>
            <p className="mt-1 text-muted-foreground tabular-nums">{tokenLine(part)}</p>
            {callsLine(part) && (
              <p className="text-muted-foreground tabular-nums" title="Input adds up every model call; this is the largest single call">
                {callsLine(part)}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Spend per part across every run: one stacked bar and its legend. */
export function SpendByPart({ spend }: { spend: Partial<Record<UsagePartName, number>> }) {
  const parts = USAGE_PARTS.filter(({ name }) => (spend[name] ?? 0) > 0);
  const total = parts.reduce((sum, { name }) => sum + (spend[name] ?? 0), 0);
  if (!total) return null;
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-muted" role="img" aria-label="Spend by part">
        {parts.map(({ name, colour }) => (
          <span key={name} style={{ width: `${((spend[name] ?? 0) / total) * 100}%`, background: colour }} />
        ))}
      </div>
      <ul className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 text-xs">
        {parts.map(({ name, label, colour }) => (
          <li key={name} className="flex items-center gap-1.5 text-muted-foreground">
            <span className="size-2 shrink-0 rounded-full" style={{ background: colour }} aria-hidden="true" />
            <span className="text-foreground">{label}</span>
            <span className="tabular-nums">
              {formatCost(spend[name])} · {Math.round(((spend[name] ?? 0) / total) * 100)}%
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
