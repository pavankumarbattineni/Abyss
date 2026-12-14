"""Artifacts: list, view, rename, restore, delete and open in chat what the agent wrote.

Artifacts are written by the agent (abyss_agents/artifacts.py); the user
manages them here. Every route is scoped to the caller's own artifacts
(services/artifact_service.py), and a version's content never changes, so
clients may cache it for good.
"""
import base64
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from constants import ARTIFACT_DATA_MAX_BYTES, ARTIFACT_THUMBNAIL_MAX_BYTES
from database.models import Artifact
from database.session import get_async_session
from schemas.artifact import (
    ArtifactChat,
    ArtifactContent,
    ArtifactDetail,
    ArtifactListResponse,
    ArtifactRename,
    ArtifactRestore,
    ArtifactSummary,
    ArtifactType,
)
from services.artifact_service import ArtifactService, image_type
from utils.auth import get_current_user

router = APIRouter(prefix="/artifacts", tags=["artifacts"])
artifact_service = ArtifactService()


def _encode_cursor(artifact: Artifact) -> str:
    return base64.urlsafe_b64encode(f"{artifact.updated_at.isoformat()}|{artifact.id}".encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        updated_at, artifact_id = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
        return datetime.fromisoformat(updated_at), artifact_id
    except Exception as exc:
        raise ValueError("Invalid cursor") from exc


def _summary(artifact: Artifact, agent_name: str, size: int, excerpt: Optional[str]) -> ArtifactSummary:
    return ArtifactSummary(
        id=artifact.id, title=artifact.title, type=artifact.type, agent_id=artifact.agent_id,
        agent_name=agent_name, thread_id=artifact.thread_id, current_version=artifact.current_version,
        size=size, excerpt=excerpt, thumbnail_version=artifact.thumbnail_version,
        created_at=artifact.created_at, updated_at=artifact.updated_at,
    )


async def _detail(session: AsyncSession, artifact: Artifact) -> ArtifactDetail:
    versions = await artifact_service.versions(session, artifact.id)
    return ArtifactDetail(
        id=artifact.id, title=artifact.title, type=artifact.type, agent_id=artifact.agent_id,
        thread_id=artifact.thread_id, thread_deleted=await artifact_service.thread_deleted(session, artifact),
        current_version=artifact.current_version, created_at=artifact.created_at, updated_at=artifact.updated_at,
        versions=[dict(v._mapping) for v in versions],
    )


@router.get("", response_model=ArtifactListResponse)
async def list_artifacts(
    agent_id: Optional[str] = Query(default=None, description="Only this agent's artifacts."),
    type: Optional[ArtifactType] = Query(default=None),
    q: Optional[str] = Query(default=None, max_length=100, description="Words in the title."),
    cursor: Optional[str] = Query(default=None, description="next_cursor of the previous page."),
    limit: int = Query(default=24, ge=1, le=60),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The caller's artifacts, most recently changed first, a page at a time."""
    items, more = await artifact_service.page(
        session, user_id, agent_id=agent_id, type=type, query=q,
        before=_decode_cursor(cursor) if cursor else None, limit=limit,
    )
    return ArtifactListResponse(
        items=[_summary(*item) for item in items],
        next_cursor=_encode_cursor(items[-1][0]) if more and items else None,
    )


@router.get("/{artifact_id}", response_model=ArtifactDetail)
async def get_artifact(
    artifact_id: str,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """An artifact and its version history (without content)."""
    return await _detail(session, await artifact_service.get(session, user_id, artifact_id))


@router.get("/{artifact_id}/versions/{version}", response_model=ArtifactContent)
async def get_artifact_version(
    artifact_id: str,
    version: int,
    response: Response,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """One version's content. Versions never change, so the browser may keep it."""
    _, row = await artifact_service.version(session, user_id, artifact_id, version)
    response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    return ArtifactContent(
        version=row.version, content=row.content, files=row.files or None, note=row.note, size=row.size,
        created_at=row.created_at,
    )


async def _read_capped(request: Request, limit: int) -> bytes:
    """The request body, refused (413) past `limit` bytes without reading it all."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"At most {limit:,} bytes.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"At most {limit:,} bytes.")
    return bytes(body)


@router.put("/{artifact_id}/thumbnail", status_code=status.HTTP_204_NO_CONTENT)
async def save_artifact_thumbnail(
    artifact_id: str,
    request: Request,
    version: int = Query(ge=1, description="The version the picture shows: must be the current one."),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Stores a small picture of a page or component (the raw JPEG, PNG or
    WebP bytes as the body), made in the browser from its live preview."""
    image = await _read_capped(request, ARTIFACT_THUMBNAIL_MAX_BYTES)
    await artifact_service.save_thumbnail(session, user_id, artifact_id, version, image)
    await session.commit()


@router.get("/{artifact_id}/thumbnail")
async def get_artifact_thumbnail(
    artifact_id: str,
    version: int = Query(ge=1),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The stored picture of `version` (404 when there's none of it). A
    version's picture never changes, so the browser may keep it."""
    image = await artifact_service.thumbnail(session, user_id, artifact_id, version)
    if not image:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No thumbnail for this version")
    return Response(
        content=image,
        media_type=image_type(image) or "application/octet-stream",
        headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/{artifact_id}/data")
async def get_artifact_data(
    artifact_id: str,
    response: Response,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
) -> dict[str, str]:
    """What a page or component has saved (its localStorage), as an object of
    text keys and values; {} when nothing. Its owner's only."""
    response.headers["Cache-Control"] = "no-store"
    return await artifact_service.data(session, user_id, artifact_id)


@router.put("/{artifact_id}/data", status_code=status.HTTP_204_NO_CONTENT)
async def save_artifact_data(
    artifact_id: str,
    request: Request,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Replaces what a page or component has saved, with the body: a JSON
    object of text keys and values ({} clears it). Kept across versions."""
    # JSON escapes can make the body several times the data it carries.
    body = await _read_capped(request, ARTIFACT_DATA_MAX_BYTES * 6 + 1024)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise ValueError("The body must be a JSON object of text keys and values.") from exc
    await artifact_service.save_data(session, user_id, artifact_id, data)
    await session.commit()


@router.patch("/{artifact_id}", response_model=ArtifactDetail)
async def rename_artifact(
    artifact_id: str,
    request: ArtifactRename,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    artifact = await artifact_service.rename(session, user_id, artifact_id, request.title)
    await session.commit()
    return await _detail(session, artifact)


@router.post("/{artifact_id}/restore", response_model=ArtifactDetail)
async def restore_artifact_version(
    artifact_id: str,
    request: ArtifactRestore,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Saves an earlier version again as the newest one (history is kept)."""
    artifact = await artifact_service.restore(session, user_id, artifact_id, request.version)
    await session.commit()
    return await _detail(session, artifact)


@router.delete("/{artifact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_artifact(
    artifact_id: str,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Deletes the artifact (a soft delete: it and its versions stay stored, hidden)."""
    await artifact_service.delete(session, user_id, artifact_id)
    await session.commit()


@router.post("/{artifact_id}/chat", response_model=ArtifactChat)
async def open_artifact_in_chat(
    artifact_id: str,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The thread to open the artifact in: its own, or -- when that was
    deleted -- a new thread of its agent, which it moves to."""
    thread_id = await artifact_service.open_in_chat(session, user_id, artifact_id)
    await session.commit()
    return ArtifactChat(thread_id=thread_id)
