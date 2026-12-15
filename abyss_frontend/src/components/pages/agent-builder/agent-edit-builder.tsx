"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { z } from "zod";

import { ChatPanel } from "@/components/shared/chat-panel";
import { ChatThreadPopover } from "@/components/shared/chat-thread-popover";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import { Button } from "@/components/ui";
import { useChatCommands, useChatStream, useThreadGone, useThreadMessages } from "@/hooks";
import { mergeMessages } from "@/lib/chat-messages";
import { getApiErrorMessage, nameConflictFrom, type NameConflict } from "@/lib/utils";
import { agentService } from "@/services";
import type { Agent, AgentSkillRef, AgentToolRef, SubAgent, Tool } from "@/types";
import { AGENT_TEXT_LIMITS } from "@/lib/agent-limits";
import { BuilderWorkbench, type BuilderSkills } from "./builder-workbench";
import { SubAgentDrawer, type SubAgentFormValues } from "./sub-agent-drawer";

const editAgentSchema = z.object({
  name: z.string().trim().min(1, "Name is required").max(AGENT_TEXT_LIMITS.name, "Name is too long"),
  description: z.string().trim().max(AGENT_TEXT_LIMITS.description, "Description is too long").optional(),
  system_prompt: z
    .string()
    .trim()
    .min(1, "Instructions are required")
    .max(AGENT_TEXT_LIMITS.instructions, "Instructions are too long"),
});

type EditAgentValues = z.infer<typeof editAgentSchema>;

interface AgentEditBuilderPageProps {
  agentId: string;
}

export const AgentEditBuilderPage = ({ agentId }: AgentEditBuilderPageProps) => {
  const queryClient = useQueryClient();
  const { data: agent, isLoading } = useQuery<Agent>({
    queryKey: ["agent", agentId],
    queryFn: () => agentService.getAgent(agentId),
  });
  const [subAgentDrawerOpen, setSubAgentDrawerOpen] = useState<boolean>(false);
  const [editingSubAgent, setEditingSubAgent] = useState<SubAgent | null>(null);
  const [deletingSubAgent, setDeletingSubAgent] = useState<SubAgent | null>(null);
  // A name the API refused as taken (409): shown under that name's field.
  const [agentNameConflict, setAgentNameConflict] = useState<NameConflict | null>(null);
  const [subAgentNameConflict, setSubAgentNameConflict] = useState<NameConflict | null>(null);

  const [subAgents, setSubAgents] = useState<SubAgent[]>([]);
  const [selectedTools, setSelectedTools] = useState<AgentToolRef[]>([]);
  
  const [chatThreadId, setChatThreadId] = useState<string | undefined>(undefined);
  const hasSeeded = useRef<boolean>(false);

  const {
    pendingMessages: chatMessages,
    forgetPendingMessages: forgetChatMessages,
    isSending: isChatSending,
    isStreaming: isChatStreaming,
    streamingContent: chatStreamingContent,
    reasoningTrace: chatReasoningTrace,
    pendingApprovals: chatPendingApprovals,
    isResolvingApproval: isChatResolvingApproval,
    sendMessage: sendChatMessage,
    cancelStream: cancelChatStream,
    resolveApprovals: resolveChatApprovals,
  } = useChatStream({
    agentId,
    threadId: chatThreadId,
    onThreadCreated: setChatThreadId,
    onThreadGone: () => setChatThreadId(undefined),
  });

  const {
    messages: chatHistory,
    isLoading: isChatHistoryLoading,
    error: chatHistoryError,
    hasEarlier: hasEarlierChat,
    isLoadingEarlier: isLoadingEarlierChat,
    loadEarlier: loadEarlierChat,
  } = useThreadMessages(chatThreadId);
  // The test chat's thread deleted meanwhile: back to a new conversation.
  useThreadGone(agentId, chatThreadId, chatHistoryError, () => setChatThreadId(undefined));
  const { runCommand: runChatCommand, commandDialog: chatCommandDialog } = useChatCommands({
    threadId: chatThreadId,
    isBusy: isChatSending || isChatStreaming || chatPendingApprovals.length > 0,
    onCleared: forgetChatMessages,
  });

  const hasChatActive =
    !!chatThreadId || chatMessages.length > 0 || isChatSending || isChatStreaming;
  const displayChatMessages = useMemo(
    () => (hasChatActive ? mergeMessages(chatHistory, chatMessages) : undefined),
    [hasChatActive, chatHistory, chatMessages],
  );

  const form = useForm<EditAgentValues>({
    resolver: zodResolver(editAgentSchema),
    defaultValues: { name: "", description: "", system_prompt: "" },
    mode: "onChange",
  });
  // React Compiler skips memoizing watch() results; re-rendering on each edit is intended here.
  // eslint-disable-next-line react-hooks/incompatible-library
  const values = form.watch();

  useEffect(() => {
    if (agent && !hasSeeded.current) {
      form.reset({
        name: agent.name,
        description: agent.description ?? "",
        system_prompt: agent.system_prompt ?? "",
      });
      setSubAgents(agent.sub_agents);
      setSelectedTools(agent.tools);
      hasSeeded.current = true;
    }
  }, [agent, form]);

  const displayAgent: Agent | undefined = agent
    ? {
        ...agent,
        name: values.name || agent.name,
        description: values.description ?? agent.description,
        system_prompt: values.system_prompt || agent.system_prompt,
        tools: selectedTools,
        sub_agents: subAgents,
      }
    : undefined;

  const isIdentityValid = editAgentSchema.safeParse(values).success;
  const isIdentityDirty = agent
    ? values.name !== agent.name ||
      (values.description ?? "") !== agent.description ||
      values.system_prompt !== agent.system_prompt
    : false;
  const toolIds = selectedTools.map((tool) => tool.id).sort();
  const isToolsDirty = agent
    ? JSON.stringify(toolIds) !==
      JSON.stringify(agent.tools.map((tool) => tool.id).sort())
    : false;
  const hasChanges = isIdentityDirty || isToolsDirty;

  const { mutate: saveChanges, isPending: isSaving } = useMutation({
    mutationFn: () =>
      agentService.updateAgent(agentId, {
        name: values.name,
        description: values.description ?? "",
        system_prompt: values.system_prompt,
        tools: selectedTools.map((tool) => tool.id),
      }),
    onSuccess: (updatedAgent) => {
      queryClient.setQueryData(["agent", agentId], updatedAgent);
      queryClient.setQueryData<Agent[]>(["agents"], (prev) =>
        prev
          ? prev.map((item) => (item.id === agentId ? updatedAgent : item))
          : prev,
      );
      form.reset({
        name: updatedAgent.name,
        description: updatedAgent.description ?? "",
        system_prompt: updatedAgent.system_prompt ?? "",
      });
      setSubAgents(updatedAgent.sub_agents);
      setSelectedTools(updatedAgent.tools);
      toast.success("Changes saved");
    },
    onError: (error) => {
      const conflict = nameConflictFrom(error, values.name);
      if (!conflict) return void toast.error(getApiErrorMessage(error, "Failed to save changes. Please try again."));
      setAgentNameConflict(conflict);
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

  // Skills are assigned and removed right away (like sub-agents), not on Save Changes.
  const syncSkills = (updated: Agent) => {
    queryClient.setQueryData<Agent>(["agent", agentId], (prev) =>
      prev ? { ...prev, skills: updated.skills } : updated,
    );
    void queryClient.invalidateQueries({ queryKey: ["skills"] });
    void queryClient.invalidateQueries({ queryKey: ["agents"], exact: true });
  };

  const { mutate: addSkills, isPending: isAddingSkills } = useMutation({
    mutationFn: (skills: AgentSkillRef[]) =>
      agentService.assignSkills(agentId, skills.map((skill) => skill.id)),
    onSuccess: (updated, skills) => {
      syncSkills(updated);
      toast.success(skills.length > 1 ? `Added ${skills.length} skills` : `Added "${skills[0]?.name}"`);
    },
    onError: (error) => {
      toast.error(getApiErrorMessage(error, "Couldn't add the skills. Please try again."));
    },
  });

  const { mutate: removeSkill, isPending: isRemovingSkill } = useMutation({
    mutationFn: (skill: AgentSkillRef) => agentService.unassignSkill(agentId, skill.id),
    onSuccess: (updated, skill) => {
      syncSkills(updated);
      toast.success(`Removed "${skill.name}" from this agent`);
    },
    onError: (error) => {
      toast.error(getApiErrorMessage(error, "Couldn't remove the skill. Please try again."));
    },
  });

  const skillsData = useMemo<BuilderSkills>(
    () => ({
      skills: agent?.skills ?? [],
      agentId,
      onAdd: addSkills,
      onRemove: removeSkill,
      // A skill created here is assigned by the API; the drawer refreshes the agent.
      onSaved: () => {},
      isUpdating: isAddingSkills || isRemovingSkill,
    }),
    [agent?.skills, agentId, addSkills, removeSkill, isAddingSkills, isRemovingSkill],
  );

  const handleAddSubAgentClick = () => {
    setEditingSubAgent(null);
    setSubAgentDrawerOpen(true);
  };

  const handleEditSubAgentClick = (subAgent: SubAgent) => {
    setEditingSubAgent(subAgent);
    setSubAgentDrawerOpen(true);
  };

  const { mutate: deleteSubAgent, isPending: isDeletingSubAgent } = useMutation({
    mutationFn: (subAgentId: string) => agentService.deleteSubAgent(subAgentId),
    onSuccess: (_data, subAgentId) => {
      setSubAgents((prev) => prev.filter((subAgent) => subAgent.id !== subAgentId));
      queryClient.setQueryData<Agent>(["agent", agentId], (prev) =>
        prev
          ? {
              ...prev,
              sub_agents: prev.sub_agents.filter((subAgent) => subAgent.id !== subAgentId),
            }
          : prev,
      );
      toast.success("Sub-agent deleted");
      setDeletingSubAgent(null);
    },
    onError: () => {
      toast.error("Failed to delete sub-agent. Please try again.");
    },
  });

  const handleDeleteSubAgentClick = (id: string) => {
    const target = subAgents.find((subAgent) => subAgent.id === id);
    if (!target) return;

    const isPersisted = agent?.sub_agents.some((subAgent) => subAgent.id === id) ?? false;
    if (isPersisted) {
      setDeletingSubAgent(target);
    } else {
      setSubAgents((prev) => prev.filter((subAgent) => subAgent.id !== id));
    }
  };

  const { mutate: createSubAgent, isPending: isAddingSubAgent } = useMutation({
    mutationFn: (payload: SubAgentFormValues) =>
      agentService.createSubAgent(agentId, {
        name: payload.name,
        description: payload.description ?? "",
        system_prompt: payload.system_prompt,
        tools: payload.tools.map((tool) => tool.id),
      }),
    onSuccess: (updatedAgent) => {
      setSubAgents(updatedAgent.sub_agents);
      setSelectedTools(updatedAgent.tools);
      queryClient.setQueryData(["agent", agentId], updatedAgent);
      queryClient.setQueryData<Agent[]>(["agents"], (prev) =>
        prev
          ? prev.map((item) => (item.id === agentId ? updatedAgent : item))
          : prev,
      );
      toast.success("Sub-agent added");
      setSubAgentDrawerOpen(false);
    },
    onError: (error, payload) => {
      const conflict = nameConflictFrom(error, payload.name);
      if (conflict) setSubAgentNameConflict(conflict);
      else toast.error(getApiErrorMessage(error, "Failed to add sub-agent. Please try again."));
    },
  });

  const { mutate: updateSubAgent, isPending: isUpdatingSubAgent } = useMutation({
    mutationFn: ({ id, values }: { id: string; values: SubAgentFormValues }) =>
      agentService.updateAgent(agentId, {
        sub_agents: [
          {
            id,
            name: values.name,
            description: values.description ?? "",
            system_prompt: values.system_prompt,
            tools: values.tools.map((tool) => tool.id),
          },
        ],
      }),
    onSuccess: (updatedAgent) => {
      setSubAgents(updatedAgent.sub_agents);
      setSelectedTools(updatedAgent.tools);
      queryClient.setQueryData(["agent", agentId], updatedAgent);
      queryClient.setQueryData<Agent[]>(["agents"], (prev) =>
        prev ? prev.map((item) => (item.id === agentId ? updatedAgent : item)) : prev,
      );
      toast.success("Sub-agent updated");
      setSubAgentDrawerOpen(false);
    },
    onError: (error, { values: payload }) => {
      const conflict = nameConflictFrom(error, payload.name);
      if (conflict) setSubAgentNameConflict(conflict);
      else toast.error(getApiErrorMessage(error, "Failed to update sub-agent. Please try again."));
    },
  });

  const handleSubmitSubAgent = (subAgentValues: SubAgentFormValues) => {
    if (editingSubAgent) {
      updateSubAgent({ id: editingSubAgent.id, values: subAgentValues });
    } else {
      createSubAgent(subAgentValues);
    }
  };

  return (
    <>
      <BuilderWorkbench
        back={{ href: `/agents/${agentId}`, label: "Back to agent" }}
        title={displayAgent?.name ?? "Untitled Agent"}
        subtitle={displayAgent?.description || "No description yet"}
        isLoading={isLoading}
        status={hasChanges && <span className="hidden text-xs text-muted-foreground sm:inline">Unsaved changes</span>}
        action={
          <Button
            type="button"
            size="sm"
            disabled={!isIdentityValid || !hasChanges}
            loading={isSaving}
            onClick={() => saveChanges()}
          >
            Save Changes
          </Button>
        }
        identity={{
          name: values.name,
          description: values.description ?? "",
          instructions: values.system_prompt,
          onNameChange: (value) => form.setValue("name", value, { shouldValidate: true }),
          onDescriptionChange: (value) => form.setValue("description", value, { shouldValidate: true }),
          onInstructionsChange: (value) => form.setValue("system_prompt", value, { shouldValidate: true }),
          nameConflict: agentNameConflict,
        }}
        tools={{ selected: selectedTools, onToggle: handleToggleTool, onRemove: handleRemoveTool }}
        subAgents={{
          items: subAgents,
          onAdd: handleAddSubAgentClick,
          onEdit: handleEditSubAgentClick,
          onDelete: handleDeleteSubAgentClick,
        }}
        skills={skillsData}
        chatHeader={
          <ChatThreadPopover
            agentId={agentId}
            activeThreadId={chatThreadId}
            onSelectThread={setChatThreadId}
            onNewThread={() => setChatThreadId(undefined)}
          />
        }
        chat={
          <ChatPanel
            agent={displayAgent}
            isLoading={isLoading}
            showHeader={false}
            messages={displayChatMessages}
            isMessagesLoading={isChatHistoryLoading}
            hasEarlier={hasEarlierChat}
            isLoadingEarlier={isLoadingEarlierChat}
            onLoadEarlier={loadEarlierChat}
            onSendMessage={sendChatMessage}
            onCommand={runChatCommand}
            onCancelStream={cancelChatStream}
            isSending={isChatSending}
            isStreaming={isChatStreaming}
            streamingContent={chatStreamingContent}
            reasoningTrace={chatReasoningTrace}
            pendingApprovals={chatPendingApprovals}
            isResolvingApproval={isChatResolvingApproval}
            onResolveApproval={resolveChatApprovals}
            // Same keys as the agent's chat page: an unsent question survives moving
            // to a new conversation (e.g. when the open thread was deleted).
            draftKey={`${agentId}:${chatThreadId ?? "new"}`}
          />
        }
      />

      {chatCommandDialog}

      <SubAgentDrawer
        open={subAgentDrawerOpen}
        onOpenChange={setSubAgentDrawerOpen}
        subAgent={editingSubAgent}
        onSubmit={handleSubmitSubAgent}
        isSubmitting={isAddingSubAgent || isUpdatingSubAgent}
        takenNames={subAgents.filter((item) => item.id !== editingSubAgent?.id).map((item) => item.name)}
        nameConflict={subAgentNameConflict}
      />

      <ConfirmDialog
        open={!!deletingSubAgent}
        onOpenChange={(open) => {
          if (!open) setDeletingSubAgent(null);
        }}
        title="Delete sub-agent"
        description={`Delete "${deletingSubAgent?.name}"? This cannot be undone.`}
        confirmLabel="Delete"
        variant="destructive"
        loading={isDeletingSubAgent}
        onConfirm={() => {
          if (deletingSubAgent) deleteSubAgent(deletingSubAgent.id);
        }}
      />
    </>
  );
};
