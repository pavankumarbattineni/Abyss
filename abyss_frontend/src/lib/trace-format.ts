import { Bot, Brain, Database, FileText, Link2, Search, Wrench, type LucideIcon } from "lucide-react";

import type { SpanType, TokenTally, TokenUsageModel, TraceSpan } from "@/types";

/** 850 ms, 4.2 s, 1 m 05 s. */
export function formatDuration(ms: number | null | undefined): string {
  if (ms == null) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(ms < 10_000 ? 2 : 1)} s`;
  const minutes = Math.floor(ms / 60_000);
  const seconds = Math.round((ms % 60_000) / 1000);
  return `${minutes} m ${String(seconds).padStart(2, "0")} s`;
}

/** Up to four significant digits, as LangSmith shows them: 980, 38.9K, 450K, 1.179M. */
export function formatTokens(value: number | null | undefined): string {
  if (!value) return "0";
  if (value < 1000) return String(value);
  // 999,960 rounds to 1000K: that is 1M.
  const inK = Number((value / 1000).toFixed(Math.max(0, 4 - String(Math.floor(value / 1000)).length)));
  if (value < 1_000_000 && inK < 1000) return `${inK}K`;
  const inM = value / 1_000_000;
  return `${Number(inM.toFixed(Math.max(0, 4 - String(Math.floor(inM)).length)))}M`;
}

/** Every token: 1,149,354. */
export function formatTokensExact(value: number | null | undefined): string {
  return (value ?? 0).toLocaleString("en-US");
}

/** As LangSmith shows cost: to four decimals, trailing zeros dropped
 * ($0.047, $0.0161, <$0.0001); two decimals from a dollar up. */
export function formatCost(value: number | null | undefined): string {
  if (value == null) return "—";
  if (value === 0) return "$0";
  if (value < 0.0001) return "<$0.0001";
  if (value >= 1) return `$${value.toFixed(2)}`;
  return `$${Number(value.toFixed(4))}`;
}

export function formatPercent(rate: number): string {
  if (rate === 0) return "0%";
  if (rate < 0.001) return "<0.1%";
  return `${(rate * 100).toFixed(rate < 0.1 ? 1 : 0)}%`;
}

interface SpanTypeStyle {
  label: string;
  icon: LucideIcon;
  /** CSS colour (a design token) for bars and icons. */
  color: string;
}

const SPAN_TYPES: Record<string, SpanTypeStyle> = {
  chain: { label: "Step", icon: Link2, color: "var(--sage-text)" },
  llm: { label: "LLM", icon: Brain, color: "var(--viz-1)" },
  tool: { label: "Tool", icon: Wrench, color: "var(--viz-4)" },
  retriever: { label: "Retriever", icon: Search, color: "var(--viz-3)" },
  embedding: { label: "Embedding", icon: Database, color: "var(--viz-7)" },
  prompt: { label: "Prompt", icon: FileText, color: "var(--muted-foreground)" },
  parser: { label: "Parser", icon: FileText, color: "var(--muted-foreground)" },
};

export function spanTypeStyle(type: SpanType): SpanTypeStyle {
  return SPAN_TYPES[type] ?? { label: type, icon: Bot, color: "var(--muted-foreground)" };
}

/** Human names for LangGraph/LangChain internals; everything else as-is. */
export function spanDisplayName(span: TraceSpan): string {
  const names: Record<string, string> = {
    "abyss.agent_turn": "Agent run",
    "abyss.thread_title": "Thread title",
    LangGraph: "Agent graph",
    model: "Model call",
    tools: "Tool execution",
    ChatOpenAI: "OpenAI chat",
    ChatAnthropic: "Anthropic chat",
    ChatGoogleGenerativeAI: "Gemini chat",
  };
  if (names[span.name]) return names[span.name];
  // Specialists and MCP tools are snake_case tool names: make them readable.
  if (span.run_type === "tool" && /^[a-z0-9]+(_[a-z0-9]+)+$/.test(span.name)) {
    const words = span.name.replace(/_/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  }
  return span.name;
}

/**
 * A trace's input or output as one readable line for a table: a title call's
 * JSON reply as its title, code and visual blocks left out ("Visual" when
 * that's all there was), Markdown marks and extra spaces removed.
 */
export function previewLine(text: string | null | undefined): string | null {
  if (!text?.trim()) return null;
  const trimmed = text.trim();
  if (trimmed.startsWith("{")) {
    const title = /"title"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(trimmed)?.[1];
    if (title) return title.replace(/\\"/g, '"');
  }
  const prose = trimmed
    .replace(/```[\s\S]*?(```|$)/g, " ") // code and visual blocks, finished or cut off
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ") // images
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1") // links: their text
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+/gm, "") // headings, quotes, list marks
    .replace(/(\*\*|__|`)/g, "") // bold, inline code
    .replace(/(^|\s)[*_](?=\S)|(?<=\S)[*_](?=\s|[.,;:!?]|$)/g, "$1") // italics, not snake_case
    .replace(/\s+/g, " ")
    .trim();
  if (prose) return prose;
  return /```/.test(trimmed) ? "Visual" : null;
}

/** A row of the Token usage "By model" breakdown; `others` lists the models folded into "Others". */
export interface ModelUsageRow extends TokenUsageModel {
  others?: string[];
}

const TALLY_KEYS = [
  "input_tokens", "uncached_input_tokens", "cache_read_tokens", "cache_write_tokens",
  "output_tokens", "reasoning_tokens", "total_tokens", "cost_usd", "calls",
] as const satisfies readonly (keyof TokenTally)[];

/** The `limit` models that used the most tokens, then every other model added up as
 * one "Others" row, so the rows still add up to the total. */
export function topModels(models: TokenUsageModel[], limit = 5): ModelUsageRow[] {
  const sorted = [...models].sort((a, b) => b.total_tokens - a.total_tokens || a.model.localeCompare(b.model));
  if (sorted.length <= limit) return sorted;
  const rest = sorted.slice(limit);
  const others: ModelUsageRow = { provider: null, model: "Others", others: rest.map((m) => m.model) } as ModelUsageRow;
  for (const key of TALLY_KEYS) others[key] = rest.reduce((sum, m) => sum + (m[key] ?? 0), 0);
  return [...sorted.slice(0, limit), others];
}

type Loose = Record<string, unknown>;

function messageId(message: unknown): unknown {
  if (!message || typeof message !== "object") return undefined;
  const m = message as Loose;
  if (typeof m.id === "string") return m.id;
  return (m.kwargs as Loose | undefined)?.id;
}

function isHuman(message: unknown): boolean {
  if (!message || typeof message !== "object") return false;
  const m = message as Loose;
  if (Array.isArray(m.id)) return m.id[m.id.length - 1] === "HumanMessage";
  return m.type === "human" || m.role === "user";
}

/** A turn's own output. The agent returns the whole conversation, so keep its
 * messages from this turn's question on (the input's last message; else the
 * output's last human message). `leftOut`: earlier messages not shown. */
export function turnOutput(inputs: unknown, outputs: unknown): { value: unknown; leftOut: number } {
  const asked = (inputs as Loose | null)?.messages;
  const said = (outputs as Loose | null)?.messages;
  if (!Array.isArray(asked) || !asked.length || !Array.isArray(said)) return { value: outputs, leftOut: 0 };
  const question = messageId(asked[asked.length - 1]);
  let start = question === undefined ? -1 : said.findIndex((m) => messageId(m) === question);
  if (start < 0) {
    for (let i = said.length - 1; i >= 0; i -= 1) {
      if (isHuman(said[i])) {
        start = i;
        break;
      }
    }
  }
  if (start <= 0) return { value: outputs, leftOut: 0 };
  return { value: { ...(outputs as Loose), messages: said.slice(start) }, leftOut: start };
}
