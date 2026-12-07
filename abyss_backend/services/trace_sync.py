"""Copy LangSmith traces into Abyss's database.

Every chat turn (and thread-title call) runs with a pre-assigned LangSmith run
id and metadata (user, thread, agent, stream), so after the turn ends we fetch
exactly that trace -- no searching, no duplicates. LangSmith ingests runs a
few seconds after they finish (minutes for a long answer's hundreds of runs),
so the fetch retries for up to ~10 minutes until the trace is complete and
stable. That task lives in the server process, so a restart can still cut it
short: catch_up_forever re-checks LangSmith's recent traces on start and every
CATCH_UP_EVERY_S, and stores any that are missing or incomplete here. A trace
is late, then, never lost. The Tracing page's refresh does the same at once.

Storage rules: one `traces` row per trace (summary for lists/charts), one
`trace_spans` row per run. Inputs/outputs are trimmed to PAYLOAD_LIMIT chars
(an LLM call's messages keep their shape, shortened); LLM messages are
normalised to {role, content, tool_calls}. Tokens, costs, latency and first
token are LangSmith's own figures, so Tracing shows what LangSmith shows.
Rows older than RETENTION_DAYS are purged. A trace is only ever stored for
the user named in its own metadata.
"""
import asyncio
import json
import logging
import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from database.models import Trace, TraceSpan, User, utcnow
from database.session import async_session_maker
from utils import langsmith_client as ls
from utils.token_usage import TokenCount, abyss_provider

logger = logging.getLogger(__name__)

RETENTION_DAYS = 14
PAYLOAD_LIMIT = 16_000
PREVIEW_LIMIT = 300
ERROR_LIMIT = 4_000
# An LLM call's messages, when they don't fit: each older one shortened to
# MESSAGE_LIMIT chars, the newest to LAST_MESSAGE_LIMIT.
MESSAGE_LIMIT = 1_500
LAST_MESSAGE_LIMIT = 8_000
# After a turn: wait for LangSmith's ingestion, then retry until complete
# (~10 minutes in all; a long answer can take minutes to ingest).
SYNC_DELAYS_S = (3, 4, 6, 10, 15, 20, 30, 45, 60, 90, 120, 180)
# Catch-up: how often, and how far back, LangSmith is re-checked.
CATCH_UP_EVERY_S = 600
CATCH_UP_WINDOW = timedelta(days=2)

KIND_AGENT_TURN = "agent_turn"
KIND_THREAD_TITLE = "thread_title"
RUN_NAMES = {KIND_AGENT_TURN: "abyss.agent_turn", KIND_THREAD_TITLE: "abyss.thread_title"}

# Span metadata worth keeping (LangSmith/LangGraph keys; the rest is noise).
_META_KEYS = ("ls_provider", "ls_model_name", "ls_model_type", "ls_temperature", "ls_max_tokens",
              "langgraph_node", "langgraph_step", "langgraph_triggers", "agent_name", "abyss_kind",
              "agent_id", "thread_id", "stream_id", "revision_id")


# ── Pure helpers (unit-tested) ────────────────────────────────────────────────

def to_naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value


def latency_ms(start: datetime | None, end: datetime | None) -> int | None:
    if not start or not end:
        return None
    return max(0, round((end - start).total_seconds() * 1000))


def _text(content: Any) -> str:
    """Message content as text (strings, or lists of content blocks)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in ("text", "output_text", None):
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return str(content)


_ROLE_BY_TYPE = {"human": "user", "humanmessage": "user", "user": "user",
                 "ai": "assistant", "aimessage": "assistant", "aimessagechunk": "assistant", "assistant": "assistant",
                 "system": "system", "systemmessage": "system",
                 "tool": "tool", "toolmessage": "tool"}


def normalize_message(raw: Any) -> dict | None:
    """A LangChain message (plain dict or serialised `lc` constructor) as
    {role, content, tool_calls?, name?}; None if it isn't a message."""
    if not isinstance(raw, dict):
        return None
    data = raw.get("kwargs") if raw.get("lc") and isinstance(raw.get("kwargs"), dict) else raw
    kind = raw.get("id", [""])[-1] if raw.get("lc") and isinstance(raw.get("id"), list) else (data.get("type") or data.get("role") or "")
    role = _ROLE_BY_TYPE.get(str(kind).lower())
    if role is None:
        return None
    message: dict = {"role": role, "content": _text(data.get("content"))}
    calls = data.get("tool_calls") or (data.get("additional_kwargs") or {}).get("tool_calls") or []
    if calls:
        message["tool_calls"] = [
            {"name": c.get("name") or (c.get("function") or {}).get("name"),
             "args": c.get("args") if "args" in c else (c.get("function") or {}).get("arguments")}
            for c in calls if isinstance(c, dict)
        ]
    if data.get("name"):
        message["name"] = data["name"]
    return message


def _messages_in(value: Any) -> list[dict]:
    """Messages found in run inputs/outputs: {'messages': [...]} (possibly
    nested one level, as LLM inputs are) or LLM `generations`."""
    found: list[dict] = []
    if isinstance(value, dict):
        msgs = value.get("messages")
        if isinstance(msgs, list):
            flat = msgs[0] if len(msgs) == 1 and isinstance(msgs[0], list) else msgs
            found = [m for m in (normalize_message(x) for x in flat) if m]
        gens = value.get("generations")
        if not found and isinstance(gens, list):
            for group in gens:
                for gen in group if isinstance(group, list) else [group]:
                    if isinstance(gen, dict):
                        m = normalize_message(gen.get("message")) or (
                            {"role": "assistant", "content": _text(gen.get("text"))} if gen.get("text") else None
                        )
                        if m:
                            found.append(m)
    return found


def trim_payload(value: Any, limit: int = PAYLOAD_LIMIT) -> tuple[Any, bool]:
    """(value, truncated): small values unchanged; larger ones become a text
    preview of their JSON (`{"_truncated": "..."}`) so the row stays bounded."""
    if value is None:
        return None, False
    text = json.dumps(value, default=str, ensure_ascii=False)
    if len(text) <= limit:
        return json.loads(text), False
    return {"_truncated": text[:limit]}, True


def _message_id(message: Any) -> str | None:
    """A message's own id (a serialised `lc` message keeps it in kwargs)."""
    if not isinstance(message, dict):
        return None
    data = message.get("kwargs") if message.get("lc") and isinstance(message.get("kwargs"), dict) else message
    return data.get("id") if isinstance(data.get("id"), str) else None


def _is_human(message: Any) -> bool:
    return (normalize_message(message) or {}).get("role") == "user"


def turn_output(inputs: Any, outputs: Any) -> Any:
    """A turn's own output. The agent returns the whole conversation, so keep
    its messages from this turn's question on (the question is the input's
    last message; else the output's last human message). Anything else as-is."""
    if not isinstance(inputs, dict) or not isinstance(outputs, dict):
        return outputs
    asked, said = inputs.get("messages"), outputs.get("messages")
    if not isinstance(asked, list) or not asked or not isinstance(said, list):
        return outputs
    question = _message_id(asked[-1])
    start = next((i for i, m in enumerate(said) if question is not None and _message_id(m) == question), -1)
    if start < 0:
        start = next((i for i in range(len(said) - 1, -1, -1) if _is_human(said[i])), -1)
    return {**outputs, "messages": said[start:]} if start > 0 else outputs


def shape_payload(run_type: str, value: Any) -> tuple[Any, bool]:
    """Inputs/outputs as stored: LLM traffic as clean message lists, the rest
    as-is; then trimmed."""
    if run_type == "llm":
        messages = _messages_in(value)
        if messages:
            return fit_messages(messages)
    return trim_payload(value)


def _shorten(message: dict, limit: int) -> dict:
    content = message.get("content") or ""
    if len(content) <= limit:
        return message
    return {**message, "content": content[:limit] + f"\n\n… ({len(content) - limit:,} more characters)"}


def fit_messages(messages: list[dict], limit: int = PAYLOAD_LIMIT) -> tuple[dict, bool]:
    """An LLM call's messages within `limit` chars, still as messages (so
    Tracing can show them as a conversation): unchanged when they fit;
    otherwise each shortened, and the oldest left out until they fit -- the
    system prompt and the newest message are kept. A note marks the gap."""
    full = {"messages": messages}
    if len(json.dumps(full, default=str, ensure_ascii=False)) <= limit:
        return json.loads(json.dumps(full, default=str, ensure_ascii=False)), False
    short = [_shorten(m, MESSAGE_LIMIT) for m in messages[:-1]] + [_shorten(messages[-1], LAST_MESSAGE_LIMIT)]
    head = short[:1] if short[0]["role"] == "system" and len(short) > 1 else []
    rest = short[len(head):]
    size = lambda items: len(json.dumps(items, default=str, ensure_ascii=False))  # noqa: E731
    kept: list[dict] = []
    for message in reversed(rest):
        if kept and size(head + [message] + kept) > limit - 200:
            break
        kept.insert(0, message)
    left_out = len(rest) - len(kept)
    note = [{"role": "system", "content": f"… {left_out} earlier message{'s' if left_out != 1 else ''} left out"}] if left_out else []
    value = {"messages": head + note + kept}
    if size(value) > limit:  # one message alone too large: fall back to a text cut
        return trim_payload(value, limit)
    return json.loads(json.dumps(value, default=str, ensure_ascii=False)), True


def span_order(runs: Iterable[Any]) -> list[Any]:
    """Runs in execution order (LangSmith's dotted_order sorts by time within
    the tree), parents before children."""
    return sorted(runs, key=lambda r: (getattr(r, "dotted_order", None) or "", to_naive_utc(r.start_time)))


def span_depth(run: Any) -> int:
    dotted = getattr(run, "dotted_order", None) or ""
    return dotted.count(".") if dotted else 0


def _status(run: Any) -> str:
    if getattr(run, "error", None):
        return "error"
    if getattr(run, "end_time", None) is None:
        return "pending"
    return "success"


def _model(run: Any) -> str | None:
    meta = ((getattr(run, "extra", None) or {}).get("metadata") or {})
    return meta.get("ls_model_name") or (getattr(run, "extra", None) or {}).get("invocation_params", {}).get("model")


def _cost(value: Any) -> float | None:
    if value is None:
        return None
    return float(value) if isinstance(value, (int, float, Decimal)) else None


def _token_details(run: Any) -> dict:
    """A model call's prompt tokens read from / written to the provider's
    cache, and its output tokens spent reasoning."""
    count = TokenCount.from_usage({
        "input_token_details": getattr(run, "prompt_token_details", None) or {},
        "output_token_details": getattr(run, "completion_token_details", None) or {},
    })
    return {
        "cache_read_tokens": count.cache_read_tokens,
        "cache_write_tokens": count.cache_write_tokens,
        "reasoning_tokens": count.reasoning_tokens,
    }


def _first_token_ms(run: Any) -> int | None:
    """Milliseconds from the run's start to its first streamed token."""
    first = getattr(run, "first_token_time", None)
    if not isinstance(first, datetime):
        return None
    return latency_ms(to_naive_utc(run.start_time), to_naive_utc(first))


def _span_cost(run: Any, details: dict) -> float | None:
    """LangSmith's cost for the run, as LangSmith shows it. Only a model call
    LangSmith has no price for is priced here, at Abyss's prices (utils/pricing.py)."""
    cost = _cost(run.total_cost)
    if cost is not None or run.run_type != "llm":
        return cost
    meta = (run.extra or {}).get("metadata") or {}
    tokens = TokenCount(
        input_tokens=run.prompt_tokens or 0, cache_read_tokens=details["cache_read_tokens"],
        cache_write_tokens=details["cache_write_tokens"], output_tokens=run.completion_tokens or 0,
        reasoning_tokens=details["reasoning_tokens"],
    )
    return tokens.cost_usd(abyss_provider(meta.get("ls_provider")), _model(run)) if tokens else None


def build_spans(runs: list[Any]) -> list[dict]:
    rows = []
    for position, run in enumerate(span_order(runs)):
        start, end = to_naive_utc(run.start_time), to_naive_utc(run.end_time)
        details = _token_details(run)
        inputs, in_cut = shape_payload(run.run_type, run.inputs)
        # The root's output: this turn's messages only, not the conversation so far.
        raw_out = turn_output(run.inputs, run.outputs) if run.parent_run_id is None else run.outputs
        outputs, out_cut = shape_payload(run.run_type, raw_out)
        meta = {k: v for k, v in ((run.extra or {}).get("metadata") or {}).items() if k in _META_KEYS}
        if run.tags:
            meta["tags"] = list(run.tags)[:10]
        rows.append({
            "id": str(run.id),
            "trace_id": str(run.trace_id),
            "parent_id": str(run.parent_run_id) if run.parent_run_id else None,
            "position": position,
            "depth": span_depth(run),
            "name": (run.name or run.run_type)[:255],
            "run_type": run.run_type,
            "status": _status(run),
            "error": (run.error or None) and str(run.error)[:ERROR_LIMIT],
            "start_time": start,
            "end_time": end,
            "latency_ms": latency_ms(start, end),
            "first_token_ms": _first_token_ms(run),
            "prompt_tokens": run.prompt_tokens or 0,
            "completion_tokens": run.completion_tokens or 0,
            "total_tokens": run.total_tokens or 0,
            **details,
            "total_cost": _span_cost(run, details),
            "model": (_model(run) or None) if run.run_type == "llm" else None,
            "inputs": inputs,
            "outputs": outputs,
            "inputs_truncated": in_cut,
            "outputs_truncated": out_cut,
            "meta": meta or None,
        })
    return rows


def _preview(messages: list[dict], role: str) -> str | None:
    for message in reversed(messages):
        if message["role"] == role and message["content"].strip():
            return message["content"].strip()[:PREVIEW_LIMIT]
    return None


_TITLE_MESSAGE = re.compile(r'Message: """(.*?)(?:"""|$)', re.S)


def _title_subject(prompt: str | None) -> str | None:
    """The user's message inside the title prompt (utils/thread_title.py
    quotes it in triple quotes after "Message:"), not the prompt wrapper."""
    if not prompt:
        return None
    match = _TITLE_MESSAGE.search(prompt)
    return (match.group(1).strip() if match else prompt)[:PREVIEW_LIMIT] or None


def summarize(root: Any, spans: list[dict]) -> dict:
    """The `traces` row for a trace, from its root run and built spans."""
    meta = (root.extra or {}).get("metadata") or {}
    kind = meta.get("abyss_kind") or KIND_AGENT_TURN
    start, end = to_naive_utc(root.start_time), to_naive_utc(root.end_time)
    first_token = _first_token_ms(root)
    llm = [s for s in spans if s["run_type"] == "llm"]
    costs = [s["total_cost"] for s in llm if s["total_cost"] is not None]
    root_in, root_out = _messages_in(root.inputs), _messages_in(root.outputs)
    first_llm_in = _messages_in(llm[0]["inputs"]) if llm else []
    last_llm_out = _messages_in(llm[-1]["outputs"]) if llm else []
    if kind == KIND_THREAD_TITLE:
        name = "Thread title"
    else:
        name = meta.get("agent_name") or root.name or "Agent run"
    return {
        "id": str(root.trace_id),
        "thread_id": meta.get("thread_id"),
        "agent_id": meta.get("agent_id"),
        "stream_id": meta.get("stream_id"),
        "kind": kind,
        "name": str(name)[:255],
        # A handled error deeper down (e.g. a failed tool call the agent
        # recovered from) shows in error_count, not as a failed trace.
        "status": _status(root),
        "error": (root.error or None) and str(root.error)[:ERROR_LIMIT],
        "start_time": start,
        "end_time": end,
        "latency_ms": latency_ms(start, end),
        # How long the user waited for the answer to start: LangSmith's own
        # figure for the turn, else the first model call that streamed.
        "first_token_ms": first_token if first_token is not None else next(
            (latency_ms(start, s["start_time"]) + s["first_token_ms"]
             for s in llm if s["first_token_ms"] is not None and s["start_time"] and start), None,
        ),
        # LLM spans hold the token counts; chain spans repeat their children's.
        "prompt_tokens": sum(s["prompt_tokens"] for s in llm),
        "completion_tokens": sum(s["completion_tokens"] for s in llm),
        "total_tokens": sum(s["total_tokens"] for s in llm),
        "cache_read_tokens": sum(s["cache_read_tokens"] for s in llm),
        "cache_write_tokens": sum(s["cache_write_tokens"] for s in llm),
        "reasoning_tokens": sum(s["reasoning_tokens"] for s in llm),
        "total_cost": round(sum(costs), 6) if costs else _cost(root.total_cost),
        "span_count": len(spans),
        "llm_calls": len(llm),
        "tool_calls": sum(1 for s in spans if s["run_type"] == "tool"),
        "error_count": sum(1 for s in spans if s["status"] == "error"),
        "models": sorted({s["model"] for s in llm if s["model"]}),
        "input_preview": (
            _title_subject(_preview(root_in, "user") or _preview(first_llm_in, "user"))
            if kind == KIND_THREAD_TITLE
            else _preview(root_in, "user") or _preview(first_llm_in, "user")
        ),
        "output_preview": _preview(root_out, "assistant") or _preview(last_llm_out, "assistant"),
        "complete": end is not None and all(s["end_time"] is not None for s in spans),
    }


# ── Database + LangSmith ─────────────────────────────────────────────────────

async def _store(trace: dict, spans: list[dict], user_id: str) -> None:
    async with async_session_maker() as session:
        values = {**trace, "user_id": user_id, "synced_at": utcnow()}
        stmt = insert(Trace).values(**values)
        await session.execute(stmt.on_conflict_do_update(
            index_elements=[Trace.id], set_={k: stmt.excluded[k] for k in values if k != "id"}
        ))
        # Replace the spans wholesale: idempotent, and drops runs LangSmith no
        # longer reports.
        await session.execute(delete(TraceSpan).where(TraceSpan.trace_id == trace["id"]))
        if spans:
            await session.execute(insert(TraceSpan), spans)
        await session.commit()


async def sync_trace(trace_id: str, user_id: str) -> bool | None:
    """Fetch one trace and store it. True = complete, False = still being
    ingested, None = not found (yet) or not this user's."""
    runs = await asyncio.to_thread(ls.fetch_trace_runs, trace_id)
    root = next((r for r in runs if r.parent_run_id is None), None)
    if root is None:
        return None
    owner = ((root.extra or {}).get("metadata") or {}).get("user_id")
    if owner != user_id:
        logger.warning("Trace %s belongs to another user; not stored", trace_id)
        return None
    spans = build_spans(runs)
    trace = summarize(root, spans)
    await _store(trace, spans, user_id)
    return trace["complete"]


async def sync_after_run(trace_ids: list[str], user_id: str) -> None:
    """Background: store the traces of a finished turn once LangSmith has
    them. Never raises (tracing must not affect chat)."""
    if not ls.tracing_enabled() or not trace_ids:
        return
    pending = list(dict.fromkeys(trace_ids))
    last_counts: dict[str, int] = {}
    for delay in SYNC_DELAYS_S:
        await asyncio.sleep(delay)
        for trace_id in list(pending):
            try:
                runs = await asyncio.to_thread(ls.fetch_trace_runs, trace_id)
                done = bool(runs) and all(r.end_time for r in runs)
                # Complete and unchanged since the previous look = settled.
                if done and last_counts.get(trace_id) == len(runs):
                    if await sync_trace(trace_id, user_id) is not None:
                        pending.remove(trace_id)
                last_counts[trace_id] = len(runs)
            except Exception as exc:  # network, LangSmith outage
                logger.warning("Trace sync for %s failed: %s", trace_id, exc)
        if not pending:
            break
    for trace_id in pending:  # store whatever exists; catch-up completes it
        try:
            if await sync_trace(trace_id, user_id) is None:
                logger.info("Trace %s not in LangSmith yet; left to the catch-up", trace_id)
        except Exception as exc:
            logger.warning("Final trace sync for %s failed: %s", trace_id, exc)


def _root_owner(root: Any) -> str | None:
    return ((root.extra or {}).get("metadata") or {}).get("user_id")


def to_store(roots: list[Any], done: set[str], users: set[str]) -> list[tuple[str, str]]:
    """(trace id, owner) of the finished roots that aren't stored complete
    yet and belong to a user who still exists."""
    picked: list[tuple[str, str]] = []
    for root in roots:
        trace_id, owner = str(root.trace_id), _root_owner(root)
        if trace_id not in done and owner in users and root.end_time is not None:
            picked.append((trace_id, owner))
    return list(dict.fromkeys(picked))


async def _store_each(picked: list[tuple[str, str]], what: str) -> int:
    """sync_trace each; one failure doesn't stop the rest. Returns how many were stored."""
    stored = 0
    for trace_id, owner in picked:
        try:
            if await sync_trace(trace_id, owner) is not None:
                stored += 1
        except Exception as exc:
            logger.warning("Trace %s for %s failed: %s", what, trace_id, exc)
    return stored


async def catch_up(window: timedelta = CATCH_UP_WINDOW) -> int:
    """Store every recent trace LangSmith has that is missing here or was
    stored incomplete -- whoever it belongs to (its own metadata says), as
    long as that user still exists. Returns how many were stored."""
    if not ls.tracing_enabled():
        return 0
    roots = await asyncio.to_thread(ls.list_root_runs, datetime.now(UTC) - window)
    if not roots:
        return 0
    ids = {str(r.trace_id) for r in roots}
    owners = {o for o in (_root_owner(r) for r in roots) if o}
    async with async_session_maker() as session:
        done = set((await session.execute(
            select(Trace.id).where(Trace.id.in_(ids), Trace.complete == True)
        )).scalars())
        users = set((await session.execute(select(User.id).where(User.id.in_(owners))))
                    .scalars()) if owners else set()
    stored = await _store_each(to_store(roots, done, users), "catch-up")
    if stored:
        logger.info("Trace catch-up stored %d trace(s)", stored)
    return stored


async def catch_up_forever() -> None:
    """Background, for the server's lifetime: catch_up on start, then every
    CATCH_UP_EVERY_S. Never raises."""
    while True:
        try:
            await catch_up()
            await purge_expired()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # LangSmith or the database briefly away
            logger.warning("Trace catch-up failed: %s", exc)
        await asyncio.sleep(CATCH_UP_EVERY_S)


async def sync_recent(user_id: str) -> dict:
    """Manual refresh: store this user's root runs from the retention window
    that are missing or were incomplete."""
    if not ls.tracing_enabled():
        return {"enabled": False, "synced": 0}
    since = datetime.now(UTC) - timedelta(days=RETENTION_DAYS)
    roots = await asyncio.to_thread(ls.list_user_root_runs, user_id, since)
    async with async_session_maker() as session:
        done = set((await session.execute(
            select(Trace.id).where(Trace.user_id == user_id, Trace.complete == True)
        )).scalars())
    # Unfinished runs too: they show as in progress until the catch-up completes them.
    picked = [(t, user_id) for t in dict.fromkeys(str(r.trace_id) for r in roots) if t not in done]
    synced = await _store_each(picked, "refresh")
    await purge_expired()
    return {"enabled": True, "synced": synced}


async def purge_expired() -> None:
    cutoff = utcnow() - timedelta(days=RETENTION_DAYS)
    async with async_session_maker() as session:
        await session.execute(delete(Trace).where(Trace.start_time < cutoff))
        await session.commit()
