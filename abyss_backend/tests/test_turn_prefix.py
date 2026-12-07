"""Each turn's requests start with the previous turn's last request exactly.

Providers reuse a cached prompt only when a request starts with an earlier
request exactly (a prod thread on GPT-6 Luna read only its system prompt from
the cache at every turn start, because the previous question lost its time
note and the finished turn was compacted at once). This runs a real agent loop
over several turns -- tool call, result, answer -- with the main agent's
history middlewares, and compares the requests each provider would receive:
between two turns the new request must extend the previous one, except when the
trim boundary moves (abyss_agents/history.py trim_boundary).
"""
import itertools
import json
from datetime import UTC, datetime, timedelta

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

import constants
from abyss_agents import history as h
from abyss_agents.caching import CurrentTimeMiddleware, new_question

START = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
TURNS = 8


@tool
def search(q: str) -> str:
    """Search the web."""
    return f"results for {q}: " + "lorem ipsum " * 500  # ~6,000 characters


class Scripted(GenericFakeChatModel):
    """Calls `search` on a new question, answers once the result is in; records
    every request exactly as the middlewares hand it to the model."""

    style: str = "neutral"
    sent: list = []
    count: int = 0

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, *args, **kwargs):
        self.sent.append(list(messages))
        self.count += 1
        n = self.count
        if isinstance(messages[-1], ToolMessage):
            reply = self._answer(n)
        else:
            reply = self._call(n)
        self.messages = iter([reply])
        return super()._generate(messages, *args, **kwargs)

    def _call(self, n):
        args = {"q": f"topic {n}"}
        if self.style == "openai":
            return AIMessage(
                [{"type": "reasoning", "id": f"rs_{n}", "summary": []},
                 {"type": "function_call", "id": f"fc_{n}", "call_id": f"call_{n}", "name": "search",
                  "arguments": json.dumps(args)}],
                tool_calls=[{"name": "search", "args": args, "id": f"call_{n}"}],
                response_metadata={"model_provider": "openai"},
            )
        return AIMessage("Let me look that up.", tool_calls=[{"name": "search", "args": args, "id": f"call_{n}"}])

    def _answer(self, n):
        if self.style == "openai":
            return AIMessage([{"type": "reasoning", "id": f"rs_{n}", "summary": []},
                              {"type": "text", "text": f"Answer {n}.", "id": f"msg_{n}", "annotations": []}],
                             response_metadata={"model_provider": "openai"})
        return AIMessage(f"Answer {n}.")


def _conversation(style):
    """Runs TURNS turns; returns (requests per turn, the saved messages before each turn)."""
    model = Scripted(messages=itertools.repeat(AIMessage("unused")), style=style, sent=[])
    saver = InMemorySaver()
    config = {"configurable": {"thread_id": "t"}}
    turns, before = [], []
    for t in range(TURNS):
        state = saver.get_tuple(config)
        before.append(state.checkpoint["channel_values"]["messages"] if state else [])
        agent = create_agent(model, [search], system_prompt="You are helpful.", checkpointer=saver, middleware=[
            h.PastTurnTrimMiddleware(), CurrentTimeMiddleware(START + timedelta(minutes=t)),
        ])
        start = len(model.sent)
        agent.invoke({"messages": [new_question(f"Question {t}", START + timedelta(minutes=t))]}, config)
        turns.append(model.sent[start:])
    return turns, before


def _openai(messages):
    from langchain_openai.chat_models.base import _construct_responses_api_input

    return _construct_responses_api_input(messages)


def _claude(messages):
    from langchain_anthropic import ChatAnthropic

    payload = ChatAnthropic(model="claude-sonnet-4-6", api_key="sk-ant-test")._get_request_payload(messages)
    return [payload["system"], *payload["messages"]]


def _gemini(messages):
    from langchain_google_genai.chat_models import _parse_chat_history

    system, contents = _parse_chat_history(messages)
    return [repr(system), *(repr(c) for c in contents)]


def _extends(previous, current) -> bool:
    return len(current) >= len(previous) and all(
        json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)
        for a, b in zip(previous, current)
    )


@pytest.mark.parametrize(("style", "payload"), [("openai", _openai), ("neutral", _claude), ("neutral", _gemini)])
def test_each_turn_starts_with_the_previous_turns_last_request(monkeypatch, style, payload):
    # Small blocks, so the boundary moves a few times within the conversation.
    monkeypatch.setattr(constants, "PAST_TURNS_UNTRIMMED_TOKENS", 3_000)
    turns, before = _conversation(style)
    moved = hit = 0
    for t in range(1, TURNS):
        boundary_then = h.trim_boundary(before[t - 1], 3_000)
        boundary_now = h.trim_boundary(before[t], 3_000)
        extends = _extends(payload(turns[t - 1][-1]), payload(turns[t][0]))
        if boundary_now == boundary_then:
            assert extends, f"turn {t}: the boundary stayed, yet the request changed what was sent before"
            hit += 1
        else:
            moved += 1
    assert moved >= 1 and hit >= moved  # blocks: the boundary moves now and then, and is mostly still


def test_within_a_turn_every_call_extends_the_previous_one():
    turns, _ = _conversation("openai")
    for calls in turns:
        for previous, current in zip(calls, calls[1:]):
            assert _extends(_openai(previous), _openai(current))


def test_the_time_a_question_was_asked_is_shown_but_never_sent_as_a_field():
    turns, _ = _conversation("openai")
    last = turns[-1][0]
    questions = [m for m in last if isinstance(m, HumanMessage)]
    assert "2026-12-07T09:07Z" in str(questions[-1].content)
    for convert in (_openai, _claude, _gemini):
        assert h.ASKED_AT not in json.dumps(convert(last), default=str)
