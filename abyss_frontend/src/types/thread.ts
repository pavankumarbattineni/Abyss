import type { ReasoningLog } from "./stream";

export interface Thread {
  id: string;
  user_id: string;
  agent_id: string;
  /** Null until generated alongside the first answer (lib/threads threadLabel). */
  title: string | null;
  created_at: string;
  /** Last use (a new message); thread lists are ordered by it. */
  updated_at: string;
}

export interface ThreadCreateRequest {
  agent_id: string;
}

export interface ThreadCreateResponse {
  thread_id: string;
}

export interface ThreadUpdateRequest {
  title: string;
}

// "summary": earlier conversation condensed for the agent (shown collapsible).
// "error": a friendly notice saved when a run failed (e.g. the model provider was down).
export type MessageRole = "user" | "assistant" | "summary" | "error";

/** Tokens and cost of one part of producing an answer. Cache reads/writes are
 *  part of input_tokens; reasoning tokens are part of output_tokens. */
export interface UsagePart {
  input_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  cost_usd: number | null;
}

/** Where an answer's work went: the agent itself, its specialists, and
 *  background calls (thread title, conversation summary, visual repair). */
export type UsagePartName = "main" | "specialists" | "background";

export interface MessageUsage extends UsagePart {
  parts: Partial<Record<UsagePartName, UsagePart>>;
}

export interface Message {
  id: string;
  thread_id: string;
  role: MessageRole;
  content: string;
  is_partial: boolean;
  reasoning: ReasoningLog | null;
  /** Assistant messages: what producing the answer used (absent for older answers). */
  usage?: MessageUsage | null;
  created_at: string;
}

export interface SendMessageRequest {
  message: string;
}

export type SendMessageStatus = "PENDING";

export interface SendMessageResponse {
  message_id: string;
  stream_id: string;
  status: SendMessageStatus;
}
