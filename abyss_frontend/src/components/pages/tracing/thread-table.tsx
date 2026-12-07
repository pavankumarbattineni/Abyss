"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { AlertTriangle } from "lucide-react";

import { formatCost, previewLine } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import type { TraceThreadSummary } from "@/types";
import { Latency, Preview, StartTime, Tokens } from "./trace-table";

export function threadHref(threadId: string): string {
  return `/tracing/threads/${threadId}`;
}

/** A thread's name: its title, else its first question. */
function threadName(thread: TraceThreadSummary): string {
  return thread.title || previewLine(thread.first_input) || "Untitled conversation";
}

const HEAD = "px-3 py-2 text-left text-xs font-medium whitespace-nowrap text-muted-foreground";
const CELL = "px-3 py-2.5 align-top text-sm";

/** The Threads tab: one row per conversation -- its turns, first question, latest answer and totals. */
export function ThreadTable({ threads }: { threads: TraceThreadSummary[] }) {
  const router = useRouter();
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card">
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full min-w-[56rem] table-fixed border-collapse">
          <colgroup>
            <col className="w-48" />
            <col className="w-14" />
            <col />
            <col className="w-28" />
            <col className="w-28" />
            <col className="w-[5.5rem]" />
            <col className="w-20" />
            <col className="w-20" />
          </colgroup>
          <thead className="border-b border-border bg-muted/50">
            <tr>
              <th scope="col" className={HEAD}>Thread</th>
              <th scope="col" className={cn(HEAD, "text-right")}>Turns</th>
              <th scope="col" className={HEAD}>First input · Last output</th>
              <th scope="col" className={HEAD}>First start</th>
              <th scope="col" className={HEAD}>Last start</th>
              <th scope="col" className={cn(HEAD, "text-right")}>P50 latency</th>
              <th scope="col" className={cn(HEAD, "text-right")}>Tokens</th>
              <th scope="col" className={cn(HEAD, "text-right")}>Cost</th>
            </tr>
          </thead>
          <tbody>
            {threads.map((thread) => (
              <tr
                key={thread.thread_id}
                onClick={() => router.push(threadHref(thread.thread_id))}
                className="cursor-pointer border-b border-border transition-colors last:border-b-0 hover:bg-accent/60"
              >
                <td className={CELL}>
                  <Link
                    href={threadHref(thread.thread_id)}
                    onClick={(event) => event.stopPropagation()}
                    className="block truncate rounded font-medium text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    title={threadName(thread)}
                  >
                    {threadName(thread)}
                  </Link>
                  <ThreadMeta thread={thread} />
                </td>
                <td className={cn(CELL, "text-right font-mono tabular-nums")}>{thread.turns}</td>
                <td className={CELL}>
                  <span className="flex flex-col gap-1">
                    <Preview role="You" text={thread.first_input} />
                    <Preview role="AI" text={thread.last_output} />
                  </span>
                </td>
                <td className={cn(CELL, "text-muted-foreground")}>
                  <StartTime value={thread.first_start} />
                </td>
                <td className={cn(CELL, "text-muted-foreground")}>
                  <StartTime value={thread.last_start} />
                </td>
                <td className={cn(CELL, "text-right")}>
                  <Latency ms={thread.p50_latency_ms} />
                </td>
                <td className={cn(CELL, "text-right")}>
                  <Tokens value={thread.total_tokens} />
                </td>
                <td className={cn(CELL, "text-right font-mono tabular-nums")}>{formatCost(thread.total_cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <ul className="md:hidden">
        {threads.map((thread) => (
          <li key={thread.thread_id} className="border-b border-border last:border-b-0">
            <Link
              href={threadHref(thread.thread_id)}
              className="flex flex-col gap-1.5 px-4 py-3 transition-colors hover:bg-accent/60 focus-visible:bg-accent/60 focus-visible:outline-none"
            >
              <span className="flex items-start justify-between gap-3">
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium text-foreground">{threadName(thread)}</span>
                  <ThreadMeta thread={thread} />
                </span>
                <StartTime value={thread.last_start} className="shrink-0 text-xs text-muted-foreground" />
              </span>
              <Preview role="You" text={thread.first_input} />
              <Preview role="AI" text={thread.last_output} />
              <span className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                <span>
                  p50 <Latency ms={thread.p50_latency_ms} />
                </span>
                <span>
                  <Tokens value={thread.total_tokens} /> tok
                </span>
                <span className="font-mono tabular-nums">{formatCost(thread.total_cost)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ThreadMeta({ thread }: { thread: TraceThreadSummary }) {
  return (
    <span className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
      <span className="md:hidden">
        {thread.turns} turn{thread.turns === 1 ? "" : "s"}
      </span>
      <span className="truncate font-mono text-[11px]" title={thread.thread_id}>
        {thread.thread_id.slice(0, 8)}
      </span>
      {thread.errors > 0 && (
        <span className="flex shrink-0 items-center gap-1 text-destructive">
          <AlertTriangle className="size-3" aria-hidden="true" />
          {thread.errors} failed
        </span>
      )}
    </span>
  );
}
