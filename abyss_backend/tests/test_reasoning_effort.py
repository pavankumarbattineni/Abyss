"""Reasoning effort (utils/reasoning_effort.py): the user's Low / Medium / High
becomes each model's own level, and reaches the provider's request."""

import pytest
from pydantic import ValidationError

from schemas.auth import UpdateSettingsRequest
from utils.llm_providers import _build_google, _build_openai
from utils.llm_providers import background_model
from utils.reasoning_effort import specialist_effort, supports_effort, to_provider_effort


def test_low_is_the_models_lowest_level_never_none():
    assert to_provider_effort("google", "gemini-3.5-flash-lite", "low") == "minimal"
    assert to_provider_effort("google", "gemini-3.1-pro-preview", "low") == "low"  # has no "minimal"
    assert to_provider_effort("openai", "gpt-6-luna", "low") == "low"  # skips "none"
    assert to_provider_effort("openai", "gpt-5.4", "low") == "low"


def test_medium_is_the_default_and_high_is_the_providers_high():
    assert to_provider_effort("openai", "gpt-6-astra", None) == "medium"
    assert to_provider_effort("openai", "gpt-6-astra", "bogus") == "medium"
    # High is "high", never "xhigh"/"max" (they can think past the silence watchdog).
    assert to_provider_effort("openai", "gpt-6-astra", "high") == "high"
    assert to_provider_effort("google", "gemini-4-neon", "high") == "high"


def test_models_without_effort_levels_run_at_their_default():
    assert to_provider_effort("google", "gemini-3.8-flash", "high") is None  # no LangChain profile
    assert to_provider_effort("anthropic", "claude-haiku-4-5-20251001", "high") is None  # thinking budget, no effort
    assert supports_effort("anthropic", "claude-opus-5-5")
    assert supports_effort("anthropic", "claude-haiku-5-5")  # no LangChain levels: from KNOWN_EFFORT_LEVELS
    assert supports_effort("google", "gemini-4-carbon")


def test_claude_request_carries_adaptive_thinking_and_the_effort():
    from utils.llm_providers import _build_anthropic

    payload = _build_anthropic("claude-sonnet-5-5", "k", True, "low")._get_request_payload([("user", "hi")])
    assert payload["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert payload["output_config"] == {"effort": "low"}
    # Claude Haiku 4.5: a thinking budget (it has no effort control).
    haiku = _build_anthropic("claude-haiku-4-5-20251001", "k", True, None)._get_request_payload([("user", "hi")])
    assert haiku["thinking"] == {"type": "enabled", "budget_tokens": 4000} and "output_config" not in haiku


def test_openai_request_carries_the_effort():
    assert _build_openai("gpt-6-luna", "k", True, "low").reasoning == {"effort": "low", "summary": "detailed"}
    assert _build_openai("gpt-6-luna", "k", True, None).reasoning == {"effort": "medium", "summary": "detailed"}
    # Effort without native output (no summary asked for).
    assert _build_openai("gpt-6-luna", "k", False, "high").reasoning == {"effort": "high"}
    assert _build_openai("gpt-6-luna", "k", False, None).reasoning is None


def test_gemini_request_carries_the_effort_and_the_platform_level_stays_fixed():
    byok = _build_google("gemini-3.6-flash", "k", True, "high")
    assert (byok.thinking_level, byok.include_thoughts) == ("high", True)
    # The platform's own models (no user effort): the level fixed by the profile.
    platform = _build_google("gemini-3.5-flash-lite", "k", True, None)
    assert (platform.thinking_level, platform.include_thoughts) == ("medium", True)
    hidden = _build_google("gemini-3.1-pro-preview", "k", False, "low")
    assert hidden.thinking_level == "low" and not hidden.include_thoughts


def test_settings_accept_only_the_three_efforts():
    assert UpdateSettingsRequest(reasoning_effort="high").reasoning_effort == "high"
    for bad in ("none", "max", "xhigh"):
        with pytest.raises(ValidationError):
            UpdateSettingsRequest(reasoning_effort=bad)
    with pytest.raises(ValidationError):
        UpdateSettingsRequest()


def test_specialists_follow_the_users_effort_up_to_medium():
    # Main agent -> specialists: Low -> Low, Medium -> Medium, High -> Medium.
    assert [specialist_effort(e) for e in ("low", "medium", "high")] == ["low", "medium", "medium"]
    assert specialist_effort("unknown") == "medium"  # the default


def test_background_work_moves_to_the_providers_small_model_only_when_cheaper():
    assert background_model("anthropic", "claude-opus-5-5") == "claude-haiku-5-5"
    assert background_model("openai", "gpt-6-astra") == "gpt-6-luna"
    assert background_model("google", "gemini-3.1-pro-preview") == "gemini-3.5-flash-lite"
    # Already the small model, or a price we can't compare: the selected model stays.
    assert background_model("anthropic", "claude-haiku-5-5") == "claude-haiku-5-5"
    assert background_model("openai", "unknown-model") == "unknown-model"
