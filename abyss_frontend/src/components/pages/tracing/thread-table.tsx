"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { formatCost, previewLine } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import type { TraceThreadSummary } from "@/types";
import { ErrorText, Latency, Preview, StartTime, Tokens } from "./trace-table";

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
        {/* Every column gets room to read; a narrow window scrolls the table sideways instead of squeezing it. */}
        <table className="w-full min-w-[103rem] table-fixed border-collapse">
          <colgroup>
            <col className="w-16" />
            <col className="w-64" />
            <col className="w-64" />
            <col className="w-56" />
            <col className="w-44" />
            <col className="w-36" />
            <col className="w-36" />
            <col className="w-24" />
            <col className="w-24" />
            <col className="w-24" />
            <col className="w-24" />
          </colgroup>
          <thead className="border-b border-border bg-muted/50">
            <tr>
              <th scope="col" className={cn(HEAD, "text-right")}>Turns</th>
              <th scope="col" className={HEAD}>First input</th>
              <th scope="col" className={HEAD}>Last output</th>
              <th scope="col" className={HEAD}>Thread</th>
              <th scope="col" className={HEAD}>Last error</th>
              <th scope="col" className={HEAD}>First start</th>
              <th scope="col" className={HEAD}>Last start</th>
              <th scope="col" className={cn(HEAD, "text-right")}>P50</th>
              <th scope="col" className={cn(HEAD, "text-right")}>P99</th>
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
                <td className={cn(CELL, "text-right font-mono tabular-nums")}>{thread.turns}</td>
                <td className={CELL}>
                  <Preview role="You" text={thread.first_input} />
                </td>
                <td className={CELL}>
                  <Preview role="AI" text={thread.last_output} />
                </td>
                <td className={CELL}>
                  <Link
                    href={threadHref(thread.thread_id)}
                    onClick={(event) => event.stopPropagation()}
                    className="block truncate rounded font-medium text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                    title={threadName(thread)}
                  >
                    {threadName(thread)}
                  </Link>
                  <span className="block truncate font-mono text-[11px] text-muted-foreground" title={thread.thread_id}>
                    {thread.thread_id}
                  </span>
                </td>
                <td className={CELL}>
                  <ErrorText error={thread.last_error} count={thread.errors} />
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
                  <Latency ms={thread.p99_latency_ms} />
                </td>
                <td className={cn(CELL, "text-right")}>
                  <Tokens value={thread.total_tokens} />
                </td>
                <td className={cn(CELL, "text-right font-mono tabular-nums whitespace-nowrap")}>{formatCost(thread.total_cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Phones: one card per conversation */}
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
                  <span className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
                    {thread.turns} turn{thread.turns === 1 ? "" : "s"}
                    <span className="truncate font-mono text-[11px]">{thread.thread_id.slice(0, 8)}</span>
                  </span>
                </span>
                <StartTime value={thread.last_start} className="shrink-0 text-xs text-muted-foreground" />
              </span>
              <Preview role="You" text={thread.first_input} />
              <Preview role="AI" text={thread.last_output} />
              {thread.errors > 0 && <ErrorText error={thread.last_error} count={thread.errors} />}
              <span className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                <span>
                  p50 <Latency ms={thread.p50_latency_ms} />
                </span>
                <span>
                  p99 <Latency ms={thread.p99_latency_ms} />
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
