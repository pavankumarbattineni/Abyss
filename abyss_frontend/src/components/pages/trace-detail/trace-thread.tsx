"use client";

import { useQuery } from "@tanstack/react-query";
import { ChartColumn } from "lucide-react";

import { CopyButton } from "@/components/shared/copy-button";
import { formatCost, formatDuration, formatPercent, formatTokens, formatTokensExact, previewLine } from "@/lib/trace-format";
import { traceService } from "@/services";
import type { TraceThreadDetail } from "@/types";
import { StartTime } from "../tracing/trace-table";
import { BackToTracing, OpenConversation, PageSkeleton, Unavailable } from "./trace-detail";
import { TraceWorkspace } from "./trace-workspace";

/** A conversation's traces: its turns on the left, the chosen turn or run on the right. */
export const TraceThreadPage = ({ threadId }: { threadId: string }) => {
  const { data: thread, isLoading, isError } = useQuery<TraceThreadDetail>({
    queryKey: ["traces", "thread", threadId],
    queryFn: () => traceService.thread(threadId),
    // While a turn is still arriving from LangSmith, its figures in the list keep up too.
    refetchInterval: (query) => (query.state.data?.items.some((t) => !t.complete) ? 5000 : false),
  });

  if (isLoading) return <PageSkeleton />;
  if (isError || !thread) return <Unavailable what="conversation" />;

  const title = thread.title || previewLine(thread.first_input) || "Untitled conversation";
  const conversationHref = thread.agent_id ? `/agents/${thread.agent_id}/threads/${thread.thread_id}` : null;
  const cacheRate = thread.prompt_tokens ? thread.cache_read_tokens / thread.prompt_tokens : 0;
  const summary = [
    { label: "Turns", value: String(thread.turns) },
    { label: "P50", value: formatDuration(thread.p50_latency_ms) },
    { label: "Tokens", value: formatTokens(thread.total_tokens), title: `${formatTokensExact(thread.total_tokens)} tokens` },
    { label: "Cost", value: formatCost(thread.total_cost) },
    {
      label: "Cached",
      value: formatPercent(cacheRate),
      title: `${formatTokensExact(thread.cache_read_tokens)} of ${formatTokensExact(thread.prompt_tokens)} input tokens read from the cache`,
    },
  ];

  return (
    <TraceWorkspace
      turns={thread.items}
      header={
        <>
          <BackToTracing />
          <div className="min-w-0">
            <h1 title={title} className="line-clamp-2 text-base leading-snug font-semibold text-foreground [overflow-wrap:anywhere]">
              {title}
            </h1>
            <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
              <span>
                <StartTime value={thread.first_start} /> – <StartTime value={thread.last_start} />
              </span>
              <span className="inline-flex items-center font-mono" title={thread.thread_id}>
                {thread.thread_id.slice(0, 8)}
                <CopyButton label="Copy thread ID" text={thread.thread_id} />
              </span>
            </p>
          </div>
          <section aria-label="Summary" className="rounded-lg border border-border bg-background/60 px-3 py-2">
            <h2 className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
              <ChartColumn className="size-3.5 text-muted-foreground" aria-hidden="true" /> Summary
            </h2>
            <dl className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1.5">
              {summary.map((item) => (
                <div key={item.label} title={item.title} className="flex items-baseline gap-1">
                  <dt className="text-[11px] text-muted-foreground">{item.label}</dt>
                  <dd className="font-mono text-xs font-semibold tabular-nums text-foreground">{item.value}</dd>
                </div>
              ))}
            </dl>
          </section>
          {conversationHref && <OpenConversation href={conversationHref} />}
        </>
      }
    />
  );
};
