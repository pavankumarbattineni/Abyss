"use client";

import { useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { TOKEN_USAGE_PAGE, USAGE_PAGE } from "@/components/pages/settings/settings-pages";
import { ConfirmDialog } from "@/components/shared/confirm-dialog";
import type { ChatCommandName } from "@/lib/chat-commands";
import { messagesKey } from "@/lib/chat-messages";
import { getApiErrorMessage } from "@/lib/utils";
import { threadService } from "@/services";

interface UseChatCommandsOptions {
  /** The open thread; none on a new chat (nothing to clear yet). */
  threadId?: string;
  /** An answer is on its way: /clear waits for it (the backend refuses too). */
  isBusy: boolean;
  /** The thread was cleared: drop what the page added this visit (useChatStream forgetPendingMessages). */
  onCleared: () => void;
}

interface UseChatCommands {
  runCommand: (name: ChatCommandName) => void;
  /** The /clear confirmation: render it next to the chat. */
  commandDialog: ReactNode;
}

/**
 * Runs the chat's slash commands (lib/chat-commands). /usage and /token-usage
 * open their pages. /clear asks first, then clears the thread through the
 * delete API with `clear`: the conversation is soft-deleted, the agent's
 * memory of it deleted for good, and the thread then shows just "/clear".
 */
export function useChatCommands({ threadId, isBusy, onCleared }: UseChatCommandsOptions): UseChatCommands {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [clearOpen, setClearOpen] = useState<boolean>(false);

  const { mutate: clearThread, isPending: isClearing } = useMutation({
    mutationFn: (id: string) => threadService.deleteThread(id, { clear: true }),
    onSuccess: async (_, id) => {
      // The saved list (now just "/clear") and the page's own messages change
      // together: nothing cleared shows again, without a reload.
      await queryClient.invalidateQueries({ queryKey: messagesKey(id) });
      onCleared();
      setClearOpen(false);
      toast.success("Chat cleared");
    },
    onError: (error) => {
      toast.error(getApiErrorMessage(error, "Couldn't clear the conversation. Please try again."));
    },
  });

  const runCommand = (name: ChatCommandName) => {
    switch (name) {
      case "usage":
        router.push(USAGE_PAGE.href);
        return;
      case "token-usage":
        router.push(TOKEN_USAGE_PAGE.href);
        return;
      case "clear":
        if (!threadId) {
          toast.info("Nothing to clear yet: this is a new chat.");
        } else if (isBusy) {
          toast.info("Wait for the answer to finish, or stop it, then clear.");
        } else {
          setClearOpen(true);
        }
        return;
    }
  };

  const commandDialog = (
    <ConfirmDialog
      open={clearOpen}
      onOpenChange={setClearOpen}
      title="Clear this chat?"
      description="All messages will be removed. Your artifacts are kept."
      confirmLabel="Clear"
      variant="destructive"
      loading={isClearing}
      onConfirm={() => threadId && clearThread(threadId)}
    />
  );

  return { runCommand, commandDialog };
}
