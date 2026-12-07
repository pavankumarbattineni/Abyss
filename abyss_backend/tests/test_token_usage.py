"""A run's token usage by part and model, and its cost (utils/token_usage.py; no LLM, no database)."""
import pytest

from utils.platform_llm import configured_default
from utils.pricing import compute_cost_usd
from utils.token_usage import (
    PART_BACKGROUND,
    PART_MAIN,
    PART_SPECIALISTS,
    TokenCount,
    UsageLedger,
    cache_usage,
    run_parts,
)


def usage(inp, out, *, read=0, reasoning=0, **details):
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "input_token_details": {"cache_read": read, **details},
        "output_token_details": {"reasoning": reasoning},
    }


def test_cache_tokens_are_read_however_langchain_reports_them():
    def details(**d):
        return {"input_token_details": d}

    assert cache_usage(details(cache_read=5, cache_creation=3)) == (5, 3)
    # Split by cache length (LangChain then zeroes cache_creation).
    assert cache_usage(details(cache_read=5, cache_creation=0, ephemeral_5m_input_tokens=7)) == (5, 7)
    assert cache_usage(details(cache_read=None)) == (0, 0) and cache_usage({}) == (0, 0)


def test_reasoning_tokens_are_kept_apart_from_the_answer_but_inside_output():
    count = TokenCount.from_usage(usage(1000, 900, reasoning=600))
    assert (count.output_tokens, count.reasoning_tokens) == (900, 600)
    assert TokenCount.from_usage({}) == TokenCount() and not TokenCount()


def test_each_part_is_priced_at_its_own_model():
    ledger = UsageLedger()
    ledger.add(PART_MAIN, "anthropic", "claude-sonnet-4-6", usage(10_000, 1_000, read=6_000))
    ledger.add(PART_MAIN, "anthropic", "claude-sonnet-4-6", usage(2_000, 500))  # same model: one entry
    ledger.add(PART_SPECIALISTS, "anthropic", "claude-sonnet-4-6", usage(4_000, 800, reasoning=300))
    ledger.add(PART_BACKGROUND, "openai", "gpt-5-mini", usage(300, 10))
    ledger.add(PART_BACKGROUND, "openai", "gpt-5-mini", {})  # a call without usage counts nothing

    main = compute_cost_usd("anthropic", "claude-sonnet-4-6", 12_000, 6_000, 1_500)
    specialists = compute_cost_usd("anthropic", "claude-sonnet-4-6", 4_000, 0, 800)
    background = compute_cost_usd("openai", "gpt-5-mini", 300, 0, 10)
    assert ledger.cost_usd(PART_MAIN) == pytest.approx(main)
    assert ledger.cost_usd() == pytest.approx(main + specialists + background)
    assert ledger.total() == TokenCount(16_300, 6_000, 0, 2_310, 300)
    parts = ledger.parts()
    assert set(parts) == {PART_MAIN, PART_SPECIALISTS, PART_BACKGROUND}
    assert parts[PART_SPECIALISTS]["reasoning_tokens"] == 300


def test_a_call_without_a_model_is_priced_at_the_runs_model():
    ledger = UsageLedger()
    ledger.add(PART_MAIN, None, None, usage(1_000, 100))
    assert ledger.cost_usd() is None  # the run's model isn't known yet: no made-up price
    ledger.run_model = ("anthropic", "claude-sonnet-4-6")
    assert ledger.cost_usd() == compute_cost_usd("anthropic", "claude-sonnet-4-6", 1_000, 0, 100)


def test_an_unknown_price_never_reads_as_zero():
    ledger = UsageLedger()
    ledger.add(PART_MAIN, "openai", "no-such-model", usage(1_000, 100))
    assert ledger.cost_usd() is None
    ledger.add(PART_BACKGROUND, *configured_default(), usage(175, 8))
    # The known part is counted, the unknown one isn't guessed.
    assert ledger.cost_usd() == compute_cost_usd(*configured_default(), 175, 0, 8)


def test_a_paused_run_continues_its_own_ledger():
    ledger = UsageLedger()
    ledger.add(PART_MAIN, "google_genai", "gemini-2.5-flash", usage(5_000, 400, read=1_000, reasoning=200))
    ledger.add(PART_BACKGROUND, "openai", "gpt-5-mini", usage(300, 10))
    restored = UsageLedger.from_json(ledger.to_json())
    assert restored.total() == ledger.total() and restored.cost_usd() == ledger.cost_usd()
    # LangChain's "google_genai" is priced under Abyss's "google".
    assert restored.to_json()[0]["provider"] == "google"
    assert UsageLedger.from_json(None).total() == TokenCount()


def test_calls_and_the_largest_call_are_kept_apart_from_the_summed_input():
    ledger = UsageLedger()
    for inp in (40_000, 140_000, 90_000):  # one turn's calls, each resending the conversation
        ledger.add(PART_MAIN, "openai", "gpt-6-luna", usage(inp, 500))
    ledger.add(PART_BACKGROUND, "openai", "gpt-5-mini", usage(300, 10))
    main = ledger.parts()[PART_MAIN]
    assert main["input_tokens"] == 270_000  # the sum, as before
    assert (main["calls"], main["largest_call_input_tokens"]) == (3, 140_000)
    assert ledger.calls() == (4, 140_000)
    # A paused run resumes with them; a resumed call can raise the largest.
    restored = UsageLedger.from_json(ledger.to_json())
    restored.add(PART_MAIN, "openai", "gpt-6-luna", usage(150_000, 500))
    assert restored.calls(PART_MAIN) == (4, 150_000)
    # Older saved runs (no counts) and totals added as a TokenCount: unknown, not 0.
    old = UsageLedger.from_json([{"part": "main", "provider": "openai", "model": "x", "input_tokens": 9, "output_tokens": 1}])
    assert "calls" not in old.parts()[PART_MAIN]


def test_the_stream_counts_every_model_call_under_its_part():
    from langchain_core.messages import AIMessage

    from abyss_agents.visual_repair import INTERNAL_TAG
    from services.stream_projector import StreamProjector

    projector = StreamProjector(lambda _chunk: None, {"research_specialist"})

    def end(node, agent=None, tags=(), model="claude-sonnet-4-6", inp=1_000):
        md = {"langgraph_node": node, "ls_provider": "anthropic", "ls_model_name": model}
        if agent:
            md["lc_agent_name"] = agent
        message = AIMessage(content="", usage_metadata={"input_tokens": inp, "output_tokens": 10, "total_tokens": inp + 10})
        projector.handle({"event": "on_chat_model_end", "run_id": f"r{inp}", "metadata": md,
                          "tags": list(tags), "data": {"output": message}})

    end("model", inp=1_000)                                   # the main agent
    end("model", agent="research_specialist", inp=2_000)      # a specialist
    end("TurnStartSummarization.before_model", inp=3_000)     # a summary
    end("model", tags=[INTERNAL_TAG], model="claude-haiku-4-5", inp=4_000)  # a hidden visual repair
    parts = projector.usage.parts()
    assert parts[PART_MAIN]["input_tokens"] == 1_000
    assert parts[PART_SPECIALISTS]["input_tokens"] == 2_000
    assert parts[PART_BACKGROUND]["input_tokens"] == 7_000  # the repair counts too, at its own model


def test_a_saved_runs_parts_older_runs_count_as_the_agents():
    ledger = UsageLedger()
    ledger.add(PART_MAIN, "anthropic", "claude-sonnet-4-6", usage(1_000, 100))
    ledger.add(PART_SPECIALISTS, None, None, usage(2_000, 200))  # priced at the run's model
    parts = run_parts(ledger.to_json(), TokenCount(), ("anthropic", "claude-sonnet-4-6"), None)
    assert set(parts) == {PART_MAIN, PART_SPECIALISTS}
    assert parts[PART_SPECIALISTS]["cost_usd"] == compute_cost_usd("anthropic", "claude-sonnet-4-6", 2_000, 0, 200)
    # Before the breakdown: the totals, at the run's saved cost, as the agent's.
    legacy = run_parts(None, TokenCount(input_tokens=500, output_tokens=50), ("openai", "gpt-5-mini"), 0.0042)
    assert legacy == {PART_MAIN: {**legacy[PART_MAIN], "input_tokens": 500, "cost_usd": 0.0042}}
    assert run_parts(None, TokenCount(), (None, None), None) == {}
