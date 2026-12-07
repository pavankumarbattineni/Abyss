import { useMemo } from "react";

import { parseServerDate } from "@/lib/server-date";
import type { TraceSpan } from "@/types";

export interface Timing {
  offset: number; // ms from trace start
  duration: number; // ms
}

/** Span timings relative to the trace, and the trace's total length. */
export function useTimeline(spans: TraceSpan[]) {
  return useMemo(() => {
    const starts = spans.map((s) => parseServerDate(s.start_time).getTime());
    const ends = spans.map((s, i) => (s.end_time ? parseServerDate(s.end_time).getTime() : starts[i]));
    const origin = Math.min(...starts);
    const total = Math.max(1, Math.max(...ends) - origin);
    const timings = new Map<string, Timing>(
      spans.map((s, i) => [s.id, { offset: starts[i] - origin, duration: Math.max(0, ends[i] - starts[i]) }]),
    );
    return { origin, total, timings };
  }, [spans]);
}

/** A LangChain agent middleware hook: "<AnyMiddleware>.awrap_model_call", ".before_model"... */
const MIDDLEWARE_HOOK = /\.(a?wrap_(model|tool)_call|before_(agent|model)|after_(agent|model))$/;

/** LangChain/LangGraph plumbing: middleware wrappers and hooks, pass-through
 * steps, and a specialist's internal graph directly under its own tool call (it
 * repeats the tool's name). Hidden by default; their children move up to the
 * nearest meaningful ancestor. The root is never hidden. */
export function isFrameworkSpan(span: TraceSpan, parent?: TraceSpan): boolean {
  if (span.run_type !== "chain" || !span.parent_id) return false;
  return (
    /Middleware(\.|$)/.test(span.name) ||
    MIDDLEWARE_HOOK.test(span.name) ||
    /^(RunnableSequence|RunnableLambda|ChannelWrite|ChannelRead|Branch<)/.test(span.name) ||
    parent?.run_type === "tool"
  );
}

/** How many spans are framework plumbing. */
export function frameworkCount(spans: TraceSpan[]): number {
  const byId = new Map(spans.map((s) => [s.id, s]));
  return spans.filter((s) => isFrameworkSpan(s, s.parent_id ? byId.get(s.parent_id) : undefined)).length;
}

export interface TreeRow {
  span: TraceSpan;
  parent: string | null; // nearest shown ancestor
  depth: number;
}

/** The spans to show, in execution order, with parents/depth recomputed when plumbing is hidden. */
export function buildRows(spans: TraceSpan[], showAll: boolean): TreeRow[] {
  const byId = new Map(spans.map((s) => [s.id, s]));
  const hidden = (id: string | null): boolean => {
    const span = id ? byId.get(id) : undefined;
    return !showAll && !!span && isFrameworkSpan(span, span.parent_id ? byId.get(span.parent_id) : undefined);
  };
  const rows: TreeRow[] = [];
  const depthOf = new Map<string, number>();
  for (const span of spans) {
    if (hidden(span.id)) continue;
    let parent = span.parent_id;
    while (parent && hidden(parent)) parent = byId.get(parent)?.parent_id ?? null;
    const depth = parent ? (depthOf.get(parent) ?? 0) + 1 : 0;
    depthOf.set(span.id, depth);
    rows.push({ span, parent, depth });
  }
  return rows;
}

/** The trace's root span: the run itself. */
export function rootSpan(spans: TraceSpan[]): TraceSpan | undefined {
  return spans.find((s) => !s.parent_id) ?? spans[0];
}
