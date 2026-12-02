"""Prompt caching: the request a model receives stays a reusable prefix (abyss_agents/caching.py).

The Claude request is captured as it would be sent (no network): its cache
breakpoints, and the current time riding on the question.
"""
import itertools
from datetime import UTC, datetime

import pytest
from langchain.agents import create_agent
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from abyss_agents.caching import (
    ClaudeCacheMiddleware, CurrentTimeMiddleware, OpenAICacheKeyMiddleware, cache_key, current_time_note,
)
from abyss_agents.history import PastTurnTrimMiddleware

NOW = datetime(2026, 11, 30, 9, 15, tzinfo=UTC)
CACHE = {"type": "ephemeral", "ttl": "5m"}


class _Sent(Exception):
    pass


@tool
def lookup(q: str) -> str:
    """Look something up."""
    return q


def _claude_payload(history):
    """The Claude request the agent would send for `history`."""
    llm = ChatAnthropic(model="claude-sonnet-4-6", api_key="sk-ant-test")
    captured = []
    build = llm._get_request_payload

    def capture(*args, **kwargs):
        captured.append(build(*args, **kwargs))
        raise _Sent

    object.__setattr__(llm, "_get_request_payload", capture)
    agent = create_agent(
        llm, [lookup], system_prompt="You are helpful.",
        middleware=[PastTurnTrimMiddleware(), CurrentTimeMiddleware(NOW), ClaudeCacheMiddleware()],
    )
    with pytest.raises(_Sent):
        agent.invoke({"messages": history})
    return captured[0]


def _marked(content) -> bool:
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("cache_control") == CACHE for b in content)


def test_claude_gets_four_breakpoints_ending_the_parts_that_repeat():
    payload = _claude_payload([HumanMessage("first question"), AIMessage("first answer"), HumanMessage("second question")])
    assert payload["cache_control"] == CACHE  # the end of the request (moves forward each call)
    assert payload["tools"][-1]["cache_control"] == CACHE
    assert payload["system"][-1]["cache_control"] == CACHE
    first_q, first_a, question = payload["messages"]
    # The end of the earlier turns: the last block that is the same next turn.
    assert _marked(first_a["content"]) and not _marked(first_q["content"]) and not _marked(question["content"])


def test_the_time_rides_on_the_question_not_the_cached_prompt():
    payload = _claude_payload([HumanMessage("what happened today?")])
    system_text = " ".join(block["text"] for block in payload["system"])
    assert "Current time" not in system_text
    question = payload["messages"][-1]["content"]
    text = question if isinstance(question, str) else " ".join(b.get("text", "") for b in question)
    assert text.startswith("what happened today?") and "2026-11-30T09:15Z (UTC, Monday)" in text
    # First turn: nothing earlier to mark, so only tools, system and the request end.
    assert not _marked(question)


def test_other_providers_get_the_time_but_no_breakpoints():
    seen = []

    class Recording(GenericFakeChatModel):
        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

    model = Recording(messages=itertools.repeat(AIMessage("answer")))
    agent = create_agent(model, [], system_prompt="S", middleware=[CurrentTimeMiddleware(NOW), ClaudeCacheMiddleware()])
    result = agent.invoke({"messages": [HumanMessage("hi")]})
    sent = seen[0]
    assert sent[-1].content == "hi\n\n" + current_time_note(NOW)
    assert "cache_control" not in str(sent)
    # Only what the model sees changes: the saved question is the user's own words.
    assert result["messages"][0].content == "hi"


def test_a_question_with_attachments_gets_the_time_as_its_own_text_part():
    payload = _claude_payload([HumanMessage([{"type": "text", "text": "describe this"}])])
    parts = payload["messages"][-1]["content"]
    assert parts[0]["text"] == "describe this" and "Current time" in parts[-1]["text"]


def _openai_payload(middleware):
    """The OpenAI (Responses API) request the agent would send."""
    llm = ChatOpenAI(model="gpt-6-luna", api_key="sk-test", use_responses_api=True)
    captured = []
    build = llm._get_request_payload

    def capture(*args, **kwargs):
        captured.append(build(*args, **kwargs))
        raise _Sent

    object.__setattr__(llm, "_get_request_payload", capture)
    agent = create_agent(llm, [lookup], system_prompt="You are helpful.", middleware=middleware)
    with pytest.raises(_Sent):
        agent.invoke({"messages": [HumanMessage("hi")]})
    return captured[0]


def test_openai_requests_carry_the_agents_cache_key():
    key = cache_key("agent-1")
    payload = _openai_payload([OpenAICacheKeyMiddleware(key), ClaudeCacheMiddleware()])
    assert payload["prompt_cache_key"] == key == "abyss-agent-agent-1"
    assert payload["tools"][0]["name"] == "lookup"  # tools still bound alongside
    assert "prompt_cache_key" not in _openai_payload([ClaudeCacheMiddleware()])


def test_other_providers_never_get_the_cache_key():
    claude = _claude_payload([HumanMessage("hi")])
    assert "prompt_cache_key" not in claude  # _claude_payload's agent has no key middleware; and with one:
    seen = []

    class Recording(GenericFakeChatModel):
        def _generate(self, messages, *args, **kwargs):
            seen.append(kwargs)
            return super()._generate(messages, *args, **kwargs)

    model = Recording(messages=itertools.repeat(AIMessage("answer")))
    create_agent(model, [], middleware=[OpenAICacheKeyMiddleware("k")]).invoke({"messages": [HumanMessage("hi")]})
    assert "prompt_cache_key" not in seen[0]
