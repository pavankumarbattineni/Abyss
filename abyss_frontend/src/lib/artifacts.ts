import { parseAsInteger, parseAsString, useQueryStates } from "nuqs";

import type { ArtifactType } from "@/types";
import type { PreviewKind } from "./code-preview";

export const ARTIFACT_TYPE_LABELS: Record<ArtifactType, string> = {
  html: "Web page",
  react: "React component",
  markdown: "Document",
};

/** How each type is shown as code, and saved. */
const CODE: Record<ArtifactType, { language: string; extension: string; mime: string }> = {
  html: { language: "html", extension: "html", mime: "text/html" },
  react: { language: "jsx", extension: "jsx", mime: "text/javascript" },
  markdown: { language: "markdown", extension: "md", mime: "text/markdown" },
};

export const artifactLanguage = (type: ArtifactType) => CODE[type].language;

/** The live-preview kind of a page or component; null for a document (rendered as Markdown). */
export const artifactPreviewKind = (type: ArtifactType): PreviewKind | null =>
  type === "html" ? "html" : type === "react" ? "react" : null;

/** "Pricing page" + html -> pricing-page.html */
export function artifactFile(title: string, type: ArtifactType, content: string): { name: string; blob: Blob } {
  const slug = title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "artifact";
  return { name: `${slug}.${CODE[type].extension}`, blob: new Blob([content], { type: CODE[type].mime }) };
}

/** React Query keys, so lists, details and contents refresh together. */
export const artifactKeys = {
  all: ["artifacts"] as const,
  list: (query: object) => ["artifacts", "list", query] as const,
  detail: (id: string) => ["artifacts", "detail", id] as const,
  // A version never changes once its answer ends: cached for good (an artifact save refetches it).
  version: (id: string, version: number) => ["artifacts", "version", id, version] as const,
};

/**
 * The artifact viewer, opened from any card through the URL
 * (?artifact=<id>&v=<version>): it opens over the current page, beside the
 * sidebar, without leaving it; Back closes it, and the link opens it directly.
 */
export function useArtifactViewer() {
  const [state, setState] = useQueryStates({ artifact: parseAsString, v: parseAsInteger });
  return {
    artifactId: state.artifact,
    version: state.v,
    open: (artifactId: string, version?: number) => setState({ artifact: artifactId, v: version ?? null }),
    showVersion: (version: number) => setState({ v: version }),
    close: () => setState({ artifact: null, v: null }),
  };
}
