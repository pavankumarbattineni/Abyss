import logging
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from constants import MCP_CONNECTION_STATUS_CONNECTED, MCP_CONNECTION_STATUS_DISCONNECTED
from database.models import AgentTool, MCPConnection, MCPTool
from schemas.mcp import MCPConnectionCreate, MCPConnectionUpdate, MCPToolResponse
from utils.encryption import encrypt_value
from utils.mcp_client import (
    connection_config, forget_connection, list_server_tools, mcp_headers, remember_tools, server_config,
)

logger = logging.getLogger(__name__)


class MCPService:

    # Internal helpers

    async def _validate_connection(
        self, name: str, url: str, raw_api_key: str, transport: str
    ) -> list:
        """Validate a new MCP server by fetching its tool list before any DB write.

        Takes the raw (unencrypted) API key so it can be called before the
        MCPConnection record exists. Returns the tool definitions on success.

        Raises:
            ValueError: Auth failure (401/403) or server unreachable (all others).
        """
        try:
            return await list_server_tools(server_config(url, transport, mcp_headers(raw_api_key=raw_api_key)))
        except Exception as exc:
            real = (
                exc.exceptions[0]
                if hasattr(exc, "exceptions") and exc.exceptions
                else exc
            )
            # Duck-typed status code check — works regardless of HTTP library
            status_code = getattr(getattr(real, "response", None), "status_code", None)
            if status_code in (401, 403):
                raise ValueError(
                    f"Authentication failed for MCP server '{name}'. "
                    + ("Verify the API key and try again." if raw_api_key
                       else "This server needs an API key: add one and try again.")
                )
            raise ValueError(
                f"Could not reach MCP server '{name}' at {url}. "
                "Verify the URL is correct and the server is running."
            )

    async def _fetch_remote_tools(self, conn: MCPConnection) -> Optional[list]:
        """HTTP-only: the server's tool definitions, or None when it can't be
        reached. No DB session is touched, so no connection is held from the
        pool while the call is in flight."""
        try:
            return await list_server_tools(connection_config(conn))
        except Exception as exc:
            real = exc.exceptions[0] if getattr(exc, "exceptions", None) else exc
            logger.warning("Could not fetch tools from MCP server '%s': %s", conn.name, type(real).__name__)
            return None

    async def _persist_synced_tools(
        self, db: AsyncSession, connection_id: str, remote_tools: list
    ) -> None:
        """DB-only: upsert the fetched tool list into mcp_tools.

        Existing tools still on the server are refreshed and reactivated.
        Tools no longer present are soft-deleted. New tools are inserted.
        """
        existing_result = await db.execute(
            select(MCPTool).where(MCPTool.connection_id == connection_id)
        )
        existing_by_name: dict[str, MCPTool] = {
            t.name: t for t in existing_result.scalars().all()
        }
        incoming_names = {t.name for t in remote_tools}

        for name, tool in existing_by_name.items():
            if name not in incoming_names and tool.is_active:
                tool.is_active = False

        for rt in remote_tools:
            existing = existing_by_name.get(rt.name)
            if existing:
                existing.description = rt.description
                existing.is_active = True
            else:
                db.add(MCPTool(
                    connection_id=connection_id,
                    name=rt.name,
                    description=rt.description,
                ))

        await db.flush()
        logger.info("Synced %d tool(s) for connection %s", len(remote_tools), connection_id)

    async def _get_connection(
        self, db: AsyncSession, user_id: str, connection_id: str
    ) -> MCPConnection:
        result = await db.execute(
            select(MCPConnection).where(
                MCPConnection.id == connection_id,
                MCPConnection.user_id == user_id,
                MCPConnection.is_active == True,
            )
        )
        conn = result.scalar_one_or_none()
        if not conn:
            raise ValueError("MCP connection not found")
        return conn

    # MCPConnection CRUD

    async def create_mcp_connection(
        self, db: AsyncSession, user_id: str, data: MCPConnectionCreate
    ) -> tuple[MCPConnection, int]:
        """Register an MCP server for a user after validating connectivity.

        The MCP server is contacted and its tool list is fetched BEFORE any DB
        write. If the server is unreachable or returns an auth error the
        connection is rejected with a clear ValueError — nothing is persisted.
        On success the connection and its tools are committed in one transaction.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            data: MCP connection details (name, URL, api_key, transport).

        Returns:
            Tuple of (MCPConnection ORM instance, tool_count int).

        Raises:
            ValueError: Duplicate URL, auth failure, or server unreachable.
        """
        # Step 1: Fast duplicate-URL guard before any network call
        existing = await db.execute(
            select(MCPConnection.id).where(
                MCPConnection.user_id == user_id,
                MCPConnection.url == str(data.url),
                MCPConnection.is_active == True,
            )
        )
        if existing.scalar_one_or_none():
            raise ValueError("An active MCP connection with this URL already exists.")

        # Step 2: Validate URL and API key — raises ValueError on failure.
        # No DB connection is held during this network call.
        remote_tools = await self._validate_connection(
            data.name, str(data.url), data.api_key, data.transport
        )

        # Step 3: Persist the connection and its tools in one atomic transaction.
        # flush() assigns conn.id without committing, so _persist_synced_tools
        # can reference it before the single final commit.
        conn = MCPConnection(
            user_id=user_id,
            name=data.name,
            url=str(data.url),
            # No key (a public server) is stored as "": no x-api-key header is sent.
            api_key=encrypt_value(data.api_key) if data.api_key else "",
            transport=data.transport,
        )
        db.add(conn)
        await db.flush()

        # Step 4: Persist the already-fetched tools (no second HTTP call).
        if remote_tools:
            await self._persist_synced_tools(db, conn.id, remote_tools)

        await db.commit()
        await db.refresh(conn)
        await remember_tools(conn.id, connection_config(conn), remote_tools)
        return conn, len(remote_tools)

    async def get_mcp_connections(
        self, db: AsyncSession, user_id: str
    ) -> list[tuple[MCPConnection, int]]:
        result = await db.execute(
            select(MCPConnection, func.count(MCPTool.id).label("tools_count"))
            .outerjoin(
                MCPTool,
                (MCPTool.connection_id == MCPConnection.id) & (MCPTool.is_active == True),
            )
            .where(MCPConnection.user_id == user_id, MCPConnection.is_active == True)
            .group_by(MCPConnection.id)
        )
        return result.all()

    async def update_mcp_connection(
        self, db: AsyncSession, user_id: str, connection_id: str, data: MCPConnectionUpdate
    ) -> MCPConnection:
        """Rename an MCP connection. URL and credentials cannot be changed — create
        a new connection if the server endpoint changes.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            connection_id: The MCPConnection's string ID.
            data: New name for the connection.

        Returns:
            The updated MCPConnection ORM instance.

        Raises:
            ValueError: If not found or not owned by the user.
        """
        conn = await self._get_connection(db, user_id, connection_id)

        if data.name == conn.name:
            raise ValueError("The new name must be different from the current name")

        conn.name = data.name
        await db.commit()
        await db.refresh(conn)
        return conn

    async def delete_mcp_connection(
        self, db: AsyncSession, user_id: str, connection_id: str
    ) -> str:
        """Soft-delete an MCP connection with full cleanup.

        Bulk-deactivates AgentTool junction records and MCPTool records, and
        drops the connection's cached tools. Returns the connection name for
        the response message.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            connection_id: The MCPConnection's string ID.

        Returns:
            The name of the deleted connection.

        Raises:
            ValueError: If not found or not owned by the user.
        """
        conn = await self._get_connection(db, user_id, connection_id)
        conn_name = conn.name

        # Collect all tool IDs belonging to this connection
        tool_ids_result = await db.execute(
            select(MCPTool.id).where(MCPTool.connection_id == conn.id)
        )
        tool_ids = list(tool_ids_result.scalars().all())

        if tool_ids:
            # Bulk-deactivate AgentTool junction records
            await db.execute(
                update(AgentTool)
                .where(AgentTool.tool_id.in_(tool_ids))
                .values(is_active=False)
            )

        # Bulk-deactivate MCPTool records
        await db.execute(
            update(MCPTool)
            .where(MCPTool.connection_id == conn.id, MCPTool.is_active == True)
            .values(is_active=False)
        )

        conn.is_active = False
        await db.commit()
        await forget_connection(connection_id)
        return conn_name

    async def set_connection_status(
        self, db: AsyncSession, user_id: str, connection_id: str, new_status: str
    ) -> tuple[MCPConnection, int]:
        """Connect or disconnect an MCP connection — the single entry point
        for both directions of the toggle (see MCP_CONNECTION_STATUS_*).

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            connection_id: The MCPConnection's string ID.
            new_status: MCP_CONNECTION_STATUS_CONNECTED or _DISCONNECTED.

        Returns:
            Tuple of (MCPConnection ORM instance with status already
            updated, tool_count). tool_count is the freshly-synced count
            when connecting, or the connection's existing active tool count
            when disconnecting.

        Raises:
            ValueError: If not found, not owned by the user, already in the
                requested status, or (when connecting) the MCP server is
                unreachable.
        """
        if new_status == MCP_CONNECTION_STATUS_DISCONNECTED:
            conn, tool_count = await self._disconnect_mcp_connection(db, user_id, connection_id)
        else:
            conn, tool_count = await self._connect_mcp_connection(db, user_id, connection_id)
        return conn, tool_count

    async def _disconnect_mcp_connection(
        self, db: AsyncSession, user_id: str, connection_id: str
    ) -> tuple[MCPConnection, int]:
        """Temporarily pause an MCP connection without deleting anything.

        Unlike delete, this leaves MCPTool rows and AgentTool assignments
        untouched — only the connection's status flips (agents stop getting
        its tools from the next run) and its cached tools are dropped.
        Reconnecting restores everything exactly as it was, with no
        reassignment needed.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            connection_id: The MCPConnection's string ID.

        Returns:
            Tuple of (MCPConnection with status already updated, existing
            active tool count).

        Raises:
            ValueError: If not found, not owned by the user, or already disconnected.
        """
        conn = await self._get_connection(db, user_id, connection_id)
        if conn.status == MCP_CONNECTION_STATUS_DISCONNECTED:
            raise ValueError(f"'{conn.name}' is already disconnected")

        tool_ids_result = await db.execute(
            select(MCPTool.id).where(MCPTool.connection_id == conn.id, MCPTool.is_active == True)
        )
        tool_ids = list(tool_ids_result.scalars().all())

        conn.status = MCP_CONNECTION_STATUS_DISCONNECTED
        await db.commit()
        await forget_connection(connection_id)
        return conn, len(tool_ids)

    async def _connect_mcp_connection(
        self, db: AsyncSession, user_id: str, connection_id: str
    ) -> tuple[MCPConnection, int]:
        """Reconnect a previously-disconnected MCP connection.

        Re-validates reachability and re-syncs the tool list (same as
        refresh_mcp_connection_tools) before flipping status back. Disconnect
        never touched the agents' AgentTool links, so every agent gets
        exactly what was assigned before from its next run, with no manual
        reassignment required.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            connection_id: The MCPConnection's string ID.

        Returns:
            Tuple of (MCPConnection with status already updated, synced tool count).

        Raises:
            ValueError: If not found, not owned by the user, already
                connected, or the MCP server is unreachable.
        """
        conn = await self._get_connection(db, user_id, connection_id)
        if conn.status == MCP_CONNECTION_STATUS_CONNECTED:
            raise ValueError(f"'{conn.name}' is already connected")

        remote_tools = await self._fetch_remote_tools(conn)
        if remote_tools is None:
            raise ValueError(f"Could not reach MCP server '{conn.name}' — connection left disconnected")

        await self._persist_synced_tools(db, conn.id, remote_tools)
        conn.status = MCP_CONNECTION_STATUS_CONNECTED
        await db.commit()
        await remember_tools(conn.id, connection_config(conn), remote_tools)
        return conn, len(remote_tools)

    # Tool discovery

    async def list_mcp_tools(
        self,
        db: AsyncSession,
        user_id: str,
        connection_id: Optional[str] = None,
    ) -> list[MCPToolResponse]:
        """Return active MCP tools for the authenticated user.

        Without a filter, returns every active tool across all of the user's
        active connections. When connection_id is supplied, only tools from
        that specific connection are returned.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            connection_id: Optional MCPConnection ID to filter by.

        Returns:
            List of MCPToolResponse objects, each including connection_id and
            connection_name so the caller can identify the source connection.

        Raises:
            ValueError: If connection_id is supplied but not found or not owned
                by the user.
        """
        stmt = (
            select(MCPTool, MCPConnection.id.label("conn_id"), MCPConnection.name.label("conn_name"))
            .join(MCPConnection, MCPTool.connection_id == MCPConnection.id)
            .where(
                MCPConnection.user_id == user_id,
                MCPConnection.is_active == True,
                MCPConnection.status == MCP_CONNECTION_STATUS_CONNECTED,
                MCPTool.is_active == True,
            )
            .order_by(MCPTool.created_at.asc())
        )

        if connection_id:
            # _get_connection raises ValueError when the ID is not found or not
            # owned by the user — no separate ownership check needed below.
            await self._get_connection(db, user_id, connection_id)
            stmt = stmt.where(MCPConnection.id == connection_id)

        result = await db.execute(stmt)
        return [
            MCPToolResponse(
                id=row.MCPTool.id,
                name=row.MCPTool.name,
                display_name=row.MCPTool.name.replace("_", " ").replace("-", " ").title(),
                description=row.MCPTool.description,
                connection_id=row.conn_id,
                connection_name=row.conn_name,
                permission_state=row.MCPTool.permission_state,
            )
            for row in result.all()
        ]

    async def set_tool_permission(
        self,
        db: AsyncSession,
        user_id: str,
        permission_state: str,
        connection_id: Optional[str] = None,
        tool_id: Optional[str] = None,
    ) -> list[MCPToolResponse]:
        """Update one tool's permission_state, or every tool under a
        connection.

        Exactly one of connection_id/tool_id must be supplied — the caller
        (router) is responsible for that validation; this method trusts
        whichever one it's given as the sole scoping key.

        This is a global change — every agent that uses an affected tool
        shares the same gate. Agents read permissions when each run starts
        (utils/mcp_client.tools_for_agents), so it applies from the next turn;
        unblocking a tool gives it back to the agents assigned it.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID (ownership check via the
                connection either way).
            permission_state: 'allowed' | 'requires_approval' | 'blocked'.
            connection_id: If supplied, apply permission_state to every
                active tool under this connection.
            tool_id: If supplied, apply permission_state to just this tool.

        Returns:
            MCPToolResponse for every tool actually updated — a single-item
            list when scoped by tool_id.

        Raises:
            ValueError: If the tool/connection is not found or not owned by
                the user.
        """
        if tool_id is not None:
            anchor_result = await db.execute(
                select(MCPTool.connection_id, MCPConnection.id, MCPConnection.name)
                .join(MCPConnection, MCPTool.connection_id == MCPConnection.id)
                .where(
                    MCPTool.id == tool_id,
                    MCPTool.is_active == True,
                    MCPConnection.user_id == user_id,
                    MCPConnection.is_active == True,
                )
            )
            anchor = anchor_result.first()
            if not anchor:
                raise ValueError("Tool not found")
            resolved_connection_id, conn_id, conn_name = anchor
        else:
            conn_result = await db.execute(
                select(MCPConnection.id, MCPConnection.name).where(
                    MCPConnection.id == connection_id,
                    MCPConnection.user_id == user_id,
                    MCPConnection.is_active == True,
                )
            )
            conn = conn_result.first()
            if not conn:
                raise ValueError("Connection not found")
            resolved_connection_id, conn_id, conn_name = conn.id, conn.id, conn.name

        tools_stmt = select(MCPTool).where(
            MCPTool.connection_id == resolved_connection_id,
            MCPTool.is_active == True,
        )
        if tool_id is not None:
            tools_stmt = tools_stmt.where(MCPTool.id == tool_id)
        tools = (await db.execute(tools_stmt)).scalars().all()

        for tool in tools:
            tool.permission_state = permission_state
        await db.commit()

        return [
            MCPToolResponse(
                id=tool.id,
                name=tool.name,
                display_name=tool.name.replace("_", " ").replace("-", " ").title(),
                description=tool.description,
                connection_id=conn_id,
                connection_name=conn_name,
                permission_state=tool.permission_state,
            )
            for tool in tools
        ]

    async def refresh_mcp_connection_tools(
        self, db: AsyncSession, user_id: str, connection_id: str
    ) -> tuple[str, int]:
        """Sync the latest tool definitions from the MCP server.

        Fetches the current tool list, upserts it into mcp_tools (insert new,
        update changed, deactivate removed), cascades AgentTool deactivation for
        tools no longer present, and stores the fresh list for every agent's
        next run.

        Args:
            db: Active async database session.
            user_id: The authenticated user's ID.
            connection_id: The MCPConnection's string ID.

        Returns:
            Tuple of (connection_name, synced_tool_count).

        Raises:
            ValueError: If the connection is not found, not owned by the user,
                or the MCP server is unreachable.
        """
        conn = await self._get_connection(db, user_id, connection_id)
        conn_name = conn.name

        remote_tools = await self._fetch_remote_tools(conn)
        if remote_tools is None:
            raise ValueError(f"Could not reach MCP server '{conn.name}'")

        # Upsert: insert new tools, update changed, deactivate removed.
        # _persist_synced_tools flushes but does not commit.
        await self._persist_synced_tools(db, conn.id, remote_tools)

        # Cascade: deactivate AgentTool links whose MCPTool is now inactive.
        # Scoped to this connection only — avoids touching other connections.
        inactive_ids_result = await db.execute(
            select(MCPTool.id).where(
                MCPTool.connection_id == conn.id,
                MCPTool.is_active == False,
            )
        )
        inactive_tool_ids = list(inactive_ids_result.scalars().all())
        if inactive_tool_ids:
            await db.execute(
                update(AgentTool)
                .where(AgentTool.tool_id.in_(inactive_tool_ids))
                .values(is_active=False)
            )

        await db.commit()
        await remember_tools(conn.id, connection_config(conn), remote_tools)

        return conn_name, len(remote_tools)
