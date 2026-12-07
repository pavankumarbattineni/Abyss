"use client";

import { useEffect, useRef } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { parseAsString, useQueryState } from "nuqs";
import { MessageSquare } from "lucide-react";

import { CopyButton } from "@/components/shared/copy-button";
import { Button, Skeleton } from "@/components/ui";
import { formatCost, formatDuration, formatPercent, formatTokens, formatTokensExact, previewLine } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import { traceService } from "@/services";
import type { TraceSummary, TraceThreadDetail } from "@/types";
import { Latency, StartTime, StatusDot } from "../tracing/trace-table";
import { BackToTracing, PageSkeleton, TraceFacts, TurnView, Unavailable, useTraceDetail } from "./trace-detail";

/** A conversation's traces: each turn on the left, the chosen one's waterfall and details on the right. */
export const TraceThreadPage = ({ threadId }: { threadId: string }) => {
  const { data: thread, isLoading, isError } = useQuery<TraceThreadDetail>({
    queryKey: ["traces", "thread", threadId],
    queryFn: () => traceService.thread(threadId),
  });
  const [traceParam, setTraceParam] = useQueryState("trace", parseAsString);

  if (isLoading) return <PageSkeleton />;
  if (isError || !thread) return <Unavailable what="conversation" />;

  // The chosen trace; by default the latest turn (a title call only when there is no turn).
  const turns = thread.items;
  const fallback = [...turns].reverse().find((t) => t.kind === "agent_turn") ?? turns[turns.length - 1];
  const selectedId = turns.some((t) => t.id === traceParam) ? (traceParam as string) : fallback?.id ?? null;
  const title = thread.title || previewLine(thread.first_input) || "Untitled conversation";
  const conversationHref = thread.agent_id ? `/agents/${thread.agent_id}/threads/${thread.thread_id}` : null;
  const cacheRate = thread.prompt_tokens ? thread.cache_read_tokens / thread.prompt_tokens : 0;

  const summary = [
    { label: "Turns", value: String(thread.turns) },
    { label: "P50 latency", value: formatDuration(thread.p50_latency_ms) },
    { label: "Tokens", value: formatTokens(thread.total_tokens), title: `${formatTokensExact(thread.total_tokens)} tokens` },
    { label: "Cost", value: formatCost(thread.total_cost) },
    { label: "Cache read", value: formatPercent(cacheRate), title: `${formatTokensExact(thread.cache_read_tokens)} of ${formatTokensExact(thread.prompt_tokens)} input tokens` },
  ];

  return (
    <div className="mx-auto flex w-full max-w-[96rem] flex-col gap-4 p-4 sm:p-6">
      <BackToTracing />

      <header className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1">
          <h1 title={title} className="line-clamp-2 text-lg leading-snug font-semibold tracking-tight text-foreground [overflow-wrap:anywhere] sm:text-xl">
            {title}
          </h1>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
            <span>
              {thread.traces} trace{thread.traces === 1 ? "" : "s"}
            </span>
            <span>
              <StartTime value={thread.first_start} /> – <StartTime value={thread.last_start} />
            </span>
            <span className="inline-flex items-center gap-1 font-mono text-xs">
              {thread.thread_id}
              <CopyButton label="Copy thread ID" text={thread.thread_id} />
            </span>
          </p>
        </div>
        {conversationHref && (
          <Button variant="outline" size="sm" asChild>
            <Link href={conversationHref}>
              <MessageSquare className="size-3.5" aria-hidden="true" /> Open conversation
            </Link>
          </Button>
        )}
      </header>

      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-5">
        {summary.map((metric) => (
          <div key={metric.label} className="min-w-0 bg-card px-4 py-2.5 last:col-span-2 sm:last:col-span-1" title={metric.title}>
            <dt className="text-xs text-muted-foreground">{metric.label}</dt>
            <dd className="font-mono text-lg font-semibold tabular-nums text-foreground">{metric.value}</dd>
          </div>
        ))}
      </dl>

      <div className="grid items-start gap-4 2xl:grid-cols-[18rem_minmax(0,1fr)]">
        <TurnList turns={turns} selectedId={selectedId} onSelect={(id) => void setTraceParam(id)} />
        {selectedId && <SelectedTurn key={selectedId} traceId={selectedId} />}
      </div>
    </div>
  );
};

/** The conversation's traces in order: a column beside the waterfall on very wide screens, a scrolling row above it otherwise. */
function TurnList({ turns, selectedId, onSelect }: { turns: TraceSummary[]; selectedId: string | null; onSelect: (id: string) => void }) {
  // Agent turns numbered 1, 2, 3...; a title call has no number.
  const numbers = new Map<string, number>();
  for (const trace of turns) if (trace.kind === "agent_turn") numbers.set(trace.id, numbers.size + 1);
  // The chosen turn in view, also when the list is a row scrolled sideways.
  const selectedRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    selectedRef.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [selectedId]);
  return (
    <nav aria-label="Turns" className="min-w-0 2xl:sticky 2xl:top-4">
      <h2 className="mb-2 text-sm font-semibold text-foreground">Turns</h2>
      <ol className="flex gap-2 overflow-x-auto pb-1 2xl:max-h-[calc(100dvh-6rem)] 2xl:flex-col 2xl:overflow-x-visible 2xl:overflow-y-auto">
        {turns.map((trace) => {
          const turnNumber = numbers.get(trace.id);
          const isTurn = turnNumber != null;
          const selected = trace.id === selectedId;
          return (
            <li key={trace.id} className="w-64 shrink-0 2xl:w-auto">
              <button
                ref={selected ? selectedRef : undefined}
                type="button"
                onClick={() => onSelect(trace.id)}
                aria-current={selected ? "true" : undefined}
                className={cn(
                  "flex w-full flex-col gap-1 rounded-lg border px-3 py-2 text-left transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                  selected ? "border-highlight/60 bg-accent" : "border-border bg-card hover:bg-accent/60",
                )}
              >
                <span className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span
                    className={cn(
                      "inline-flex size-5 shrink-0 items-center justify-center rounded font-mono text-[11px] font-semibold",
                      isTurn ? "bg-primary/25 text-foreground" : "bg-muted text-muted-foreground",
                    )}
                    aria-hidden="true"
                  >
                    {isTurn ? turnNumber : "T"}
                  </span>
                  <StatusDot status={trace.status} />
                  <span className="font-medium text-foreground">{isTurn ? `Turn ${turnNumber}` : "Thread title"}</span>
                  <StartTime value={trace.start_time} className="ml-auto" />
                </span>
                <span className="line-clamp-2 text-sm text-foreground">{previewLine(trace.input_preview) ?? "—"}</span>
                <span className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
                  <Latency ms={trace.latency_ms} />
                  <span className="font-mono tabular-nums" title={`${formatTokensExact(trace.total_tokens)} tokens`}>
                    {formatTokens(trace.total_tokens)} tok
                  </span>
                  <span className="font-mono tabular-nums">{formatCost(trace.total_cost)}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function SelectedTurn({ traceId }: { traceId: string }) {
  const { data: trace, isLoading, isError } = useTraceDetail(traceId);
  if (isLoading) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-16 w-full" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (isError || !trace) {
    return <p className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">This trace didn&apos;t load.</p>;
  }
  const question = previewLine(trace.input_preview) || trace.name;
  return (
    <section aria-label="Selected turn" className="flex min-w-0 flex-col gap-3">
      <div className="min-w-0">
        <h2 title={question} className="line-clamp-2 text-base font-semibold text-foreground [overflow-wrap:anywhere]">
          {question}
        </h2>
        <TraceFacts trace={trace} />
      </div>
      <TurnView trace={trace} />
    </section>
  );
}
