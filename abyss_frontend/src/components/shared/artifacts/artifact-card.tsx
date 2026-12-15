"use client";

import type { ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Download, Ellipsis, ExternalLink, Sheet } from "lucide-react";
import { toast } from "sonner";

import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui";
import { ARTIFACT_TYPE_LABELS, downloadWorkbookVersion, useArtifactViewer } from "@/lib/artifacts";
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
  const label = ARTIFACT_TYPE_LABELS[type];
  const open = () => viewer.open(id, layout === "inline" ? version : undefined);

  // In an answer, a spreadsheet is an Excel file: a file card, as Excel files are shown.
  if (layout === "inline" && type === "spreadsheet")
    return <WorkbookFileCard id={id} title={title} version={version} note={note} onOpen={open} />;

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
      className="group/artifact @container flex w-full min-w-0 flex-col overflow-hidden rounded-xl border border-border bg-card text-left font-sans transition-colors hover:border-foreground/20 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
    >
      <ArtifactFrame
        type={type}
        className={cn("aspect-[16/9] w-full border-b border-border-soft px-[12%] pt-[7%]", compact && "lg:aspect-[2/1] lg:pt-[5%]")}
      >
        <ArtifactThumbnail id={id} type={type} version={version} excerpt={excerpt} thumbnailVersion={thumbnailVersion} />
      </ArtifactFrame>
      {/* On a narrow card (a chat beside an artifact, the test chat) the time goes under the title. */}
      <span className="flex min-w-0 flex-col px-2.5 py-2 @[12rem]:flex-row @[12rem]:items-baseline @[12rem]:justify-between @[12rem]:gap-3 @[12rem]:px-3.5 @[12rem]:py-2.5">
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium text-foreground">{title}</span>
          {detail && <span className="block truncate text-xs text-muted-foreground">{detail}</span>}
        </span>
        {updatedAt && <RelativeTime value={updatedAt} className="shrink-0" />}
      </span>
    </button>
  );
}

/**
 * A spreadsheet in an answer, as an Excel file: a green card with the
 * spreadsheet mark, its name and "Spreadsheet · XLSX"; Download saves this
 * version's .xlsx without opening it, the menu opens or downloads it.
 */
function WorkbookFileCard({ id, title, version, note, onOpen }: { id: string; title: string; version: number; note?: string; onOpen: () => void }) {
  const queryClient = useQueryClient();
  const download = () =>
    downloadWorkbookVersion(queryClient, id, version, title).catch(() => toast.error("The Excel file couldn't be created. Try again."));
  const action =
    "flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-[#217346]/10 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none dark:hover:bg-white/10";
  return (
    <div className="group/artifact my-3 flex w-full max-w-md items-center gap-1 rounded-xl border border-[#cfe6d6] bg-[#f1f8f3] p-2 pr-2 font-sans transition-colors hover:border-[#217346]/40 dark:border-[#2b3f30] dark:bg-[#1b281e] dark:hover:border-[#3f6b4b]">
      <button
        type="button"
        onClick={onOpen}
        title={`Version ${version}${note ? ` · ${note}` : ""}`}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-lg p-1 text-left focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-[#dcefe2] text-[#217346] dark:bg-[#183a23] dark:text-[#4ec274]">
          <Sheet className="size-5" aria-hidden="true" />
        </span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium text-foreground">{title}</span>
          <span className="block truncate text-xs text-muted-foreground">Spreadsheet · XLSX</span>
        </span>
      </button>
      <button type="button" onClick={download} aria-label="Download Excel" title="Download" className={action}>
        <Download className="size-4" aria-hidden="true" />
      </button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button" aria-label="More" className={action}>
            <Ellipsis className="size-4" aria-hidden="true" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={onOpen}>
            <ExternalLink /> Open
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={download}>
            <Download /> Download Excel
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

/** Each type's frame colour: a page, a component and a document tell apart at a glance. */
const FRAME_TINT: Record<ArtifactType, string> = {
  html: "bg-primary/20",
  react: "bg-highlight-soft",
  markdown: "bg-muted",
  spreadsheet: "bg-[#217346]/15 dark:bg-[#217346]/30",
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
