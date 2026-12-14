/**
 * The chat's slash commands: typed at the start of an empty message box, they
 * run in the app instead of going to the agent. Listed in the composer's `/`
 * menu above the visual formats (components/shared/format-menu.tsx) and run
 * by hooks/use-chat-commands.tsx.
 */
export type ChatCommandName = "clear" | "usage" | "token-usage";

export interface ChatCommand {
  name: ChatCommandName;
  label: string;
  description: string;
}

export const CHAT_COMMANDS: readonly ChatCommand[] = [
  { name: "clear", label: "Clear", description: "Clear this conversation and the agent's memory of it" },
  { name: "usage", label: "Usage", description: "Open the Usage page" },
  { name: "token-usage", label: "Token usage", description: "Open the Token Usage page" },
];

/** The command a whole message is, e.g. " /clear " -> "clear"; null for anything else. */
export function commandOf(text: string): ChatCommandName | null {
  const match = /^\/([a-z-]+)$/.exec(text.trim());
  return CHAT_COMMANDS.find((command) => command.name === match?.[1])?.name ?? null;
}
