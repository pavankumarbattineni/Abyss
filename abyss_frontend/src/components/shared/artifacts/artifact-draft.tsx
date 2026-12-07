"use client";

import { useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";

import { ARTIFACT_TYPE_LABELS, artifactLanguage, fileLanguage } from "@/lib/artifacts";
import { highlightCode } from "@/lib/highlight";
import { cn } from "@/lib/utils";
import type { ArtifactDraft, ArtifactType } from "@/types";

/**
 * An artifact's code while the agent writes it: a small panel that follows the
 * newest line (unless the reader scrolled up) and folds to its heading, coloured
 * like the viewer's code (an edit's draft, whose type isn't sent, by a guess).
 * Once the code is written the answer shows the artifact's card instead.
 */
export function ArtifactDraftPanel({ draft }: { draft: ArtifactDraft }) {
  const [open, setOpen] = useState(true);
  const body = useRef<HTMLPreElement>(null);
  const following = useRef(true);

  // Highlighting can lag behind a fast stream: React renders the latest text when it can.
  const text = useDeferredValue(draft.text);
  const language = draft.path
    ? fileLanguage(draft.path)
    : draft.type in ARTIFACT_TYPE_LABELS
      ? artifactLanguage(draft.type as ArtifactType)
      : "";
  const highlighted = useMemo(() => highlightCode(text, language), [text, language]);

  useEffect(() => {
    const el = body.current;
    if (el && following.current) el.scrollTop = el.scrollHeight;
  }, [highlighted, text, open]);

  const heading = draft.tool === "edit_artifact" ? "Editing" : "Writing";

  return (
    <div className="my-3 w-full max-w-2xl overflow-hidden rounded-xl border border-border bg-card font-sans">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        title={open ? "Hide the code" : "Show the code"}
        className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-surface-hover focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <span className="size-2 shrink-0 animate-pulse rounded-full bg-primary" aria-hidden="true" />
        <span className="min-w-0 flex-1 truncate font-medium text-foreground">
          {heading} {draft.path ? `${draft.path} of ` : ""}
          {draft.title || "the artifact"}…
        </span>
        <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
          {draft.text.length.toLocaleString()} characters
        </span>
        <ChevronDown className={cn("size-4 shrink-0 text-muted-foreground transition-transform", !open && "-rotate-90")} aria-hidden="true" />
      </button>
      {open && (
        <pre
          ref={body}
          onScroll={(event) => {
            const el = event.currentTarget;
            following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
          }}
          className="max-h-56 overflow-auto border-t border-border-soft bg-card px-3 py-2"
        >
          {highlighted ? (
            <code
              className="hljs block font-mono text-[0.875em] leading-relaxed whitespace-pre"
              // highlight.js output: the code HTML-escaped, wrapped in token spans.
              dangerouslySetInnerHTML={{ __html: highlighted }}
            />
          ) : (
            <code className="block font-mono text-[0.875em] leading-relaxed whitespace-pre">{text}</code>
          )}
        </pre>
      )}
    </div>
  );
}
