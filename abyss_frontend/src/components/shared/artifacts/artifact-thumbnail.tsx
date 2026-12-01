"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { FileText } from "lucide-react";

import { artifactKeys, artifactPreviewKind, artifactLanguage } from "@/lib/artifacts";
import { cn } from "@/lib/utils";
import { artifactService } from "@/services";
import type { ArtifactType } from "@/types";
import { CodePreview } from "../code-preview";

interface ArtifactThumbnailProps {
  id: string;
  type: ArtifactType;
  version: number;
  /** A document's opening lines, when the list already sent them. */
  excerpt?: string | null;
  className?: string;
}

/** A document's opening as plain text: Markdown marks left out. */
const plain = (markdown: string) =>
  markdown
    .replace(/```[\s\S]*?(```|$)/g, " ")
    .replace(/[#>*_`|[\]-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 400);

/**
 * What an artifact looks like, small: a page or component running, scaled
 * down from desktop width (still, not interactive); a document's opening
 * lines. Loaded only once it scrolls into view.
 */
export function ArtifactThumbnail({ id, type, version, excerpt, className }: ArtifactThumbnailProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const node = ref.current;
    if (!node || visible) return;
    const observer = new IntersectionObserver(([entry]) => entry.isIntersecting && setVisible(true), { rootMargin: "200px" });
    observer.observe(node);
    return () => observer.disconnect();
  }, [visible]);

  const kind = artifactPreviewKind(type);
  const needsContent = visible && (kind !== null || !excerpt);
  const { data } = useQuery({
    queryKey: artifactKeys.version(id, version),
    queryFn: () => artifactService.getVersion(id, version),
    enabled: needsContent,
    staleTime: Infinity,
  });

  return (
    <div ref={ref} className={cn("relative overflow-hidden bg-muted/40", className)}>
      {kind && data ? (
        <CodePreview kind={kind} language={artifactLanguage(type)} code={data.content} variant="thumbnail" />
      ) : !kind && (excerpt ?? data?.content) ? (
        <div className="absolute inset-x-3 top-3 bottom-0 overflow-hidden rounded-t-md border border-b-0 border-border-soft bg-card px-3 pt-2.5 text-[10px] leading-snug text-muted-foreground">
          <FileText className="mb-1.5 size-3.5 text-foreground/60" aria-hidden="true" />
          {plain(excerpt ?? data?.content ?? "")}
        </div>
      ) : (
        <div className="size-full animate-pulse" />
      )}
    </div>
  );
}
