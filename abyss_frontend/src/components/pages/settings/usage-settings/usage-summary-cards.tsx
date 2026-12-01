import { Card, Skeleton } from "@/components/ui";
import type { UsageSummary } from "@/types";
import { cacheHitRate, formatRate, formatSaved } from "@/utils/cache-rate";
import { formatCompactNumber } from "@/utils/format-number";
import { SpendByPart } from "./usage-parts";

interface UsageSummaryCardsProps {
  summary?: UsageSummary;
  isLoading: boolean;
}

const STATS: {
  key: string;
  label: string;
  value: (summary: UsageSummary) => string;
  /** A short line under the value, when it needs context. */
  detail?: (summary: UsageSummary) => string | null;
}[] = [
  { key: "spend", label: "Total spend", value: (s) => `$${s.total_spent_usd.toFixed(4)}` },
  { key: "runs", label: "Total runs", value: (s) => s.total_runs.toLocaleString() },
  { key: "threads", label: "Total threads", value: (s) => s.total_threads.toLocaleString() },
  { key: "agents", label: "Total agents", value: (s) => s.total_agents.toLocaleString() },
  {
    key: "hit-rate",
    label: "Cache hit rate",
    value: (s) => formatRate(cacheHitRate(s.cache_read_tokens, s.input_tokens)),
    detail: (s) =>
      s.input_tokens
        ? `${formatCompactNumber(s.cache_read_tokens)} of ${formatCompactNumber(s.input_tokens)} input tokens cached`
        : null,
  },
  {
    key: "saved",
    label: "Saved by caching",
    value: (s) => formatSaved(s.cache_saved_usd),
    detail: () => "vs. every input token at full price",
  },
];

export function UsageSummaryCards({ summary, isLoading }: UsageSummaryCardsProps) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      {STATS.map((stat) => {
        const detail = summary && stat.detail ? stat.detail(summary) : null;
        return (
          <Card key={stat.key} className="p-4">
            <p className="text-xs text-muted-foreground">{stat.label}</p>
            {isLoading ? (
              <Skeleton className="mt-1.5 h-6 w-16" />
            ) : (
              <>
                <p className="mt-1 text-xl font-semibold text-foreground">{summary ? stat.value(summary) : "—"}</p>
                {detail && <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">{detail}</p>}
              </>
            )}
          </Card>
        );
      })}
      {/* Where the money went across every run: the agents, their specialists, background work. */}
      {summary && Object.keys(summary.spend_by_part ?? {}).length > 0 && (
        <Card className="col-span-2 p-4 sm:col-span-3">
          <p className="mb-2.5 text-xs text-muted-foreground">Spend by part</p>
          <SpendByPart spend={summary.spend_by_part} />
        </Card>
      )}
    </div>
  );
}
