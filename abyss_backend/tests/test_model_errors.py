"""Model errors (section 10): rate limits wait and retry, quotas don't; waits
back off with jitter or as the provider asks; the free Default models switch
to another one when a provider stays down; a refusal ends the call cleanly."""
from types import SimpleNamespace

import httpx
import openai
import pytest
from langchain_core.messages import AIMessage

from abyss_agents.middleware import RestartFailedReply, StopOnRefusal, restart_wait, was_refused
from services.stream_projector import retry_notice
from utils.backoff import backoff_delay, retry_after
from utils.llm_providers import ModelRefused, classify_llm_error


class Request(SimpleNamespace):
    def override(self, **kw):
        return Request(**{**self.__dict__, **kw})


def _openai_429(code=None, headers=None):
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(429, request=request, headers=headers or {})
    return openai.RateLimitError("rate limited", response=response, body={"code": code} if code else None)


def test_a_rate_limit_is_worth_waiting_for_a_used_up_quota_is_not():
    assert classify_llm_error(_openai_429())[0] == "rate_limited"
    exc = _openai_429(code="insufficient_quota")
    assert classify_llm_error(exc)[0] == "quota_exceeded" and "billing" in classify_llm_error(exc)[1]


def test_waits_follow_the_provider_or_back_off_with_jitter():
    assert retry_after(_openai_429(headers={"retry-after": "7"})) == 7.0
    assert retry_after(_openai_429(headers={"retry-after-ms": "1500"})) == 1.5
    wrapped = RuntimeError("model call failed")
    wrapped.__cause__ = _openai_429(headers={"retry-after": "4"})
    assert retry_after(wrapped) == 4.0  # found through the cause chain
    assert retry_after(ValueError("no response")) is None
    # Without a header: exponential, capped, never zero, and not all the same.
    delays = [backoff_delay(3, 3.0, 30.0) for _ in range(50)]
    assert all(6.0 <= d <= 12.0 for d in delays) and len(set(delays)) > 1
    assert backoff_delay(10, 3.0, 30.0) <= 30.0
    assert restart_wait(_openai_429(headers={"retry-after": "500"}), 1) == 30.0  # a long ask is capped


async def test_a_rate_limited_call_is_tried_again_after_the_wait():
    waits, calls = [], []

    async def handler(request):
        calls.append(request.model)
        if len(calls) == 1:
            raise _openai_429(headers={"retry-after": "2"})
        return SimpleNamespace(result=[AIMessage("done")])

    restart = RestartFailedReply(attempts=2, wait=lambda exc, attempt: waits.append(attempt) or 0.0)
    response = await restart.awrap_model_call(Request(messages=[], model="main"), handler)
    assert response.result[0].content == "done" and waits == [1]


async def test_a_used_up_quota_fails_at_once():
    calls = []

    async def handler(request):
        calls.append(1)
        raise _openai_429(code="insufficient_quota")

    with pytest.raises(openai.RateLimitError):
        await RestartFailedReply(attempts=3, wait=lambda *_: 0.0).awrap_model_call(Request(messages=[]), handler)
    assert calls == [1]


async def test_a_default_model_switches_to_its_fallback_when_the_provider_stays_down():
    calls = []

    async def handler(request):
        calls.append(request.model)
        if request.model == "main":
            raise _openai_429()
        return SimpleNamespace(result=[AIMessage("from the fallback")])

    restart = RestartFailedReply(attempts=2, wait=lambda *_: 0.0, fallback=("backup", "Backup model"))
    response = await restart.awrap_model_call(Request(messages=[], model="main"), handler)
    assert calls == ["main", "main", "main", "backup"]  # first try + 2 retries, then the fallback once
    assert response.result[0].content == "from the fallback"


async def test_a_refusal_ends_the_call_and_is_never_retried():
    def reply(**meta):
        return SimpleNamespace(result=[AIMessage("Part of an answer", response_metadata=meta)])

    assert was_refused(AIMessage("", response_metadata={"stop_reason": "refusal"}))
    assert was_refused(AIMessage("", response_metadata={"finish_reason": "SAFETY"}))
    assert was_refused(AIMessage("", additional_kwargs={"refusal": "I can't help with that."}))
    assert not was_refused(AIMessage("", response_metadata={"stop_reason": "end_turn"}))

    calls = []

    async def refusing(request):
        calls.append(1)
        return reply(stop_reason="refusal")

    async def guarded(request):  # the order in build_agent: StopOnRefusal inside the restarts
        return await StopOnRefusal().awrap_model_call(request, refusing)

    with pytest.raises(ModelRefused):
        await RestartFailedReply(attempts=3, wait=lambda *_: 0.0).awrap_model_call(Request(messages=[]), guarded)
    assert calls == [1]
    assert classify_llm_error(ModelRefused("x"))[0] == "model_refused"


def test_the_chat_says_what_is_happening():
    assert retry_notice({"code": "rate_limited", "seconds": 12}).endswith("Trying again in 12s…")
    assert "rate limiting" in retry_notice({"code": "rate_limited", "seconds": 12})
    assert retry_notice({"fallback": "Gemini 3.6 Flash"}) == (
        "The model is unavailable right now. Continuing with Gemini 3.6 Flash."
    )
