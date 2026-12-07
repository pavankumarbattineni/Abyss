import csv
import io
import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import Select, desc, func, select

from utils.pagination import newest_first, older_than, split_page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from database.models import Agent, StreamRecord, Thread, utcnow
from services.thread_service import count_active_threads
from schemas.usage import (
    TokenPrices, TokenTally, TokenUsageDay, TokenUsageModel, TokenUsageProvider,
    TokenUsageProviderModel, TokenUsageResponse,
    UsageRunItem, UsageRunListResponse, UsageSummaryResponse,
)
from utils.datetime_utils import to_storage_naive as _to_storage_naive
from constants import LLM_SOURCE_DEFAULT
from utils.pricing import cache_savings_usd, unit_prices
from utils.token_usage import PARTS, TokenCount, abyss_provider, run_parts

logger = logging.getLogger(__name__)

# Export is capped, not unbounded — protects the server from a pathological
# all-time-all-agents request holding a huge result set in memory. Reported
# explicitly via response headers when hit, never a silent truncation.
MAX_EXPORT_ROWS = 50_000

# Internal IDs (stream_id/thread_id/agent_id) are omitted from the exported
# file — it's meant for human reading/reporting, not for linking back into
# the app. They're still present in the JSON list response for the UI.
_CSV_COLUMNS = (
    "agent_name", "status",
    "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens", "total_tokens",
    "cost_usd", *(f"{part}_cost_usd" for part in PARTS), "cache_saved_usd",
    "llm_source", "provider", "model", "created_at", "completed_at",
)


# What _parts reads from a run.
_USAGE_COLUMNS = (
    StreamRecord.input_tokens, StreamRecord.cache_read_tokens, StreamRecord.cache_write_tokens,
    StreamRecord.output_tokens, StreamRecord.reasoning_tokens, StreamRecord.usage_breakdown,
    StreamRecord.cost_usd, StreamRecord.llm_provider, StreamRecord.llm_model, StreamRecord.llm_source,
)


def _parts(record: StreamRecord) -> dict[str, dict]:
    """The run's tokens and cost per part (utils/token_usage.py run_parts)."""
    totals = TokenCount(
        input_tokens=record.input_tokens or 0, cache_read_tokens=record.cache_read_tokens or 0,
        cache_write_tokens=record.cache_write_tokens or 0, output_tokens=record.output_tokens or 0,
        reasoning_tokens=record.reasoning_tokens or 0,
    )
    cost = float(record.cost_usd) if record.cost_usd is not None else None
    return run_parts(record.usage_breakdown, totals, (record.llm_provider, record.llm_model), cost)


def run_calls(record: StreamRecord) -> list[tuple[str | None, str | None, TokenCount, float | None, int]]:
    """A run's usage per model: (provider, model, tokens, cost, calls). Each
    part's calls are at their own model (a title or a specialist may use
    another than the answer); a run from before the per-part breakdown is
    all at its own model, at its saved cost."""
    totals = TokenCount(
        input_tokens=record.input_tokens or 0, cache_read_tokens=record.cache_read_tokens or 0,
        cache_write_tokens=record.cache_write_tokens or 0, output_tokens=record.output_tokens or 0,
        reasoning_tokens=record.reasoning_tokens or 0,
    )
    run_model = (record.llm_provider, record.llm_model)
    if not record.usage_breakdown:
        cost = float(record.cost_usd) if record.cost_usd is not None else None
        return [(record.llm_provider, record.llm_model, totals, cost, 0)] if totals else []
    merged: dict[tuple, list] = {}
    for entry in record.usage_breakdown:
        provider, model = (entry.get("provider"), entry.get("model")) if entry.get("model") else run_model
        count = TokenCount(**{k: int(entry.get(k) or 0) for k in (
            "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "reasoning_tokens")})
        slot = merged.setdefault((provider, model), [TokenCount(), None, 0])
        slot[0] = slot[0] + count
        cost = count.cost_usd(provider, model)
        if cost is not None:
            slot[1] = (slot[1] or 0.0) + cost
        slot[2] += int(entry.get("calls") or 0)
    return [(p, m, c, round(cost, 6) if cost is not None else None, calls) for (p, m), (c, cost, calls) in merged.items()]


def _tally(into: dict, count: TokenCount, cost: float | None, calls: int) -> None:
    into["input_tokens"] += count.input_tokens
    into["cache_read_tokens"] += count.cache_read_tokens
    into["cache_write_tokens"] += count.cache_write_tokens
    into["output_tokens"] += count.output_tokens
    into["reasoning_tokens"] += count.reasoning_tokens
    into["cost_usd"] += cost or 0.0
    into["calls"] += calls


def _blank() -> dict:
    return dict.fromkeys(("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens",
                          "reasoning_tokens", "cost_usd", "calls"), 0)


def _finish(values: dict) -> dict:
    out = dict(values)
    out["uncached_input_tokens"] = max(0, out["input_tokens"] - out["cache_read_tokens"] - out["cache_write_tokens"])
    out["total_tokens"] = out["input_tokens"] + out["output_tokens"]
    out["cost_usd"] = round(out["cost_usd"], 6)
    return out


def token_usage(records: list[StreamRecord], model: str | None) -> tuple[int, dict, dict, dict]:
    """(runs, totals, per day, per model) of these runs -- totals and days
    for `model` alone when given; per model always for every model."""
    totals, days, models = _blank(), {}, {}
    runs = 0
    for record in records:
        counted = False
        for provider, name, count, cost, calls in run_calls(record):
            key = name or "unknown"
            slot = models.setdefault(key, {**_blank(), "provider": provider, "model": key})
            _tally(slot, count, cost, calls)
            if model and key != model:
                continue
            counted = True
            _tally(totals, count, cost, calls)
            _tally(days.setdefault(record.created_at.date().isoformat(), _blank()), count, cost, calls)
        runs += counted
    return runs, totals, days, models


def provider_usage(records: list[StreamRecord], model: str | None) -> dict[tuple[str, str], dict]:
    """Usage per (provider, key source), each with its models -- for `model`
    alone when given, so the providers add up to token_usage's totals. A
    run's source covers all its calls: on the user's own key every model
    Abyss calls for it (answer, specialists, title) uses that key."""
    providers: dict[tuple[str, str], dict] = {}
    for record in records:
        source = getattr(record, "llm_source", None) or LLM_SOURCE_DEFAULT
        for provider, name, count, cost, calls in run_calls(record):
            key = name or "unknown"
            if model and key != model:
                continue
            vendor = abyss_provider(provider) or "unknown"
            slot = providers.setdefault((vendor, source), {**_blank(), "provider": vendor, "source": source, "models": {}})
            _tally(slot, count, cost, calls)
            _tally(slot["models"].setdefault(key, {**_blank(), "model": key, "provider": vendor}), count, cost, calls)
    return providers


def _provider_row(values: dict) -> TokenUsageProvider:
    models = []
    for item in values["models"].values():
        prices = unit_prices(item["provider"], item["model"])
        row = {k: v for k, v in _finish(item).items() if k != "provider"}
        models.append(TokenUsageProviderModel(**row, prices=TokenPrices(**prices) if prices else None))
    models.sort(key=lambda m: m.total_tokens, reverse=True)
    return TokenUsageProvider(**{**_finish({k: v for k, v in values.items() if k != "models"}), "models": models})


class UsageService:

    def _build_filtered_query(
        self,
        user_id: str,
        agent_id: Optional[str],
        start_date: Optional[datetime],
        end_date: Optional[datetime],
        provider: Optional[str],
        model: Optional[str],
        status: Optional[str],
    ) -> Select:
        """Build the filtered base query shared by list_runs and download_runs.

        Sharing this exact query-building logic (not just visually matching
        filter lists in two places) is what actually guarantees the export
        respects the same filters as the UI — the two can't drift apart.

        No is_active filtering on Thread/Agent: a run's cost already
        happened regardless of whether the thread or agent was later
        soft-deleted, so historical usage stays visible either way.
        """
        stmt = (
            select(StreamRecord, Thread.agent_id, Agent.name)
            .join(Thread, Thread.id == StreamRecord.thread_id)
            .join(Agent, Agent.id == Thread.agent_id)
            .where(Thread.user_id == user_id)
        )
        if agent_id:
            stmt = stmt.where(Thread.agent_id == agent_id)
        if start_date:
            stmt = stmt.where(StreamRecord.created_at >= _to_storage_naive(start_date))
        if end_date:
            stmt = stmt.where(StreamRecord.created_at <= _to_storage_naive(end_date))
        if provider:
            stmt = stmt.where(StreamRecord.llm_provider == provider)
        if model:
            stmt = stmt.where(StreamRecord.llm_model == model)
        if status:
            stmt = stmt.where(StreamRecord.status == status)
        return stmt

    def _row_to_item(self, record: StreamRecord, agent_id: str, agent_name: str) -> UsageRunItem:
        total_tokens = None
        if record.input_tokens is not None or record.output_tokens is not None:
            total_tokens = (record.input_tokens or 0) + (record.output_tokens or 0)
        return UsageRunItem(
            stream_id=record.id,
            thread_id=record.thread_id,
            agent_id=agent_id,
            agent_name=agent_name,
            status=record.status,
            input_tokens=record.input_tokens,
            cache_read_tokens=record.cache_read_tokens,
            cache_write_tokens=record.cache_write_tokens,
            output_tokens=record.output_tokens,
            reasoning_tokens=record.reasoning_tokens,
            total_tokens=total_tokens,
            cost_usd=float(record.cost_usd) if record.cost_usd is not None else None,
            cache_saved_usd=(
                cache_savings_usd(
                    record.llm_provider, record.llm_model, record.input_tokens or 0,
                    record.cache_read_tokens or 0, record.output_tokens or 0, record.cache_write_tokens or 0,
                )
                if record.cache_read_tokens or record.cache_write_tokens
                else None
            ),
            parts=_parts(record),
            llm_source=record.llm_source,
            provider=record.llm_provider,
            model=record.llm_model,
            created_at=record.created_at,
            completed_at=record.completed_at,
        )

    async def get_summary(self, session: AsyncSession, user_id: str) -> UsageSummaryResponse:
        """Overall usage summary for the authenticated user: aggregate
        queries, plus the usage columns of each run for the spend by part
        (each part priced at its own model, which SQL can't do).

        runs/spend come from one query over every thread the user ever had
        (a LEFT JOIN from Thread to StreamRecord, so spend on threads or
        agents deleted since is still counted -- it was really spent).
        total_threads is the active thread count, the same number the
        Profile page shows (see thread_service.count_active_threads).

        total_agents is necessarily a separate query — agents aren't 1:1
        with threads (an agent could have zero threads), so joining it into
        the same query would either undercount or require a second distinct
        join with its own counting subtleties for no real efficiency gain.
        """
        threads_result = await session.execute(
            select(
                func.count(StreamRecord.id),
                func.coalesce(func.sum(StreamRecord.cost_usd), 0),
            )
            .select_from(Thread)
            .outerjoin(StreamRecord, StreamRecord.thread_id == Thread.id)
            .where(Thread.user_id == user_id)
        )
        total_runs, total_spent = threads_result.one()
        total_threads = await count_active_threads(session, user_id)

        agents_result = await session.execute(
            select(func.count())
            .select_from(Agent)
            .where(
                Agent.user_id == user_id,
                Agent.parent_id.is_(None),
                Agent.is_active == True,
            )
        )
        total_agents = agents_result.scalar_one()

        # Prompt caching, per model (each has its own prices).
        cache_rows = (await session.execute(
            select(
                StreamRecord.llm_provider, StreamRecord.llm_model,
                func.coalesce(func.sum(StreamRecord.input_tokens), 0),
                func.coalesce(func.sum(StreamRecord.cache_read_tokens), 0),
                func.coalesce(func.sum(StreamRecord.cache_write_tokens), 0),
            )
            .join(Thread, Thread.id == StreamRecord.thread_id)
            .where(Thread.user_id == user_id)
            .group_by(StreamRecord.llm_provider, StreamRecord.llm_model)
        )).all()
        saved = 0.0
        for provider, model, inp, read, written in cache_rows:
            if read or written:
                # Output tokens cost the same either way, so they're left out.
                saved += cache_savings_usd(provider, model, int(inp), int(read), 0, int(written)) or 0.0

        # Spend per part, across every run (each run's parts priced at their own models).
        spend_by_part = dict.fromkeys(PARTS, 0.0)
        runs = await session.execute(
            select(StreamRecord)
            .options(load_only(*_USAGE_COLUMNS))  # not the answer text or reasoning
            .join(Thread, Thread.id == StreamRecord.thread_id)
            .where(Thread.user_id == user_id, StreamRecord.input_tokens.isnot(None))
        )
        for record in runs.scalars():
            for part, values in _parts(record).items():
                spend_by_part[part] += values["cost_usd"] or 0.0

        return UsageSummaryResponse(
            total_spent_usd=float(total_spent),
            total_threads=total_threads,
            total_runs=total_runs,
            total_agents=total_agents,
            input_tokens=sum(int(r[2]) for r in cache_rows),
            cache_read_tokens=sum(int(r[3]) for r in cache_rows),
            cache_write_tokens=sum(int(r[4]) for r in cache_rows),
            cache_saved_usd=round(saved, 6),
            spend_by_part={part: round(cost, 6) for part, cost in spend_by_part.items() if cost},
        )

    async def get_token_usage(
        self, session: AsyncSession, user_id: str, days: Optional[int], model: Optional[str],
    ) -> TokenUsageResponse:
        """Every run's tokens (the same records the summary adds up), per day
        and per model, over the last `days` days (None: all time)."""
        query = (
            select(StreamRecord)
            .options(load_only(StreamRecord.created_at, *_USAGE_COLUMNS))
            .join(Thread, Thread.id == StreamRecord.thread_id)
            .where(Thread.user_id == user_id, StreamRecord.input_tokens.isnot(None))
        )
        if days:
            query = query.where(StreamRecord.created_at >= utcnow() - timedelta(days=days))
        records = list((await session.execute(query)).scalars())
        runs, totals, by_day, by_model = token_usage(records, model)
        return TokenUsageResponse(
            days=days, model=model, runs=runs, totals=TokenTally(**_finish(totals)),
            by_day=[TokenUsageDay(date=d, **_finish(v)) for d, v in sorted(by_day.items())],
            by_model=sorted(
                (TokenUsageModel(**_finish(v)) for v in by_model.values()),
                key=lambda m: m.total_tokens, reverse=True,
            ),
            by_provider=sorted(
                (_provider_row(v) for v in provider_usage(records, model).values()),
                key=lambda p: (p.source != "byok", -p.total_tokens),
            ),
        )

    async def list_runs(
        self,
        session: AsyncSession,
        user_id: str,
        agent_id: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        status: Optional[str] = None,
        cursor: Optional[str] = None,
        limit: int = 20,
    ) -> UsageRunListResponse:
        """Paginated, filtered list of agent runs for the usage/cost page.

        Args:
            session: Active async database session.
            user_id: The authenticated user's ID — every run is scoped to
                threads this user owns.
            agent_id: Filter to one main agent (a run's agent is always the
                top-level agent that owns its thread; sub-agent usage is
                already folded into that same run's totals).
            start_date / end_date: Inclusive range on StreamRecord.created_at.
            provider / model / status: Exact-match filters.
            cursor: The previous page's next_cursor (None: the first page).
            limit: Rows per page.

        Returns:
            UsageRunListResponse with items, the total matching count and the
            next page's cursor. Always ordered newest-first.
        """
        base_stmt = self._build_filtered_query(
            user_id, agent_id, start_date, end_date, provider, model, status,
        )

        count_result = await session.execute(select(func.count()).select_from(base_stmt.subquery()))
        total = count_result.scalar_one()

        stmt = (
            base_stmt
            .where(*older_than(StreamRecord.created_at, StreamRecord.id, cursor))
            .order_by(*newest_first(StreamRecord.created_at, StreamRecord.id))
            .limit(limit + 1)
        )
        rows, next_cursor = split_page((await session.execute(stmt)).all(), limit, lambda row: (row[0].created_at, row[0].id))
        items = [self._row_to_item(record, aid, aname) for record, aid, aname in rows]
        return UsageRunListResponse(items=items, total=total, next_cursor=next_cursor)

    async def download_runs(
        self,
        session: AsyncSession,
        user_id: str,
        agent_id: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        status: Optional[str] = None,
    ) -> tuple[bytes, str, bool, int]:
        """Download every run matching the given filters (no pagination) as a
        CSV file — same filter-building code as list_runs, so the download
        always reflects exactly what the UI would show.

        Args:
            (filters mirror list_runs, minus page/page_size — the
            download covers everything matching, up to MAX_EXPORT_ROWS,
            always ordered newest-first)

        Returns:
            (file_bytes, content_type, was_truncated, total_matching_count).
            was_truncated is True when total_matching_count > MAX_EXPORT_ROWS
            — the caller surfaces this via a response header, not silently.
        """
        base_stmt = self._build_filtered_query(
            user_id, agent_id, start_date, end_date, provider, model, status,
        )

        count_result = await session.execute(select(func.count()).select_from(base_stmt.subquery()))
        total_matching = count_result.scalar_one()

        stmt = base_stmt.order_by(desc(StreamRecord.created_at)).limit(MAX_EXPORT_ROWS)
        result = await session.execute(stmt)
        items = [self._row_to_item(record, aid, aname) for record, aid, aname in result.all()]
        was_truncated = total_matching > MAX_EXPORT_ROWS

        content, content_type = self._to_csv(items)
        return content, content_type, was_truncated, total_matching

    def _row_values(self, item: UsageRunItem) -> list:
        return [
            item.agent_name, item.status,
            item.input_tokens, item.cache_read_tokens, item.cache_write_tokens, item.output_tokens, item.reasoning_tokens, item.total_tokens,
            item.cost_usd, *(item.parts[part].cost_usd if part in item.parts else None for part in PARTS),
            item.cache_saved_usd, item.llm_source, item.provider, item.model,
            item.created_at.isoformat() if item.created_at else None,
            item.completed_at.isoformat() if item.completed_at else None,
        ]

    def _to_csv(self, items: list[UsageRunItem]) -> tuple[bytes, str]:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(_CSV_COLUMNS)
        for item in items:
            writer.writerow(self._row_values(item))
        return buf.getvalue().encode("utf-8"), "text/csv"
