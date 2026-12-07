/**
 * Images written one after another become one gallery.
 *
 * A model sometimes shows several pictures as separate blocks -- a ```visual
 * image block per picture, or Markdown images (`![alt](src)`) -- with nothing
 * but blank lines between them. Each would render on its own, stacked down the
 * answer, often with the same picture twice. A run of two or more such images
 * becomes one image block with an `images` list, which renders as a gallery;
 * a picture already in the run (same address) is left out.
 *
 * Only images the gallery accepts are merged (Wikimedia or the image proxy, as
 * the image schema requires); anything else ends the run and stays as written.
 * Applied when rendering, so older answers and the live stream get it too.
 */
import { MAX_IMAGES } from "./image-layout";
import { PROXIED_IMAGE, WIKIMEDIA_IMAGE } from "./schemas";

type Image = Record<string, unknown> & { src: string };
interface Piece {
  start: number;
  end: number;
  images: Image[];
  title?: string;
}

// Lines may end in \r\n as well as \n.
const VISUAL_BLOCK = /^```visual[ \t]*\r?\n([\s\S]*?)\r?\n```[ \t]*\r?$/gm;
const MARKDOWN_IMAGE = /^[ \t]*!\[([^\]\n]*)\]\(\s*(\S+?)(?:\s+"[^"\n]*")?\s*\)[ \t]*\r?$/gm;

const accepted = (src: unknown): src is string =>
  typeof src === "string" && (WIKIMEDIA_IMAGE.test(src.trim()) || PROXIED_IMAGE.test(src.trim()));

/** The images of one ```visual block, or null if it isn't an image block. */
function blockImages(json: string): { images: Image[]; title?: string } | null {
  let value: unknown;
  try {
    value = JSON.parse(json);
  } catch {
    return null;
  }
  const v = value as Record<string, unknown> | null;
  if (!v || typeof v !== "object" || v.format !== "image") return null;
  const title = typeof v.title === "string" ? v.title : undefined;
  if (Array.isArray(v.images)) {
    const images = v.images.filter((i): i is Image => !!i && typeof i === "object" && accepted((i as Image).src));
    return images.length === v.images.length && images.length ? { images, title } : null;
  }
  if (!accepted(v.src)) return null;
  const one = Object.fromEntries(Object.entries(v).filter(([key]) => key !== "format" && key !== "title"));
  return { images: [one as Image], title };
}

/** Every image-only piece of the text, in order. */
function pieces(text: string): Piece[] {
  const found: Piece[] = [];
  for (const m of text.matchAll(VISUAL_BLOCK)) {
    const got = blockImages(m[1]);
    if (got) found.push({ start: m.index!, end: m.index! + m[0].length, ...got });
  }
  for (const m of text.matchAll(MARKDOWN_IMAGE)) {
    if (!accepted(m[2])) continue;
    const alt = m[1].trim();
    found.push({ start: m.index!, end: m.index! + m[0].length, images: [{ src: m[2].trim(), ...(alt ? { alt } : {}) }] });
  }
  return found.sort((a, b) => a.start - b.start);
}

export function mergeImageRuns(text: string): string {
  if (!text.includes("```visual") && !text.includes("![")) return text;
  const all = pieces(text);
  if (all.length < 2) return text;
  // Runs of pieces with only whitespace between them.
  const runs: Piece[][] = [];
  for (const piece of all) {
    const run = runs.at(-1);
    const last = run?.at(-1);
    if (run && last && !text.slice(last.end, piece.start).trim()) run.push(piece);
    else runs.push([piece]);
  }
  let out = "";
  let at = 0;
  for (const run of runs) {
    if (run.length < 2) continue;
    // One entry per picture, in first-seen order, with the details of every copy (a credit, a caption).
    const bySrc = new Map<string, Image>();
    for (const image of run.flatMap((p) => p.images)) {
      const key = image.src.trim();
      bySrc.set(key, { ...image, ...bySrc.get(key) });
    }
    const images = [...bySrc.values()];
    const title = run.find((p) => p.title)?.title;
    const block = { format: "image", ...(title ? { title } : {}), images: images.slice(0, MAX_IMAGES) };
    out += text.slice(at, run[0].start) + "```visual\n" + JSON.stringify(block) + "\n```";
    at = run.at(-1)!.end;
  }
  return out + text.slice(at);
}
