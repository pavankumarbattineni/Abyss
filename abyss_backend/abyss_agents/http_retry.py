"""GET with retries, shared by the tools that call public APIs (Wikimedia
Commons, Wikipedia, Wikidata, Openverse, Open Library, Brave): a burst gets
throttled (429) and servers have passing errors, so a request waits -- with
backoff and jitter, or the Retry-After the server asked for -- and tries
again. A host that keeps failing is skipped for a while (its circuit
breaker), so an answer never waits on a service that is down."""
from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

import httpx

from utils.backoff import backoff_delay
from utils.circuit_breaker import breaker_for

RETRY_STATUSES = {429, 500, 502, 503, 504}
# Waits between tries: about 0.6 s then 1.2 s (jittered), never more than 3 s.
BACKOFF_BASE = 0.6
BACKOFF_CAP = 3.0


class CircuitOpen(httpx.HTTPError):
    """The host failed too often lately: skipped without a request."""


async def get_with_retry(
    client: httpx.AsyncClient, url: str, params: dict, headers: dict | None = None, tries: int = 3
) -> httpx.Response:
    """GET that waits and tries again on 429/5xx or a network error; raises
    after the last try (or at once, CircuitOpen, while its host is skipped)."""
    host = urlsplit(url).hostname or ""
    breaker = breaker_for(host)
    if not breaker.allow():
        raise CircuitOpen(f"{host} keeps failing: skipped for now")
    reached = False  # the host answered with something other than a throttle or a server error
    try:
        for attempt in range(1, tries + 1):
            try:
                response = await client.get(url, params=params, headers=headers)
            except httpx.TransportError:
                if attempt == tries:
                    raise
                delay = backoff_delay(attempt, BACKOFF_BASE, BACKOFF_CAP)
            else:
                if response.status_code not in RETRY_STATUSES:
                    reached = True
                    response.raise_for_status()
                    return response
                if attempt == tries:
                    response.raise_for_status()
                wait = response.headers.get("retry-after", "")
                delay = (min(float(wait), BACKOFF_CAP) if wait.replace(".", "", 1).isdigit()
                         else backoff_delay(attempt, BACKOFF_BASE, BACKOFF_CAP))
            await asyncio.sleep(delay)
        raise httpx.HTTPError("unreachable")
    finally:
        breaker.record(reached)


def describe(exc: Exception) -> str:
    """What went wrong, for the log: the HTTP status (429 throttled, 403 refused...) or the error type."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__
