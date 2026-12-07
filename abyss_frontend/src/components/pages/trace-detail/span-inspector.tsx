"use client";

import { useMemo, useState } from "react";
import { AlertTriangle, ChevronDown, ChevronsDownUp, ChevronsUpDown, SquareArrowOutUpRight } from "lucide-react";

import { CopyButton } from "@/components/shared/copy-button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { formatFullDateTime } from "@/lib/relative-time";
import { parseServerDate } from "@/lib/server-date";
import { formatCost, formatDuration, formatTokens, formatTokensExact, spanDisplayName, spanTypeStyle } from "@/lib/trace-format";
import { turnOutput } from "@/lib/trace-messages";
import { cn } from "@/lib/utils";
import type { TraceDetail, TraceSpan } from "@/types";
import { tokenDetail } from "@/utils/cache-rate";
import { StatusDot } from "../tracing/trace-table";
import { CodeView, type Format, KeyValues, PayloadView, TrimmedNote } from "./payload-view";
import { useScrollSpy } from "./use-scroll-spy";

type SectionId = "input" | "output" | "model-calls" | "tool-calls" | "attributes";

interface SpanInspectorProps {
  span: TraceSpan;
  /** Every run of the turn: the model and tool calls inside `span` come from here. */
  spans: TraceSpan[];
  /** ms from the start of the trace. */
  offsetMs: number;
  /** The turn the run belongs to: "Turn 2", "Thread title". */
  turnLabel: string;
  /** The whole trace, when the run shown is the turn itself: adds its call counts and models. */
  trace?: TraceDetail;
  /** Controls on the right of the header (e.g. Previous / Next turn). */
  actions?: React.ReactNode;
  /** Show one of the calls on its own. */
  onOpenRun?: (spanId: string) => void;
}

/** The runs inside `rootId`, in the order they ran (parents always come before their children). */
function runsInside(rootId: string, spans: TraceSpan[]): TraceSpan[] {
  const inside = new Set<string>([rootId]);
  const found: TraceSpan[] = [];
  for (const span of spans) {
    if (span.parent_id && inside.has(span.parent_id)) {
      inside.add(span.id);
      found.push(span);
    }
  }
  return found;
}

/** One run in full, as one page: Input, Output, the calls inside it and its Attributes.
 * The tabs follow the scroll, and jump to their section when clicked. */
export function SpanInspector({ span, spans, offsetMs, turnLabel, trace, actions, onOpenRun }: SpanInspectorProps) {
  const style = spanTypeStyle(span.run_type);
  const Icon = style.icon;
  const statusText = span.status === "error" ? "Failed" : span.status === "pending" ? "In progress" : "Succeeded";

  const inside = useMemo(() => runsInside(span.id, spans), [span.id, spans]);
  const modelCalls = useMemo(() => inside.filter((s) => s.run_type === "llm"), [inside]);
  const toolCalls = useMemo(() => inside.filter((s) => s.run_type === "tool"), [inside]);
  // A turn's own output only: the agent hands back the whole conversation.
  const output = useMemo(() => (span.parent_id ? { value: span.outputs, leftOut: 0 } : turnOutput(span.inputs, span.outputs)), [span]);

  const sections = useMemo(() => {
    const list: { id: SectionId; label: string; count?: number }[] = [
      { id: "input", label: "Input" },
      { id: "output", label: "Output" },
    ];
    if (modelCalls.length) list.push({ id: "model-calls", label: "Model calls", count: modelCalls.length });
    if (toolCalls.length) list.push({ id: "tool-calls", label: "Tool calls", count: toolCalls.length });
    list.push({ id: "attributes", label: "Attributes" });
    return list;
  }, [modelCalls.length, toolCalls.length]);
  const { active, goTo: scrollTo, register, rootRef, headerRef, scrollMargin } = useScrollSpy(useMemo(() => sections.map((s) => s.id), [sections]));

  const [collapsed, setCollapsed] = useState<Set<SectionId>>(() => new Set());
  const [formats, setFormats] = useState<Partial<Record<SectionId, Format>>>({});
  const formatOf = (id: SectionId): Format => formats[id] ?? "markdown";
  const setFormat = (id: SectionId) => (value: Format) => setFormats((current) => ({ ...current, [id]: value }));
  const toggle = (id: SectionId) =>
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allCollapsed = sections.every((s) => collapsed.has(s.id));

  /** Jump to a section, opening it first if it was collapsed. */
  const goTo = (id: SectionId) => {
    setCollapsed((current) => {
      if (!current.has(id)) return current;
      const next = new Set(current);
      next.delete(id);
      return next;
    });
    scrollTo(id);
  };

  const sectionProps = (id: SectionId) => ({
    id,
    sectionRef: register(id),
    collapsed: collapsed.has(id),
    onToggle: () => toggle(id),
    format: formatOf(id),
    onFormat: setFormat(id),
    scrollMargin,
  });

  const tags = Array.isArray(span.meta?.tags) ? (span.meta.tags as unknown[]).map(String) : [];
  const metadata = Object.entries(span.meta ?? {}).filter(([key]) => key !== "tags");
  const runFacts: [string, string][] = [
    ["Run ID", span.id],
    ["Type", `${style.label} (${span.run_type})`],
    ["Name", span.name],
    ["Started", formatFullDateTime(parseServerDate(span.start_time))],
    ...(span.end_time ? ([["Ended", formatFullDateTime(parseServerDate(span.end_time))]] as [string, string][]) : []),
  ];

  return (
    <article ref={rootRef} aria-label="Run details" className="flex min-w-0 flex-col">
      {/* Sticky: which run, of which turn, and the way around its sections */}
      <div ref={headerRef} className="sticky top-0 z-10 border-b border-border bg-background/95 backdrop-blur">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-2 px-4 pt-3 sm:px-6">
          <span
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-md"
            style={{ color: style.color, background: `color-mix(in srgb, ${style.color} 14%, transparent)` }}
            title={style.label}
          >
            <Icon className="size-4" aria-hidden="true" />
          </span>
          <h2 className="min-w-0 truncate text-base font-semibold text-foreground" title={span.name}>
            {spanDisplayName(span)}
          </h2>
          <span className="inline-flex items-center gap-0.5 rounded-md bg-muted pr-1 pl-2 text-xs text-muted-foreground">
            ID
            <CopyButton label="Copy run ID" text={span.id} />
          </span>
          <span className="rounded-md border border-highlight/60 bg-accent px-2 py-0.5 text-xs font-semibold text-foreground">{turnLabel}</span>
          {actions && <div className="ml-auto flex items-center gap-1">{actions}</div>}
        </div>
        <div className="flex items-center gap-2 px-4 pt-2 pb-2 sm:px-6">
          <nav aria-label="Sections" className="-mx-1 flex min-w-0 flex-1 gap-1 overflow-x-auto px-1">
            {sections.map((section) => (
              <button
                key={section.id}
                type="button"
                onClick={() => goTo(section.id)}
                aria-current={active === section.id ? "true" : undefined}
                className={cn(
                  "shrink-0 rounded-md px-2.5 py-1 text-sm font-medium whitespace-nowrap transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                  active === section.id ? "bg-accent text-foreground" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {section.label}
                {section.count != null && <span className="ml-1 font-mono text-xs tabular-nums text-muted-foreground">{section.count}</span>}
              </button>
            ))}
          </nav>
          <button
            type="button"
            onClick={() => setCollapsed(allCollapsed ? new Set() : new Set(sections.map((s) => s.id)))}
            aria-label={allCollapsed ? "Expand all sections" : "Collapse all sections"}
            title={allCollapsed ? "Expand all" : "Collapse all"}
            className="flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            {allCollapsed ? <ChevronsUpDown className="size-4" aria-hidden="true" /> : <ChevronsDownUp className="size-4" aria-hidden="true" />}
          </button>
        </div>
      </div>

      {/* What it took */}
      <dl className="flex flex-wrap gap-x-6 gap-y-3 border-b border-border px-4 py-3 sm:px-6">
        <Fact label="Status">
          <span className="inline-flex items-center gap-1.5 font-sans">
            <StatusDot status={span.status} />
            {statusText}
          </span>
        </Fact>
        <Fact label="Latency">{formatDuration(span.latency_ms)}</Fact>
        {span.first_token_ms != null && <Fact label="First token">{formatDuration(span.first_token_ms)}</Fact>}
        <Fact label="Started" title={formatFullDateTime(parseServerDate(span.start_time))}>
          +{formatDuration(offsetMs)}
        </Fact>
        {span.total_tokens > 0 && (
          <Fact
            label="Tokens"
            detail={tokenDetail(span)}
            title={`${formatTokensExact(span.total_tokens)} tokens: ${formatTokensExact(span.prompt_tokens)} in, ${formatTokensExact(span.completion_tokens)} out`}
          >
            {formatTokens(span.total_tokens)}
          </Fact>
        )}
        {span.total_cost != null && <Fact label="Cost">{formatCost(span.total_cost)}</Fact>}
        {trace && <Fact label="LLM calls">{trace.llm_calls}</Fact>}
        {trace && (
          <Fact label="Tool calls" detail={trace.error_count ? `${trace.error_count} failed` : undefined}>
            {trace.tool_calls}
          </Fact>
        )}
        {(span.model || (trace && trace.models.length > 0)) && (
          <Fact label={trace && trace.models.length > 1 ? "Models" : "Model"}>
            <span className="flex flex-wrap gap-1">
              {(span.model ? [span.model] : (trace?.models ?? [])).map((model) => (
                <span key={model} className="rounded bg-muted px-1.5 py-px text-xs">
                  {model}
                </span>
              ))}
            </span>
          </Fact>
        )}
      </dl>

      {span.error && (
        <div role="alert" className="mx-4 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 p-3 sm:mx-6">
          <p className="flex items-center gap-1.5 text-xs font-semibold text-destructive">
            <AlertTriangle className="size-3.5" aria-hidden="true" /> Error
          </p>
          <pre className="mt-1 max-h-40 overflow-auto font-mono text-xs whitespace-pre-wrap break-words text-destructive">{span.error}</pre>
        </div>
      )}

      <Section title="Input" copyText={JSON.stringify(span.inputs, null, 2)} {...sectionProps("input")}>
        <PayloadView value={span.inputs} format={formatOf("input")} />
        {span.inputs_truncated && <TrimmedNote />}
      </Section>

      <Section title="Output" copyText={JSON.stringify(output.value, null, 2)} {...sectionProps("output")}>
        {output.leftOut > 0 && (
          <p className="mb-2 text-xs text-muted-foreground">
            This turn&apos;s messages only; {output.leftOut} earlier message{output.leftOut === 1 ? "" : "s"} from previous turns left out.
          </p>
        )}
        <PayloadView value={output.value} format={formatOf("output")} />
        {span.outputs_truncated && <TrimmedNote />}
      </Section>

      {modelCalls.length > 0 && (
        <Section title="Model calls" count={modelCalls.length} {...sectionProps("model-calls")}>
          <CallList calls={modelCalls} format={formatOf("model-calls")} onOpenRun={onOpenRun} />
        </Section>
      )}

      {toolCalls.length > 0 && (
        <Section title="Tool calls" count={toolCalls.length} {...sectionProps("tool-calls")}>
          <CallList calls={toolCalls} format={formatOf("tool-calls")} onOpenRun={onOpenRun} />
        </Section>
      )}

      <Section
        title="Attributes"
        copyText={JSON.stringify({ tags, metadata: Object.fromEntries(metadata), run: Object.fromEntries(runFacts) }, null, 2)}
        {...sectionProps("attributes")}
      >
        {formatOf("attributes") === "json" ? (
          <CodeView text={JSON.stringify({ tags, metadata: Object.fromEntries(metadata), run: Object.fromEntries(runFacts) }, null, 2)} />
        ) : (
          <div className="flex flex-col gap-4">
            {tags.length > 0 && (
              <div>
                <h4 className="mb-1.5 text-xs font-semibold text-muted-foreground">Tags</h4>
                <div className="flex flex-wrap gap-1.5">
                  {tags.map((tag) => (
                    <span key={tag} className="rounded-md bg-muted px-2 py-0.5 font-mono text-xs text-foreground">
                      {tag}
                    </span>
                  ))}
                </div>
              </div>
            )}
            {metadata.length > 0 && <KeyValues title="Metadata" rows={metadata.map(([key, value]) => [key, typeof value === "string" ? value : JSON.stringify(value)])} />}
            <KeyValues title="Run" rows={runFacts} />
          </div>
        )}
      </Section>
      {/* Room to bring the last section up under the header. */}
      <div aria-hidden="true" className="h-[40vh]" />
    </article>
  );
}

interface SectionProps {
  id: SectionId;
  title: string;
  count?: number;
  collapsed: boolean;
  onToggle: () => void;
  format: Format;
  onFormat: (value: Format) => void;
  scrollMargin: number;
  sectionRef: (el: HTMLElement | null) => void;
  copyText?: string;
  children: React.ReactNode;
}

function Section({ id, title, count, collapsed, onToggle, format, onFormat, scrollMargin, sectionRef, copyText, children }: SectionProps) {
  const headingId = `run-section-${id}`;
  return (
    <section ref={sectionRef} aria-labelledby={headingId} data-section={id} className="border-b border-border" style={{ scrollMarginTop: scrollMargin }}>
      <div className="flex items-center gap-2 px-4 py-3 sm:px-6">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={!collapsed}
          className="flex items-center gap-1.5 rounded text-sm font-semibold text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <ChevronDown className={cn("size-4 text-muted-foreground transition-transform duration-150", collapsed && "-rotate-90")} aria-hidden="true" />
          <span id={headingId}>{title}</span>
          {count != null && <span className="font-mono text-xs font-normal tabular-nums text-muted-foreground">{count}</span>}
        </button>
        <div className="ml-auto flex items-center gap-1">
          <Select value={format} onValueChange={(value) => onFormat(value as Format)}>
            <SelectTrigger aria-label={`${title} format`} className="h-7 w-[6.75rem] text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent align="end">
              <SelectItem value="markdown">Markdown</SelectItem>
              <SelectItem value="json">JSON</SelectItem>
            </SelectContent>
          </Select>
          {copyText != null && <CopyButton label={`Copy ${title.toLowerCase()} as JSON`} text={copyText} />}
        </div>
      </div>
      {!collapsed && <div className="px-4 pb-5 sm:px-6">{children}</div>}
    </section>
  );
}

function Fact({ label, children, detail, title }: { label: string; children: React.ReactNode; detail?: string; title?: string }) {
  return (
    <div className="min-w-0" title={title}>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 font-mono text-sm tabular-nums text-foreground">
        {children}
        {detail && <span className="ml-1.5 font-sans text-xs text-muted-foreground">{detail}</span>}
      </dd>
    </div>
  );
}

/** The calls inside a run, each folded to one line; open one for its input, output and metadata. */
function CallList({ calls, format, onOpenRun }: { calls: TraceSpan[]; format: Format; onOpenRun?: (spanId: string) => void }) {
  return (
    <ol className="flex flex-col gap-2">
      {calls.map((call, index) => (
        <CallCard key={call.id} call={call} index={index + 1} format={format} onOpenRun={onOpenRun} />
      ))}
    </ol>
  );
}

function CallCard({ call, index, format, onOpenRun }: { call: TraceSpan; index: number; format: Format; onOpenRun?: (spanId: string) => void }) {
  const [open, setOpen] = useState<boolean>(false);
  const style = spanTypeStyle(call.run_type);
  const Icon = style.icon;
  const failed = call.status === "error";
  return (
    <li className="overflow-hidden rounded-lg border border-border bg-card">
      <div className="flex items-center gap-2 px-3 py-2">
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="flex min-w-0 flex-1 items-center gap-2 rounded text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform duration-150", !open && "-rotate-90")} aria-hidden="true" />
          <span className="w-5 shrink-0 font-mono text-xs tabular-nums text-muted-foreground">{index}</span>
          <Icon className="size-3.5 shrink-0" style={{ color: failed ? "var(--destructive)" : style.color }} aria-hidden="true" />
          <span className={cn("truncate text-sm font-medium", failed ? "text-destructive" : "text-foreground")} title={call.name}>
            {spanDisplayName(call)}
          </span>
          {call.model && <span className="hidden truncate rounded bg-muted px-1.5 py-px font-mono text-[11px] text-muted-foreground md:inline">{call.model}</span>}
          <span className="ml-auto flex shrink-0 items-center gap-3 font-mono text-xs tabular-nums text-muted-foreground">
            <span>{formatDuration(call.latency_ms)}</span>
            {call.total_tokens > 0 && <span title={`${formatTokensExact(call.total_tokens)} tokens`}>{formatTokens(call.total_tokens)}</span>}
            {call.total_cost != null && <span className="hidden sm:inline">{formatCost(call.total_cost)}</span>}
          </span>
        </button>
        {onOpenRun && (
          <button
            type="button"
            onClick={() => onOpenRun(call.id)}
            aria-label={`Open call ${index} on its own`}
            title="Open on its own"
            className="flex size-6 shrink-0 items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <SquareArrowOutUpRight className="size-3.5" aria-hidden="true" />
          </button>
        )}
      </div>
      {open && (
        <div className="flex flex-col gap-4 border-t border-border px-3 py-3">
          {call.error && <pre className="font-mono text-xs whitespace-pre-wrap break-words text-destructive">{call.error}</pre>}
          <div>
            <h4 className="mb-1.5 text-xs font-semibold text-muted-foreground">Input</h4>
            <PayloadView value={call.inputs} format={format} />
            {call.inputs_truncated && <TrimmedNote />}
          </div>
          <div>
            <h4 className="mb-1.5 text-xs font-semibold text-muted-foreground">Output</h4>
            <PayloadView value={call.outputs} format={format} />
            {call.outputs_truncated && <TrimmedNote />}
          </div>
          {call.meta && Object.keys(call.meta).length > 0 && (
            <div>
              <h4 className="mb-1.5 text-xs font-semibold text-muted-foreground">Metadata</h4>
              {format === "json" ? (
                <CodeView text={JSON.stringify(call.meta, null, 2)} />
              ) : (
                <KeyValues title="" rows={Object.entries(call.meta).map(([key, value]) => [key, typeof value === "string" ? value : JSON.stringify(value)])} />
              )}
            </div>
          )}
        </div>
      )}
    </li>
  );
}

