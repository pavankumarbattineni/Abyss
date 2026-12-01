"""Reasoning effort: the user's Low / Medium / High, applied per model.

The user picks one of three efforts (users.reasoning_effort) for all their
agents and chats:
- low:    the lowest level the selected model supports (never "none") --
          "minimal" on Gemini 3 Flash models, "low" elsewhere;
- medium: the default;
- high:   the provider's "high" (not "xhigh"/"max": those can think for
          minutes, past Abyss's model-silence watchdog).

A model's levels come from its LangChain profile (data, not code), and from
KNOWN_EFFORT_LEVELS for models LangChain has no profile for yet. A model with
neither has no effort control: it runs at its own default ("Effort: fixed").
The platform's own models (Default, Default - 1, Default - 2) ignore the
user's effort -- their level is fixed (utils/llm_providers._gemini_thinking).
"""

from functools import lru_cache

EFFORTS = ("low", "medium", "high")
DEFAULT_EFFORT = "medium"
# Specialists follow the user's effort up to this level: their work is
# searching and gathering, and the main agent does the final reasoning at the
# user's own level (Low -> Low, Medium -> Medium, High -> Medium).
SPECIALIST_MAX_EFFORT = "medium"

# Providers whose effort is wired up (Anthropic: every model tested 2026-11-30
# with adaptive thinking + effort -- see utils/llm_providers._build_anthropic).
_EFFORT_PROVIDERS = {"openai", "google", "anthropic"}

# Models without a LangChain profile yet, from the providers' model docs.
# GPT-6 (checked 2026-11-28): every model accepts low / medium / high (the
# GPT-6.2 models only document that they reject "none"). Claude Haiku 5.5:
# adaptive thinking with effort low..max (tested 2026-11-30); Claude Haiku 4.5
# has no effort (a thinking-token budget instead), so it stays fixed.
KNOWN_EFFORT_LEVELS: dict[str, list[str]] = {
    "claude-haiku-5-5": ["low", "medium", "high", "xhigh", "max"],
    "gpt-6.2-astra": ["low", "medium", "high"],
    "gpt-6.2-sol": ["low", "medium", "high"],
    "gpt-6-astra": ["low", "medium", "high", "xhigh", "max"],
    "gpt-6.1-sol": ["low", "medium", "high", "xhigh", "max"],
    "gpt-6.1-terra": ["none", "low", "medium", "high", "xhigh", "max"],
    "gpt-6-sol": ["none", "low", "medium", "high"],
    "gpt-6-luna": ["none", "low", "medium", "high", "xhigh", "max"],
}


def _profile(provider: str, model: str) -> dict:
    """The model's LangChain profile (no request is made: the key is a placeholder)."""
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=model, api_key="profile-only").profile or {}
    if provider == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(model=model, google_api_key="profile-only").profile or {}
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(model=model, api_key="profile-only").profile or {}
    return {}


@lru_cache(maxsize=256)
def model_effort_levels(provider: str, model: str) -> tuple[str, ...]:
    """The levels the model accepts, lowest first; empty if it has no effort control."""
    if provider not in _EFFORT_PROVIDERS:
        return ()
    levels = KNOWN_EFFORT_LEVELS.get(model) or _profile(provider, model).get("reasoning_effort_levels") or []
    return tuple(levels)


def supports_effort(provider: str, model: str) -> bool:
    return to_provider_effort(provider, model, DEFAULT_EFFORT) is not None


def specialist_effort(effort: str) -> str:
    """The user's effort, capped at SPECIALIST_MAX_EFFORT, for specialists."""
    effort = effort if effort in EFFORTS else DEFAULT_EFFORT
    return min(effort, SPECIALIST_MAX_EFFORT, key=EFFORTS.index)


def to_provider_effort(provider: str, model: str, effort: str | None) -> str | None:
    """The model's own level for the user's effort, or None (no effort control:
    the model runs at its default)."""
    levels = [level for level in model_effort_levels(provider, model) if level != "none"]
    if not levels or "medium" not in levels or "high" not in levels:
        return None
    effort = effort if effort in EFFORTS else DEFAULT_EFFORT
    return levels[0] if effort == "low" else effort
