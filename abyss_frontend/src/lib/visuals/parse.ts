/**
 * Turning a ```visual block's source into validated data for its renderer.
 */
import { jsonrepair } from "jsonrepair";

import { VISUAL_SCHEMAS, type VisualData, type VisualFormatName } from "./schemas";

export const VISUAL_LANGUAGE = "visual";

export type ParsedVisual =
  /** adaptedFrom: the format the model named, when the data was drawn as another that fits it. */
  | { ok: true; format: VisualFormatName; data: VisualData; adaptedFrom?: string }
  /** value: the parsed spec when it is JSON but no format fits it (shown as data instead). */
  | { ok: false; format: VisualFormatName | null; errors: string[]; value?: unknown };

export function isVisualFormat(name: unknown): name is VisualFormatName {
  return typeof name === "string" && Object.hasOwn(VISUAL_SCHEMAS, name);
}

/** The format named in a (possibly still streaming) source, for the placeholder. */
export function sniffFormat(source: string): VisualFormatName | null {
  const match = /"format"\s*:\s*"([a-z-]+)"/.exec(source);
  return match && isVisualFormat(match[1]) ? match[1] : null;
}

/** Small models' usual JSON slips: a stray fence, trailing commas, smart quotes.
 * Valid JSON is taken as it is: the repairs run only if it doesn't parse, since
 * they would break text inside strings (`says “Actively hiring.”`, `"a, ]"`). */
function lenientJson(source: string): unknown {
  const unfenced = source
    .trim()
    .replace(/^```[\w-]*\s*/, "")
    .replace(/```\s*$/, "");
  try {
    return JSON.parse(unfenced);
  } catch {
    // not valid as written: try the repairs below
  }
  const cleaned = unfenced.replace(/[“”]/g, '"').replace(/,\s*([}\]])/g, "$1");
  try {
    return JSON.parse(cleaned);
  } catch (err) {
    // A small header object then a list -- {"format":"image"} followed by
    // search results -- is one visual: the list goes under "images".
    const split = /^(\{[^{}]*\})\s*(\[[\s\S]*\])$/.exec(cleaned);
    if (split) return { ...JSON.parse(split[1]), images: JSON.parse(split[2]) };
    // Anything else a model writes wrongly -- missing or extra commas, quotes,
    // comments, text around the JSON, a cut-off ending -- is repaired by a
    // general JSON repairer rather than one rule per slip.
    try {
      return JSON.parse(jsonrepair(unfenced));
    } catch {
      throw err;
    }
  }
}

/** True for a ```json block that is really a visual (the model used the wrong fence). */
export function looksLikeVisualJson(source: string): boolean {
  const format = sniffFormat(source);
  if (!format) return false;
  try {
    const value = lenientJson(source) as { format?: unknown } | null;
    return isVisualFormat(value?.format);
  } catch {
    return false;
  }
}

/** search_images results pasted as they came (an image object, or a list of
 * them, without "format") are an image visual: wrap them as one. */
function asBareImages(value: unknown): unknown {
  const isImage = (v: unknown) => !!v && typeof v === "object" && !("format" in v) && typeof (v as { src?: unknown }).src === "string";
  if (Array.isArray(value) && value.length > 0 && value.every(isImage)) return { format: "image", images: value };
  if (isImage(value)) return { format: "image", images: [value] };
  const v = value as Record<string, unknown> | null;
  if (v && v.format === "image" && !v.images && !v.src) {
    // The image list under another name ("items", "queries"...): whichever list holds images.
    const key = Object.keys(v).find((k) => Array.isArray(v[k]) && (v[k] as unknown[]).length > 0 && (v[k] as unknown[]).every(isImage));
    if (key) return { ...v, images: v[key] };
  }
  return value;
}

type Spec = Record<string, unknown>;

/** Every text value inside a spec (its words), for comparing what a format keeps. */
function texts(value: unknown, out: Set<string> = new Set()): Set<string> {
  if (typeof value === "string" || (typeof value === "number" && Number.isFinite(value))) {
    if (String(value).trim()) out.add(String(value).trim());
  } else if (Array.isArray(value)) {
    value.forEach((v) => texts(v, out));
  } else if (value && typeof value === "object") {
    for (const [key, v] of Object.entries(value)) if (key !== "format") texts(v, out);
  }
  return out;
}

/** The spec validated as `format`, after two kinds of repair:
 * - a single list under another name is moved to the list the format requires
 *   ("items" for a timeline's "events");
 * - list items that are broken (a stray string among objects, a cut-off entry)
 *   are left out, the rest kept. */
function fit(spec: Spec, format: VisualFormatName) {
  let candidate: Spec = { ...spec, format };
  for (let attempt = 0; attempt < 3; attempt++) {
    const result = VISUAL_SCHEMAS[format].safeParse(candidate);
    if (result.success) return result;
    const issues = result.error.issues;
    const missing = issues.find(
      (i) => i.path.length === 1 && typeof i.path[0] === "string" && candidate[i.path[0] as string] === undefined,
    );
    const lists = Object.keys(candidate).filter((k) => Array.isArray(candidate[k]));
    if (missing && lists.length === 1) {
      const { [lists[0]]: list, ...rest } = candidate;
      candidate = { ...rest, [missing.path[0] as string]: list };
      continue;
    }
    // Every problem sits inside items of top-level lists: drop those items.
    const bad = new Map<string, Set<number>>();
    for (const i of issues) {
      const [key, index] = i.path;
      if (typeof key !== "string" || typeof index !== "number" || !Array.isArray(candidate[key])) return result;
      bad.set(key, (bad.get(key) ?? new Set()).add(index));
    }
    const next: Spec = { ...candidate };
    for (const [key, indexes] of bad) next[key] = (candidate[key] as unknown[]).filter((_, i) => !indexes.has(i));
    candidate = next;
  }
  return VISUAL_SCHEMAS[format].safeParse(candidate);
}

/** Share of the spec's text a format kept: 1 = nothing lost. */
function kept(spec: Spec, data: unknown): number {
  const before = texts(spec);
  if (!before.size) return 0; // no content to carry over: no format "fits" it
  const after = texts(data);
  let found = 0;
  for (const t of before) if (after.has(t)) found++;
  return found / before.size;
}

/** The format the spec fits best when the one it names doesn't exist or doesn't fit:
 * the first that validates and keeps (nearly) all of its text. */
function adapt(spec: Spec, named: unknown): ParsedVisual | null {
  const order = Object.keys(VISUAL_SCHEMAS).filter((f) => f !== named && f !== "image") as VisualFormatName[];
  for (const format of isVisualFormat(named) ? [named, ...order] : order) {
    const result = fit(spec, format);
    if (result.success && kept(spec, result.data) >= 0.7) {
      return { ok: true, format, data: result.data as VisualData, ...(format !== named ? { adaptedFrom: String(named ?? "") } : {}) };
    }
  }
  return null;
}

export function parseVisual(source: string): ParsedVisual {
  let value: unknown;
  try {
    value = asBareImages(lenientJson(source));
  } catch (err) {
    return { ok: false, format: sniffFormat(source), errors: [`The visual isn't valid JSON: ${(err as Error).message}`] };
  }
  const format = (value as { format?: unknown } | null)?.format;
  if (isVisualFormat(format)) {
    const result = VISUAL_SCHEMAS[format].safeParse(value);
    if (result.success) return { ok: true, format, data: result.data as VisualData };
  }
  // Not drawable as written: a renamed list, or the format that fits the data.
  if (value && typeof value === "object" && !Array.isArray(value)) {
    const adapted = adapt(value as Spec, format);
    if (adapted) return adapted;
  }
  if (!isVisualFormat(format)) {
    return {
      ok: false,
      format: null,
      value,
      errors: [`Unknown visual format ${JSON.stringify(format ?? null)}. Use one of: ${Object.keys(VISUAL_SCHEMAS).join(", ")}.`],
    };
  }
  const result = VISUAL_SCHEMAS[format].safeParse(value);
  const errors = result.success ? [] : result.error.issues.slice(0, 4).map((issue) => {
    const where = issue.path.length ? issue.path.join(".") : "the visual";
    return `${where}: ${issue.message}`;
  });
  return { ok: false, format, value, errors };
}
