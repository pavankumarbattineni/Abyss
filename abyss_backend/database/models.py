from datetime import UTC, datetime
from typing import Optional
from uuid import uuid4
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from database.session import Base
from constants import (
    ARTIFACT_TITLE_MAX_LENGTH, MCP_CONNECTION_STATUS_CONNECTED, MCP_DEFAULT_TRANSPORT, SKILL_NAME_MAX_LENGTH,
    STREAM_STATUS_AWAITING_APPROVAL, STREAM_STATUS_PENDING, STREAM_STATUS_RUNNING,
)

def utcnow() -> datetime:
    """The current time in UTC, timezone-naive -- how every timestamp column
    is stored. The API sends these without an offset; the frontend reads a
    zone-less timestamp as UTC (lib/server-date.ts)."""
    return datetime.now(UTC).replace(tzinfo=None)


class BasicModel(Base):
    __abstract__ = True

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


class User(BasicModel):
    __tablename__ = "users"

    username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Reasoning effort for all of this user's agents and chats: "low" (the
    # model's lowest level), "medium" or "high" -- see utils/reasoning_effort.py.
    # The platform's own models ignore it (their level is fixed).
    reasoning_effort: Mapped[str] = mapped_column(
        String(16), default="medium", server_default="medium", nullable=False
    )
    # Personalization (Settings): how agents address the user, and what they
    # do -- added to the main agent's prompt (abyss_agents/prompts.about_the_user).
    preferred_name: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    about: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)
    # The model all of this user's agents and chats use. NULL means "Default":
    # resolved per request to the provider_models row with is_platform_default,
    # on the platform's key, so the platform default can change without
    # migrating users. Any other model needs the user's key for its provider.
    llm_model_id: Mapped[Optional[str]] = mapped_column(
        String(36),
        ForeignKey("provider_models.id", ondelete="SET NULL", name="fk_users_llm_model_id_provider_models"),
        nullable=True,
    )
    # With llm_model_id NULL: which platform model -- NULL/0 "Default", 1
    # "Default - 1", 2 "Default - 2" (provider_models.platform_slot).
    llm_default_slot: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class Provider(BasicModel):
    __tablename__ = "providers"

    name: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)


class ProviderModel(BasicModel):
    __tablename__ = "provider_models"

    provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("providers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    is_platform_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # 'native' = the provider's own reasoning/thinking output, shown in the chat
    # (utils/llm_providers.py); 'none' = the model is built plain, no thinking shown.
    reasoning_mode: Mapped[str] = mapped_column(
        String(10), default="none", server_default="none", nullable=False
    )
    # Extra platform models offered as "Default - 1" / "Default - 2": they run
    # on the platform's key like the default (users.llm_default_slot picks
    # one). NULL for every other model. The same model stays in the BYOK list
    # under its own name.
    platform_slot: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    provider: Mapped["Provider"] = relationship("Provider")

    # Partial unique index — at most one row across the whole table may be
    # the platform default at any time.
    __table_args__ = (
        UniqueConstraint("provider_id", "model_name", name="uq_provider_models_provider_model"),
        Index(
            "uq_provider_models_single_default",
            "is_platform_default",
            unique=True,
            postgresql_where=text("is_platform_default = true"),
        ),
        Index(
            "uq_provider_models_platform_slot",
            "platform_slot",
            unique=True,
            postgresql_where=text("platform_slot IS NOT NULL"),
        ),
    )


class Agent(BasicModel):
    __tablename__ = "agents"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    # NULL for top-level agents; set to parent Agent.id for sub-agents.
    parent_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True
    )


class LlmCredential(BasicModel):
    __tablename__ = "llm_credentials"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("providers.id"), nullable=False
    )
    # Stored Fernet-encrypted (purpose="llm") — see utils/encryption.py.
    encrypted_api_key: Mapped[str] = mapped_column(String(1024), nullable=False)

    provider: Mapped["Provider"] = relationship("Provider")

    __table_args__ = (
        UniqueConstraint("user_id", "provider_id", name="uq_llm_credential_user_provider_id"),
    )


class MCPConnection(BasicModel):
    __tablename__ = "mcp_connections"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(2048), nullable=False)
    # Stored Fernet-encrypted; max plaintext 512 chars encrypts to ~780 base64 chars
    api_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    transport: Mapped[str] = mapped_column(String(50), nullable=False, default=MCP_DEFAULT_TRANSPORT)
    # 'connected' | 'disconnected' — independent of is_active. Disconnecting
    # is a reversible pause (config/tools/assignments all survive); is_active
    # remains the permanent-delete flag.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=MCP_CONNECTION_STATUS_CONNECTED
    )

    user: Mapped["User"] = relationship("User")


class MCPTool(BasicModel):
    __tablename__ = "mcp_tools"

    # Every tool is owned by exactly one MCP server connection.
    connection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("mcp_connections.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 'allowed' | 'requires_approval' | 'blocked' — see constants.TOOL_PERMISSION_*.
    # Global per tool (not per-agent): every agent that uses this tool shares
    # the same gate, so marking a sensitive tool once covers every assignment.
    permission_state: Mapped[str] = mapped_column(String(20), default="allowed", nullable=False)

    connection: Mapped["MCPConnection"] = relationship("MCPConnection")

    __table_args__ = (UniqueConstraint("connection_id", "name", name="uq_mcp_tool_connection_name"),)


class AgentTool(BasicModel):
    __tablename__ = "agent_tools"

    agent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tool_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("mcp_tools.id", ondelete="CASCADE"), nullable=False, index=True
    )

    __table_args__ = (UniqueConstraint("agent_id", "tool_id", name="uq_agent_tool"),)


class Skill(BasicModel):
    """A user-written playbook in the user's skills library.

    A skill reaches an agent only through an AgentSkill link, which the user
    adds explicitly; one skill can be linked to many agents. Each model call
    lists only the linked skills' names and descriptions; the instructions are
    loaded when the agent decides to use one (abyss_agents/skills.py).
    Deleting a skill removes the row and, by cascade, its links, so a name can
    be reused right away.
    """
    __tablename__ = "skills"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(SKILL_NAME_MAX_LENGTH), nullable=False)
    # When to use the skill -- the agent chooses by this text.
    description: Mapped[str] = mapped_column(Text, nullable=False)
    # What to do -- sent to the model only when the skill is loaded.
    instructions: Mapped[str] = mapped_column(Text, nullable=False)


# One name per user, ignoring case (the agent loads a skill by name). Leading
# with user_id, it also serves "this user's skills" lookups.
Index("uq_skills_user_name", Skill.user_id, func.lower(Skill.name), unique=True)
# The Skills list: a user's skills, most recently updated first, a page at a time.
Index("ix_skills_user_updated", Skill.user_id, Skill.updated_at.desc(), Skill.id.desc())
# An active main agent's name is unique per user, ignoring case.
Index(
    "uq_agents_user_name", Agent.user_id, func.lower(Agent.name), unique=True,
    postgresql_where=text("parent_id IS NULL AND is_active"),
)


class AgentSkill(BasicModel):
    """A skill assigned to an agent. Removing the link unassigns the skill;
    the skill itself stays in the library (deleting a skill removes its links)."""
    __tablename__ = "agent_skills"

    agent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    skill_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skills.id", ondelete="CASCADE"), nullable=False, index=True
    )

    __table_args__ = (UniqueConstraint("agent_id", "skill_id", name="uq_agent_skill"),)


class Thread(BasicModel):
    __tablename__ = "threads"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # An agent's thread list, most recently used first.
    __table_args__ = (Index("ix_threads_agent_user_updated", "agent_id", "user_id", text("updated_at DESC"), text("id DESC")),)


class Message(BasicModel):
    __tablename__ = "messages"

    thread_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("threads.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_partial: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # The id the browser gave a message it sent: a resend with the same id
    # returns the first run instead of starting another (chat_service.send_message).
    client_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_messages_thread_created", "thread_id", "created_at", "id"),
        Index("uq_messages_thread_client", "thread_id", "client_id", unique=True,
              postgresql_where=text("client_id IS NOT NULL")),
    )


class StreamRecord(BasicModel):
    __tablename__ = "stream_records"

    thread_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("threads.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    user_message_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("messages.id"), nullable=False,
    )
    assistant_message_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("messages.id"), nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=STREAM_STATUS_PENDING, index=True,
    )
    partial_content: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reasoning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Token usage / cost — accumulated across every LLM call in this run
    # (parent agent + any sub-agents + summarization), excluding the separate
    # thread-title-generation call. Null until at least one LLM call
    # completes; cost_usd stays null (not 0) if the model has no known
    # pricing — see chat_service.py's usage-capture and cost helpers.
    input_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cache_read_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Tokens written to the provider's prompt cache (part of input_tokens; Claude only).
    cache_write_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # Output tokens spent reasoning (part of output_tokens).
    reasoning_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # The run's tokens per part (main agent, specialists, background) and model:
    # utils/token_usage.py UsageLedger.to_json.
    usage_breakdown: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    output_tokens: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[Optional[float]] = mapped_column(Numeric(12, 6), nullable=True)
    llm_source: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # 'default' | 'byok'
    llm_provider: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    llm_model: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    __table_args__ = (
        Index("ix_stream_records_thread_created", "thread_id", text("created_at DESC")),
        Index("ix_stream_records_user_message_id", "user_message_id"),
        Index("ix_stream_records_assistant_message_id", "assistant_message_id"),
        # One active run per thread: two sends at the same moment can't both start one.
        Index(
            "uq_stream_records_thread_active", "thread_id", unique=True,
            postgresql_where=text(
                f"status IN ('{STREAM_STATUS_PENDING}', '{STREAM_STATUS_RUNNING}', '{STREAM_STATUS_AWAITING_APPROVAL}')"
            ),
        ),
    )


class ApiKey(BasicModel):
    __tablename__ = "api_keys"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    # NULL = never expires. Naive IST wall-clock, like every other timestamp
    # column (see utcnow() above) — compared directly against utcnow().
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


# ── Tracing (LangSmith traces copied into Abyss; see services/trace_sync.py) ──
# Plain Base, not BasicModel: ids are LangSmith's own run UUIDs, and rows are
# replaced wholesale on every sync rather than soft-deleted.


class Trace(Base):
    """One LangSmith trace (a root run and everything under it), summarised
    for lists and charts. Only ever shown to its own user."""

    __tablename__ = "traces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # LangSmith trace id = root run id
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    thread_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    agent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    stream_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)  # agent_turn | thread_title
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # success | error | pending
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # From the start to the first streamed token (null when nothing streamed).
    first_token_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Prompt tokens read from / written to the provider's cache (part of prompt_tokens).
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    reasoning_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    total_cost: Mapped[Optional[float]] = mapped_column(Numeric(12, 6), nullable=True)
    span_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    models: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    input_preview: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    output_preview: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # False while LangSmith hadn't finished ingesting it; re-fetched on sync.
    complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    synced_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    __table_args__ = (Index("ix_traces_user_start", "user_id", "start_time"),)


class TraceSpan(Base):
    """One run inside a trace (chain, LLM call, tool call, ...)."""

    __tablename__ = "trace_spans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)  # LangSmith run id
    trace_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("traces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)  # execution order
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    run_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    end_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # From the start to the first streamed token (null when nothing streamed).
    first_token_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Prompt tokens read from / written to the provider's cache (part of prompt_tokens).
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    reasoning_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    total_cost: Mapped[Optional[float]] = mapped_column(Numeric(12, 6), nullable=True)
    model: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    inputs: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    outputs: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    inputs_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    outputs_truncated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    meta: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)

    # The Tracing page's per-model stats read only LLM spans.
    __table_args__ = (Index("ix_trace_spans_llm", "trace_id", postgresql_where=text("run_type = 'llm'")),)


class Artifact(BasicModel):
    """A page, React component or document the agent wrote (abyss_agents/artifacts.py):
    edited in place, each change an ArtifactVersion. It belongs to the agent that
    wrote it and lives in a thread of that agent; only ever soft-deleted
    (services/artifact_service.py)."""

    __tablename__ = "artifacts"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    agent_id: Mapped[str] = mapped_column(String(36), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    thread_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("threads.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    title: Mapped[str] = mapped_column(String(ARTIFACT_TITLE_MAX_LENGTH), nullable=False)
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # constants.ARTIFACT_TYPES
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # A small picture of a page or component (JPEG, PNG or WebP), made in the
    # browser from its live preview, and the version it shows: lists show it
    # instead of running a preview per card while it matches current_version.
    # Deferred: loaded only when asked for, never with a list.
    thumbnail: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True, deferred=True)
    thumbnail_version: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    # A page's or component's saved data: what it keeps in localStorage (string
    # keys and values), kept for its owner across visits and versions. Deferred:
    # loaded only by the viewer.
    data: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, deferred=True)

    __table_args__ = (
        Index("ix_artifacts_user_updated", "user_id", "updated_at"),
        Index("ix_artifacts_agent_updated", "agent_id", "updated_at"),
    )


class ArtifactVersion(Base):
    """One saved state of an artifact: what one answer made of it, never changed
    once that answer ends (services/artifact_service.py)."""

    __tablename__ = "artifact_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    artifact_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("artifacts.id", ondelete="CASCADE"), nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)  # of all its files
    note: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    # A page or component split into files: content is its entry file (index.html,
    # App.jsx) and these the others, path -> text. Null for a single file.
    files: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    # The run that wrote it (null for a restore from the Artifacts screen).
    stream_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("stream_records.id", ondelete="SET NULL"), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("artifact_id", "version", name="uq_artifact_versions_artifact_version"),
        Index("ix_artifact_versions_stream_id", "stream_id"),
    )


class IdempotencyKey(Base):
    """What a create request answered, by the Idempotency-Key the browser sent
    with it (utils/idempotency.py): a retry gets the same answer instead of
    creating a second one. A row without a response is a request in progress."""

    __tablename__ = "idempotency_keys"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    scope: Mapped[str] = mapped_column(String(100), nullable=False)
    status_code: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "key", name="uq_idempotency_keys_user_key"),)


class ImageSite(Base):
    """How reliably a site's images load through the image proxy
    (abyss_agents/image_sites.py): after repeated failures in a row, the
    site's images are left out of searches until `skip_until`."""

    __tablename__ = "image_sites"

    host: Mapped[str] = mapped_column(String(255), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skip_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)
