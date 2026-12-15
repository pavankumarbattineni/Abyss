"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Pencil } from "lucide-react";

import { ChatPanel } from "@/components/shared/chat-panel";
import { ChatThreadPopover } from "@/components/shared/chat-thread-popover";
import { Button } from "@/components/ui";
import { handOverDraft } from "@/lib/drafts";
import {
  COMPACT_QUERY,
  useChatCommands,
  useChatStream,
  useMediaQuery,
  useResizablePanel,
  useThreadGone,
  useThreadMessages,
} from "@/hooks";
import { useArtifactBesideChat, useArtifactToAttach } from "@/lib/artifacts";
import { mergeMessages } from "@/lib/chat-messages";
import { cn } from "@/lib/utils";
import { agentService } from "@/services";
import type { Agent } from "@/types";
import { ThreadActions } from "./thread-actions";
import { ThreadSidebar } from "./thread-sidebar";

interface AgentChatPageProps {
  agentId: string;
  threadId?: string;
}

export const AgentChatPage = ({ agentId, threadId }: AgentChatPageProps) => {
  const router = useRouter();
  // With an artifact open beside the chat, the threads are a dropdown in the
  // chat's header (as in the builder's test chat) instead of a panel: the chat
  // and the artifact share the width. The artifact stays open between threads.
  const { beside: artifactBeside, withArtifact } = useArtifactBesideChat();
  const artifactToAttach = useArtifactToAttach();
  const openNewChat = () => router.push(withArtifact(`/agents/${agentId}`));
  const { data: agent, isLoading } = useQuery<Agent>({
    queryKey: ["agent", agentId],
    queryFn: () => agentService.getAgent(agentId),
  });
  const {
    messages,
    isLoading: isMessagesLoading,
    error: messagesError,
    hasEarlier,
    isLoadingEarlier,
    loadEarlier,
  } = useThreadMessages(threadId);
  // A deleted thread (another tab, a stale link): to a new chat instead of a dead page.
  useThreadGone(agentId, threadId, messagesError, () => router.replace(withArtifact(`/agents/${agentId}`)));
  const [collapsed, setCollapsed] = useState<boolean>(false);
  // Phones and tablets: the thread list starts closed and opens over the
  // chat, so it never squeezes the chat next to the main sidebar.
  const isMobile = useMediaQuery(COMPACT_QUERY);
  // Remembers which thread the list was opened on, so moving to another
  // thread closes it without an effect.
  const threadKey = threadId ?? "new";
  const [threadsOpenOn, setThreadsOpenOn] = useState<string | null>(null);
  const mobileThreadsOpen = threadsOpenOn === threadKey;
  const setMobileThreadsOpen = (open: boolean) =>
    setThreadsOpenOn(open ? threadKey : null);
  const threadsCollapsed = isMobile ? !mobileThreadsOpen : collapsed;
  const { width, isDragging, handlePointerDown } = useResizablePanel({
    initialWidth: 380,
    minWidth: 220,
    maxWidth: 420,
  });

  const {
    pendingMessages,
    forgetPendingMessages,
    isSending,
    isStreaming,
    streamingContent,
    reasoningTrace,
    pendingApprovals,
    isResolvingApproval,
    sendMessage,
    cancelStream,
    resolveApprovals,
  } = useChatStream({
    agentId,
    threadId,
    artifactId: artifactToAttach,
    // The first message moves straight to the thread's URL, which resumes the stream there, so
    // refreshing mid-answer works from the first message on (see useChatStream).
    onThreadStarted: (newThreadId, streamId) => {
      // Whatever is typed in the box meanwhile goes along to the thread's page.
      handOverDraft(`${agentId}:new`, `${agentId}:${newThreadId}`);
      router.replace(withArtifact(`/agents/${agentId}/threads/${newThreadId}?streamId=${encodeURIComponent(streamId)}`));
    },
    // The open thread was deleted: the question waits in a new chat's input.
    onThreadGone: () => router.replace(withArtifact(`/agents/${agentId}`)),
  });

  const { runCommand, commandDialog } = useChatCommands({
    threadId,
    isBusy: isSending || isStreaming || pendingApprovals.length > 0,
    onCleared: forgetPendingMessages,
  });

  const hasActiveConversation =
    !!threadId || pendingMessages.length > 0 || isSending || isStreaming;
  const displayMessages = useMemo(
    () =>
      hasActiveConversation
        ? mergeMessages(messages, pendingMessages)
        : undefined,
    [hasActiveConversation, messages, pendingMessages],
  );

  return (
    // overflow-hidden: the chat scrolls inside its own panes; nothing here may
    // make the page (the dashboard's <main>) scrollable around them.
    <div className="relative flex h-full overflow-hidden">
      {isMobile && mobileThreadsOpen && (
        <div
          className="absolute inset-0 z-20 bg-foreground/20"
          aria-hidden="true"
          onClick={() => setMobileThreadsOpen(false)}
        />
      )}
      {/* On phones the closed thread list takes no room: it opens from the
          chat header's Threads button instead of a side rail. */}
      {!artifactBeside && !(isMobile && threadsCollapsed) && (
        <ThreadSidebar
          agent={agent}
          agentId={agentId}
          isLoading={isLoading}
          width={isMobile ? 300 : width}
          collapsed={threadsCollapsed}
          onCollapsedChange={
            isMobile
              ? (value) => setMobileThreadsOpen(!value)
              : setCollapsed
          }
          isResizing={isDragging}
          className={
            isMobile && mobileThreadsOpen
              ? "absolute inset-y-0 left-0 z-30 max-w-[85vw] border-r border-border bg-background shadow-xl"
              : undefined
          }
        />
      )}

      {!artifactBeside && !threadsCollapsed && !isMobile && (
        <div
          role="separator"
          aria-orientation="vertical"
          onPointerDown={handlePointerDown}
          className="group relative shrink-0 cursor-col-resize px-1.5"
        >
          <div
            className={cn(
              "h-full w-px bg-border transition-colors group-hover:bg-ring",
              isDragging && "bg-ring",
            )}
          />
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        {artifactBeside && (
          <ChatThreadPopover
            agentId={agentId}
            activeThreadId={threadId}
            onSelectThread={(id) => router.push(withArtifact(`/agents/${agentId}/threads/${id}`))}
            onNewThread={openNewChat}
            renderThreadActions={(thread) => (
              <ThreadActions thread={thread} agentId={agentId} isActive={thread.id === threadId} />
            )}
            actions={
              <Button type="button" variant="outline" size="sm" className="ml-1.5" asChild>
                <Link href={`/agents/${agentId}/builder`}>
                  <Pencil className="size-3.5" />
                  Edit
                </Link>
              </Button>
            }
          />
        )}
        <ChatPanel
          agent={agent}
          isLoading={isLoading}
          showHeader={!artifactBeside}
          messages={displayMessages}
          isMessagesLoading={isMessagesLoading}
          hasEarlier={hasEarlier}
          isLoadingEarlier={isLoadingEarlier}
          onLoadEarlier={loadEarlier}
          onNewThread={openNewChat}
          onOpenThreads={isMobile ? () => setMobileThreadsOpen(true) : undefined}
          onSendMessage={sendMessage}
          onCommand={runCommand}
          onCancelStream={cancelStream}
          isSending={isSending}
          isStreaming={isStreaming}
          streamingContent={streamingContent}
          reasoningTrace={reasoningTrace}
          pendingApprovals={pendingApprovals}
          isResolvingApproval={isResolvingApproval}
          onResolveApproval={resolveApprovals}
          draftKey={`${agentId}:${threadKey}`}
        />
      </div>
      {commandDialog}
    </div>
  );
};
