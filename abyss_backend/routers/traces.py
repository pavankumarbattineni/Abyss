"""Tracing: the signed-in user's own LangSmith traces, as copied by
services/trace_sync.py. Every query is filtered by the caller's user id."""
import logging
from datetime import timedelta
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from langsmith.utils import (
    LangSmithAuthError,
    LangSmithConnectionError,
    LangSmithError,
    LangSmithRateLimitError,
)
from sqlalchemy import Date, Select, cast, func, or_, select

from utils.pagination import newest_first, older_than, split_page
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import Thread, Trace, TraceSpan, utcnow
from database.session import get_async_session
from schemas.trace import (
    TraceDayStat,
    TraceDetail,
    TraceListResponse,
    TraceModelStat,
    TraceSpanOut,
    TraceStats,
    TraceSummary,
    TraceSyncResponse,
    TraceThreadDetail,
    TraceThreadListResponse,
    TraceThreadSummary,
)
from services import trace_sync
from utils import langsmith_client
from utils.auth import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/traces", tags=["traces"])


def _since(days: int):
    return utcnow() - timedelta(days=days)


@router.get("", response_model=TraceListResponse)
async def list_traces(
    days: int = Query(7, ge=1, le=trace_sync.RETENTION_DAYS),
    status_filter: Optional[Literal["success", "error", "pending"]] = Query(None, alias="status"),
    kind: Optional[Literal["agent_turn", "thread_title"]] = None,
    q: Optional[str] = Query(None, max_length=200),
    cursor: Optional[str] = Query(None, max_length=200),
    limit: int = Query(25, ge=1, le=100),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The caller's traces, newest first."""
    filters = [Trace.user_id == user_id, Trace.start_time >= _since(days)]
    if status_filter:
        filters.append(Trace.status == status_filter)
    if kind:
        filters.append(Trace.kind == kind)
    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(or_(Trace.name.ilike(like), Trace.input_preview.ilike(like), Trace.output_preview.ilike(like)))

    total = (await session.execute(select(func.count()).select_from(Trace).where(*filters))).scalar_one()
    rows, next_cursor = split_page((await session.execute(
        select(Trace).where(*filters, *older_than(Trace.start_time, Trace.id, cursor))
        .order_by(*newest_first(Trace.start_time, Trace.id)).limit(limit + 1)
    )).scalars().all(), limit, lambda t: (t.start_time, t.id))
    last_synced = (await session.execute(
        select(func.max(Trace.synced_at)).where(Trace.user_id == user_id)
    )).scalar_one_or_none()
    return TraceListResponse(
        items=[TraceSummary.model_validate(r) for r in rows],
        total=total, next_cursor=next_cursor,
        enabled=langsmith_client.tracing_enabled(), last_synced_at=last_synced,
    )


@router.get("/stats", response_model=TraceStats)
async def trace_stats(
    days: int = Query(7, ge=1, le=trace_sync.RETENTION_DAYS),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Volume, errors, latency percentiles, tokens and cost for the period,
    per day and per model."""
    where = (Trace.user_id == user_id, Trace.start_time >= _since(days))
    p50 = func.percentile_cont(0.5).within_group(Trace.latency_ms)
    p95 = func.percentile_cont(0.95).within_group(Trace.latency_ms)
    totals = (await session.execute(select(
        func.count(), func.count().filter(Trace.status == "error"), p50, p95,
        func.coalesce(func.sum(Trace.total_tokens), 0), func.coalesce(func.sum(Trace.total_cost), 0),
        func.coalesce(func.sum(Trace.prompt_tokens), 0), func.coalesce(func.sum(Trace.cache_read_tokens), 0),
        func.coalesce(func.sum(Trace.cache_write_tokens), 0), func.coalesce(func.sum(Trace.reasoning_tokens), 0),
    ).where(*where))).one()

    day = cast(Trace.start_time, Date)
    by_day = (await session.execute(select(
        day, func.count(), func.count().filter(Trace.status == "error"), p50,
        func.coalesce(func.sum(Trace.total_tokens), 0), func.coalesce(func.sum(Trace.total_cost), 0),
        func.coalesce(func.sum(Trace.prompt_tokens), 0), func.coalesce(func.sum(Trace.cache_read_tokens), 0),
    ).where(*where).group_by(day).order_by(day))).all()

    by_model = (await session.execute(select(
        TraceSpan.model, func.count(), func.coalesce(func.sum(TraceSpan.total_tokens), 0),
        func.coalesce(func.sum(TraceSpan.total_cost), 0), func.avg(TraceSpan.latency_ms),
        func.coalesce(func.sum(TraceSpan.prompt_tokens), 0), func.coalesce(func.sum(TraceSpan.cache_read_tokens), 0),
    ).join(Trace, Trace.id == TraceSpan.trace_id)
     .where(*where, TraceSpan.run_type == "llm", TraceSpan.model.is_not(None))
     .group_by(TraceSpan.model).order_by(func.count().desc()))).all()

    count, errors = totals[0], totals[1]
    return TraceStats(
        days=days, traces=count, errors=errors,
        error_rate=round(errors / count, 4) if count else 0.0,
        p50_latency_ms=int(totals[2]) if totals[2] is not None else None,
        p95_latency_ms=int(totals[3]) if totals[3] is not None else None,
        total_tokens=int(totals[4]), total_cost=float(totals[5]),
        prompt_tokens=int(totals[6]), cache_read_tokens=int(totals[7]), cache_write_tokens=int(totals[8]),
        reasoning_tokens=int(totals[9]),
        by_day=[TraceDayStat(date=d.isoformat(), traces=c, errors=e,
                             p50_latency_ms=int(p) if p is not None else None,
                             total_tokens=int(t), total_cost=float(cost),
                             prompt_tokens=int(pt), cache_read_tokens=int(cr))
                for d, c, e, p, t, cost, pt, cr in by_day],
        by_model=[TraceModelStat(model=m, calls=c, total_tokens=int(t), total_cost=float(cost),
                                 avg_latency_ms=int(lat) if lat is not None else None,
                                 prompt_tokens=int(pt), cache_read_tokens=int(cr))
                  for m, c, t, cost, lat, pt, cr in by_model],
    )


# ── Threads: a conversation's traces together ───────────────────────────────

def _thread_stats(where: list) -> Select:
    """Per thread: its traces' counts, times, latency and tokens."""
    turn = Trace.kind == trace_sync.KIND_AGENT_TURN
    return (
        select(
            Trace.thread_id.label("thread_id"),
            func.max(Trace.agent_id).label("agent_id"),
            func.count().filter(turn).label("turns"),
            func.count().label("traces"),
            func.count().filter(Trace.status == "error").label("errors"),
            func.min(Trace.start_time).label("first_start"),
            func.max(Trace.start_time).label("last_start"),
            func.percentile_cont(0.5).within_group(Trace.latency_ms).filter(turn).label("p50"),
            func.percentile_cont(0.99).within_group(Trace.latency_ms).filter(turn).label("p99"),
            func.coalesce(func.sum(Trace.prompt_tokens), 0).label("prompt_tokens"),
            func.coalesce(func.sum(Trace.completion_tokens), 0).label("completion_tokens"),
            func.coalesce(func.sum(Trace.total_tokens), 0).label("total_tokens"),
            func.coalesce(func.sum(Trace.cache_read_tokens), 0).label("cache_read_tokens"),
            func.sum(Trace.total_cost).label("total_cost"),
        )
        .where(*where, Trace.thread_id.is_not(None))
        .group_by(Trace.thread_id)
    )


async def _thread_texts(session: AsyncSession, user_id: str, thread_ids: list[str], since) -> tuple[dict, dict, dict, dict]:
    """For these threads: the first turn's question, the last turn's answer
    (title calls left out), the latest error, and each thread's title."""
    if not thread_ids:
        return {}, {}, {}, {}
    where = (Trace.user_id == user_id, Trace.thread_id.in_(thread_ids),
             Trace.kind == trace_sync.KIND_AGENT_TURN, Trace.start_time >= since)
    first = dict((await session.execute(
        select(Trace.thread_id, Trace.input_preview).where(*where)
        .distinct(Trace.thread_id).order_by(Trace.thread_id, Trace.start_time.asc())
    )).all())
    last = dict((await session.execute(
        select(Trace.thread_id, Trace.output_preview).where(*where)
        .distinct(Trace.thread_id).order_by(Trace.thread_id, Trace.start_time.desc())
    )).all())
    errors = dict((await session.execute(
        select(Trace.thread_id, Trace.error)
        .where(Trace.user_id == user_id, Trace.thread_id.in_(thread_ids), Trace.start_time >= since,
               Trace.status == "error")
        .distinct(Trace.thread_id).order_by(Trace.thread_id, Trace.start_time.desc())
    )).all())
    titles = dict((await session.execute(
        select(Thread.id, Thread.title).where(Thread.id.in_(thread_ids), Thread.user_id == user_id)
    )).all())
    return first, last, errors, titles


def _thread_summary(row: Any, first: dict, last: dict, errors: dict, titles: dict) -> TraceThreadSummary:
    return TraceThreadSummary(
        thread_id=row.thread_id, title=titles.get(row.thread_id), agent_id=row.agent_id,
        turns=row.turns, traces=row.traces, errors=row.errors,
        first_input=first.get(row.thread_id), last_output=last.get(row.thread_id),
        first_start=row.first_start, last_start=row.last_start,
        p50_latency_ms=int(row.p50) if row.p50 is not None else None,
        p99_latency_ms=int(row.p99) if row.p99 is not None else None,
        last_error=errors.get(row.thread_id),
        prompt_tokens=int(row.prompt_tokens), completion_tokens=int(row.completion_tokens),
        total_tokens=int(row.total_tokens), cache_read_tokens=int(row.cache_read_tokens),
        total_cost=float(row.total_cost) if row.total_cost is not None else None,
    )


@router.get("/threads", response_model=TraceThreadListResponse)
async def list_trace_threads(
    days: int = Query(7, ge=1, le=trace_sync.RETENTION_DAYS),
    status_filter: Optional[Literal["success", "error"]] = Query(None, alias="status"),
    q: Optional[str] = Query(None, max_length=200),
    cursor: Optional[str] = Query(None, max_length=200),
    limit: int = Query(25, ge=1, le=100),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The caller's conversations that have traces in the period, most
    recently active first. `status=error`: those with a failed trace."""
    since = _since(days)
    where = [Trace.user_id == user_id, Trace.start_time >= since]
    if q and q.strip():
        like = f"%{q.strip()}%"
        matching = select(Trace.thread_id).where(
            *where, or_(Trace.input_preview.ilike(like), Trace.output_preview.ilike(like))
        )
        titled = select(Thread.id).where(Thread.user_id == user_id, Thread.title.ilike(like))
        where.append(or_(Trace.thread_id.in_(matching), Trace.thread_id.in_(titled)))
    stats = _thread_stats(where)
    if status_filter == "error":
        stats = stats.having(func.count().filter(Trace.status == "error") > 0)
    elif status_filter == "success":
        stats = stats.having(func.count().filter(Trace.status == "error") == 0)
    grouped = stats.subquery()

    total = (await session.execute(select(func.count()).select_from(grouped))).scalar_one()
    rows, next_cursor = split_page((await session.execute(
        select(grouped).where(*older_than(grouped.c.last_start, grouped.c.thread_id, cursor))
        .order_by(*newest_first(grouped.c.last_start, grouped.c.thread_id)).limit(limit + 1)
    )).all(), limit, lambda r: (r.last_start, r.thread_id))
    first, last, errors, titles = await _thread_texts(session, user_id, [r.thread_id for r in rows], since)
    last_synced = (await session.execute(
        select(func.max(Trace.synced_at)).where(Trace.user_id == user_id)
    )).scalar_one_or_none()
    return TraceThreadListResponse(
        items=[_thread_summary(r, first, last, errors, titles) for r in rows],
        total=total, next_cursor=next_cursor,
        enabled=langsmith_client.tracing_enabled(), last_synced_at=last_synced,
    )


@router.get("/threads/{thread_id}", response_model=TraceThreadDetail)
async def get_trace_thread(
    thread_id: str,
    days: int = Query(trace_sync.RETENTION_DAYS, ge=1, le=trace_sync.RETENTION_DAYS),
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    """One conversation's traces, oldest first, with its summary. Each
    trace's spans come from GET /traces/{id}, when it's opened."""
    since = _since(days)
    where = [Trace.user_id == user_id, Trace.start_time >= since, Trace.thread_id == thread_id]
    row = (await session.execute(_thread_stats(where))).one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No traces for this thread")
    traces = (await session.execute(
        select(Trace).where(*where).order_by(Trace.start_time.asc(), Trace.id.asc())
    )).scalars().all()
    first, last, errors, titles = await _thread_texts(session, user_id, [thread_id], since)
    return TraceThreadDetail(
        **_thread_summary(row, first, last, errors, titles).model_dump(),
        items=[TraceSummary.model_validate(t) for t in traces],
    )


@router.post("/sync", response_model=TraceSyncResponse)
async def sync_traces(user_id: str = Depends(get_current_user)):
    """Pull the caller's recent traces from LangSmith that are missing or
    were incomplete (the automatic sync after each run covers the rest)."""
    try:
        result = await trace_sync.sync_recent(user_id)
    except Exception as exc:
        logger.exception("Trace refresh failed")
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_sync_error(exc)) from exc
    return TraceSyncResponse(**result)


def _sync_error(exc: Exception) -> str:
    """Why a refresh failed, in words a user can act on (or report)."""
    if isinstance(exc, LangSmithAuthError) or "403" in str(exc) or "401" in str(exc):
        return "LangSmith rejected this server's API key, so traces can't be refreshed. Ask an administrator to check it."
    if isinstance(exc, LangSmithRateLimitError):
        return "LangSmith is busy right now. Try again in a minute."
    if isinstance(exc, LangSmithConnectionError):
        return "LangSmith is unreachable right now. Try again shortly."
    if isinstance(exc, LangSmithError):
        return "LangSmith returned an error, so traces couldn't be refreshed. Try again shortly."
    return "Traces couldn't be refreshed right now. Try again shortly."


@router.get("/{trace_id}", response_model=TraceDetail)
async def get_trace(
    trace_id: str,
    user_id: str = Depends(get_current_user),
    session: AsyncSession = Depends(get_async_session),
):
    trace = (await session.execute(
        select(Trace).where(Trace.id == trace_id, Trace.user_id == user_id)
    )).scalar_one_or_none()
    if trace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Trace not found")
    spans = (await session.execute(
        select(TraceSpan).where(TraceSpan.trace_id == trace_id).order_by(TraceSpan.position)
    )).scalars().all()
    return TraceDetail(
        **TraceSummary.model_validate(trace).model_dump(),
        spans=[TraceSpanOut.model_validate(s) for s in spans],
    )
