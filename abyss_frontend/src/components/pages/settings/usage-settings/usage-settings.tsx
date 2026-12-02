"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { format } from "date-fns";
import { toast } from "sonner";
import type { ColumnDef } from "@tanstack/react-table";

import { CursorPager } from "@/components/shared/cursor-pager";
import { PageHeader } from "@/components/shared/page-header";
import { Card, DataTable } from "@/components/ui";
import { useCursorPages, useDebounce } from "@/hooks";
import { usageService } from "@/services";
import { downloadBlob } from "@/utils/download";
import { cacheHitRate, formatRate, formatSaved } from "@/utils/cache-rate";
import { formatCompactNumber } from "@/utils/format-number";
import type { UsageRun, UsageRunsQuery, UsageSummary } from "@/types";
import { DEFAULT_USAGE_FILTERS, UsageFilters, type UsageFiltersValue } from "./usage-filters";
import { RunBreakdown } from "./usage-parts";
import { UsageRunStatusBadge } from "./usage-run-status-badge";
import { UsageSummaryCards } from "./usage-summary-cards";
import { parseServerDate } from "@/lib/server-date";
import { cn } from "@/lib/utils";

// The API types start_date/end_date as date-time, so a bare "YYYY-MM-DD" from the date input
// needs a time component — start of day for the lower bound, end of day for the upper one so
// the selected end date is actually included.
function toStartOfDayIso(date: string): string {
  return new Date(`${date}T00:00:00`).toISOString();
}

function toEndOfDayIso(date: string): string {
  return new Date(`${date}T23:59:59.999`).toISOString();
}

const PAGE_SIZE_OPTIONS = [10, 20, 30, 50];

function buildQuery(filters: UsageFiltersValue): Omit<UsageRunsQuery, "cursor" | "limit"> {
  return {
    agent_id: filters.agentId,
    status: filters.status,
    provider: filters.provider.trim() || undefined,
    model: filters.model.trim() || undefined,
    start_date: filters.startDate ? toStartOfDayIso(filters.startDate) : undefined,
    end_date: filters.endDate ? toEndOfDayIso(filters.endDate) : undefined,
  };
}

const columns: ColumnDef<UsageRun>[] = [
  {
    // Opens the run's breakdown: where its tokens and cost went.
    id: "expand",
    header: () => <span className="sr-only">Breakdown</span>,
    size: 48,
    cell: ({ row }) =>
      row.getCanExpand() ? (
        <button
          type="button"
          onClick={row.getToggleExpandedHandler()}
          aria-expanded={row.getIsExpanded()}
          aria-label={row.getIsExpanded() ? "Hide breakdown" : "Show breakdown"}
          className="-m-1.5 rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <ChevronRight className={cn("size-4 transition-transform", row.getIsExpanded() && "rotate-90")} />
        </button>
      ) : null,
  },
  {
    accessorKey: "agent_name",
    header: "Agent",
    cell: ({ row }) => (
      <Link
        href={`/agents/${row.original.agent_id}/threads/${row.original.thread_id}`}
        className="font-medium text-sage-text hover:text-foreground hover:underline"
      >
        {row.original.agent_name}
      </Link>
    ),
  },
  {
    accessorKey: "status",
    header: "Status",
    cell: ({ getValue }) => <UsageRunStatusBadge status={getValue<UsageRun["status"]>()} />,
  },
  {
    id: "model",
    header: "Model",
    cell: ({ row }) => {
      const { provider, model } = row.original;
      const label = [provider, model].filter(Boolean).join(" / ");
      return <span className="text-xs whitespace-nowrap text-muted-foreground">{label || "—"}</span>;
    },
  },
  {
    accessorKey: "input_tokens",
    header: "Input",
    cell: ({ getValue }) => {
      const value = getValue<number | null>();
      return (
        <span className="text-xs text-muted-foreground">
          {value != null ? formatCompactNumber(value) : "—"}
        </span>
      );
    },
  },
  {
    accessorKey: "cache_read_tokens",
    header: "Cached",
    // Input tokens read from the provider's cache, and the share of the input that was.
    cell: ({ row }) => {
      const { cache_read_tokens: read, input_tokens: input, cache_saved_usd: saved } = row.original;
      if (read == null) return <span className="text-xs text-muted-foreground">—</span>;
      const rate = cacheHitRate(read, input);
      return (
        <span
          className="text-xs whitespace-nowrap text-muted-foreground"
          title={saved != null ? `Saved by caching: ${formatSaved(saved)}` : undefined}
        >
          {formatCompactNumber(read)}
          {rate != null && read > 0 && <span className="ml-1 text-foreground/70">({formatRate(rate)})</span>}
        </span>
      );
    },
  },
  {
    accessorKey: "output_tokens",
    header: "Output",
    // The output tokens, and how many of them the model spent reasoning.
    cell: ({ row }) => {
      const { output_tokens: output, reasoning_tokens: reasoning } = row.original;
      return (
        <span className="text-xs whitespace-nowrap text-muted-foreground">
          {output != null ? formatCompactNumber(output) : "—"}
          {!!reasoning && (
            <span className="ml-1 text-foreground/70" title="Reasoning tokens (part of the output)">
              ({formatCompactNumber(reasoning)} reasoning)
            </span>
          )}
        </span>
      );
    },
  },
  {
    accessorKey: "total_tokens",
    header: "Total tokens",
    cell: ({ getValue }) => {
      const value = getValue<number | null>();
      return (
        <span className="text-xs font-medium text-foreground">
          {value != null ? formatCompactNumber(value) : "—"}
        </span>
      );
    },
  },
  {
    accessorKey: "cost_usd",
    header: "Cost",
    cell: ({ getValue }) => {
      const value = getValue<number | null>();
      return (
        <span className="text-sm text-foreground">
          {value != null ? `$${value.toFixed(4)}` : "—"}
        </span>
      );
    },
  },
  {
    accessorKey: "created_at",
    header: "Started",
    cell: ({ getValue }) => (
      <span className="text-xs text-muted-foreground">
        {format(parseServerDate(getValue<string>()), "MMM d, yyyy h:mm a")}
      </span>
    ),
  },
];

export const UsageSettingsPage = () => {
  const [filters, setFilters] = useState<UsageFiltersValue>(DEFAULT_USAGE_FILTERS);
  const pages = useCursorPages();
  const [pageSize, setPageSize] = useState<number>(10);
  const [isDownloading, setIsDownloading] = useState<boolean>(false);

  const { data: summary, isLoading: isSummaryLoading } = useQuery<UsageSummary>({
    queryKey: ["usage-summary"],
    queryFn: () => usageService.getSummary(),
  });

  const debouncedProvider = useDebounce(filters.provider, 300);
  const debouncedModel = useDebounce(filters.model, 300);

  const runsQuery: UsageRunsQuery = {
    ...buildQuery({ ...filters, provider: debouncedProvider, model: debouncedModel }),
    cursor: pages.cursor,
    limit: pageSize,
  };

  const {
    data: runsResponse,
    isLoading: isRunsLoading,
    isError,
  } = useQuery({
    queryKey: ["usage-runs", runsQuery],
    queryFn: () => usageService.getRuns(runsQuery),
  });

  const handleFiltersChange = (next: UsageFiltersValue) => {
    setFilters(next);
    pages.reset();
  };

  const handleDownload = async () => {
    setIsDownloading(true);
    try {
      const blob = await usageService.downloadRuns(buildQuery(filters));
      downloadBlob(blob, `usage-runs-${format(new Date(), "yyyy-MM-dd")}.csv`);
    } catch {
      toast.error("Failed to download usage runs. Please try again.");
    } finally {
      setIsDownloading(false);
    }
  };

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title="Usage" description="Token usage and cost across your agent runs." />

      <UsageSummaryCards summary={summary} isLoading={isSummaryLoading} />

      <Card className="overflow-hidden p-0">
        <UsageFilters
          value={filters}
          onChange={handleFiltersChange}
          onDownload={handleDownload}
          isDownloading={isDownloading}
        />
        <DataTable
          columns={columns}
          data={runsResponse?.items ?? []}
          isLoading={isRunsLoading}
          emptyMessage={isError ? "Failed to load usage runs." : "No usage runs yet."}
          renderExpanded={(run) => (Object.keys(run.parts ?? {}).length ? <RunBreakdown parts={run.parts} /> : null)}
        />
        {runsResponse && runsResponse.total > 0 && (
          <CursorPager
            className="border-t border-border px-6 py-4"
            pageIndex={pages.pageIndex}
            pageSize={pageSize}
            shown={runsResponse.items.length}
            total={runsResponse.total}
            nextCursor={runsResponse.next_cursor}
            onNewer={pages.newer}
            onOlder={pages.older}
            pageSizeOptions={PAGE_SIZE_OPTIONS}
            onPageSizeChange={(size) => {
              setPageSize(size);
              pages.reset();
            }}
          />
        )}
      </Card>
    </div>
  );
};
