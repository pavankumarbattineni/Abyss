"use client";

import { useCallback, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { z } from "zod";

import { ChatPanel } from "@/components/shared/chat-panel";
import { Button } from "@/components/ui";
import { getApiErrorMessage, nameConflictFrom, type NameConflict } from "@/lib/utils";
import { agentService } from "@/services";
import type { Agent, AgentSkillRef, AgentToolRef, Skill, SubAgent, Tool } from "@/types";
import { AGENT_TEXT_LIMITS } from "@/lib/agent-limits";
import { BuilderWorkbench, type BuilderSkills } from "../agent-builder/builder-workbench";
import { SubAgentDrawer, type SubAgentFormValues } from "../agent-builder/sub-agent-drawer";

const createAgentSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(AGENT_TEXT_LIMITS.name, "Name is too long"),
  description: z.string().trim().max(AGENT_TEXT_LIMITS.description, "Description is too long").optional(),
  system_prompt: z
    .string()
    .trim()
    .min(1, "Instructions are required")
    .max(AGENT_TEXT_LIMITS.instructions, "Instructions are too long"),
});

type CreateAgentValues = z.infer<typeof createAgentSchema>;

export const AgentCreatePage = () => {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [subAgentDrawerOpen, setSubAgentDrawerOpen] = useState<boolean>(false);
  const [editingSubAgent, setEditingSubAgent] = useState<SubAgent | null>(null);
  const [subAgents, setSubAgents] = useState<SubAgent[]>([]);
  const [selectedTools, setSelectedTools] = useState<AgentToolRef[]>([]);
  // The agent doesn't exist yet, so its skills are kept here and saved with it.
  const [selectedSkills, setSelectedSkills] = useState<AgentSkillRef[]>([]);
  // The API refused the agent's name as taken (409): shown under the Name field.
  const [nameConflict, setNameConflict] = useState<NameConflict | null>(null);

  const form = useForm<CreateAgentValues>({
    resolver: zodResolver(createAgentSchema),
    defaultValues: { name: "", description: "", system_prompt: "" },
    mode: "onChange",
  });
  // React Compiler skips memoizing watch() results; re-rendering on each edit is intended here.
  // eslint-disable-next-line react-hooks/incompatible-library
  const values = form.watch();

  const draftAgent: Agent = {
    id: "new",
    name: values.name || "Untitled Agent",
    description: values.description ?? "",
    system_prompt: values.system_prompt ?? "",
    tools: selectedTools,
    skills: selectedSkills,
    sub_agents: subAgents,
  };

  const addSkills = useCallback((skills: AgentSkillRef[]) => {
    setSelectedSkills((prev) => [...prev, ...skills.filter((skill) => !prev.some((item) => item.id === skill.id))]);
  }, []);
  const removeSkill = useCallback((skill: AgentSkillRef) => {
    setSelectedSkills((prev) => prev.filter((item) => item.id !== skill.id));
  }, []);
  // A skill created here goes into the library; it is assigned when the agent is created.
  const onSkillSaved = useCallback((skill: Skill, created: boolean) => {
    const ref = { id: skill.id, name: skill.name, description: skill.description };
    setSelectedSkills((prev) =>
      created ? [...prev, ref] : prev.map((item) => (item.id === skill.id ? ref : item)),
    );
  }, []);
  const skillsData = useMemo<BuilderSkills>(
    () => ({ skills: selectedSkills, onAdd: addSkills, onRemove: removeSkill, onSaved: onSkillSaved }),
    [selectedSkills, addSkills, removeSkill, onSkillSaved],
  );

  const { mutate: createAgent, isPending: isCreating } = useMutation({
    mutationFn: () =>
      agentService.createAgent({
        name: draftAgent.name,
        description: draftAgent.description ?? "",
        system_prompt: draftAgent.system_prompt ?? "",
        tools: selectedTools.map((tool) => tool.id),
        skills: selectedSkills.map((skill) => skill.id),
        sub_agents: subAgents.map((subAgent) => ({
          name: subAgent.name,
          description: subAgent.description,
          system_prompt: subAgent.system_prompt,
          tools: subAgent.tools.map((tool) => tool.id),
        })),
      }),
    onSuccess: (createdAgent) => {
      // Newest first, the order the server lists agents in, so it doesn't move on refresh.
      queryClient.setQueryData<Agent[]>(["agents"], (prev) =>
        prev ? [createdAgent, ...prev.filter((item) => item.id !== createdAgent.id)] : [createdAgent],
      );
      queryClient.setQueryData(["agent", createdAgent.id], createdAgent);
      if (createdAgent.skills.length > 0) void queryClient.invalidateQueries({ queryKey: ["skills"] });
      toast.success("Agent created");
      router.push(`/agents/${createdAgent.id}/builder`);
    },
    onError: (error) => {
      const conflict = nameConflictFrom(error, values.name);
      if (!conflict) return void toast.error(getApiErrorMessage(error, "Failed to create agent. Please try again."));
      setNameConflict(conflict);
      document.getElementById("agent-name")?.focus();
    },
  });

  const handleToggleTool = (tool: Tool) => {
    setSelectedTools((prev) =>
      prev.some((selected) => selected.id === tool.id)
        ? prev.filter((selected) => selected.id !== tool.id)
        : [
            ...prev,
            { id: tool.id, name: tool.name, display_name: tool.display_name },
          ],
    );
  };

  const handleRemoveTool = (id: string) => {
    setSelectedTools((prev) => prev.filter((tool) => tool.id !== id));
  };

  const handleAddSubAgentClick = () => {
    setEditingSubAgent(null);
    setSubAgentDrawerOpen(true);
  };

  const handleEditSubAgentClick = (subAgent: SubAgent) => {
    setEditingSubAgent(subAgent);
    setSubAgentDrawerOpen(true);
  };

  const handleDeleteSubAgent = (id: string) => {
    setSubAgents((prev) => prev.filter((subAgent) => subAgent.id !== id));
  };

  const handleSubmitSubAgent = (subAgentValues: SubAgentFormValues) => {
    if (editingSubAgent) {
      setSubAgents((prev) =>
        prev.map((subAgent) =>
          subAgent.id === editingSubAgent.id
            ? {
                ...subAgent,
                ...subAgentValues,
                description: subAgentValues.description ?? "",
              }
            : subAgent,
        ),
      );
    } else {
      setSubAgents((prev) => [
        ...prev,
        {
          id: crypto.randomUUID(),
          name: subAgentValues.name,
          description: subAgentValues.description ?? "",
          system_prompt: subAgentValues.system_prompt,
          tools: subAgentValues.tools,
        },
      ]);
    }
    setSubAgentDrawerOpen(false);
  };

  return (
    <>
      <BuilderWorkbench
        back={{ href: "/agents", label: "Back to agents" }}
        title={draftAgent.name}
        subtitle={draftAgent.description || "No description yet"}
        action={
          <Button
            type="button"
            size="sm"
            disabled={!form.formState.isValid}
            loading={isCreating}
            onClick={() => createAgent()}
          >
            Create Agent
          </Button>
        }
        identity={{
          name: values.name,
          description: values.description ?? "",
          instructions: values.system_prompt,
          onNameChange: (value) => form.setValue("name", value, { shouldValidate: true }),
          onDescriptionChange: (value) => form.setValue("description", value, { shouldValidate: true }),
          onInstructionsChange: (value) => form.setValue("system_prompt", value, { shouldValidate: true }),
          nameConflict,
        }}
        tools={{ selected: selectedTools, onToggle: handleToggleTool, onRemove: handleRemoveTool }}
        subAgents={{
          items: subAgents,
          onAdd: handleAddSubAgentClick,
          onEdit: handleEditSubAgentClick,
          onDelete: handleDeleteSubAgent,
        }}
        skills={skillsData}
        // The agent doesn't exist yet: the chat shows, but it can't be used before Create Agent.
        chat={<ChatPanel agent={draftAgent} isLoading={false} showHeader={false} disabled />}
      />

      <SubAgentDrawer
        open={subAgentDrawerOpen}
        onOpenChange={setSubAgentDrawerOpen}
        subAgent={editingSubAgent}
        onSubmit={handleSubmitSubAgent}
        takenNames={subAgents.filter((item) => item.id !== editingSubAgent?.id).map((item) => item.name)}
      />
    </>
  );
};
