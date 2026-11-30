/**
 * Getting a model-written Mermaid diagram drawn, whatever slip it contains.
 *
 * Instead of one rule per mistake, every diagram goes through a ladder of
 * generic repairs, each tried with Mermaid's own parser: the first version
 * that parses is drawn. If none does, the lines the parser reports are left
 * out one by one (up to MAX_DROPPED) and the rest is drawn, with a note.
 * Only if that also fails is the diagram shown as code.
 *
 * The parser is passed in (`parse`), so this module has no Mermaid import and
 * can be checked at build time with the real parser.
 */
import { cleanMermaidSource } from "./mermaid-source";

export const MAX_DROPPED = 5;

/** Typography models carry over from prose: curly quotes, odd spaces, long dashes in arrows. */
export function plainTypography(source: string): string {
  return source
    .replace(/[“”„‟″]/g, '"')
    .replace(/[‘’‚‛′]/g, "'")
    .replace(/[   ]/g, " ")
    .replace(/[​-‍﻿]/g, "")
    .replace(/[–—―]+>/g, "-->")
    .replace(/<[–—―]+/g, "<--")
    .replace(/\s*[→⟶➔➜⇒]\s*/g, " --> ");
}

// Diagram keywords models write in a form Mermaid doesn't accept.
const HEADER_ALIASES: Record<string, string> = {
  sankey: "sankey-beta",
  xychart: "xychart-beta",
  "block-diagram": "block-beta",
  block: "block-beta",
  packet: "packet-beta",
  architecture: "architecture-beta",
  radar: "radar-beta",
};

/** The diagram's first line made one Mermaid knows; stray "mermaid"/fence lines removed. */
export function plainHeader(source: string): string {
  const lines = source.split("\n").filter((l) => !/^\s*(```.*|mermaid)\s*$/i.test(l));
  const first = lines.findIndex((l) => l.trim() && !l.trim().startsWith("%%"));
  if (first < 0) return lines.join("\n");
  const [word, ...rest] = lines[first].trim().split(/\s+/);
  const key = word.toLowerCase();
  if (HEADER_ALIASES[key]) lines[first] = [HEADER_ALIASES[key], ...rest].join(" ");
  else if ((key === "graph" || key === "flowchart") && rest.length === 0) lines[first] = `${word} TD`;
  return lines.join("\n");
}

/** Flowchart labels quoted whether or not they need it (always valid for [..] and {..}). */
export function quoteAllLabels(source: string): string {
  if (!/^\s*(graph|flowchart)\b/m.test(source)) return source;
  return source
    .replace(/([\w-]+)\[(?![[(/\\"])([^[\]"]+?)\](?!\])/g, (_m, id, label) => `${id}["${label.trim().replace(/"/g, "#quot;")}"]`)
    .replace(/([\w-]+)\{(?![{"])([^{}"]+)\}/g, (_m, id, label) => `${id}{"${label.trim().replace(/"/g, "#quot;")}"}`);
}

/** The versions to try, most faithful first, each one only once. */
export function mermaidCandidates(source: string): string[] {
  const original = source.trim();
  const cleaned = cleanMermaidSource(original);
  const typed = plainTypography(cleaned);
  const headed = plainHeader(typed);
  return [...new Set([cleaned, original, typed, headed, quoteAllLabels(headed)])];
}

/** The 1-based line a Mermaid error points at, if it names one. */
function errorLine(err: unknown): number | null {
  const m = /\bline (\d+)/i.exec(err instanceof Error ? err.message : String(err));
  return m ? Number(m[1]) : null;
}

export interface Drawable {
  source: string;
  /** Lines left out because they couldn't be drawn (0 when the whole diagram was). */
  dropped: number;
}

/** The version of `source` Mermaid can draw, or null if even the last resort fails. */
export async function drawableMermaid(source: string, parse: (s: string) => Promise<unknown>): Promise<Drawable | null> {
  const candidates = mermaidCandidates(source);
  for (const candidate of candidates) {
    try {
      await parse(candidate);
      return { source: candidate, dropped: 0 };
    } catch {
      // try the next repair
    }
  }
  // Last resort: leave out the lines the parser reports, keep the rest.
  let lines = candidates[candidates.length - 1].split("\n");
  for (let dropped = 1; dropped <= MAX_DROPPED; dropped++) {
    let line: number | null = null;
    try {
      await parse(lines.join("\n"));
      return { source: lines.join("\n"), dropped: dropped - 1 };
    } catch (err) {
      line = errorLine(err);
    }
    const first = lines.findIndex((l) => l.trim() && !l.trim().startsWith("%%"));
    if (!line || line - 1 <= first || line > lines.length) return null; // never drop the diagram type
    lines = lines.filter((_, i) => i !== line - 1);
  }
  try {
    await parse(lines.join("\n"));
    return { source: lines.join("\n"), dropped: MAX_DROPPED };
  } catch {
    return null;
  }
}
