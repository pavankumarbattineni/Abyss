"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { artifactKeys } from "@/lib/artifacts";
import { cn } from "@/lib/utils";
import { artifactService } from "@/services";
import { ArtifactCard } from "./artifact-card";

const SHOWN = 3;

/**
 * A new thread's latest artifacts of this agent (as in Claude's new chat):
 * up to three cards and View all, which opens the Artifacts page filtered to
 * the agent. Nothing at all while the agent has none.
 */
export function RecentArtifacts({ agentId, className }: { agentId: string; className?: string }) {
  const query = { agent_id: agentId, limit: SHOWN };
  const { data } = useQuery({
    queryKey: artifactKeys.list(query),
    queryFn: () => artifactService.getArtifacts(query),
  });
  const items = data?.items ?? [];
  if (items.length === 0) return null;

  return (
    <section className={cn("w-full text-left", className)} aria-labelledby={`recent-artifacts-${agentId}`}>
      <div className="mb-2 flex items-baseline justify-between">
        <h2 id={`recent-artifacts-${agentId}`} className="text-xs font-medium text-muted-foreground">
          Recent artifacts
        </h2>
        <Link
          href={`/artifacts?agent=${encodeURIComponent(agentId)}`}
          className="rounded text-xs text-muted-foreground hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          View all
        </Link>
      </div>
      <ul className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {items.map((artifact) => (
          <li key={artifact.id} className="flex">
            <ArtifactCard
              id={artifact.id}
              title={artifact.title}
              type={artifact.type}
              version={artifact.current_version}
              excerpt={artifact.excerpt}
              thumbnailVersion={artifact.thumbnail_version ?? null}
              updatedAt={artifact.updated_at}
              layout="tile"
            />
          </li>
        ))}
      </ul>
    </section>
  );
}
