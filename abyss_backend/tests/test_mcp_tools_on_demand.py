"""MCP tools load when an agent runs (utils/mcp_client.py): one cached list per
connection, shared by every agent on it; this process, then Redis, then the
server; assignments and permissions from the database on every run. The MCP
server is a stand-in that counts its tools/list calls."""
import asyncio
from types import SimpleNamespace

import pytest
from mcp.types import Tool as McpTool
from sqlalchemy.dialects import postgresql

from constants import TOOL_PERMISSION_ALLOWED, TOOL_PERMISSION_REQUIRES_APPROVAL
from utils import mcp_client

SEARCH = McpTool(name="search", description="Search the web", inputSchema={
    "type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"],
})
FETCH = McpTool(name="fetch", description="Fetch a page", inputSchema={"type": "object", "properties": {}})
CONN = SimpleNamespace(id="conn-1", name="Web", url="https://mcp.example/mcp", transport="streamable_http", api_key="")


class Server:
    """The MCP server: what it offers, and how often it was asked."""

    def __init__(self, tools=(SEARCH, FETCH)):
        self.tools, self.calls, self.down, self.delay = list(tools), 0, False, 0.0

    async def list_tools(self, config):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.down:
            raise ExceptionGroup("unreachable", [ConnectionError("refused")])
        assert config["url"] == CONN.url and "headers" in config  # how to reach it, never cached
        return list(self.tools)


class Session:
    """The database: the agents' assignments (agent, tool id, name, permission, connection)."""

    def __init__(self, rows):
        self.rows, self.statements = rows, []

    async def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: list(self.rows))


def row(agent, name, permission=TOOL_PERMISSION_ALLOWED, conn=CONN):
    return (agent, f"tool-{name}", name, permission, conn)


@pytest.fixture
def server(monkeypatch):
    mcp_client._local.clear()
    mcp_client._fetching.clear()
    fake = Server()
    monkeypatch.setattr(mcp_client, "list_server_tools", fake.list_tools)
    yield fake
    mcp_client._local.clear()


async def test_agents_on_one_server_share_one_fetch(server):
    session = Session([
        row("parent", "fetch"), row("parent", "search", TOOL_PERMISSION_REQUIRES_APPROVAL), row("sub", "search"),
    ])
    loaded = await mcp_client.tools_for_agents(session, ["parent", "sub"])
    assert server.calls == 1 and len(session.statements) == 1  # one query, one tools/list
    tools, permissions = loaded["parent"]
    assert [t.name for t in tools] == ["fetch", "search"]
    assert permissions == {"fetch": False, "search": True}
    assert loaded["sub"][0][0] is tools[1]  # the same tool object, not a copy per agent
    assert tools[1].metadata["tool_id"] == "tool-search" and tools[1].metadata["mcp_connection_id"] == "conn-1"
    assert tools[1].args_schema["properties"] == {"q": {"type": "string"}}  # the server's own schema
    assert await mcp_client.tools_for_agents(session, ["nobody"]) and await mcp_client.tools_for_agents(Session([]), ["x"]) == {}
    assert await mcp_client.tools_for_agents(session, []) == {}


async def test_this_process_then_redis_then_the_server(server, fake_redis):
    session = Session([row("a", "search")])
    await mcp_client.tools_for_agents(session, ["a"])
    assert server.calls == 1
    commands = fake_redis.commands
    await mcp_client.tools_for_agents(session, ["a"])  # in this process: no Redis, no server
    assert server.calls == 1 and fake_redis.commands == commands
    mcp_client._local.clear()  # another server, or after a restart
    loaded = await mcp_client.tools_for_agents(session, ["a"])
    assert server.calls == 1 and [t.name for t in loaded["a"][0]] == ["search"]  # from Redis
    assert fake_redis.commands == commands + 1  # one GET
    await mcp_client.forget_connection("conn-1")  # deleted / disconnected / changed
    await mcp_client.tools_for_agents(session, ["a"])
    assert server.calls == 2


async def test_without_redis_the_list_stays_in_this_process(server):
    session = Session([row("a", "search")])
    await mcp_client.tools_for_agents(session, ["a"])
    await mcp_client.tools_for_agents(session, ["a"])
    assert server.calls == 1
    mcp_client._local.clear()
    await mcp_client.tools_for_agents(session, ["a"])
    assert server.calls == 2


async def test_a_refresh_stores_what_it_fetched(server, fake_redis):
    await mcp_client.remember_tools("conn-1", mcp_client.connection_config(CONN), [SEARCH])
    mcp_client._local.clear()
    loaded = await mcp_client.tools_for_agents(Session([row("a", "search")]), ["a"])
    assert server.calls == 0 and loaded["a"][0][0].name == "search"


async def test_a_tool_added_on_the_server_is_fetched_once_the_list_is_a_minute_old(monkeypatch, server):
    server.tools = [SEARCH]
    session = Session([row("a", "search"), row("a", "fetch")])  # fetch: assigned, not in the list yet
    now = [1000.0]
    monkeypatch.setattr(mcp_client.time, "time", lambda: now[0])
    loaded = await mcp_client.tools_for_agents(session, ["a"])
    assert [t.name for t in loaded["a"][0]] == ["search"] and server.calls == 1
    await mcp_client.tools_for_agents(session, ["a"])
    assert server.calls == 1  # a fresh list: not asked again at once
    server.tools = [SEARCH, FETCH]
    now[0] += mcp_client.REFETCH_AFTER_SECONDS + 1
    loaded = await mcp_client.tools_for_agents(session, ["a"])
    assert [t.name for t in loaded["a"][0]] == ["fetch", "search"] and server.calls == 2


async def test_an_unreachable_server_is_remembered_briefly(monkeypatch, server, caplog):
    server.down = True
    session = Session([row("a", "search")])
    assert await mcp_client.tools_for_agents(session, ["a"]) == {}  # the agent runs without them
    assert await mcp_client.tools_for_agents(session, ["a"]) == {}
    assert server.calls == 1  # not asked again for UNREACHABLE_SECONDS
    assert "MCP server 'Web' unreachable: ConnectionError" in caplog.text
    server.down = False
    mcp_client._local.clear()  # the pause is over
    assert (await mcp_client.tools_for_agents(session, ["a"]))["a"][0][0].name == "search"


async def test_concurrent_runs_wait_on_one_fetch(server):
    server.delay = 0.05
    session = Session([row("a", "search")])
    results = await asyncio.gather(*(mcp_client.tools_for_agents(session, ["a"]) for _ in range(5)))
    assert server.calls == 1 and all(r["a"][0][0].name == "search" for r in results)


async def test_two_servers_with_a_tool_of_the_same_name_keep_the_first(server):
    other = SimpleNamespace(**{**vars(CONN), "id": "conn-2", "name": "Other"})
    loaded = await mcp_client.tools_for_agents(Session([row("a", "search"), row("a", "search", conn=other)]), ["a"])
    assert len(loaded["a"][0]) == 1 and server.calls == 2


def test_the_query_leaves_out_blocked_tools_and_disconnected_servers():
    session = Session([])
    asyncio.run(mcp_client.tools_for_agents(session, ["a"]))
    sql = str(session.statements[0].compile(dialect=postgresql.dialect()))
    for condition in ("agent_tools.is_active", "mcp_tools.is_active", "mcp_tools.permission_state !=",
                      "mcp_connections.is_active", "mcp_connections.status ="):
        assert condition in sql, condition


def test_nothing_is_loaded_at_startup_any_more():
    import main

    assert not hasattr(mcp_client, "build_agent_tool_registry") and not hasattr(mcp_client, "_agent_tool_registry")
    assert "build_agent_tool_registry" not in open(main.__file__, encoding="utf-8").read()
