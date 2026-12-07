"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";

import { Skeleton } from "@/components/ui";
import { formatCost, formatTokens, formatTokensExact, previewLine, spanDisplayName, spanTypeStyle } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import type { TraceSpan, TraceSummary } from "@/types";
import { Latency, StartTime, StatusDot } from "../tracing/trace-table";
import { buildRows, frameworkCount, useTimeline } from "./span-tree";
import { useTraceDetail } from "./use-trace-detail";

interface TurnTreeProps {
  turns: TraceSummary[];
  /** "Turn 2", "Thread title" -- by trace id. */
  labels: Map<string, TurnLabel>;
  selectedTraceId: string | null;
  /** The chosen run inside the selected turn; null: the turn itself. */
  selectedSpanId: string | null;
  expanded: Set<string>;
  onToggle: (traceId: string) => void;
  onSelectTurn: (traceId: string) => void;
  onSelectSpan: (traceId: string, spanId: string) => void;
}

export interface TurnLabel {
  /** 1, 2, 3... for agent turns; null for a title call. */
  number: number | null;
  text: string;
}

/** Every turn of the conversation; an open turn lists its runs underneath it. */
export function TurnTree({ turns, labels, selectedTraceId, selectedSpanId, expanded, onToggle, onSelectTurn, onSelectSpan }: TurnTreeProps) {
  // Keep the chosen turn in view when it changes (e.g. from Previous / Next).
  const selectedRef = useRef<HTMLLIElement>(null);
  useEffect(() => {
    selectedRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selectedTraceId]);

  return (
    <ol className="flex flex-col gap-1">
      {turns.map((trace) => {
        const label = labels.get(trace.id) ?? { number: null, text: trace.name };
        const open = expanded.has(trace.id);
        const selected = trace.id === selectedTraceId;
        const turnSelected = selected && !selectedSpanId;
        return (
          <li key={trace.id} ref={selected ? selectedRef : undefined} className="min-w-0">
            <div
              className={cn(
                "relative flex items-start rounded-lg transition-colors",
                turnSelected ? "bg-accent" : selected ? "bg-accent/50" : "hover:bg-accent/40",
              )}
            >
              {selected && <span className="absolute inset-y-1 left-0 w-0.5 rounded-full bg-highlight" aria-hidden="true" />}
              <button
                type="button"
                onClick={() => onToggle(trace.id)}
                aria-expanded={open}
                aria-label={`${open ? "Collapse" : "Expand"} ${label.text}`}
                className="mt-2 ml-1 flex size-6 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              >
                <ChevronRight className={cn("size-4 transition-transform duration-150", open && "rotate-90")} aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => onSelectTurn(trace.id)}
                aria-current={turnSelected ? "true" : undefined}
                className="flex min-w-0 flex-1 flex-col gap-1 rounded-lg py-2 pr-3 pl-1.5 text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <TurnBadge number={label.number} />
                  <span className={cn("truncate text-sm text-foreground", selected ? "font-semibold" : "font-medium")}>{label.text}</span>
                  <StatusDot status={trace.status} />
                  <StartTime value={trace.start_time} className="ml-auto shrink-0 text-xs text-muted-foreground" />
                </span>
                <span className="line-clamp-1 text-xs text-muted-foreground [overflow-wrap:anywhere]">
                  {previewLine(trace.input_preview) ?? "—"}
                </span>
                <span className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <Chip>
                    <Latency ms={trace.latency_ms} />
                  </Chip>
                  <Chip title={`${formatTokensExact(trace.total_tokens)} tokens`}>
                    {formatTokens(trace.total_tokens)} / {formatCost(trace.total_cost)}
                  </Chip>
                </span>
              </button>
            </div>
            {open && (
              <TurnRuns
                traceId={trace.id}
                selectedSpanId={selected ? selectedSpanId : null}
                onSelect={(spanId) => onSelectSpan(trace.id, spanId)}
              />
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function TurnBadge({ number, className }: { number: number | null; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex size-5 shrink-0 items-center justify-center rounded font-mono text-[11px] font-semibold",
        number != null ? "bg-primary/25 text-foreground" : "bg-muted text-muted-foreground",
        className,
      )}
      aria-hidden="true"
    >
      {number ?? "T"}
    </span>
  );
}

function Chip({ children, title }: { children: React.ReactNode; title?: string }) {
  return (
    <span title={title} className="inline-flex items-center rounded border border-border bg-background/60 px-1.5 py-px font-mono tabular-nums text-muted-foreground">
      {children}
    </span>
  );
}

/** A turn's runs as a tree: each with its type, time and tokens, and a bar for when it ran. */
function TurnRuns({ traceId, selectedSpanId, onSelect }: { traceId: string; selectedSpanId: string | null; onSelect: (spanId: string) => void }) {
  const { data: trace, isLoading, isError } = useTraceDetail(traceId);
  const spans = useMemo(() => trace?.spans ?? [], [trace]);
  const [showAll, setShowAll] = useState<boolean>(false);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const { total, timings } = useTimeline(spans);
  const hiddenCount = useMemo(() => frameworkCount(spans), [spans]);

  // The root is the turn itself (the row above), so its children start the tree.
  const rows = useMemo(() => buildRows(spans, showAll).filter((row) => row.depth > 0), [spans, showAll]);
  const withChildren = useMemo(() => new Set(rows.map((row) => row.parent).filter((id): id is string => !!id)), [rows]);
  const visible = useMemo(() => {
    const hidden = new Set<string>();
    return rows.filter((row) => {
      if (row.parent && (hidden.has(row.parent) || collapsed.has(row.parent))) {
        hidden.add(row.span.id);
        return false;
      }
      return true;
    });
  }, [rows, collapsed]);

  if (isLoading) {
    return (
      <div className="flex flex-col gap-1.5 py-2 pr-2 pl-9">
        <Skeleton className="h-5 w-3/4" />
        <Skeleton className="h-5 w-2/3" />
        <Skeleton className="h-5 w-1/2" />
      </div>
    );
  }
  if (isError || !trace) return <p className="py-2 pl-9 text-xs text-muted-foreground">These runs didn&apos;t load.</p>;
  if (!rows.length) return <p className="py-2 pl-9 text-xs text-muted-foreground">No runs recorded inside this turn.</p>;

  const toggle = (id: string) =>
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="relative mt-0.5 mb-1 ml-4 border-l border-border pl-1">
      <ul aria-label="Runs">
        {visible.map(({ span, depth }) => {
          const timing = timings.get(span.id) ?? { offset: 0, duration: 0 };
          return (
            <RunRow
              key={span.id}
              span={span}
              depth={depth - 1}
              left={(timing.offset / total) * 100}
              width={(timing.duration / total) * 100}
              selected={span.id === selectedSpanId}
              hasChildren={withChildren.has(span.id)}
              collapsed={collapsed.has(span.id)}
              onToggle={() => toggle(span.id)}
              onSelect={() => onSelect(span.id)}
            />
          );
        })}
      </ul>
      {hiddenCount > 0 && (
        <button
          type="button"
          onClick={() => setShowAll((value) => !value)}
          aria-pressed={showAll}
          className="mt-0.5 ml-2 rounded px-1.5 py-0.5 text-[11px] text-sage-text hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          {showAll ? "Hide framework steps" : `Show ${hiddenCount} framework steps`}
        </button>
      )}
    </div>
  );
}

interface RunRowProps {
  span: TraceSpan;
  depth: number;
  /** Where the run sits in the turn, as % of its length. */
  left: number;
  width: number;
  selected: boolean;
  hasChildren: boolean;
  collapsed: boolean;
  onToggle: () => void;
  onSelect: () => void;
}

function RunRow({ span, depth, left, width, selected, hasChildren, collapsed, onToggle, onSelect }: RunRowProps) {
  const style = spanTypeStyle(span.run_type);
  const Icon = style.icon;
  const failed = span.status === "error";
  return (
    <li className={cn("relative rounded-md transition-colors", selected ? "bg-accent" : "hover:bg-accent/40")}>
      {selected && <span className="absolute inset-y-1 left-0 w-0.5 rounded-full bg-highlight" aria-hidden="true" />}
      <div className="flex items-start" style={{ paddingLeft: `${depth * 0.875}rem` }}>
        {hasChildren ? (
          <button
            type="button"
            onClick={onToggle}
            aria-expanded={!collapsed}
            aria-label={`${collapsed ? "Expand" : "Collapse"} ${spanDisplayName(span)}`}
            className="mt-1 flex size-5 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <ChevronRight className={cn("size-3.5 transition-transform duration-150", !collapsed && "rotate-90")} aria-hidden="true" />
          </button>
        ) : (
          <span className="size-5 shrink-0" />
        )}
        <button
          type="button"
          onClick={onSelect}
          aria-current={selected ? "true" : undefined}
          title={span.name}
          className="flex min-w-0 flex-1 flex-col gap-1 rounded-md py-1 pr-2 pl-1 text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <span className="flex min-w-0 items-center gap-1.5">
            <Icon className="size-3.5 shrink-0" style={{ color: failed ? "var(--destructive)" : style.color }} aria-hidden="true" />
            <span className={cn("truncate text-[13px]", failed ? "text-destructive" : "text-foreground", selected && "font-medium")}>
              {spanDisplayName(span)}
            </span>
            <span className="ml-auto shrink-0 pl-1 text-[11px] text-muted-foreground">
              <Latency ms={span.latency_ms} />
            </span>
          </span>
          <span className="flex items-center gap-2">
            <span className="relative h-1 min-w-0 flex-1 rounded-full bg-muted" aria-hidden="true">
              <span
                className="absolute inset-y-0 rounded-full"
                style={{
                  left: `${left}%`,
                  width: `max(3px, ${width}%)`,
                  background: failed ? "var(--destructive)" : style.color,
                  opacity: span.run_type === "chain" ? 0.6 : 1,
                }}
              />
            </span>
            {span.total_tokens > 0 && (
              <span className="shrink-0 font-mono text-[10px] tabular-nums text-muted-foreground" title={`${formatTokensExact(span.total_tokens)} tokens`}>
                {formatTokens(span.total_tokens)}
              </span>
            )}
          </span>
        </button>
      </div>
    </li>
  );
}
