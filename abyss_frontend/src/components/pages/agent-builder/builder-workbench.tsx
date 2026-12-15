"use client";

import { useState, type ReactElement, type ReactNode } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowLeft, Bot, Library, MessageSquare, Pencil, Plug, Plus, Trash2, Wrench, X } from "lucide-react";

import { AddServerDialog } from "@/components/pages/mcp/add-server-dialog";
import { SkillDrawer } from "@/components/pages/skills";
import { CharacterCount } from "@/components/shared/character-count";
import { Button, FormError, Input, Label, Skeleton, Textarea, Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui";
import { COMPACT_QUERY, useMediaQuery, useResizablePanel } from "@/hooks";
import { AGENT_TEXT_LIMITS, MAX_SUB_AGENTS } from "@/lib/agent-limits";
import { skillKeys } from "@/lib/skill-limits";
import { cn, type NameConflict } from "@/lib/utils";
import { skillService } from "@/services";
import type { AgentSkillRef, AgentToolRef, Skill, SubAgent, Tool } from "@/types";
import { SkillsPickerPopover } from "./skills-picker-popover";
import { ToolboxToolsPopover } from "./toolbox-tools-popover";

/** The agent's skills and how to change them. */
export interface BuilderSkills {
  skills: AgentSkillRef[];
  /** Set once the agent exists: a skill created here is assigned to it by the API. */
  agentId?: string;
  onAdd: (skills: AgentSkillRef[]) => void;
  onRemove: (skill: AgentSkillRef) => void;
  onSaved: (skill: Skill, created: boolean) => void;
  isUpdating?: boolean;
}

interface BuilderWorkbenchProps {
  back: { href: string; label: string };
  title: string;
  subtitle: string;
  isLoading?: boolean;
  /** Beside the main action, e.g. "Unsaved changes". */
  status?: ReactNode;
  /** Save Changes / Create Agent. */
  action: ReactNode;
  identity: {
    name: string;
    description: string;
    instructions: string;
    onNameChange: (value: string) => void;
    onDescriptionChange: (value: string) => void;
    onInstructionsChange: (value: string) => void;
    /** The API refused this name as taken: shown under the field until the name changes. */
    nameConflict?: NameConflict | null;
  };
  tools: { selected: AgentToolRef[]; onToggle: (tool: Tool) => void; onRemove: (id: string) => void };
  subAgents: { items: SubAgent[]; onAdd: () => void; onEdit: (subAgent: SubAgent) => void; onDelete: (id: string) => void };
  skills: BuilderSkills;
  /** Above the test chat, e.g. the thread switcher. */
  chatHeader?: ReactNode;
  chat: ReactNode;
}

/**
 * The agent builder: everything that defines the agent in one column -- who it
 * is, its instructions, tools, sub-agents and skills -- with a test chat beside
 * it (open by default on wide screens, over the column on narrow ones).
 */
export function BuilderWorkbench({
  back,
  title,
  subtitle,
  isLoading = false,
  status,
  action,
  identity,
  tools,
  subAgents,
  skills,
  chatHeader,
  chat,
}: BuilderWorkbenchProps) {
  const isCompact = useMediaQuery(COMPACT_QUERY);
  // null: follow the screen (open beside the column when there's room).
  const [chatChoice, setChatChoice] = useState<boolean | null>(null);
  const chatOpen = chatChoice ?? !isCompact;
  const { width, isDragging, handlePointerDown } = useResizablePanel({
    initialWidth: 400,
    minWidth: 320,
    maxWidth: 620,
    handleSide: "left",
  });

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-3 border-b border-border-soft px-4 py-3">
        <Hint label={back.label}>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={back.label}
            className="text-muted-foreground hover:text-foreground"
            asChild
          >
            <Link href={back.href}>
              <ArrowLeft className="size-4" />
            </Link>
          </Button>
        </Hint>
        {isLoading ? (
          <Skeleton className="h-4 w-40" />
        ) : (
          <div className="min-w-0">
            <h1 className="truncate text-sm font-semibold text-foreground">{title}</h1>
            <p className="truncate text-xs text-muted-foreground">{subtitle}</p>
          </div>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {status}
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-label="Test chat"
            aria-pressed={chatOpen}
            onClick={() => setChatChoice(!chatOpen)}
            className="aria-pressed:bg-surface-hover"
          >
            <MessageSquare className="size-3.5" />
            <span className="hidden sm:inline">Test chat</span>
          </Button>
          {action}
        </div>
      </header>

      <div className="relative flex min-h-0 flex-1">
        <div className="min-w-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex max-w-3xl flex-col gap-5 px-4 py-6 sm:px-6">
            {isLoading ? (
              Array.from({ length: 4 }, (_, index) => <Skeleton key={index} className="h-36 w-full rounded-xl" />)
            ) : (
              <>
                <IdentitySection {...identity} />
                <ToolsSection {...tools} />
                <SubAgentsSection {...subAgents} />
                <SkillsSection {...skills} />
              </>
            )}
          </div>
        </div>

        {chatOpen && (
          <>
            {!isCompact && (
              <div
                role="separator"
                aria-orientation="vertical"
                aria-label="Resize the test chat"
                onPointerDown={handlePointerDown}
                className="group relative shrink-0 cursor-col-resize px-1.5"
              >
                <div className={cn("h-full w-px bg-border transition-colors group-hover:bg-ring", isDragging && "bg-ring")} />
              </div>
            )}
            <aside
              aria-label="Test chat"
              // However wide it was dragged, the agent's column keeps 320px.
              style={isCompact ? undefined : { width, maxWidth: "calc(100% - 320px)" }}
              className={cn("flex h-full shrink-0 flex-col bg-background", isCompact && "absolute inset-0 z-20")}
            >
              {chatHeader}
              {chat}
            </aside>
          </>
        )}
      </div>
    </div>
  );
}

/** One part of the agent: a titled card with its actions on the right. */
function Section({
  id,
  title,
  count,
  description,
  actions,
  children,
}: {
  id: string;
  title: string;
  count?: number;
  description: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="rounded-xl border border-border bg-card">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b border-border-soft px-4 py-3 sm:px-5">
        <div className="min-w-0">
          <h2 id={id} className="flex items-center gap-2 text-sm font-semibold text-foreground">
            {title}
            {count !== undefined && (
              <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground tabular-nums">
                {count}
              </span>
            )}
          </h2>
          <p className="mt-0.5 text-xs text-muted-foreground">{description}</p>
        </div>
        {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
      </div>
      <div className="px-4 py-4 sm:px-5">{children}</div>
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-lg border border-dashed border-border px-4 py-5 text-center text-sm text-muted-foreground">
      {children}
    </p>
  );
}

/** Names an icon-only control on hover and keyboard focus. */
function Hint({ label, children }: { label: string; children: ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="bottom">{label}</TooltipContent>
    </Tooltip>
  );
}

function IconAction({
  label,
  onClick,
  disabled,
  destructive,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  destructive?: boolean;
  children: ReactNode;
}) {
  return (
    <Hint label={label}>
      <Button
        type="button"
        variant="ghost"
        size="icon-xs"
        aria-label={label}
        disabled={disabled}
        onClick={onClick}
        className={cn("text-muted-foreground hover:text-foreground", destructive && "hover:text-destructive")}
      >
        {children}
      </Button>
    </Hint>
  );
}

function IdentitySection({
  name,
  description,
  instructions,
  onNameChange,
  onDescriptionChange,
  onInstructionsChange,
  nameConflict,
}: BuilderWorkbenchProps["identity"]) {
  const nameError = nameConflict && nameConflict.name === name ? nameConflict.message : undefined;
  return (
    <Section id="builder-identity" title="Agent" description="Who it is and how it should work.">
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="agent-name">
            Name <span className="text-destructive">*</span>
          </Label>
          <Input
            id="agent-name"
            value={name}
            onChange={(event) => onNameChange(event.target.value)}
            placeholder="Untitled Agent"
            aria-invalid={!!nameError}
            aria-describedby="agent-name-count"
          />
          <FormError message={nameError} />
          <CharacterCount id="agent-name-count" value={name} max={AGENT_TEXT_LIMITS.name} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="agent-description">Description</Label>
          <Input
            id="agent-description"
            value={description}
            onChange={(event) => onDescriptionChange(event.target.value)}
            placeholder="What does this agent do?"
            aria-describedby="agent-description-count"
          />
          <CharacterCount id="agent-description-count" value={description} max={AGENT_TEXT_LIMITS.description} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="agent-instructions">
            Instructions <span className="text-destructive">*</span>
          </Label>
          <Textarea
            id="agent-instructions"
            value={instructions}
            onChange={(event) => onInstructionsChange(event.target.value)}
            placeholder="How should this agent behave? What does it know, and how should it answer?"
            className="max-h-[28rem] min-h-64 resize-y overflow-y-auto leading-relaxed"
            aria-describedby="agent-instructions-count"
          />
          <CharacterCount id="agent-instructions-count" value={instructions} max={AGENT_TEXT_LIMITS.instructions} />
        </div>
      </div>
    </Section>
  );
}

function ToolsSection({ selected, onToggle, onRemove }: BuilderWorkbenchProps["tools"]) {
  return (
    <Section
      id="builder-tools"
      title="Tools"
      count={selected.length}
      description="Tools from your MCP servers that the agent can call."
      actions={
        <>
          <ToolboxToolsPopover
            selectedIds={new Set(selected.map((tool) => tool.id))}
            onToggleTool={onToggle}
            trigger={
              <Button type="button" variant="outline" size="xs">
                <Plus className="size-3.5" />
                Add tools
              </Button>
            }
          />
          <AddServerDialog
            trigger={
              <Button type="button" variant="outline" size="xs">
                <Plug className="size-3.5" />
                MCP server
              </Button>
            }
          />
        </>
      }
    >
      {selected.length > 0 ? (
        <ul className="flex flex-wrap gap-2">
          {selected.map((tool) => (
            <li
              key={tool.id}
              className="flex items-center gap-1.5 rounded-full border border-border bg-muted/40 py-1 pr-1 pl-3 text-sm text-foreground"
            >
              <Wrench className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span className="max-w-56 truncate">{tool.display_name}</span>
              <IconAction label={`Remove ${tool.display_name}`} onClick={() => onRemove(tool.id)} destructive>
                <X className="size-3.5" />
              </IconAction>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>No tools yet. Add tools from a connected MCP server, or connect a new one.</Empty>
      )}
    </Section>
  );
}

function SubAgentsSection({ items, onAdd, onEdit, onDelete }: BuilderWorkbenchProps["subAgents"]) {
  return (
    <Section
      id="builder-sub-agents"
      title="Sub-agents"
      count={items.length}
      description="Specialists the agent hands parts of a task to; they work in parallel."
      actions={
        items.length >= MAX_SUB_AGENTS ? (
          // A disabled button gets no hover: its tooltip sits on a wrapper that does.
          <Hint label={`An agent can have up to ${MAX_SUB_AGENTS} sub-agents`}>
            <span tabIndex={0} className="rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none">
              <Button type="button" variant="outline" size="xs" disabled>
                <Plus className="size-3.5" />
                Add sub-agent
              </Button>
            </span>
          </Hint>
        ) : (
          <Button type="button" variant="outline" size="xs" onClick={onAdd}>
            <Plus className="size-3.5" />
            Add sub-agent
          </Button>
        )
      }
    >
      {items.length > 0 ? (
        <ul className="-my-1 divide-y divide-border-soft">
          {items.map((subAgent) => (
            <li key={subAgent.id} className="flex items-center gap-3 py-2.5">
              <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-muted text-muted-foreground">
                <Bot className="size-4" aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-foreground">{subAgent.name}</p>
                <p className="truncate text-xs text-muted-foreground">
                  {subAgent.description || "No description"}
                  {` · ${subAgent.tools.length} ${subAgent.tools.length === 1 ? "tool" : "tools"}`}
                </p>
              </div>
              <IconAction label={`Edit ${subAgent.name}`} onClick={() => onEdit(subAgent)}>
                <Pencil className="size-3.5" />
              </IconAction>
              <IconAction label={`Delete ${subAgent.name}`} onClick={() => onDelete(subAgent.id)} destructive>
                <Trash2 className="size-3.5" />
              </IconAction>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>No sub-agents yet. Add one to give the agent a specialist.</Empty>
      )}
    </Section>
  );
}

/**
 * "New skill" creates one (assigned to this agent); "From library" adds
 * existing ones. Removing a skill here only unassigns it: it stays in Skills.
 */
function SkillsSection({ skills, agentId, onAdd, onRemove, onSaved, isUpdating }: BuilderSkills) {
  const queryClient = useQueryClient();
  // undefined = closed, null = new skill, Skill = editing that skill.
  const [editing, setEditing] = useState<Skill | null | undefined>(undefined);
  // The agent lists only names and descriptions: editing loads the whole skill.
  const edit = async ({ id }: AgentSkillRef) => {
    try {
      setEditing(await queryClient.fetchQuery({ queryKey: skillKeys.detail(id), queryFn: () => skillService.getSkill(id) }));
    } catch {
      toast.error("Couldn't open this skill. Please try again.");
    }
  };

  return (
    <Section
      id="builder-skills"
      title="Skills"
      count={skills.length}
      description="Reusable instructions the agent loads only when a task needs them."
      actions={
        <>
          <Button
            type="button"
            variant="outline"
            size="xs"
            onClick={() => setEditing(null)}
          >
            <Plus className="size-3.5" />
            New skill
          </Button>
          <SkillsPickerPopover
            assignedIds={new Set(skills.map((skill) => skill.id))}
            onAdd={onAdd}
            isAdding={isUpdating}
            trigger={
              <Button type="button" variant="outline" size="xs">
                <Library className="size-3.5" />
                From library
              </Button>
            }
          />
        </>
      }
    >
      {skills.length > 0 ? (
        <ul className="-my-1 divide-y divide-border-soft">
          {skills.map((skill) => (
            <li key={skill.id} className="flex items-center gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-foreground">{skill.name}</p>
                <p className="truncate text-xs text-muted-foreground">{skill.description}</p>
              </div>
              <IconAction
                label={`Edit ${skill.name}`}
                onClick={() => void edit(skill)}
              >
                <Pencil className="size-3.5" />
              </IconAction>
              <IconAction
                label={`Remove ${skill.name} from this agent (stays in your skills)`}
                onClick={() => onRemove(skill)}
                disabled={isUpdating}
                destructive
              >
                <X className="size-3.5" />
              </IconAction>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>No skills yet. Create one, or add from your library.</Empty>
      )}
      <div className="mt-3 flex justify-end">
        <Link href="/skills" className="text-xs text-muted-foreground hover:text-foreground hover:underline">
          Manage skills
        </Link>
      </div>
      <SkillDrawer
        open={editing !== undefined}
        onOpenChange={(open) => {
          if (!open) setEditing(undefined);
        }}
        skill={editing}
        agentId={agentId}
        onSaved={onSaved}
      />
    </Section>
  );
}
