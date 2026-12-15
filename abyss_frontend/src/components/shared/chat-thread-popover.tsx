"use client";

import { useState, type ReactElement, type ReactNode } from "react";
import { ChevronDown, MessageSquare, SquarePen } from "lucide-react";

import { LoadMore } from "@/components/shared/load-more";
import { ThreadTooltip } from "@/components/shared/thread-tooltip";
import {
  Button,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Skeleton,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui";
import { useStableOrder, useThreadList } from "@/hooks";
import { threadLabel } from "@/lib/threads";
import { cn } from "@/lib/utils";
import type { Thread } from "@/types";

interface ChatThreadPopoverProps {
  agentId: string;
  activeThreadId?: string;
  onSelectThread: (threadId: string) => void;
  /** Starts a new conversation in this chat. */
  onNewThread: () => void;
  /** A thread's own actions (rename, delete), at the end of its row. */
  renderThreadActions?: (thread: Thread) => ReactNode;
  /** After the thread controls, e.g. the agent's Edit button. */
  actions?: ReactNode;
}

/**
 * The header of a chat beside something else (the builder's test chat, a chat
 * with an artifact open): the open conversation, a New chat button, and the
 * agent's threads to switch to in a dropdown, so they take no width of their
 * own -- a scrolling list that loads older threads as it reaches its end.
 */
export function ChatThreadPopover({
  agentId,
  activeThreadId,
  onSelectThread,
  onNewThread,
  renderThreadActions,
  actions,
}: ChatThreadPopoverProps) {
  const { threads, isLoading, hasMore, isLoadingMore, loadMore } = useThreadList(agentId);
  const activeThread = threads.find((thread) => thread.id === activeThreadId);
  // Recent-first, but never re-sorted under the pointer (see useStableOrder).
  const { items: listedThreads, bind: holdThreadOrder } = useStableOrder(threads, (thread) => thread.id);
  const [open, setOpen] = useState<boolean>(false);

  return (
    <div className="flex items-center justify-between gap-2 border-b border-border-soft px-3 py-2">
      {activeThread ? (
        <ThreadTooltip thread={activeThread} side="bottom">
          <span tabIndex={0} className="truncate rounded-sm text-sm font-medium text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
            {threadLabel(activeThread)}
          </span>
        </ThreadTooltip>
      ) : (
        <span className="truncate text-sm font-medium text-foreground">
          {activeThreadId ? threadLabel(null) : "New conversation"}
        </span>
      )}
      <div className="flex shrink-0 items-center gap-0.5">
        <Hint label="New chat">
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="New chat"
            disabled={!activeThreadId}
            onClick={onNewThread}
            className="text-muted-foreground hover:text-foreground"
          >
            <SquarePen className="size-3.5" />
          </Button>
        </Hint>
        <Popover open={open} onOpenChange={setOpen}>
          <Hint label="Switch thread">
            <PopoverTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Switch thread"
                className="text-muted-foreground hover:text-foreground"
              >
                <ChevronDown className="size-3.5" />
              </Button>
            </PopoverTrigger>
          </Hint>
          <PopoverContent
            align="end"
            className="w-80 gap-0.5 p-1"
            // Keep focus on the trigger, so the first thread's tooltip doesn't pop up on open.
            onOpenAutoFocus={(event) => event.preventDefault()}
          >
            {isLoading ? (
              <div className="flex flex-col gap-1.5 p-2">
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-3/4" />
              </div>
            ) : listedThreads.length > 0 ? (
              <div
                className="flex max-h-80 flex-col gap-0.5 overflow-y-auto overscroll-contain"
                role="group"
                aria-label="Threads"
                {...holdThreadOrder}
              >
                {listedThreads.map((thread) => (
                  <div
                    key={thread.id}
                    className={cn(
                      "group flex shrink-0 items-center rounded-md text-sm text-foreground hover:bg-muted",
                      thread.id === activeThreadId && "bg-accent font-medium",
                    )}
                  >
                    <ThreadTooltip thread={thread}>
                      <button
                        type="button"
                        aria-current={thread.id === activeThreadId || undefined}
                        onClick={() => {
                          if (thread.id !== activeThreadId) onSelectThread(thread.id);
                          setOpen(false);
                        }}
                        className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-1.5 text-left"
                      >
                        <MessageSquare className="size-3.5 shrink-0 text-muted-foreground" />
                        <span className="truncate">{threadLabel(thread)}</span>
                      </button>
                    </ThreadTooltip>
                    {/* As in the thread sidebar: on hover, keyboard focus, while its menu is open, and on touch screens. */}
                    {renderThreadActions && (
                      <div className="shrink-0 pr-0.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100 has-[[data-state=open]]:opacity-100 [@media(hover:none)]:opacity-100">
                        {renderThreadActions(thread)}
                      </div>
                    )}
                  </div>
                ))}
                {hasMore && <LoadMore onLoad={loadMore} active={!isLoadingMore} />}
                {isLoadingMore && <Skeleton className="mx-2 my-1 h-4 shrink-0" />}
              </div>
            ) : (
              <p className="px-2 py-1.5 text-sm text-muted-foreground">No threads yet</p>
            )}
          </PopoverContent>
        </Popover>
        {actions}
      </div>
    </div>
  );
}

/** Names an icon-only control on hover and keyboard focus. */
function Hint({ label, children }: { label: string; children: ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="bottom">{label}</TooltipContent>
    </Tooltip>
  );
}
