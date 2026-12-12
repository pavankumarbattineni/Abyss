import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Markdown links `[label](https://…)` and bare http(s) URLs inside a line of text. */
const LINK = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s)]+)/g;

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/**
 * A line of model-written text in a visual. Models cite sources as markdown
 * links; shown as plain text they print the whole URL and overflow the card,
 * so they render as short links (the label, or the site for a bare URL) and
 * any remaining long word wraps. `plain` keeps just the label, for text that
 * sits inside a button, where a link is not allowed.
 */
export function RichText({ text, plain = false, linkClassName }: { text: string; plain?: boolean; linkClassName?: string }) {
  const parts: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(LINK)) {
    const start = match.index ?? 0;
    if (start > last) parts.push(text.slice(last, start));
    const href = match[2] ?? match[3];
    const label = match[1] ?? hostOf(href);
    parts.push(
      plain ? (
        label
      ) : (
        <a
          key={start}
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className={cn("text-highlight underline underline-offset-2 hover:opacity-80", linkClassName)}
        >
          {label}
        </a>
      ),
    );
    last = start + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return <span className="min-w-0 [overflow-wrap:anywhere]">{parts}</span>;
}
