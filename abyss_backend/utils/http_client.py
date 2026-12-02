"""One HTTP client for the app's outgoing requests -- image search and its
sources, visual repair's checks, the image proxy -- so connections and TLS
sessions are reused instead of being opened for every call.

Its defaults are image search's (the most calls): that User-Agent, a 10 s
timeout, redirects followed. A caller that needs otherwise passes its own
timeout, headers or follow_redirects on the request (the image proxy follows
no redirects: it checks every hop itself). Created on first use; closed when
the app shuts down (main.py).
"""
from __future__ import annotations

import httpx

# Wikimedia's User-Agent policy asks API clients for "name/version (contact)
# library": requests without contact information get throttled or refused,
# above all from shared cloud servers. The contact is the app's public
# repository -- no user, account or deployment details. Sent to every source.
USER_AGENT = "AbyssImageSearch/1.1 (https://github.com/pavankumarbattineni/Abyss) python-httpx"
TIMEOUT_SECONDS = 10.0
# Enough for a turn's image searches (every subject x source at once) and the
# images a page shows through the proxy, without unbounded connections.
LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20)

_client: httpx.AsyncClient | None = None


def new_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """A client with the shared defaults (tests pass a mock transport)."""
    return httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, follow_redirects=True, headers={"User-Agent": USER_AGENT}, limits=LIMITS,
        transport=transport,
    )


def http_client() -> httpx.AsyncClient:
    """The shared client (created on first use)."""
    global _client
    if _client is None or _client.is_closed:
        _client = new_client()
    return _client


async def close_http_client() -> None:
    """Close the shared client's connections (app shutdown)."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
