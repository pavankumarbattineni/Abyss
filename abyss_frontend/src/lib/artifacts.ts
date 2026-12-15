import { useMemo } from "react";
import { type QueryClient, useQuery } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import { parseAsInteger, parseAsString, useQueryState, useQueryStates } from "nuqs";

import { useMediaQuery } from "@/hooks/use-media-query";
import { fileBase } from "@/lib/visuals/spreadsheet";
import { type ComputedWorkbook, computeWorkbook, readWorkbook, workbookXlsx } from "@/lib/visuals/workbook";
import { artifactService } from "@/services";
import { downloadBlob } from "@/utils/download";
import type { ArtifactType } from "@/types";
import { ENTRY_FILES, type PreviewKind, type ProjectFiles } from "./code-preview";

export const ARTIFACT_TYPE_LABELS: Record<ArtifactType, string> = {
  html: "Web page",
  react: "React component",
  markdown: "Document",
  spreadsheet: "Spreadsheet",
};

/** How each type is shown as code, and saved. */
const CODE: Record<ArtifactType, { language: string; extension: string; mime: string }> = {
  html: { language: "html", extension: "html", mime: "text/html" },
  react: { language: "jsx", extension: "jsx", mime: "text/javascript" },
  markdown: { language: "markdown", extension: "md", mime: "text/markdown" },
  // Its code is the workbook's JSON; its download is the .xlsx (workbookXlsx).
  spreadsheet: { language: "json", extension: "json", mime: "application/json" },
};

export const artifactLanguage = (type: ArtifactType) => CODE[type].language;

/** The live-preview kind of a page or component; null for a document (rendered as Markdown). */
export const artifactPreviewKind = (type: ArtifactType): PreviewKind | null =>
  type === "html" ? "html" : type === "react" ? "react" : null;


const slugOf = (title: string) => title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "artifact";

/** "Pricing page" + html -> pricing-page.html */
export function artifactFile(title: string, type: ArtifactType, content: string): { name: string; blob: Blob } {
  return { name: `${slugOf(title)}.${CODE[type].extension}`, blob: new Blob([content], { type: CODE[type].mime }) };
}

/** The entry file's name of a page or component in several files (index.html, App.jsx). */
export const artifactEntryFile = (type: ArtifactType) => (type === "html" || type === "react" ? ENTRY_FILES[type] : "");

/** A page or component in several files as a ZIP of them: "Pricing page" -> pricing-page.zip. */
export async function artifactZip(title: string, type: ArtifactType, entry: string, files: ProjectFiles) {
  const { strToU8, zipSync } = await import("fflate");
  const all: Record<string, Uint8Array> = { [artifactEntryFile(type)]: strToU8(entry) };
  for (const [path, text] of Object.entries(files)) all[path] = strToU8(text);
  return { name: `${slugOf(title)}.zip`, blob: new Blob([zipSync(all)], { type: "application/zip" }) };
}

const FILE_LANGUAGES: Record<string, string> = {
  css: "css", js: "javascript", jsx: "jsx", ts: "typescript", tsx: "tsx", json: "json", svg: "xml", html: "html",
};

/** How one of an artifact's files is shown as code, by its extension. */
export const fileLanguage = (path: string) => FILE_LANGUAGES[path.split(".").pop()?.toLowerCase() ?? ""] ?? "text";

/** React Query keys, so lists, details and contents refresh together. */
export const artifactKeys = {
  all: ["artifacts"] as const,
  list: (query: object) => ["artifacts", "list", query] as const,
  detail: (id: string) => ["artifacts", "detail", id] as const,
  // A version never changes once its answer ends: cached for good (an artifact save refetches it).
  version: (id: string, version: number) => ["artifacts", "version", id, version] as const,
  // A page's saved data (its localStorage), shared by all its versions.
  data: (id: string) => ["artifacts", "data", id] as const,
};

/**
 * A spreadsheet version's workbook with its formulas worked out (null when its
 * JSON can't be read as one), shared by its card and the viewer: worked out once.
 */
export function useComputedWorkbook(id: string, version: number | undefined, content: string | undefined) {
  return useQuery({
    ...workbookQuery(id, version ?? 0, content ?? ""),
    enabled: version !== undefined && content !== undefined,
  });
}

const workbookQuery = (id: string, version: number, content: string) => ({
  queryKey: [...artifactKeys.version(id, version), "workbook"],
  queryFn: async () => {
    const book = readWorkbook(content);
    return book ? computeWorkbook(book) : null;
  },
  staleTime: Infinity,
});

/** Saves a workbook as its .xlsx, named after the workbook, else the artifact. */
export async function downloadWorkbook(book: ComputedWorkbook, title: string) {
  downloadBlob(await workbookXlsx(book), `${fileBase(book.filename ?? title)}.xlsx`);
}

/**
 * Saves a spreadsheet version as .xlsx without opening it (a chat card's
 * Download): its content and workbook come from the cache when already there.
 */
export async function downloadWorkbookVersion(queryClient: QueryClient, id: string, version: number, title: string) {
  const content = await queryClient.fetchQuery({
    queryKey: artifactKeys.version(id, version),
    queryFn: () => artifactService.getVersion(id, version),
    staleTime: Infinity,
  });
  const book = await queryClient.fetchQuery(workbookQuery(id, version, content.content));
  if (!book) throw new Error("This version can't be read as a workbook.");
  await downloadWorkbook(book, title);
}

/**
 * The artifact viewer, opened from any card through the URL
 * (?artifact=<id>&v=<version>): it opens over the current page, beside the
 * sidebar, without leaving it; Back closes it, and the link opens it directly.
 */
export function useArtifactViewer() {
  const [state, setState] = useQueryStates({ artifact: parseAsString, v: parseAsInteger });
  // Stable across renders (setState is), so effects can depend on them.
  const actions = useMemo(
    () => ({
      open: (artifactId: string, version?: number) => setState({ artifact: artifactId, v: version ?? null }),
      showVersion: (version: number) => setState({ v: version }),
      /** Show the current version, and keep following it as new ones are written. */
      followLatest: () => setState({ v: null }),
      close: () => setState({ artifact: null, v: null }),
    }),
    [setState],
  );
  return { artifactId: state.artifact, version: state.v, ...actions };
}

/**
 * The artifact a new chat was opened for because its own thread was deleted
 * (?attach=<id>, "Open in a new chat"): nothing is created until the chat's
 * first message, whose new thread the artifact moves to. Apart from ?artifact=, so it
 * still counts once the viewer is closed (on a phone it covers the chat).
 */
export function useArtifactToAttach(): string | null {
  return useQueryState("attach", parseAsString)[0];
}

/** From this width a chat page has room for the open artifact beside it (Tailwind's `xl`). */
export const ARTIFACT_BESIDE_QUERY = "(min-width: 1280px)";

/** An agent's chat: a new one (/agents/<id>) or a thread (/agents/<id>/threads/<threadId>). */
const CHAT_PATH = /^\/agents\/(?!create$)[^/]+(?:\/threads\/([^/]+))?\/?$/;

/**
 * Whether the open artifact sits beside the chat (a chat page on a wide
 * screen) rather than over the page, and the thread of that chat (null for a
 * new one). Shared by the viewer and the chat page, so they agree.
 * `withArtifact` adds the artifact beside the chat to another chat's path, so
 * moving between threads keeps it open; without one the path stays as it is.
 */
export function useArtifactBesideChat(): {
  beside: boolean;
  threadId: string | null;
  withArtifact: (path: string) => string;
} {
  const { artifactId, version } = useArtifactViewer();
  const pathname = usePathname();
  const wide = useMediaQuery(ARTIFACT_BESIDE_QUERY);
  const chat = CHAT_PATH.exec(pathname ?? "");
  const beside = !!artifactId && !!chat && wide;
  const withArtifact = (path: string) =>
    beside
      ? `${path}${path.includes("?") ? "&" : "?"}artifact=${encodeURIComponent(artifactId)}${version ? `&v=${version}` : ""}`
      : path;
  return { beside, threadId: chat?.[1] ?? null, withArtifact };
}
