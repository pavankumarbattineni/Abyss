"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Bot, ChevronDown, ChevronsDownUp, ChevronsUpDown, Settings2, SquareArrowOutUpRight, User, Wrench } from "lucide-react";

import { CopyButton } from "@/components/shared/copy-button";
import { MarkdownContent } from "@/components/shared/markdown-content";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { formatFullDateTime } from "@/lib/relative-time";
import { parseServerDate } from "@/lib/server-date";
import { formatCost, formatDuration, formatTokens, formatTokensExact, spanDisplayName, spanTypeStyle, turnOutput } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import type { TraceDetail, TraceMessage, TraceSpan } from "@/types";
import { tokenDetail } from "@/utils/cache-rate";
import { StatusDot } from "../tracing/trace-table";

type Format = "markdown" | "json";

/** Long content scrolls inside its own box, so one big payload doesn't stretch the page. */
const SCROLL_BOX = "max-h-[28rem] overflow-y-auto";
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

/** The nearest scrolling ancestor: the details pane on wide screens, the page on phones. */
function scrollParent(node: HTMLElement | null): HTMLElement | null {
  for (let el = node?.parentElement ?? null; el; el = el.parentElement) {
    const { overflowY } = getComputedStyle(el);
    if (overflowY === "auto" || overflowY === "scroll") return el;
  }
  return null;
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
  const sectionKey = sections.map((s) => s.id).join(",");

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

  // Scroll spy: the tab of the section under the sticky header.
  const [active, setActive] = useState<SectionId>("input");
  const headerRef = useRef<HTMLDivElement>(null);
  const rootRef = useRef<HTMLElement>(null);
  const sectionEls = useRef(new Map<SectionId, HTMLElement>());
  const clicked = useRef<SectionId | null>(null);
  const [headerHeight, setHeaderHeight] = useState<number>(0);

  useEffect(() => {
    const header = headerRef.current;
    if (!header) return;
    const observer = new ResizeObserver(() => setHeaderHeight(header.offsetHeight));
    observer.observe(header);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const scroller = scrollParent(rootRef.current);
    if (!scroller) return;
    const ids = sectionKey.split(",") as SectionId[];
    const onScroll = () => {
      const line = scroller.getBoundingClientRect().top + headerHeight + 24;
      let current = ids[0];
      for (const id of ids) {
        const el = sectionEls.current.get(id);
        if (el && el.getBoundingClientRect().top <= line) current = id;
      }
      // At the very end, short last sections can't reach the top: keep the one asked for.
      if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 2) {
        current = clicked.current && ids.includes(clicked.current) ? clicked.current : current;
      }
      setActive(current);
    };
    const forget = () => {
      clicked.current = null;
    };
    onScroll();
    scroller.addEventListener("scroll", onScroll, { passive: true });
    scroller.addEventListener("wheel", forget, { passive: true });
    scroller.addEventListener("touchmove", forget, { passive: true });
    return () => {
      scroller.removeEventListener("scroll", onScroll);
      scroller.removeEventListener("wheel", forget);
      scroller.removeEventListener("touchmove", forget);
    };
  }, [sectionKey, headerHeight]);

  const goTo = (id: SectionId) => {
    clicked.current = id;
    setActive(id);
    setCollapsed((current) => {
      if (!current.has(id)) return current;
      const next = new Set(current);
      next.delete(id);
      return next;
    });
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    requestAnimationFrame(() => sectionEls.current.get(id)?.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" }));
  };

  const register = (id: SectionId) => (el: HTMLElement | null) => {
    if (el) sectionEls.current.set(id, el);
    else sectionEls.current.delete(id);
  };
  const sectionProps = (id: SectionId) => ({
    id,
    sectionRef: register(id),
    collapsed: collapsed.has(id),
    onToggle: () => toggle(id),
    format: formatOf(id),
    onFormat: setFormat(id),
    scrollMargin: headerHeight + 8,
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

function TrimmedNote() {
  return <p className="mt-2 text-xs text-muted-foreground">Shortened to fit (16 KB kept); LangSmith has it in full.</p>;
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

function KeyValues({ title, rows }: { title: string; rows: [string, string][] }) {
  return (
    <div>
      {title && <h4 className="mb-1.5 text-xs font-semibold text-muted-foreground">{title}</h4>}
      <dl className="overflow-hidden rounded-lg border border-border">
        {rows.map(([key, value]) => (
          <div key={key} className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-3 border-b border-border px-3 py-1.5 text-sm last:border-b-0">
            <dt className="truncate font-mono text-xs leading-5 text-muted-foreground" title={key}>
              {key}
            </dt>
            <dd className="min-w-0 font-mono text-xs leading-5 break-words text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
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

/** A payload as Markdown (messages as cards, fields under their names) or as JSON. */
function PayloadView({ value, format }: { value: unknown; format: Format }) {
  const empty = value == null || (typeof value === "object" && Object.keys(value as object).length === 0);
  if (empty) return <p className="py-3 text-sm text-muted-foreground">Nothing recorded.</p>;
  if (format === "json") return <CodeView text={JSON.stringify(value, null, 2)} />;
  if (typeof value === "object" && value !== null && "_truncated" in value) {
    return <CodeView text={String((value as { _truncated: string })._truncated)} />;
  }
  if (typeof value === "string") {
    return (
      <div className={cn("rounded-lg border border-border bg-card px-3 py-2.5", SCROLL_BOX)}>
        <TextBlock text={value} />
      </div>
    );
  }
  const messages = toMessages(value) ?? (isMessageList(value) ? value.messages : null);
  if (messages) return <MessageList messages={messages} />;
  if (typeof value === "object" && !Array.isArray(value)) return <Fields value={value as Record<string, unknown>} />;
  return <JsonMarkdown value={value} />;
}

function isMessageList(value: unknown): value is { messages: TraceMessage[] } {
  if (!value || typeof value !== "object" || !("messages" in value)) return false;
  const messages = (value as { messages: unknown }).messages;
  return Array.isArray(messages) && messages.every((m) => m && typeof m === "object" && "role" in m && "content" in m);
}

/** Text a field holds: a string, or a message's content (a tool's reply is often one). */
function asText(value: unknown): string | null {
  if (typeof value === "string") return value;
  if (value && typeof value === "object") {
    const data = (value as { kwargs?: unknown }).kwargs ?? value;
    const content = (data as { content?: unknown }).content;
    if (typeof content === "string") return content;
  }
  return null;
}

const ROLE_OF: Record<string, TraceMessage["role"]> = {
  human: "user",
  user: "user",
  HumanMessage: "user",
  ai: "assistant",
  assistant: "assistant",
  AIMessage: "assistant",
  AIMessageChunk: "assistant",
  system: "system",
  SystemMessage: "system",
  tool: "tool",
  ToolMessage: "tool",
};

/** A message's content as text: a string, or the text parts of a list of parts. */
function contentText(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part) => (typeof part === "string" ? part : typeof (part as { text?: unknown })?.text === "string" ? (part as { text: string }).text : ""))
    .filter(Boolean)
    .join("\n\n");
}

/** LangChain messages (plain or serialized, alone or under `messages`) as messages; null when the value isn't that. */
function toMessages(value: unknown): TraceMessage[] | null {
  const list = Array.isArray(value) ? value : (value as { messages?: unknown } | null)?.messages;
  if (!Array.isArray(list) || list.length === 0) return null;
  if (!Array.isArray(value) && Object.keys(value as object).length > 1) return null; // other fields too: show them all
  const items: unknown[] = list.length === 1 && Array.isArray(list[0]) ? list[0] : list;
  const messages: TraceMessage[] = [];
  for (const item of items) {
    if (!item || typeof item !== "object") return null;
    const outer = item as Record<string, unknown>;
    const data = (outer.kwargs && typeof outer.kwargs === "object" ? outer.kwargs : outer) as Record<string, unknown>;
    const kind = Array.isArray(outer.id) ? String(outer.id[outer.id.length - 1]) : String(data.type ?? data.role ?? "");
    const role = ROLE_OF[kind];
    if (!role || !("content" in data)) return null;
    const calls = Array.isArray(data.tool_calls)
      ? (data.tool_calls as { name?: unknown; args?: unknown }[]).map((call) => ({
          name: typeof call?.name === "string" ? call.name : null,
          args: call?.args,
        }))
      : [];
    messages.push({
      role,
      content: contentText(data.content),
      name: typeof data.name === "string" ? data.name : undefined,
      tool_calls: calls.length ? calls : undefined,
    });
  }
  return messages;
}

/** A tool's or step's inputs/outputs: each field as a card under its name. */
function Fields({ value }: { value: Record<string, unknown> }) {
  const entries = Object.entries(value).filter(([, v]) => v != null && v !== "");
  if (!entries.length) return <p className="py-3 text-sm text-muted-foreground">Nothing recorded.</p>;
  return (
    <div className="flex flex-col gap-3">
      {entries.map(([key, field]) => {
        const messages = toMessages(field);
        const text = messages ? null : asText(field);
        if (messages) {
          // Messages are cards already: under a plain label, not in another box.
          return (
            <section key={key} className="min-w-0">
              <h4 className="mb-1.5 font-mono text-xs font-semibold text-muted-foreground">{key}</h4>
              <MessageList messages={messages} />
            </section>
          );
        }
        return (
          <section key={key} className="min-w-0 overflow-hidden rounded-lg border border-border bg-card">
            <h4 className="flex items-center gap-2 border-b border-border bg-muted/40 px-3 py-1.5 font-mono text-xs font-semibold text-foreground">
              {key}
              <CopyButton className="ml-auto" label={`Copy ${key}`} text={text ?? JSON.stringify(field, null, 2)} />
            </h4>
            <div className={cn("px-3 py-2.5", SCROLL_BOX)}>
              {text != null ? <TextBlock text={text} /> : <JsonMarkdown value={field} />}
            </div>
          </section>
        );
      })}
    </div>
  );
}

/** Text as Markdown; text that is JSON as a JSON code block. */
function TextBlock({ text }: { text: string }) {
  const json = prettyJson(text);
  if (json != null) return <MarkdownContent content={fence(json)} className="font-sans text-sm leading-relaxed" />;
  return <MarkdownContent content={text} className="font-sans text-sm leading-relaxed" />;
}

/** A value as a JSON code block, in Markdown. */
function JsonMarkdown({ value }: { value: unknown }) {
  return <MarkdownContent content={fence(JSON.stringify(value, null, 2))} className="font-sans text-sm" />;
}

function fence(json: string): string {
  return `\`\`\`json\n${json}\n\`\`\``;
}

/** The text indented, when it is JSON; null otherwise. */
function prettyJson(text: string): string | null {
  const trimmed = text.trim();
  if (!/^[[{]/.test(trimmed)) return null;
  try {
    return JSON.stringify(JSON.parse(trimmed), null, 2);
  } catch {
    return null; // not JSON after all
  }
}

function CodeView({ text }: { text: string }) {
  return (
    <div className="relative">
      <pre className="max-h-[28rem] overflow-auto rounded-lg bg-muted/60 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words text-foreground">{text}</pre>
    </div>
  );
}

const ROLE_LABEL: Record<TraceMessage["role"], string> = {
  system: "System",
  user: "User",
  assistant: "AI",
  tool: "Tool",
};

const ROLE_ICON = { system: Settings2, user: User, assistant: Bot, tool: Wrench } as const;

const ROLE_TONE: Record<TraceMessage["role"], string> = {
  user: "bg-primary/25 text-foreground",
  assistant: "bg-[color-mix(in_srgb,var(--viz-1)_16%,transparent)] text-[var(--viz-1)]",
  system: "bg-muted text-muted-foreground",
  tool: "bg-[color-mix(in_srgb,var(--viz-4)_18%,transparent)] text-foreground",
};

/** Messages as cards: who said it, then what they said (Markdown) and any tool calls. */
function MessageList({ messages }: { messages: TraceMessage[] }) {
  return (
    <ol className="flex flex-col gap-3">
      {messages.map((message, index) => {
        const RoleIcon = ROLE_ICON[message.role] ?? Bot;
        return (
          <li key={index} className="min-w-0 overflow-hidden rounded-lg border border-border bg-card">
            <p className="flex items-center gap-2 border-b border-border bg-muted/40 px-3 py-1.5 text-sm font-semibold text-foreground">
              <span className={cn("inline-flex size-5 items-center justify-center rounded", ROLE_TONE[message.role])}>
                <RoleIcon className="size-3" aria-hidden="true" />
              </span>
              {ROLE_LABEL[message.role] ?? message.role}
              {message.name && <span className="font-mono text-xs font-normal text-muted-foreground">{message.name}</span>}
              <CopyButton className="ml-auto" label="Copy message" text={message.content || JSON.stringify(message.tool_calls ?? [], null, 2)} />
            </p>
            <div className={cn("flex flex-col gap-2 px-3 py-2.5", SCROLL_BOX)}>
              {message.content && <MessageText text={message.content} collapsible={message.role === "system"} />}
              {message.tool_calls?.map((call, callIndex) => (
                <div key={callIndex} className="overflow-hidden rounded-md border border-border">
                  <p className="flex items-center gap-1.5 border-b border-border bg-muted/40 px-2.5 py-1 font-mono text-xs text-foreground">
                    <Wrench className="size-3 text-[var(--viz-4)]" aria-hidden="true" />
                    {call.name ?? "tool"}
                  </p>
                  <div className="px-2.5 py-2">
                    {typeof call.args === "string" ? <TextBlock text={call.args} /> : <JsonMarkdown value={call.args} />}
                  </div>
                </div>
              ))}
              {!message.content && !message.tool_calls?.length && <p className="text-sm text-muted-foreground">(empty)</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function MessageText({ text, collapsible }: { text: string; collapsible: boolean }) {
  const long = text.length > 600;
  const [open, setOpen] = useState<boolean>(!collapsible || !long);
  return (
    <div>
      <div className={cn("relative", collapsible && !open && "max-h-36 overflow-hidden")}>
        <TextBlock text={text} />
        {collapsible && !open && <span className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-card to-transparent" aria-hidden="true" />}
      </div>
      {collapsible && long && (
        <button type="button" onClick={() => setOpen((value) => !value)} aria-expanded={open} className="mt-1 text-xs font-medium text-sage-text hover:text-foreground">
          {open ? "Show less" : `Show full prompt (${text.length.toLocaleString()} characters)`}
        </button>
      )}
    </div>
  );
}
