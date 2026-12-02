"""Provider-native structured output for internal calls (utils/structured_output.py):
the right method per provider, a parsed reply, and a free-text fallback."""

from types import SimpleNamespace

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

import utils.structured_output as so
from abyss_agents.visual_repair import FormatChoice
from abyss_agents.visual_specs import FORMATS
from utils.thread_title import ThreadTitle


def _bound(llm, schema):
    """The model step of the structured chain: the model with the call's settings bound."""
    return so.structured(llm, schema).first.steps__["raw"]


def test_claude_gets_its_json_schema_never_a_forced_tool_call():
    # Current Claude models reject a forced tool_choice (LangChain's default for Claude).
    claude = ChatAnthropic(model="claude-sonnet-5-5", api_key="k", thinking={"type": "adaptive", "display": "summarized"},
                           output_config={"effort": "low"})
    kwargs = {k: v for k, v in _bound(claude, ThreadTitle).kwargs.items() if k != "ls_structured_output_format"}
    payload = claude._get_request_payload([("user", "hi")], **kwargs)
    assert payload["output_config"]["format"]["type"] == "json_schema"
    assert payload["output_config"]["effort"] == "low"  # the effort is kept beside the schema
    assert payload.get("tool_choice") is None


def test_openai_uses_its_native_json_schema():
    gpt = ChatOpenAI(model="gpt-6-luna", api_key="k", use_responses_api=True)
    assert _bound(gpt, ThreadTitle).kwargs["ls_structured_output_format"]["kwargs"]["method"] == "json_schema"


async def test_a_parsed_reply_and_a_failed_call(monkeypatch):
    raw = AIMessage('{"title": "Debug Webhook Timeout"}')

    class Shaped:
        async def ainvoke(self, messages, config=None):
            return {"raw": raw, "parsed": ThreadTitle(title="Debug Webhook Timeout"), "parsing_error": None}

    monkeypatch.setattr(so, "structured", lambda llm, schema: Shaped())
    parsed, got = await so.ask_structured(None, ThreadTitle, [])
    assert parsed.title == "Debug Webhook Timeout" and got is raw

    class Broken:
        async def ainvoke(self, messages, config=None):
            raise RuntimeError("structured output not supported")

    monkeypatch.setattr(so, "structured", lambda llm, schema: Broken())
    assert await so.ask_structured(None, ThreadTitle, []) == (None, None)  # the caller falls back to free text


async def test_a_reply_that_misses_the_schema_still_counts_its_tokens(monkeypatch):
    raw = AIMessage("not json")

    class Unparsed:
        async def ainvoke(self, messages, config=None):
            return {"raw": raw, "parsed": None, "parsing_error": ValueError("bad")}

    monkeypatch.setattr(so, "structured", lambda llm, schema: Unparsed())
    assert await so.ask_structured(None, ThreadTitle, []) == (None, raw)


def test_the_format_choice_only_takes_real_formats():
    assert set(FormatChoice.model_json_schema()["properties"]["format"]["enum"]) == set(FORMATS)
    assert FormatChoice(format="flowchart").format == "flowchart"
    with pytest.raises(ValidationError):
        FormatChoice(format="pie-chart-3d")


async def test_titles_use_the_schema_and_keep_their_checks(monkeypatch):
    import services.chat_service as cs

    replies = iter([
        (ThreadTitle(title="I'm sorry, I can't help with that"), AIMessage("{}")),  # a reply, not a label: retried
        (ThreadTitle(title="Medical Dosage Question"), AIMessage("{}")),
    ])

    selected = SimpleNamespace(name="the user's model")
    asked = []

    async def fake_ask(llm, schema, messages, config=None):
        assert schema is ThreadTitle
        asked.append(llm)
        return next(replies)

    monkeypatch.setattr(cs, "ask_structured", fake_ask)
    model = SimpleNamespace(title_llm=selected, provider="openai", model="gpt-6-luna")
    assert await cs._generate_thread_title(model, "how much ibuprofen can I take?") == "Medical Dosage Question"
    assert asked == [selected, selected]  # the selected model, both times -- no other model
