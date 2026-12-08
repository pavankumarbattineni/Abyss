"""Shaping LangSmith runs into Tracing rows (services/trace_sync.py)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from services import trace_sync as ts

T0 = datetime(2026, 11, 13, 10, 0, 0, tzinfo=timezone.utc)


def run(name, run_type, dotted, parent=None, *, start=0.0, end=1.0, trace_id=None, **kw):
    return SimpleNamespace(
        id=kw.pop("id", uuid4()), trace_id=trace_id, parent_run_id=parent, name=name, run_type=run_type,
        dotted_order=dotted, start_time=T0 + timedelta(seconds=start),
        end_time=None if end is None else T0 + timedelta(seconds=end),
        error=kw.pop("error", None), inputs=kw.pop("inputs", {}), outputs=kw.pop("outputs", {}),
        prompt_tokens=kw.pop("prompt_tokens", None), completion_tokens=kw.pop("completion_tokens", None),
        total_tokens=kw.pop("total_tokens", None), total_cost=kw.pop("total_cost", None),
        extra=kw.pop("extra", {}), tags=kw.pop("tags", []), app_path=kw.pop("app_path", None),
    )


def lc(kind, content, **kwargs):
    return {"lc": 1, "type": "constructor", "id": ["langchain", "schema", "messages", kind],
            "kwargs": {"content": content, **kwargs}}


def sample_trace(user="u1", end=4.0):
    root_id = uuid4()
    root = run("abyss.agent_turn", "chain", "20261113T100000000000Z" + str(root_id), id=root_id,
               trace_id=root_id, end=end,
               inputs={"messages": [{"type": "human", "content": "What is Abyss?"}]},
               outputs={"messages": [{"type": "human", "content": "What is Abyss?"},
                                     {"type": "ai", "content": "A no-code agent platform."}]},
               extra={"metadata": {"user_id": user, "thread_id": "t1", "agent_name": "Guide",
                                   "abyss_kind": "agent_turn", "noise": "x" * 50}},
               app_path="/o/org/projects/p/proj/r/run")
    base = root.dotted_order
    llm = run("ChatGoogleGenerativeAI", "llm", base + ".20261113T100001Z" + "a", parent=root_id, trace_id=root_id,
              start=1, end=2.5, prompt_tokens=100, completion_tokens=20, total_tokens=120, total_cost=0.0005,
              inputs={"messages": [[lc("SystemMessage", "be brief"), lc("HumanMessage", "What is Abyss?")]]},
              outputs={"generations": [[{"text": "", "message": lc("AIMessage", [{"type": "text", "text": "A no-code agent platform."}],
                                                                       tool_calls=[{"name": "search", "args": {"q": "abyss"}}])}]]},
              extra={"metadata": {"ls_model_name": "gemini-3.5-flash-lite", "langgraph_node": "model"}})
    tool = run("search", "tool", base + ".20261113T100002Z" + "b", parent=root_id, trace_id=root_id,
               start=2.6, end=3.0, inputs={"input": "abyss"}, error="timeout")
    return root, [tool, root, llm]  # deliberately out of order


def test_spans_in_execution_order_with_depth():
    root, runs = sample_trace()
    spans = ts.build_spans(runs)
    assert [s["run_type"] for s in spans] == ["chain", "llm", "tool"]
    assert [s["depth"] for s in spans] == [0, 1, 1]
    assert [s["position"] for s in spans] == [0, 1, 2]
    assert spans[1]["latency_ms"] == 1500
    assert spans[1]["start_time"].tzinfo is None  # stored as naive UTC


def test_llm_messages_are_normalised():
    _, runs = sample_trace()
    llm = next(s for s in ts.build_spans(runs) if s["run_type"] == "llm")
    assert llm["inputs"] == {"messages": [{"role": "system", "content": "be brief"},
                                          {"role": "user", "content": "What is Abyss?"}]}
    out = llm["outputs"]["messages"][0]
    assert out["role"] == "assistant" and out["content"] == "A no-code agent platform."
    assert out["tool_calls"] == [{"name": "search", "args": {"q": "abyss"}}]
    assert llm["model"] == "gemini-3.5-flash-lite"
    assert llm["meta"] == {"ls_model_name": "gemini-3.5-flash-lite", "langgraph_node": "model"}


def test_summary_totals_and_previews():
    root, runs = sample_trace()
    spans = ts.build_spans(runs)
    summary = ts.summarize(root, spans)
    assert summary["name"] == "Guide" and summary["kind"] == "agent_turn"
    assert summary["thread_id"] == "t1"
    assert summary["status"] == "success"           # tool error was handled
    assert summary["error_count"] == 1
    assert (summary["llm_calls"], summary["tool_calls"], summary["span_count"]) == (1, 1, 3)
    assert summary["total_tokens"] == 120 and summary["total_cost"] == 0.0005
    assert summary["models"] == ["gemini-3.5-flash-lite"]
    assert summary["input_preview"] == "What is Abyss?"
    assert summary["output_preview"] == "A no-code agent platform."
    assert summary["latency_ms"] == 4000 and summary["complete"] is True
    assert "langsmith_url" not in summary


def test_unfinished_trace_is_not_complete():
    root, runs = sample_trace(end=None)
    summary = ts.summarize(root, ts.build_spans(runs))
    assert summary["complete"] is False and summary["status"] == "pending"


def test_large_payloads_are_trimmed():
    value, cut = ts.trim_payload({"text": "x" * 50_000}, limit=1_000)
    assert cut is True and len(value["_truncated"]) == 1_000
    small, cut = ts.trim_payload({"a": 1})
    assert small == {"a": 1} and cut is False


async def test_trace_of_another_user_is_never_stored(monkeypatch):
    root, runs = sample_trace(user="someone-else")
    monkeypatch.setattr(ts.ls, "fetch_trace_runs", lambda trace_id: runs)
    stored = []

    async def fake_store(*args):
        stored.append(args)

    monkeypatch.setattr(ts, "_store", fake_store)
    assert await ts.sync_trace(str(root.id), "u1") is None
    assert stored == []


def test_title_trace_preview_is_the_users_message():
    assert ts._title_subject('Message: """Plan a trip to Goa"""\nTitle:') == "Plan a trip to Goa"
    assert ts._title_subject('Message: """A very long question cut off by the preview') == "A very long question cut off by the preview"
    assert ts._title_subject("plain text") == "plain text"


def test_missing_langsmith_project_reads_as_no_runs(monkeypatch):
    """LangSmith creates a project on its first traced run; before that a
    refresh must find nothing, not fail."""
    from datetime import UTC, datetime

    from langsmith.utils import LangSmithNotFoundError

    from utils import langsmith_client as ls

    class Missing:
        def read_project(self, **_):
            raise LangSmithNotFoundError("Project abyss-prod not found")

    ls._project_id.cache_clear()
    monkeypatch.setattr(ls, "_client", lambda: Missing())
    assert ls.list_user_root_runs("u", datetime.now(UTC)) == []
    assert ls.fetch_trace_runs("t") == []
    ls._project_id.cache_clear()


def test_refresh_errors_say_what_went_wrong():
    from langsmith.utils import LangSmithAuthError, LangSmithConnectionError, LangSmithError

    from routers.traces import _sync_error

    assert "API key" in _sync_error(LangSmithAuthError("401"))
    assert "API key" in _sync_error(LangSmithError("403 Client Error: Forbidden"))
    assert "unreachable" in _sync_error(LangSmithConnectionError("timeout"))
    assert "unreachable" not in _sync_error(ValueError("bug"))


def test_cache_tokens_are_kept_per_call_and_summed_per_trace():
    root, runs = sample_trace()
    llm = next(r for r in runs if r.run_type == "llm")
    llm.prompt_token_details = {"cache_read": 80, "cache_creation": 0, "ephemeral_5m_input_tokens": 10}
    spans = ts.build_spans(runs)
    call = next(s for s in spans if s["run_type"] == "llm")
    assert (call["cache_read_tokens"], call["cache_write_tokens"]) == (80, 10)
    assert next(s for s in spans if s["run_type"] == "tool")["cache_read_tokens"] == 0
    trace = ts.summarize(root, spans)
    assert (trace["prompt_tokens"], trace["cache_read_tokens"], trace["cache_write_tokens"]) == (100, 80, 10)


# ── LangSmith's own figures, as LangSmith shows them ────────────────────────

def test_first_token_time_from_langsmith():
    root, runs = sample_trace()
    root.first_token_time = T0 + timedelta(seconds=1.75)
    llm = next(r for r in runs if r.run_type == "llm")
    llm.first_token_time = T0 + timedelta(seconds=1.75)
    spans = ts.build_spans(runs)
    assert next(s for s in spans if s["run_type"] == "llm")["first_token_ms"] == 750
    assert next(s for s in spans if s["run_type"] == "tool")["first_token_ms"] is None
    assert ts.summarize(root, spans)["first_token_ms"] == 1750


def test_first_token_falls_back_to_the_first_streaming_call():
    root, runs = sample_trace()
    llm = next(r for r in runs if r.run_type == "llm")
    llm.first_token_time = T0 + timedelta(seconds=1.5)  # the call starts at 1 s
    assert ts.summarize(root, ts.build_spans(runs))["first_token_ms"] == 1500


def test_costs_are_langsmiths_when_it_has_them():
    root, runs = sample_trace()
    spans = ts.build_spans(runs)
    assert next(s for s in spans if s["run_type"] == "llm")["total_cost"] == 0.0005
    assert ts.summarize(root, spans)["total_cost"] == 0.0005


def test_a_call_langsmith_has_no_price_for_is_priced_at_abyss_prices():
    root, runs = sample_trace()
    llm = next(r for r in runs if r.run_type == "llm")
    llm.total_cost = None
    llm.extra["metadata"]["ls_provider"] = "google_genai"
    cost = next(s for s in ts.build_spans(runs) if s["run_type"] == "llm")["total_cost"]
    from utils.pricing import compute_cost_usd
    assert cost == compute_cost_usd("google", "gemini-3.5-flash-lite", 100, 0, 20)


# ── An LLM call's messages, kept readable when large ─────────────────────────

def test_small_messages_are_kept_whole():
    messages = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]
    assert ts.fit_messages(messages) == ({"messages": messages}, False)


def test_large_messages_keep_the_system_prompt_and_the_newest():
    messages = [{"role": "system", "content": "S" * 5000}] + [
        {"role": "user" if i % 2 else "assistant", "content": f"{i}:" + "x" * 3000} for i in range(40)
    ]
    value, cut = ts.fit_messages(messages)
    kept = value["messages"]
    assert cut and len(json_size(value)) <= ts.PAYLOAD_LIMIT
    assert kept[0]["role"] == "system" and kept[0]["content"].startswith("S" * 100)
    assert "earlier messages left out" in kept[1]["content"]
    assert kept[-1]["content"].startswith("39:")  # the newest, never dropped
    assert "more characters" in kept[-2]["content"]  # older ones shortened


def json_size(value):
    import json
    return json.dumps(value, ensure_ascii=False)


def test_turn_output_keeps_only_this_turn():
    earlier = [{"type": "human", "id": "q1", "content": "first"}, {"type": "ai", "id": "a1", "content": "one"}]
    this_turn = [{"type": "human", "id": "q2", "content": "second"}, {"type": "ai", "id": "a2", "content": "two"}]
    inputs = {"messages": [this_turn[0]]}
    assert ts.turn_output(inputs, {"messages": earlier + this_turn}) == {"messages": this_turn}


def test_turn_output_falls_back_to_last_human_and_leaves_others():
    msgs = [{"type": "human", "content": "a"}, {"type": "ai", "content": "b"},
            {"type": "human", "content": "c"}, {"type": "ai", "content": "d"}]
    assert ts.turn_output({"messages": [{"content": "c"}]}, {"messages": msgs})["messages"] == msgs[2:]
    # First turn, no messages, or not a message payload: unchanged.
    assert ts.turn_output({"messages": [msgs[0]]}, {"messages": msgs[:2]}) == {"messages": msgs[:2]}
    assert ts.turn_output({"x": 1}, {"y": 2}) == {"y": 2}
    assert ts.turn_output(None, "text") == "text"


def test_turn_output_with_serialised_messages():
    q1, a1 = lc("HumanMessage", "first", id="q1"), lc("AIMessage", "one", id="a1")
    q2, a2 = lc("HumanMessage", "second", id="q2"), lc("AIMessage", "two", id="a2")
    assert ts.turn_output({"messages": [q2]}, {"messages": [q1, a1, q2, a2]}) == {"messages": [q2, a2]}
    # No ids: from the last human message.
    q1.pop("kwargs").pop("id", None)
    assert ts.turn_output({"messages": [{"content": "?"}]}, {"messages": [lc("HumanMessage", "a"), a1, lc("HumanMessage", "b"), a2]})["messages"][0]["kwargs"]["content"] == "b"


def test_catch_up_stores_only_missing_finished_traces_of_existing_users():
    def root(trace_id, user, end=1.0):
        return run("abyss.agent_turn", "chain", "x", trace_id=trace_id, end=end, extra={"metadata": {"user_id": user}})

    roots = [root("t1", "u1"), root("t2", "u1"), root("t3", "gone"), root("t4", "u2", end=None),
             root("t5", None), root("t1", "u1")]
    assert ts.to_store(roots, done={"t2"}, users={"u1", "u2"}) == [("t1", "u1")]


def test_root_listings_fetch_only_the_fields_they_need(monkeypatch):
    from datetime import UTC, datetime

    from utils import langsmith_client as ls

    seen = []

    class Runs:
        def query_v2(self, **query):
            seen.append(query)
            return iter([])

    class Api:
        runs = Runs()

    monkeypatch.setattr(ls, "_project_id", lambda: "p1")
    monkeypatch.setattr(ls, "_api", lambda: Api())
    ls.list_root_runs(datetime.now(UTC))
    ls.list_user_root_runs("u", datetime.now(UTC))
    ls.fetch_trace_runs("t")
    assert all(q["project_ids"] == ["p1"] and q["include_subtree_usage"] for q in seen)
    assert all("INPUTS" not in q["selects"] and "TRACE_ID" in q["selects"] for q in seen[:2])
    assert {"INPUTS", "OUTPUTS", "PARENT_RUN_IDS", "TOTAL_COST"} <= set(seen[2]["selects"])
    assert seen[2]["trace_id"] == "t" and (datetime.now(UTC) - seen[2]["min_start_time"]).days in (399, 400)


def test_v2_runs_read_as_the_old_run_shape():
    """A v2 run (upper-case enums, parent_run_ids, wrapped token details,
    metadata apart from extra) reads as the schemas.Run the sync expects."""
    from datetime import UTC, datetime
    from types import SimpleNamespace as NS
    from uuid import uuid4

    from utils import langsmith_client as ls

    root_id, child_id = uuid4(), uuid4()
    child = NS(
        id=child_id, trace_id=root_id, name="ChatOpenAI", run_type="LLM", status="SUCCESS",
        start_time=datetime.now(UTC), end_time=None, parent_run_ids=[root_id],
        extra={}, metadata={"user_id": "u1"}, inputs=None, outputs={"x": 1}, tags=["a"],
        prompt_tokens=10, completion_tokens=5, total_tokens=15, total_cost=0.01,
        prompt_token_details=NS(raw={"cache_read": 4}), completion_token_details=None,
    )
    run = ls._to_run(child)
    assert (run.run_type, run.status, run.parent_run_id) == ("llm", "success", root_id)
    assert run.extra["metadata"]["user_id"] == "u1"
    assert run.prompt_token_details == {"cache_read": 4}
    assert run.inputs == {} and run.total_tokens == 15


def test_v2_errors_read_as_the_old_errors():
    import httpx
    from langsmith import _exceptions as v2
    from langsmith.utils import LangSmithAuthError, LangSmithConnectionError, LangSmithRateLimitError

    from utils import langsmith_client as ls

    request = httpx.Request("POST", "https://x/api/v2/runs/query")

    def status(cls, code):
        return cls("e", response=httpx.Response(code, request=request), body=None)

    assert isinstance(ls._as_old_error(status(v2.AuthenticationError, 401)), LangSmithAuthError)
    assert isinstance(ls._as_old_error(status(v2.RateLimitError, 429)), LangSmithRateLimitError)
    assert isinstance(ls._as_old_error(v2.APIConnectionError(request=request)), LangSmithConnectionError)
