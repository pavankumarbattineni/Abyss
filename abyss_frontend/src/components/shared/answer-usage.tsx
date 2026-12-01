"use client";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui";
import { formatCost, formatTokens } from "@/lib/trace-format";
import type { MessageUsage, UsagePart, UsagePartName } from "@/types";

const PART_LABELS: Record<UsagePartName, { label: string; detail: string }> = {
  main: { label: "Agent", detail: "Reading, thinking and writing the answer" },
  specialists: { label: "Specialists", detail: "Work handed to specialists" },
  background: { label: "Background", detail: "Thread title, conversation summary, visual repair" },
};

const tokensOf = (part: UsagePart) => part.input_tokens + part.output_tokens;

/** "12k in (9k cached) · 900 out (600 reasoning)". */
function tokenLine(part: UsagePart): string {
  const input = `${formatTokens(part.input_tokens)} in${part.cache_read_tokens ? ` (${formatTokens(part.cache_read_tokens)} cached)` : ""}`;
  const output = `${formatTokens(part.output_tokens)} out${part.reasoning_tokens ? ` (${formatTokens(part.reasoning_tokens)} reasoning)` : ""}`;
  return `${input} · ${output}`;
}

/**
 * What producing an answer used: its tokens and cost under the answer, and
 * on click where they went (the agent, its specialists, background calls).
 */
export function AnswerUsage({ usage }: { usage: MessageUsage }) {
  const parts = (Object.keys(PART_LABELS) as UsagePartName[]).filter((name) => usage.parts[name]);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label="What this answer used"
          className="rounded-md px-1.5 py-1 tabular-nums hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        >
          {formatTokens(tokensOf(usage))} tokens{usage.cost_usd != null && ` · ${formatCost(usage.cost_usd)}`}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" side="top" className="w-80 gap-0 p-0 text-xs">
        <div className="border-b border-border-soft px-3 py-2.5">
          <p className="flex justify-between font-medium text-foreground">
            <span>This answer</span>
            <span className="tabular-nums">
              {formatTokens(tokensOf(usage))} tokens · {formatCost(usage.cost_usd)}
            </span>
          </p>
          <p className="mt-0.5 text-muted-foreground tabular-nums">{tokenLine(usage)}</p>
        </div>
        <ul className="divide-y divide-border-soft">
          {parts.map((name) => {
            const part = usage.parts[name]!;
            return (
              <li key={name} className="px-3 py-2">
                <p className="flex justify-between text-foreground">
                  <span>{PART_LABELS[name].label}</span>
                  <span className="tabular-nums">{formatCost(part.cost_usd)}</span>
                </p>
                <p className="mt-0.5 text-muted-foreground">{PART_LABELS[name].detail}</p>
                <p className="mt-0.5 text-muted-foreground tabular-nums">{tokenLine(part)}</p>
              </li>
            );
          })}
        </ul>
      </PopoverContent>
    </Popover>
  );
}
