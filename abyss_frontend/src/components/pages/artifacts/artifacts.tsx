"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { parseAsString, parseAsStringLiteral, useQueryStates } from "nuqs";

import { ArtifactCard } from "@/components/shared/artifacts";
import { LoadMore } from "@/components/shared/load-more";
import { PageHeader } from "@/components/shared/page-header";
import { SearchInput } from "@/components/shared/search-input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui";
import { useDebounce } from "@/hooks";
import { ARTIFACT_TYPE_LABELS, artifactKeys } from "@/lib/artifacts";
import { agentService, artifactService } from "@/services";
import type { Agent, ArtifactType } from "@/types";

const TYPES = Object.keys(ARTIFACT_TYPE_LABELS) as ArtifactType[];
const ALL = "all";
// Four rows of three: the first page fills a screen (3 x 3) with a row below it,
// and the next page loads as the end of the list scrolls into view.
const PAGE_SIZE = 12;
const GRID = "grid grid-cols-1 gap-4.5 sm:grid-cols-2 lg:grid-cols-3";

/**
 * Every artifact the user's agents wrote, most recently changed first; filter
 * by agent (a new thread's "View all" opens it filtered: ?agent=<id>), type
 * and title. A card opens the artifact full screen.
 */
export function ArtifactsPage() {
  const [filters, setFilters] = useQueryStates({
    agent: parseAsString,
    type: parseAsStringLiteral(TYPES),
    q: parseAsString.withDefault(""),
  });
  const query = useDebounce(filters.q, 300);
  const listQuery = { agent_id: filters.agent ?? undefined, type: filters.type ?? undefined, q: query || undefined };

  const { data: agents = [] } = useQuery<Agent[]>({ queryKey: ["agents"], queryFn: () => agentService.getAgents() });
  const { data, isLoading, isError, hasNextPage, fetchNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: artifactKeys.list({ ...listQuery, limit: PAGE_SIZE }),
    queryFn: ({ pageParam }) => artifactService.getArtifacts({ ...listQuery, limit: PAGE_SIZE, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const artifacts = data?.pages.flatMap((page) => page.items) ?? [];
  const filtered = !!(filters.agent || filters.type || query);

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-4 py-4 sm:px-8 sm:py-6 lg:px-14">
      <PageHeader
        title="Artifacts"
        description="Pages, components and documents your agents wrote. Open one to see its versions, download it or continue the conversation."
      />

      <div className="flex flex-wrap items-center gap-2">
        <SearchInput
          value={filters.q}
          onChange={(q) => setFilters({ q: q || null })}
          label="Search artifacts"
          className="w-full sm:w-64"
        />
        <Select value={filters.agent ?? ALL} onValueChange={(agent) => setFilters({ agent: agent === ALL ? null : agent })}>
          <SelectTrigger className="w-full sm:w-52" aria-label="Agent">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All agents</SelectItem>
            {agents.map((agent) => (
              <SelectItem key={agent.id} value={agent.id}>
                {agent.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={filters.type ?? ALL}
          onValueChange={(type) => setFilters({ type: type === ALL ? null : (type as ArtifactType) })}
        >
          <SelectTrigger className="w-full sm:w-44" aria-label="Type">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ALL}>All types</SelectItem>
            {TYPES.map((type) => (
              <SelectItem key={type} value={type}>
                {ARTIFACT_TYPE_LABELS[type]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {isLoading ? (
        <div className={GRID}>
          {Array.from({ length: 9 }).map((_, index) => (
            <div key={index} className="aspect-[16/12] animate-pulse rounded-xl border border-border bg-muted/30 lg:aspect-[16/10]" />
          ))}
        </div>
      ) : isError ? (
        <p className="py-16 text-center text-sm text-destructive" role="alert">
          Your artifacts didn&apos;t load. Reload the page to try again.
        </p>
      ) : artifacts.length === 0 ? (
        <div className="flex flex-col items-center rounded-xl border border-dashed border-border px-6 py-16 text-center">
          <h2 className="text-lg font-semibold text-foreground">{filtered ? "No artifacts match" : "No artifacts yet"}</h2>
          <p className="mt-2 max-w-sm text-sm text-muted-foreground">
            {filtered
              ? "Try another agent, type or title."
              : "Ask an agent to build a page or app, or to write a document. It appears here, ready to refine."}
          </p>
        </div>
      ) : (
        <>
          <ul className={GRID}>
            {artifacts.map((artifact) => (
              <li key={artifact.id} className="flex">
                <ArtifactCard
                  id={artifact.id}
                  title={artifact.title}
                  type={artifact.type}
                  version={artifact.current_version}
                  excerpt={artifact.excerpt}
                  thumbnailVersion={artifact.thumbnail_version ?? null}
                  updatedAt={artifact.updated_at}
                  detail={`${artifact.agent_name} · ${ARTIFACT_TYPE_LABELS[artifact.type]}`}
                  layout="tile"
                  compact
                />
              </li>
            ))}
          </ul>
          <LoadMore onLoad={() => void fetchNextPage()} active={!!hasNextPage && !isFetchingNextPage} />
          {isFetchingNextPage && (
            <p className="text-center text-xs text-muted-foreground" role="status">
              Loading more artifacts…
            </p>
          )}
        </>
      )}
    </div>
  );
}
