"""How long to wait before a failed model call is tried again.

Exponential backoff with jitter, so many runs that failed together (a
provider outage, a shared rate limit) don't all retry at the same instant --
unless the provider said how long to wait (Retry-After), which wins.
"""
from __future__ import annotations

import random


def backoff_delay(attempt: int, base: float, cap: float) -> float:
    """About base * 2^(attempt - 1) seconds, at most `cap`, randomised within
    its upper half (never zero, so a retry always gives the provider a moment)."""
    delay = min(cap, base * 2 ** (attempt - 1))
    return delay / 2 + random.uniform(0, delay / 2)


def retry_after(exc: BaseException) -> float | None:
    """Seconds the provider asked to wait before retrying (its Retry-After or
    retry-after-ms header), following wrapped errors; None if it didn't say."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen and len(seen) < 6:
        seen.add(id(current))
        headers = getattr(getattr(current, "response", None), "headers", None)
        if headers:
            try:
                if (ms := headers.get("retry-after-ms")) is not None:
                    return max(0.0, float(ms) / 1000)
                if (seconds := headers.get("retry-after")) is not None:
                    return max(0.0, float(seconds))
            except (TypeError, ValueError):
                return None  # an HTTP date or junk: fall back to our own backoff
        current = current.__cause__ or current.__context__
    return None
