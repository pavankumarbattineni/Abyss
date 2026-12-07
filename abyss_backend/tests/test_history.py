"""What the main agent sees of earlier turns, and when it summarizes
(abyss_agents/history.py)."""

from types import SimpleNamespace

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

import constants
from abyss_agents import history as h


@pytest.fixture(autouse=True)
def compact_every_finished_turn(monkeypatch):
    """Most tests here are about how a turn is compacted: with no untrimmed
    block, every finished turn is. The block tests pass their own size."""
    monkeypatch.setattr(constants, "PAST_TURNS_UNTRIMMED_TOKENS", 0)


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


def test_earlier_turns_keep_their_tool_calls_and_results_without_reasoning():
    trimmed = h.trim_past_turns(two_turns())
    assert contents(trimmed) == [
        ("HumanMessage", "Create an arithmetic calculator."),
        ("AIMessage", ""),  # the call's reasoning left out; the call kept
        ("ToolMessage", "formulas: a+b, a-b"),
        ("AIMessage", [{"type": "text", "text": "Here is your calculator."}]),
        ("HumanMessage", "Create a BMI calculator."),
    ]
    assert trimmed[1].tool_calls == [{"name": "formula_specialist", "args": {"task": "t"}, "id": "c1", "type": "tool_call"}]
    assert trimmed[2].tool_call_id == "c1"


def test_current_turn_keeps_its_tool_calls_and_results():
    messages = two_turns() + [call("formula_specialist", "c2"), ToolMessage("bmi = kg/m2", tool_call_id="c2")]
    trimmed = h.trim_past_turns(messages)
    assert trimmed[-2] is messages[-2] and trimmed[-1] is messages[-1]  # the current turn as it is
    # No result is left without its call, and no call without its result.
    ids = {c["id"] for m in trimmed if isinstance(m, AIMessage) for c in m.tool_calls}
    assert {m.tool_call_id for m in trimmed if isinstance(m, ToolMessage)} == ids == {"c1", "c2"}


def test_paused_approval_is_part_of_the_current_turn():
    messages = two_turns() + [call("delete_file", "c9")]  # waiting for the user's decision
    assert h.trim_past_turns(messages)[-1].tool_calls[0]["id"] == "c9"


def test_text_beside_a_tool_call_is_kept_and_reasoning_blocks_dropped():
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
        ("AIMessage", "Let me check."),
        ("ToolMessage", "r"),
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


def test_a_stopped_turn_keeps_what_its_tools_returned():
    messages = [HumanMessage("q1"), call("x", "a"), ToolMessage("r", tool_call_id="a"), HumanMessage("q2")]
    assert contents(h.trim_past_turns(messages)) == [
        ("HumanMessage", "q1"), ("AIMessage", ""), ("ToolMessage", "r"), ("HumanMessage", "q2"),
    ]


def test_a_call_without_a_result_and_a_result_without_its_call_are_left_out():
    # Stopped mid-tool: the call got no result (providers reject an unanswered call).
    stopped = AIMessage("Searching.", tool_calls=[{"name": "x", "args": {}, "id": "a"}, {"name": "y", "args": {}, "id": "b"}])
    messages = [HumanMessage("q1"), stopped, ToolMessage("ra", tool_call_id="a"),
                ToolMessage("stray", tool_call_id="zzz"), call("z", "c"), HumanMessage("q2")]
    trimmed = h.trim_past_turns(messages)
    assert contents(trimmed) == [
        ("HumanMessage", "q1"), ("AIMessage", "Searching."), ("ToolMessage", "ra"), ("HumanMessage", "q2"),
    ]
    assert [c["id"] for c in trimmed[1].tool_calls] == ["a"]  # b had no result; c's whole reply goes


def test_a_long_past_result_is_cut_and_says_so():
    long = "start " + "x" * 20_000 + " end"
    messages = [HumanMessage("q1"), call("search", "a"), ToolMessage(long, tool_call_id="a", name="search"),
                AIMessage("a1"), HumanMessage("q2"), call("search", "b"), ToolMessage(long, tool_call_id="b")]
    trimmed = h.trim_past_turns(messages)
    past = trimmed[2]
    assert len(past.content) < constants.PAST_TOOL_RESULT_MAX_CHARS + 200
    assert past.content.startswith("start ") and past.content.endswith(" end")
    assert "characters left out of this earlier result" in past.content and past.name == "search"
    assert trimmed[-1].content == long  # the current turn's result: whole
    assert h.trim_past_turns(messages[:2] + [ToolMessage("short", tool_call_id="a")] + messages[3:])[2].content == "short"


def test_a_past_artifact_write_keeps_its_size_not_its_content():
    page = "<html>" + "x" * 30_000
    write = AIMessage("", tool_calls=[{"name": "write_artifact", "id": "w", "args": {
        "mode": "create", "title": "Roadmap", "type": "html", "content": page}}])
    edit = AIMessage("", tool_calls=[{"name": "edit_artifact", "id": "e", "args": {
        "artifact_id": "a1", "note": "n", "edits": [{"old": "x" * 5000, "new": "y"}] * 3}}])
    messages = [HumanMessage("q1"), write, ToolMessage("{}", tool_call_id="w"), edit, ToolMessage("{}", tool_call_id="e"),
                AIMessage("Done."), HumanMessage("q2")]
    trimmed = h.trim_past_turns(messages)
    assert trimmed[1].tool_calls[0]["args"] == {"mode": "create", "title": "Roadmap", "type": "html", "content_chars": len(page)}
    assert trimmed[3].tool_calls[0]["args"] == {"artifact_id": "a1", "note": "n", "edits_count": 3}
    assert h.count_tokens_approximately(trimmed) < 200  # not the page, every turn
    assert messages[1].tool_calls[0]["args"]["content"] == page  # the saved history is untouched


def test_a_past_result_that_is_not_text_keeps_its_text():
    result = ToolMessage([{"type": "text", "text": "chart data"}, {"type": "image", "url": "https://x/y.png"}], tool_call_id="a")
    trimmed = h.trim_past_turns([HumanMessage("q1"), call("plot", "a"), result, AIMessage("a1"), HumanMessage("q2")])
    assert trimmed[2].content == "chart data\n[a non-text part left out]"


def test_the_same_turn_is_compacted_the_same_way_every_time():
    messages = two_turns() + [AIMessage("BMI done."), HumanMessage("Now a loan calculator.")]
    once, again = h.trim_past_turns(messages), h.trim_past_turns(list(messages))
    assert [m.model_dump() for m in once] == [m.model_dump() for m in again]  # a stable, cacheable prefix
    # Turn 1 reads the same whether turn 2 is the current turn or a past one.
    assert [m.model_dump() for m in h.trim_past_turns(two_turns())[:4]] == [m.model_dump() for m in once[:4]]


def test_summary_message_is_kept_and_not_mistaken_for_a_question():
    messages = [summary(), HumanMessage("q1"), AIMessage("a1"), HumanMessage("q2")]
    trimmed = h.trim_past_turns(messages)
    assert h.is_summary(trimmed[0]) and contents(trimmed[1:]) == [
        ("HumanMessage", "q1"), ("AIMessage", "a1"), ("HumanMessage", "q2"),
    ]


def tool_turn(n, result_chars=400):
    """One finished turn: a question, a reasoned tool call, its result, the answer."""
    return [
        HumanMessage(f"question {n}"),
        call("search", f"c{n}", [THOUGHT(f"plan {n}")]),
        ToolMessage("r" * result_chars, tool_call_id=f"c{n}", name="search"),
        AIMessage([THOUGHT(f"wrap {n}"), {"type": "text", "text": f"answer {n}"}]),
    ]


def test_recent_finished_turns_are_sent_as_they_were():
    messages = tool_turn(1, result_chars=9000) + [HumanMessage("question 2")]
    view = h.trim_past_turns(messages, untrimmed_tokens=10_000)
    assert view[1] is messages[1]  # the call keeps its reasoning, as sent during turn 1
    assert view[2].content == "r" * 9000  # the result isn't cut yet
    assert view[3].content == [{"type": "text", "text": "answer 1"}]  # the answer, never sent yet, without its reasoning


def test_the_boundary_moves_in_blocks_and_only_forward():
    turns = [m for n in range(1, 7) for m in tool_turn(n, result_chars=2000)]
    finished = turns  # six finished turns of ~600 tokens each
    per_turn = h.count_tokens_approximately(tool_turn(1, result_chars=2000))
    boundaries = [h.trim_boundary(finished[: 4 * k], 2 * per_turn) for k in range(1, 7)]
    assert boundaries == sorted(boundaries)  # never moves back
    assert len(set(boundaries)) < len(boundaries)  # stays put between moves
    assert h.trim_boundary(finished, 10**9) == 0  # nothing compacted while it all fits
    assert h.trim_boundary(finished, 0) == len(finished)  # 0: every finished turn


def test_a_recent_turn_stopped_before_its_tools_answered_is_repaired():
    stopped = AIMessage("Searching.", tool_calls=[{"name": "x", "args": {}, "id": "a"}, {"name": "y", "args": {}, "id": "b"}])
    messages = [HumanMessage("q1"), stopped, ToolMessage("ra", tool_call_id="a"), ToolMessage("stray", tool_call_id="z"),
                HumanMessage("q2")]
    view = h.trim_past_turns(messages, untrimmed_tokens=10_000)
    assert [c["id"] for c in view[1].tool_calls] == ["a"]
    assert contents(view) == [
        ("HumanMessage", "q1"), ("AIMessage", "Searching."), ("ToolMessage", "ra"), ("HumanMessage", "q2"),
    ]


def test_compacted_questions_lose_their_time_and_recent_ones_keep_it():
    stamped = HumanMessage("q1", additional_kwargs={h.ASKED_AT: "2026-12-07T10:00:00+00:00"})
    messages = [stamped, AIMessage("a1"), HumanMessage("q2")]
    assert h.ASKED_AT not in h.trim_past_turns(messages, untrimmed_tokens=0)[0].additional_kwargs
    assert h.trim_past_turns(messages, untrimmed_tokens=10_000)[0].additional_kwargs[h.ASKED_AT]
    assert stamped.additional_kwargs[h.ASKED_AT]  # the saved question is untouched


def test_image_and_format_results_are_cut_shorter_once_past():
    long = "x" * 20_000
    messages = [HumanMessage("q1"), call("search_images", "a"), ToolMessage(long, tool_call_id="a", name="search_images"),
                call("search", "b"), ToolMessage(long, tool_call_id="b", name="search"), AIMessage("a1"), HumanMessage("q2")]
    view = h.trim_past_turns(messages)
    assert len(view[2].content) < constants.PAST_TOOL_RESULT_MAX_CHARS_BY_TOOL["search_images"] + 200
    assert len(view[4].content) > constants.PAST_TOOL_RESULT_MAX_CHARS  # other tools keep the usual share


def test_threshold_is_400k_or_three_quarters_of_a_smaller_window():
    big = SimpleNamespace(profile={"max_input_tokens": 1_000_000})
    gpt6 = SimpleNamespace(profile=None, model="gpt-6-luna")  # 922k window
    mid = SimpleNamespace(profile={"max_input_tokens": 400_000})
    small = SimpleNamespace(profile={"max_input_tokens": 32_000})
    unknown = SimpleNamespace(profile=None, model="claude-haiku-4-5-20251001")
    assert h.summary_threshold(big) == 400_000  # not 750k: a 1M window is summarized at 400k
    assert h.summary_threshold(gpt6) == 400_000
    assert h.summary_threshold(mid) == 300_000  # 75% of a window smaller than ~533k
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
    assert middleware.trim_tokens_to_summarize == 400_000
    full = [HumanMessage("q1"), call("search", "a"), ToolMessage("x" * 40_000, tool_call_id="a"), AIMessage("a1"),
            HumanMessage("q2")]
    assert middleware.token_counter(full) < h.count_tokens_approximately(full) // 5  # the capped result is what's sent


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


# --- What each provider receives for a past turn with tool calls -------------------

def _past_gpt_turn():
    """A GPT turn from the Responses API: reasoning, a function call (fc_...), its
    result, then the answer (msg_...) -- as LangChain saves them."""
    calling = AIMessage(
        [{"type": "reasoning", "id": "rs_1", "summary": []},
         {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "search", "arguments": '{"q": "kyoto"}'}],
        tool_calls=[{"name": "search", "args": {"q": "kyoto"}, "id": "call_1"}],
        response_metadata={"model_provider": "openai"},
    )
    answer = AIMessage([{"type": "reasoning", "id": "rs_2", "summary": []},
                        {"type": "text", "text": "Kyoto is lovely.", "id": "msg_2", "annotations": []}],
                       response_metadata={"model_provider": "openai"})
    return [HumanMessage("Tell me about Kyoto."), calling, ToolMessage("Kyoto: temples", tool_call_id="call_1"), answer,
            HumanMessage("And Osaka?")]


def test_openai_gets_the_past_call_without_provider_item_ids():
    from langchain_openai.chat_models.base import _construct_responses_api_input

    items = _construct_responses_api_input(h.trim_past_turns(_past_gpt_turn()))
    assert not any(i.get("type") == "reasoning" for i in items)
    calls = [i for i in items if i.get("type") == "function_call"]
    assert calls == [{"type": "function_call", "name": "search", "arguments": '{"q": "kyoto"}', "call_id": "call_1"}]
    assert any(i.get("type") == "function_call_output" and i["call_id"] == "call_1" for i in items)
    assert not any(str(i.get("id", "")).startswith(("fc_", "msg_", "rs_")) for i in items)


def test_claude_gets_the_past_call_and_result_as_a_pair():
    from langchain_anthropic import ChatAnthropic

    write = AIMessage([{"type": "thinking", "thinking": "plan", "signature": "sig"},
                       {"type": "tool_use", "id": "toolu_1", "name": "write_artifact", "input": {"content": "x" * 9000}}],
                      tool_calls=[{"name": "write_artifact", "args": {"mode": "create", "content": "x" * 9000}, "id": "toolu_1"}])
    messages = [HumanMessage("Make a page."), write, ToolMessage('{"artifact_id": "a1"}', tool_call_id="toolu_1"),
                AIMessage("Done."), HumanMessage("Make it blue.")]
    payload = ChatAnthropic(model="claude-sonnet-4-6", api_key="sk-ant-test")._get_request_payload(h.trim_past_turns(messages))
    sent = payload["messages"]
    tool_use = next(b for m in sent if m["role"] == "assistant" and isinstance(m["content"], list)
                    for b in m["content"] if b.get("type") == "tool_use")
    assert tool_use["id"] == "toolu_1" and tool_use["input"] == {"mode": "create", "content_chars": 9000}
    assert not any(b.get("type") == "thinking" for m in sent if isinstance(m["content"], list) for b in m["content"])
    results = [b for m in sent if m["role"] == "user" and isinstance(m["content"], list)
               for b in m["content"] if b.get("type") == "tool_result"]
    assert [r["tool_use_id"] for r in results] == ["toolu_1"]


def test_gemini_gets_the_past_call_and_its_response():
    from langchain_google_genai.chat_models import _parse_chat_history

    _, contents_ = _parse_chat_history(h.trim_past_turns(_past_gpt_turn()))
    parts = [p for c in contents_ for p in c.parts]
    assert [p.function_call.name for p in parts if p.function_call] == ["search"]
    assert [p.function_response.name for p in parts if p.function_response] == ["search"]
