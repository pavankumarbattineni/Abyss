"""A run's length is capped by its model calls, never by LangGraph's step limit
(constants.MAX_AGENT_ITERATIONS, SUB_AGENT_MAX_MODEL_CALLS): the last allowed
call answers instead of calling tools (middleware.AnswerOnLastCall), so a run
that keeps working to the cap still ends with an answer -- never a
GraphRecursionError, never the canned "limits exceeded" line.

The real parent agent (factory.build_agent) runs on a stand-in database, with a
model that would call tools forever.
"""
import itertools
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI
from langgraph._internal._config import DEFAULT_RECURSION_LIMIT

from abyss_agents import factory
from abyss_agents.middleware import FINAL_CALL_NOTE, no_tool_call
from constants import MAX_AGENT_ITERATIONS, SUB_AGENT_MAX_MODEL_CALLS

ROOT = Path(__file__).resolve().parent.parent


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
        from langchain_core.outputs import ChatGeneration, ChatResult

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
    return _Tireless(messages=itertools.repeat(AIMessage(content="")), tool_choices=[], calls=0, **fields)


AGENT = SimpleNamespace(id="a1", user_id="u1", system_prompt="Role.")


async def test_a_run_that_keeps_working_ends_at_the_cap_with_a_real_answer():
    model = _model()
    built = await factory.build_agent(_Session(), AGENT, model, None)
    result = await built.graph.ainvoke({"messages": [{"role": "user", "content": "Go."}]})  # no recursion_limit
    assert model.calls == MAX_AGENT_ITERATIONS  # the cap, reached -- not cut short by a step limit
    assert model.tool_choices[-1] == "none" and all(c != "none" for c in model.tool_choices[:-1])
    answer = result["messages"][-1]
    assert isinstance(answer, AIMessage) and answer.content == "Here is what I found so far."
    assert not any("limits exceeded" in str(m.content) for m in result["messages"])
    assert FINAL_CALL_NOTE not in str([m.content for m in result["messages"]])  # the note is never saved


async def test_a_run_that_answers_early_is_untouched():
    model = _model(answer_at_once=True)
    built = await factory.build_agent(_Session(), AGENT, model, None)
    result = await built.graph.ainvoke({"messages": [{"role": "user", "content": "Hi"}]})
    assert model.calls == 1 and model.tool_choices == [None]  # tools as usual: nothing forced
    assert result["messages"][-1].content == "Here is what I found so far."


async def test_a_sub_agent_also_ends_at_its_cap_with_a_report(monkeypatch):
    captured = {}

    def capture(name, description, agent):
        captured["agent"] = agent
        return SimpleNamespace(name=name, description=description)

    from langchain_core.tools import tool

    @tool
    def lookup(name: str) -> str:
        """Look something up."""
        return "found"

    async def tools_for(session, agent_ids):
        return {"s1": ([lookup], {"lookup": False})}

    monkeypatch.setattr(factory, "build_sub_agent_tool", capture)
    monkeypatch.setattr(factory, "tools_for_agents", tools_for)
    model = _model(tool_name="lookup")
    sub = SimpleNamespace(id="s1", name="Researcher", description="Looks things up.", system_prompt="Research.")
    try:
        await factory.build_agent(_Session(subs=[sub]), AGENT, GenericFakeChatModel(messages=iter([])), None,
                                  specialist_llm=model)
    except Exception:
        pass  # the parent can't be built around a stand-in tool; the sub-agent is what's tested
    result = await captured["agent"].ainvoke({"messages": [HumanMessage("Find it.")]})  # as subagent.py runs it
    assert model.calls == SUB_AGENT_MAX_MODEL_CALLS and model.tool_choices[-1] == "none"
    assert result["messages"][-1].content == "Here is what I found so far."


def test_no_code_sets_its_own_step_limit():
    for path in ROOT.rglob("*.py"):
        if ".venv" in path.parts or "tests" in path.parts:
            continue
        assert "recursion_limit" not in path.read_text(encoding="utf-8"), path


async def test_the_caps_stay_far_below_langgraphs_step_limit():
    """Measured, so new middleware (each before/after hook is a graph step) can't sneak a limit back."""
    model = _model()
    built = await factory.build_agent(_Session(), AGENT, model, None)
    steps = 0
    async for event in built.graph.astream({"messages": [{"role": "user", "content": "Go."}]}, stream_mode="debug"):
        steps += event.get("type") == "task"
    per_call = steps / MAX_AGENT_ITERATIONS
    assert per_call < 10
    assert max(MAX_AGENT_ITERATIONS, SUB_AGENT_MAX_MODEL_CALLS) * per_call * 10 < DEFAULT_RECURSION_LIMIT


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
