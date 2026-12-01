"""What the main agent sees of earlier turns, and when it summarizes
(abyss_agents/history.py)."""

from types import SimpleNamespace

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

import constants
from abyss_agents import history as h


def call(name, call_id, text=""):
    return AIMessage(text, tool_calls=[{"name": name, "args": {"task": "t"}, "id": call_id}])


def summary(text="earlier stuff"):
    return HumanMessage(h.SUMMARY_PREFIX + text, additional_kwargs={"lc_source": "summarization"})


def THOUGHT(text):
    """A native reasoning block, as LangChain gives it."""
    return {"type": "reasoning", "reasoning": text}


def contents(messages):
    return [(type(m).__name__, m.content) for m in messages]


def two_turns():
    return [
        HumanMessage("Create an arithmetic calculator."),
        call("formula_specialist", "c1", [THOUGHT("delegate")]),
        ToolMessage("formulas: a+b, a-b", tool_call_id="c1"),
        AIMessage([THOUGHT("build it"), {"type": "text", "text": "Here is your calculator."}]),
        HumanMessage("Create a BMI calculator."),
    ]


def test_first_turn_is_untouched():
    first = two_turns()[:4]
    assert h.trim_past_turns(first) == first


def test_earlier_turns_become_question_and_answer():
    assert contents(h.trim_past_turns(two_turns())) == [
        ("HumanMessage", "Create an arithmetic calculator."),
        ("AIMessage", [{"type": "text", "text": "Here is your calculator."}]),
        ("HumanMessage", "Create a BMI calculator."),
    ]


def test_current_turn_keeps_its_tool_calls_and_results():
    messages = two_turns() + [call("formula_specialist", "c2"), ToolMessage("bmi = kg/m2", tool_call_id="c2")]
    trimmed = h.trim_past_turns(messages)
    assert contents(trimmed[3:]) == [
        ("AIMessage", ""), ("ToolMessage", "bmi = kg/m2"),
    ] and trimmed[3].tool_calls[0]["id"] == "c2"
    # No result is left without its call, and no call without its result.
    ids = {c["id"] for m in trimmed if isinstance(m, AIMessage) for c in m.tool_calls}
    assert {m.tool_call_id for m in trimmed if isinstance(m, ToolMessage)} == ids == {"c2"}


def test_paused_approval_is_part_of_the_current_turn():
    messages = two_turns() + [call("delete_file", "c9")]  # waiting for the user's decision
    assert h.trim_past_turns(messages)[-1].tool_calls[0]["id"] == "c9"


def test_text_beside_a_tool_call_and_several_reasoning_blocks_are_dropped():
    messages = [
        HumanMessage("q1"),
        call("x", "a", "Let me check."),
        ToolMessage("r", tool_call_id="a"),
        AIMessage([THOUGHT("one"), {"type": "text", "text": "<call>fake</call>"}, THOUGHT("two"),
                   {"type": "text", "text": "Answer one."}]),
        HumanMessage("q2"),
    ]
    assert contents(h.trim_past_turns(messages)) == [
        ("HumanMessage", "q1"),
        ("AIMessage", [{"type": "text", "text": "<call>fake</call>"}, {"type": "text", "text": "Answer one."}]),
        ("HumanMessage", "q2"),
    ]


def test_native_thinking_blocks_are_removed():
    answer = AIMessage([{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "Done."}])
    trimmed = h.trim_past_turns([HumanMessage("q1"), answer, HumanMessage("q2")])
    assert trimmed[1].content == [{"type": "text", "text": "Done."}]


def test_openai_answer_is_sent_back_without_its_orphaned_item_id():
    # A past GPT answer from the Responses API: reasoning item rs_..., then the
    # message item msg_... With the reasoning stripped, the msg_ id must go too:
    # OpenAI rejects a message item sent without its reasoning item (HTTP 400).
    from langchain_openai.chat_models.base import _construct_responses_api_input

    answer = AIMessage([
        {"type": "reasoning", "id": "rs_1", "summary": [{"type": "summary_text", "text": "hmm"}]},
        {"type": "text", "text": "Hello!", "id": "msg_1", "annotations": []},
    ], response_metadata={"model_provider": "openai"})
    trimmed = h.trim_past_turns([HumanMessage("hi"), answer, HumanMessage("find jobs")])
    assert trimmed[1].content == [{"type": "text", "text": "Hello!", "annotations": []}]

    items = _construct_responses_api_input(trimmed)
    assert not any(item.get("type") == "reasoning" for item in items)
    reply = next(item for item in items if item.get("role") == "assistant")
    assert "id" not in reply
    assert reply["content"][0]["text"] == "Hello!"


def test_cancelled_turn_without_answer_keeps_the_question():
    messages = [HumanMessage("q1"), call("x", "a"), ToolMessage("r", tool_call_id="a"), HumanMessage("q2")]
    assert contents(h.trim_past_turns(messages)) == [("HumanMessage", "q1"), ("HumanMessage", "q2")]


def test_summary_message_is_kept_and_not_mistaken_for_a_question():
    messages = [summary(), HumanMessage("q1"), AIMessage("a1"), HumanMessage("q2")]
    trimmed = h.trim_past_turns(messages)
    assert h.is_summary(trimmed[0]) and contents(trimmed[1:]) == [
        ("HumanMessage", "q1"), ("AIMessage", "a1"), ("HumanMessage", "q2"),
    ]


def test_threshold_is_three_quarters_of_the_window():
    big = SimpleNamespace(profile={"max_input_tokens": 1_000_000})
    small = SimpleNamespace(profile={"max_input_tokens": 32_000})
    unknown = SimpleNamespace(profile=None, model="claude-haiku-4-5-20251001")
    assert h.summary_threshold(big) == 750_000  # e.g. Haiku 5.5: summarized at 750k
    assert h.summary_threshold(small) == 24_000
    assert h.context_window(unknown) == 200_000
    assert h.context_window(SimpleNamespace(profile=None, model="new-model")) == constants.DEFAULT_CONTEXT_WINDOW


async def test_summarizes_only_at_the_start_of_a_turn(monkeypatch):
    calls = []

    async def fake_parent(self, state, runtime):
        calls.append(len(state["messages"]))
        return None

    monkeypatch.setattr(h.SummarizationMiddleware, "abefore_model", fake_parent)
    middleware = h.TurnStartSummarization(FakeListChatModel(responses=["summary"], profile={"max_input_tokens": 1_000_000}))
    mid_turn = {"messages": two_turns() + [call("x", "z"), ToolMessage("r", tool_call_id="z")]}
    await middleware.abefore_model(mid_turn, None)
    assert calls == []  # a tool result is last: mid-turn, left alone
    await middleware.abefore_model({"messages": two_turns()}, None)
    assert calls == [5]  # a new question is last: checked


def test_summarizer_reads_the_whole_history_and_counts_the_trimmed_view():
    middleware = h.TurnStartSummarization(FakeListChatModel(responses=["summary"], profile={"max_input_tokens": 1_000_000}))
    assert middleware.trim_tokens_to_summarize == 750_000
    full = two_turns()
    assert middleware.token_counter(full) < h.count_tokens_approximately(full)


def test_the_last_answers_reported_usage_never_triggers_a_summary():
    """It is the previous turn's whole working request (an artifact it re-read),
    not what the next turn sends."""
    middleware = h.TurnStartSummarization(FakeListChatModel(responses=["s"], profile={"max_input_tokens": 100_000}))
    answer = AIMessage("Done.", usage_metadata={"input_tokens": 90_000, "output_tokens": 500, "total_tokens": 90_500},
                       response_metadata={"model_provider": "fakelistchatmodel"})
    messages = [HumanMessage("q1"), answer, HumanMessage("q2")]
    assert not middleware._should_summarize(messages, middleware.token_counter(messages))


def test_the_summary_is_written_from_the_conversation_not_tool_traffic():
    middleware = h.TurnStartSummarization(FakeListChatModel(responses=["s"], profile={"max_input_tokens": 1_000_000}))
    history = [summary("before"), *two_turns()[:4]]
    assert contents(middleware._trim_messages_for_summary(history)) == [
        ("HumanMessage", h.SUMMARY_PREFIX + "before"),
        ("HumanMessage", "Create an arithmetic calculator."),
        ("AIMessage", [{"type": "text", "text": "Here is your calculator."}]),
    ]


def test_too_much_for_the_summarizer_keeps_the_previous_summary_and_recent_turns():
    middleware = h.TurnStartSummarization(FakeListChatModel(responses=["s"], profile={"max_input_tokens": 1_000_000}))
    middleware.trim_tokens_to_summarize = 300
    turns = [m for n in range(10) for m in (HumanMessage(f"q{n} " + "x" * 200), AIMessage(f"a{n} " + "y" * 200))]
    kept = middleware._trim_messages_for_summary([summary("before"), *turns])
    assert h.is_summary(kept[0]) and kept[-1].content.startswith("a9")
    assert not any(m.content.startswith("q0") for m in kept)


def test_a_cheaper_model_writes_the_summary_when_given():
    agent_model = FakeListChatModel(responses=["unused"], profile={"max_input_tokens": 1_000_000})
    summarizer = FakeListChatModel(responses=["summary"], profile={"max_input_tokens": 32_000})
    middleware = h.TurnStartSummarization(agent_model, summarizer=summarizer)
    assert middleware.model is summarizer
    # When to summarize still follows the agent's own model (its larger window).
    assert middleware.threshold == h.TurnStartSummarization(agent_model).threshold
