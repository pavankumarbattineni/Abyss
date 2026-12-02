"""How many Redis commands the app sends per day -- what a hosted Redis bills
by (Upstash's free tier: 500K a month).

Each process counts the commands it sends (redis_client counts them as they
go out) and adds its count to a per-day total in Redis once a minute -- one
command, and none while it sent nothing -- so the total covers every server.
Kept 40 days. With REDIS.daily_command_budget set, a warning is logged as the
day's total passes 80% and 100% of it (each once a day per process).

Read the totals with scripts/redis_usage.py, or on the provider's dashboard.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import UTC, date, datetime, timedelta

from config import config

logger = logging.getLogger(__name__)

FLUSH_SECONDS = 60.0
KEEP_DAYS = 40
WARN_AT = (0.8, 1.0)

# Adds a process's count to the day's total and keeps the total KEEP_DAYS: one command.
_ADD = """
local total = redis.call('INCRBY', KEYS[1], ARGV[1])
redis.call('EXPIRE', KEYS[1], ARGV[2])
return total
"""

_pending: Counter[str] = Counter()  # UTC day -> commands sent, not yet added to the total
_warned: dict[str, float] = {}  # UTC day -> the highest share already warned about


def _budget() -> int | None:
    value = (config.get("REDIS") or {}).get("daily_command_budget")
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def count(commands: int = 1) -> None:
    """Note commands sent now (redis_client calls this for each)."""
    _pending[today()] += commands


def _day_key(day: str) -> str:
    from utils.redis_client import key

    return key("usage", "commands", day)


def _warn(day: str, total: int) -> None:
    budget = _budget()
    if not budget:
        return
    share = total / budget
    reached = max((level for level in WARN_AT if share >= level), default=None)
    if reached is not None and reached > _warned.get(day, 0):
        _warned[day] = reached
        logger.warning(
            "Redis: %s commands on %s, %d%% of the daily budget (%s)", f"{total:,}", day, round(share * 100), f"{budget:,}",
        )


async def flush() -> None:
    """Add this process's counts to the shared per-day totals (kept for the
    next flush when Redis doesn't answer)."""
    from utils.redis_client import run_script

    for day in list(_pending):
        sent = _pending.pop(day, 0)
        if not sent:
            continue
        total = await run_script(_ADD, [_day_key(day)], [sent, KEEP_DAYS * 86400])
        if total is None:
            _pending[day] += sent  # Redis is off or failing: try again later
            continue
        _warn(day, int(total))
    for day in [d for d in _warned if d < (date.fromisoformat(today()) - timedelta(days=2)).isoformat()]:
        del _warned[day]


async def flush_forever() -> None:
    """Flush every FLUSH_SECONDS until cancelled (a last flush on the way out)."""
    try:
        while True:
            await asyncio.sleep(FLUSH_SECONDS)
            await flush()
    except asyncio.CancelledError:
        await flush()
        raise


async def daily_totals(days: int = 14) -> list[tuple[str, int]]:
    """(day, commands) for the last `days` days, newest first; [] when Redis is off."""
    from utils.redis_client import call

    end = datetime.now(UTC).date()
    names = [(end - timedelta(days=n)).isoformat() for n in range(days)]
    values = await call(lambda r: r.mget([_day_key(day) for day in names]))
    if values is None:
        return []
    return [(day, int(value or 0)) for day, value in zip(names, values)]
