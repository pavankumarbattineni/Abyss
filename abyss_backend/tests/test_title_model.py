"""The thread title is written by the chat model the user selected -- the same
provider and model, on the same key -- never by another model
(chat_service.resolve_llm_for_agent's title_llm). It runs plain (no reasoning
shown) at the model's lowest effort: a few words need no deep thinking."""
from types import SimpleNamespace

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_openai import ChatOpenAI

from constants import REASONING_MODE_NATIVE, REASONING_MODE_NONE
from services import chat_service

AGENT = SimpleNamespace(user_id="u1")


class _Result:
    def __init__(self, first=None, rows=(), scalar=None):
        self._first, self._rows, self._scalar = first, list(rows), scalar

    def first(self):
        return self._first

    def all(self):
        return self._rows

    def scalar_one_or_none(self):
        return self._scalar


class _Session:
    """The database for one resolution: the user's choice, then what it needs."""

    def __init__(self, *results):
        self.results = list(results)

    async def execute(self, statement):
        return self.results.pop(0)


def _byok(provider, model, mode, effort):
    return _Session(
        _Result(first=("model-1", None, effort)),  # the user's selection and effort
        _Result(first=("prov-1", provider, model, mode)),  # that model
        _Result(scalar=SimpleNamespace(encrypted_api_key="enc")),  # their key for its provider
    )


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setattr(chat_service, "decrypt_value", lambda value, purpose=None: "sk-test-key")


async def test_an_openai_choice_titles_with_that_model_at_low_effort():
    resolved = await chat_service.resolve_llm_for_agent(_byok("openai", "gpt-6-luna", REASONING_MODE_NATIVE, "high"), AGENT)
    title, chat = resolved.title_llm, resolved.llm
    assert isinstance(title, ChatOpenAI) and title.model_name == chat.model_name == "gpt-6-luna"
    assert chat.reasoning == {"effort": "high", "summary": "detailed"}
    assert title.reasoning == {"effort": "low"}  # no summary: nothing is shown
    assert title.openai_api_key.get_secret_value() == "sk-test-key"  # the user's own key


async def test_a_claude_choice_titles_with_that_model_without_thinking():
    resolved = await chat_service.resolve_llm_for_agent(
        _byok("anthropic", "claude-sonnet-4-6", REASONING_MODE_NATIVE, "medium"), AGENT,
    )
    assert isinstance(resolved.title_llm, ChatAnthropic) and resolved.title_llm.model == "claude-sonnet-4-6"
    assert resolved.llm.thinking and not resolved.title_llm.thinking  # structured output works without thinking


async def test_a_gemini_choice_titles_with_that_model_at_its_lowest_level():
    resolved = await chat_service.resolve_llm_for_agent(
        _byok("google", "gemini-3.5-flash-lite", REASONING_MODE_NATIVE, "high"), AGENT,
    )
    assert isinstance(resolved.title_llm, ChatGoogleGenerativeAI)
    assert resolved.title_llm.model.removeprefix("models/") == "gemini-3.5-flash-lite"
    assert resolved.title_llm.thinking_level == "minimal" and not resolved.title_llm.include_thoughts


async def test_the_chat_model_itself_when_it_already_runs_plain_at_low_effort():
    resolved = await chat_service.resolve_llm_for_agent(_byok("openai", "gpt-6-luna", REASONING_MODE_NONE, "low"), AGENT)
    assert resolved.title_llm is resolved.llm  # nothing to change: no second client


async def test_the_default_model_titles_with_itself_plain(monkeypatch):
    built = []

    def build(provider, model, native=False):
        built.append((provider, model, native))
        return SimpleNamespace(provider=provider, model=model, native=native)

    monkeypatch.setattr(chat_service, "build_platform_llm", build)
    default = SimpleNamespace(name="google", model_name="gemini-3.5-flash-lite", reasoning_mode=REASONING_MODE_NATIVE,
                              display_name="Default", platform_slot=None, is_platform_default=True)
    session = _Session(_Result(first=(None, None, "medium")), _Result(rows=[default]))
    resolved = await chat_service.resolve_llm_for_agent(session, AGENT)
    assert (resolved.title_llm.provider, resolved.title_llm.model) == ("google", "gemini-3.5-flash-lite")
    assert resolved.llm.native and not resolved.title_llm.native
    assert resolved.fallback is None  # no other Default model configured: nothing else is ever used
