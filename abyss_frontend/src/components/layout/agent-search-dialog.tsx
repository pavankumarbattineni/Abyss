"use client";

import { useId, useState } from "react";
import { useRouter } from "next/navigation";
import { BotMessageSquare, X } from "lucide-react";

import { Button, Dialog, DialogContent, DialogTitle } from "@/components/ui";
import { matchesSearch } from "@/lib/search";
import { cn } from "@/lib/utils";
import type { Agent } from "@/types";

interface AgentSearchDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Every agent, in the order the sidebar lists them (latest used first). */
  agents: Agent[];
}

/**
 * Finding an agent by name: a panel over the page that lists every agent and
 * filters as you type. Arrow keys move through the results, Enter opens one.
 */
export function AgentSearchDialog({ open, onOpenChange, agents }: AgentSearchDialogProps) {
  const router = useRouter();
  const listId = useId();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const results = agents.filter((agent) => matchesSearch(agent.name, query));
  const current = Math.min(active, results.length - 1);

  const close = (next: boolean) => {
    onOpenChange(next);
    if (!next) {
      setQuery("");
      setActive(0);
    }
  };
  const openAgent = (agent: Agent) => {
    close(false);
    router.push(`/agents/${agent.id}`);
  };
  const optionId = (index: number) => `${listId}-${index}`;

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (!results.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = (current + step + results.length) % results.length;
      setActive(next);
      document.getElementById(optionId(next))?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter") {
      event.preventDefault();
      openAgent(results[current]);
    }
  };

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent
        showCloseButton={false}
        className="top-[12vh] flex max-h-[76vh] -translate-y-0 flex-col gap-0 p-0 sm:max-w-2xl"
      >
        <DialogTitle className="sr-only">Search agents</DialogTitle>
        <div className="flex items-center gap-2 px-5 pt-4 pb-3">
          <input
            autoFocus
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
            placeholder="Search agents…"
            aria-label="Search agents"
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={results.length ? optionId(current) : undefined}
            className="h-9 min-w-0 flex-1 bg-transparent text-base text-foreground outline-none placeholder:text-muted-foreground"
          />
          <Button type="button" variant="ghost" size="icon-sm" aria-label="Close" onClick={() => close(false)}>
            <X className="size-4" />
          </Button>
        </div>
        <p className="px-5 pb-1 text-xs font-medium text-muted-foreground">
          {query.trim() ? `${results.length} ${results.length === 1 ? "agent" : "agents"}` : "Recent agents"}
        </p>
        <ul id={listId} role="listbox" aria-label="Agents" className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
          {results.map((agent, index) => (
            <li
              key={agent.id}
              id={optionId(index)}
              role="option"
              aria-selected={index === current}
              onMouseMove={() => setActive(index)}
              onClick={() => openAgent(agent)}
              className={cn(
                "flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-foreground",
                index === current && "bg-surface-hover",
              )}
            >
              <BotMessageSquare className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span className="truncate">{agent.name}</span>
            </li>
          ))}
          {!results.length && (
            <li className="px-3 py-6 text-center text-sm text-muted-foreground" role="status">
              {agents.length ? <>No agents match &ldquo;{query.trim()}&rdquo;.</> : "You have no agents yet."}
            </li>
          )}
        </ul>
      </DialogContent>
    </Dialog>
  );
}
