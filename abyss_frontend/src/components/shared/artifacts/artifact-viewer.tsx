"use client";

import { type ReactElement, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  CodeXml,
  Copy,
  Download,
  Eraser,
  Eye,
  Maximize2,
  MessagesSquare,
  Minimize2,
  Pencil,
  RotateCcw,
  Trash2,
  X,
} from "lucide-react";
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
import {
  ARTIFACT_TYPE_LABELS,
  artifactEntryFile,
  artifactFile,
  artifactZip,
  downloadWorkbook,
  artifactKeys,
  artifactLanguage,
  artifactPreviewKind,
  fileLanguage,
  useArtifactBesideChat,
  useArtifactViewer,
  useComputedWorkbook,
} from "@/lib/artifacts";
import { formatCode } from "@/lib/format-code";
import { formatRelativeTime } from "@/lib/relative-time";
import { parseServerDate } from "@/lib/server-date";
import { threadsKey } from "@/lib/threads";
import { cn } from "@/lib/utils";
import { artifactService } from "@/services";
import type { ArtifactDetail } from "@/types";
import { downloadBlob } from "@/utils/download";
import { copyText } from "../block-actions";
import { CodeBlock } from "../code-block";
import { CodePreview } from "../code-preview";
import { WorkbookGrid } from "./workbook-grid";
import { ConfirmDialog } from "../confirm-dialog";
import { MarkdownContent } from "../markdown-content";
import { useSavedData } from "./use-saved-data";

/** The artifact's share of a chat page's width beside the chat, and its limits. */
const BESIDE_DEFAULT = 0.5;
const BESIDE_MIN_PX = 380;
const CHAT_MIN_PX = 360;
const KEY_STEP = 0.05;

/**
 * The artifact viewer for the whole app, open whenever the URL names an
 * artifact. On a chat page with room for both it sits beside the chat, which
 * stays in use (ask for a change, watch it arrive), in a pane the reader can
 * widen; elsewhere, and on smaller screens, it opens over the page beside the
 * sidebar. Beside the chat it can be expanded over it, as elsewhere, and
 * brought back. Escape closes it (not while a menu or the rename field has it).
 */
export function ArtifactViewerHost() {
  const viewer = useArtifactViewer();
  const { beside: canBeside, threadId } = useArtifactBesideChat();
  // Expanded over the chat (as on other pages) instead of beside it: kept while the app is open.
  const [expanded, setExpanded] = useState(false);
  const beside = canBeside && !expanded;
  const panel = useRef<HTMLElement>(null);
  // The pane's share of the page while beside the chat: kept while the app is open.
  const [share, setShare] = useState(BESIDE_DEFAULT);
  const [dragging, setDragging] = useState(false);
  useEffect(() => {
    if (viewer.artifactId) panel.current?.focus();
  }, [viewer.artifactId]);
  if (!viewer.artifactId) return null;

  const resizeFrom = (event: React.PointerEvent<HTMLDivElement>) => {
    const area = panel.current?.parentElement?.getBoundingClientRect();
    if (!area || event.button !== 0) return;
    event.preventDefault();
    setDragging(true);
    const move = (e: PointerEvent) => setShare(clampShare((area.right - e.clientX) / area.width));
    const up = () => {
      setDragging(false);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  };

  return (
    <section
      ref={panel}
      tabIndex={-1}
      aria-label="Artifact"
      onKeyDown={(event) => {
        // Only from inside the panel: a menu's Escape (rendered elsewhere) closes just the menu.
        if (event.key === "Escape" && event.currentTarget.contains(event.target as Node)) viewer.close();
      }}
      style={beside ? { width: `${share * 100}%`, minWidth: BESIDE_MIN_PX, maxWidth: `calc(100% - ${CHAT_MIN_PX}px)` } : undefined}
      className={cn(
        "flex flex-col bg-background outline-none",
        beside ? "relative shrink-0 border-l border-border" : "absolute inset-0 z-30",
      )}
    >
      {beside && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize the artifact"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(share * 100)}
          tabIndex={0}
          onPointerDown={resizeFrom}
          onKeyDown={(event) => {
            const step = event.key === "ArrowLeft" ? KEY_STEP : event.key === "ArrowRight" ? -KEY_STEP : 0;
            if (!step) return;
            event.preventDefault();
            setShare((value) => clampShare(value + step));
          }}
          className="group absolute inset-y-0 -left-1.5 z-20 w-3 cursor-col-resize focus-visible:outline-none"
        >
          <div
            className={cn(
              "mx-auto h-full w-px transition-colors group-hover:bg-ring group-focus-visible:w-0.5 group-focus-visible:bg-ring",
              dragging && "bg-ring",
            )}
          />
        </div>
      )}
      {/* While resizing, a cover keeps the pointer from the previews' frames (they'd swallow it). */}
      {dragging && <div className="fixed inset-0 z-50 cursor-col-resize select-none" aria-hidden="true" />}
      <ArtifactViewer
        key={viewer.artifactId}
        id={viewer.artifactId}
        version={viewer.version}
        besideThread={canBeside ? threadId : null}
        expand={canBeside ? { expanded, toggle: () => setExpanded((value) => !value) } : null}
        onOpenChat={() => setExpanded(false)}
      />
    </section>
  );
}

/** Between 25% and 75%; the pixel limits (style) still apply on top. */
const clampShare = (value: number) => Math.min(0.75, Math.max(0.25, value));

interface ArtifactViewerProps {
  id: string;
  version: number | null;
  /** The thread of the chat the viewer is open on (beside it or expanded over it), if any. */
  besideThread: string | null;
  /** On a chat page with room for both: expand over the chat, or bring it back beside. */
  expand: { expanded: boolean; toggle: () => void } | null;
  /** Going to its chat: the artifact goes along, beside the chat (not expanded over it). */
  onOpenChat: () => void;
}

function ArtifactViewer({ id, version, besideThread, expand, onOpenChat }: ArtifactViewerProps) {
  const viewer = useArtifactViewer();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<"preview" | "code">("preview");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const detailQuery = useQuery({ queryKey: artifactKeys.detail(id), queryFn: () => artifactService.getArtifact(id) });
  const detail = detailQuery.data;
  const shown = version ?? detail?.current_version ?? null;

  // A new version written while the reader is on the latest one (the agent
  // changing it from the chat beside): show the new one. An older version the
  // reader chose stays put.
  const latestSeen = useRef<number | null>(null);
  const current = detail?.current_version ?? null;
  const { followLatest } = viewer;
  useEffect(() => {
    if (current === null) return;
    const previous = latestSeen.current;
    latestSeen.current = current;
    if (previous !== null && current > previous && version === previous) followLatest();
  }, [current, version, followLatest]);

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
  // A page or component in several files: the file shown in the code view
  // (its entry unless another is chosen), which Copy copies.
  const [chosenFile, setChosenFile] = useState<string | null>(null);
  const files = content?.files && Object.keys(content.files).length ? content.files : null;
  const entryFile = detail ? artifactEntryFile(detail.type) : "";
  const paths = files ? [entryFile, ...Object.keys(files).sort()] : null;
  const openFile = paths && chosenFile && paths.includes(chosenFile) ? chosenFile : entryFile;
  const shownCode = files && openFile !== entryFile ? files[openFile] : code;
  // A spreadsheet's workbook, shown as its sheets and saved as .xlsx (its code is the JSON).
  const isSheet = detail?.type === "spreadsheet";
  const { data: workbook, isPending: workbookPending } = useComputedWorkbook(id, isSheet ? content?.version : undefined, isSheet ? content?.content : undefined);
  // A page's saved data, and a run count: clearing it starts the page over.
  const pageKind = detail ? artifactPreviewKind(detail.type) : null;
  const { storage, loading: dataLoading } = useSavedData(id, !!pageKind);
  const [run, setRun] = useState(0);
  const hasData = !!storage && Object.keys(storage.saved).length > 0;
  const clearData = () => {
    storage?.save({});
    setRun((n) => n + 1);
    toast.success("Saved data cleared.");
  };
  const download = async () => {
    if (!content || !detail) return;
    if (detail.type === "spreadsheet") {
      if (!workbook) return;
      try {
        await downloadWorkbook(workbook, detail.title);
      } catch {
        toast.error("The Excel file couldn't be created. Try again.");
      }
      return;
    }
    const entry = formatted ?? (await formatCode(content.content, detail.type));
    const file = files ? await artifactZip(detail.title, detail.type, entry, files) : artifactFile(detail.title, detail.type, entry);
    downloadBlob(file.blob, file.name);
  };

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
  // Its chat, the artifact open beside it (the version shown kept).
  const chatHref = (threadId: string) =>
    `/agents/${detail?.agent_id}/threads/${threadId}?artifact=${id}${version ? `&v=${version}` : ""}`;
  // Its thread was deleted: the backend moves it to a new thread of its agent, opened like any chat.
  const openInNewChat = useMutation({
    mutationFn: () => artifactService.openInChat(id),
    onSuccess: (threadId) => {
      void queryClient.invalidateQueries({ queryKey: artifactKeys.detail(id) });
      void queryClient.invalidateQueries({ queryKey: ["artifacts", "list"] });
      if (detail) void queryClient.invalidateQueries({ queryKey: threadsKey(detail.agent_id) });
      onOpenChat();
      router.push(chatHref(threadId));
    },
    onError: () => toast.error("The chat couldn't be opened."),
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
                  {ARTIFACT_TYPE_LABELS[detail.type]}
                  {paths ? ` · ${paths.length} files` : ""} · updated {formatRelativeTime(parseServerDate(detail.updated_at), new Date())}
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => setMode(mode === "preview" ? "code" : "preview")}>
                  {mode === "preview" ? <CodeXml /> : <Eye />}
                  {mode === "preview" ? "View code" : "View preview"}
                </DropdownMenuItem>
                <DropdownMenuItem
                  disabled={!shownCode}
                  onSelect={() => shownCode && copyText(shownCode, detail.type === "markdown" ? "Document" : "Code")}
                >
                  <Copy /> Copy
                </DropdownMenuItem>
                <DropdownMenuItem disabled={!content || (detail.type === "spreadsheet" && !workbook)} onSelect={download}>
                  <Download /> {detail.type === "spreadsheet" ? "Download Excel" : files ? "Download ZIP" : "Download"}
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={startRename}>
                  <Pencil /> Rename
                </DropdownMenuItem>
                {hasData && (
                  <DropdownMenuItem onSelect={clearData}>
                    <Eraser /> Clear saved data
                  </DropdownMenuItem>
                )}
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
        {expand && (
          <Hint label={expand.expanded ? "Show beside the chat" : "Expand"}>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={expand.expanded ? "Show beside the chat" : "Expand"}
              onClick={expand.toggle}
              className="shrink-0"
            >
              {expand.expanded ? <Minimize2 className="size-4" /> : <Maximize2 className="size-4" />}
            </Button>
          </Hint>
        )}
        {/* Not when that chat is the one it's open on. The artifact stays open, the
            version shown included: beside the chat on a wide screen, over it otherwise. */}
        {detail && detail.thread_id !== besideThread && (
          <Hint label={detail.thread_deleted ? "Its chat was deleted: open it in a new chat" : "Open the chat"}>
            {detail.thread_deleted ? (
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Open in a new chat"
                className="shrink-0"
                loading={openInNewChat.isPending}
                onClick={() => openInNewChat.mutate()}
              >
                <MessagesSquare className="size-4" />
              </Button>
            ) : (
              <Button variant="ghost" size="icon-sm" aria-label="Open the chat" className="shrink-0" asChild>
                <Link href={chatHref(detail.thread_id)} onClick={onOpenChat}>
                  <MessagesSquare className="size-4" />
                </Link>
              </Button>
            )}
          </Hint>
        )}
      </header>

      <div className="min-h-0 flex-1 overflow-hidden">
        {!content || !detail || dataLoading ? (
          <div className="size-full animate-pulse bg-muted/30" />
        ) : mode === "code" ? (
          <div className="flex h-full flex-col">
            {paths && (
              <div role="tablist" aria-label="Files" className="flex shrink-0 gap-1 overflow-x-auto border-b border-border px-3 py-2 sm:px-4">
                {paths.map((path) => (
                  <button
                    key={path}
                    type="button"
                    role="tab"
                    aria-selected={path === openFile}
                    onClick={() => setChosenFile(path)}
                    className={cn(
                      "shrink-0 rounded-md px-2 py-1 font-mono text-xs transition-colors",
                      path === openFile ? "bg-muted text-foreground" : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                    )}
                  >
                    {path}
                  </button>
                ))}
              </div>
            )}
            <div className="min-h-0 flex-1 overflow-auto p-3 sm:p-4">
              <CodeBlock language={files ? fileLanguage(openFile) : language} code={shownCode ?? content.content} />
            </div>
          </div>
        ) : kind ? (
          // A new key per version (and after its data is cleared): the page
          // restarts from that version's code and the saved data.
          <CodePreview
            key={`${id}-${content.version}-${run}`}
            kind={kind}
            language={language}
            code={content.content}
            variant="fill"
            storage={storage}
            files={files}
          />
        ) : detail.type === "spreadsheet" ? (
          workbook ? (
            // A new key per version: its first sheet and cell again.
            <WorkbookGrid key={`${id}-${content.version}`} book={workbook} />
          ) : workbookPending ? (
            <div className="h-full animate-pulse bg-muted/30" />
          ) : (
            <p className="mx-auto max-w-md px-6 py-16 text-center font-sans text-sm text-muted-foreground">
              This version&apos;s data can&apos;t be read as a workbook. View its code to see it.
            </p>
          )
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
