"""What the main agent sees of the conversation, and when it is summarized.

Two middlewares, both on the main agent only (specialists have no history):

* `PastTurnTrimMiddleware` -- earlier turns reach the model with their tool
  calls and results (so a follow-up can use what tools found without calling
  them again), compacted: each result at most PAST_TOOL_RESULT_MAX_CHARS, an
  artifact write's content as its size (it lives in the artifact), reasoning
  and the providers' own item ids left out, and calls without a result (a
  stopped run) dropped with any result whose call is gone. Turns are compacted
  in blocks (PAST_TURNS_UNTRIMMED_TOKENS): the most recent finished turns stay
  as they were sent until enough of them gather, so each request starts with
  the previous one exactly -- the prefix providers cache -- and a turn, once
  compacted, reads the same way every time. The current turn is passed
  untouched (the agent needs its own tool calls and results to finish it). It
  changes only the model's view: the saved history stays whole, so
  refresh-resume, tool approvals and tracing are unaffected.

* `TurnStartSummarization` -- LangChain's SummarizationMiddleware, but it runs
  only at the start of a turn (never mid-turn), triggers only when the history
  the model actually sees (the trimmed view) passes 400k tokens (or 75% of a
  smaller context window), summarizes that conversation -- the previous
  summary, each question and its answer, not tool traffic -- and uses a
  chat-oriented prompt. Each summary is announced with a custom event so the
  chat can save and show it.

* `ContextBudgetMiddleware` -- the last line of defence (main agent and
  specialists): when one model call would still exceed its share of the
  context window (one huge question, huge tool results, very long kept
  turns), the oldest earlier turns are left out of that call, then the
  longest texts are shortened in the middle, so the request never fails for
  being too long. Like trimming, it changes only that call's view.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, SummarizationMiddleware
from langchain_core.callbacks.manager import adispatch_custom_event
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    ToolMessage,
    filter_messages,
)
from langchain_core.messages.utils import count_tokens_approximately, trim_messages
from langgraph.graph.message import REMOVE_ALL_MESSAGES

import constants
from abyss_agents.artifacts import ARTIFACT_WRITE_TOOLS
from abyss_agents.tool_display import ARTIFACT, shown_input

logger = logging.getLogger(__name__)

# Custom event announcing a summary (handled in services/chat_service.py).
SUMMARY_EVENT = "abyss_summary"
SUMMARY_PREFIX = "Here is a summary of the conversation to date:\n\n"

# Native thinking/reasoning content blocks (Anthropic, Gemini, OpenAI).
_THINKING_BLOCK_TYPES = {"thinking", "redacted_thinking", "reasoning"}
# Claude's thinking blocks: each is bound to everything before it in the
# conversation, so it must go when anything before it changes (below).
_CLAUDE_THINKING_TYPES = {"thinking", "redacted_thinking"}

CHAT_SUMMARY_PROMPT = r"""You are summarizing the earlier part of a conversation between a user and an AI assistant, so the assistant can continue it without the full history.

Write a concise summary that keeps everything needed to continue naturally:

## User's goals
What the user is trying to achieve, and any preferences or constraints they stated.

## Key facts and results
Facts, numbers, formulas, names, decisions and conclusions established so far -- including details from tool or specialist results that later questions may need.

## Answers already given
What the assistant already produced (briefly), so it isn't repeated or contradicted.

## Open questions
Anything unresolved or promised for later. Write "None" if there is nothing.

Write in plain prose and lists. Write maths as \( ... \) inline or \[ ... \] on its own line -- never with $ signs. Do not add anything that is not in the conversation.

<messages>
Messages to summarize:
{messages}
</messages>"""


def is_summary(message: AnyMessage) -> bool:
    """The message SummarizationMiddleware puts in place of older history."""
    return isinstance(message, HumanMessage) and (
        message.additional_kwargs.get("lc_source") == "summarization"
    )


def _is_question(message: AnyMessage) -> bool:
    """A message the user wrote -- not a summary or a note from the system
    (abyss_agents/middleware.py system_note), which are marked lc_source."""
    return isinstance(message, HumanMessage) and not message.additional_kwargs.get("lc_source")


def strip_reasoning(message: AIMessage) -> AIMessage | None:
    """The answer without its native reasoning blocks; None if nothing else is left."""
    content = message.content
    if isinstance(content, str):
        cleaned: Any = content.strip()
        empty = not cleaned
    else:
        cleaned = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") in _THINKING_BLOCK_TYPES:
                    continue
                if block.get("type") == "text":
                    text = block.get("text", "").strip()
                    if not text:
                        continue
                    # Drop the provider's item id too: OpenAI's Responses API
                    # rejects a message item (msg_...) sent back without the
                    # reasoning item (rs_...) that preceded it -- the one just
                    # stripped. Without an id the answer is sent as plain text.
                    block = {k: v for k, v in block.items() if k != "id"} | {"text": text}
            elif isinstance(block, str):
                block = block.strip()
                if not block:
                    continue
            cleaned.append(block)
        empty = not cleaned
    if empty:
        return None
    kwargs = {k: v for k, v in message.additional_kwargs.items() if k != "reasoning_content"}
    return message.model_copy(update={"content": cleaned, "additional_kwargs": kwargs})


# Where a question keeps the time it was asked (abyss_agents/caching.py shows it
# to the model): saved with the question, so it reads the same in later turns.
ASKED_AT = "abyss_asked_at"


def trim_past_turns(messages: list[AnyMessage], untrimmed_tokens: int | None = None) -> list[AnyMessage]:
    """Earlier turns as the model sees them; the current turn untouched.

    The current turn starts at the last user question. Finished turns before
    the trim boundary (trim_boundary) are compacted (past_turns); those after
    it are sent as they were (recent_turns), so each request starts with the
    previous one exactly until the boundary moves.
    """
    start = next((i for i in range(len(messages) - 1, -1, -1) if _is_question(messages[i])), None)
    if not start:  # first turn (or no question at all): nothing earlier to trim
        return list(messages)
    if untrimmed_tokens is None:
        untrimmed_tokens = constants.PAST_TURNS_UNTRIMMED_TOKENS
    boundary = trim_boundary(messages[:start], untrimmed_tokens)
    return past_turns(messages[:boundary]) + recent_turns(messages[boundary:start]) + list(messages[start:])


def trim_boundary(finished: list[AnyMessage], untrimmed_tokens: int) -> int:
    """Where compaction ends in the finished turns: after the last turn that
    took the turns left untrimmed since the previous boundary past
    `untrimmed_tokens`. It depends only on the turns before it, so it stays put
    as new turns are added, and moves only once enough of them have gathered.
    0 with nothing to compact yet; with `untrimmed_tokens` 0, every finished turn."""
    starts = [i for i, message in enumerate(finished) if _is_question(message)]
    boundary = 0
    gathered = 0
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(finished)
        gathered += count_tokens_approximately(finished[start:end])
        if gathered > untrimmed_tokens:
            boundary, gathered = end, 0
    return boundary


def _answered_calls(messages: list[AnyMessage]) -> set[str]:
    return {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}


def past_turns(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Finished turns with their tool calls and results, compacted for the model
    (see the module docstring); summaries as they are, questions without the
    time they were asked."""
    answered = _answered_calls(messages)
    called: set[str] = set()
    out: list[AnyMessage] = []
    for message in messages:
        if isinstance(message, AIMessage):
            reply = _past_reply(message, answered)
            if reply is not None:
                called.update(call["id"] for call in reply.tool_calls)
                out.append(reply)
        elif isinstance(message, ToolMessage):
            if message.tool_call_id in called:
                out.append(_past_result(message))
        elif _is_question(message) and ASKED_AT in message.additional_kwargs:
            kwargs = {k: v for k, v in message.additional_kwargs.items() if k != ASKED_AT}
            out.append(message.model_copy(update={"additional_kwargs": kwargs}))
        else:
            out.append(message)
    return out


def recent_turns(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Finished turns not compacted yet, as their calls were sent -- reasoning,
    provider item ids and full tool results kept -- so the request repeats what
    the model already saw. Only what could never be sent as is changes: a turn
    stopped before its tools answered (its calls without a result) and each
    turn's final answer, which no request carried yet, without its reasoning."""
    answered = _answered_calls(messages)
    called: set[str] = set()
    out: list[AnyMessage] = []
    for message in messages:
        if isinstance(message, AIMessage):
            if not message.tool_calls:
                answer = strip_reasoning(message)
                if answer is not None:
                    out.append(answer)
            elif all(call["id"] in answered for call in message.tool_calls):
                called.update(call["id"] for call in message.tool_calls)
                out.append(message)
            else:
                reply = _past_reply(message, answered)
                if reply is not None:
                    called.update(call["id"] for call in reply.tool_calls)
                    out.append(reply)
        elif isinstance(message, ToolMessage):
            if message.tool_call_id in called:
                out.append(message)
        else:
            out.append(message)
    return out


def _past_reply(message: AIMessage, answered: set[str]) -> AIMessage | None:
    """A past reply as text + the tool calls that got a result; None if neither.
    Rebuilt from scratch: only the text (no reasoning, no provider item ids --
    OpenAI rejects a past call or message item sent without the reasoning item
    it followed) and the calls in LangChain's neutral form, which each
    provider sends as a plain call of its own."""
    calls = [_past_call(call) for call in message.tool_calls if call["id"] in answered]
    content = message.content
    if not isinstance(content, str):
        content = [b for b in content if isinstance(b, str) or (isinstance(b, dict) and b.get("type") == "text")]
    text = strip_reasoning(message.model_copy(update={"content": content}))
    if text is None and not calls:
        return None
    return AIMessage(content=text.content if text is not None else "", tool_calls=calls, id=message.id, name=message.name)


def _past_call(call: dict) -> dict:
    """A past tool call; an artifact write keeps its content's size, not the content
    (the artifact holds it, and the conversation's artifact list outlines it)."""
    args = call["args"]
    if call["name"] in ARTIFACT_WRITE_TOOLS:
        args = shown_input(args, {ARTIFACT: True})
    return {"name": call["name"], "args": args, "id": call["id"], "type": "tool_call"}


def _past_result(message: ToolMessage) -> ToolMessage:
    """A past tool result, at most PAST_TOOL_RESULT_MAX_CHARS of its text (less
    for the tools in PAST_TOOL_RESULT_MAX_CHARS_BY_TOOL)."""
    content = message.content
    if not isinstance(content, str):
        parts = [p if isinstance(p, str) else p.get("text", "") if p.get("type") == "text" else "[a non-text part left out]"
                 for p in content]
        content = "\n".join(p for p in parts if p)
    limit = constants.PAST_TOOL_RESULT_MAX_CHARS_BY_TOOL.get(message.name or "", constants.PAST_TOOL_RESULT_MAX_CHARS)
    kept = _shortened(content, limit, "of this earlier result")
    return ToolMessage(content=kept, tool_call_id=message.tool_call_id, name=message.name,
                       status=message.status, id=message.id)


def questions_and_answers(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Finished turns as each question and its last answer (reasoning stripped);
    tool calls and their results left out, a summary kept as is."""
    past = filter_messages(messages, exclude_tool_calls=True)
    trimmed: list[AnyMessage] = []
    answer: AIMessage | None = None
    for message in past:
        if isinstance(message, HumanMessage):
            if answer is not None:
                trimmed.append(answer)
                answer = None
            trimmed.append(message)
        elif isinstance(message, AIMessage):
            answer = strip_reasoning(message) or answer  # keep the turn's last real answer
        elif isinstance(message, ToolMessage):
            continue  # a result whose call was already gone
        else:
            trimmed.append(message)
    if answer is not None:
        trimmed.append(answer)
    return trimmed


def _view(messages: list[AnyMessage]) -> list[AnyMessage]:
    return trim_past_turns(messages) if constants.TRIM_PAST_TURNS else list(messages)


def context_window(llm: BaseChatModel) -> int:
    """Input context window of the selected model, in tokens."""
    from database.seed import KNOWN_CONTEXT_WINDOWS

    profile = getattr(llm, "profile", None) or {}
    if isinstance(profile.get("max_input_tokens"), int):
        return profile["max_input_tokens"]
    name = str(getattr(llm, "model", None) or getattr(llm, "model_name", "") or "")
    name = name.removeprefix("models/")
    return KNOWN_CONTEXT_WINDOWS.get(name, constants.DEFAULT_CONTEXT_WINDOW)


def summary_threshold(llm: BaseChatModel) -> int:
    """Tokens of (trimmed) history at which a conversation is summarized:
    SUMMARIZATION_TRIGGER_TOKENS, or 75% of the model's context window when that
    is smaller. Also how much a summarizer model may read."""
    share = int(context_window(llm) * constants.SUMMARIZATION_TRIGGER_FRACTION)
    return max(1, min(constants.SUMMARIZATION_TRIGGER_TOKENS, share))


def _count_view(messages: list[AnyMessage]) -> int:
    return count_tokens_approximately(_view(messages))


class PastTurnTrimMiddleware(AgentMiddleware):
    """Sends earlier turns to the model compacted (trim_past_turns)."""

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        return handler(request.override(messages=trim_past_turns(request.messages)))

    async def awrap_model_call(
        self, request: Any, handler: Callable[[Any], Awaitable[Any]]
    ) -> Any:
        return await handler(request.override(messages=trim_past_turns(request.messages)))


class TurnStartSummarization(SummarizationMiddleware):
    """Summarizes older history at the start of a turn, sized to the model.

    `summarizer` writes the summary (a cheaper model for this background work;
    `llm` by default); when to summarize is set by the agent's own model `llm`,
    how much the summarizer reads by its own window.
    """

    def __init__(self, llm: BaseChatModel, summarizer: BaseChatModel | None = None) -> None:
        self.threshold = summary_threshold(llm)
        super().__init__(
            model=summarizer or llm,
            trigger=("tokens", self.threshold),
            keep=("messages", constants.SUMMARIZATION_KEEP_MESSAGES),
            token_counter=_count_view,
            summary_prompt=CHAT_SUMMARY_PROMPT,
            trim_tokens_to_summarize=summary_threshold(summarizer or llm),
        )

    def _should_summarize_based_on_reported_tokens(self, messages: list[AnyMessage], threshold: float) -> bool:
        """Never: LangChain also summarizes when the last answer's reported usage
        passes the threshold, but that is the previous turn's whole working
        request (an artifact it re-read, tool results) -- not what the next turn
        sends, which is all that is measured here."""
        return False

    def _trim_messages_for_summary(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        """What the summary is written from: the conversation being replaced --
        the previous summary, each question and its answer, never tool calls or
        their results. When that is more than the summarizer can read, the
        previous summary and the most recent turns that fit."""
        conversation = questions_and_answers(messages)
        limit = self.trim_tokens_to_summarize
        if limit is None or count_tokens_approximately(conversation) <= limit:
            return conversation
        head = conversation[:1] if conversation and is_summary(conversation[0]) else []
        recent = trim_messages(
            conversation[len(head):], max_tokens=max(1, limit - count_tokens_approximately(head)),
            token_counter=count_tokens_approximately, strategy="last", start_on="human", allow_partial=True,
        )
        return head + recent

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        messages = state["messages"]
        if not messages or not _is_question(messages[-1]):
            return None  # mid-turn: never summarize
        return super().before_model(state, runtime)

    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        messages = state["messages"]
        if not messages or not _is_question(messages[-1]):
            return None  # mid-turn (tool results, approvals): never summarize
        update = await super().abefore_model(state, runtime)
        if update:
            new_messages = [m for m in update["messages"] if getattr(m, "id", None) != REMOVE_ALL_MESSAGES]
            summary = next((m for m in new_messages if is_summary(m)), None)
            if summary is not None:
                kept = len(new_messages) - 1
                try:
                    await adispatch_custom_event(SUMMARY_EVENT, {
                        "content": str(summary.content).removeprefix(SUMMARY_PREFIX).strip(),
                        "messages_summarized": len(messages) - kept,
                        "tokens_before": _count_view(messages),
                        "tokens_after": _count_view(new_messages),
                    })
                except Exception:  # noqa: BLE001 -- showing it is best-effort
                    logger.warning("Couldn't announce the conversation summary", exc_info=True)
        return update


_CHARS_PER_TOKEN = 4  # what count_tokens_approximately assumes
_MIN_KEPT_TOKENS = 500


def _shortened(text: str, keep_chars: int, what: str = "here: the text is longer than the model can read at once") -> str:
    """The text with its middle left out (start and end kept), marked."""
    if len(text) <= keep_chars:
        return text
    head = keep_chars * 2 // 3
    tail = keep_chars - head
    dropped = len(text) - head - tail
    return f"{text[:head]}\n\n[... {dropped:,} characters left out {what} ...]\n\n{text[len(text) - tail:]}"


def _text_size(message: AnyMessage) -> int:
    content = message.content
    if isinstance(content, str):
        return len(content)
    return max((len(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") == "text"), default=0)


def _shorten_message(message: AnyMessage, keep_chars: int) -> AnyMessage:
    """The message with its (longest) text shortened to about keep_chars."""
    content = message.content
    if isinstance(content, str):
        return message.model_copy(update={"content": _shortened(content, keep_chars)})
    longest = max(
        (i for i, b in enumerate(content) if isinstance(b, dict) and b.get("type") == "text"),
        key=lambda i: len(content[i].get("text", "")),
        default=None,
    )
    if longest is None:
        return message
    blocks = list(content)
    blocks[longest] = {**blocks[longest], "text": _shortened(blocks[longest]["text"], keep_chars)}
    return message.model_copy(update={"content": blocks})


def _without_claude_thinking(message: AnyMessage) -> AnyMessage:
    """The message without Claude's thinking blocks (others are left as they are:
    OpenAI's reasoning items and Gemini's thought signatures must stay with
    their tool calls)."""
    if not isinstance(message, AIMessage) or isinstance(message.content, str):
        return message
    kept = [b for b in message.content if not (isinstance(b, dict) and b.get("type") in _CLAUDE_THINKING_TYPES)]
    return message if len(kept) == len(message.content) else message.model_copy(update={"content": kept})


def fit_to_budget(messages: list[AnyMessage], budget: int) -> list[AnyMessage]:
    """The messages cut down to about `budget` tokens; the same list if they fit.

    1. Earlier turns are left out oldest first, a whole turn at a time (a
       summary of older history is kept).
    2. Then the longest texts of the current turn -- tool results, the user's
       question, earlier replies -- are shortened in the middle. A reply with
       tool calls keeps its calls, so every tool result still has its call.

    Claude binds each thinking block to everything before it in the
    conversation and rejects (or drops) one whose earlier part was edited, so
    from the first message changed here, Claude's thinking blocks are left
    out -- which Claude accepts, even mid tool call.
    """
    count = count_tokens_approximately
    if count(messages) <= budget:
        return messages

    start = next((i for i in range(len(messages) - 1, -1, -1) if _is_question(messages[i])), 0)
    summary = [messages[0]] if start and is_summary(messages[0]) else []
    earlier = list(messages[len(summary):start])
    current = list(messages[start:])
    earlier_count = len(earlier)
    while earlier and count([*summary, *earlier, *current]) > budget:
        earlier.pop(0)
        while earlier and not _is_question(earlier[0]):
            earlier.pop(0)  # the rest of that turn
    result = [*summary, *earlier, *current]
    # The first message whose earlier part changed (turns left out: all after the summary).
    changed_at = len(summary) if len(earlier) < earlier_count else len(result)

    # Longest first; each is cut by what is still over, never below a floor.
    for _ in range(len(result)):
        over = count(result) - budget
        if over <= 0:
            break
        index = max(range(len(result)), key=lambda i: _text_size(result[i]))
        size = _text_size(result[index])
        keep = max(_MIN_KEPT_TOKENS * _CHARS_PER_TOKEN, size - (over + 200) * _CHARS_PER_TOKEN)
        if keep >= size:
            break  # nothing long left to shorten
        result[index] = _shorten_message(result[index], keep)
        changed_at = min(changed_at, index)
    return [*result[:changed_at], *map(_without_claude_thinking, result[changed_at:])]


class ContextBudgetMiddleware(AgentMiddleware):
    """Keeps every model call within its share of the context window."""

    def __init__(self, llm: BaseChatModel) -> None:
        super().__init__()
        self.budget = int(context_window(llm) * constants.CONTEXT_BUDGET_FRACTION)

    def _fit(self, request: Any) -> Any:
        system = request.system_message
        reserve = count_tokens_approximately([system]) if system is not None else 0
        messages = fit_to_budget(request.messages, max(_MIN_KEPT_TOKENS, self.budget - reserve))
        if messages is request.messages:
            return request
        logger.warning(
            "Model call over its context budget (%d tokens); cut down to fit", self.budget - reserve,
        )
        return request.override(messages=messages)

    def wrap_model_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        return handler(self._fit(request))

    async def awrap_model_call(
        self, request: Any, handler: Callable[[Any], Awaitable[Any]]
    ) -> Any:
        return await handler(self._fit(request))
