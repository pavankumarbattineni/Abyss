/**
 * How an image block lays out its pictures: chosen from how many there are,
 * and from the model's `layout` hint where a count can't tell what the answer
 * means (lib/visuals/schemas.ts; components/visuals/image.tsx draws them).
 *
 *   1           single   the whole picture, its caption and credit
 *   2           pair     two equal tiles side by side
 *   3           trio     three tiles in a row, no scrolling
 *   4-8         row      a row that scrolls sideways, three in view
 *   "hero"      hero     one large picture and two stacked beside it, "+N" for the rest
 *   9+, "gallery" gallery two columns (three when wide), the first six, then "Show all"
 *   "list"      list     each picture beside its name and a line of text
 *
 * A gallery is for answers that are the pictures ("show me 25 images of...");
 * a scrolling row keeps pictures that support the text from taking it over.
 * A hint that doesn't fit the count is ignored (a "hero" of two is a pair).
 */
export type ImageLayoutHint = "row" | "hero" | "gallery" | "list";
export type ImageLayout = "single" | "pair" | "trio" | "row" | "hero" | "gallery" | "list";

/** Most images one block shows (a gallery); more are left out. */
export const MAX_IMAGES = 30;
/** A gallery's pictures shown before "Show all". */
export const GALLERY_PREVIEW = 6;
/** From this many, pictures make a gallery even without the hint. */
export const GALLERY_FROM = 9;

export function imageLayout(count: number, hint?: ImageLayoutHint): ImageLayout {
  if (hint === "list") return "list";
  if (count <= 1) return "single";
  if (count === 2) return "pair";
  if (count === 3) return "trio";
  if (hint === "gallery" || count >= GALLERY_FROM) return "gallery";
  if (hint === "hero") return "hero";
  return "row";
}

/**
 * A sharper copy of a Wikimedia thumbnail for the full-size viewer (the chat's
 * tiles load the 800px one search_images returned): the same file at 1280px,
 * one of Wikimedia's standard sizes. Null when there is none to ask for -- not
 * a Wikimedia thumbnail, or already that large. A file smaller than that fails
 * to load and the viewer falls back to the thumbnail.
 */
export function largerImage(src: string): string | null {
  const match = /^(https:\/\/upload\.wikimedia\.org\/.+\/thumb\/.+\/)(\d+)px-([^/]+)$/.exec(src);
  if (!match || Number(match[2]) >= 1280) return null;
  return `${match[1]}1280px-${match[3]}`;
}
