"""How many Redis commands the app sent per day (all servers), against the budget.

    uv run python scripts/redis_usage.py [days]

Reads the per-day totals utils/redis_usage.py keeps (one MGET). Uses the
ABYSS_CONFIG this shell has -- point it at production's REDIS to see production.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils import redis_client, redis_usage  # noqa: E402


async def main(days: int) -> None:
    if not redis_client.enabled():
        print("Redis is not configured (ABYSS_CONFIG.REDIS.url).")
        return
    totals = await redis_usage.daily_totals(days)
    await redis_client.close_redis()
    if not totals:
        print("Redis didn't answer.")
        return
    budget = redis_usage._budget()
    for day, commands in totals:
        share = f"  {commands / budget:6.1%} of {budget:,}" if budget else ""
        print(f"{day}  {commands:>10,}{share}")
    print(f"{'last ' + str(days) + ' days':<10}  {sum(c for _, c in totals):>10,}")


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 14))
