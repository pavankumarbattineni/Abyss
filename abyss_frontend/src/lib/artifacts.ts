import { useMemo } from "react";
import { usePathname } from "next/navigation";
import { parseAsInteger, parseAsString, useQueryStates } from "nuqs";

import { useMediaQuery } from "@/hooks/use-media-query";
import { type SpreadsheetData, spreadsheetSchema } from "@/lib/visuals/schemas";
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
  // Its code is the workbook's JSON; its download is the .xlsx (workbookBlob).
  spreadsheet: { language: "json", extension: "json", mime: "application/json" },
};

export const artifactLanguage = (type: ArtifactType) => CODE[type].language;

/** The live-preview kind of a page or component; null for a document (rendered as Markdown). */
export const artifactPreviewKind = (type: ArtifactType): PreviewKind | null =>
  type === "html" ? "html" : type === "react" ? "react" : null;

/**
 * A spreadsheet artifact's workbook, read with the chat spreadsheet block's
 * rules (sheet names made Excel-safe, rows padded to their columns); null when
 * its JSON can't be read. The file is named after the workbook, else the artifact.
 */
export function parseWorkbook(content: string, title: string): SpreadsheetData | null {
  let json: unknown;
  try {
    json = JSON.parse(content);
  } catch {
    return null;
  }
  if (!json || typeof json !== "object" || Array.isArray(json)) return null;
  const parsed = spreadsheetSchema.safeParse({ ...json, format: "spreadsheet", title });
  return parsed.success ? parsed.data : null;
}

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

/** From this width a chat page has room for the open artifact beside it (Tailwind's `xl`). */
export const ARTIFACT_BESIDE_QUERY = "(min-width: 1280px)";

/** An agent's chat: a new one (/agents/<id>) or a thread (/agents/<id>/threads/<threadId>). */
const CHAT_PATH = /^\/agents\/(?!create$)[^/]+(?:\/threads\/([^/]+))?\/?$/;

/**
 * Whether the open artifact sits beside the chat (a chat page on a wide
 * screen) rather than over the page, and the thread of that chat (null for a
 * new one). Shared by the viewer and the chat page, so they agree.
 */
export function useArtifactBesideChat(): { beside: boolean; threadId: string | null } {
  const { artifactId } = useArtifactViewer();
  const pathname = usePathname();
  const wide = useMediaQuery(ARTIFACT_BESIDE_QUERY);
  const chat = CHAT_PATH.exec(pathname ?? "");
  return { beside: !!artifactId && !!chat && wide, threadId: chat?.[1] ?? null };
}
