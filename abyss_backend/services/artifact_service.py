"""Artifacts: pages, React components and documents the agent writes once and
then edits in place (abyss_agents/artifacts.py). Each answer that changes one
makes one version: further changes in the same answer (a fix after a check, a
page built in parts) amend it, and once the answer ends the version never
changes. The one place artifact data is read and written -- the agent's tools
and the Artifacts API both go through it.

An artifact belongs to the thread and agent it was written in: while either
is deleted (is_active false) it isn't listed; deleting them for good deletes it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from constants import ARTIFACT_MAX_CHARS, ARTIFACT_MAX_VERSIONS, ARTIFACT_TITLE_MAX_LENGTH, ARTIFACT_TYPES
from database.models import Agent, Artifact, ArtifactVersion, Thread, utcnow
from utils.errors import NotFoundError

# Characters of a document artifact shown on its card (lists never send content).
EXCERPT_CHARS = 200


class ArtifactError(ValueError):
    """A write or edit that can't be applied, said so the agent can correct it."""


@dataclass(frozen=True)
class Edit:
    old: str
    new: str


def apply_edits(content: str, edits: list[Edit]) -> str:
    """`content` with every edit applied, in order, as one change.

    Each `old` must appear exactly once in the content as it stands at that
    edit: never found, or found more than once, nothing is applied and the
    error says which edit and why, so the caller can re-read and retry.
    """
    if not edits:
        raise ArtifactError("No edits given.")
    for number, edit in enumerate(edits, 1):
        if not edit.old:
            raise ArtifactError(f"Edit {number}: `old` is empty; give the exact text to replace.")
        count = content.count(edit.old)
        if count == 0:
            raise ArtifactError(
                f"Edit {number}: the text to replace wasn't found. Nothing was changed: read the "
                "artifact again and copy the text exactly, including spaces and line breaks."
            )
        if count > 1:
            raise ArtifactError(
                f"Edit {number}: the text to replace appears {count} times. Nothing was changed: "
                "include more of the surrounding text so it matches exactly once."
            )
        content = content.replace(edit.old, edit.new, 1)
    return content


def numbered(content: str) -> str:
    """The content with 1-based line numbers, as the agent reads it."""
    lines = content.split("\n")
    width = len(str(len(lines)))
    return "\n".join(f"{n:>{width}}| {line}" for n, line in enumerate(lines, 1))


def _check_size(content: str) -> None:
    if len(content) > ARTIFACT_MAX_CHARS:
        raise ArtifactError(
            f"The artifact would be {len(content):,} characters; the limit is {ARTIFACT_MAX_CHARS:,}. "
            "Make it smaller."
        )


def _visible() -> tuple:
    """Artifacts whose thread and agent still exist."""
    return (Thread.is_active == True, Agent.is_active == True)  # noqa: E712


class ArtifactService:
    # --- writing (the agent's tools) ---------------------------------------

    async def _locked(self, session: AsyncSession, user_id: str, artifact_id: str) -> Artifact:
        """The artifact, locked until the transaction ends: two writes in one
        step can never take the same version number."""
        artifact = (await session.execute(
            select(Artifact)
            .where(Artifact.id == artifact_id, Artifact.user_id == user_id)
            .with_for_update()
        )).scalar_one_or_none()
        if artifact is None:
            raise NotFoundError("Artifact not found")
        return artifact

    async def _content(self, session: AsyncSession, artifact_id: str, version: int) -> str:
        content = (await session.execute(
            select(ArtifactVersion.content).where(
                ArtifactVersion.artifact_id == artifact_id, ArtifactVersion.version == version,
            )
        )).scalar_one_or_none()
        if content is None:
            raise NotFoundError("Artifact version not found")
        return content

    async def _add_version(
        self, session: AsyncSession, artifact: Artifact, content: str, note: str | None, stream_id: str | None,
    ) -> ArtifactVersion:
        """Saves `content` as the artifact's next version (and prunes the oldest
        beyond ARTIFACT_MAX_VERSIONS, keeping version 1) -- or, when the run that
        wrote the current version changes it again, as that version: one answer,
        one version (its first note kept unless it had none)."""
        _check_size(content)
        artifact.updated_at = utcnow()
        if stream_id:
            current = (await session.execute(select(ArtifactVersion).where(
                ArtifactVersion.artifact_id == artifact.id,
                ArtifactVersion.version == artifact.current_version,
                ArtifactVersion.stream_id == stream_id,
            ))).scalar_one_or_none()
            if current is not None:
                current.content, current.size = content, len(content)
                current.note = current.note or ((note or None) and note[:300])
                return current
        artifact.current_version += 1
        version = ArtifactVersion(
            artifact_id=artifact.id, version=artifact.current_version, content=content,
            size=len(content), note=(note or None) and note[:300], stream_id=stream_id,
        )
        session.add(version)
        oldest_kept = artifact.current_version - ARTIFACT_MAX_VERSIONS + 1
        if oldest_kept > 2:
            await session.execute(delete(ArtifactVersion).where(
                ArtifactVersion.artifact_id == artifact.id,
                ArtifactVersion.version > 1, ArtifactVersion.version < oldest_kept,
            ))
        return version

    async def create(
        self, session: AsyncSession, *, user_id: str, agent_id: str, thread_id: str,
        title: str, type: str, content: str, note: str | None = None, stream_id: str | None = None,
    ) -> Artifact:
        if type not in ARTIFACT_TYPES:
            raise ArtifactError(f"Unknown type {type!r}: use one of {', '.join(ARTIFACT_TYPES)}.")
        if not title.strip():
            raise ArtifactError("Give the artifact a short title.")
        if not content.strip():
            raise ArtifactError("The artifact is empty: write its content.")
        artifact = Artifact(
            user_id=user_id, agent_id=agent_id, thread_id=thread_id,
            title=title.strip()[:ARTIFACT_TITLE_MAX_LENGTH], type=type, current_version=0,
        )
        session.add(artifact)
        await session.flush()
        await self._add_version(session, artifact, content, note, stream_id)
        return artifact

    async def write(
        self, session: AsyncSession, user_id: str, artifact_id: str, content: str,
        *, append: bool, title: str | None = None, note: str | None = None, stream_id: str | None = None,
    ) -> Artifact:
        """`content` in place of the current version (optionally under a new
        title), or added to its end."""
        artifact = await self._locked(session, user_id, artifact_id)
        if title and title.strip() and not append:
            artifact.title = title.strip()[:ARTIFACT_TITLE_MAX_LENGTH]
        if append:
            content = await self._content(session, artifact.id, artifact.current_version) + content
        elif not content.strip():
            raise ArtifactError("The new content is empty.")
        await self._add_version(session, artifact, content, note, stream_id)
        return artifact

    async def edit(
        self, session: AsyncSession, user_id: str, artifact_id: str, edits: list[Edit],
        *, note: str | None = None, stream_id: str | None = None,
    ) -> Artifact:
        artifact = await self._locked(session, user_id, artifact_id)
        current = await self._content(session, artifact.id, artifact.current_version)
        await self._add_version(session, artifact, apply_edits(current, edits), note, stream_id)
        return artifact

    # --- reading -----------------------------------------------------------

    async def get(self, session: AsyncSession, user_id: str, artifact_id: str) -> Artifact:
        artifact = (await session.execute(
            select(Artifact)
            .join(Thread, Thread.id == Artifact.thread_id)
            .join(Agent, Agent.id == Artifact.agent_id)
            .where(Artifact.id == artifact_id, Artifact.user_id == user_id, *_visible())
        )).scalar_one_or_none()
        if artifact is None:
            raise NotFoundError("Artifact not found")
        return artifact

    async def version(
        self, session: AsyncSession, user_id: str, artifact_id: str, version: int | None = None,
    ) -> tuple[Artifact, ArtifactVersion]:
        """The artifact and one of its versions (the current one by default)."""
        artifact = await self.get(session, user_id, artifact_id)
        row = (await session.execute(
            select(ArtifactVersion).where(
                ArtifactVersion.artifact_id == artifact.id,
                ArtifactVersion.version == (version or artifact.current_version),
            )
        )).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Artifact version not found")
        return artifact, row

    async def versions(self, session: AsyncSession, artifact_id: str) -> list[ArtifactVersion]:
        """Every kept version, newest first, without content."""
        rows = await session.execute(
            select(ArtifactVersion.version, ArtifactVersion.note, ArtifactVersion.size, ArtifactVersion.created_at)
            .where(ArtifactVersion.artifact_id == artifact_id)
            .order_by(ArtifactVersion.version.desc())
        )
        return list(rows.all())

    async def for_thread(self, session: AsyncSession, thread_id: str) -> list[Artifact]:
        """A thread's artifacts, oldest first (the agent's prompt lists them)."""
        rows = await session.execute(
            select(Artifact).where(Artifact.thread_id == thread_id).order_by(Artifact.created_at)
        )
        return list(rows.scalars())

    async def page(
        self, session: AsyncSession, user_id: str, *, agent_id: Optional[str] = None, type: Optional[str] = None,
        query: Optional[str] = None, before: Optional[tuple[datetime, str]] = None, limit: int = 24,
    ) -> tuple[list[tuple[Artifact, str, int, str | None]], bool]:
        """(artifact, agent name, current size, excerpt) newest first, after the
        cursor `before` = (updated_at, id); and whether more follow."""
        current = and_(
            ArtifactVersion.artifact_id == Artifact.id, ArtifactVersion.version == Artifact.current_version,
        )
        stmt = (
            select(
                Artifact, Agent.name, ArtifactVersion.size,
                # Documents show their opening lines on the card; pages and components don't.
                func.left(ArtifactVersion.content, EXCERPT_CHARS),
            )
            .join(Thread, Thread.id == Artifact.thread_id)
            .join(Agent, Agent.id == Artifact.agent_id)
            .join(ArtifactVersion, current)
            .where(Artifact.user_id == user_id, *_visible())
        )
        if agent_id:
            stmt = stmt.where(Artifact.agent_id == agent_id)
        if type:
            stmt = stmt.where(Artifact.type == type)
        if query and query.strip():
            stmt = stmt.where(Artifact.title.ilike(f"%{query.strip()}%"))
        if before:
            updated_at, last_id = before
            stmt = stmt.where(or_(
                Artifact.updated_at < updated_at, and_(Artifact.updated_at == updated_at, Artifact.id < last_id),
            ))
        rows = (await session.execute(
            stmt.order_by(Artifact.updated_at.desc(), Artifact.id.desc()).limit(limit + 1)
        )).all()
        items = [(a, name, size, excerpt if a.type == "markdown" else None) for a, name, size, excerpt in rows[:limit]]
        return items, len(rows) > limit

    # --- managing (the Artifacts screen) -----------------------------------

    async def rename(self, session: AsyncSession, user_id: str, artifact_id: str, title: str) -> Artifact:
        artifact = await self.get(session, user_id, artifact_id)
        if not title.strip():
            raise ValueError("Title can't be empty")
        artifact.title = title.strip()[:ARTIFACT_TITLE_MAX_LENGTH]
        return artifact

    async def restore(self, session: AsyncSession, user_id: str, artifact_id: str, version: int) -> Artifact:
        """An earlier version saved again as the newest (history is never rewritten)."""
        await self.get(session, user_id, artifact_id)  # ownership and visibility
        artifact = await self._locked(session, user_id, artifact_id)
        if version == artifact.current_version:
            raise ValueError("That version is already the current one")
        content = await self._content(session, artifact.id, version)
        await self._add_version(session, artifact, content, f"Restored version {version}", None)
        return artifact

    async def delete(self, session: AsyncSession, user_id: str, artifact_id: str) -> None:
        artifact = await self.get(session, user_id, artifact_id)
        await session.delete(artifact)
