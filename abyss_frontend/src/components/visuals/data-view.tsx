import { RichText } from "./rich-text";

/**
 * The last resort for a visual no format can draw: its content as a readable
 * page instead of an error. Lists of records become cards (the record's name
 * as the heading, its text fields below, lists of text as bullets); plain
 * text a model wrote in the block is shown as text.
 */

const NAME_KEYS = ["title", "name", "label", "heading", "date", "step", "question", "term"];
const SKIP = new Set(["format", "title", "subtitle", "id", "group", "color", "icon", "dashed"]);

type Record_ = Record<string, unknown>;
const isRecord = (v: unknown): v is Record_ => !!v && typeof v === "object" && !Array.isArray(v);
const isPlain = (v: unknown): v is string | number | boolean => ["string", "number", "boolean"].includes(typeof v);
const humanize = (key: string) => key.replace(/[_-]+/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/^./, (c) => c.toUpperCase());

function Card({ item }: { item: Record_ }) {
  const nameKey = NAME_KEYS.find((k) => typeof item[k] === "string" || typeof item[k] === "number");
  const fields = Object.entries(item).filter(([k, v]) => k !== nameKey && !SKIP.has(k) && v !== "" && v != null);
  return (
    <li className="min-w-0 rounded-lg border border-border-soft bg-card p-3">
      {nameKey && <p className="font-medium text-foreground">{String(item[nameKey])}</p>}
      {fields.map(([k, v]) =>
        Array.isArray(v) && v.every(isPlain) ? (
          <ul key={k} className="mt-1 list-disc pl-5 text-muted-foreground">
            {v.map((x, i) => (
              <li key={i}><RichText text={String(x)} /></li>
            ))}
          </ul>
        ) : isPlain(v) ? (
          <p key={k} className="mt-1 text-muted-foreground">
            <span className="text-foreground/80">{humanize(k)}:</span> <RichText text={String(v)} />
          </p>
        ) : null,
      )}
    </li>
  );
}

export function DataView({ value, text }: { value?: unknown; text?: string }) {
  if (text !== undefined || !isRecord(value)) {
    const shown = text ?? (Array.isArray(value) ? "" : String(value ?? ""));
    if (Array.isArray(value) && value.every(isRecord)) return <ul className="flex flex-col gap-2">{value.map((v, i) => <Card key={i} item={v} />)}</ul>;
    return <p className="whitespace-pre-wrap"><RichText text={shown} /></p>;
  }
  const title = typeof value.title === "string" ? value.title : undefined;
  const subtitle = typeof value.subtitle === "string" ? value.subtitle : undefined;
  const entries = Object.entries(value).filter(([k]) => !SKIP.has(k));
  return (
    <div className="flex flex-col gap-3">
      {(title || subtitle) && (
        <div>
          {title && <p className="text-base leading-snug font-semibold text-foreground">{title}</p>}
          {subtitle && <p className="text-[13px] text-muted-foreground">{subtitle}</p>}
        </div>
      )}
      {entries.map(([k, v]) =>
        Array.isArray(v) && v.length && v.every(isRecord) ? (
          <section key={k} className="flex flex-col gap-2">
            {entries.length > 1 && <p className="text-xs font-medium text-muted-foreground">{humanize(k)}</p>}
            <ul className="grid gap-2 sm:grid-cols-2">
              {v.map((item, i) => (
                <Card key={i} item={item} />
              ))}
            </ul>
          </section>
        ) : Array.isArray(v) && v.every(isPlain) ? (
          <ul key={k} className="list-disc pl-5 text-muted-foreground">
            {v.map((x, i) => (
              <li key={i}><RichText text={String(x)} /></li>
            ))}
          </ul>
        ) : isPlain(v) ? (
          <p key={k} className="text-muted-foreground">
            <span className="text-foreground/80">{humanize(k)}:</span> <RichText text={String(v)} />
          </p>
        ) : null,
      )}
    </div>
  );
}

/** The plain text a model wrote in a visual block after (or instead of) a JSON header. */
export function textOf(source: string): string {
  return source.replace(/^\s*\{[^{}]*\}\s*/, "").replace(/^\s*\/\/\s?/gm, "").trim();
}
