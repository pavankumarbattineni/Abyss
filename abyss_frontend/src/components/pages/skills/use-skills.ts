"use client";

import { useInfiniteQuery } from "@tanstack/react-query";

import { SKILLS_PAGE_SIZE, skillKeys } from "@/lib/skill-limits";
import { skillService } from "@/services";

/**
 * The user's skills, a page at a time (most recently updated first), shared
 * by the Skills page and Agent Studio's picker. `search` (already debounced)
 * filters by name or description on the server, so it covers skills not loaded
 * yet. `loadMore` fetches the next page; `total` counts every match.
 */
export function useSkills(search = "") {
  const query = useInfiniteQuery({
    queryKey: skillKeys.list(search),
    queryFn: ({ pageParam }) =>
      skillService.getSkills({ q: search || undefined, cursor: pageParam, limit: SKILLS_PAGE_SIZE }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const pages = query.data?.pages ?? [];
  return {
    skills: pages.flatMap((page) => page.items),
    total: pages[0]?.total ?? 0,
    isLoading: query.isLoading,
    isError: query.isError,
    hasMore: query.hasNextPage,
    isLoadingMore: query.isFetchingNextPage,
    loadMore: () => void query.fetchNextPage(),
  };
}
