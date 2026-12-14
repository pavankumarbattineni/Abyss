import logging

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from constants import MESSAGE_PAGE_QUESTIONS
from sqlalchemy.ext.asyncio import AsyncSession

from database.session import get_async_session
from schemas.message import MessageCreate, MessageResponse
from schemas.pagination import CursorPage
from schemas.stream import ActiveStreamResponse, StreamStartResponse
from schemas.thread import ThreadCreate, ThreadCreateResponse, ThreadResponse, ThreadUpdate
from services.chat_service import ChatService
from services.thread_service import ThreadService
from utils.auth import get_current_user, get_current_user_flexible
from utils.errors import ConflictError
from utils.idempotency import idempotency_key, run_once
from utils.rate_limit import CHAT, enforce, per_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/threads", tags=["threads"])
thread_service = ThreadService()
chat_service = ChatService()


def _message_text(message: str) -> str:
    """The message as sent, without surrounding whitespace; empty is refused."""
    if not message.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="message cannot be empty",
        )
    return message.strip()


# Thread CRUD

@router.post("", response_model=ThreadCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_thread(
    request: ThreadCreate,
    user_id: str = Depends(get_current_user_flexible),
    session: AsyncSession = Depends(get_async_session),
    key: str | None = Depends(idempotency_key),
):
    """Create a new conversation thread, optionally with its first message.

    With ``message``, the thread, the message and its run are saved in one
    transaction (a failed send leaves no empty thread) and the run starts
    like POST /threads/{thread_id}/messages.

    Args:
        request: agent_id, and optionally the first message and its client_id.
        user_id: The authenticated user's ID.
        session: Async database session.

    Returns:
        ThreadCreateResponse with the new thread's ID (and the first message's run).

    Raises:
        HTTPException: 422 if the agent is not found or not owned by the user,
            or the message is empty.
    """
    message = _message_text(request.message) if request.message is not None else None
    if message is not None:
        await enforce(CHAT, user_id)  # a new chat with its first message is a send

    async def create() -> ThreadCreateResponse:
        thread = await thread_service.create(session, user_id, request)
        if message is None:
            return ThreadCreateResponse(thread_id=thread.id)
        stream = await chat_service.send_message(session, thread.id, user_id, message, request.client_id)
        return ThreadCreateResponse(thread_id=thread.id, stream=stream)

    # A retried new chat (same Idempotency-Key) returns the same thread and run.
    return await run_once(session, user_id, key, "threads.create", create, status.HTTP_201_CREATED)


@router.get("/{thread_id}", response_model=ThreadResponse)
async def get_thread(
    thread_id: str,
    user_id: str = Depends(get_current_user_flexible),
    session: AsyncSession = Depends(get_async_session),
):
    """Retrieve a specific thread by ID.

    Args:
        thread_id: The thread's ID.
        user_id: The authenticated user's ID.
        session: Async database session.

    Returns:
        ThreadResponse with thread details.

    Raises:
        HTTPException: 422 if thread not found or not owned by user.
    """
    return await thread_service.get_by_id(session, thread_id, user_id)


@router.patch("/{thread_id}", response_model=ThreadResponse)
async def update_thread_title(
    thread_id: str,
    request: ThreadUpdate,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Update the title of a thread.

    Args:
        thread_id: The thread's ID.
        request: ThreadUpdate body with new title string.
        user_id: The authenticated user's ID.
        session: Async database session.

    Returns:
        ThreadResponse with updated thread details.

    Raises:
        HTTPException: 422 if thread not found or not owned by user.
    """
    thread = await thread_service.update_title(session, thread_id, user_id, request.title)
    return thread


@router.delete("/{thread_id}")
async def delete_thread(
    thread_id: str,
    clear: bool = Query(False, description="Clear the conversation (the chat's /clear) instead of deleting the thread."),
    user_id: str = Depends(get_current_user_flexible),
    session: AsyncSession = Depends(get_async_session),
):
    """Soft-delete a thread and clean up checkpointer state; with ``clear``,
    keep the thread and clear only its conversation (thread_service.delete).

    Args:
        thread_id: The thread's ID.
        clear: Clear the conversation instead of deleting the thread.
        user_id: The authenticated user's ID.
        session: Async database session.

    Raises:
        NotFoundError: 404 if thread not found or not owned by user.
        ConflictError: 409 when clearing while an answer is still running.
    """
    # Clearing under a running answer would leave its answer and checkpoints
    # behind the /clear line; stop it first.
    if clear and (await chat_service.get_active_stream(session, thread_id, user_id)).stream_id:
        raise ConflictError("An answer is still running in this conversation. Stop it, then clear.")

    thread_name = await thread_service.delete(session, thread_id, user_id, clear=clear)

    return {
        "message": f"Conversation '{thread_name}' {'cleared' if clear else 'deleted successfully'}"
    }


# Messaging

@router.post(
    "/{thread_id}/messages",
    response_model=StreamStartResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(per_user(CHAT))],
)
async def send_message(
    thread_id: str,
    request: MessageCreate,
    user_id: str = Depends(get_current_user_flexible),
    session: AsyncSession = Depends(get_async_session),
):
    """Send a user message and start background generation.

    Returns immediately (202 Accepted) with a stream_id. Connect to
    GET /api/v1/streams/{stream_id} to receive tokens via SSE.

    Args:
        thread_id: The thread to post to.
        request: MessageCreate body with a ``message`` string.
        user_id: The authenticated user's ID.
        session: Async database session.

    Returns:
        StreamStartResponse with message_id, stream_id, status="PENDING".

    Raises:
        HTTPException: 422 if the message is empty or the agent is unavailable;
            404 if the thread doesn't exist (e.g. deleted while open).
    """
    return await chat_service.send_message(
        session, thread_id, user_id, _message_text(request.message), request.client_id,
    )


@router.get("/{thread_id}/messages", response_model=CursorPage[MessageResponse])
async def get_messages(
    thread_id: str,
    before: Optional[str] = Query(None, max_length=200),
    limit: int = Query(MESSAGE_PAGE_QUESTIONS, ge=1, le=50),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """One page of a thread: its newest ``limit`` questions, or those before
    ``before`` (a page's next_cursor), each with what followed it (answer,
    error notice, summary), oldest first within the page.

    Args:
        thread_id: The thread to query.
        before: The page after which older messages are wanted (its next_cursor).
        limit: Questions per page (10 by default: 10 questions and their answers).
        user_id: The authenticated user's ID.
        session: Async database session.

    Returns:
        CursorPage of MessageResponse objects; next_cursor is null at the start of the thread.

    Raises:
        HTTPException: 422 if thread not found or not owned by user.
    """
    return await chat_service.get_messages(session, thread_id, user_id, before, limit)


@router.get("/{thread_id}/active-stream", response_model=ActiveStreamResponse)
async def get_active_stream(
    thread_id: str,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The thread's answer in progress, if any (both fields null when none).

    An answer keeps running when its page is left; a page opening the thread
    later -- from the thread list or any link -- reconnects to it with this.

    Raises:
        HTTPException: 404 if the thread is not found or not owned by the user.
    """
    return await chat_service.get_active_stream(session, thread_id, user_id)
