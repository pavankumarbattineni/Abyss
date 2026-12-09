"""How the chat shows a tool's calls -- declared by the tool itself.

A tool that only prepares what the answer shows (a visual's format, its
images) marks itself as a background step, with the short status the
chat says while it runs ("Finding images…"). The mark travels with the tool's
stream events (tool metadata is part of every event LangChain emits for it):
the stream projector passes it on, live and in the saved steps, and the chat
lists no step for such a call (abyss_frontend/src/lib/reasoning.ts). The call
itself runs exactly as any other and stays in the saved steps and in Tracing.

Any tool -- a built-in one or a future one -- becomes a background step by
calling background_step(); nothing else needs to know its name.
"""
from __future__ import annotations

import json

from langchain_core.tools import BaseTool

BACKGROUND = "abyss_background"


def background_step(tool: BaseTool, status: str) -> BaseTool:
    """Marks `tool` as a background step whose running status is `status`."""
    tool.metadata = {**(tool.metadata or {}), BACKGROUND: status}
    return tool


def background_status(metadata: dict | None) -> str | None:
    """The running status of a background step, from a stream event's metadata; None for any other tool."""
    status = (metadata or {}).get(BACKGROUND)
    return status if isinstance(status, str) and status.strip() else None


# An artifact tool (abyss_agents/artifacts.py): the chat shows its call as the
# artifact's card, not as a step. Its large arguments -- the whole page, the
# edits -- are written to the artifact, so the run's steps (live and saved)
# carry only their size; and of its result, only what the card shows.
ARTIFACT = "abyss_artifact"
_LARGE_ARGS = ("content", "edits")
# For the agent only: an edit's changed lines, and what doesn't parse in the
# code as saved (abyss_agents/artifacts.py).
_AGENT_ONLY_RESULT = ("changed_lines", "problems")


def artifact_step(tool: BaseTool) -> BaseTool:
    """Marks `tool` as an artifact tool."""
    tool.metadata = {**(tool.metadata or {}), ARTIFACT: True}
    return tool


def is_artifact_step(metadata: dict | None) -> bool:
    return bool((metadata or {}).get(ARTIFACT))


def shown_input(args: dict, metadata: dict | None) -> dict:
    """A tool call's arguments as the chat keeps them: an artifact tool's large
    ones replaced by their size ("content_chars": 12034, "edits_count": 3)."""
    if not is_artifact_step(metadata):
        return args
    shown = {k: v for k, v in args.items() if k not in _LARGE_ARGS}
    if isinstance(args.get("content"), str):
        shown["content_chars"] = len(args["content"])
    if isinstance(args.get("edits"), list):
        shown["edits_count"] = len(args["edits"])
    return shown


def shown_output(output: str, metadata: dict | None) -> str:
    """A tool's result as the chat keeps it: an artifact tool's saved artifact
    (the card's JSON) without what only the agent needs, or the first line of
    a read or an error."""
    if not is_artifact_step(metadata):
        return output
    if not output.startswith("{"):
        return output.split("\n", 1)[0]
    try:
        result = json.loads(output)
    except ValueError:
        return output
    if not isinstance(result, dict) or not any(key in result for key in _AGENT_ONLY_RESULT):
        return output
    return json.dumps({k: v for k, v in result.items() if k not in _AGENT_ONLY_RESULT})
