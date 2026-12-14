"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowUp,
  CloudOff,
  ChevronDown,
  History,
  ChevronUp,
  Menu,
  CircleSlash,
  MessageCircle,
  MessageSquarePlus,
  Pencil,
  RotateCcw,
  Square,
  SquareSlash,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";

import { Button, Heading, Skeleton, Textarea, Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui";
import {
  backgroundActivity,
  buildReasoningTrace,
  EMPTY_REASONING_TRACE,
  settleAllLanes,
  toToolName,
  visibleSteps,
} from "@/lib/reasoning";
import { cn } from "@/lib/utils";
import { commandOf, type ChatCommandName } from "@/lib/chat-commands";
import { MOBILE_QUERY, useMediaQuery } from "@/hooks";
import type { Agent, Message, ReasoningTrace, StreamToolInterrupt, ToolApprovalPayload } from "@/types";
import { contentForCopy } from "@/lib/interactive";
import { agentService } from "@/services";
import { AttachMenu } from "./attach-menu";
import { MicHint } from "./mic-hint";
import { ModelPicker } from "./model-picker";
import { CopyButton } from "./copy-button";
import { FixRequestContext } from "./fix-request";
import { MarkdownContent } from "./markdown-content";
import { RelativeTime } from "./relative-time";
import { AnswerTimeline } from "./answer-timeline";
import { ChatGreeting } from "./chat-greeting";
import { LoadMore } from "./load-more";
import { RecentArtifacts } from "./artifacts";
import { COMPOSE_EVENT } from "./code-preview";
import { useFormatMenu } from "./format-menu";
import { readDraft, writeDraft } from "@/lib/drafts";
import { ToolApprovalPanel } from "./tool-approval-panel";

interface ChatPanelProps {
  agent?: Agent;
  isLoading: boolean;
  showHeader?: boolean;
  disabled?: boolean;
  messages?: Message[];
  isMessagesLoading?: boolean;
  /** Older messages exist: scrolling to the top loads them (onLoadEarlier). */
  hasEarlier?: boolean;
  isLoadingEarlier?: boolean;
  onLoadEarlier?: () => void;
  onNewThread?: () => void;
  /** Phones: opens the thread list (there's no side rail there). */
  onOpenThreads?: () => void;
  onSendMessage?: (message: string) => void;
  /** Runs a slash command (lib/chat-commands); without it the `/` menu offers only visual formats. */
  onCommand?: (name: ChatCommandName) => void;
  onCancelStream?: () => void;
  isSending?: boolean;
  isStreaming?: boolean;
  streamingContent?: string;
  reasoningTrace?: ReasoningTrace;
  pendingApprovals?: StreamToolInterrupt[];
  isResolvingApproval?: boolean;
  onResolveApproval?: (approvals: ToolApprovalPayload[]) => void;
  /** Keeps the unsent draft for this conversation across re-mounts (lib/drafts). */
  draftKey?: string;
}

// The reading column: 48rem, widening when the chat itself has room (the app
// sidebar or thread panel closed, or a large screen). Container queries on the
// panel, so it follows the space actually available, not the window.
const CHAT_COLUMN = "max-w-3xl @5xl:max-w-4xl @7xl:max-w-5xl";

// A conversation (its messages and the docked message box): the reading
// column 20% narrower -- 38.4 / 44.8 / 51.2rem instead of 48 / 56 / 64rem --
// still centred. Phones keep their full width (the cap only applies when the
// panel is wider than it). The centred box on a new thread keeps CHAT_COLUMN.
const CONVERSATION_COLUMN = "max-w-[38.4rem] @5xl:max-w-[44.8rem] @7xl:max-w-[51.2rem]";

// The docked message box: one line tall when empty, at most 40% of the screen
// (and 18rem) before its text scrolls inside it.
const DOCKED_INPUT = "min-h-6 max-h-[min(40dvh,18rem)]";

export function ChatPanel({
  agent,
  isLoading,
  showHeader = true,
  disabled = false,
  messages,
  isMessagesLoading = false,
  hasEarlier = false,
  isLoadingEarlier = false,
  onLoadEarlier,
  onNewThread,
  onOpenThreads,
  onSendMessage,
  onCommand,
  onCancelStream,
  isSending = false,
  isStreaming = false,
  streamingContent = "",
  reasoningTrace = EMPTY_REASONING_TRACE,
  pendingApprovals = [],
  isResolvingApproval = false,
  onResolveApproval,
  draftKey,
}: ChatPanelProps) {
  // The unsent draft: typing is always allowed -- also while an answer is on
  // its way (only sending waits for it) -- and kept per conversation, so a
  // new thread moving to its own URL doesn't lose what was typed meanwhile.
  const [draft, setDraft] = useState<string>(() => readDraft(draftKey));
  const [draftFor, setDraftFor] = useState(draftKey);
  if (draftFor !== draftKey) {
    setDraftFor(draftKey);
    setDraft(readDraft(draftKey));
  }
  useEffect(() => writeDraft(draftKey, draft), [draftKey, draft]);
  const [spacerHeight, setSpacerHeight] = useState<number>(0);
  const hasThread = messages !== undefined;
  // The newest saved answer: the only one whose previews/visuals offer "Ask the agent to fix it".
  const lastAnswerIndex = messages?.findLastIndex((m) => m.role === "assistant") ?? -1;
  const scrollRef = useRef<HTMLDivElement>(null);
  const messageRefs = useRef<Map<string, HTMLDivElement>>(new Map());
  const lastMessageIdRef = useRef<string | null>(null);
  const pendingScrollIdRef = useRef<string | null>(null);
  // The question pinned to the top while its answer is written, and what the spacer is measured against.
  const pinnedIdRef = useRef<string | null>(null);
  const columnRef = useRef<HTMLDivElement>(null);
  const spacerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isMessagesLoading && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [isMessagesLoading]);

  // Earlier messages go above what's on screen: keep it where it is (the page
  // grows upward by exactly their height) instead of jumping to them.
  const heightBeforeEarlier = useRef<number | null>(null);
  const loadEarlier = () => {
    if (!scrollRef.current || !onLoadEarlier) return;
    heightBeforeEarlier.current = scrollRef.current.scrollHeight;
    onLoadEarlier();
  };
  const firstMessageId = messages?.[0]?.id;
  useLayoutEffect(() => {
    const container = scrollRef.current;
    if (!container || heightBeforeEarlier.current === null) return;
    container.scrollTop += container.scrollHeight - heightBeforeEarlier.current;
    heightBeforeEarlier.current = null;
  }, [firstMessageId]);

  useEffect(() => {
    if (!messages || messages.length === 0) return;
    const lastMessage = messages[messages.length - 1];
    if (lastMessage.id === lastMessageIdRef.current) return;
    lastMessageIdRef.current = lastMessage.id;

    if (lastMessage.role === "user") {
      const container = scrollRef.current;
      const node = messageRefs.current.get(lastMessage.id);
      if (container && node) {
        const available = container.clientHeight - node.offsetHeight - 24;
        setSpacerHeight(Math.max(available, 0));
        pendingScrollIdRef.current = lastMessage.id;
        pinnedIdRef.current = lastMessage.id;
      }
    } else {
      setSpacerHeight(0);
      pinnedIdRef.current = null;
    }
  }, [messages]);

  // The spacer only ever fills the gap left below the pinned question: it
  // shrinks as the answer grows (the page's total height stays the same, so
  // nothing jumps), and it goes once the answer is done -- so the conversation
  // never scrolls past its end into blank space.
  const answering = isSending || isStreaming;
  const shownSpacerHeight = answering ? spacerHeight : 0;
  useEffect(() => {
    const column = columnRef.current;
    if (!column || !answering) return;
    const fit = () => {
      const container = scrollRef.current;
      const question = pinnedIdRef.current ? messageRefs.current.get(pinnedIdRef.current) : undefined;
      const spacer = spacerRef.current;
      if (!container || !question || !spacer) return;
      // From the question's top to the spacer's top: the question and its answer so far.
      const below = spacer.getBoundingClientRect().top - question.getBoundingClientRect().top;
      setSpacerHeight(Math.max(container.clientHeight - below - 24, 0));
    };
    const observer = new ResizeObserver(fit);
    observer.observe(column);
    return () => observer.disconnect();
  }, [answering]);

  useEffect(() => {
    const id = pendingScrollIdRef.current;
    if (!id) return;
    pendingScrollIdRef.current = null;

    const container = scrollRef.current;
    const node = messageRefs.current.get(id);
    if (!container || !node) return;

    const containerRect = container.getBoundingClientRect();
    const nodeRect = node.getBoundingClientRect();
    const offset = nodeRect.top - containerRect.top;
    container.scrollTo({ top: container.scrollTop + offset - 5, behavior: "smooth" });
  }, [shownSpacerHeight]);

  // "Ask the agent to fix it" in a live preview prefills the message box (not sent).
  useEffect(() => {
    const onCompose = (event: Event) => {
      const text = (event as CustomEvent<string>).detail;
      if (typeof text === "string" && text) setDraft(text);
    };
    window.addEventListener(COMPOSE_EVENT, onCompose);
    return () => window.removeEventListener(COMPOSE_EVENT, onCompose);
  }, []);

  const handleSend = () => {
    const trimmed = draft.trim();
    // A command never goes to the agent (also typed out with the menu closed).
    const command = onCommand ? commandOf(trimmed) : null;
    if (command) {
      setDraft("");
      onCommand?.(command);
      return;
    }
    if (!trimmed || isSending || isStreaming) return;
    onSendMessage?.(trimmed);
    setDraft("");
  };

  const formatMenu = useFormatMenu(draft, setDraft, onCommand);

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (formatMenu.onKeyDown(event)) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      handleSend();
    }
  };

  // The docked composer (under a conversation) is compact: one line when
  // empty, growing with what you type up to DOCKED_MAX, then scrolling inside.
  // Sized here as well as by CSS field-sizing, which Safari and Firefox lack.
  const dockedInputRef = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const input = dockedInputRef.current;
    if (!input) return;
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight}px`;
  }, [draft]);

  // compact: the composer docked under a conversation. The centred one on a
  // new thread keeps its larger size (deliberately unchanged).
  const renderComposer = (compact: boolean) => (
    <div
      className={cn(
        "relative w-full rounded-3xl border border-border-soft bg-surface-raised shadow-sm transition-colors focus-within:border-ring focus-within:ring-1 focus-within:ring-ring/50",
        compact ? "px-3 pt-2 pb-2" : "p-3",
        compact ? CONVERSATION_COLUMN : CHAT_COLUMN,
      )}
    >
      {formatMenu.menu}
      <Textarea
        ref={compact ? dockedInputRef : undefined}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        onKeyDown={handleKeyDown}
        placeholder={`Message ${agent?.name ?? "the agent"}...`}
        rows={compact ? 1 : undefined}
        className={cn(
          "field-sizing-content w-full resize-none overflow-y-auto border-0 bg-transparent p-1 shadow-none focus-visible:ring-0 dark:bg-transparent",
          compact ? DOCKED_INPUT : "max-h-40 min-h-9 sm:max-h-52 sm:min-h-16",
        )}
      />
      <div className={cn("flex items-center justify-between gap-2", compact ? "pt-1.5" : "pt-2.5 sm:pt-3.5")}>
        {/* The model applies to every agent and chat of the user. */}
        <div className="flex min-w-0 items-center gap-1.5">
          <AttachMenu />
          <ModelPicker />
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
        <MicHint />
        {isStreaming ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                className="rounded-full"
                aria-label="Stop generating"
                onClick={onCancelStream}
              >
                <Square className="size-3 fill-current" />
              </Button>
            </TooltipTrigger>
            <TooltipContent
              side="top"
              sideOffset={6}
              className="bg-primary text-primary-foreground"
              arrowClassName="fill-primary"
            >
              Stop
            </TooltipContent>
          </Tooltip>
        ) : (
          <Button
            type="button"
            size="icon-sm"
            className="rounded-full"
            disabled={!draft.trim() || isSending}
            aria-label="Send message"
            onClick={handleSend}
          >
            <ArrowUp className="size-4" />
          </Button>
        )}
        </div>
      </div>
    </div>
  );

  const showsEmptyState = !disabled && (!hasThread || (!isMessagesLoading && messages.length === 0 && !isStreaming));
  const { data: sampleQuestions = [] } = useQuery<string[]>({
    queryKey: ["agents", agent?.id, "sample-questions"],
    queryFn: () => agentService.getSampleQuestions(agent!.id),
    enabled: !!agent?.id && showsEmptyState,
    staleTime: Infinity,
  });

  // Recent artifacts aren't shown on phones: the composer comes first there.
  const isMobile = useMediaQuery(MOBILE_QUERY);
  // The composer in the middle; what's under it (recent artifacts, suggestions)
  // centred in the space below, as far from the composer as from the bottom.
  const emptyHero = (
    <div className="flex w-full flex-1 flex-col items-center">
      <div className="flex-1" />
      <div className="flex w-full flex-col items-center gap-4">
        <ChatGreeting agentId={agent?.id} agentName={agent?.name} />
        {renderComposer(false)}
      </div>
      <div className="flex w-full flex-1 flex-col items-center justify-center gap-4 py-6">
        {agent?.id && !isMobile && <RecentArtifacts agentId={agent.id} className={CHAT_COLUMN} />}
        {sampleQuestions.length > 0 && (
          <div className={cn("w-full text-left", CHAT_COLUMN)}>
            <p className="mb-2 text-xs font-medium text-muted-foreground">Try asking</p>
            <ul className="flex flex-col gap-1.5">
              {sampleQuestions.map((question) => (
                <li key={question}>
                  <button
                    type="button"
                    disabled={isSending || isStreaming}
                    onClick={() => onSendMessage?.(question)}
                    className="w-full rounded-lg border border-border bg-card px-3 py-2 text-left text-sm text-foreground transition-colors hover:border-primary hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-60"
                  >
                    {question}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );

  // Stream labels -> the names the user gave: the main agent streams as
  // "agent", each specialist as its tool name (see lib/reasoning toToolName).
  const agentNames: Record<string, string> = Object.fromEntries([
    ["agent", agent?.name ?? "Agent"],
    ...(agent?.sub_agents ?? []).map((sub) => [toToolName(sub.name), sub.name]),
  ]);

  return (
    <div className="@container flex min-w-0 flex-1 flex-col overflow-hidden">
      {showHeader && (
        <div className="flex items-center justify-end gap-2 px-4 py-2 sm:p-4">
          {onOpenThreads && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="mr-auto -ml-2 text-muted-foreground hover:text-foreground"
              onClick={onOpenThreads}
            >
              <Menu className="size-4" />
              Threads
            </Button>
          )}
          {hasThread && (
            <Button type="button" size="sm" onClick={onNewThread}>
              <MessageSquarePlus className="size-3.5" />
              New thread
            </Button>
          )}
          <Button type="button" variant="outline" size="sm" asChild>
            <Link href={`/agents/${agent?.id ?? ""}/builder`}>
              <Pencil className="size-3.5" />
              Edit
            </Link>
          </Button>
        </div>
      )}

      {isLoading ? (
        <div className="flex flex-1 flex-col items-center justify-center px-6 text-center">
          <Skeleton className="h-4 w-48" />
        </div>
      ) : disabled ? (
        <div className="flex flex-1 flex-col items-center justify-center px-6 text-center">
          <div className="flex flex-col items-center gap-3">
            <MessageCircle className="size-8 text-muted-foreground" />
            <div className="flex flex-col gap-1.5">
              <Heading as="h2" size="lg">
                Chat isn&apos;t available yet
              </Heading>
              <p className="max-w-xs text-sm text-muted-foreground">
                Create this agent to start testing prompts and see how it
                responds.
              </p>
            </div>
          </div>
        </div>
      ) : hasThread ? (
        isMessagesLoading ? (
          <div className="flex-1 overflow-y-auto px-6 py-6">
            <div className={cn("mx-auto flex w-full flex-col gap-6", CONVERSATION_COLUMN)}>
              <Skeleton className="h-16 w-2/3" />
              <Skeleton className="ml-auto h-10 w-1/2" />
              <Skeleton className="h-20 w-3/4" />
            </div>
          </div>
        ) : messages.length === 0 && !isStreaming ? (
          <div className="flex flex-1 flex-col items-center justify-center px-6 text-center">
            {emptyHero}
          </div>
        ) : (
          <>
            {/* relative: the containing block of every absolutely positioned
                element in the conversation (sr-only labels, badges...), so
                they're clipped and scroll with it -- otherwise one far down a
                long answer makes the page itself scrollable and the whole
                chat slides. overscroll-contain: reaching the top or end
                never hands the wheel on to the page. */}
            <div
              ref={scrollRef}
              className="relative flex-1 overflow-x-hidden overflow-y-auto overscroll-contain px-4 py-6 @lg:px-6"
            >
              <div ref={columnRef} className={cn("mx-auto flex w-full flex-col gap-4 sm:gap-6", CONVERSATION_COLUMN)}>
                {hasEarlier && <LoadMore onLoad={loadEarlier} active={!isLoadingEarlier} />}
                {isLoadingEarlier && (
                  <p className="text-center text-xs text-muted-foreground" role="status">
                    Loading earlier messages…
                  </p>
                )}
                {messages.map((message, index) => message.role === "summary" ? (
                  <ConversationSummary key={message.id} content={message.content} />
                ) : message.role === "command" ? (
                  <CommandLine key={message.id} content={message.content} />
                ) : message.role === "error" ? (
                  <FailureNotice
                    key={message.id}
                    content={message.content}
                    // Only the latest failure offers a retry, and only when nothing is running.
                    retryQuestion={
                      index === messages.length - 1 && !isSending && !isStreaming
                        ? [...messages.slice(0, index)].reverse().find((m) => m.role === "user")?.content
                        : undefined
                    }
                    onRetry={onSendMessage}
                  />
                ) : (
                  <div
                    key={message.id}
                    ref={(node) => {
                      if (node) {
                        messageRefs.current.set(message.id, node);
                      } else {
                        messageRefs.current.delete(message.id);
                      }
                    }}
                    className={cn(
                      "flex min-w-0 items-start gap-3",
                      message.role === "user" && "flex-row-reverse",
                    )}
                  >
                    <div
                      className={cn(
                        "group/message flex min-w-0 flex-col gap-1",
                        message.role === "user" ? "max-w-[85%] items-end sm:max-w-[75%]" : "w-full items-start",
                      )}
                    >
                    <div
                      className={cn(
                        "min-w-0 wrap-break-word",
                        // The question in a compact box (a rectangle, gently rounded -- not a pill);
                        // the answer directly on the page (no card), as in ChatGPT and Claude.
                        message.role === "user"
                          ? "max-w-full overflow-x-auto rounded-lg bg-message-user px-4 py-[9px] text-sm text-foreground"
                          : "w-full text-foreground",
                      )}
                    >
                      {message.role === "assistant" ? (
                        <>
                          {/* The answer as it happened: text and, where they were taken, its steps.
                              Only the latest answer offers "Ask the agent to fix it" (see fix-request.ts). */}
                          <FixRequestContext.Provider value={!isStreaming && index === lastAnswerIndex}>
                            <AnswerTimeline
                              content={message.content}
                              trace={
                                message.reasoning
                                  ? settleAllLanes(buildReasoningTrace(message.reasoning.steps), "succeeded")
                                  : // Just finished, before the saved copy (with its steps) is loaded.
                                    !isStreaming && index === messages.length - 1
                                    ? reasoningTrace
                                    : EMPTY_REASONING_TRACE
                              }
                              isStreaming={false}
                              agentNames={agentNames}
                            />
                          </FixRequestContext.Provider>
                          {message.is_partial && (
                            <div
                              className={cn(
                                "flex items-center gap-1.5 text-xs text-muted-foreground",
                                // The divider separates it from the answer text; alone it needs none.
                                message.content && "mt-3 border-t border-dashed border-border-soft pt-2",
                              )}
                            >
                              <CircleSlash className="size-3.5 shrink-0" />
                              <span className="italic">Agent was interrupted</span>
                            </div>
                          )}
                        </>
                      ) : (
                        <UserMessageText text={message.content} />
                      )}
                    </div>
                    <MessageMeta message={message} />
                    </div>
                  </div>
                ))}

                {isStreaming && (
                  <div className="flex min-w-0 items-start gap-3">
                    <div className="min-w-0 w-full text-foreground wrap-break-word">
                      {/* Built up live, in order: each step appears where the agent takes it, text continues below. */}
                      <AnswerTimeline
                        content={streamingContent}
                        trace={reasoningTrace}
                        isStreaming
                        agentNames={agentNames}
                      />
                      {pendingApprovals.length > 0 ? (
                        <ToolApprovalPanel
                          interrupts={pendingApprovals}
                          isSubmitting={isResolvingApproval}
                          onSubmit={(approvals) => onResolveApproval?.(approvals)}
                        />
                      ) : (
                        // Nothing shown yet (background steps aren't listed): the waiting dots.
                        !streamingContent &&
                        visibleSteps(reasoningTrace.timeline).length === 0 &&
                        !backgroundActivity(reasoningTrace.timeline) && (
                          <div className="flex items-center gap-1 py-1">
                            <span className="size-1.5 animate-bounce rounded-full bg-muted-foreground" />
                            <span className="size-1.5 animate-bounce rounded-full bg-muted-foreground delay-150" />
                            <span className="size-1.5 animate-bounce rounded-full bg-muted-foreground delay-300" />
                          </div>
                        )
                      )}
                    </div>
                  </div>
                )}

                <div ref={spacerRef} aria-hidden style={{ height: shownSpacerHeight }} />
              </div>
            </div>

            <div className="flex justify-center border-t border-border-soft p-3 sm:p-4">
              {renderComposer(true)}
            </div>
          </>
        )
      ) : (
        <div className="flex flex-1 flex-col items-center justify-center px-6 text-center">
          {emptyHero}
        </div>
      )}
    </div>
  );
}

/**
 * Where earlier messages were condensed into a summary for the agent (like Claude Code's
 * "compacted" marker). Collapsed to a divider; opens to show the summary itself. The earlier
 * messages stay on screen -- only what the agent remembers of them changed.
 */
/**
 * A run that failed (the model provider was busy or unreachable, a key was
 * rejected...): a calm notice in the conversation instead of a missing answer,
 * with "Try again" resending the question.
 */
function FailureNotice({
  content,
  retryQuestion,
  onRetry,
}: {
  content: string;
  retryQuestion?: string;
  onRetry?: (message: string) => void;
}) {
  return (
    <div role="status" className="flex min-w-0 items-start gap-3">
      <span className="grid size-8 shrink-0 place-items-center rounded-full bg-warning-soft text-warning max-sm:hidden" aria-hidden="true">
        <CloudOff className="size-4" />
      </span>
      <div className="min-w-0 flex-1 rounded-2xl border border-warning/30 bg-warning-soft/40 px-4 py-3">
        <MarkdownContent content={content} className="text-[15px]" />
        {retryQuestion && onRetry && (
          <Button variant="outline" size="sm" className="mt-3 gap-1.5 rounded-full" onClick={() => onRetry(retryQuestion)}>
            <RotateCcw className="size-3.5" />
            Try again
          </Button>
        )}
      </div>
    </div>
  );
}

/**
 * A command run in this thread, e.g. /clear: everything before it was cleared,
 * so it's the first line of the conversation that's left.
 */
function CommandLine({ content }: { content: string }) {
  return (
    <div className="flex items-center gap-3 text-xs text-muted-foreground" role="note">
      <span className="h-px flex-1 bg-border-soft" aria-hidden="true" />
      <span className="flex shrink-0 items-center gap-1.5 rounded-full border border-border-soft bg-surface-raised px-3 py-1 font-mono font-medium">
        <SquareSlash className="size-3.5" aria-hidden="true" />
        {content}
      </span>
      <span className="h-px flex-1 bg-border-soft" aria-hidden="true" />
    </div>
  );
}

function ConversationSummary({ content }: { content: string }) {
  const [open, setOpen] = useState<boolean>(false);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-3 text-xs text-muted-foreground">
        <span className="h-px flex-1 bg-border-soft" aria-hidden="true" />
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          className="flex shrink-0 items-center gap-1.5 rounded-full border border-border-soft bg-surface-raised px-3 py-1 font-medium hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          <History className="size-3.5" aria-hidden="true" />
          Earlier conversation summarized
          {open ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
        </button>
        <span className="h-px flex-1 bg-border-soft" aria-hidden="true" />
      </div>
      {open && (
        <div className="rounded-2xl border border-border-soft bg-muted/30 px-4 py-3">
          <div className="mb-2 flex items-start justify-between gap-3">
            <p className="text-xs text-muted-foreground">
              Your earlier messages stay here; the agent now remembers them through this summary.
            </p>
            <CopyButton label="Copy summary" text={content} />
          </div>
          <MarkdownContent content={content} />
        </div>
      )}
    </div>
  );
}

// Past this many characters a message you sent is shown folded to a few lines, so one long
// paste doesn't push the conversation out of view. Display only -- nothing is cut.
const USER_MESSAGE_FOLD_AT = 400;

function UserMessageText({ text }: { text: string }) {
  const [expanded, setExpanded] = useState<boolean>(false);
  const long = text.length > USER_MESSAGE_FOLD_AT;
  return (
    <div>
      <p className={cn("whitespace-pre-wrap wrap-break-word", long && !expanded && "line-clamp-4")}>{text}</p>
      {long && (
        <button
          type="button"
          onClick={() => setExpanded((value) => !value)}
          aria-expanded={expanded}
          className="mt-1.5 flex items-center gap-1 rounded text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          {expanded ? "Show less" : "Show more"}
          {expanded ? <ChevronUp className="size-3" /> : <ChevronDown className="size-3" />}
        </button>
      )}
    </div>
  );
}

/** Time and copy under a message: time then copy for the
 * user's messages (revealed on hover/focus, always shown on touch screens),
 * copy then time for the agent's. Copying an answer turns interactive views
 * into readable text instead of raw JSON. */
function MessageMeta({ message }: { message: Message }) {
  const isUser = message.role === "user";
  if (!message.content) {
    return (
      <div className="px-1 text-xs text-muted-foreground">
        <RelativeTime value={message.created_at} />
      </div>
    );
  }
  return (
    <div
      className={cn(
        "flex items-center gap-1 text-xs text-muted-foreground",
        isUser ? "px-1" : "-ml-1.5",
        isUser &&
          "opacity-0 transition-opacity group-hover/message:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100",
      )}
    >
      {isUser && <RelativeTime value={message.created_at} />}
      <CopyButton
        label={isUser ? "Copy message" : "Copy response"}
        text={isUser ? message.content : contentForCopy(message.content)}
      />
      {!isUser && <RelativeTime value={message.created_at} />}
    </div>
  );
}
