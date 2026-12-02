"use client";

import { useState, type ReactElement } from "react";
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
import { useThreadList } from "@/hooks";
import { threadLabel } from "@/lib/threads";
import { cn } from "@/lib/utils";

interface ChatThreadPopoverProps {
  agentId: string;
  activeThreadId?: string;
  onSelectThread: (threadId: string) => void;
  /** Starts a new conversation in the test chat. */
  onNewThread: () => void;
}

/**
 * The test chat's header: the open conversation, a New chat button, and the
 * agent's threads to switch to -- a scrolling list that loads older threads
 * as it reaches its end.
 */
export function ChatThreadPopover({ agentId, activeThreadId, onSelectThread, onNewThread }: ChatThreadPopoverProps) {
  const { threads, isLoading, hasMore, isLoadingMore, loadMore } = useThreadList(agentId);
  const activeThread = threads.find((thread) => thread.id === activeThreadId);
  const [open, setOpen] = useState(false);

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
            className="w-64 gap-0.5 p-1"
            // Keep focus on the trigger, so the first thread's tooltip doesn't pop up on open.
            onOpenAutoFocus={(event) => event.preventDefault()}
          >
            {isLoading ? (
              <div className="flex flex-col gap-1.5 p-2">
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-3/4" />
              </div>
            ) : threads.length > 0 ? (
              <div className="flex max-h-80 flex-col gap-0.5 overflow-y-auto overscroll-contain" aria-label="Threads">
                {threads.map((thread) => (
                  <ThreadTooltip key={thread.id} thread={thread}>
                    <button
                      type="button"
                      onClick={() => {
                        onSelectThread(thread.id);
                        setOpen(false);
                      }}
                      className={cn(
                        "flex w-full shrink-0 items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted",
                        thread.id === activeThreadId ? "bg-accent font-medium text-foreground" : "text-foreground",
                      )}
                    >
                      <MessageSquare className="size-3.5 shrink-0 text-muted-foreground" />
                      <span className="truncate">{threadLabel(thread)}</span>
                    </button>
                  </ThreadTooltip>
                ))}
                {hasMore && <LoadMore onLoad={loadMore} active={!isLoadingMore} />}
                {isLoadingMore && <Skeleton className="mx-2 my-1 h-4 shrink-0" />}
              </div>
            ) : (
              <p className="px-2 py-1.5 text-sm text-muted-foreground">No threads yet</p>
            )}
          </PopoverContent>
        </Popover>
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
