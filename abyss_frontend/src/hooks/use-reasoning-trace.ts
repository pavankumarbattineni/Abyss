"use client";

import { useReducer } from "react";

import {
  addDelegation,
  appendThoughtContent,
  buildReasoningTrace,
  EMPTY_REASONING_TRACE,
  endToolCallSegment,
  mainAgentName,
  settleAllLanes,
  startThoughtSegment,
  startToolCallSegment,
  updateAgent,
} from "@/lib/reasoning";
import type { ReasoningStep, ReasoningTrace, StreamEvent } from "@/types";

type ResetAction = { type: "reset" };
type HydrateAction = { type: "hydrate"; steps: ReasoningStep[] };
type ReasoningAction = StreamEvent | ResetAction | HydrateAction;

function reasoningReducer(trace: ReasoningTrace, action: ReasoningAction): ReasoningTrace {
  switch (action.type) {
    case "reset":
      return EMPTY_REASONING_TRACE;

    // Replays the resume-status endpoint's ordered step log the same way the live
    // reasoning_token/tool_start/tool_end events would have built the trace. Left unsettled —
    // this only runs for a stream still RUNNING at resume time (see use-chat-stream.ts), so
    // lanes should stay "running" until live agent_end/done events settle them.
    case "hydrate":
      return buildReasoningTrace(action.steps);

    case "agent_start":
      return updateAgent(trace, action.data.agent_name, (run) => ({ ...run, isDelegated: true }));

    case "agent_end":
      return updateAgent(trace, action.data.agent_name, (run) => ({ ...run, status: "succeeded" }));

    // The main agent handed a task to a specialist (sent right after that
    // specialist's agent_start).
    case "dispatch_decision":
      return addDelegation(trace, mainAgentName(trace), action.data.target, action.data.reason, action.data.at);

    // A delegated sub-agent can run through several reasoning_start/…_token/…_end segments
    // interleaved with tool calls before its agent_end (see the market_screening_price_analyst
    // example: reason, call a tool, reason again, call another tool) — its own reasoning_end
    // must NOT settle status early, only its real agent_end should. But the top-level
    // orchestrator only ever gets reasoning_start/…_end with no agent_start/agent_end wrapper
    // around it at all, so for it, reasoning_end IS the completion signal — otherwise its lane
    // would spin forever (until the turn-ending done/error fallback) even once delegation,
    // synthesis, and the final answer have already streamed past it.
    case "reasoning_start":
      return startThoughtSegment(trace, action.data.agent, action.data.at);

    case "reasoning_token":
      return appendThoughtContent(trace, action.data.agent, action.data.content);

    case "reasoning_end":
      return updateAgent(trace, action.data.agent, (run) =>
        run.isDelegated ? run : { ...run, status: "succeeded" },
      );

    case "artifact_draft": {
      const draft = trace.artifactDraft;
      return {
        ...trace,
        artifactDraft: {
          tool: action.data.tool,
          title: action.data.title || draft?.title || "",
          type: action.data.type || draft?.type || "",
          path: action.data.path || draft?.path || "",
          text: (draft?.text ?? "") + action.data.text,
        },
      };
    }

    case "tool_start":
      // An artifact tool starting means its code is written: the draft gives way to its card.
      if (action.data.artifact) {
        return {
          ...startToolCallSegment(
            trace,
            action.data.agent_name,
            action.data.tool_name,
            action.data.at,
            action.data.input,
            action.data.background,
            action.data.artifact,
          ),
          artifactDraft: null,
        };
      }
      return startToolCallSegment(
        trace,
        action.data.agent_name,
        action.data.tool_name,
        action.data.at,
        action.data.input,
        action.data.background,
        action.data.artifact,
      );

    case "tool_end":
      return endToolCallSegment(
        trace,
        action.data.agent_name,
        action.data.tool_name,
        action.data.output,
      );

    case "synthesis_start":
      return { ...trace, synthesis: { agentsCompleted: action.data.agents_completed } };

    // The turn is over — no lane or tool call can still legitimately be "running" at this
    // point. Force-settle anything left open rather than trusting every agent to have sent
    // its own agent_end (a dropped/missing one would otherwise spin its lane's loader forever).
    case "done":
    case "error":
      return settleAllLanes(trace, action.type === "error" ? "failed" : "succeeded");

    default:
      return trace;
  }
}

interface UseReasoningTraceResult {
  trace: ReasoningTrace;
  dispatch: (event: StreamEvent) => void;
  hydrate: (steps: ReasoningStep[]) => void;
  reset: () => void;
}

export function useReasoningTrace(): UseReasoningTraceResult {
  const [trace, dispatchAction] = useReducer(reasoningReducer, EMPTY_REASONING_TRACE);

  return {
    trace,
    dispatch: (event: StreamEvent) => dispatchAction(event),
    hydrate: (steps: ReasoningStep[]) => dispatchAction({ type: "hydrate", steps }),
    reset: () => dispatchAction({ type: "reset" }),
  };
}
