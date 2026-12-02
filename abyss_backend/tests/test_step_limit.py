"""A run's length is capped by its model calls, never by LangGraph's step limit
(constants.MAX_AGENT_ITERATIONS, SUB_AGENT_MAX_MODEL_CALLS): the last allowed
call answers instead of calling tools (middleware.AnswerOnLastCall), so a run
that keeps working to the cap still ends with an answer -- never a
GraphRecursionError, never the canned "limits exceeded" line.

Runs go the way production runs them: the real parent agent
(factory.build_agent) streamed with astream_events and the chat's settings,
a sub-agent called from inside it through its real tool -- on a stand-in
database, with models that would call tools forever.
"""
import itertools
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from langgraph._internal._config import DEFAULT_RECURSION_LIMIT
from langgraph.errors import GraphRecursionError

from abyss_agents import factory
from abyss_agents.middleware import FINAL_CALL_NOTE, no_tool_call
from abyss_agents.naming import to_tool_name
from constants import GRAPH_STEP_LIMIT, MAX_AGENT_ITERATIONS, SUB_AGENT_MAX_MODEL_CALLS

ROOT = Path(__file__).resolve().parent.parent
# What the chat passes for every run (services/chat_service.py run_config).
CHAT_CONFIG = {"configurable": {"thread_id": "t1"}, "recursion_limit": GRAPH_STEP_LIMIT}


class _Rows:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def __iter__(self):
        return iter(self.rows)

    def scalars(self):
        return SimpleNamespace(all=lambda: list(self.rows))

    def all(self):
        return list(self.rows)

    def first(self):
        return None

    def scalar_one_or_none(self):
        return None


class _Session:
    """The database: no tools, skills or personalization; `subs` as the agent's sub-agents."""

    def __init__(self, subs=()):
        self.subs = list(subs)
        self.calls = 0

    async def execute(self, *args, **kwargs):
        self.calls += 1
        return _Rows(self.subs if self.calls == 1 else ())


class _Tireless(GenericFakeChatModel):
    """Calls a tool on every turn -- until told it can't, then answers."""

    tool_choices: list = []
    calls: int = 0
    tool_name: str = "get_visual_format"
    answer_at_once: bool = False

    def bind_tools(self, tools, tool_choice=None, **kwargs):
        self.tool_choices.append(tool_choice)
        return self

    def _generate(self, messages, *args, **kwargs):
        self.calls += 1
        last = messages[-1]
        if self.answer_at_once or (isinstance(last, HumanMessage) and FINAL_CALL_NOTE in str(last.content)):
            reply = AIMessage(content="Here is what I found so far.")
        else:
            reply = AIMessage(content="", tool_calls=[
                {"name": self.tool_name, "args": {"name": "artifact"}, "id": f"c{self.calls}"},
            ])
        return ChatResult(generations=[ChatGeneration(message=reply)])


def _model(**fields):
    # Not streamed: astream_events would otherwise read the stand-in's empty stream.
    return _Tireless(messages=itertools.repeat(AIMessage(content="")), tool_choices=[], calls=0,
                     disable_streaming=True, **fields)


AGENT = SimpleNamespace(id="a1", user_id="u1", system_prompt="Role.")


async def _run_like_the_chat(graph, message="Go.", config=CHAT_CONFIG):
    """The run as the chat streams it (astream_events); its final messages."""
    final = None
    async for event in graph.astream_events({"messages": [{"role": "user", "content": message}]}, config, version="v2"):
        if event["event"] == "on_chain_end" and not event.get("parent_ids"):
            final = event["data"]["output"]["messages"]
    return final


async def test_a_run_that_keeps_working_ends_at_the_cap_with_a_real_answer():
    model = _model()
    built = await factory.build_agent(_Session(), AGENT, model, None)
    messages = await _run_like_the_chat(built.graph)
    assert model.calls == MAX_AGENT_ITERATIONS  # the cap, reached -- not cut short by a step limit
    assert model.tool_choices[-1] == "none" and all(c != "none" for c in model.tool_choices[:-1])
    answer = messages[-1]
    assert isinstance(answer, AIMessage) and answer.content == "Here is what I found so far."
    assert not any("limits exceeded" in str(m.content) for m in messages)
    assert FINAL_CALL_NOTE not in str([m.content for m in messages])  # the note is never saved


async def test_a_run_that_answers_early_is_untouched():
    model = _model(answer_at_once=True)
    built = await factory.build_agent(_Session(), AGENT, model, None)
    messages = await _run_like_the_chat(built.graph, "Hi")
    assert model.calls == 1 and model.tool_choices == [None]  # tools as usual: nothing forced
    assert messages[-1].content == "Here is what I found so far."


async def test_streamed_without_a_step_limit_a_run_would_stop_at_langchain_cores_25():
    """Why every run passes GRAPH_STEP_LIMIT: astream_events fills a missing
    recursion_limit with langchain-core's default (25) before LangGraph sees it
    -- the production failure of 2 Dec (4 model calls, then the error)."""
    model = _model()
    built = await factory.build_agent(_Session(), AGENT, model, None)
    with pytest.raises(GraphRecursionError, match="Recursion limit of 25"):
        await _run_like_the_chat(built.graph, config={"configurable": {"thread_id": "t1"}})
    assert model.calls < MAX_AGENT_ITERATIONS


async def test_a_sub_agent_called_from_the_main_agent_ends_at_its_cap_with_a_report(monkeypatch):
    """Through its real tool, inside a run streamed like the chat's: it doesn't
    inherit a small limit, works to its own cap and hands back an answer."""
    from langchain_core.tools import tool

    @tool
    def lookup(name: str) -> str:
        """Look something up."""
        return "found"

    async def tools_for(session, agent_ids):
        return {"s1": ([lookup], {"lookup": False})}

    monkeypatch.setattr(factory, "tools_for_agents", tools_for)
    sub = SimpleNamespace(id="s1", name="Researcher", description="Looks things up.", system_prompt="Research.")
    specialist = _model(tool_name="lookup")

    class _Delegates(_Tireless):
        """The main agent: asks the specialist once, then answers with its report."""

        def _generate(self, messages, *args, **kwargs):
            self.calls += 1
            results = [m for m in messages if isinstance(m, ToolMessage)]
            if results:
                reply = AIMessage(content=f"The researcher says: {results[-1].content}")
            else:
                reply = AIMessage(content="", tool_calls=[
                    {"name": to_tool_name(sub.name), "args": {"task": "Find it."}, "id": "d1"},
                ])
            return ChatResult(generations=[ChatGeneration(message=reply)])

    parent = _Delegates(messages=itertools.repeat(AIMessage(content="")), tool_choices=[], calls=0, disable_streaming=True)
    built = await factory.build_agent(_Session(subs=[sub]), AGENT, parent, None, specialist_llm=specialist)
    messages = await _run_like_the_chat(built.graph, "Find it.")
    assert specialist.calls == SUB_AGENT_MAX_MODEL_CALLS and specialist.tool_choices[-1] == "none"
    assert messages[-1].content == "The researcher says: Here is what I found so far."


def test_every_run_passes_the_step_limit():
    """The chat's run and each sub-agent's -- LangGraph's own default."""
    assert GRAPH_STEP_LIMIT == DEFAULT_RECURSION_LIMIT
    chat = (ROOT / "services" / "chat_service.py").read_text(encoding="utf-8")
    assert re.search(r'run_config = \{\s*"configurable": \{"thread_id": thread_id\},\s*"recursion_limit": GRAPH_STEP_LIMIT,', chat)
    sub = (ROOT / "abyss_agents" / "subagent.py").read_text(encoding="utf-8")
    assert 'config={"recursion_limit": GRAPH_STEP_LIMIT}' in sub


async def test_the_caps_stay_far_below_the_step_limit():
    """Measured, so new middleware (each before/after hook is a graph step) can't sneak a limit back."""
    model = _model()
    built = await factory.build_agent(_Session(), AGENT, model, None)
    steps = 0
    async for event in built.graph.astream({"messages": [{"role": "user", "content": "Go."}]}, CHAT_CONFIG, stream_mode="debug"):
        steps += event.get("type") == "task"
    per_call = steps / MAX_AGENT_ITERATIONS
    assert per_call < 10
    assert max(MAX_AGENT_ITERATIONS, SUB_AGENT_MAX_MODEL_CALLS) * per_call * 10 < GRAPH_STEP_LIMIT


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        (ChatAnthropic(model="claude-sonnet-4-6", api_key="sk-ant-test"), {"type": "none"}),
        (ChatOpenAI(model="gpt-6-luna", api_key="sk-test", use_responses_api=True), "none"),
        (ChatGoogleGenerativeAI(model="gemini-3.5-flash-lite", google_api_key="test-key"), "none"),
    ],
)
def test_call_no_tool_in_each_providers_terms(model, expected):
    assert no_tool_call(model) == expected


def test_the_providers_send_it_as_no_tool_call():
    from langchain_core.tools import tool

    @tool
    def lookup(q: str) -> str:
        """Look something up."""
        return q

    claude = ChatAnthropic(model="claude-sonnet-4-6", api_key="sk-ant-test")
    sent = claude.bind_tools([lookup], tool_choice=no_tool_call(claude))
    assert sent.kwargs["tool_choice"] == {"type": "none"}  # not {"type": "tool", "name": "none"}
    gpt = ChatOpenAI(model="gpt-6-luna", api_key="sk-test", use_responses_api=True)
    payload = gpt.bind_tools([lookup], tool_choice=no_tool_call(gpt))
    assert payload.kwargs["tool_choice"] == "none"
