import type { TraceMessage } from "@/types";

/**
 * LangChain messages as Tracing shows them. Runs carry messages in several
 * shapes -- plain dicts ({type: "human"}), serialised constructors
 * ({lc, id: [..., "HumanMessage"], kwargs}) and already-normalised ones
 * ({role: "user"}) -- so everything that reads one goes through here.
 */

type Loose = Record<string, unknown>;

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

/** A message's own fields: a serialised message keeps them in `kwargs`. */
function fieldsOf(raw: Loose): Loose {
  return raw.kwargs && typeof raw.kwargs === "object" ? (raw.kwargs as Loose) : raw;
}

/** Who wrote a message; null when the value isn't a message. */
export function messageRole(raw: unknown): TraceMessage["role"] | null {
  if (!raw || typeof raw !== "object") return null;
  const outer = raw as Loose;
  const data = fieldsOf(outer);
  const kind = Array.isArray(outer.id) ? String(outer.id[outer.id.length - 1]) : String(data.type ?? data.role ?? "");
  return ROLE_OF[kind] ?? null;
}

function messageId(raw: unknown): string | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const id = fieldsOf(raw as Loose).id;
  return typeof id === "string" ? id : undefined;
}

/** A message's content as text: a string, or the text parts of a list of parts. */
export function contentText(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part) => (typeof part === "string" ? part : typeof (part as { text?: unknown })?.text === "string" ? (part as { text: string }).text : ""))
    .filter(Boolean)
    .join("\n\n");
}

/** Messages -- a list, or `{messages}` and nothing else -- as TraceMessages; null when the value isn't that. */
export function toMessages(value: unknown): TraceMessage[] | null {
  const list = Array.isArray(value) ? value : (value as { messages?: unknown } | null)?.messages;
  if (!Array.isArray(list) || list.length === 0) return null;
  if (!Array.isArray(value) && Object.keys(value as object).length > 1) return null; // other fields too: show them all
  const items: unknown[] = list.length === 1 && Array.isArray(list[0]) ? list[0] : list;
  const messages: TraceMessage[] = [];
  for (const item of items) {
    const role = messageRole(item);
    if (!role) return null;
    const data = fieldsOf(item as Loose);
    if (!("content" in data)) return null;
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

/** A turn's own output. The agent returns the whole conversation, so keep its
 * messages from this turn's question on (the input's last message; else the
 * output's last human message). `leftOut`: earlier messages not shown.
 * New traces are stored this way already (services/trace_sync.py turn_output). */
export function turnOutput(inputs: unknown, outputs: unknown): { value: unknown; leftOut: number } {
  const asked = (inputs as Loose | null)?.messages;
  const said = (outputs as Loose | null)?.messages;
  if (!Array.isArray(asked) || !asked.length || !Array.isArray(said)) return { value: outputs, leftOut: 0 };
  const question = messageId(asked[asked.length - 1]);
  let start = question === undefined ? -1 : said.findIndex((m) => messageId(m) === question);
  if (start < 0) {
    for (let i = said.length - 1; i >= 0; i -= 1) {
      if (messageRole(said[i]) === "user") {
        start = i;
        break;
      }
    }
  }
  if (start <= 0) return { value: outputs, leftOut: 0 };
  return { value: { ...(outputs as Loose), messages: said.slice(start) }, leftOut: start };
}
