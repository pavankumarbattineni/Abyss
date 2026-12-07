"use client";

import Link from "next/link";
import { ArrowLeft, MessageSquare } from "lucide-react";

import { Button, Skeleton } from "@/components/ui";
import { previewLine } from "@/lib/trace-format";
import { StartTime, StatusDot } from "../tracing/trace-table";
import { TraceWorkspace } from "./trace-workspace";
import { useTraceDetail } from "./use-trace-detail";

/** A trace on its own: for traces outside a conversation (others open in their thread). */
export const TraceDetailPage = ({ traceId }: { traceId: string }) => {
  const { data: trace, isLoading, isError } = useTraceDetail(traceId);

  if (isLoading) return <PageSkeleton />;
  if (isError || !trace) return <Unavailable what="trace" />;
  const title = previewLine(trace.input_preview) || trace.name;
  const conversationHref = trace.thread_id && trace.agent_id ? `/agents/${trace.agent_id}/threads/${trace.thread_id}` : null;
  return (
    <TraceWorkspace
      turns={[trace]}
      header={
        <>
          <BackToTracing />
          <div className="min-w-0">
            <h1 title={title} className="line-clamp-2 text-base leading-snug font-semibold text-foreground [overflow-wrap:anywhere]">
              {title}
            </h1>
            <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
              <span className="inline-flex items-center gap-1.5">
                <StatusDot status={trace.status} />
                {trace.kind === "thread_title" ? "Thread title" : "Agent turn"}
              </span>
              <StartTime value={trace.start_time} />
            </p>
          </div>
          {conversationHref && <OpenConversation href={conversationHref} />}
        </>
      }
    />
  );
};

export function OpenConversation({ href }: { href: string }) {
  return (
    <Button variant="outline" size="sm" asChild className="w-fit">
      <Link href={href}>
        <MessageSquare className="size-3.5" aria-hidden="true" /> Open conversation
      </Link>
    </Button>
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

/** The two panes' shape while the trace loads. */
export function PageSkeleton() {
  return (
    <div className="flex flex-col lg:h-full lg:flex-row">
      <div className="flex flex-col gap-3 border-b border-border p-4 lg:w-[30%] lg:min-w-[17rem] lg:border-r lg:border-b-0">
        <Skeleton className="h-5 w-24" />
        <Skeleton className="h-6 w-3/4" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="mt-3 h-16 w-full" />
        <Skeleton className="h-16 w-full" />
      </div>
      <div className="flex flex-1 flex-col gap-4 p-4 sm:p-6">
        <Skeleton className="h-8 w-1/2" />
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-80 w-full" />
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
