"""Keeping each model call's prompt a cacheable prefix.

Providers bill repeated input at a fraction of the price when a request starts
with exactly what an earlier one did (OpenAI and Gemini automatically; Claude
at the breakpoints the request marks). Two things here make that work turn
after turn:

- CurrentTimeMiddleware: the time a question was asked rides on that question
  (saved with it, so it reads the same in later turns), instead of ending the
  system prompt. In the system prompt it changed every minute, and with it
  everything after it -- the whole history -- had to be paid in full on the
  next turn. Providers reuse a cached prefix only when a request starts with
  an earlier request exactly, so nothing already sent may change
  (history.trim_past_turns compacts finished turns in blocks for the same reason).
- ClaudeCacheMiddleware: Claude's breakpoints (Anthropic's prompt caching,
  https://platform.claude.com/docs/en/build-with-claude/prompt-caching): the
  tools, the system prompt and the end of the request (LangChain's
  AnthropicPromptCachingMiddleware), plus the end of the earlier turns -- the
  last block that stays the same into the next turn, since the current turn
  is sent differently once it is past (tool calls left out, reasoning
  stripped). Four breakpoints, Anthropic's limit.
- OpenAICacheKeyMiddleware: OpenAI keeps a prefix cached on the machine that
  served it and routes by a hash of the prefix's start; a `prompt_cache_key`
  (https://platform.openai.com/docs/guides/prompt-caching) joins that hash, so
  one agent's calls -- its tools and system prompt are the same every time --
  keep landing where its prefix is cached.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_anthropic.middleware import AnthropicPromptCachingMiddleware
from langchain_core.messages import AnyMessage, HumanMessage
from langchain_openai import ChatOpenAI

from abyss_agents.history import ASKED_AT, _is_question

CACHE_CONTROL = {"type": "ephemeral", "ttl": "5m"}


def current_time_note(now: datetime | None = None) -> str:
    """Anchor for relative time ("last 24 hours") -- models don't know the time."""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    return (
        "(Note from the app, not written by the user.) "
        f"Current time: {now.strftime('%Y-%m-%dT%H:%MZ')} (UTC, {now.strftime('%A')}). "
        "Resolve relative times ('today', 'last 24 hours') from this moment -- a "
        "24-hour window ends now, not at midnight -- and state the exact range you used."
    )


def _last_question_index(messages: list[AnyMessage]) -> int | None:
    return next((i for i in range(len(messages) - 1, -1, -1) if _is_question(messages[i])), None)


def _with_text(message: AnyMessage, text: str) -> AnyMessage:
    """The message with `text` added as a last text part (a copy)."""
    content = message.content
    if isinstance(content, str):
        return message.model_copy(update={"content": f"{content}\n\n{text}" if content else text})
    return message.model_copy(update={"content": [*content, {"type": "text", "text": text}]})


def _with_breakpoint(message: AnyMessage) -> AnyMessage | None:
    """The message with a cache breakpoint on its last text part, or None if it has none."""
    content = message.content
    if isinstance(content, str):
        if not content.strip():
            return None
        return message.model_copy(update={"content": [{"type": "text", "text": content, "cache_control": CACHE_CONTROL}]})
    parts = list(content)
    for i in range(len(parts) - 1, -1, -1):
        part = parts[i]
        if isinstance(part, dict) and part.get("type") == "text" and str(part.get("text", "")).strip():
            parts[i] = {**part, "cache_control": CACHE_CONTROL}
            return message.model_copy(update={"content": parts})
    return None


def new_question(text: str, now: datetime | None = None) -> HumanMessage:
    """The user's question as the run receives it, with the time it was asked."""
    return HumanMessage(text, additional_kwargs={ASKED_AT: (now or datetime.now(UTC)).astimezone(UTC).isoformat()})


def asked_at(message: AnyMessage) -> datetime | None:
    """When a question was asked, as saved with it (ASKED_AT); None if it wasn't."""
    raw = message.additional_kwargs.get(ASKED_AT)
    try:
        return datetime.fromisoformat(raw) if isinstance(raw, str) else None
    except ValueError:
        return None


class CurrentTimeMiddleware(AgentMiddleware):
    """Adds the time a question was asked to the question, for every model call.

    A question saved with its time (ASKED_AT, set when the user sends it) reads
    the same in every later turn too, so a turn's requests -- and the next
    turn's -- keep starting with what the previous one sent. A compacted past
    question no longer carries a time (history.past_turns). The current
    question saved without one (an older thread, a specialist's brief) gets
    the time fixed when the agent was built, once per request.
    """

    def __init__(self, now: datetime | None = None) -> None:
        super().__init__()
        self.note = current_time_note(now)

    def _with_time(self, request: Any) -> Any:
        messages = list(request.messages)
        last = _last_question_index(messages)
        if last is None:
            return request
        for index, message in enumerate(messages):
            if not _is_question(message):
                continue
            when = asked_at(message)
            if when is not None:
                messages[index] = _with_text(message, current_time_note(when))
            elif index == last:
                messages[index] = _with_text(message, self.note)
        return request.override(messages=messages)

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        return handler(self._with_time(request))

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        return await handler(self._with_time(request))


class OpenAICacheKeyMiddleware(AgentMiddleware):
    """Sends `key` as OpenAI's prompt_cache_key; other providers' requests pass
    unchanged. Inside any model switch (a fallback), so it sees the model the
    request goes to."""

    def __init__(self, key: str) -> None:
        super().__init__()
        self.key = key

    def _keyed(self, request: Any) -> Any:
        if not isinstance(request.model, ChatOpenAI):
            return request
        return request.override(model_settings={**request.model_settings, "prompt_cache_key": self.key})

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        return handler(self._keyed(request))

    async def awrap_model_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        return await handler(self._keyed(request))


def cache_key(agent_id: Any) -> str:
    """An agent's prompt_cache_key: its own, as its prefix is its own."""
    return f"abyss-agent-{agent_id}"


class ClaudeCacheMiddleware(AnthropicPromptCachingMiddleware):
    """Claude's cache breakpoints; other providers' requests pass unchanged.

    Must run last (innermost), so it marks the request exactly as it is sent.
    """

    def __init__(self) -> None:
        super().__init__(ttl=CACHE_CONTROL["ttl"], unsupported_model_behavior="ignore")

    def _apply_caching(self, request: Any) -> Any:
        request = super()._apply_caching(request)
        messages = list(request.messages)
        index = _last_question_index(messages)
        if not index:  # no earlier turns (or no question): the end-of-request breakpoint covers it
            return request
        marked = _with_breakpoint(messages[index - 1])
        if marked is None:
            return request
        messages[index - 1] = marked
        return request.override(messages=messages)
