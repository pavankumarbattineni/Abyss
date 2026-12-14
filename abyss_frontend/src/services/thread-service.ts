import { api, idempotent } from "@/lib/axios";
import type {
  ActiveStreamResponse,
  CursorPage,
  Message,
  SendMessageRequest,
  SendMessageResponse,
  Thread,
  ThreadCreateRequest,
  ThreadCreateResponse,
  ThreadUpdateRequest,
} from "@/types";

class ThreadService {
  /** One page of the agent's threads, most recently used first (`cursor`: the previous page's next_cursor). */
  async getThreads(agentId: string, cursor?: string): Promise<CursorPage<Thread>> {
    const { data } = await api.get<CursorPage<Thread>>(`/agents/${agentId}/threads`, { params: { cursor } });
    return data;
  }

  /** A new thread -- with its first message, the thread, message and run in one request. */
  async createThread(payload: ThreadCreateRequest): Promise<ThreadCreateResponse> {
    const { data } = await api.post<ThreadCreateResponse>("/threads", payload, idempotent());
    return data;
  }

  async getThread(id: string): Promise<Thread> {
    const { data } = await api.get<Thread>(`/threads/${id}`);
    return data;
  }

  async updateThread(id: string, payload: ThreadUpdateRequest): Promise<Thread> {
    const { data } = await api.patch<Thread>(`/threads/${id}`, payload);
    return data;
  }

  /** Deletes the thread; with `clear` (the chat's /clear) keeps it and clears only its conversation. */
  async deleteThread(id: string, options?: { clear?: boolean }): Promise<void> {
    await api.delete(`/threads/${id}`, { params: options?.clear ? { clear: true } : undefined });
  }

  async sendMessage(
    threadId: string,
    payload: SendMessageRequest,
  ): Promise<SendMessageResponse> {
    const { data } = await api.post<SendMessageResponse>(
      `/threads/${threadId}/messages`,
      payload,
    );
    return data;
  }

  /** The thread's answer in progress, if any -- it runs on while no page shows it. */
  async getActiveStream(threadId: string): Promise<ActiveStreamResponse> {
    const { data } = await api.get<ActiveStreamResponse>(`/threads/${threadId}/active-stream`);
    return data;
  }

  /** The newest page of a thread's messages, or the page before `before` (a page's next_cursor); oldest first. */
  async getMessages(threadId: string, before?: string): Promise<CursorPage<Message>> {
    const { data } = await api.get<CursorPage<Message>>(`/threads/${threadId}/messages`, { params: { before } });
    return data;
  }
}

export const threadService = new ThreadService();
