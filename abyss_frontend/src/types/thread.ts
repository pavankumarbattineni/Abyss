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

/** One page of a cursor-paginated list: pass next_cursor back for the next (older) page; null at the end. */
export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
}

export interface ThreadCreateRequest {
  agent_id: string;
  /** A new chat's first message: thread, message and run are saved together. */
  message?: string;
  client_id?: string;
}

export interface ThreadCreateResponse {
  thread_id: string;
  /** The first message's run, when one was sent with the thread. */
  stream?: SendMessageResponse | null;
}

export interface ThreadUpdateRequest {
  title: string;
}

// "summary": earlier conversation condensed for the agent (shown collapsible).
// "error": a friendly notice saved when a run failed (e.g. the model provider was down).
// "command": a slash command run in the thread, e.g. "/clear" (lib/chat-commands).
export type MessageRole = "user" | "assistant" | "summary" | "error" | "command";

export interface Message {
  id: string;
  thread_id: string;
  role: MessageRole;
  content: string;
  is_partial: boolean;
  reasoning: ReasoningLog | null;
  created_at: string;
}

export interface SendMessageRequest {
  message: string;
  /** Sent again (a retry), the same id returns the first send's run instead of a new one. */
  client_id?: string;
}

export type SendMessageStatus = "PENDING";

export interface SendMessageResponse {
  message_id: string;
  stream_id: string;
  status: SendMessageStatus;
}
