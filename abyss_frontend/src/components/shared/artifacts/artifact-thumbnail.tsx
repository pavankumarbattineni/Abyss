"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText } from "lucide-react";

import { artifactKeys, artifactPreviewKind, artifactLanguage } from "@/lib/artifacts";
import { artifactService } from "@/services";
import type { ArtifactType } from "@/types";
import { CodePreview } from "../code-preview";

interface ArtifactThumbnailProps {
  id: string;
  type: ArtifactType;
  version: number;
  /** A document's opening lines, when the list already sent them. */
  excerpt?: string | null;
  /**
   * The version the stored picture shows, when the list sent it (null: none
   * stored). Left out (an answer's card), the picture is asked for.
   */
  thumbnailVersion?: number | null;
}

/** A document's opening as plain text: Markdown marks left out. */
const plain = (markdown: string) =>
  markdown
    .replace(/```[\s\S]*?(```|$)/g, " ")
    .replace(/[#>*_`|[\]-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 400);

/** The stored picture's cache entry: a data URL, or null when there's none of this version. */
const thumbnailKey = (id: string, version: number) => [...artifactKeys.version(id, version), "thumbnail"] as const;

/** Versions whose picture this tab already tried to store: one try each (an old version is refused). */
const tried = new Set<string>();

const blobToDataUrl = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });

const dataUrlToBlob = (url: string) => {
  const [head, body] = url.split(",", 2);
  const bytes = Uint8Array.from(atob(body), (c) => c.charCodeAt(0));
  return new Blob([bytes], { type: head.slice(5).split(";")[0] });
};

/**
 * What an artifact looks like, small. A page or component: its stored picture
 * when there is one of this version; otherwise it runs, scaled down from
 * desktop width (still, not interactive), and the picture it makes is stored
 * for next time. A document: its opening lines. Fills its box (the card's
 * frame). Loaded only once it scrolls into view.
 */
export function ArtifactThumbnail({ id, type, version, excerpt, thumbnailVersion }: ArtifactThumbnailProps) {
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
  const queryClient = useQueryClient();
  // The list says whether there's a picture of this version; an answer's card asks.
  const mayHavePicture = thumbnailVersion === undefined || thumbnailVersion === version;
  const picture = useQuery({
    queryKey: thumbnailKey(id, version),
    queryFn: async () => {
      const blob = await artifactService.getThumbnail(id, version);
      return blob ? blobToDataUrl(blob) : null;
    },
    enabled: visible && kind !== null && mayHavePicture,
    staleTime: Infinity,
    retry: false,
  });
  // A picture just stored by another card is in the cache even when the list said none.
  const stored = picture.data ?? null;
  const asking = kind !== null && mayHavePicture && (!visible || picture.isPending);
  const live = kind !== null && !stored && !asking;

  const needsContent = visible && (live || (kind === null && !excerpt));
  const { data } = useQuery({
    queryKey: artifactKeys.version(id, version),
    queryFn: () => artifactService.getVersion(id, version),
    enabled: needsContent,
    staleTime: Infinity,
  });

  const keep = (dataUrl: string) => {
    const key = `${id}:${version}`;
    if (tried.has(key)) return;
    tried.add(key);
    // Only the current version's picture is taken (409 otherwise): this card then stays live.
    artifactService
      .saveThumbnail(id, version, dataUrlToBlob(dataUrl))
      .then(() => queryClient.setQueryData(thumbnailKey(id, version), dataUrl))
      .catch(() => {});
  };

  return (
    <div ref={ref} className="relative size-full overflow-hidden">
      {stored ? (
        // eslint-disable-next-line @next/next/no-img-element -- a data URL from the API, not an optimisable asset
        <img src={stored} alt="" className="size-full object-cover object-top" draggable={false} />
      ) : kind && data && live ? (
        <CodePreview kind={kind} language={artifactLanguage(type)} code={data.content} variant="thumbnail" onCapture={keep} />
      ) : !kind && (excerpt ?? data?.content) ? (
        <div className="absolute inset-0 overflow-hidden px-3 pt-2.5 text-[10px] leading-snug text-muted-foreground">
          <FileText className="mb-1.5 size-3.5 text-foreground/60" aria-hidden="true" />
          {plain(excerpt ?? data?.content ?? "")}
        </div>
      ) : (
        <div className="size-full animate-pulse bg-muted/40" />
      )}
    </div>
  );
}
