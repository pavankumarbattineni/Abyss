export type AgentRunStatus = "running" | "succeeded" | "failed";

/** One agent taking part in a turn: the main agent, or a specialist it
 * delegated to. */
export interface AgentRun {
  agentName: string;
  status: AgentRunStatus;
  // True once the agent was delegated to (an agent_start was seen) -- i.e. a
  // specialist, not the main agent, which only ever streams reasoning.
  isDelegated: boolean;
}

/** One step of a turn, in the order it happened across all agents. `at` is
 * the length of the answer text when the step began, i.e. where it sits in
 * the answer (missing on messages saved before steps recorded it). */
export type TimelineItem =
  | { kind: "thought"; id: string; agent: string; content: string; durationMs?: number; at?: number }
  | { kind: "delegation"; id: string; agent: string; target: string; task: string; at?: number }
  | {
      kind: "tool_call";
      id: string;
      agent: string;
      toolName: string;
      status: "running" | "succeeded";
      input?: string;
      output?: string;
      durationMs?: number;
      at?: number;
      /** A background step's running status ("Finding images…"): the chat lists no step for it. */
      background?: string;
      /** An artifact tool's call: a write shows as the artifact's card (lib/reasoning artifactCard). */
      artifact?: boolean;
    };

/** A piece of an answer shown in order: text the agent wrote, or the steps
 * it took at that point (between the text before and after them). */
export type AnswerPart =
  | { kind: "text"; text: string }
  | { kind: "activity"; items: TimelineItem[] }
  /** An artifact written or changed at this point, shown as its card. */
  | { kind: "artifact"; item: Extract<TimelineItem, { kind: "tool_call" }> };

export interface SynthesisState {
  agentsCompleted: string[];
}

export interface ReasoningTrace {
  agents: Record<string, AgentRun>;
  /** Agent names in order of first appearance. */
  order: string[];
  timeline: TimelineItem[];
  synthesis: SynthesisState | null;
  /** An artifact's code while the agent writes it, until its tool call starts (then its card shows). */
  artifactDraft?: ArtifactDraft | null;
}

export interface ArtifactDraft {
  tool: string;
  title: string;
  /** html, react or markdown: an edit's draft doesn't say. */
  type: string;
  /** The file being written, of a page or component in several files ("" for its entry). */
  path?: string;
  text: string;
}
