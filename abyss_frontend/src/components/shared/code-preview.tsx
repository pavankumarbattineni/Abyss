"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { AppWindow, CodeXml, Copy, Download, Play, RotateCw, TriangleAlert } from "lucide-react";
import { useTheme } from "next-themes";

import { Button } from "@/components/ui";
import {
  buildHtmlPreview,
  buildReactPreview,
  compileReactComponent,
  downloadableHtml,
  PREVIEW_LIBRARY_NAMES,
  PREVIEW_SIZES,
  previewFrameLayout,
  type PreviewKind,
  type ProjectFiles,
  SAVED_DATA_MAX_BYTES,
  type SavedData,
} from "@/lib/code-preview";
import { cn } from "@/lib/utils";
import { CodeBlock } from "./code-block";
import { BlockActions, copyText } from "./block-actions";
import { useCanAskToFix } from "./fix-request";
import { FULLSCREEN_CLASS, useFullscreen } from "./use-fullscreen";

/** Asks the chat composer to prefill a message (handled in chat-panel.tsx). */
export const COMPOSE_EVENT = "abyss:compose";

const MIN_HEIGHT = PREVIEW_SIZES.minHeight;
const READY_TIMEOUT_MS = 10_000;
/** After an extra frame load, how long our page has to report "ready" before it counts as having left. */
const NAVIGATION_CHECK_MS = 2_500;
const MAX_ERRORS = 3;

interface CodePreviewProps {
  kind: PreviewKind;
  language: string;
  code: string;
  /**
   * block: in the chat, with its actions and full-screen toggle.
   * fill: the whole of its container (an artifact's viewer, which has its own actions).
   * thumbnail: a still, scaled-down page for a card -- laid out at desktop width,
   *   not interactive, no messages.
   */
  variant?: "block" | "fill" | "thumbnail";
  /**
   * Thumbnail only: once the page has loaded without errors, it is drawn into
   * a small JPEG (THUMBNAIL_CAPTURE) and handed over as a data URL, once per run.
   */
  onCapture?: (dataUrl: string) => void;
  /**
   * An artifact's saved data (its viewer): the page's localStorage starts from
   * `saved` (read when each run starts) and `save` gets all of it after changes.
   */
  storage?: { saved: SavedData; save: (data: SavedData) => void };
  /** A page or component in several files: its files besides `code` (the entry), path -> text. */
  files?: ProjectFiles | null;
}

/** A "storage" message's data: text keys and values within the size the server keeps. */
function savedData(value: unknown): SavedData | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const entries = Object.entries(value);
  if (!entries.every(([, v]) => typeof v === "string")) return null;
  const encoder = new TextEncoder();
  const size = entries.reduce((sum, [k, v]) => sum + encoder.encode(k).length + encoder.encode(v as string).length, 0);
  return size <= SAVED_DATA_MAX_BYTES ? (value as SavedData) : null;
}

/**
 * A captured thumbnail: the top of the page at the cards' proportions (height
 * / width, a little taller than their frames, which crop it from the top),
 * at most this wide; and how long after loading, so entrance animations end.
 */
export const THUMBNAIL_CAPTURE = { ratio: 0.65, maxWidth: 640, delayMs: 1_500 } as const;
/** A capture's data URL beyond this is refused (the server takes 200 KB of image). */
const MAX_CAPTURE_CHARS = 270_000;
const JPEG_DATA_URL = "data:image/jpeg;base64,";

interface FrameState {
  key: string;
  ready: boolean;
  timedOut: boolean;
  height: number;
  /** The page fills whatever height it's given (100vh / h-screen layouts). */
  fill: boolean;
  /** Width of content wider than the frame (fixed pixel widths); 0 when it fits. */
  contentWidth: number;
  /** Our document started running in the frame (sent before the page's own code). */
  alive: boolean;
  /** Sites the page tried to load scripts, stylesheets or data from, which the preview blocks. */
  blocked: string[];
  /** Sites of blocked images, media or web fonts: the page still works without them. */
  blockedAssets: string[];
  errors: string[];
  /** What this browser can't do (e.g. no WebGL): not a fault in the code. */
  notices: string[];
}

/** Directives whose blocked files only change how the page looks. */
const COSMETIC_DIRECTIVE = /^(img-src|media-src|font-src)/;
/** Web-font services: their stylesheets only bring fonts. */
const FONT_HOSTS = /(^|\.)(fonts\.googleapis\.com|fonts\.gstatic\.com|use\.typekit\.net|fonts\.bunny\.net|rsms\.me|api\.fontshare\.com|use\.fontawesome\.com)$/i;

const noSubscribe = () => () => {};
const clientRuntimeBase = () => `${window.location.origin}/preview-runtime`;
const serverRuntimeBase = () => "";

const freshFrame = (key: string): FrameState => ({
  key,
  ready: false,
  alive: false,
  timedOut: false,
  height: MIN_HEIGHT,
  fill: false,
  contentWidth: 0,
  blocked: [],
  blockedAssets: [],
  errors: [],
  notices: [],
});

/**
 * A live preview of frontend code an agent wrote, run in a sandboxed iframe
 * (see lib/code-preview.ts for the isolation rules). Preview shows only the
 * running page, Code only its source -- the same pattern as InteractiveBlock.
 */
export function CodePreview({ kind, language, code, variant = "block", onCapture, storage, files = null }: CodePreviewProps) {
  const embedded = variant !== "block";
  const thumbnail = variant === "thumbnail";
  const [mode, setMode] = useState<"preview" | "code">("preview");
  // The frame follows the app's theme: a page without its own background sits on the chat.
  const { resolvedTheme } = useTheme();
  const canAskToFix = useCanAskToFix();
  // Full screen: the card itself becomes a fixed full-viewport layer. The
  // iframe is never moved or re-created, so the running page keeps its state.
  const [fullscreen, setFullscreen] = useFullscreen();
  const [reloadKey, setReloadKey] = useState<number>(0);
  const frameRef = useRef<HTMLIFrameElement>(null);
  // The page sees the browser's light/dark setting, not the app's: the app's
  // theme is sent in (lib/code-preview.ts previewColorScheme) when the page
  // starts, when it's ready, and whenever the theme changes.
  const appTheme = resolvedTheme === "dark" || resolvedTheme === "light" ? resolvedTheme : null;
  const appThemeRef = useRef(appTheme);
  // Safety net for navigation the frame can't stop by itself (lib/code-preview.ts
  // turns "#..." links and location changes into in-page hash changes). Every
  // load of our own page reports "alive" on this run's channel as its very
  // first script, which another document can't do. So a further load is fine
  // when it is our page again (location.reload()), however long the page then
  // takes to finish loading; if no "alive" follows, the frame left the page:
  // reload the preview and say why.
  const loads = useRef<{ key: number; count: number }>({ key: -1, count: 0 });
  const alives = useRef<{ channel: string; count: number }>({ channel: "", count: 0 });
  const leaveCheck = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(leaveCheck.current), []);
  const [navigatedAway, setNavigatedAway] = useState(false);
  // The width available to the preview, to fit wide or full-screen pages into it.
  // A callback ref: the stage only exists once the page is built (React previews compile first).
  const [stage, setStage] = useState<HTMLDivElement | null>(null);
  const [columnWidth, setColumnWidth] = useState(0);
  const [stageHeight, setStageHeight] = useState(0);
  useEffect(() => {
    if (!stage) return;
    const observer = new ResizeObserver(([entry]) => {
      setColumnWidth(Math.round(entry.contentRect.width));
      setStageHeight(Math.round(entry.contentRect.height));
    });
    observer.observe(stage);
    return () => observer.disconnect();
  }, [stage]);

  // One channel per run (code + reload): messages from other frames or older
  // runs are ignored, and all run state below is keyed by it.
  const channel = useMemo(() => `preview-${crypto.randomUUID()}`, [code, files, reloadKey]); // eslint-disable-line react-hooks/exhaustive-deps
  // What a run's localStorage starts from: the saved data as it is when the run
  // starts (a reload picks up what this page saved since), never mid-run.
  const saved = useMemo(() => storage?.saved ?? null, [channel]); // eslint-disable-line react-hooks/exhaustive-deps
  const storageRef = useRef(storage);
  useEffect(() => {
    storageRef.current = storage;
  });
  // "" during server render and hydration, the real origin right after: no hydration mismatch.
  const runtimeBase = useSyncExternalStore(noSubscribe, clientRuntimeBase, serverRuntimeBase);

  const htmlDoc = useMemo(
    () => (kind === "html" && runtimeBase ? buildHtmlPreview(code, channel, runtimeBase, saved, files) : null),
    [kind, code, channel, runtimeBase, saved, files],
  );
  const [compiled, setCompiled] = useState<{ key: string; doc?: string; error?: string } | null>(null);
  useEffect(() => {
    if (kind !== "react" || !runtimeBase) return;
    let cancelled = false;
    compileReactComponent(code, files).then((result) => {
      if (cancelled) return;
      setCompiled({
        key: channel,
        doc: result.code ? buildReactPreview({ ...result, code: result.code }, channel, runtimeBase, saved) : undefined,
        error: result.code ? undefined : (result.error ?? "The component couldn't be compiled."),
      });
    });
    return () => {
      cancelled = true;
    };
  }, [kind, code, files, channel, runtimeBase, saved]);
  const reactResult = compiled?.key === channel ? compiled : null;
  const doc = kind === "html" ? htmlDoc : (reactResult?.doc ?? null);

  const [frameState, setFrameState] = useState<FrameState>(() => freshFrame(channel));
  const frame = frameState.key === channel ? frameState : freshFrame(channel);
  const updateFrame = (change: (current: FrameState) => Partial<FrameState>) =>
    setFrameState((prev) => {
      const current = prev.key === channel ? prev : freshFrame(channel);
      return { ...current, ...change(current) };
    });

  const sendTheme = useCallback(() => {
    const theme = appThemeRef.current;
    if (theme) frameRef.current?.contentWindow?.postMessage({ channel, type: "theme", data: theme }, "*");
  }, [channel]);
  useEffect(() => {
    appThemeRef.current = appTheme;
    sendTheme();
  }, [sendTheme, appTheme]);

  // Messages from this preview's frame only: height, ready, errors.
  useEffect(() => {
    if (!doc) return;
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frameRef.current?.contentWindow) return;
      const data = event.data as { channel?: unknown; type?: unknown; data?: unknown } | null;
      if (!data || data.channel !== channel) return;
      if (data.type === "height" && typeof data.data === "number" && Number.isFinite(data.data)) {
        const height = Math.max(MIN_HEIGHT, Math.min(Math.round(data.data), 20_000));
        updateFrame(() => ({ height, fill: false }));
      } else if (data.type === "fill") {
        updateFrame(() => ({ fill: true }));
      } else if (data.type === "width" && typeof data.data === "number" && Number.isFinite(data.data)) {
        // Keep the widest seen: once the frame is widened to fit, it no longer overflows.
        const contentWidth = Math.round(data.data);
        updateFrame((c) => ({ contentWidth: Math.max(c.contentWidth, contentWidth) }));
      } else if (data.type === "blocked") {
        const info = (data.data as { host?: unknown; kind?: unknown } | null) ?? {};
        const host = String(info.host ?? "").slice(0, 120);
        const kind = String(info.kind ?? "");
        const cosmetic = COSMETIC_DIRECTIVE.test(kind) || FONT_HOSTS.test(host);
        const add = (list: string[]) => (list.includes(host) || list.length >= 8 ? list : [...list, host]);
        if (host) updateFrame((c) => (cosmetic ? { blockedAssets: add(c.blockedAssets) } : { blocked: add(c.blocked) }));
      } else if (data.type === "alive") {
        const seen = alives.current.channel === channel ? alives.current.count + 1 : 1;
        alives.current = { channel, count: seen };
        updateFrame(() => ({ alive: true }));
        sendTheme();
      } else if (data.type === "ready") {
        updateFrame(() => ({ ready: true, alive: true }));
        sendTheme();
      } else if (data.type === "environment") {
        const message = String((data.data as { message?: unknown } | null)?.message ?? "").slice(0, 300);
        if (message) updateFrame((c) => ({ notices: c.notices.includes(message) ? c.notices : [...c.notices, message] }));
      } else if (data.type === "storage" && saved) {
        // Only a run that was given saved data keeps it; anything else is ignored.
        const next = savedData(data.data);
        if (next) storageRef.current?.save(next);
      } else if (data.type === "error") {
        const message = String((data.data as { message?: unknown } | null)?.message ?? "Error").slice(0, 500);
        updateFrame((c) => ({
          errors: c.errors.includes(message) || c.errors.length >= MAX_ERRORS ? c.errors : [...c.errors, message],
        }));
      }
    };
    window.addEventListener("message", onMessage);
    const timer = window.setTimeout(() => updateFrame(() => ({ timedOut: true })), READY_TIMEOUT_MS);
    return () => {
      window.removeEventListener("message", onMessage);
      window.clearTimeout(timer);
    };
  }, [doc, channel, saved]); // eslint-disable-line react-hooks/exhaustive-deps

  // A thumbnail's picture: asked for once the page is loaded and settled with
  // nothing wrong (an error or blocked file cancels it), taken once per run.
  const onCaptureRef = useRef(onCapture);
  useEffect(() => {
    onCaptureRef.current = onCapture;
  });
  const capturable =
    thumbnail && !!onCapture && !!runtimeBase && frame.ready && !frame.errors.length && !frame.blocked.length && !navigatedAway;
  useEffect(() => {
    if (!capturable) return;
    let taken = false;
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frameRef.current?.contentWindow) return;
      const data = event.data as { channel?: unknown; type?: unknown; data?: unknown } | null;
      if (taken || !data || data.channel !== channel || data.type !== "capture") return;
      taken = true;
      // The page's own code shares the frame and could post this too: only a JPEG of a sane size is taken.
      const url = data.data;
      if (typeof url === "string" && url.startsWith(JPEG_DATA_URL) && url.length <= MAX_CAPTURE_CHARS) onCaptureRef.current?.(url);
    };
    window.addEventListener("message", onMessage);
    const { ratio, maxWidth, delayMs } = THUMBNAIL_CAPTURE;
    const timer = window.setTimeout(() => {
      const request = { ratio, maxWidth, src: `${runtimeBase}/lib/capture.js` };
      frameRef.current?.contentWindow?.postMessage({ channel, type: "capture", data: request }, "*");
    }, delayMs);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("message", onMessage);
    };
  }, [capturable, channel, runtimeBase]);

  const building = kind === "react" && !reactResult;
  // Blocked files usually explain a page that looks unstyled or does nothing:
  // say so plainly, as one problem the agent can fix.
  const blockedProblem = frame.blocked.length
    ? `The page tries to load files from the internet (${frame.blocked.join(", ")}), which the preview blocks for security. Rebuild it as one self-contained file: only the libraries the preview provides (${PREVIEW_LIBRARY_NAMES}), no other external scripts, stylesheets or data.`
    : null;
  // Images, media and web fonts from the internet only change the look: a
  // note, not a problem to fix.
  const notes = [
    ...frame.notices,
    ...(frame.blockedAssets.length
      ? [`Images, media or web fonts from the internet aren't loaded in the preview (${frame.blockedAssets.join(", ")}); the downloaded page shows them.`]
      : []),
  ];
  const errors = [
    ...(reactResult?.error ? [reactResult.error] : []),
    ...(blockedProblem ? [blockedProblem] : []),
    ...(navigatedAway
      ? [
          "The page tried to leave the preview (for example location.href set to a full web address), so the preview was reloaded. Switch pages in place instead: hash links like #/menu, location.hash, or updating the page with JavaScript.",
        ]
      : []),
    ...frame.errors,
  ];
  const failed = Boolean(reactResult?.error) || (frame.timedOut && !frame.ready && !frame.alive);
  const height = frame.height;

  const download = () => {
    const url = URL.createObjectURL(downloadableHtml(code));
    const link = document.createElement("a");
    link.href = url;
    link.download = "preview.html";
    link.click();
    URL.revokeObjectURL(url);
  };

  const askToFix = () => {
    const text = `The live preview shows ${errors.length === 1 ? "this error" : "these errors"}:\n${errors
      .map((e) => `- ${e}`)
      .join("\n")}\nPlease fix the code.`;
    window.dispatchEvent(new CustomEvent(COMPOSE_EVENT, { detail: text }));
  };

  const label = kind === "react" ? "React" : "HTML";
  const layout = previewFrameLayout({
    columnWidth,
    height,
    // A thumbnail is always a desktop-width page scaled down, a full-height (fill) one too.
    fill: frame.fill && !thumbnail,
    // A thumbnail shows the page as a desktop browser would, scaled down to the card.
    contentWidth: thumbnail ? Math.max(frame.contentWidth, PREVIEW_SIZES.desktopWidth) : frame.contentWidth,
    fullscreenHeight: fullscreen || embedded ? stageHeight : undefined,
  });

  const actions = (
    <BlockActions
      label={`Live preview · ${label}`}
      fullscreen={fullscreen}
      onExpand={() => setFullscreen((v) => !v)}
      items={[
        mode === "preview"
          ? { label: "View code", icon: CodeXml, onClick: () => setMode("code") }
          : { label: "View preview", icon: Play, onClick: () => setMode("preview") },
        mode === "preview" && { label: "Reload preview", icon: RotateCw, onClick: () => setReloadKey((k) => k + 1) },
        { label: "Copy code", icon: Copy, onClick: () => copyText(code, "Code") },
        kind === "html" && { label: "Download as HTML", icon: Download, onClick: download },
      ]}
    />
  );

  return (
    // No header on the block itself: its actions sit under it (see BlockActions),
    // or form the header of the full-screen layer. The iframe's parents never
    // change, so switching to full screen keeps the running page.
    <div className={embedded ? "h-full" : "group/block mb-3 last:mb-0"} aria-hidden={thumbnail || undefined}>
    {!fullscreen && !embedded && actions}
    <div
      role={fullscreen ? "dialog" : undefined}
      aria-modal={fullscreen || undefined}
      aria-label={fullscreen ? `Live preview (${label}), full screen` : `Live preview (${label})`}
      className={cn(
        "overflow-hidden font-sans text-sm leading-normal",
        fullscreen ? FULLSCREEN_CLASS : embedded ? "flex h-full min-h-0 flex-col" : "rounded-xl",
        thumbnail && "pointer-events-none select-none",
      )}
    >
      {fullscreen && actions}
      {mode === "code" ? (
        <div className={cn(fullscreen && "min-h-0 flex-1 overflow-auto bg-card p-3")}>
          <CodeBlock language={language} code={code} />
        </div>
      ) : (
        <div className={cn((fullscreen || embedded) && "flex min-h-0 flex-1 flex-col")}>
          {doc && (
            // A wide or full-screen page is laid out at its own (desktop) size
            // and scaled down to the column, so it shows whole, never clipped.
            <div
              ref={setStage}
              className={cn("overflow-hidden", (fullscreen || embedded) && "min-h-0 flex-1")}
              style={fullscreen || embedded ? undefined : { height: layout.displayHeight }}
            >
              <iframe
                key={reloadKey}
                ref={frameRef}
                title={`Live preview (${label})`}
                srcDoc={doc}
                // Scripts run, but in an opaque origin: no access to the app, its
                // cookies or storage, no popups and no navigation.
                sandbox="allow-scripts allow-forms"
                referrerPolicy="no-referrer"
                tabIndex={thumbnail ? -1 : undefined}
                onLoad={() => {
                  const seen = loads.current.key === reloadKey ? loads.current.count + 1 : 1;
                  loads.current = { key: reloadKey, count: seen };
                  if (seen < 2) return;
                  const run = channel;
                  window.clearTimeout(leaveCheck.current);
                  leaveCheck.current = window.setTimeout(() => {
                    const ours = alives.current.channel === run ? alives.current.count : 0;
                    if (ours >= seen) return; // our page loaded again (e.g. location.reload())
                    setNavigatedAway(true);
                    setReloadKey((k) => k + 1);
                  }, NAVIGATION_CHECK_MS);
                }}
                // Transparent: a page that leaves its background unset sits on the
                // chat itself (as in Claude), its text following the app's theme
                // (lib/code-preview.ts previewColorScheme); a page with its own
                // background shows that.
                className="block border-0 bg-transparent"
                style={{
                  width: layout.frameWidth ?? "100%",
                  height: layout.frameHeight,
                  transform: layout.scale !== 1 ? `scale(${layout.scale})` : undefined,
                  transformOrigin: "0 0",
                  colorScheme: resolvedTheme === "dark" ? "dark" : "light",
                }}
              />
            </div>
          )}
          {building && (
            <div className="flex h-40 animate-pulse items-center justify-center gap-2 text-xs text-muted-foreground">
              <AppWindow className="size-4" /> Preparing preview…
            </div>
          )}
          {!thumbnail && notes.length > 0 && errors.length === 0 && !failed && (
            <div role="status" className="mt-2 flex flex-col gap-1 rounded-lg bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
              {notes.map((note) => (
                <p key={note} className="break-words">
                  {note}
                </p>
              ))}
            </div>
          )}
          {!thumbnail && (errors.length > 0 || failed) && (
            <div role="alert" className="mt-2 flex flex-col gap-2 rounded-lg bg-destructive/5 px-3 py-2 text-xs">
              <p className="flex items-center gap-1.5 font-medium text-destructive">
                <TriangleAlert className="size-3.5 shrink-0" />
                {errors.length ? "The preview reported a problem" : "The preview didn't finish loading"}
              </p>
              {errors.map((e) => (
                <p key={e} className="font-mono break-words text-muted-foreground">
                  {e}
                </p>
              ))}
              {errors.length > 0 && canAskToFix && (
                <Button variant="outline" size="xs" className="self-start" onClick={askToFix}>
                  Ask the agent to fix it
                </Button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
    </div>
  );
}
