"use client";

import { useId, useState } from "react";
import Link from "next/link";
import { Search, X } from "lucide-react";

import {
  Button,
  Checkbox,
  Input,
  Label,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Skeleton,
} from "@/components/ui";
import { useSkills } from "@/components/pages/skills/use-skills";
import { LoadMore } from "@/components/shared/load-more";
import { useDebounce } from "@/hooks";
import type { AgentSkillRef } from "@/types";

interface SkillsPickerPopoverProps {
  trigger: React.ReactNode;
  /** Skills the agent already has: shown checked and can't be added again. */
  assignedIds: Set<string>;
  onAdd: (skills: AgentSkillRef[]) => void;
  isAdding?: boolean;
}

/** Pick one or more skills from the user's library to add to the agent. */
export function SkillsPickerPopover({ trigger, assignedIds, onAdd, isAdding = false }: SkillsPickerPopoverProps) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  // Searched on the server, so it finds skills not loaded yet.
  const query = useDebounce(search.trim(), 300);
  const { skills, total, isLoading, hasMore, isLoadingMore, loadMore } = useSkills(query);
  // Without a search: the whole library (whether to offer search, and whether anything is left to add).
  const library = useSkills();
  // Picked skills by id: they stay picked when a search hides them.
  const [picked, setPicked] = useState<Map<string, AgentSkillRef>>(new Map());
  const uid = useId();

  const anyToAdd = library.total > assignedIds.size;

  const toggle = ({ id, name, description }: AgentSkillRef) =>
    setPicked((prev) => {
      const next = new Map(prev);
      if (next.has(id)) next.delete(id);
      else next.set(id, { id, name, description });
      return next;
    });

  const handleOpenChange = (next: boolean) => {
    setOpen(next);
    if (!next) {
      setPicked(new Map());
      setSearch("");
    }
  };

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent align="start" className="w-80 gap-2 p-2">
        <div className="flex items-center justify-between gap-2 px-1">
          <span className="text-xs font-medium text-muted-foreground">Add from your skills</span>
          <Button type="button" variant="ghost" size="icon-xs" aria-label="Close" onClick={() => handleOpenChange(false)}>
            <X className="size-3.5" />
          </Button>
        </div>

        {library.total > 5 && (
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search skills..."
              aria-label="Search skills"
              className="h-8 pl-8 text-sm"
            />
          </div>
        )}

        {isLoading ? (
          <div className="flex flex-col gap-1.5 p-2">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-3/4" />
          </div>
        ) : skills.length > 0 ? (
          <div className="flex max-h-72 flex-col gap-0.5 overflow-y-auto">
            {skills.map((skill) => {
              const assigned = assignedIds.has(skill.id);
              return (
                <Label
                  key={skill.id}
                  htmlFor={`${uid}-skill-${skill.id}`}
                  className="flex cursor-pointer items-start gap-2 rounded-md px-2 py-1.5 font-normal hover:bg-muted has-disabled:cursor-default has-disabled:hover:bg-transparent"
                >
                  <Checkbox
                    id={`${uid}-skill-${skill.id}`}
                    checked={assigned || picked.has(skill.id)}
                    disabled={assigned || isAdding}
                    onCheckedChange={() => toggle(skill)}
                    className="mt-0.5"
                  />
                  <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm text-foreground">{skill.name}</span>
                      {assigned && (
                        <span className="shrink-0 rounded-full bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                          Added
                        </span>
                      )}
                    </span>
                    <span className="line-clamp-1 text-xs text-muted-foreground">{skill.description}</span>
                  </span>
                </Label>
              );
            })}
            {/* The next page loads as the end of the list scrolls into view. */}
            <LoadMore onLoad={loadMore} active={!!hasMore && !isLoadingMore} />
            {isLoadingMore && (
              <p className="px-2 py-1 text-xs text-muted-foreground" role="status">
                Loading more…
              </p>
            )}
          </div>
        ) : (
          <p className="px-2 py-1.5 text-sm text-muted-foreground">
            {total === 0 && !query ? (
              <>
                No skills yet. Create one with Add, or in{" "}
                <Link href="/skills" className="underline hover:text-foreground">
                  Skills
                </Link>
                .
              </>
            ) : (
              "No skills match your search."
            )}
          </p>
        )}

        {anyToAdd && (
          <Button
            type="button"
            size="sm"
            disabled={picked.size === 0 || isAdding}
            loading={isAdding}
            onClick={() => {
              onAdd([...picked.values()]);
              handleOpenChange(false);
            }}
          >
            {picked.size > 1 ? `Add ${picked.size} skills` : "Add skill"}
          </Button>
        )}
      </PopoverContent>
    </Popover>
  );
}
