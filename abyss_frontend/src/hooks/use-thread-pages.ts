"use client";

import { useMemo } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";

import { messagesKey, messagesOf } from "@/lib/chat-messages";
import { threadsKey } from "@/lib/threads";
import { threadService } from "@/services";
import type { CursorPage } from "@/types";
import { retryUnlessThreadGone } from "./use-thread-gone";

const nextCursor = (page: CursorPage<unknown>) => page.next_cursor ?? undefined;

/**
 * An agent's threads, most recently used first, a page at a time: `loadMore`
 * fetches the next (older) page. Shared by every thread list (the chat's
 * sidebar, the builder's test-chat picker).
 */
export function useThreadList(agentId: string | undefined) {
  const query = useInfiniteQuery({
    queryKey: threadsKey(agentId ?? ""),
    queryFn: ({ pageParam }) => threadService.getThreads(agentId as string, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    enabled: !!agentId,
  });
  // A thread used while older pages were loading can be on two pages: listed once.
  const threads = useMemo(() => {
    const seen = new Set<string>();
    return (query.data?.pages ?? []).flatMap((page) => page.items).filter((t) => !seen.has(t.id) && !!seen.add(t.id));
  }, [query.data]);
  return {
    threads,
    isLoading: query.isLoading,
    hasMore: query.hasNextPage,
    isLoadingMore: query.isFetchingNextPage,
    loadMore: () => void query.fetchNextPage(),
  };
}

/**
 * A thread's messages, oldest first: the newest page on open, and
 * `loadEarlier` adds the page before it. A refetch (e.g. after an answer is
 * saved) re-reads every loaded page from the newest, so nothing is skipped.
 */
export function useThreadMessages(threadId: string | undefined) {
  const query = useInfiniteQuery({
    queryKey: messagesKey(threadId),
    queryFn: ({ pageParam }) => threadService.getMessages(threadId as string, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: nextCursor,
    enabled: !!threadId,
    retry: retryUnlessThreadGone,
  });
  const messages = useMemo(() => messagesOf(query.data), [query.data]);
  return {
    messages,
    isLoading: query.isLoading,
    error: query.error,
    hasEarlier: query.hasNextPage,
    isLoadingEarlier: query.isFetchingNextPage,
    loadEarlier: () => void query.fetchNextPage(),
  };
}
