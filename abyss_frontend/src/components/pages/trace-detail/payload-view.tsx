"use client";

import { useState } from "react";
import { Bot, Settings2, User, Wrench } from "lucide-react";

import { CopyButton } from "@/components/shared/copy-button";
import { MarkdownContent } from "@/components/shared/markdown-content";
import { toMessages } from "@/lib/trace-messages";
import { cn } from "@/lib/utils";
import type { TraceMessage } from "@/types";

/** How a run's inputs and outputs read in Tracing: Markdown (messages as
 * cards, fields under their names, JSON as code blocks) or plain JSON. */

export type Format = "markdown" | "json";

/** Long content scrolls inside its own box, so one big payload doesn't stretch the page. */
const SCROLL_BOX = "max-h-[28rem] overflow-y-auto";

export function TrimmedNote() {
  return <p className="mt-2 text-xs text-muted-foreground">Shortened to fit (16 KB kept); LangSmith has it in full.</p>;
}

export function KeyValues({ title, rows }: { title: string; rows: [string, string][] }) {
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

/** A payload as Markdown (messages as cards, fields under their names) or as JSON. */
export function PayloadView({ value, format }: { value: unknown; format: Format }) {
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
  const messages = toMessages(value);
  if (messages) return <MessageList messages={messages} />;
  if (typeof value === "object" && !Array.isArray(value)) return <Fields value={value as Record<string, unknown>} />;
  return <JsonMarkdown value={value} />;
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

export function CodeView({ text }: { text: string }) {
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
