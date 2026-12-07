"use client";

import { type ReactElement, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, CodeXml, Copy, Download, Eye, MessagesSquare, Pencil, RotateCcw, Trash2, X } from "lucide-react";
import { toast } from "sonner";

import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui";
import { ARTIFACT_TYPE_LABELS, artifactFile, artifactKeys, artifactLanguage, artifactPreviewKind, useArtifactViewer } from "@/lib/artifacts";
import { formatCode } from "@/lib/format-code";
import { formatRelativeTime } from "@/lib/relative-time";
import { parseServerDate } from "@/lib/server-date";
import { artifactService } from "@/services";
import type { ArtifactDetail } from "@/types";
import { downloadBlob } from "@/utils/download";
import { copyText } from "../block-actions";
import { CodeBlock } from "../code-block";
import { CodePreview } from "../code-preview";
import { ConfirmDialog } from "../confirm-dialog";
import { MarkdownContent } from "../markdown-content";

/**
 * The artifact viewer for the whole app, open whenever the URL names an
 * artifact: a panel over the page beside the sidebar, which stays usable.
 * Escape closes it (not while a menu or the rename field has it).
 */
export function ArtifactViewerHost() {
  const viewer = useArtifactViewer();
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (viewer.artifactId) panel.current?.focus();
  }, [viewer.artifactId]);
  if (!viewer.artifactId) return null;
  return (
    <section
      ref={panel}
      tabIndex={-1}
      aria-label="Artifact"
      onKeyDown={(event) => {
        // Only from inside the panel: a menu's Escape (rendered elsewhere) closes just the menu.
        if (event.key === "Escape" && event.currentTarget.contains(event.target as Node)) viewer.close();
      }}
      className="absolute inset-0 z-30 flex flex-col bg-background outline-none"
    >
      <ArtifactViewer key={viewer.artifactId} id={viewer.artifactId} version={viewer.version} />
    </section>
  );
}

function ArtifactViewer({ id, version }: { id: string; version: number | null }) {
  const viewer = useArtifactViewer();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<"preview" | "code">("preview");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const detailQuery = useQuery({ queryKey: artifactKeys.detail(id), queryFn: () => artifactService.getArtifact(id) });
  const detail = detailQuery.data;
  const shown = version ?? detail?.current_version ?? null;
  const { data: content } = useQuery({
    queryKey: artifactKeys.version(id, shown ?? 0),
    queryFn: () => artifactService.getVersion(id, shown!),
    enabled: shown !== null,
    staleTime: Infinity,
  });
  // The code laid out for reading (lib/format-code.ts), for the code view, Copy and
  // Download; the preview runs it as stored. Prepared once the code or the menu is
  // opened, so a preview alone never loads the formatter.
  const [wantsCode, setWantsCode] = useState(false);
  const { data: formatted } = useQuery({
    queryKey: [...artifactKeys.version(id, shown ?? 0), "formatted"],
    queryFn: () => formatCode(content!.content, detail!.type),
    enabled: !!content && !!detail && (wantsCode || mode === "code"),
    staleTime: Infinity,
  });
  const code = formatted ?? content?.content;

  const changed =(next: ArtifactDetail) => {
    queryClient.setQueryData(artifactKeys.detail(id), next);
    void queryClient.invalidateQueries({ queryKey: ["artifacts", "list"] });
  };
  const rename = useMutation({
    mutationFn: (title: string) => artifactService.renameArtifact(id, title),
    onSuccess: (next) => {
      changed(next);
      setRenaming(null);
    },
    onError: () => toast.error("The artifact couldn't be renamed."),
  });
  const restore = useMutation({
    mutationFn: (from: number) => artifactService.restoreVersion(id, from),
    onSuccess: (next, from) => {
      changed(next);
      viewer.showVersion(next.current_version);
      toast.success(`Version ${from} restored as version ${next.current_version}.`);
    },
    onError: () => toast.error("That version couldn't be restored."),
  });
  const remove = useMutation({
    mutationFn: () => artifactService.deleteArtifact(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: artifactKeys.all });
      viewer.close();
      toast.success("Artifact deleted.");
    },
    onError: () => toast.error("The artifact couldn't be deleted."),
  });

  const startRename = () => detail && setRenaming(detail.title);
  // Enter or leaving the field saves a changed name; Escape keeps the old one.
  const saveName = () => {
    const name = renaming?.trim();
    if (name && name !== detail?.title && !rename.isPending) rename.mutate(name);
    else setRenaming(null);
  };

  if (detailQuery.isError) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 font-sans text-sm text-muted-foreground">
        <h2 className="text-base font-semibold text-foreground">This artifact isn&apos;t available</h2>
        It may have been deleted, with its conversation or agent.
        <Button variant="outline" size="sm" onClick={viewer.close}>
          Close
        </Button>
      </div>
    );
  }

  const kind = detail ? artifactPreviewKind(detail.type) : null;
  const language = detail ? artifactLanguage(detail.type) : "";
  const isCurrent = !!detail && shown === detail.current_version;

  return (
    <>
      <header className="flex items-center gap-2 border-b border-border px-3 py-2 font-sans sm:px-4">
        <Hint label="Close">
          <Button variant="ghost" size="icon-sm" onClick={viewer.close} aria-label="Close">
            <X className="size-4" />
          </Button>
        </Hint>

        {/* The name (double-click to rename) and, right after it, the menu of everything else. */}
        <div className="flex min-w-0 flex-1 items-center gap-0.5">
          {renaming !== null ? (
            <form
              className="min-w-0 flex-1"
              onSubmit={(event) => {
                event.preventDefault();
                saveName();
              }}
            >
              <Input
                autoFocus
                onFocus={(event) => event.currentTarget.select()}
                value={renaming}
                onChange={(event) => setRenaming(event.target.value)}
                onBlur={saveName}
                onKeyDown={(event) => event.key === "Escape" && (event.stopPropagation(), setRenaming(null))}
                aria-label="Artifact name"
                maxLength={200}
                className="h-8 max-w-md text-base font-semibold"
              />
            </form>
          ) : (
            <Hint label="Double-click to rename">
              <h2
                onDoubleClick={startRename}
                className="min-w-0 cursor-default truncate rounded px-1 text-base font-semibold text-foreground select-none"
              >
                {detail?.title ?? "Loading…"}
              </h2>
            </Hint>
          )}
          {detail && renaming === null && (
            <DropdownMenu onOpenChange={(open) => open && setWantsCode(true)}>
              <Hint label="Options">
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon-sm" aria-label="Options" className="shrink-0 data-[state=open]:bg-surface-hover">
                    <ChevronDown className="size-4" />
                  </Button>
                </DropdownMenuTrigger>
              </Hint>
              <DropdownMenuContent align="start" className="w-60">
                <DropdownMenuLabel>
                  {ARTIFACT_TYPE_LABELS[detail.type]} · updated {formatRelativeTime(parseServerDate(detail.updated_at), new Date())}
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => setMode(mode === "preview" ? "code" : "preview")}>
                  {mode === "preview" ? <CodeXml /> : <Eye />}
                  {mode === "preview" ? "View code" : "View preview"}
                </DropdownMenuItem>
                <DropdownMenuItem
                  disabled={!code}
                  onSelect={() => code && copyText(code, detail.type === "markdown" ? "Document" : "Code")}
                >
                  <Copy /> Copy
                </DropdownMenuItem>
                <DropdownMenuItem
                  disabled={!content}
                  onSelect={async () => {
                    if (!content) return;
                    const text = formatted ?? (await formatCode(content.content, detail.type));
                    const file = artifactFile(detail.title, detail.type, text);
                    downloadBlob(file.blob, file.name);
                  }}
                >
                  <Download /> Download
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={startRename}>
                  <Pencil /> Rename
                </DropdownMenuItem>
                {!isCurrent && shown !== null && (
                  <DropdownMenuItem disabled={restore.isPending} onSelect={() => restore.mutate(shown)}>
                    <RotateCcw /> Restore version {shown}
                  </DropdownMenuItem>
                )}
                <DropdownMenuSeparator />
                <DropdownMenuItem variant="destructive" onSelect={() => setConfirmDelete(true)}>
                  <Trash2 /> Delete
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>

        {detail && shown !== null && (
          <Select value={String(shown)} onValueChange={(value) => viewer.showVersion(Number(value))}>
            <SelectTrigger className="h-8 w-auto shrink-0 text-xs" aria-label="Version">
              <SelectValue>
                v{shown}
                {isCurrent ? " (current)" : ""}
              </SelectValue>
            </SelectTrigger>
            <SelectContent align="end" className="max-w-80">
              {detail.versions.map((v) => (
                <SelectItem key={v.version} value={String(v.version)} className="text-xs">
                  v{v.version}
                  {v.version === detail.current_version ? " (current)" : ""}
                  {v.note ? ` · ${v.note}` : ""}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        {detail && (
          <Hint label="Open the chat">
            <Button variant="ghost" size="icon-sm" aria-label="Open the chat" className="shrink-0" asChild>
              <Link href={`/agents/${detail.agent_id}/threads/${detail.thread_id}`}>
                <MessagesSquare className="size-4" />
              </Link>
            </Button>
          </Hint>
        )}
      </header>

      <div className="min-h-0 flex-1 overflow-hidden">
        {!content || !detail ? (
          <div className="size-full animate-pulse bg-muted/30" />
        ) : mode === "code" ? (
          <div className="h-full overflow-auto p-3 sm:p-4">
            <CodeBlock language={language} code={code ?? content.content} />
          </div>
        ) : kind ? (
          // A new key per version: the page restarts from that version's code.
          <CodePreview key={`${id}-${content.version}`} kind={kind} language={language} code={content.content} variant="fill" />
        ) : (
          <div className="h-full overflow-auto">
            <article className="mx-auto max-w-3xl px-5 py-8 sm:px-8">
              <MarkdownContent content={content.content} />
            </article>
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title="Delete this artifact?"
        description="It and all its versions are deleted. The conversation stays."
        confirmLabel="Delete"
        variant="destructive"
        loading={remove.isPending}
        onConfirm={() => remove.mutate()}
      />
    </>
  );
}

/** Names a control on hover and keyboard focus. */
function Hint({ label, children }: { label: string; children: ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="bottom">{label}</TooltipContent>
    </Tooltip>
  );
}
