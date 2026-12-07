"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { formatFullDateTime } from "@/lib/relative-time";
import { parseServerDate } from "@/lib/server-date";
import { formatCost, formatDuration, formatTokens, formatTokensExact, previewLine } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import type { TraceStatus, TraceSummary } from "@/types";

export function StatusDot({ status, className }: { status: TraceStatus; className?: string }) {
  const label = status === "error" ? "Failed" : status === "pending" ? "In progress" : "Succeeded";
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      className={cn(
        "inline-block size-2 shrink-0 rounded-full",
        status === "error" && "bg-destructive",
        status === "pending" && "animate-pulse bg-[var(--viz-4)]",
        status === "success" && "bg-[var(--sage-text)]",
        className,
      )}
    />
  );
}

/** Where a trace opens: its conversation's waterfall, at this trace. */
export function traceHref(trace: Pick<TraceSummary, "id" | "thread_id">): string {
  return trace.thread_id ? `/tracing/threads/${trace.thread_id}?trace=${trace.id}` : `/tracing/${trace.id}`;
}

/** "Dec 7, 12:30 PM" in the reader's time zone; the full date on hover. */
export function StartTime({ value, className }: { value: string; className?: string }) {
  const date = parseServerDate(value);
  return (
    <time dateTime={date.toISOString()} title={formatFullDateTime(date)} className={cn("whitespace-nowrap", className)}>
      {date.toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
    </time>
  );
}

/** A duration; colored only when it stands out (amber from 30 s, red from 2 min). */
export function Latency({ ms, className }: { ms: number | null; className?: string }) {
  const tone = ms == null ? null : ms >= 120_000 ? "slow" : ms >= 30_000 ? "long" : null;
  return (
    <span
      className={cn(
        "font-mono tabular-nums whitespace-nowrap",
        tone === "long" && "text-[var(--viz-4)]",
        tone === "slow" && "text-destructive",
        className,
      )}
    >
      {formatDuration(ms)}
    </span>
  );
}

/** Tokens as LangSmith shows them; every token on hover. */
export function Tokens({ value, className }: { value: number; className?: string }) {
  return (
    <span title={`${formatTokensExact(value)} tokens`} className={cn("font-mono tabular-nums whitespace-nowrap", className)}>
      {formatTokens(value)}
    </span>
  );
}

function kindLabel(trace: TraceSummary): string {
  return trace.kind === "thread_title" ? "Thread title" : "Agent turn";
}

const HEAD = "px-3 py-2 text-left text-xs font-medium whitespace-nowrap text-muted-foreground";
const CELL = "px-3 py-2.5 align-top text-sm";

/** The Traces tab: one row per trace -- what was asked, what came back, and what it took. */
export function TraceTable({ traces }: { traces: TraceSummary[] }) {
  const router = useRouter();
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card">
      {/* Wide screens: a table */}
      <div className="hidden overflow-x-auto md:block">
        {/* Every column gets room to read; a narrow window scrolls the table sideways instead of squeezing it. */}
        <table className="w-full min-w-[87rem] table-fixed border-collapse">
          <colgroup>
            <col className="w-40" />
            <col className="w-64" />
            <col className="w-64" />
            <col className="w-44" />
            <col className="w-36" />
            <col className="w-24" />
            <col className="w-24" />
            <col className="w-24" />
            <col className="w-28" />
          </colgroup>
          <thead className="border-b border-border bg-muted/50">
            <tr>
              <th scope="col" className={HEAD}>Name</th>
              <th scope="col" className={HEAD}>Input</th>
              <th scope="col" className={HEAD}>Output</th>
              <th scope="col" className={HEAD}>Error</th>
              <th scope="col" className={HEAD}>Start time</th>
              <th scope="col" className={cn(HEAD, "text-right")}>Latency</th>
              <th scope="col" className={cn(HEAD, "text-right")}>Tokens</th>
              <th scope="col" className={cn(HEAD, "text-right")}>Cost</th>
              <th scope="col" className={cn(HEAD, "text-right")}>First token</th>
            </tr>
          </thead>
          <tbody>
            {traces.map((trace) => (
              <tr
                key={trace.id}
                onClick={() => router.push(traceHref(trace))}
                className="cursor-pointer border-b border-border transition-colors last:border-b-0 hover:bg-accent/60"
              >
                <td className={CELL}>
                  <Link
                    href={traceHref(trace)}
                    onClick={(event) => event.stopPropagation()}
                    className="flex min-w-0 items-center gap-2 rounded font-medium text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                  >
                    <StatusDot status={trace.status} />
                    <span className="truncate">{kindLabel(trace)}</span>
                  </Link>
                </td>
                <td className={CELL}>
                  <Preview role="You" text={trace.input_preview} />
                </td>
                <td className={CELL}>
                  <Preview role="AI" text={trace.output_preview} />
                </td>
                <td className={CELL}>
                  <ErrorText error={trace.error} count={trace.error_count} />
                </td>
                <td className={cn(CELL, "text-muted-foreground")}>
                  <StartTime value={trace.start_time} />
                </td>
                <td className={cn(CELL, "text-right")}>
                  <Latency ms={trace.latency_ms} />
                </td>
                <td className={cn(CELL, "text-right")}>
                  <Tokens value={trace.total_tokens} />
                </td>
                <td className={cn(CELL, "text-right font-mono tabular-nums whitespace-nowrap")}>{formatCost(trace.total_cost)}</td>
                <td className={cn(CELL, "text-right text-muted-foreground")}>
                  <span className="font-mono tabular-nums whitespace-nowrap">{formatDuration(trace.first_token_ms)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Phones: one card per trace */}
      <ul className="md:hidden">
        {traces.map((trace) => (
          <li key={trace.id} className="border-b border-border last:border-b-0">
            <Link
              href={traceHref(trace)}
              className="flex flex-col gap-1.5 px-4 py-3 transition-colors hover:bg-accent/60 focus-visible:bg-accent/60 focus-visible:outline-none"
            >
              <span className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                <span className="flex items-center gap-2">
                  <StatusDot status={trace.status} />
                  <span className="font-medium text-foreground">{kindLabel(trace)}</span>
                </span>
                <StartTime value={trace.start_time} />
              </span>
              <Preview role="You" text={trace.input_preview} />
              <Preview role="AI" text={trace.output_preview} />
              {(trace.error || trace.error_count > 0) && <ErrorText error={trace.error} count={trace.error_count} />}
              <span className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                <Latency ms={trace.latency_ms} />
                <span className="font-mono tabular-nums">first {formatDuration(trace.first_token_ms)}</span>
                <span>
                  <Tokens value={trace.total_tokens} /> tok
                </span>
                <span className="font-mono tabular-nums">{formatCost(trace.total_cost)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** A failure in one line (the whole message on hover); a dash when nothing failed. */
export function ErrorText({ error, count = 0 }: { error: string | null; count?: number }) {
  const line = error?.split(/\r?\n/).find((part) => part.trim())?.trim();
  if (!line && !count) return <span className="text-muted-foreground">—</span>;
  return (
    <span className="block truncate text-xs text-destructive" title={error ?? undefined}>
      {line ?? `${count} failed step${count === 1 ? "" : "s"}`}
    </span>
  );
}

/** One line of a question or answer, with who said it. */
export function Preview({ role, text }: { role: "You" | "AI"; text: string | null }) {
  const line = previewLine(text);
  return (
    <span className="flex min-w-0 items-baseline gap-1.5" title={line ?? undefined}>
      <span className="shrink-0 text-xs font-medium text-muted-foreground">{role}</span>
      <span className={cn("min-w-0 truncate", line ? "text-foreground" : "text-muted-foreground")}>{line ?? "—"}</span>
    </span>
  );
}
