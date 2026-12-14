import asyncio
from uuid import UUID, uuid4
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import timedelta

from langchain_core.language_models import BaseChatModel
from langgraph.types import Command
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config import config
from constants import (
    CANCEL_GRACE_SECONDS,
    GRAPH_STEP_LIMIT,
    LLM_SOURCE_BYOK,
    LLM_SOURCE_DEFAULT,
    MESSAGE_PAGE_QUESTIONS,
    ORPHANED_STREAM_SECONDS,
    STREAM_ORPHAN_GRACE_SECONDS,
    REASONING_MODE_NATIVE,
    REASONING_MODE_NONE,
    STREAM_CLEANUP_DELAY_SECONDS,
    STREAM_STATUS_AWAITING_APPROVAL,
    STREAM_STATUS_CANCELLED,
    STREAM_STATUS_COMPLETED,
    STREAM_STATUS_FAILED,
    STREAM_STATUS_PENDING,
    STREAM_STATUS_RUNNING,
    SUB_AGENT_TIMEOUT_SECONDS,
    THREAD_TITLE_INPUT_MAX_CHARS,
    THREAD_TITLE_OUTPUT_MAX_CHARS,
    THREAD_TITLE_WAIT_SECONDS,
    PROGRESS_FLUSH_SECONDS,
    TOKEN_FLUSH_INTERVAL,
)
from database.checkpointer import get_checkpointer
from database.models import (
    Agent, LlmCredential, Message, MCPTool, Provider, ProviderModel,
    StreamRecord, Thread, User, utcnow,
)
from schemas.stream import ActiveStreamResponse, StreamStartResponse, ToolApprovalDecision, ToolApprovalGroup, ToolApprovalRequest
from services.trace_sync import KIND_AGENT_TURN, KIND_THREAD_TITLE, RUN_NAMES, sync_after_run
from utils.platform_llm import build_platform_llm, configured_default
from utils.token_usage import PART_BACKGROUND, PART_MAIN, TokenCount, UsageLedger
from utils.encryption import decrypt_value
from abyss_agents.caching import new_question
from abyss_agents.factory import build_agent
from abyss_agents.history import SUMMARY_EVENT
from abyss_agents.middleware import MODEL_ACTIVITY, ModelActivity
from services.stream_projector import StreamProjector
from utils.llm_providers import PROVIDERS, background_model, classify_llm_error
from utils.reasoning_effort import DEFAULT_EFFORT, specialist_effort, to_provider_effort
from utils.reasoning_steps import normalize_reasoning
from utils.structured_output import ask_structured
from utils.thread_title import TITLE_SYSTEM_PROMPT, ThreadTitle, clean_title, fallback_title, title_request
from utils.db import unique_violation
from utils.pagination import from_row_on, newest_first, older_than, split_page
from utils.errors import NotFoundError
import utils.stream_manager as stream_manager
from utils import stream_relay

logger = logging.getLogger(__name__)

_langsmith_cfg = config.get("LANGSMITH", {})


# Initialize LangSmith tracing if configured
if _langsmith_cfg.get("tracing_enabled", False):
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    if _langsmith_cfg.get("api_key"):
        os.environ["LANGCHAIN_API_KEY"] = _langsmith_cfg["api_key"]
    if _langsmith_cfg.get("project"):
        os.environ["LANGCHAIN_PROJECT"] = _langsmith_cfg["project"]


@dataclass(frozen=True)
class LlmResolution:
    llm: BaseChatModel
    provider: str
    model: str
    llm_source: str  # LLM_SOURCE_DEFAULT | LLM_SOURCE_BYOK — see constants.py
    # Specialists: the user's effort capped at Medium. Background work (summaries,
    # visual repair): the provider's cheaper model. Both `llm` when they'd be the same.
    specialist_llm: BaseChatModel
    background_llm: BaseChatModel
    # The thread title: the selected model itself, plain (no reasoning shown)
    # at its lowest effort -- a few words need no deep thinking.
    title_llm: BaseChatModel
    # The free Default models only: another Default model (and its name) to
    # answer with when this one's provider stays down.
    fallback: tuple[BaseChatModel, str] | None = None

    def agent_models(self) -> dict:
        """build_agent's model arguments."""
        return {
            "specialist_llm": self.specialist_llm,
            "background_llm": self.background_llm,
            "fallback": self.fallback,
        }


def _platform_fallback(rows: list, provider: str, model: str) -> tuple[BaseChatModel, str] | None:
    """Another Default model to switch to when `model`'s provider stays down:
    preferably on another provider (an outage is usually provider-wide)."""
    others = sorted((r for r in rows if r.model_name != model), key=lambda r: r.name == provider)
    for row in others:
        try:
            return build_platform_llm(row.name, row.model_name, row.reasoning_mode == REASONING_MODE_NATIVE), row.display_name
        except ValueError:  # no platform key for that provider
            continue
    return None


async def resolve_llm_for_agent(session: AsyncSession, agent_record: Agent) -> LlmResolution:
    """Build the LLM for the current turn: the model the agent's owner selected
    (users.llm_model_id), which every agent and chat of theirs uses.

    NULL means "Default": whichever provider_models row is flagged
    is_platform_default, on the platform's own key for that provider
    (utils/platform_llm.py). Any other selection requires the user to have a
    valid LlmCredential for that model's provider; there is no platform
    fallback for non-default selections.

    Returns provider/model/llm_source alongside the built LLM — callers that
    need to attribute token usage/cost (see _run_generation) would otherwise
    have to re-run this exact resolution a second time.

    A model flagged reasoning_mode='native' gets the provider's own reasoning
    output enabled; any other model is built plain (no thinking shown). Either
    way a BYOK model that has effort levels runs at
    the user's effort (users.reasoning_effort); the platform's own models run
    at their fixed level.
    """
    choice = (
        await session.execute(
            select(User.llm_model_id, User.llm_default_slot, User.reasoning_effort).where(User.id == agent_record.user_id)
        )
    ).first()
    llm_model_id, default_slot, user_effort = choice if choice else (None, None, DEFAULT_EFFORT)
    if llm_model_id is None:
        rows = (await session.execute(
            select(
                Provider.name, ProviderModel.model_name, ProviderModel.reasoning_mode, ProviderModel.display_name,
                ProviderModel.platform_slot, ProviderModel.is_platform_default,
            )
            .join(ProviderModel, ProviderModel.provider_id == Provider.id)
            .where(
                ProviderModel.is_active == True,
                (ProviderModel.platform_slot.isnot(None)) | (ProviderModel.is_platform_default == True),
            )
        )).all()
        # "Default - 1" / "Default - 2"; Default if that slot was emptied.
        row = next((r for r in rows if default_slot and r.platform_slot == default_slot), None) or next(
            (r for r in rows if r.is_platform_default), None
        )
        provider, model, mode = (row.name, row.model_name, row.reasoning_mode) if row else (
            *configured_default(), REASONING_MODE_NONE,
        )
        native = mode == REASONING_MODE_NATIVE
        llm = build_platform_llm(provider, model, native)  # fixed effort
        # The free Default models are already the small ones, at a fixed effort.
        return LlmResolution(
            llm=llm, provider=provider, model=model, llm_source=LLM_SOURCE_DEFAULT,
            specialist_llm=llm, background_llm=llm,
            title_llm=build_platform_llm(provider, model) if native else llm,
            fallback=_platform_fallback(rows, provider, model),
        )

    result = await session.execute(
        select(Provider.id, Provider.name, ProviderModel.model_name, ProviderModel.reasoning_mode)
        .join(ProviderModel, ProviderModel.provider_id == Provider.id)
        .where(ProviderModel.id == llm_model_id, ProviderModel.is_active == True)
    )
    row = result.first()
    if not row:
        raise ValueError("Your selected model is no longer available — choose another in the chat.")
    provider_id, provider, model, mode = row
    native = mode == REASONING_MODE_NATIVE
    effort = to_provider_effort(provider, model, user_effort)

    cred_result = await session.execute(
        select(LlmCredential).where(
            LlmCredential.user_id == agent_record.user_id,
            LlmCredential.provider_id == provider_id,
            LlmCredential.is_active == True,
        )
    )
    credential = cred_result.scalar_one_or_none()
    if not credential:
        raise ValueError(f"No {provider} API key configured — add one in Settings.")

    api_key = decrypt_value(credential.encrypted_api_key, purpose="llm")
    build = PROVIDERS[provider].build
    llm = build(model, api_key, native, effort)
    sub_effort = to_provider_effort(provider, model, specialist_effort(user_effort))
    title_effort = to_provider_effort(provider, model, "low")
    small = background_model(provider, model)
    return LlmResolution(
        llm=llm, provider=provider, model=model, llm_source=LLM_SOURCE_BYOK,
        specialist_llm=llm if sub_effort == effort else build(model, api_key, native, sub_effort),
        # Background work needs no reasoning; on the user's own key like the rest.
        background_llm=llm if small == model else build(small, api_key, False, None),
        title_llm=llm if not native and title_effort == effort else build(model, api_key, False, title_effort),
    )


async def _load_pending_interrupts(
    session: AsyncSession, stream_id: str, user_id: str
) -> tuple[StreamRecord, Thread, list]:
    """Load a stream's owning thread/agent, build its graph, and return the
    current list of pending Interrupt objects straight from the checkpoint.

    Shared by ChatService.resolve_tool_approvals (which also resumes) and
    ChatService.get_pending_approval (read-only, for reconnect/status-poll
    recovery) — both need the identical ownership-checked lookup.

    Args:
        session: Active async database session.
        stream_id: The StreamRecord.id to look up.
        user_id: The authenticated user's ID (ownership check via thread).

    Returns:
        (stream_record, thread, interrupts) — interrupts may be empty if the
        graph has nothing pending (e.g. already resolved).

    Raises:
        ValueError: If the stream/thread/agent isn't found or not owned by user_id.
    """
    stream_result = await session.execute(select(StreamRecord).where(StreamRecord.id == stream_id))
    stream_record = stream_result.scalar_one_or_none()
    if not stream_record:
        raise ValueError("Stream not found")

    thread_result = await session.execute(
        select(Thread).where(
            Thread.id == stream_record.thread_id,
            Thread.user_id == user_id,
            Thread.is_active == True,
        )
    )
    thread = thread_result.scalar_one_or_none()
    if not thread:
        raise NotFoundError("Thread not found")

    agent_result = await session.execute(
        select(Agent).where(Agent.id == thread.agent_id, Agent.is_active == True)
    )
    agent_record = agent_result.scalar_one_or_none()
    if not agent_record:
        raise ValueError("Agent not found or was deleted")

    llm_resolution = await resolve_llm_for_agent(session, agent_record)
    checkpointer = get_checkpointer()
    built = await build_agent(
        session, agent_record, llm_resolution.llm, checkpointer,
        **llm_resolution.agent_models(), thread_id=stream_record.thread_id,
    )
    thread_config = {"configurable": {"thread_id": thread.id}}
    state_snapshot = await built.graph.aget_state(thread_config)
    return stream_record, thread, list(state_snapshot.interrupts)


async def _generate_thread_title(
    model: LlmResolution,
    user_message: str,
    trace_meta: dict | None = None,
    trace_ids: list[str] | None = None,
    usage: UsageLedger | None = None,
) -> str | None:
    """A short, specific thread title for the opening message, written by the
    chat model the user selected (model.title_llm) -- no other model.

    The model replies in a schema (ThreadTitle; free text if structured output
    fails). The candidate is validated (see utils.thread_title): a reply or
    refusal is retried once, then replaced by a title from the message's key
    words. Only an LLM failure returns None, so the caller continues without a title.
    Tokens of every call are added to ``usage`` at that model's price (they are
    real spend: Tracing shows this call as its own trace, Usage counts it on the run).
    """
    try:
        def traced() -> dict:
            run_id = uuid4()
            if trace_ids is not None:
                trace_ids.append(str(run_id))
            return _trace_config(run_id, KIND_THREAD_TITLE, trace_meta)

        for retry in (False, True):
            messages = [
                {"role": "system", "content": TITLE_SYSTEM_PROMPT},
                {"role": "user", "content": title_request(user_message, retry=retry, max_chars=THREAD_TITLE_INPUT_MAX_CHARS)},
            ]
            parsed, response = await ask_structured(model.title_llm, ThreadTitle, messages, traced())
            if response is None:  # no structured output here: the same call as free text
                response = await model.title_llm.ainvoke(messages, config=traced())
                candidate = getattr(response, "text", None) or str(response.content)
            else:
                candidate = parsed.title if parsed else ""
            if usage is not None:  # background work, on the run's model
                usage.add(PART_BACKGROUND, model.provider, model.model, getattr(response, "usage_metadata", None) or {})
            title = clean_title(candidate)
            if title:
                return title[:THREAD_TITLE_OUTPUT_MAX_CHARS]
        return fallback_title(user_message)[:THREAD_TITLE_OUTPUT_MAX_CHARS]
    except Exception as exc:
        logger.warning("Thread title generation failed: %s", exc)
        return None


# Title tasks, kept referenced until done (asyncio holds only weak references).
_title_tasks: set[asyncio.Task] = set()


async def _title_thread(
    thread_id: str,
    model: LlmResolution,
    opening_message: str,
    trace_meta: dict | None,
    trace_ids: list[str],
    usage: UsageLedger,
    on_title: Callable[[str], None],
) -> None:
    """Generate the thread's title and save it in a session of its own, then
    tell the stream (on_title). Runs alongside the answer: it never waits for
    it, and nothing that happens to the answer (stop, failure) undoes it. A
    title the user set meanwhile is kept."""
    from database.session import async_session_maker

    title = await _generate_thread_title(model, opening_message, trace_meta, trace_ids, usage)
    if not title:
        return
    try:
        async with async_session_maker() as session:
            saved = await session.execute(
                update(Thread).where(Thread.id == thread_id, Thread.title.is_(None)).values(title=title)
            )
            await session.commit()
    except Exception:
        logger.exception("Thread %s: couldn't save the generated title", thread_id)
        return
    if saved.rowcount:
        on_title(title)


def _start_title_task(*args, **kwargs) -> asyncio.Task:
    task = asyncio.create_task(_title_thread(*args, **kwargs))
    _title_tasks.add(task)
    task.add_done_callback(_title_tasks.discard)
    return task


async def _await_title(task: asyncio.Task | None) -> None:
    """Let a running title task finish (bounded), so its event comes before
    "done" and its tokens count on the run. Shielded: stopping the run never
    stops the title."""
    if task is None or task.done():
        return
    try:
        await asyncio.wait_for(asyncio.shield(task), THREAD_TITLE_WAIT_SECONDS)
    except asyncio.TimeoutError:
        logger.warning("Thread title still running after %ss; the answer finishes without it", THREAD_TITLE_WAIT_SECONDS)


def _approval_payload(interrupts) -> dict:
    """SSE / status payload for pending approvals, in HumanInTheLoopMiddleware's native shape.

    Each interrupt value is {"action_requests": [{name, args, description}, ...],
    "review_configs": [{action_name, allowed_decisions}, ...]}. A decision for
    action_requests[i] goes at decisions[i] when resuming.
    """
    return {"interrupts": [{"interrupt_id": i.id, **i.value} for i in interrupts]}



# Background trace syncs, kept referenced until done (asyncio holds only weak
# references to tasks).
_trace_tasks: set[asyncio.Task] = set()


def _trace_config(run_id: UUID, kind: str, meta: dict | None) -> dict:
    """LangSmith run settings for one traced call: a pre-assigned run id (so
    the trace can be fetched exactly) and the metadata Tracing filters on."""
    return {
        "run_id": run_id,
        "run_name": RUN_NAMES[kind],
        "tags": ["abyss", kind],
        "metadata": {**(meta or {}), "abyss_kind": kind},
    }


def _schedule_trace_sync(trace_ids: list[str], user_id: str | None) -> None:
    if not trace_ids or not user_id:
        return
    task = asyncio.create_task(sync_after_run(list(trace_ids), user_id))
    _trace_tasks.add(task)
    task.add_done_callback(_trace_tasks.discard)


# Headline per failure kind, for the notice saved in the thread when a run fails.
_FAILURE_TITLES = {
    "provider_unavailable": "The model is busy right now",
    "provider_unreachable": "Couldn't reach the model",
    "provider_timeout": "The model took too long to answer",
    "rate_limited": "The model provider is rate limiting requests",
    "quota_exceeded": "Usage limit reached",
    "model_refused": "The model declined this request",
    "invalid_api_key": "There's a problem with the API key",
    "permission_denied": "No access to this model",
    "model_not_found": "This model isn't available",
    "request_too_large": "This conversation is too long",
    "sub_agent_timeout": "A specialist took too long",
}


def _failure_notice(code: str, message: str) -> str:
    """The friendly text shown in the chat when a run fails (role "error").

    Known failures keep their specific, actionable message; anything else gets
    a calm generic one -- the technical detail stays in the stream record and
    the trace, not in the conversation.
    """
    title = _FAILURE_TITLES.get(code)
    if title:
        return f"**{title}.** {message} Your question is saved."
    return (
        "**Something went wrong.** I couldn't finish this answer because of an unexpected "
        "problem. Please try again; your question is saved."
    )


async def _save_summary(
    session: AsyncSession,
    projector: StreamProjector,
    stream_id: str,
    thread_id: str,
    data: dict,
) -> str:
    """Save a conversation summary as a `summary` message placed just before the
    question that triggered it, and show it live. Returns the message id."""
    user_message_id = (await session.execute(
        select(StreamRecord.user_message_id).where(StreamRecord.id == stream_id)
    )).scalar_one_or_none()
    asked_at = None
    if user_message_id:
        asked_at = (await session.execute(
            select(Message.created_at).where(Message.id == user_message_id)
        )).scalar_one_or_none()
    message = Message(thread_id=thread_id, role="summary", content=str(data.get("content") or ""))
    if asked_at is not None:
        message.created_at = asked_at - timedelta(milliseconds=1)
    session.add(message)
    await session.commit()
    projector._emit("summary", {
        "message_id": message.id,
        "content": message.content,
        "created_at": message.created_at.isoformat(),
        "messages_summarized": data.get("messages_summarized"),
        "tokens_before": data.get("tokens_before"),
        "tokens_after": data.get("tokens_after"),
    })
    logger.info(
        "Conversation summarized | thread=%s messages=%s tokens %s -> %s",
        thread_id, data.get("messages_summarized"), data.get("tokens_before"), data.get("tokens_after"),
    )
    return message.id


_ACTIVE_STATUSES = (STREAM_STATUS_PENDING, STREAM_STATUS_RUNNING)


def _progress_due(new_tokens: int, seconds_since: float, changed: bool) -> bool:
    """Whether a running answer saves its progress now: every
    TOKEN_FLUSH_INTERVAL tokens, and every PROGRESS_FLUSH_SECONDS while
    anything else new arrived (reasoning steps, tool calls and results)."""
    return new_tokens >= TOKEN_FLUSH_INTERVAL or (changed and seconds_since >= PROGRESS_FLUSH_SECONDS)


@dataclass
class _RunState:
    """What a running generation has produced so far (kept in stream_manager),
    so a Stop can save the stopped reply on the generation's behalf."""

    thread_id: str
    projector: StreamProjector
    usage_values: Callable[[], dict]
    cost_usd: Callable[[], float | None]
    summary_message_ids: list[str] = field(default_factory=list)
    # The thread's last checkpoint before this turn; unknown until read.
    checkpoint_known: bool = False
    last_good_checkpoint_id: str | None = None


async def _save_stopped_reply(
    session: AsyncSession,
    stream_id: str,
    *,
    thread_id: str,
    partial_text: str,
    reasoning_steps: list[dict],
    usage: dict,
    cost_usd: float | None,
    summary_message_ids: list[str],
    checkpoint_known: bool,
    last_good_checkpoint_id: str | None,
) -> bool:
    """Save a stopped generation: its reply so far (is_partial, shown as
    "Agent was interrupted", also with no text yet), its reasoning and usage,
    the stream CANCELLED -- and take the thread back to its state before the
    turn. Exactly once: the stream is claimed first (only while it is still
    PENDING/RUNNING), so the generation and a Stop that saves on its behalf
    can't both save it. Returns whether this call saved it.
    """
    claimed = await session.execute(
        update(StreamRecord)
        .where(StreamRecord.id == stream_id, StreamRecord.status.in_(_ACTIVE_STATUSES))
        .values(status=STREAM_STATUS_CANCELLED, updated_at=utcnow())
    )
    if claimed.rowcount == 0:
        await session.rollback()
        return False
    # The turn's state is rolled back below, so a summary made in it no
    # longer applies: drop it from the chat too.
    if summary_message_ids:
        await session.execute(delete(Message).where(Message.id.in_(summary_message_ids)))
    partial_msg = Message(thread_id=thread_id, role="assistant", content=partial_text, is_partial=True)
    session.add(partial_msg)
    await session.flush()
    values: dict = {"assistant_message_id": partial_msg.id, "partial_content": None, **usage}
    if reasoning_steps:
        values["reasoning"] = json.dumps({"steps": reasoning_steps})
    if cost_usd is not None:
        values["cost_usd"] = cost_usd
    await session.execute(update(StreamRecord).where(StreamRecord.id == stream_id).values(**values))
    await session.commit()
    # Remove only the checkpoints written during the stopped turn; earlier
    # turns are kept so the next message has the whole conversation.
    if checkpoint_known:
        from database.checkpointer import delete_checkpoints_after
        await delete_checkpoints_after(thread_id, last_good_checkpoint_id)
    return True


async def stop_stream(stream_id: str) -> None:
    """Stop a generation and make sure its reply so far is saved.

    Cancels the generation task and gives it CANCEL_GRACE_SECONDS to save the
    stopped reply itself. If the stream is still not saved then -- the task
    didn't respond (stuck in a call that absorbs the cancel), or it runs
    nowhere any more (lost after a restart) -- it is saved here from the
    task's live state (or the last flushed state), so the chat, the stream
    record and the thread always agree that the reply was stopped.
    """
    task = stream_manager.get_task(stream_id)
    if task is not None and not task.done():
        task.cancel()
        await asyncio.wait({task}, timeout=CANCEL_GRACE_SECONDS)
    elif task is None and await stream_relay.alive(stream_id):
        # Running on another server: it stops it there and saves the reply.
        await stream_relay.request_stop(stream_id)
        await _wait_until_saved(stream_id, CANCEL_GRACE_SECONDS)
    if await _save_stopped_on_behalf(stream_id):
        logger.warning("Stream %s: saved the stopped reply on the generation's behalf", stream_id)
    if task is not None and not task.done():
        task.cancel()  # once more: a stuck task may let the next cancel through


async def _wait_until_saved(stream_id: str, timeout: float) -> None:
    """Until the stream is no longer running (saved by its own server), at most `timeout`."""
    from database.session import async_session_maker

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        async with async_session_maker() as session:
            status = (await session.execute(
                select(StreamRecord.status).where(StreamRecord.id == stream_id)
            )).scalar_one_or_none()
        if status not in _ACTIVE_STATUSES:
            return


async def stop_if_running_here(stream_id: str) -> None:
    """A stop request from another server (stream_relay): acted on by the one running it."""
    if stream_manager.is_task_running(stream_id):
        await stop_stream(stream_id)


async def _save_stopped_on_behalf(stream_id: str) -> bool:
    """Save a stopped stream that its own generation didn't save (see stop_stream)."""
    from database.session import async_session_maker

    state: _RunState | None = stream_manager.get_run_state(stream_id)
    async with async_session_maker() as session:
        record = await session.get(StreamRecord, stream_id)
        if record is None or record.status not in _ACTIVE_STATUSES:
            return False
        if state is not None:
            saved = await _save_stopped_reply(
                session, stream_id,
                thread_id=state.thread_id,
                partial_text="".join(state.projector.content_tokens),
                reasoning_steps=state.projector.steps_for_flush(),
                usage=state.usage_values(),
                cost_usd=state.cost_usd(),
                summary_message_ids=state.summary_message_ids,
                checkpoint_known=state.checkpoint_known,
                last_good_checkpoint_id=state.last_good_checkpoint_id,
            )
        else:
            # No live state in this process: what the last periodic flush saved.
            steps: list[dict] = []
            if record.reasoning:
                try:
                    steps = json.loads(record.reasoning).get("steps", [])
                except Exception:
                    steps = []
            saved = await _save_stopped_reply(
                session, stream_id,
                thread_id=record.thread_id,
                partial_text=record.partial_content or "",
                reasoning_steps=steps,
                usage={},
                cost_usd=None,
                summary_message_ids=[],
                checkpoint_known=False,
                last_good_checkpoint_id=None,
            )
    if saved and state is not None:
        state.projector._emit("error", {"message": "Stream cancelled", "code": "cancelled"})
        stream_manager.signal_done(stream_id)
    return saved


async def _run_generation(
    stream_id: str,
    thread_id: str,
    agent_id: str,
    user_message: str,
    resume_map: dict[str, dict] | None = None,
    starting_chunk_index: int = 0,
) -> None:
    """Background coroutine that drives LangGraph execution and streams chunks.

    Runs independently of any HTTP request. Creates its own DB session.
    Handles CancelledError (user cancel), ValueError (logic errors), and
    generic exceptions, always marking the StreamRecord terminal and signalling
    all waiting SSE clients before exiting.

    resume_map: when set, this call continues a previously-paused generation
    (see the tool_approval_required handling below) instead of starting a new
    turn — user_message is ignored in that case. Keyed by Interrupt.id, each
    value is a HumanInTheLoopMiddleware response ({"decisions": [...]}), so
    multiple simultaneous interrupts (e.g. parallel sub-agents each gated on a
    different tool) can be resumed in one call.
    """
    from database.session import async_session_maker

    async with async_session_maker() as session:
        # Set just before the tool-approval pause return below. Checked in the
        # `finally` block so pausing (not terminal) skips scheduling the
        # completion-oriented in-memory cleanup timer — see stream_manager
        # .schedule_cleanup_task's docstring for why that timer is unsafe here.
        paused_for_approval = False
        # Projects LangGraph events into SSE chunks and accumulates what is
        # persisted (answer text, reasoning steps, token usage). Seeded from the
        # StreamRecord below when resuming a paused run.
        projector = StreamProjector(
            lambda chunk: stream_manager.append_chunk(stream_id, chunk),
            starting_chunk_index=starting_chunk_index,
        )
        last_flush_count = 0  # projector.total_tokens at the last periodic flush
        last_flush_chunks = starting_chunk_index  # projector.chunk_index then
        last_flush_at = time.monotonic()
        # LangSmith traces this invocation produces (agent turn, title), synced
        # into Tracing when it ends -- whatever the outcome.
        trace_ids: list[str] = []
        summary_message_ids: list[str] = []  # summaries saved this turn (removed if cancelled)
        trace_meta: dict | None = None
        llm_provider_value: str | None = None  # set once resolved below; visible in except blocks too
        llm_model_value: str | None = None
        llm_source_value: str | None = None
        # A new thread's title is generated alongside its first answer
        # (_title_thread), by the run's own model. Its tokens count on this run
        # (projector.usage, as background work at that model's rate), so Usage totals
        # match Tracing (its own trace there).
        title_task: asyncio.Task | None = None
        stream_open = True  # the title's event is sent only while the stream is live

        def emit_title(title: str) -> None:
            if stream_open:
                projector._emit("thread_title", {"title": title})

        def usage_values() -> dict:
            return dict(
                **asdict(projector.usage.total()),
                usage_breakdown=projector.usage.to_json(),
                llm_source=llm_source_value,
                llm_provider=llm_provider_value,
                llm_model=llm_model_value,
            )

        def run_cost_usd() -> float | None:
            return projector.usage.cost_usd()

        run_state = _RunState(
            thread_id=thread_id, projector=projector, usage_values=usage_values,
            cost_usd=run_cost_usd, summary_message_ids=summary_message_ids,
        )
        stream_manager.set_run_state(stream_id, run_state)
        last_good_checkpoint_id: str | None = None

        try:
            await session.execute(
                update(StreamRecord)
                .where(StreamRecord.id == stream_id)
                .values(status=STREAM_STATUS_RUNNING, updated_at=utcnow())
            )
            await session.commit()

            if resume_map is not None:
                # A resumed run starts these accumulators empty by default, but
                # they must continue the SAME message's history across the pause
                # boundary — the final persist below overwrites the whole
                # Message.content / StreamRecord.reasoning, so anything from
                # before the pause has to be seeded back in here or it's lost.
                prior_result = await session.execute(
                    select(
                        StreamRecord.partial_content, StreamRecord.reasoning,
                        StreamRecord.usage_breakdown,
                        StreamRecord.input_tokens, StreamRecord.cache_read_tokens, StreamRecord.output_tokens,
                        StreamRecord.cache_write_tokens,
                    )
                    .where(StreamRecord.id == stream_id)
                )
                (prior_partial, prior_reasoning_json, prior_breakdown, prior_input, prior_cache_read,
                 prior_output, prior_cache_write) = prior_result.first()
                if prior_partial:
                    projector.content_tokens.append(prior_partial)
                if prior_reasoning_json:
                    try:
                        projector.reasoning_steps = json.loads(prior_reasoning_json).get("steps", [])
                    except Exception:
                        logger.warning("Stream %s: failed to parse prior reasoning JSON on resume", stream_id)
                # Token usage is a true accumulator across the pause boundary too.
                projector.usage = UsageLedger.from_json(prior_breakdown)
                if prior_breakdown is None:  # paused before runs kept a breakdown: its totals
                    projector.usage.add(PART_MAIN, None, None, TokenCount(
                        input_tokens=prior_input or 0, cache_read_tokens=prior_cache_read or 0,
                        output_tokens=prior_output or 0, cache_write_tokens=prior_cache_write or 0,
                    ))

            agent_result = await session.execute(
                select(Agent).where(Agent.id == agent_id, Agent.is_active == True)
            )
            agent_record = agent_result.scalar_one_or_none()
            if not agent_record:
                raise ValueError("Agent not found or was deleted")
            trace_meta = {
                "user_id": agent_record.user_id,
                "thread_id": thread_id,
                "agent_id": agent_id,
                "agent_name": agent_record.name,
                "stream_id": stream_id,
            }

            llm_resolution = await resolve_llm_for_agent(session, agent_record)
            # A new thread's title starts now, alongside the answer -- not after
            # it -- written by the model the user selected.
            if resume_map is None:
                current_title = await session.execute(select(Thread.title).where(Thread.id == thread_id))
                if current_title.scalar_one_or_none() is None:
                    opening = await session.execute(
                        select(Message.content)
                        .where(Message.thread_id == thread_id, Message.role == "user",
                               Message.is_active == True)  # noqa: E712 -- not one /clear removed
                        .order_by(Message.created_at.asc())
                        .limit(1)
                    )
                    title_task = _start_title_task(
                        thread_id, llm_resolution, opening.scalar_one_or_none() or user_message,
                        trace_meta, trace_ids, projector.usage, emit_title,
                    )
            # Unlike tokens/reasoning, provider/model/source don't need
            # resume-seeding — the selected model is resolved again here,
            # so every invocation (initial or resumed) re-derives the identical
            # value independently; nothing to carry across the pause boundary.
            llm_provider_value = llm_resolution.provider
            llm_model_value = llm_resolution.model
            llm_source_value = llm_resolution.llm_source
            # Calls that don't name their model are priced at the run's.
            projector.usage.run_model = (llm_provider_value, llm_model_value)
            checkpointer = get_checkpointer()
            built = await build_agent(
                session, agent_record, llm_resolution.llm, checkpointer,
                **llm_resolution.agent_models(), thread_id=thread_id,
            )
            graph = built.graph
            projector.sub_agent_names = built.sub_agent_names

            # Capture the latest checkpoint before this turn starts so that on
            # cancellation we can delete only the new (partial) checkpoints and
            # restore the thread to its last clean state — preserving all prior
            # conversation turns in the checkpoint history.
            thread_config = {"configurable": {"thread_id": thread_id}}
            pre_turn_tuple = await checkpointer.aget_tuple(thread_config)
            last_good_checkpoint_id = pre_turn_tuple.checkpoint["id"] if pre_turn_tuple else None
            run_state.last_good_checkpoint_id = last_good_checkpoint_id
            run_state.checkpoint_known = True

            graph_input = (
                Command(resume=resume_map) if resume_map is not None
                # Saved with the time it was asked, so later turns send it unchanged (abyss_agents/caching.py).
                else {"messages": [new_question(user_message)]}
            )
            # The model-call cap (MAX_AGENT_ITERATIONS) ends a run, with an answer;
            # the step limit only has to stay out of its way (GRAPH_STEP_LIMIT).
            turn_run_id = uuid4()
            trace_ids.append(str(turn_run_id))
            run_config = {
                "configurable": {"thread_id": thread_id},
                "recursion_limit": GRAPH_STEP_LIMIT,
                **_trace_config(turn_run_id, KIND_AGENT_TURN, trace_meta),
            }

            # The setup reads above opened a transaction: end it before the
            # model runs. A run can wait minutes on a model or a tool, and
            # Postgres closes a connection left idle inside a transaction
            # (Neon: idle_in_transaction_session_timeout = 5 min), which then
            # failed the answer at its first save. Ended here, the connection
            # goes back to the pool; each later save checks one out afresh
            # (pre-pinged) and commits at once, so none is held while waiting.
            await session.commit()

            # Every model chunk of this answer (main agent and specialists)
            # shows its model is alive; a call silent too long is given up
            # (RestartFailedReply). Set here, inherited by the graph's tasks.
            model_activity = ModelActivity()
            MODEL_ACTIVITY.set(model_activity)

            async for event in graph.astream_events(graph_input, run_config, version="v2"):
                if event.get("event") == "on_chat_model_stream":
                    model_activity.touch()
                if event.get("event") == "on_custom_event" and event.get("name") == SUMMARY_EVENT:
                    summary_message_ids.append(
                        await _save_summary(session, projector, stream_id, thread_id, event.get("data") or {})
                    )
                    continue
                projector.handle(event)

                # Periodic crash-recovery flush (_progress_due). total_tokens and
                # chunk_index only grow, so the differences never go negative.
                if _progress_due(
                    projector.total_tokens - last_flush_count,
                    time.monotonic() - last_flush_at,
                    projector.chunk_index != last_flush_chunks,
                ):
                    steps_to_persist = projector.steps_for_flush()
                    await session.execute(
                        update(StreamRecord)
                        .where(StreamRecord.id == stream_id)
                        .values(
                            partial_content="".join(projector.content_tokens) if projector.content_tokens else None,
                            reasoning=json.dumps({"steps": steps_to_persist}) if steps_to_persist else None,
                            total_chunks=projector.chunk_index,
                            updated_at=utcnow(),
                            **usage_values(),
                        )
                    )
                    await session.commit()
                    last_flush_count = projector.total_tokens
                    last_flush_chunks = projector.chunk_index
                    last_flush_at = time.monotonic()

            # The splitter always holds back up to _max_lookahead trailing chars
            # in case they're the start of a reasoning tag, so this final flush's
            # output must be emitted as SSE chunks too, or the last few
            # characters never reach a live client before "done" fires.
            projector.finish()

            # ── Paused for tool approval? ──────────────────────────────────
            # A gated tool call raised an interrupt inside the graph — astream_events
            # simply stops yielding at that point rather than raising, so this is
            # detected after the loop by checking the checkpoint for pending
            # interrupts, not via an exception.
            state_snapshot = await graph.aget_state(thread_config)
            if state_snapshot.interrupts:
                await _await_title(title_task)
                paused = await session.execute(
                    update(StreamRecord)
                    .where(StreamRecord.id == stream_id, StreamRecord.status.in_(_ACTIVE_STATUSES))
                    .values(
                        status=STREAM_STATUS_AWAITING_APPROVAL,
                        partial_content="".join(projector.content_tokens) if projector.content_tokens else None,
                        reasoning=json.dumps({"steps": projector.reasoning_steps}) if projector.reasoning_steps else None,
                        total_chunks=projector.chunk_index + 1,
                        updated_at=utcnow(),
                        **usage_values(),
                    )
                )
                if paused.rowcount == 0:  # stopped meanwhile, and saved as stopped
                    await session.rollback()
                    stream_manager.signal_done(stream_id)
                    return
                await session.commit()
                projector._emit("tool_approval_required", _approval_payload(state_snapshot.interrupts))
                stream_manager.signal_done(stream_id)
                paused_for_approval = True
                logger.info("Stream %s paused for tool approval (%d chunks)", stream_id, projector.chunk_index)
                return

            full_content = "".join(projector.content_tokens)
            if not full_content:
                raise ValueError("Agent returned no response")

            assistant_msg = Message(thread_id=thread_id, role="assistant", content=full_content)
            session.add(assistant_msg)
            await session.flush()

            # The title, started with the answer, is normally ready by now; its
            # event must come before "done" (SSE consumers stop on done).
            await _await_title(title_task)

            cost_usd = run_cost_usd()
            run_usage = usage_values()
            completed = await session.execute(
                update(StreamRecord)
                .where(StreamRecord.id == stream_id, StreamRecord.status.in_(_ACTIVE_STATUSES))
                .values(
                    status=STREAM_STATUS_COMPLETED,
                    assistant_message_id=assistant_msg.id,
                    partial_content=None,
                    reasoning=json.dumps({"steps": projector.reasoning_steps}) if projector.reasoning_steps else None,
                    total_chunks=projector.chunk_index + 1,  # with the "done" chunk sent below
                    cost_usd=cost_usd,
                    completed_at=utcnow(),
                    updated_at=utcnow(),
                    **run_usage,
                )
            )
            if completed.rowcount == 0:
                # Stopped while finishing, and already saved as stopped: keep that.
                await session.rollback()
                stream_manager.signal_done(stream_id)
                return
            await session.commit()
            # "done" only once the answer and its steps are saved: a client that
            # fetches the thread on "done" gets them.
            projector._emit("done", {"message_id": assistant_msg.id, "total_chunks": projector.chunk_index})
            stream_manager.signal_done(stream_id)
            logger.info("Stream %s completed (%d chunks)", stream_id, projector.chunk_index)

        except asyncio.CancelledError:
            logger.info("Stream %s cancelled", stream_id)
            saved = False
            try:
                await session.rollback()
                projector.abort()  # close any open reasoning block
                saved = await _save_stopped_reply(
                    session, stream_id,
                    thread_id=thread_id,
                    partial_text="".join(projector.content_tokens),
                    reasoning_steps=projector.reasoning_steps,
                    # A cancelled run still consumed real tokens: record and cost them.
                    usage=usage_values(),
                    cost_usd=run_cost_usd(),
                    summary_message_ids=summary_message_ids,
                    checkpoint_known=run_state.checkpoint_known,
                    last_good_checkpoint_id=last_good_checkpoint_id,
                )
            except BaseException:
                logger.exception("Stream %s: couldn't save the stopped reply", stream_id)
            if saved:
                projector._emit("error", {"message": "Stream cancelled", "code": "cancelled"})
            stream_manager.signal_done(stream_id)
            raise

        except (Exception, BaseExceptionGroup) as exc:
            real_exc = exc
            while isinstance(real_exc, BaseExceptionGroup) and real_exc.exceptions:
                real_exc = real_exc.exceptions[0]

            # asyncio.TimeoutError / TimeoutError both have an empty __str__ on Python 3.11+;
            # use a meaningful message instead of repr() to avoid confusing users.
            if isinstance(real_exc, (asyncio.TimeoutError, TimeoutError)):
                error_msg = f"Sub-agent timed out (exceeded {SUB_AGENT_TIMEOUT_SECONDS}s)"
                error_code = "sub_agent_timeout"
            else:
                classified_code, classified_msg = classify_llm_error(real_exc)
                if classified_code:
                    error_msg = classified_msg
                    error_code = classified_code
                else:
                    error_msg = repr(real_exc) if not str(real_exc) else str(real_exc)
                    error_code = "generation_failed"
            logger.exception("Stream %s failed: %s", stream_id, exc)
            # What the user sees: a short, plain explanation saved in the thread
            # (so it survives a reload), never a raw exception.
            notice = _failure_notice(error_code, error_msg)
            notice_id: str | None = None
            try:
                await session.rollback()
                failed_values: dict = {}
                # Keep whatever answer had already streamed, as a cancel does.
                partial_text = "".join(projector.content_tokens)
                if partial_text:
                    partial_msg = Message(thread_id=thread_id, role="assistant", content=partial_text, is_partial=True)
                    session.add(partial_msg)
                    await session.flush()
                    failed_values["assistant_message_id"] = partial_msg.id
                notice_msg = Message(thread_id=thread_id, role="error", content=notice)
                session.add(notice_msg)
                await session.flush()
                notice_id = notice_msg.id
                # A failed run still consumed real tokens up to the point of
                # failure (e.g. the model answered but content assembly
                # errored afterward) — record and cost them.
                failed = await session.execute(
                    update(StreamRecord)
                    .where(StreamRecord.id == stream_id, StreamRecord.status.in_(_ACTIVE_STATUSES))
                    .values(
                        status=STREAM_STATUS_FAILED,
                        error_message=error_msg,
                        cost_usd=run_cost_usd(),
                        updated_at=utcnow(),
                        **failed_values,
                        **usage_values(),
                    )
                )
                if failed.rowcount == 0:  # stopped meanwhile, and saved as stopped
                    await session.rollback()
                    notice = ""
                else:
                    await session.commit()
            except Exception:
                logger.exception("Stream %s: could not record the failure", stream_id)
            if notice:
                projector._emit("error", {"message": notice, "code": error_code, "message_id": notice_id})
            stream_manager.signal_done(stream_id)

        finally:
            stream_open = False
            _schedule_trace_sync(trace_ids, (trace_meta or {}).get("user_id"))
            # Keep the in-memory buffer for a minute so reconnecting clients
            # can replay; then clean up all state for this stream. Skipped when
            # pausing for tool approval — that's not a terminal state, and the
            # wait for a decision can easily exceed that; wiping the live
            # buffer/queue/task registration while a resumed run is (or will
            # soon be) using the same stream_id would tear down live state out
            # from under a connected client. schedule_cleanup_task also
            # self-cancels any stale timer from a prior run of this stream_id.
            if not paused_for_approval:
                stream_manager.schedule_cleanup_task(stream_id, delay=STREAM_CLEANUP_DELAY_SECONDS)


async def _is_left_over(record: StreamRecord) -> bool:
    """A PENDING/RUNNING stream whose generation runs nowhere: not in this
    process, and no server holds its lease (stream_relay). Without Redis to
    ask: untouched for ORPHANED_STREAM_SECONDS (a live run in another process,
    e.g. during a deploy, flushes its progress well within that)."""
    if record.status not in _ACTIVE_STATUSES or stream_manager.is_task_running(record.id):
        return False
    alive = await stream_relay.alive(record.id)
    if alive is not None:
        return not alive and _older_than(record, STREAM_ORPHAN_GRACE_SECONDS)
    return _older_than(record, ORPHANED_STREAM_SECONDS)


def _older_than(record: StreamRecord, seconds: float) -> bool:
    """Untouched (no progress saved) for `seconds`; a run just created may not hold its lease yet."""
    updated = record.updated_at or record.created_at
    return updated is None or (utcnow() - updated).total_seconds() > seconds


_IN_PROGRESS = (
    "A generation is already in progress for this thread "
    "(it may be waiting on a tool approval decision)"
)


async def _sent_before(session: AsyncSession, thread_id: str, client_id: str | None) -> StreamStartResponse | None:
    """The run a message with this client id already started in this thread, if any."""
    if not client_id:
        return None
    row = (await session.execute(
        select(Message.id, StreamRecord.id)
        .join(StreamRecord, StreamRecord.user_message_id == Message.id)
        .where(Message.thread_id == thread_id, Message.client_id == client_id)
    )).first()
    return StreamStartResponse(message_id=row[0], stream_id=row[1]) if row else None


class ChatService:

    async def send_message(
        self,
        session: AsyncSession,
        thread_id: str,
        user_id: str,
        user_message: str,
        client_id: str | None = None,
    ) -> StreamStartResponse:
        """Validate, persist user message, create StreamRecord, start generation.

        Returns immediately (202) with a stream_id. The client connects to
        GET /threads/{thread_id}/stream/{stream_id} to receive tokens via SSE.

        Args:
            session: Active async database session.
            thread_id: The thread to send the message to.
            user_id: The authenticated user's ID.
            user_message: The raw user message text.
            client_id: The id the browser gave this message. Sent again (a retry,
                a double click), it returns the first send's run instead of
                starting another.

        Returns:
            StreamStartResponse with message_id, stream_id, and status="PENDING".

        Raises:
            ValueError: If the thread or agent is not found, or a stream is already active.
        """
        thread_result = await session.execute(
            select(Thread).where(
                Thread.id == thread_id,
                Thread.user_id == user_id,
                Thread.is_active == True,
            )
        )
        thread = thread_result.scalar_one_or_none()
        if not thread:
            raise NotFoundError("Thread not found")

        agent_result = await session.execute(
            select(Agent).where(Agent.id == thread.agent_id, Agent.is_active == True)
        )
        if not agent_result.scalar_one_or_none():
            raise ValueError("Agent not found")

        if client_id and (sent := await _sent_before(session, thread_id, client_id)):
            return sent

        # Block concurrent messages — one active stream per thread at a time
        active = await session.execute(
            select(StreamRecord).where(
                StreamRecord.thread_id == thread_id,
                StreamRecord.status.in_([
                    STREAM_STATUS_PENDING, STREAM_STATUS_RUNNING, STREAM_STATUS_AWAITING_APPROVAL,
                ]),
            )
        )
        existing = active.scalar_one_or_none()
        if existing is not None and await _is_left_over(existing):
            # A generation that runs nowhere any more (e.g. its Stop was lost):
            # save it as stopped, so the thread can go on.
            logger.warning("Stream %s was left running; saving it as stopped", existing.id)
            await _save_stopped_on_behalf(existing.id)
            await session.refresh(existing)
            if existing.status not in (*_ACTIVE_STATUSES, STREAM_STATUS_AWAITING_APPROVAL):
                existing = None
        if existing is not None:
            raise ValueError(_IN_PROGRESS)

        user_msg = Message(thread_id=thread_id, role="user", content=user_message, client_id=client_id)
        session.add(user_msg)
        # Sending a message is "using" the thread and its agent: both lists are
        # ordered by updated_at, so they move to the top. created_at is unchanged.
        used_at = utcnow()
        thread.updated_at = used_at
        await session.execute(update(Agent).where(Agent.id == thread.agent_id).values(updated_at=used_at))
        try:
            await session.flush()
            stream_record = StreamRecord(
                thread_id=thread_id,
                user_message_id=user_msg.id,
                status=STREAM_STATUS_PENDING,
            )
            session.add(stream_record)
            await session.commit()
        except IntegrityError as exc:
            # Another send got in first (the checks above passed for both): the
            # database's unique rules decide which one runs.
            await session.rollback()
            rule = unique_violation(exc)
            if rule == "uq_messages_thread_client" and (sent := await _sent_before(session, thread_id, client_id)):
                return sent
            if rule == "uq_stream_records_thread_active":
                raise ValueError(_IN_PROGRESS) from exc
            raise

        task = asyncio.create_task(
            _run_generation(
                stream_id=stream_record.id,
                thread_id=thread_id,
                agent_id=thread.agent_id,
                user_message=user_message,
            )
        )
        stream_manager.register_task(stream_record.id, task)

        return StreamStartResponse(
            message_id=user_msg.id,
            stream_id=stream_record.id,
            status=STREAM_STATUS_PENDING,
        )

    async def resolve_tool_approvals(
        self,
        session: AsyncSession,
        stream_id: str,
        user_id: str,
        request: ToolApprovalRequest,
    ) -> StreamStartResponse:
        """Resolve a paused generation's pending tool-approval interrupt(s) and resume it.

        Reads the actual pending interrupt values from the graph's checkpoint
        rather than trusting the client's tool_call_id/tool_name pairing, so a
        forged or stale request can't approve a call that isn't really pending.
        "Always Allow" flips MCPTool.permission_state to 'allowed' — a global
        change, since permission is per-tool, not per-agent — taking effect from
        the next turn for every agent that uses the tool.

        Args:
            session: Active async database session.
            stream_id: The StreamRecord.id currently AWAITING_APPROVAL.
            user_id: The authenticated user's ID.
            request: Per-interrupt decision groups from the approval UI.

        Returns:
            StreamStartResponse for the resumed generation (same stream_id).

        Raises:
            ValueError: If the stream/thread isn't found, isn't awaiting
                approval, or references an interrupt that is no longer pending.
        """
        # Atomically claim this stream before doing anything else: WHERE
        # status=AWAITING_APPROVAL matches at most once, so a concurrent
        # duplicate submission (double-click, retry) can't also proceed and
        # race a second Command(resume=...) against the same thread.
        claim = await session.execute(
            update(StreamRecord)
            .where(StreamRecord.id == stream_id, StreamRecord.status == STREAM_STATUS_AWAITING_APPROVAL)
            .values(status=STREAM_STATUS_RUNNING, updated_at=utcnow())
        )
        if claim.rowcount == 0:
            await session.rollback()
            raise ValueError("This stream has no pending tool approval")
        await session.commit()

        try:
            stream_record, thread, interrupts = await _load_pending_interrupts(session, stream_id, user_id)
            pending_by_id = {i.id: i.value for i in interrupts}
            if not pending_by_id:
                raise ValueError("No pending tool approval — it may have already been resolved")

            resume_map: dict[str, dict] = {}
            always_allow_tool_ids: set[str] = set()

            for group in request.approvals:
                interrupt_value = pending_by_id.get(group.interrupt_id)
                if interrupt_value is None:
                    raise ValueError(f"Interrupt '{group.interrupt_id}' is not pending")

                actions = interrupt_value["action_requests"]
                if len(group.decisions) != len(actions):
                    raise ValueError(
                        f"Interrupt '{group.interrupt_id}' needs {len(actions)} decision(s), "
                        f"got {len(group.decisions)}"
                    )

                resolved: list[dict] = []
                for action, decision in zip(actions, group.decisions):
                    if decision.type == "approve":
                        resolved.append({"type": "approve"})
                        if decision.always_allow and action.get("tool_id"):
                            always_allow_tool_ids.add(action["tool_id"])
                    else:
                        reject: dict = {"type": "reject"}
                        if decision.message:
                            reject["message"] = decision.message
                        resolved.append(reject)
                resume_map[group.interrupt_id] = {"decisions": resolved}

            if always_allow_tool_ids:
                await session.execute(
                    update(MCPTool)
                    .where(MCPTool.id.in_(always_allow_tool_ids))
                    .values(permission_state="allowed", updated_at=utcnow())
                )
                await session.commit()
                # Permission is per-tool, not per-agent: every agent that uses
                # the tool reads it when its next run starts (mcp_client).
            else:
                await session.commit()
        except Exception:
            # Nothing has resumed the graph yet at this point (that only
            # happens inside the _run_generation task created below) — safe
            # to hand the stream back to AWAITING_APPROVAL so the user (or a
            # corrected retry) can still resolve it, rather than stranding it
            # in RUNNING with nothing actually running.
            await session.rollback()
            await session.execute(
                update(StreamRecord)
                .where(StreamRecord.id == stream_id)
                .values(status=STREAM_STATUS_AWAITING_APPROVAL, updated_at=utcnow())
            )
            await session.commit()
            raise

        task = asyncio.create_task(
            _run_generation(
                stream_id=stream_record.id,
                thread_id=thread.id,
                agent_id=thread.agent_id,
                user_message="",
                resume_map=resume_map,
                starting_chunk_index=stream_record.total_chunks,
            )
        )
        stream_manager.register_task(stream_record.id, task)

        return StreamStartResponse(
            message_id=stream_record.user_message_id,
            stream_id=stream_record.id,
            status=STREAM_STATUS_PENDING,
        )

    async def get_pending_approval(
        self, session: AsyncSession, stream_id: str, user_id: str
    ) -> dict | None:
        """Fetch the current pending tool-approval payload straight from the
        graph's checkpoint — durable, independent of the ephemeral in-memory
        SSE buffer that originally carried the tool_approval_required event.

        Used to recover the payload when a client reconnects after that
        buffer has been cleaned up (or the server restarted) while a decision
        is still outstanding — the checkpoint itself never expires.

        Args:
            session: Active async database session.
            stream_id: The stream to check.
            user_id: The authenticated user's ID (ownership check via thread).

        Returns:
            {"interrupts": [...]} in the same shape as the SSE event's data,
            or None if the stream isn't AWAITING_APPROVAL, isn't found/owned,
            or has no pending interrupts (already resolved).
        """
        status_result = await session.execute(
            select(StreamRecord.status).where(StreamRecord.id == stream_id)
        )
        if status_result.scalar_one_or_none() != STREAM_STATUS_AWAITING_APPROVAL:
            return None
        try:
            _, _, interrupts = await _load_pending_interrupts(session, stream_id, user_id)
        except ValueError:
            return None
        if not interrupts:
            return None
        return _approval_payload(interrupts)

    async def deny_all_pending_approvals(
        self, session: AsyncSession, stream_id: str, user_id: str
    ) -> StreamStartResponse:
        """Used by DELETE /streams/{stream_id} when a stream is AWAITING_APPROVAL.

        Denies every pending gated tool call so the underlying LangGraph
        interrupt resolves cleanly, then lets the agent's natural follow-up
        run in the background — reuses resolve_tool_approvals rather than
        duplicating its atomic-claim/resume logic.

        Leaving the interrupt dangling instead (e.g. just marking the
        StreamRecord CANCELLED without resolving it) was verified empirically
        to break the thread going forward: a fresh message sent afterward on
        the same thread doesn't get processed — the graph silently replays
        the stale pending tool call instead of seeing the new message.

        This intentionally does not force-abort the follow-up generation the
        way cancelling a live RUNNING stream does — safely racing a resume
        against an immediate cancel isn't possible without risking that same
        dangling-interrupt bug, so "cancel" here means "stop waiting for my
        decision," not "abort everything immediately." The resulting
        follow-up generation can still be cancelled normally once it's
        RUNNING, the same as any other message.

        Args:
            session: Active async database session.
            stream_id: The stream currently AWAITING_APPROVAL.
            user_id: The authenticated user's ID.

        Returns:
            StreamStartResponse for the resumed (denial) generation.

        Raises:
            ValueError: If the stream has no pending tool approval.
        """
        _, _, interrupts = await _load_pending_interrupts(session, stream_id, user_id)
        if not interrupts:
            raise ValueError("This stream has no pending tool approval")
        deny_all = ToolApprovalRequest(
            approvals=[
                ToolApprovalGroup(
                    interrupt_id=i.id,
                    decisions=[ToolApprovalDecision(type="reject") for _ in i.value["action_requests"]],
                )
                for i in interrupts
            ]
        )
        return await self.resolve_tool_approvals(session, stream_id, user_id, deny_all)

    async def get_active_stream(self, session: AsyncSession, thread_id: str, user_id: str) -> ActiveStreamResponse:
        """The thread's answer in progress (running or waiting for a tool
        approval), so a page reopening the thread can reconnect to it -- the
        answer runs on whether or not anyone is watching. A run nothing works
        on any more (_is_left_over) isn't reported: there is nothing to
        reconnect to, and the next message saves it as stopped."""
        owned = await session.execute(
            select(Thread.id).where(Thread.id == thread_id, Thread.user_id == user_id, Thread.is_active == True)
        )
        if owned.scalar_one_or_none() is None:
            raise NotFoundError("Thread not found")
        result = await session.execute(
            select(StreamRecord)
            .where(
                StreamRecord.thread_id == thread_id,
                StreamRecord.status.in_([*_ACTIVE_STATUSES, STREAM_STATUS_AWAITING_APPROVAL]),
            )
            .order_by(StreamRecord.created_at.desc())
            .limit(1)
        )
        record = result.scalar_one_or_none()
        if record is None or await _is_left_over(record):
            return ActiveStreamResponse()
        return ActiveStreamResponse(stream_id=record.id, status=record.status)

    async def get_messages(
        self, session: AsyncSession, thread_id: str, user_id: str, before: str | None = None,
        limit: int = MESSAGE_PAGE_QUESTIONS,
    ) -> dict:
        """One page of a thread: its newest `limit` questions (or the ones before
        `before`, a previous page's next_cursor) with everything that followed
        each -- answer, error notice, summary -- oldest first. Paged by question,
        so a question and its answer are never on different pages, however many
        rows a turn left.

        Assistant messages include the reasoning dict from the associated
        StreamRecord so the UI can show query → reasoning → final response
        in one API call -- loaded for this page's answers only.
        """
        thread_result = await session.execute(
            select(Thread).where(
                Thread.id == thread_id,
                Thread.user_id == user_id,
                Thread.is_active == True,
            )
        )
        if not thread_result.scalar_one_or_none():
            raise NotFoundError("Thread not found")

        # Inactive: cleared by /clear (thread_service.delete with clear).
        in_range = [
            Message.thread_id == thread_id,
            Message.is_active == True,  # noqa: E712
            *older_than(Message.created_at, Message.id, before),
        ]
        # The page's questions, newest first, and one more to know if older ones remain.
        questions = (await session.execute(
            select(Message.created_at, Message.id)
            .where(*in_range, Message.role == "user")
            .order_by(*newest_first(Message.created_at, Message.id))
            .limit(limit + 1)
        )).all()
        page, next_cursor = split_page(questions, limit, lambda q: (q.created_at, q.id))
        if next_cursor:  # older questions remain: this page starts at its oldest question
            in_range.append(from_row_on(Message.created_at, Message.id, page[-1].created_at, page[-1].id))
        messages = (await session.execute(
            select(Message).where(*in_range).order_by(Message.created_at, Message.id)
        )).scalars().all()

        # Each answer's reasoning steps, from its run.
        answer_ids = [m.id for m in messages if m.role == "assistant"]
        stream_result = await session.execute(
            select(StreamRecord.assistant_message_id, StreamRecord.reasoning).where(
                StreamRecord.assistant_message_id.in_(answer_ids),
                StreamRecord.reasoning.isnot(None),
            )
        ) if answer_ids else []
        reasoning_map = {msg_id: normalize_reasoning(raw) for msg_id, raw in stream_result}

        result = []
        for msg in messages:
            entry = {
                "id": msg.id,
                "thread_id": msg.thread_id,
                "role": msg.role,
                "content": msg.content,
                "is_partial": msg.is_partial,
                "reasoning": reasoning_map.get(msg.id) if msg.role == "assistant" else None,
                "created_at": msg.created_at,
            }
            result.append(entry)

        return {"items": result, "next_cursor": next_cursor}
