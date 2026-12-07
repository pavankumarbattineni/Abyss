"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, MessageSquare } from "lucide-react";

import { Button, Skeleton } from "@/components/ui";
import { formatCost, formatDuration, formatTokens, formatTokensExact, previewLine } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import { traceService } from "@/services";
import type { TraceDetail } from "@/types";
import { tokenDetail } from "@/utils/cache-rate";
import { StartTime, StatusDot } from "../tracing/trace-table";
import { SpanInspector } from "./span-inspector";
import { SpanWaterfall, useTimeline } from "./span-waterfall";

/** One trace, with its spans; looked at again while LangSmith is still ingesting it. */
export function useTraceDetail(traceId: string | null) {
  return useQuery<TraceDetail>({
    queryKey: ["traces", "detail", traceId],
    queryFn: () => traceService.get(traceId as string),
    enabled: !!traceId,
    refetchInterval: (query) => (query.state.data && !query.state.data.complete ? 5000 : false),
  });
}

/** A trace on its own: for traces outside a conversation (others open in their thread). */
export const TraceDetailPage = ({ traceId }: { traceId: string }) => {
  const { data: trace, isLoading, isError } = useTraceDetail(traceId);

  if (isLoading) return <PageSkeleton />;
  if (isError || !trace) return <Unavailable what="trace" />;
  const title = previewLine(trace.input_preview) || trace.name;
  const threadHref = trace.thread_id && trace.agent_id ? `/agents/${trace.agent_id}/threads/${trace.thread_id}` : null;
  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4 p-4 sm:p-6">
      <BackToTracing />
      <header className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1">
          <h1 title={title} className="line-clamp-3 text-lg leading-snug font-semibold tracking-tight text-foreground [overflow-wrap:anywhere] sm:text-xl">
            {title}
          </h1>
          <TraceFacts trace={trace} />
        </div>
        {threadHref && (
          <Button variant="outline" size="sm" asChild>
            <Link href={threadHref}>
              <MessageSquare className="size-3.5" aria-hidden="true" /> Open conversation
            </Link>
          </Button>
        )}
      </header>
      <TurnView trace={trace} />
    </div>
  );
};

/** Status, kind, start, models -- one line under a trace's title. */
export function TraceFacts({ trace }: { trace: TraceDetail }) {
  return (
    <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
      <span className="inline-flex items-center gap-1.5">
        <StatusDot status={trace.status} />
        {trace.status === "error" ? "Failed" : trace.status === "pending" ? "In progress" : "Succeeded"}
      </span>
      <span>{trace.kind === "thread_title" ? "Thread title" : "Agent turn"}</span>
      <StartTime value={trace.start_time} />
      {trace.models.map((model) => (
        <span key={model} className="rounded-md bg-muted px-1.5 py-0.5 font-mono text-xs text-foreground">
          {model}
        </span>
      ))}
      {!trace.complete && <span className="text-[var(--viz-4)]">Still syncing from LangSmith…</span>}
    </p>
  );
}

/** A trace's figures, its spans as a tree on a time axis, and the chosen span's details. */
export function TurnView({ trace, className }: { trace: TraceDetail; className?: string }) {
  const firstError = trace.spans.find((s) => s.status === "error");
  const [selectedId, setSelectedId] = useState<string>((firstError ?? trace.spans[0])?.id ?? "");
  const { timings } = useTimeline(trace.spans);
  const selected = useMemo(() => trace.spans.find((s) => s.id === selectedId) ?? trace.spans[0], [trace.spans, selectedId]);

  const metrics = [
    { label: "Latency", value: formatDuration(trace.latency_ms) },
    { label: "First token", value: formatDuration(trace.first_token_ms) },
    { label: "Tokens", value: formatTokens(trace.total_tokens), title: `${formatTokensExact(trace.total_tokens)} tokens`, detail: tokenDetail(trace) },
    { label: "Cost", value: formatCost(trace.total_cost) },
    { label: "LLM calls", value: String(trace.llm_calls) },
    { label: "Tool calls", value: String(trace.tool_calls), detail: trace.error_count ? `${trace.error_count} failed` : undefined, error: trace.error_count > 0 },
  ];

  return (
    <div className={cn("flex min-w-0 flex-col gap-4", className)}>
      {trace.error && (
        <div role="alert" className="rounded-xl border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <span className="font-semibold">Run failed: </span>
          <span className="[overflow-wrap:anywhere]">{trace.error.split("\n")[0]}</span>
        </div>
      )}

      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-3 2xl:grid-cols-6">
        {metrics.map((metric) => (
          <div key={metric.label} className="min-w-0 bg-card px-4 py-2.5" title={metric.title}>
            <dt className="text-xs text-muted-foreground">{metric.label}</dt>
            <dd className="flex items-baseline gap-1.5">
              <span className={cn("font-mono text-lg font-semibold tabular-nums", metric.error ? "text-destructive" : "text-foreground")}>
                {metric.value}
              </span>
              {metric.detail && <span className="truncate text-xs text-muted-foreground">{metric.detail}</span>}
            </dd>
          </div>
        ))}
      </dl>

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
        <SpanWaterfall spans={trace.spans} selectedId={selected?.id ?? null} onSelect={setSelectedId} />
        {selected && (
          <div className="lg:sticky lg:top-4 lg:flex lg:max-h-[calc(100dvh-2rem)] lg:flex-col">
            <SpanInspector key={selected.id} span={selected} offsetMs={timings.get(selected.id)?.offset ?? 0} />
          </div>
        )}
      </div>
    </div>
  );
}

export function BackToTracing() {
  return (
    <Link
      href="/tracing"
      className="inline-flex w-fit items-center gap-1 rounded text-sm text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      <ArrowLeft className="size-4" aria-hidden="true" /> Tracing
    </Link>
  );
}

export function PageSkeleton() {
  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4 p-4 sm:p-6">
      <Skeleton className="h-5 w-24" />
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-16 w-full" />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
        <Skeleton className="h-96" />
        <Skeleton className="h-96" />
      </div>
    </div>
  );
}

export function Unavailable({ what }: { what: "trace" | "conversation" }) {
  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col items-center gap-3 p-10 text-center">
      <h1 className="text-lg font-semibold">This {what} isn&apos;t available</h1>
      <p className="text-sm text-muted-foreground">
        Its traces may be older than 14 days, still syncing from LangSmith, or belong to someone else.
      </p>
      <Button variant="outline" size="sm" asChild>
        <Link href="/tracing">Back to Tracing</Link>
      </Button>
    </div>
  );
}
