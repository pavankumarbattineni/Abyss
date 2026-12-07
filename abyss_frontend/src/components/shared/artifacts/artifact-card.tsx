"use client";

import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";

import { ARTIFACT_TYPE_LABELS, useArtifactViewer } from "@/lib/artifacts";
import { cn } from "@/lib/utils";
import type { ArtifactType } from "@/types";
import { RelativeTime } from "../relative-time";
import { ArtifactThumbnail } from "./artifact-thumbnail";

interface ArtifactCardProps {
  id: string;
  title: string;
  type: ArtifactType;
  version: number;
  /**
   * tile: thumbnail over the title and time (a new thread's recent artifacts,
   * the Artifacts page). inline: a row in an answer, where it was written.
   */
  layout: "tile" | "inline";
  /** tile: when it last changed. */
  updatedAt?: string;
  /** tile: a second line, e.g. the agent and type. */
  detail?: string;
  /** inline: what this version changed. */
  note?: string;
  /** tile: a shorter thumbnail on wide screens, so a 3 x 3 grid fits one screen (the Artifacts page). */
  compact?: boolean;
  excerpt?: string | null;
  /** tile: the version the stored thumbnail shows (from the list), null when none. */
  thumbnailVersion?: number | null;
}

/** An artifact: opens it full screen. */
export function ArtifactCard({ id, title, type, version, layout, updatedAt, detail, note, excerpt, thumbnailVersion, compact = false }: ArtifactCardProps) {
  const viewer = useArtifactViewer();
  // A spreadsheet is an Excel file: its card says so.
  const label = type === "spreadsheet" ? `${ARTIFACT_TYPE_LABELS[type]} · XLSX` : ARTIFACT_TYPE_LABELS[type];
  const open = () => viewer.open(id, layout === "inline" ? version : undefined);

  if (layout === "inline") {
    return (
      <button
        type="button"
        onClick={open}
        className="group/artifact my-3 flex w-full max-w-md items-center gap-3 rounded-xl border border-border bg-card p-2 pr-3 text-left font-sans transition-colors hover:border-foreground/20 hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <ArtifactFrame type={type} className="h-16 w-24 shrink-0 rounded-lg px-2 pt-2">
          <ArtifactThumbnail id={id} type={type} version={version} excerpt={excerpt} />
        </ArtifactFrame>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium text-foreground">{title}</span>
          <span className="block truncate text-xs text-muted-foreground">
            {label} · v{version}
            {note ? ` · ${note}` : ""}
          </span>
        </span>
        <ChevronRight className="size-4 shrink-0 text-muted-foreground transition-transform group-hover/artifact:translate-x-0.5" aria-hidden="true" />
        <span className="sr-only">Open</span>
      </button>
    );
  }

  return (
    <button
      type="button"
      onClick={open}
      className="group/artifact flex w-full min-w-0 flex-col overflow-hidden rounded-xl border border-border bg-card text-left font-sans transition-colors hover:border-foreground/20 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      <ArtifactFrame
        type={type}
        className={cn("aspect-[16/9] w-full border-b border-border-soft px-[12%] pt-[7%]", compact && "lg:aspect-[2/1] lg:pt-[5%]")}
      >
        <ArtifactThumbnail id={id} type={type} version={version} excerpt={excerpt} thumbnailVersion={thumbnailVersion} />
      </ArtifactFrame>
      <span className="flex min-w-0 items-baseline justify-between gap-3 px-3.5 py-2.5">
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium text-foreground">{title}</span>
          {detail && <span className="block truncate text-xs text-muted-foreground">{detail}</span>}
        </span>
        {updatedAt && <RelativeTime value={updatedAt} className="shrink-0" />}
      </span>
    </button>
  );
}

/** Each type's frame colour: a page, a component and a document tell apart at a glance. */
const FRAME_TINT: Record<ArtifactType, string> = {
  html: "bg-primary/20",
  react: "bg-highlight-soft",
  markdown: "bg-muted",
  spreadsheet: "bg-success-soft",
};

/** The preview as a page set in a tinted frame: space left, right and above, cut off at the bottom. */
function ArtifactFrame({ type, className, children }: { type: ArtifactType; className: string; children: ReactNode }) {
  return (
    <div className={cn("overflow-hidden transition-colors", FRAME_TINT[type], className)}>
      <div className="size-full overflow-hidden rounded-t-md border border-b-0 border-border-soft bg-card shadow-sm">
        {children}
      </div>
    </div>
  );
}

/** An answer's card while its artifact is being saved. */
export function ArtifactWritingCard({ title, chars }: { title: string; chars: number }) {
  return (
    <div className="my-3 flex w-full max-w-md items-center gap-3 rounded-xl border border-border bg-card p-2 pr-3 font-sans">
      <div className="h-16 w-24 shrink-0 animate-pulse rounded-lg bg-muted/50" />
      <span className="min-w-0 text-sm">
        <span className="block truncate font-medium text-foreground">Writing {title}…</span>
        {chars > 0 && (
          <span className="block text-xs text-muted-foreground tabular-nums">{chars.toLocaleString()} characters</span>
        )}
      </span>
    </div>
  );
}
