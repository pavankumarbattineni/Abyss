"""MCP servers' tools for agents, loaded when an agent runs -- never all at
startup, and kept only while in use.

An agent's MCP tools come from:

- its assignments and each tool's permission -- the database, read per run in
  one query for the agent and its sub-agents, so assigning a tool or changing
  a permission applies from the next message with nothing to update;
- each connected server's tool definitions (name, description, input schema),
  cached per connection, not per agent: every agent on a server shares one list;
- the connection's address and key -- the database (secrets are never cached).

Definitions are looked up in this process (built tools, for TOOLS_LOCAL_SECONDS,
at most TOOLS_LOCAL_MAX connections, least recently used dropped first), then
in Redis (JSON, TOOLS_SHARED_SECONDS, shared by every server and kept across
restarts), then on the server itself (tools/list). Adding, refreshing or
reconnecting a connection stores what it fetched (remember_tools); deleting or
disconnecting drops it (forget_connection). An assigned tool missing from a
cached list -- added on the server since -- brings one fresh fetch, at most
every REFETCH_AFTER_SECONDS per connection; a server that can't be reached is
remembered for UNREACHABLE_SECONDS so each message doesn't wait on it.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.sessions import create_session
from langchain_mcp_adapters.tools import convert_mcp_tool_to_langchain_tool
from mcp.types import Tool as McpTool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from constants import MCP_CONNECTION_STATUS_CONNECTED, TOOL_PERMISSION_BLOCKED, TOOL_PERMISSION_REQUIRES_APPROVAL
from database.models import AgentTool, MCPConnection, MCPTool
from utils import cache
from utils.encryption import decrypt_value
from utils.redis_client import key

logger = logging.getLogger(__name__)

TOOLS_LOCAL_SECONDS = 300
TOOLS_LOCAL_MAX = 256
TOOLS_SHARED_SECONDS = 24 * 3600
REFETCH_AFTER_SECONDS = 60
UNREACHABLE_SECONDS = 30
_MAX_PAGES = 100


def mcp_headers(api_key_encrypted: str | None = None, *, raw_api_key: str | None = None) -> dict[str, str]:
    """Request headers for an MCP server: its API key as x-api-key, or none at
    all for a server that needs no key (public servers; stored as "")."""
    key_value = raw_api_key if raw_api_key is not None else (decrypt_value(api_key_encrypted) if api_key_encrypted else "")
    return {"x-api-key": key_value} if key_value else {}


def server_config(url: str, transport: str, headers: dict[str, str]) -> dict:
    """How to reach an MCP server (langchain-mcp-adapters' connection config)."""
    return {"url": url, "transport": transport, "headers": headers}


def connection_config(conn: MCPConnection) -> dict:
    return server_config(conn.url, conn.transport, mcp_headers(conn.api_key))


async def list_server_tools(config: dict) -> list[McpTool]:
    """The server's tool definitions (every page). Raises when it can't be reached."""
    async with create_session(config) as session:
        await session.initialize()
        tools: list[McpTool] = []
        cursor = None
        for _ in range(_MAX_PAGES):
            page = await session.list_tools(cursor=cursor)
            tools.extend(page.tools or [])
            cursor = page.nextCursor
            if not cursor:
                break
        return tools


@dataclass
class _Entry:
    """One connection's tools, built and ready to call."""
    tools: dict[str, BaseTool] = field(default_factory=dict)
    fetched_at: float = 0.0  # wall-clock time the definitions came from the server
    reachable: bool = True


_local: cache.LocalCache[_Entry] = cache.LocalCache(TOOLS_LOCAL_MAX, TOOLS_LOCAL_SECONDS)
_fetching: dict[str, asyncio.Future] = {}


def _shared_key(connection_id: str) -> str:
    return key("mcp", "tools", connection_id)


def _build(connection_id: str, config: dict, definitions: list[McpTool], fetched_at: float) -> _Entry:
    tools: dict[str, BaseTool] = {}
    for definition in definitions:
        tool = convert_mcp_tool_to_langchain_tool(None, definition, connection=config)
        tool.metadata = {**(tool.metadata or {}), "mcp_connection_id": connection_id}
        tools[tool.name] = tool
    return _Entry(tools=tools, fetched_at=fetched_at)


async def remember_tools(connection_id: str, config: dict, definitions: list[McpTool]) -> _Entry:
    """Store a connection's freshly fetched definitions here and in Redis."""
    now = time.time()
    entry = _build(connection_id, config, definitions, now)
    _local.set(connection_id, entry)
    await cache.set_json(_shared_key(connection_id), {
        "fetched_at": now,
        "tools": [d.model_dump(mode="json", by_alias=True, exclude_none=True) for d in definitions],
    }, TOOLS_SHARED_SECONDS)
    return entry


async def forget_connection(connection_id: str) -> None:
    """Drop a connection's tools (deleted, disconnected or changed)."""
    _local.pop(connection_id)
    await cache.delete(_shared_key(connection_id))


async def _fetch(conn: MCPConnection, config: dict) -> _Entry:
    """From the server -- one fetch per connection at a time -- then remembered."""
    running = _fetching.get(conn.id)
    if running is None:
        async def fetch() -> _Entry:
            try:
                definitions = await list_server_tools(config)
            except Exception as exc:  # unreachable, refused, timed out: the agent runs without these tools
                real = exc.exceptions[0] if getattr(exc, "exceptions", None) else exc
                logger.warning("MCP server '%s' unreachable: %s", conn.name, type(real).__name__)
                entry = _Entry(reachable=False, fetched_at=time.time())
                _local.set(conn.id, entry, ttl=UNREACHABLE_SECONDS)
                return entry
            return await remember_tools(conn.id, config, definitions)

        running = _fetching[conn.id] = asyncio.ensure_future(fetch())
        running.add_done_callback(lambda _: _fetching.pop(conn.id, None))
    return await asyncio.shield(running)


async def _connection_tools(conn: MCPConnection, wanted: set[str]) -> dict[str, BaseTool]:
    """The connection's tools: here, else Redis, else the server."""
    config = connection_config(conn)
    entry = _local.get(conn.id)
    if entry is None:
        stored = await cache.get_json(_shared_key(conn.id))
        if not cache.missing(stored):
            try:
                definitions = [McpTool.model_validate(d) for d in stored["tools"]]
                entry = _build(conn.id, config, definitions, float(stored["fetched_at"]))
                _local.set(conn.id, entry)
            except (KeyError, TypeError, ValueError):
                entry = None  # unreadable: fetched again below
    if entry is None:
        entry = await _fetch(conn, config)
    elif entry.reachable and wanted - entry.tools.keys() and time.time() - entry.fetched_at > REFETCH_AFTER_SECONDS:
        entry = await _fetch(conn, config)  # an assigned tool it doesn't list: added on the server since
    return entry.tools


async def tools_for_agents(
    session: AsyncSession, agent_ids: list[str],
) -> dict[str, tuple[list[BaseTool], dict[str, bool]]]:
    """Each agent's MCP tools (sorted by name) and their approval rule ({name:
    requires approval}), for the agents that have any. One query for all of
    them; each connection's tools loaded once, connections in parallel.
    Blocked tools and disconnected connections are left out."""
    if not agent_ids:
        return {}
    rows = (await session.execute(
        select(AgentTool.agent_id, MCPTool.id, MCPTool.name, MCPTool.permission_state, MCPConnection)
        .join(MCPTool, AgentTool.tool_id == MCPTool.id)
        .join(MCPConnection, MCPTool.connection_id == MCPConnection.id)
        .where(
            AgentTool.agent_id.in_(agent_ids),
            AgentTool.is_active == True,  # noqa: E712
            MCPTool.is_active == True,  # noqa: E712
            MCPTool.permission_state != TOOL_PERMISSION_BLOCKED,
            MCPConnection.is_active == True,  # noqa: E712
            MCPConnection.status == MCP_CONNECTION_STATUS_CONNECTED,
        )
        .order_by(MCPTool.name, MCPConnection.created_at)
    )).all()
    if not rows:
        return {}

    connections: dict[str, MCPConnection] = {}
    wanted: dict[str, set[str]] = defaultdict(set)
    for _, _, name, _, conn in rows:
        connections[conn.id] = conn
        wanted[conn.id].add(name)
    ids = list(connections)
    loaded = dict(zip(ids, await asyncio.gather(*(_connection_tools(connections[i], wanted[i]) for i in ids))))

    result: dict[str, tuple[list[BaseTool], dict[str, bool]]] = {}
    for agent_id, tool_id, name, permission_state, conn in rows:
        tool = loaded[conn.id].get(name)
        if tool is None:
            continue  # no longer offered by the server
        tools, permissions = result.setdefault(agent_id, ([], {}))
        if name in permissions:
            logger.warning("Agent %s has two MCP tools named %r; keeping the first", agent_id, name)
            continue
        tool.metadata["tool_id"] = tool_id
        tools.append(tool)
        permissions[name] = permission_state == TOOL_PERMISSION_REQUIRES_APPROVAL
    for tools, _ in result.values():
        tools.sort(key=lambda t: t.name)  # a fixed order keeps the prompt's cached prefix
    return result
