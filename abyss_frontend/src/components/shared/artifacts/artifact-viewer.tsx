"use client";

import { type ReactElement, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CodeXml, Copy, Download, Eye, MessageSquare, RotateCcw, Trash2, X } from "lucide-react";
import { toast } from "sonner";

import {
  Button,
  Dialog,
  DialogContent,
  DialogTitle,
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
import { formatRelativeTime } from "@/lib/relative-time";
import { parseServerDate } from "@/lib/server-date";
import { cn } from "@/lib/utils";
import { artifactService } from "@/services";
import type { ArtifactDetail } from "@/types";
import { downloadBlob } from "@/utils/download";
import { copyText } from "../block-actions";
import { CodeBlock } from "../code-block";
import { CodePreview } from "../code-preview";
import { ConfirmDialog } from "../confirm-dialog";
import { MarkdownContent } from "../markdown-content";

/** The artifact viewer for the whole app: open whenever the URL names an artifact. */
export function ArtifactViewerHost() {
  const viewer = useArtifactViewer();
  return (
    <Dialog open={!!viewer.artifactId} onOpenChange={(open) => !open && viewer.close()}>
      <DialogContent
        showCloseButton={false}
        className="top-0 left-0 flex h-dvh w-screen max-w-none translate-x-0 translate-y-0 flex-col gap-0 rounded-none p-0 sm:max-w-none"
      >
        {viewer.artifactId && <ArtifactViewer key={viewer.artifactId} id={viewer.artifactId} version={viewer.version} />}
      </DialogContent>
    </Dialog>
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

  const changed = (next: ArtifactDetail) => {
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

  if (detailQuery.isError) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 font-sans text-sm text-muted-foreground">
        <DialogTitle className="text-base text-foreground">This artifact isn&apos;t available</DialogTitle>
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
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-3 py-2.5 font-sans sm:px-4">
        <Hint label="Close">
          <Button variant="ghost" size="icon-sm" onClick={viewer.close} aria-label="Close">
            <X className="size-4" />
          </Button>
        </Hint>
        <div className="flex min-w-0 flex-1 flex-col">
          {renaming !== null ? (
            <form
              onSubmit={(event) => {
                event.preventDefault();
                if (renaming.trim()) rename.mutate(renaming.trim());
              }}
            >
              <Input
                autoFocus
                value={renaming}
                onChange={(event) => setRenaming(event.target.value)}
                onBlur={() => setRenaming(null)}
                onKeyDown={(event) => event.key === "Escape" && (event.stopPropagation(), setRenaming(null))}
                aria-label="Artifact title"
                maxLength={200}
                className="h-8 max-w-md"
              />
            </form>
          ) : (
            <Hint label="Rename">
              <DialogTitle asChild>
                <button
                  type="button"
                  onClick={() => detail && setRenaming(detail.title)}
                  className="max-w-full truncate rounded text-left text-base font-semibold text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                >
                  {detail?.title ?? "Loading…"}
                </button>
              </DialogTitle>
            </Hint>
          )}
          {detail && (
            <span className="truncate text-xs text-muted-foreground">
              {ARTIFACT_TYPE_LABELS[detail.type]} · updated {formatRelativeTime(parseServerDate(detail.updated_at), new Date())}
            </span>
          )}
        </div>

        {detail && shown !== null && (
          <Select value={String(shown)} onValueChange={(value) => viewer.showVersion(Number(value))}>
            <SelectTrigger className="h-8 w-auto min-w-28 max-w-64 text-xs" aria-label="Version">
              <SelectValue />
            </SelectTrigger>
            <SelectContent align="end">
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

        <div className="flex rounded-lg border border-border p-0.5" role="group" aria-label="View">
          {(["preview", "code"] as const).map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => setMode(value)}
              aria-pressed={mode === value}
              className={cn(
                "flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                mode === value && "bg-muted text-foreground",
              )}
            >
              {value === "preview" ? <Eye className="size-3.5" /> : <CodeXml className="size-3.5" />}
              {value === "preview" ? "Preview" : "Code"}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1">
          {detail && !isCurrent && shown !== null && (
            <Hint label="Make this version the current one (saved as a new version)">
              <Button variant="outline" size="sm" onClick={() => restore.mutate(shown)} disabled={restore.isPending}>
                <RotateCcw className="size-3.5" /> Restore
              </Button>
            </Hint>
          )}
          <Hint label="Copy">
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Copy"
              disabled={!content}
              onClick={() => content && copyText(content.content, detail?.type === "markdown" ? "Document" : "Code")}
            >
              <Copy className="size-4" />
            </Button>
          </Hint>
          <Hint label="Download">
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Download"
              disabled={!content || !detail}
              onClick={() => {
                if (!content || !detail) return;
                const file = artifactFile(detail.title, detail.type, content.content);
                downloadBlob(file.blob, file.name);
              }}
            >
              <Download className="size-4" />
            </Button>
          </Hint>
          {detail && (
            <Hint label="Open the conversation it was made in">
              <Button variant="ghost" size="icon-sm" aria-label="Open conversation" asChild>
                <Link href={`/agents/${detail.agent_id}/threads/${detail.thread_id}`}>
                  <MessageSquare className="size-4" />
                </Link>
              </Button>
            </Hint>
          )}
          <Hint label="Delete the artifact and all its versions">
            <Button variant="ghost" size="icon-sm" aria-label="Delete" onClick={() => setConfirmDelete(true)}>
              <Trash2 className="size-4" />
            </Button>
          </Hint>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-hidden">
        {!content || !detail ? (
          <div className="size-full animate-pulse bg-muted/30" />
        ) : mode === "code" ? (
          <div className="h-full overflow-auto p-3 sm:p-4">
            <CodeBlock language={language} code={content.content} />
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
