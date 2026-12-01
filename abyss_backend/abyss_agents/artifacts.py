"""The main agent's artifact tools: write a page, React component or document
once, then change it with small exact edits -- never rewriting it for a small
change. Each answer that changes one makes one version (services/artifact_service.py).

The tools are built per run with the owner and agent bound in; the thread and
the run come from the call's config (LangGraph's thread_id, the run's
stream_id). They're marked as artifact steps (tool_display.artifact_step): the
chat shows their calls as the artifact's card, and their large arguments never
enter the run's steps.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Literal, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from abyss_agents.tool_display import artifact_step
from database.models import Artifact
from services.artifact_service import ArtifactError, ArtifactService, Edit, numbered
from utils.errors import NotFoundError

ArtifactType = Literal["html", "react", "markdown"]
# The tools whose call carries an artifact's code: the chat shows it as it is written.
ARTIFACT_WRITE_TOOLS = frozenset({"write_artifact", "edit_artifact"})
_service = ArtifactService()


class WriteArtifactInput(BaseModel):
    mode: Literal["create", "replace", "append"] = Field(
        "create",
        description="create: a new artifact. replace: rewrite an existing one completely (redesigns only). "
        "append: add to the end of an existing one (to build a long page in parts).",
    )
    title: Optional[str] = Field(None, description="Short title (create; optional on replace to rename).")
    type: Optional[ArtifactType] = Field(
        None, description="create: html (a page), react (a component with export default) or markdown (a document).",
    )
    artifact_id: Optional[str] = Field(None, description="The artifact to replace or append to.")
    note: Optional[str] = Field(None, description="What this version is, in a few words.")
    # Last: the title arrives before the code, so the chat can name what it is writing.
    content: str = Field(description="The full content (create, replace) or the part to add at the end (append).")


class EditItem(BaseModel):
    old: str = Field(description="Exact text to replace, copied from read_artifact; it must appear exactly once.")
    new: str = Field(description="The text to put in its place.")


class EditArtifactInput(BaseModel):
    artifact_id: str
    edits: list[EditItem] = Field(description="Applied in order, together, as one change.")
    note: str = Field(description="What changed, in a few words.")


class ReadArtifactInput(BaseModel):
    artifact_id: str
    version: Optional[int] = Field(None, description="A past version; the current one if left out.")


def _run(config: RunnableConfig | None) -> tuple[str | None, str | None]:
    """(thread id, run id) of the call."""
    config = config or {}
    return (config.get("configurable") or {}).get("thread_id"), (config.get("metadata") or {}).get("stream_id")


def _result(artifact: Artifact, note: str | None) -> str:
    """What the agent (and the chat's card) gets back from a write."""
    return json.dumps({
        "artifact_id": artifact.id, "title": artifact.title, "type": artifact.type,
        "version": artifact.current_version, "note": note or "",
    })


def build_artifact_tools(
    user_id: str, agent_id: str, session_factory: Callable[[], AsyncSession],
) -> list[BaseTool]:
    """write_artifact, edit_artifact and read_artifact for one run of the main agent."""

    async def write_artifact(
        content: str, mode: str = "create", title: str | None = None, type: str | None = None,
        artifact_id: str | None = None, note: str | None = None, config: RunnableConfig = None,
    ) -> str:
        thread_id, stream_id = _run(config)
        try:
            async with session_factory() as session:
                if mode == "create":
                    if not thread_id:
                        return "Error: artifacts can only be written in a conversation."
                    artifact = await _service.create(
                        session, user_id=user_id, agent_id=agent_id, thread_id=thread_id,
                        title=title or "", type=type or "", content=content, note=note, stream_id=stream_id,
                    )
                elif artifact_id:
                    artifact = await _service.write(
                        session, user_id, artifact_id, content,
                        append=mode == "append", title=title, note=note, stream_id=stream_id,
                    )
                else:
                    return f"Error: give the artifact_id to {mode}."
                await session.commit()
                return _result(artifact, note)
        except (ArtifactError, NotFoundError) as exc:
            return f"Error: {exc}"

    async def edit_artifact(artifact_id: str, edits: list[EditItem], note: str, config: RunnableConfig = None) -> str:
        _, stream_id = _run(config)
        try:
            async with session_factory() as session:
                artifact = await _service.edit(
                    session, user_id, artifact_id, [Edit(e.old, e.new) for e in edits], note=note, stream_id=stream_id,
                )
                await session.commit()
                return _result(artifact, note)
        except (ArtifactError, NotFoundError) as exc:
            return f"Error: {exc}"

    async def read_artifact(artifact_id: str, version: int | None = None) -> str:
        try:
            async with session_factory() as session:
                artifact, row = await _service.version(session, user_id, artifact_id, version)
        except NotFoundError as exc:
            return f"Error: {exc}"
        return (
            f'"{artifact.title}" ({artifact.type}), version {row.version} of {artifact.current_version}, '
            f"{row.size:,} characters. Line numbers are for reference only, not part of the text:\n"
            + numbered(row.content)
        )

    tools = [
        StructuredTool.from_function(
            coroutine=write_artifact, name="write_artifact", args_schema=WriteArtifactInput,
            description="Create an artifact (a page, React component or document the user asked for), replace it "
            "completely, or add to its end. Its content never goes in the answer.",
        ),
        StructuredTool.from_function(
            coroutine=edit_artifact, name="edit_artifact", args_schema=EditArtifactInput,
            description="Change an artifact with exact-text replacements: the way to make any change short of a redesign.",
        ),
        StructuredTool.from_function(
            coroutine=read_artifact, name="read_artifact", args_schema=ReadArtifactInput,
            description="Read an artifact's current (or a past) version with line numbers, before editing it.",
        ),
    ]
    return [artifact_step(tool) for tool in tools]


def draft_text(args: dict) -> str:
    """The code an artifact tool's (partial) arguments carry: the page being
    written, or the replacement text of the edits being made."""
    if isinstance(args.get("content"), str):
        return args["content"]
    edits = args.get("edits") if isinstance(args.get("edits"), list) else []
    return "\n\n".join(e["new"] for e in edits if isinstance(e, dict) and isinstance(e.get("new"), str))


def thread_artifacts_note(artifacts: list[Artifact]) -> str:
    """The system prompt's list of this conversation's artifacts (no content):
    what a follow-up can refer to. Empty when there are none."""
    if not artifacts:
        return ""
    rows = "\n".join(
        f'- {a.id}: "{a.title}" ({a.type}, version {a.current_version})' for a in artifacts
    )
    return "## Artifacts in this conversation\n" + rows
