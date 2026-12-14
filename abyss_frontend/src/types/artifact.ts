/**
 * html: a web page; react: a component (export default); markdown: a document;
 * spreadsheet: an Excel workbook, stored as JSON (lib/visuals/workbook.ts readWorkbook).
 */
export type ArtifactType = "html" | "react" | "markdown" | "spreadsheet";

/** An artifact as listed on cards: no content, except a document's opening lines. */
export interface ArtifactSummary {
  id: string;
  title: string;
  type: ArtifactType;
  agent_id: string;
  agent_name: string;
  thread_id: string;
  current_version: number;
  size: number;
  excerpt: string | null;
  /** The version the stored thumbnail shows (a page or component), if any. */
  thumbnail_version?: number | null;
  created_at: string;
  updated_at: string;
}

export interface ArtifactListResponse {
  items: ArtifactSummary[];
  /** Pass back as `cursor` for the next page; null when there is no more. */
  next_cursor: string | null;
}

export interface ArtifactListQuery {
  agent_id?: string;
  type?: ArtifactType;
  q?: string;
  cursor?: string;
  limit?: number;
}

export interface ArtifactVersionInfo {
  version: number;
  note: string | null;
  size: number;
  created_at: string;
}

/** An artifact with its versions (newest first), without content. */
export interface ArtifactDetail {
  id: string;
  title: string;
  type: ArtifactType;
  agent_id: string;
  thread_id: string;
  /** Its thread was deleted: "Open the chat" starts a new one (artifactService.openInChat). */
  thread_deleted: boolean;
  current_version: number;
  created_at: string;
  updated_at: string;
  versions: ArtifactVersionInfo[];
}

export interface ArtifactContent {
  version: number;
  /** The whole artifact, or the entry file (index.html, App.jsx) of one in several files. */
  content: string;
  /** A page or component in several files: its other files, path -> text. */
  files?: Record<string, string> | null;
  note: string | null;
  size: number;
  created_at: string;
}

/** What an artifact tool returns (and its step in the chat carries): the card's data. */
export interface ArtifactRef {
  artifact_id: string;
  title: string;
  type: ArtifactType;
  version: number;
  note: string;
}
