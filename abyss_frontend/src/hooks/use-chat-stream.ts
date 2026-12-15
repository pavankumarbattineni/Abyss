"use client";

import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { isAxiosError } from "axios";
import { useQueryState } from "nuqs";
import { toast } from "sonner";

import { artifactKeys } from "@/lib/artifacts";
import { messagesKey, messagesOf, seedMessages, type MessagePages } from "@/lib/chat-messages";
import { writeDraft } from "@/lib/drafts";
import { forgetThread, isThreadGone, listNewThread, newThread, setThreadTitle } from "@/lib/threads";
import { artifactService, streamService, threadService } from "@/services";
import type {
  Message,
  ReasoningTrace,
  StreamEvent,
  StreamToolInterrupt,
  ToolApprovalPayload,
} from "@/types";
import { useReasoningTrace } from "./use-reasoning-trace";

interface UseChatStreamOptions {
  agentId: string;
  threadId?: string;
  /** A new chat opened for an artifact whose thread was deleted: it moves to the thread the first message creates. */
  artifactId?: string | null;
  onThreadCreated?: (threadId: string) => void;
  /**
   * Called as soon as a new thread's first message is accepted, instead of streaming it here.
   * The caller moves to the thread's own URL (with ?streamId=), whose page resumes the stream
   * the same way a refresh does -- so a refresh mid-answer works from the very first message.
   * Without it, the first answer streams in place and onThreadCreated fires when it's done.
   */
  onThreadStarted?: (threadId: string, streamId: string) => void;
  /** Called when the open thread turns out to be deleted; the caller moves to a new chat. */
  onThreadGone?: () => void;
}

interface UseChatStreamResult {
  pendingMessages: Message[];
  forgetPendingMessages: () => void;
  isSending: boolean;
  isStreaming: boolean;
  streamingContent: string;
  reasoningTrace: ReasoningTrace;
  pendingApprovals: StreamToolInterrupt[];
  isResolvingApproval: boolean;
  sendMessage: (text: string) => Promise<void>;
  cancelStream: () => void;
  resolveApprovals: (approvals: ToolApprovalPayload[]) => Promise<void>;
}

const STREAM_ID_PARAM = "streamId";

/**
 * The new thread of an artifact whose own was deleted, created now that its
 * first message is sent; the artifact moves to it, so the agent knows it there.
 * A retried send gets the same thread. Null when the artifact was deleted
 * meanwhile: the message then starts an ordinary new chat.
 */
async function threadForArtifact(artifactId: string): Promise<string | null> {
  try {
    return await artifactService.openInChat(artifactId);
  } catch (error) {
    if (isAxiosError(error) && error.response?.status === 404) return null;
    throw error;
  }
}

export function useChatStream({
  agentId,
  threadId,
  artifactId,
  onThreadCreated,
  onThreadStarted,
  onThreadGone,
}: UseChatStreamOptions): UseChatStreamResult {
  const queryClient = useQueryClient();
  const reasoning = useReasoningTrace();

  // The stream_id lives in the URL's query string (via nuqs) rather than any client storage —
  // the URL is exactly what a refresh re-requests, so there's nothing to lose. Read the current
  // value through a ref inside the resume effect below rather than as a dependency, so setting
  // it ourselves on send/done/cancel doesn't retrigger that effect mid-stream.
  const [streamIdParam, setStreamIdParam] = useQueryState(STREAM_ID_PARAM);
  const streamIdParamRef = useRef(streamIdParam);
  // Streams this view has already stopped (DELETE sent once each).
  const stoppedStreamsRef = useRef<Set<string>>(new Set());

  const [pendingMessages, setPendingMessages] = useState<Message[]>([]);
  const [isSending, setIsSending] = useState<boolean>(false);
  // Opening a thread with a stream to resume (a refresh, or the hand-off from a new chat):
  // show the answer as in progress straight away; resumeStream settles it from the status.
  const [isStreaming, setIsStreaming] = useState<boolean>(() => Boolean(threadId && streamIdParam));
  const [streamingContent, setStreamingContent] = useState<string>("");
  const [pendingApprovals, setPendingApprovals] = useState<StreamToolInterrupt[]>([]);
  const [isResolvingApproval, setIsResolvingApproval] = useState<boolean>(false);
  const streamControllerRef = useRef<AbortController | null>(null);
  const streamIdRef = useRef<string | null>(null);
  const accumulatedRef = useRef<string>("");
  const activeThreadIdRef = useRef<string | undefined>(threadId);
  const isNewThreadRef = useRef<boolean>(false);
  // The last SSE event id actually processed for the current stream, sent back as
  // Last-Event-ID on reconnect so the backend can resume after it instead of replaying the
  // whole history. Also used to drop any already-processed event a replay sends anyway,
  // since re-dispatching a historical tool_start/tool_end into the reasoning trace would
  // duplicate it there even though the ids themselves are otherwise harmless to see twice.
  const lastEventIdRef = useRef<string | null>(null);
  const sendInFlightRef = useRef<boolean>(false);

  const [conversationThreadId, setConversationThreadId] = useState<string | undefined>(threadId);
  if (threadId !== conversationThreadId) {
    setConversationThreadId(threadId);
    setPendingMessages([]);
    setIsSending(false);
    setIsStreaming(false);
    setStreamingContent("");
    setPendingApprovals([]);
  }

  const createStreamHandler = (resolvedThreadId: string, isNewThread: boolean) =>
    (event: StreamEvent) => {
      // A reconnect can replay events already processed before the disconnect (no
      // Last-Event-ID support on the backend yet) — ids are monotonically increasing per
      // stream, so drop anything at or below the last one actually handled.
      if (event.id) {
        const eventId = Number(event.id);
        const lastId = lastEventIdRef.current !== null ? Number(lastEventIdRef.current) : -1;
        if (!Number.isNaN(eventId) && eventId <= lastId) return;
        lastEventIdRef.current = event.id;
      }

      reasoning.dispatch(event);
      // An artifact written or changed: lists and its viewer show the new version.
      if (event.type === "tool_end" && event.data.artifact) {
        void queryClient.invalidateQueries({ queryKey: artifactKeys.all });
      }

      if (event.type === "token") {
        accumulatedRef.current += event.data.content;
        setStreamingContent(accumulatedRef.current);
      } else if (event.type === "answer_rewind") {
        // The backend continues an answer cut off at the model's output limit
        // from the start of its last line: drop that line, it comes again whole.
        const { text } = event.data;
        if (text && accumulatedRef.current.endsWith(text)) {
          accumulatedRef.current = accumulatedRef.current.slice(0, accumulatedRef.current.length - text.length);
          setStreamingContent(accumulatedRef.current);
        }
      } else if (event.type === "answer_replace") {
        // A broken visual block was rewritten after the answer ended: swap it in.
        const { old, new: fixed } = event.data;
        if (old && accumulatedRef.current.includes(old)) {
          accumulatedRef.current = accumulatedRef.current.replace(old, () => fixed);
          setStreamingContent(accumulatedRef.current);
        }
      } else if (event.type === "summary") {
        // Show it just before the question that triggered it -- unless it's already listed
        // (a reconnect replays events, and after a reload it comes from the saved messages).
        const saved = messagesOf(queryClient.getQueryData<MessagePages>(messagesKey(resolvedThreadId))) ?? [];
        const summary: Message = {
          id: event.data.message_id,
          thread_id: resolvedThreadId,
          role: "summary",
          content: event.data.content,
          is_partial: false,
          reasoning: null,
          created_at: event.data.created_at,
        };
        setPendingMessages((prev) => {
          if (prev.some((m) => m.id === summary.id) || saved.some((m) => m.id === summary.id)) return prev;
          const lastUser = prev.map((m) => m.role).lastIndexOf("user");
          return lastUser === -1 ? [summary, ...prev] : [...prev.slice(0, lastUser), summary, ...prev.slice(lastUser)];
        });
      } else if (event.type === "notice") {
        toast.info(event.data.text);
      } else if (event.type === "thread_title") {
        // The title arrives while the answer is still streaming and replaces "New thread"
        // in place. If the list was fetched again meanwhile without the thread, refetch
        // (the title is already saved).
        if (!setThreadTitle(queryClient, agentId, resolvedThreadId, event.data.title)) {
          void queryClient.invalidateQueries({ queryKey: ["threads", agentId] });
        }
      } else if (event.type === "done") {
        const assistantMessage: Message = {
          id: event.data.message_id,
          thread_id: resolvedThreadId,
          role: "assistant",
          content: accumulatedRef.current,
          is_partial: false,
          reasoning: null,
          created_at: new Date().toISOString(),
        };

        setPendingMessages((prev) => {
          const next = [...prev, assistantMessage];
          if (isNewThread) seedMessages(queryClient, resolvedThreadId, next);
          return next;
        });
        streamIdRef.current = null;
        setStreamingContent("");
        setIsStreaming(false);

        if (isNewThread) {
          // Navigating to the new thread's own URL already leaves the query string behind, so
          // don't also call setStreamIdParam here — clearing it on the current (about-to-be-
          // abandoned) URL and navigating away both touch the router in the same tick, and can
          // race with each other.
          queryClient.invalidateQueries({ queryKey: ["threads", agentId] });
          onThreadCreated?.(resolvedThreadId);
        } else {
          setStreamIdParam(null);
        }
        // "done" comes once the answer is saved: the saved copy (with its steps and
        // artifact cards) replaces the local one, so it keeps them once it's no longer last.
        void queryClient.invalidateQueries({ queryKey: messagesKey(resolvedThreadId) });
      } else if (event.type === "error") {
        // The run failed (e.g. the model provider was unreachable): keep any partial
        // answer and show the backend's friendly notice in the conversation itself --
        // it's saved, so it's still there after a reload. A user's own cancel isn't a failure.
        if (event.data.code !== "cancelled") {
          const partial = accumulatedRef.current;
          const now = new Date().toISOString();
          const additions: Message[] = [];
          if (partial) {
            additions.push({
              id: `local-assistant-${crypto.randomUUID()}`,
              thread_id: resolvedThreadId,
              role: "assistant",
              content: partial,
              is_partial: true,
              reasoning: null,
              created_at: now,
            });
          }
          additions.push({
            id: event.data.message_id ?? `local-error-${crypto.randomUUID()}`,
            thread_id: resolvedThreadId,
            role: "error",
            content: event.data.message || "**Something went wrong.** Please try again; your question is saved.",
            is_partial: false,
            reasoning: null,
            created_at: now,
          });
          setPendingMessages((prev) => [...prev, ...additions]);
        }
        streamIdRef.current = null;
        setIsStreaming(false);
        setStreamingContent("");
        setStreamIdParam(null);
        // A stopped or failed first answer still gets its title (generated alongside it).
        void queryClient.invalidateQueries({ queryKey: ["threads", agentId] });
      } else if (event.type === "tool_approval_required") {
        // The event only signals that the backend has paused — an SSE reconnect can replay
        // history, so the event's own payload isn't trustworthy as "this is pending right now."
        // getStreamStatus is the idempotent source of truth for what's actually still pending.
        const targetStreamId = streamIdRef.current;
        if (!targetStreamId) return;

        streamService
          .getStreamStatus(targetStreamId)
          .then((status) => {
            if (status.status === "AWAITING_APPROVAL") {
              setPendingApprovals(status.pending_approval?.interrupts ?? []);
            }
          })
          .catch(() => {
            toast.error("Failed to load the pending tool approval. Please refresh.");
          });
      }
    };

  const createStreamHandlerRef = useRef(createStreamHandler);
  
  const reasoningRef = useRef(reasoning);
  useEffect(() => {
    createStreamHandlerRef.current = createStreamHandler;
    reasoningRef.current = reasoning;
    streamIdParamRef.current = streamIdParam;
  });

  // The single place that turns a stream_id into UI state: RUNNING hydrates partial content/
  // reasoning and opens the live connection; AWAITING_APPROVAL renders the pending approval
  // straight from the status response; anything else means there's nothing left to resume.
  // Used both for the on-mount resume (persisted stream_id from the URL) and for reconnecting
  // after a tool-approval decision is submitted.
  const resumeStream = async (
    targetStreamId: string,
    resolvedThreadId: string,
    isNewThread: boolean,
    isCancelled: () => boolean = () => false,
  ) => {
    try {
      const status = await streamService.getStreamStatus(targetStreamId);
      if (isCancelled()) return;

      if (status.status === "AWAITING_APPROVAL") {
        streamIdRef.current = targetStreamId;
        activeThreadIdRef.current = resolvedThreadId;
        setStreamIdParam(targetStreamId);
        setStreamingContent("");
        setIsStreaming(true);
        setPendingApprovals(status.pending_approval?.interrupts ?? []);
        return;
      }

      if (status.status !== "RUNNING" && status.status !== "PENDING") {
        // Finished while we weren't connected: the answer is saved, so show it from the server
        // (messages fetched before it finished would otherwise stay without it).
        setStreamIdParam(null);
        setIsStreaming(false);
        queryClient.invalidateQueries({ queryKey: messagesKey(resolvedThreadId) });
        return;
      }

      streamIdRef.current = targetStreamId;
      accumulatedRef.current = status.partial_content ?? "";
      // The status is a snapshot: partial_content and reasoning already hold every event up
      // to index total_chunks - 1 (the backend saves them together). Resume the live stream
      // right after it. Without this, a resume after a refresh (or the new-chat hand-off, or
      // an approval after a refresh) had no Last-Event-ID, so the backend replayed the whole
      // buffer from the first token and the answer's opening -- and its reasoning steps --
      // were appended a second time to what the snapshot had already shown.
      lastEventIdRef.current = status.total_chunks > 0 ? String(status.total_chunks - 1) : null;
      activeThreadIdRef.current = resolvedThreadId;
      setStreamIdParam(targetStreamId);
      setStreamingContent(accumulatedRef.current);
      setIsStreaming(true);
      setPendingApprovals([]);
      if (status.reasoning) reasoningRef.current.hydrate(status.reasoning.steps);

      // Never keep two live connections: both would feed the same answer.
      streamControllerRef.current?.abort();
      streamControllerRef.current = streamService.openStream(
        targetStreamId,
        createStreamHandlerRef.current(resolvedThreadId, isNewThread),
        lastEventIdRef.current ?? undefined,
      );
    } catch {
      if (!isCancelled()) {
        setStreamIdParam(null);
        setIsStreaming(false);
      }
    }
  };

  useEffect(() => {
    streamIdRef.current = null;
    accumulatedRef.current = "";
    lastEventIdRef.current = null;
    reasoningRef.current.reset();

    let cancelled = false;
    const persistedStreamId = streamIdParamRef.current;
    if (threadId && persistedStreamId) {
      resumeStream(persistedStreamId, threadId, false, () => cancelled);
    } else if (threadId) {
      // Opened from the thread list or any other link (no ?streamId): an answer
      // started earlier keeps running on the server while no page shows it, so
      // ask the thread for one and pick it up where it is -- text, steps and all.
      threadService
        .getActiveStream(threadId)
        .then((active) => {
          // Not if a message sent meanwhile already opened its own stream.
          if (!cancelled && active.stream_id && !streamIdRef.current) {
            resumeStream(active.stream_id, threadId, false, () => cancelled);
          }
        })
        .catch(() => {
          // Nothing to pick up (or the thread is gone, which the page itself handles).
        });
    }

    return () => {
      cancelled = true;
      streamControllerRef.current?.abort();
      streamControllerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [threadId]);

  const sendMessage = async (text: string) => {
    // Sample questions, retry and "fix it" can call this too: one send at a time.
    if (sendInFlightRef.current) return;
    sendInFlightRef.current = true;
    const isNewThread = !threadId;
    isNewThreadRef.current = isNewThread;
    setPendingApprovals([]);

    const userMessage: Message = {
      id: `local-user-${crypto.randomUUID()}`,
      thread_id: threadId ?? "",
      role: "user",
      content: text,
      is_partial: false,
      reasoning: null,
      created_at: new Date().toISOString(),
    };
    setPendingMessages((prev) => [...prev, userMessage]);
    setIsSending(true);

    try {
      // The message's own id: sent again (a retry after a dropped connection), it
      // returns this send's run instead of starting a second one.
      const clientId = crypto.randomUUID();
      let resolvedThreadId = threadId;
      let started;
      if (!resolvedThreadId) {
        const artifactThreadId = artifactId ? await threadForArtifact(artifactId) : null;
        if (artifactThreadId) {
          resolvedThreadId = artifactThreadId;
          started = await threadService.sendMessage(artifactThreadId, { message: text, client_id: clientId });
        } else {
          // A new chat in one request: the thread, this message and its run are saved
          // together, so a failed send never leaves an empty thread behind.
          const created = await threadService.createThread({ agent_id: agentId, message: text, client_id: clientId });
          resolvedThreadId = created.thread_id;
          started = created.stream!;
        }
        // Listed at once as a new thread; its title streams in (thread_title) a moment later.
        listNewThread(queryClient, newThread(resolvedThreadId, agentId));
        if (artifactId) {
          // It lives in the new thread now.
          void queryClient.invalidateQueries({ queryKey: artifactKeys.detail(artifactId) });
          void queryClient.invalidateQueries({ queryKey: ["artifacts", "list"] });
        }
      } else {
        started = await threadService.sendMessage(resolvedThreadId, { message: text, client_id: clientId });
      }
      activeThreadIdRef.current = resolvedThreadId;
      const { stream_id, message_id } = started;
      // From here on the question carries its saved id, so a refetch of the saved messages
      // that already includes it doesn't show it twice (see mergeMessages).
      const savedUserMessage: Message = { ...userMessage, id: message_id, thread_id: resolvedThreadId };
      setPendingMessages((prev) => prev.map((m) => (m.id === userMessage.id ? savedUserMessage : m)));
      // Lists are ordered by last use: this thread and agent now move to the top.
      void queryClient.invalidateQueries({ queryKey: ["threads", agentId] });
      void queryClient.invalidateQueries({ queryKey: ["agents"], exact: true });

      if (isNewThread && onThreadStarted) {
        // Hand the stream to the thread's own page. Seed its messages with this one so it shows
        // instantly (the page refetches the saved copy), and list the thread in the sidebar now.
        seedMessages(queryClient, resolvedThreadId, [savedUserMessage]);
        queryClient.invalidateQueries({ queryKey: ["threads", agentId] });
        onThreadStarted(resolvedThreadId, stream_id);
        return;
      }

      streamIdRef.current = stream_id;
      accumulatedRef.current = "";
      lastEventIdRef.current = null;
      reasoning.reset();
      setIsSending(false);
      setIsStreaming(true);
      setStreamingContent("");
      setStreamIdParam(stream_id);

      streamControllerRef.current?.abort();
      streamControllerRef.current = streamService.openStream(
        stream_id,
        createStreamHandler(resolvedThreadId, isNewThread),
      );
    } catch (error) {
      setIsSending(false);
      if (threadId && isThreadGone(error)) {
        // The chat was deleted (here or elsewhere) while open: nothing is lost -- the
        // question goes to a new chat's input, and the chat leaves the lists.
        setPendingMessages((prev) => prev.filter((m) => m.id !== userMessage.id));
        writeDraft(`${agentId}:new`, text);
        forgetThread(queryClient, agentId, threadId);
        toast.info("This chat was deleted. Your question is ready in a new chat.");
        onThreadGone?.();
      } else {
        toast.error("Failed to send message. Please try again.");
      }
    } finally {
      sendInFlightRef.current = false;
    }
  };

  const cancelStream = () => {
    // The live stream's id; after a reload or a hand-off it may only be in the URL.
    const streamId = streamIdRef.current ?? streamIdParamRef.current;
    // One Stop per stream: a second call before the URL updates sends nothing.
    if (!streamId || stoppedStreamsRef.current.has(streamId)) return;
    stoppedStreamsRef.current.add(streamId);

    streamControllerRef.current?.abort();
    streamControllerRef.current = null;
    streamIdRef.current = null;

    const resolvedThreadId = activeThreadIdRef.current;
    const content = accumulatedRef.current;

    setStreamIdParam(null);
    setPendingApprovals([]);

    if (resolvedThreadId) {
      setPendingMessages((prev) => [
        ...prev,
        {
          id: `local-assistant-${crypto.randomUUID()}`,
          thread_id: resolvedThreadId,
          role: "assistant",
          content,
          is_partial: true,
          reasoning: null,
          created_at: new Date().toISOString(),
        },
      ]);
    }
    setStreamingContent("");
    setIsStreaming(false);

    // DELETE /streams/{id} stops the generation and returns once the reply so
    // far is saved (is_partial): reload the thread so the saved copy -- with its
    // reasoning -- replaces the local one and stays after a refresh.
    streamService
      .cancelStream(streamId)
      .then(() => {
        if (resolvedThreadId) void queryClient.invalidateQueries({ queryKey: messagesKey(resolvedThreadId) });
      })
      .catch(() => {
        toast.error("Failed to stop the response cleanly, but generation has been halted locally.");
      });
  };

  const resolveApprovals = async (approvals: ToolApprovalPayload[]) => {
    const streamId = streamIdRef.current;
    const resolvedThreadId = activeThreadIdRef.current;
    if (!streamId || !resolvedThreadId) return;

    setPendingApprovals([]);
    setIsResolvingApproval(true);

    // The connection that delivered `tool_approval_required` ends once the backend pauses for
    // human input — submitting a decision doesn't resume it, it starts a fresh one, same as the
    // persisted-stream resume path above.
    streamControllerRef.current?.abort();
    streamControllerRef.current = null;

    try {
      const result = await streamService.submitToolApprovals(streamId, approvals);
      // The response's own stream_id is the one to reconnect to — it may differ from the
      // stream_id that raised the interrupt. resumeStream then decides, from status, whether
      // that stream is now RUNNING or needs yet another approval (multi-step tool calls).
      await resumeStream(result.stream_id, resolvedThreadId, isNewThreadRef.current);
    } catch {
      toast.error("Failed to submit tool approval. Please try again.");
    } finally {
      setIsResolvingApproval(false);
    }
  };

  return {
    pendingMessages,
    /** The thread was cleared (/clear): what this page added is gone with the rest. */
    forgetPendingMessages: () => setPendingMessages([]),
    isSending,
    isStreaming,
    streamingContent,
    reasoningTrace: reasoning.trace,
    pendingApprovals,
    isResolvingApproval,
    sendMessage,
    cancelStream,
    resolveApprovals,
  };
}
