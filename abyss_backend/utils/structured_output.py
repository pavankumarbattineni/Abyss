"""Asking a model for a reply in a fixed shape (provider-native structured output).

For internal calls whose reply code reads -- a thread title, a visual format
name -- the provider is held to a JSON schema instead of the reply being parsed
from free text. Answers to the user (streamed Markdown with visual blocks) are
not shaped this way.

One rule per provider: Claude gets `json_schema` (output_config.format).
LangChain's default for Claude is a forced tool call, which current Claude
models reject (forced tool_choice returns a 400). OpenAI and Gemini get
LangChain's default, which is their native JSON schema.
"""

from __future__ import annotations

import logging
from typing import Any, TypeVar

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from pydantic import BaseModel

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def structured(llm: BaseChatModel, schema: type[T]):
    """`llm` held to `schema`; invoking it returns {"raw", "parsed", "parsing_error"}
    (raw is the model's message, so its token usage can still be counted)."""
    method = "json_schema" if isinstance(llm, ChatAnthropic) else None
    kwargs: dict[str, Any] = {"include_raw": True}
    if method:
        kwargs["method"] = method
    return llm.with_structured_output(schema, **kwargs)


async def ask_structured(
    llm: BaseChatModel, schema: type[T], messages: list, config: dict | None = None,
) -> tuple[T | None, AIMessage | None]:
    """(parsed reply, raw message) -- or (None, None) when the call failed, so
    the caller can fall back to a free-text call. A reply that came back but
    didn't fit the schema gives (None, raw): its tokens were still spent."""
    try:
        result = await structured(llm, schema).ainvoke(messages, config=config)
    except Exception as exc:
        logger.warning("Structured %s call failed (%s); falling back to free text", schema.__name__, type(exc).__name__)
        return None, None
    parsed = result.get("parsed")
    return (parsed if isinstance(parsed, schema) else None), result.get("raw")
