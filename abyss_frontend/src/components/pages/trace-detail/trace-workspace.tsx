"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { parseAsString, useQueryState } from "nuqs";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";

import { Button, Input, Skeleton } from "@/components/ui";
import { previewLine } from "@/lib/trace-format";
import type { TraceSummary } from "@/types";
import { SpanInspector } from "./span-inspector";
import { rootSpan, useTimeline } from "./span-tree";
import { useTraceDetail } from "./use-trace-detail";
import { TurnTree, type TurnLabel } from "./turn-tree";

interface TraceWorkspaceProps {
  /** The traces, oldest first. */
  turns: TraceSummary[];
  /** Top of the left panel: the way back, the title, its figures. */
  header: React.ReactNode;
}

/** Turns on the left (30%), the chosen turn or run on the right (70%). The
 * choice lives in the URL (?trace=, ?span=), so it can be shared and reloaded. */
export function TraceWorkspace({ turns, header }: TraceWorkspaceProps) {
  const [traceParam, setTraceParam] = useQueryState("trace", parseAsString);
  const [spanParam, setSpanParam] = useQueryState("span", parseAsString);
  const [filter, setFilter] = useState<string>("");

  const labels = useMemo(() => {
    const map = new Map<string, TurnLabel>();
    let number = 0;
    for (const trace of turns) {
      if (trace.kind === "agent_turn") {
        number += 1;
        map.set(trace.id, { number, text: `Turn ${number}` });
      } else {
        map.set(trace.id, { number: null, text: "Thread title" });
      }
    }
    return map;
  }, [turns]);

  // By default the latest turn (a title call only when there is no turn).
  const fallback = [...turns].reverse().find((t) => t.kind === "agent_turn") ?? turns[turns.length - 1];
  const selectedTraceId = turns.some((t) => t.id === traceParam) ? (traceParam as string) : (fallback?.id ?? null);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(selectedTraceId ? [selectedTraceId] : []));

  const query = filter.trim().toLowerCase();
  const shown = query
    ? turns.filter((t) =>
        [labels.get(t.id)?.text, previewLine(t.input_preview), previewLine(t.output_preview)].some((text) => text?.toLowerCase().includes(query)),
      )
    : turns;

  const selectTurn = (id: string) => {
    void setTraceParam(id);
    void setSpanParam(null);
    setExpanded((current) => new Set(current).add(id));
  };
  const selectSpan = (traceId: string, spanId: string) => {
    void setTraceParam(traceId);
    void setSpanParam(spanId);
  };
  const toggle = (id: string) =>
    setExpanded((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const index = turns.findIndex((t) => t.id === selectedTraceId);
  const previous = index > 0 ? turns[index - 1] : null;
  const next = index >= 0 && index < turns.length - 1 ? turns[index + 1] : null;

  // A new choice starts at the top of the details.
  const detailsRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    detailsRef.current?.scrollTo({ top: 0 });
  }, [selectedTraceId, spanParam]);

  const navigation = (
    <>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label={previous ? `Previous: ${labels.get(previous.id)?.text}` : "No previous turn"}
        title={previous ? labels.get(previous.id)?.text : undefined}
        disabled={!previous}
        onClick={() => previous && selectTurn(previous.id)}
      >
        <ChevronLeft className="size-4" aria-hidden="true" />
      </Button>
      <span className="font-mono text-xs tabular-nums text-muted-foreground">
        {index + 1}/{turns.length}
      </span>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label={next ? `Next: ${labels.get(next.id)?.text}` : "No next turn"}
        title={next ? labels.get(next.id)?.text : undefined}
        disabled={!next}
        onClick={() => next && selectTurn(next.id)}
      >
        <ChevronRight className="size-4" aria-hidden="true" />
      </Button>
    </>
  );

  return (
    <div className="flex flex-col lg:h-full lg:flex-row">
      <aside aria-label="Turns" className="flex min-w-0 flex-col border-b border-border bg-card/40 lg:h-full lg:w-[30%] lg:min-w-[17rem] lg:shrink-0 lg:border-r lg:border-b-0">
        <div className="flex flex-col gap-3 border-b border-border p-4">{header}</div>
        {turns.length > 1 && (
          <div className="relative px-3 pt-3">
            <Search className="pointer-events-none absolute top-1/2 left-6 mt-1.5 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
            <Input
              value={filter}
              onChange={(event) => setFilter(event.target.value)}
              placeholder="Filter turns"
              aria-label="Filter turns"
              className="h-8 pl-8 text-sm"
            />
          </div>
        )}
        <nav aria-label="Turns and runs" className="max-h-[55dvh] min-h-0 overflow-y-auto p-2 lg:max-h-none lg:flex-1">
          {shown.length ? (
            <TurnTree
              turns={shown}
              labels={labels}
              selectedTraceId={selectedTraceId}
              selectedSpanId={spanParam}
              expanded={expanded}
              onToggle={toggle}
              onSelectTurn={selectTurn}
              onSelectSpan={selectSpan}
            />
          ) : (
            <p className="px-2 py-6 text-center text-sm text-muted-foreground">No turns match “{filter.trim()}”.</p>
          )}
        </nav>
      </aside>

      <div ref={detailsRef} className="min-w-0 flex-1 lg:h-full lg:overflow-y-auto">
        {selectedTraceId ? (
          <SelectedRun
            key={selectedTraceId}
            traceId={selectedTraceId}
            spanId={spanParam}
            turnLabel={labels.get(selectedTraceId)?.text ?? "Trace"}
            actions={turns.length > 1 ? navigation : undefined}
            onOpenRun={(spanId) => selectSpan(selectedTraceId, spanId)}
          />
        ) : (
          <p className="p-10 text-center text-sm text-muted-foreground">No turns recorded.</p>
        )}
      </div>
    </div>
  );
}

interface SelectedRunProps {
  traceId: string;
  spanId: string | null;
  turnLabel: string;
  actions?: React.ReactNode;
  onOpenRun: (spanId: string) => void;
}

/** The chosen run of the chosen turn: only this turn's runs are looked at. */
function SelectedRun({ traceId, spanId, turnLabel, actions, onOpenRun }: SelectedRunProps) {
  const { data: trace, isLoading, isError } = useTraceDetail(traceId);
  const spans = useMemo(() => trace?.spans ?? [], [trace]);
  const { timings } = useTimeline(spans);

  if (isLoading) {
    return (
      <div className="flex flex-col gap-4 p-4 sm:p-6">
        <Skeleton className="h-8 w-1/2" />
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-80 w-full" />
      </div>
    );
  }
  if (isError || !trace) {
    return <p className="m-6 rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">This trace didn&apos;t load.</p>;
  }
  const root = rootSpan(spans);
  const span = spans.find((s) => s.id === spanId) ?? root;
  if (!span) return <p className="p-10 text-center text-sm text-muted-foreground">No runs recorded for this turn.</p>;
  return (
    <>
      {!trace.complete && (
        <p className="border-b border-border bg-muted/40 px-4 py-2 text-xs text-muted-foreground sm:px-6">Still syncing from LangSmith…</p>
      )}
      <SpanInspector
        key={span.id}
        span={span}
        spans={spans}
        offsetMs={timings.get(span.id)?.offset ?? 0}
        turnLabel={turnLabel}
        trace={span.id === root?.id ? trace : undefined}
        actions={actions}
        onOpenRun={onOpenRun}
      />
    </>
  );
}
