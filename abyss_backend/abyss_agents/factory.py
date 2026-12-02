"""Builds the parent agent (and its sub-agents) from the Agent DB records.

Everything is a LangChain `create_agent` graph:

    parent  = create_agent(model ⇄ tools)
              tools = the agent's MCP tools + one tool per sub-agent
                      (+ load_skill when skills are assigned to the agent)
    sub-agent = create_agent(model ⇄ tools), wrapped as a tool of the parent

The graph is built per request: compiling is cheap, and building it fresh means
the resolved (BYOK) model, tool set, permissions and sub-agent list can never be
stale — there is no cache to invalidate.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from dataclasses import dataclass, field

from langchain.agents import create_agent
import constants
from abyss_agents.artifacts import build_artifact_tools, thread_artifacts_note
from abyss_agents.caching import ClaudeCacheMiddleware, CurrentTimeMiddleware, OpenAICacheKeyMiddleware, cache_key
from abyss_agents.history import ContextBudgetMiddleware, PastTurnTrimMiddleware, TurnStartSummarization
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelRetryMiddleware,
)
from langchain_core.language_models import BaseChatModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from abyss_agents.middleware import (
    ActOrAnswerGuard,
    ContinueCutOffAnswer,
    RestartFailedReply,
    StopOnRefusal,
    TRANSIENT_LLM_EXCEPTIONS,
    SubAgentCallLimitMiddleware,
    ToolApprovalMiddleware,
    ToolResultMiddleware,
)
from abyss_agents.naming import to_tool_name
from abyss_agents.prompts import about_the_user, build_parent_prompt, build_sub_agent_prompt
from abyss_agents.images import search_images
from abyss_agents.visual_repair import VisualRepairMiddleware
from abyss_agents.visual_formats import VisualFormatMiddleware, get_visual_format
from abyss_agents.skills import LOAD_SKILL_TOOL_NAME, build_skill_tool, load_skill_catalogs
from abyss_agents.subagent import build_sub_agent_tool
from services.artifact_service import ArtifactService
from constants import (
    LLM_CALL_MAX_RETRIES,
    LLM_CALL_RETRY_BACKOFF_SECONDS,
    MAX_AGENT_ITERATIONS,
    MAX_PARALLEL_TASKS,
    SUB_AGENT_RECURSION_LIMIT,
)
from database.models import Agent, User
from database.session import async_session_maker
from utils.mcp_client import get_tool_permissions_for_agent, get_tools_for_agent

logger = logging.getLogger(__name__)

# Label of the top-level agent in the event stream (`lc_agent_name`) and in
# persisted reasoning steps. Sub-agents are labelled by their tool name.
PARENT_AGENT_NAME = "agent"

# One model call = one loop iteration; the sub-agent bound mirrors the old
# recursion limit (each iteration is a model step + a tools step).
_SUB_AGENT_MODEL_CALL_LIMIT = SUB_AGENT_RECURSION_LIMIT // 2


@dataclass(frozen=True)
class BuiltAgent:
    """A compiled parent agent plus what the stream/approval layers need to know about it."""

    graph: object
    sub_agent_names: frozenset[str] = field(default_factory=frozenset)


def _model_retry() -> ModelRetryMiddleware:
    # Retries only the model call, only for transient network errors. Tools are
    # never retried: some MCP tools are non-idempotent.
    return ModelRetryMiddleware(
        max_retries=LLM_CALL_MAX_RETRIES,
        retry_on=TRANSIENT_LLM_EXCEPTIONS,
        on_failure="error",
        initial_delay=LLM_CALL_RETRY_BACKOFF_SECONDS,
        backoff_factor=1.0,
        jitter=False,
    )


def _tool_policy(label: str, permissions: dict[str, bool], tools: list) -> list:
    """Approval middleware for the tools in `tools` that are flagged in `permissions`.

    The approval node is present even when no tool is currently gated. A
    paused run's checkpoint is waiting on that node, so the graph rebuilt to
    resume it must contain it regardless of any permission change (e.g.
    "Always Allow") made in the meantime; with nothing gated it's a no-op.
    """
    gated = {t.name for t in tools if permissions.get(t.name, False)}
    return [
        ToolApprovalMiddleware(
            tool_ids={t.name: (t.metadata or {}).get("tool_id") for t in tools if t.name in gated},
            interrupt_on={name: {"allowed_decisions": ["approve", "reject"]} for name in gated},
            description_prefix=f"{label} wants to use a tool that requires your approval",
        )
    ]


def _skill_tools(user_id: str, agent_id: str, catalog: list, taken: set[str]) -> list:
    """[load_skill] for an agent with assigned skills, else []. Skipped (with a
    warning) if an MCP tool or sub-agent already uses the name, so neither is
    shadowed."""
    tool = build_skill_tool(user_id, agent_id, catalog, async_session_maker)
    if tool is None:
        return []
    if LOAD_SKILL_TOOL_NAME in taken:
        logger.warning("Skills disabled for this run: a tool or sub-agent is named %r", LOAD_SKILL_TOOL_NAME)
        return []
    return [tool]


async def build_agent(
    session: AsyncSession,
    agent_record: Agent,
    llm: BaseChatModel,
    checkpointer,
    *,
    specialist_llm: BaseChatModel | None = None,
    background_llm: BaseChatModel | None = None,
    fallback: tuple[BaseChatModel, str] | None = None,
    thread_id: str | None = None,
) -> BuiltAgent:
    """Build and compile the parent agent graph for `agent_record`.

    Args:
        session: Active async database session (to load the active sub-agents).
        agent_record: The parent Agent ORM instance.
        llm: The resolved chat model, used by the parent agent.
        specialist_llm: The model for sub-agents (the user's effort capped at
            Medium, utils/reasoning_effort.py); `llm` by default.
        background_llm: The model for background work -- conversation
            summaries and visual repair; `llm` by default.
        fallback: (model, its name) to answer with when the provider stays
            down after the retries (the free Default models only); None: no switch.
        thread_id: The conversation, whose artifacts the prompt lists.
        checkpointer: LangGraph checkpointer for conversation persistence. Sub-
            agents inherit it from the parent run, so an approval pause inside
            a sub-agent checkpoints and resumes on the same thread.

    Returns:
        BuiltAgent with the compiled graph and the sub-agent tool names.
    """
    specialist_llm = specialist_llm or llm
    background_llm = background_llm or llm
    # In a fixed order: the tools come first in every request, so the same
    # order keeps the cached prefix the same.
    result = await session.execute(
        select(Agent)
        .where(Agent.parent_id == agent_record.id, Agent.is_active == True)
        .order_by(Agent.created_at, Agent.id)
    )
    sub_agents = result.scalars().all()
    # One time for the whole request, so every model call of the turn sends the same question.
    now = datetime.now(UTC)
    # The owner's Personalization, for the main agent only: specialists never
    # talk to the user (the main agent passes on what matters in its brief).
    personal = (
        await session.execute(select(User.preferred_name, User.about).where(User.id == agent_record.user_id))
    ).first()
    user_context = about_the_user(*personal) if personal else ""

    parent_tools = list(get_tools_for_agent(str(agent_record.id)))
    parent_permissions = get_tool_permissions_for_agent(str(agent_record.id))

    # Skills: each agent gets only the skills assigned to it. One query covers
    # the parent and every sub-agent (names + descriptions only).
    user_id = str(agent_record.user_id)
    catalogs = await load_skill_catalogs(
        session, user_id, [str(agent_record.id), *(str(sub.id) for sub in sub_agents)]
    )
    skill_tools = _skill_tools(
        user_id,
        str(agent_record.id),
        catalogs.get(str(agent_record.id), []),
        taken={t.name for t in parent_tools} | {to_tool_name(sub.name) for sub in sub_agents},
    )

    sub_options: list[dict] = []
    sub_tools = []
    for sub in sub_agents:
        tool_name = to_tool_name(sub.name)
        child_tools = list(get_tools_for_agent(str(sub.id)))
        if not child_tools:
            logger.warning(
                "Sub-agent '%s' (id=%s) has no tools registered — it will run without MCP tools",
                tool_name, sub.id,
            )
        child_skill_tools = _skill_tools(
            user_id, str(sub.id), catalogs.get(str(sub.id), []), taken={t.name for t in child_tools}
        )
        child_agent = create_agent(
            specialist_llm,
            [*child_tools, *child_skill_tools],
            system_prompt=build_sub_agent_prompt(sub.system_prompt, has_skills=bool(child_skill_tools)),
            middleware=[
                ToolResultMiddleware(),
                *_tool_policy(tool_name, get_tool_permissions_for_agent(str(sub.id)), child_tools),
                _model_retry(),
                ActOrAnswerGuard(),
                ContinueCutOffAnswer(constants.MAX_ANSWER_CONTINUATIONS),
                RestartFailedReply(fallback=fallback),
                StopOnRefusal(),
                ModelCallLimitMiddleware(run_limit=_SUB_AGENT_MODEL_CALL_LIMIT),
                CurrentTimeMiddleware(now),
                ContextBudgetMiddleware(specialist_llm),
                OpenAICacheKeyMiddleware(cache_key(sub.id)),
                ClaudeCacheMiddleware(),
            ],
            name=tool_name,
        )
        description = sub.description or sub.name
        sub_tools.append(build_sub_agent_tool(tool_name, description, child_agent))
        sub_options.append({"tool_name": tool_name, "tool_description": description})

    sub_names = {opt["tool_name"] for opt in sub_options}

    middleware = [
        # Specialists have their own (longer) time limit.
        ToolResultMiddleware(no_timeout=frozenset(to_tool_name(sub.name) for sub in sub_agents)),
        *_tool_policy(PARENT_AGENT_NAME, parent_permissions, parent_tools),
    ]
    if sub_names:
        middleware.append(SubAgentCallLimitMiddleware(sub_names, MAX_PARALLEL_TASKS))
    middleware += [
        _model_retry(),
        ActOrAnswerGuard(),
        # Broken visual blocks in the finished answer are rewritten (outside the
        # continuation, so it sees the whole joined reply).
        VisualRepairMiddleware(background_llm),
        # A reply cut off at the output limit is continued until complete.
        ContinueCutOffAnswer(constants.MAX_ANSWER_CONTINUATIONS),
        # A provider outage part-way through a reply: tried again, continuing what was shown.
        RestartFailedReply(visible=True, fallback=fallback),
        # A reply stopped for safety reasons ends with a notice, never retried or continued.
        StopOnRefusal(),
        ModelCallLimitMiddleware(run_limit=MAX_AGENT_ITERATIONS),
        # History: summarize at turn start (sized to the selected model), then
        # send earlier turns as question + answer only (abyss_agents/history.py).
        TurnStartSummarization(llm, summarizer=background_llm),
    ]
    if constants.TRIM_PAST_TURNS:
        middleware.append(PastTurnTrimMiddleware())
    # A message starting with /<format> gets that visual format's spec for the turn.
    middleware.append(VisualFormatMiddleware())
    # The current time, on the question (kept out of the cacheable prompt).
    middleware.append(CurrentTimeMiddleware(now))
    # Whatever the history and this turn hold, the call fits the model.
    middleware.append(ContextBudgetMiddleware(llm))
    # Last, so they see the request exactly as sent: OpenAI's cache routing, Claude's breakpoints.
    middleware.append(OpenAICacheKeyMiddleware(cache_key(agent_record.id)))
    middleware.append(ClaudeCacheMiddleware())

    # Pages, components and documents the user keeps: written once, then edited in place.
    artifact_tools = build_artifact_tools(agent_record.user_id, agent_record.id, async_session_maker)
    thread_artifacts = thread_artifacts_note(
        await ArtifactService().for_thread(session, thread_id) if thread_id else []
    )

    graph = create_agent(
        llm,
        # get_visual_format / load_skill: a visual format's spec or a skill's
        # instructions, looked up on demand; search_images: real images for
        # the `image` visual.
        [*parent_tools, get_visual_format, search_images, *artifact_tools, *skill_tools, *sub_tools],
        system_prompt=build_parent_prompt(
            agent_record.system_prompt, sub_options, has_skills=bool(skill_tools), user_context=user_context,
            thread_artifacts=thread_artifacts,
        ),
        middleware=middleware,
        checkpointer=checkpointer,
        name=PARENT_AGENT_NAME,
    )
    return BuiltAgent(
        graph=graph,
        sub_agent_names=frozenset(sub_names),
    )
