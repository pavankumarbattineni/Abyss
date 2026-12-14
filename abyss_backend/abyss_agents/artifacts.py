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
from services.artifact_service import (
    ENTRY_FILES,
    ArtifactError,
    ArtifactService,
    Edit,
    file_path,
    files_note,
    find_lines,
    numbered,
    outline,
)
from services.code_check import code_problems
from utils.errors import NotFoundError

ArtifactType = Literal["html", "react", "markdown", "spreadsheet"]
# The tools whose call carries an artifact's code: the chat shows it as it is written.
ARTIFACT_WRITE_TOOLS = frozenset({"write_artifact", "edit_artifact"})
_service = ArtifactService()
_NUMBERS_NOTE = "Line numbers are for reference only, not part of the text:"
_NOT_TEXT = "(the line numbers and [columns] headers aren't part of the text)"
_PROBLEMS_NOTE = (
    f"Saved, but this code doesn't parse, so the preview would fail: fix each problem now with edit_artifact {_NOT_TEXT}."
)
# A page or component built in parts doesn't parse until its last part is in.
_APPEND_PROBLEMS_NOTE = (
    "Saved. The code doesn't parse yet, which is expected while more parts are to come: carry on appending. After "
    f"the last part, fix each problem still listed with edit_artifact {_NOT_TEXT}."
)


_PATH_DESCRIPTION = (
    "A page or component in several files: the file (e.g. styles.css, app.js, components/Header.jsx); "
    "left out for its entry (index.html, App.jsx)."
)


class WriteArtifactInput(BaseModel):
    mode: Literal["create", "replace", "append", "delete"] = Field(
        "create",
        description="create: a new artifact. replace: rewrite an existing one, or its file at path (adding a new "
        "file), completely (redesigns only). append: add to the end of an existing one or file (to build a long "
        "page in parts). delete: remove its file at path.",
    )
    title: Optional[str] = Field(None, description="Short title (create; optional on replace to rename).")
    type: Optional[ArtifactType] = Field(
        None,
        description="create: html (a page), react (a component with export default), markdown (a document) "
        "or spreadsheet (an Excel workbook, as JSON).",
    )
    artifact_id: Optional[str] = Field(None, description="The artifact to replace or append to.")
    path: Optional[str] = Field(None, description=_PATH_DESCRIPTION)
    note: Optional[str] = Field(None, description="What this version is, in a few words.")
    # Last: the title arrives before the code, so the chat can name what it is writing.
    content: str = Field(
        "", description="The full content (create, replace) or the part to add at the end (append); none for delete.",
    )


class EditItem(BaseModel):
    old: str = Field(
        description="Exact text to replace, copied from read_artifact without the line numbers; it must appear "
        "exactly once.",
    )
    new: str = Field(description="The text to put in its place.")


class EditArtifactInput(BaseModel):
    artifact_id: str
    path: Optional[str] = Field(None, description=_PATH_DESCRIPTION)
    edits: list[EditItem] = Field(description="Every change the request needs, applied in order as one change.")
    note: str = Field(description="What changed, in a few words.")


class ReadArtifactInput(BaseModel):
    artifact_id: str
    path: Optional[str] = Field(None, description=_PATH_DESCRIPTION)
    version: Optional[int] = Field(None, description="A past version; the current one if left out.")
    start_line: Optional[int] = Field(None, ge=1, description="First line to read (from the outline); 1 if left out.")
    end_line: Optional[int] = Field(None, ge=1, description="Last line to read; the end if left out.")
    find: Optional[str] = Field(
        None,
        description="Text to look for (any case), within start_line-end_line when given: returns each line "
        "containing it (a long line: the part around each match), with the lines around it.",
    )


def _run(config: RunnableConfig | None) -> tuple[str | None, str | None]:
    """(thread id, run id) of the call."""
    config = config or {}
    return (config.get("configurable") or {}).get("thread_id"), (config.get("metadata") or {}).get("stream_id")


async def _problems(session: AsyncSession, artifact: Artifact) -> list[str]:
    """What doesn't parse in a page or component as just saved (services/code_check.py)."""
    if artifact.type not in ENTRY_FILES:
        return []
    return code_problems(artifact.type, *await _service.files(session, artifact))


def _result(
    artifact: Artifact, note: str | None, changed: str = "", path: str | None = None,
    problems: list[str] | None = None, appended: bool = False,
) -> str:
    """What the agent (and the chat's card) gets back from a write; an edit's
    also has the lines it changed, numbered, so the next edit needs no read;
    and either, what doesn't parse in the code as saved -- to fix at once, or,
    for a part appended, once the last part is in."""
    result = {
        "artifact_id": artifact.id, "title": artifact.title, "type": artifact.type,
        "version": artifact.current_version, "note": note or "",
    }
    if path:
        result["path"] = path
    if changed:
        result["changed_lines"] = changed
    if problems:
        result["problems"] = [_APPEND_PROBLEMS_NOTE if appended else _PROBLEMS_NOTE, *problems]
    return json.dumps(result)


def build_artifact_tools(
    user_id: str, agent_id: str, session_factory: Callable[[], AsyncSession],
) -> list[BaseTool]:
    """write_artifact, edit_artifact and read_artifact for one run of the main
    agent: they reach only the artifacts this agent wrote (from any of its threads)."""

    async def write_artifact(
        content: str = "", mode: str = "create", title: str | None = None, type: str | None = None,
        artifact_id: str | None = None, path: str | None = None, note: str | None = None,
        config: RunnableConfig = None,
    ) -> str:
        thread_id, stream_id = _run(config)
        try:
            async with session_factory() as session:
                if mode == "create":
                    if not thread_id:
                        return "Error: artifacts can only be written in a conversation."
                    if file_path(type or "", path) is not None:
                        return (
                            f"Error: create the artifact with its entry ({ENTRY_FILES[type]}, path left out), then "
                            "add its other files with mode replace and their path."
                        )
                    artifact = await _service.create(
                        session, user_id=user_id, agent_id=agent_id, thread_id=thread_id,
                        title=title or "", type=type or "", content=content, note=note, stream_id=stream_id,
                    )
                elif not artifact_id:
                    return f"Error: give the artifact_id to {mode}."
                elif mode == "delete":
                    if not path:
                        return "Error: give the path of the file to delete."
                    artifact = await _service.remove_file(
                        session, user_id, artifact_id, path, note=note, stream_id=stream_id, agent_id=agent_id,
                    )
                else:
                    artifact = await _service.write(
                        session, user_id, artifact_id, content,
                        append=mode == "append", title=title, note=note, stream_id=stream_id, path=path,
                        agent_id=agent_id,
                    )
                problems = await _problems(session, artifact)
                await session.commit()
                return _result(
                    artifact, note, path=file_path(artifact.type, path), problems=problems, appended=mode == "append",
                )
        except (ArtifactError, NotFoundError) as exc:
            return f"Error: {exc}"

    async def edit_artifact(
        artifact_id: str, edits: list[EditItem], note: str, path: str | None = None, config: RunnableConfig = None,
    ) -> str:
        _, stream_id = _run(config)
        try:
            async with session_factory() as session:
                artifact, changed = await _service.edit(
                    session, user_id, artifact_id, [Edit(e.old, e.new) for e in edits], note=note,
                    stream_id=stream_id, path=path, agent_id=agent_id,
                )
                problems = await _problems(session, artifact)
                await session.commit()
                return _result(artifact, note, changed, path=file_path(artifact.type, path), problems=problems)
        except (ArtifactError, NotFoundError) as exc:
            return f"Error: {exc}"

    async def read_artifact(
        artifact_id: str, version: int | None = None, path: str | None = None, start_line: int | None = None,
        end_line: int | None = None, find: str | None = None,
    ) -> str:
        try:
            async with session_factory() as session:
                artifact, row = await _service.version(session, user_id, artifact_id, version, agent_id=agent_id)
            target = file_path(artifact.type, path)
        except (ArtifactError, NotFoundError) as exc:
            return f"Error: {exc}"
        files = row.files or {}
        entry = ENTRY_FILES.get(artifact.type)
        if target is not None and target not in files:
            names = ", ".join([entry] + sorted(files)) if files else f"only {entry}"
            return f"Error: there's no file {target!r} in version {row.version}; its files: {names}."
        content = row.content if target is None else files[target]
        total = content.count("\n") + 1
        about = f'"{artifact.title}" ({artifact.type}), version {row.version} of {artifact.current_version}, '
        if files:
            about += f"files: {files_note(row.content, files, entry)}. Reading {target or entry}: "
        about += f"{len(content):,} characters, {total:,} lines."
        start, end = start_line or 1, min(end_line or total, total)
        if start > end:
            return f"{about} No lines {start}-{end_line}: give a range within 1-{total}."
        whole = (start, end) == (1, total)
        if find and find.strip():
            # Within the range given, if any.
            where = "" if whole else f" in lines {start}-{end}"
            found, count = find_lines(content, find, start, end)
            if not count:
                return f"{about} No line{where} contains {find.strip()!r}."
            return f"{about} {count} line(s){where} contain {find.strip()!r}. {_NUMBERS_NOTE}\n{found}"
        shown = "" if whole else f" Lines {start}-{end}."
        return f"{about}{shown} {_NUMBERS_NOTE}\n{numbered(content, start, end)}"

    tools = [
        StructuredTool.from_function(
            coroutine=write_artifact, name="write_artifact", args_schema=WriteArtifactInput,
            description="Create an artifact (a page, React component or document the user asked for), replace it "
            "completely, or add to its end. Its content never goes in the answer. If the result lists problems, the code "
            "doesn't parse: fix them with edit_artifact (when appending, once the last part is in).",
        ),
        StructuredTool.from_function(
            coroutine=edit_artifact, name="edit_artifact", args_schema=EditArtifactInput,
            description="Change an artifact with exact-text replacements: the way to make any change short of a "
            "redesign, keeping its existing design. Put every change the request needs in one call. Copy each `old` "
            "from what read_artifact (or an earlier edit's changed_lines) showed, without the line numbers. The "
            "result's changed_lines show the new text with its line numbers -- use them for a further edit instead "
            "of reading again. A rejected edit changes nothing and shows the closest text: retry from that. If the "
            "result lists problems, the code doesn't parse: fix them next.",
        ),
        StructuredTool.from_function(
            coroutine=read_artifact, name="read_artifact", args_schema=ReadArtifactInput,
            description="Read an artifact with line numbers before changing it, in one call: one range covering "
            "every part the change touches (start_line and end_line from its outline), find, or all of it for a "
            "change throughout. Never read back what you just wrote or edited: it is in your own message.",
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


# Artifacts whose outline the conversation's list shows: the most recently changed.
_OUTLINED_ARTIFACTS = 3


def thread_artifacts_note(artifacts: list[tuple[Artifact, str, dict | None]]) -> str:
    """The system prompt's list of this conversation's artifacts, given with
    their current content (entry file, other files; not shown): what a
    follow-up can refer to, and for the latest ones an outline of the entry
    file with line numbers -- where to read and edit. Empty when there are none."""
    if not artifacts:
        return ""
    recent = {a.id for a, *_ in sorted(artifacts, key=lambda row: row[0].updated_at, reverse=True)[:_OUTLINED_ARTIFACTS]}
    rows = []
    for artifact, content, files in artifacts:
        lines = content.count("\n") + 1
        size = files_note(content, files, ENTRY_FILES.get(artifact.type, "")) or f"{lines:,} lines"
        rows.append(f'- {artifact.id}: "{artifact.title}" ({artifact.type}, version {artifact.current_version}, {size})')
        parts = outline(artifact.type, content) if artifact.id in recent else []
        rows += [f"  {n}: {label}" for n, label in parts]
    return "## Artifacts in this conversation\nOutlines: line number, then the part that starts there.\n" + "\n".join(rows)
