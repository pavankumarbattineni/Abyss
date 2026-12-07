"use client";

import { useState } from "react";
import { AlertTriangle, Wrench } from "lucide-react";

import { CopyButton } from "@/components/shared/copy-button";
import { MarkdownContent } from "@/components/shared/markdown-content";
import { formatFullDateTime } from "@/lib/relative-time";
import { parseServerDate } from "@/lib/server-date";
import { formatCost, formatDuration, formatTokens, formatTokensExact, spanDisplayName, spanTypeStyle } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import type { TraceDetail, TraceMessage, TraceSpan } from "@/types";
import { tokenDetail } from "@/utils/cache-rate";
import { StatusDot } from "../tracing/trace-table";

type Tab = "input" | "output" | "metadata";

interface SpanInspectorProps {
  span: TraceSpan;
  /** ms from the start of the trace. */
  offsetMs: number;
  /** The turn the run belongs to: "Turn 2", "Thread title". */
  turnLabel: string;
  /** The whole trace, when the run shown is the turn itself: adds its call counts and models. */
  trace?: TraceDetail;
  /** Controls on the right of the header (e.g. Previous / Next turn). */
  actions?: React.ReactNode;
}

/** One run in full: what it is, what it took, and its input, output and metadata. */
export function SpanInspector({ span, offsetMs, turnLabel, trace, actions }: SpanInspectorProps) {
  const [tab, setTab] = useState<Tab>("input");
  const [raw, setRaw] = useState<boolean>(false);
  const style = spanTypeStyle(span.run_type);
  const Icon = style.icon;
  const payload = tab === "input" ? span.inputs : tab === "output" ? span.outputs : span.meta;
  const truncated = (tab === "input" && span.inputs_truncated) || (tab === "output" && span.outputs_truncated);
  const statusText = span.status === "error" ? "Failed" : span.status === "pending" ? "In progress" : "Succeeded";

  return (
    <section aria-label="Run details" className="flex min-w-0 flex-col">
      {/* Identity: which run, of which turn */}
      <header className="sticky top-0 z-10 flex flex-wrap items-center gap-x-2 gap-y-2 border-b border-border bg-background/95 px-4 py-3 backdrop-blur sm:px-6">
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
      </header>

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
          <pre className="mt-1 max-h-40 overflow-auto font-mono text-xs whitespace-pre-wrap break-words text-destructive">
            {span.error}
          </pre>
        </div>
      )}

      {/* Input, output, metadata */}
      <div className="flex items-center justify-between gap-2 px-4 pt-4 sm:px-6">
        <div role="tablist" aria-label="Run data" className="inline-flex rounded-lg bg-muted p-0.5">
          {(["input", "output", "metadata"] as const).map((value) => (
            <button
              key={value}
              type="button"
              role="tab"
              aria-selected={tab === value}
              onClick={() => setTab(value)}
              className={cn(
                "rounded-md px-3 py-1 text-sm font-medium capitalize transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                tab === value ? "bg-card text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {value}
            </button>
          ))}
        </div>
        {payload != null && (
          <span className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setRaw((value) => !value)}
              aria-pressed={raw}
              className="rounded px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
            >
              {raw ? "Formatted" : "Raw JSON"}
            </button>
            <CopyButton label={`Copy ${tab}`} text={JSON.stringify(payload, null, 2)} />
          </span>
        )}
      </div>
      <div className="px-4 pt-3 pb-8 sm:px-6" role="tabpanel">
        {/* Keyed by tab: each tab starts with fresh fold states. */}
        {raw && payload != null ? <CodeView text={JSON.stringify(payload, null, 2)} /> : <Payload key={tab} value={payload} />}
        {truncated && (
          <p className="mt-2 text-xs text-muted-foreground">
            Shortened to fit (16 KB kept); LangSmith has it in full.
          </p>
        )}
      </div>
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

function isMessageList(value: unknown): value is { messages: TraceMessage[] } {
  if (!value || typeof value !== "object" || !("messages" in value)) return false;
  const messages = (value as { messages: unknown }).messages;
  return Array.isArray(messages) && messages.every((m) => m && typeof m === "object" && "role" in m && "content" in m);
}

function Payload({ value }: { value: unknown }) {
  if (value == null || (typeof value === "object" && Object.keys(value as object).length === 0)) {
    return <p className="py-6 text-center text-sm text-muted-foreground">Nothing recorded.</p>;
  }
  if (isMessageList(value)) return <MessageList messages={value.messages} />;
  if (typeof value === "object" && "_truncated" in (value as object)) {
    return <CodeView text={String((value as { _truncated: string })._truncated)} />;
  }
  if (typeof value === "string") return <TextBlock text={value} />;
  const messages = toMessages(value);
  if (messages) return <MessageList messages={messages} />;
  if (typeof value === "object" && !Array.isArray(value)) return <Fields value={value as Record<string, unknown>} />;
  return <CodeView text={JSON.stringify(value, null, 2)} />;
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

/** A LangChain message list (plain or serialized) as messages; null when the value isn't one. */
function toMessages(value: unknown): TraceMessage[] | null {
  if (!Array.isArray(value) || value.length === 0) return null;
  const items: unknown[] = value.length === 1 && Array.isArray(value[0]) ? value[0] : value;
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

/** A tool's or step's inputs/outputs: each field under its name, as text where it is text. */
function Fields({ value }: { value: Record<string, unknown> }) {
  const entries = Object.entries(value).filter(([, v]) => v != null && v !== "");
  if (!entries.length) return <p className="py-6 text-center text-sm text-muted-foreground">Nothing recorded.</p>;
  return (
    <div className="flex flex-col gap-3">
      {entries.map(([key, field]) => {
        const messages = toMessages(field);
        const text = messages ? null : asText(field);
        return (
          <section key={key} className="min-w-0">
            <h3 className="mb-1 font-mono text-[11px] font-semibold text-muted-foreground">{key}</h3>
            {messages ? (
              <MessageList messages={messages} />
            ) : text != null ? (
              <TextBlock text={text} />
            ) : (
              <CodeView text={JSON.stringify(field, null, 2)} />
            )}
          </section>
        );
      })}
    </div>
  );
}

/** JSON as indented code; anything else as Markdown. */
function TextBlock({ text }: { text: string }) {
  const json = prettyJson(text);
  if (json != null) return <CodeView text={json} />;
  return <MarkdownContent content={text} className="font-sans text-sm leading-relaxed" />;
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
    <pre className="overflow-x-auto rounded-lg bg-muted/60 p-3 font-mono text-xs leading-relaxed whitespace-pre-wrap break-words text-foreground">
      {text}
    </pre>
  );
}

const ROLE_LABEL: Record<TraceMessage["role"], string> = {
  system: "System",
  user: "User",
  assistant: "Assistant",
  tool: "Tool result",
};

function MessageList({ messages }: { messages: TraceMessage[] }) {
  return (
    <ol className="flex flex-col gap-3">
      {messages.map((message, index) => (
        <li key={index} className="min-w-0">
          <p className="mb-1 flex items-center gap-2 text-[11px] font-semibold tracking-wide text-muted-foreground">
            <span
              className={cn(
                "rounded px-1.5 py-0.5",
                message.role === "user" && "bg-primary/25 text-foreground",
                message.role === "assistant" && "bg-[color-mix(in_srgb,var(--viz-1)_14%,transparent)] text-[var(--viz-1)]",
                message.role === "system" && "bg-muted text-muted-foreground",
                message.role === "tool" && "bg-[color-mix(in_srgb,var(--viz-4)_16%,transparent)] text-foreground",
              )}
            >
              {ROLE_LABEL[message.role] ?? message.role}
            </span>
            {message.name && <span className="font-mono font-normal">{message.name}</span>}
          </p>
          {message.content && <MessageText text={message.content} collapsible={message.role === "system"} />}
          {message.tool_calls?.map((call, callIndex) => (
            <div key={callIndex} className="mt-2 overflow-hidden rounded-lg border border-border">
              <p className="flex items-center gap-1.5 border-b border-border bg-muted/50 px-2.5 py-1 font-mono text-xs text-foreground">
                <Wrench className="size-3 text-[var(--viz-4)]" aria-hidden="true" />
                {call.name ?? "tool"}
              </p>
              <pre className="overflow-x-auto p-2.5 font-mono text-xs whitespace-pre-wrap break-words text-muted-foreground">
                {typeof call.args === "string" ? call.args : JSON.stringify(call.args, null, 2)}
              </pre>
            </div>
          ))}
        </li>
      ))}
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
        {collapsible && !open && (
          <span className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-card to-transparent" aria-hidden="true" />
        )}
      </div>
      {collapsible && long && (
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="mt-1 text-xs font-medium text-sage-text hover:text-foreground"
        >
          {open ? "Show less" : `Show full prompt (${text.length.toLocaleString()} characters)`}
        </button>
      )}
    </div>
  );
}
