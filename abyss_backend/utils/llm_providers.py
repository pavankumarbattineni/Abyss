"""Provider integration registry for user-supplied ("bring your own") LLM credentials.

PROVIDERS holds only the code-level integration for each provider — how to
build a LangChain chat model for it, and how to validate a raw API key
before it is ever encrypted or stored. It intentionally does NOT list models
— the catalog of selectable models per provider is data, not code, and lives
in the `providers` / `provider_models` DB tables so new models can be added
with a plain INSERT instead of a deploy. Adding a new *provider* (as opposed
to a new model for an existing provider) still requires a code change here —
a build()/validate() pair and the underlying SDK are integration logic that
can't be expressed as a database row.
"""
import re
from dataclasses import dataclass
from typing import Callable

from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI

from config import config
from constants import GEMINI_MIN_THINKING_LEVEL, GEMINI_THINKING_BUDGET, MODEL_REQUEST_TIMEOUT_SECONDS
from utils.pricing import input_price
from utils.reasoning_effort import model_effort_levels
from langchain_openai import ChatOpenAI


@dataclass(frozen=True)
class ProviderSpec:
    display_name: str
    # build(model, api_key, native_reasoning, effort): native_reasoning=True configures
    # the provider's own reasoning/thinking output so it arrives as `reasoning`
    # content blocks; effort is the model's own level for the user's effort
    # (utils/reasoning_effort.py), or None for the model's/platform's default.
    build: Callable[..., BaseChatModel]
    validate: Callable[[str], None]
    # The provider's small, cheap model for background work (conversation
    # summaries, visual repair), run on the user's own key: see background_model().
    background_model: str


def _validate_openai_key(api_key: str) -> None:
    from openai import AuthenticationError, OpenAI

    try:
        OpenAI(api_key=api_key).models.list()
    except AuthenticationError:
        raise ValueError("Invalid OpenAI API key.")
    except Exception as exc:
        raise ValueError(f"Could not validate OpenAI API key: {exc}")


def _validate_anthropic_key(api_key: str) -> None:
    from anthropic import Anthropic, AuthenticationError

    try:
        Anthropic(api_key=api_key).models.list()
    except AuthenticationError:
        raise ValueError("Invalid Anthropic API key.")
    except Exception as exc:
        raise ValueError(f"Could not validate Anthropic API key: {exc}")


def _gemini_route() -> dict:
    """Where Gemini calls go: Google directly, or through the gateway in
    ABYSS_CONFIG.LLM.gemini_gateway ({"base_url": ..., "token": ...}).

    Google refuses Gemini to callers it places in an unsupported location, by
    their IP. A gateway (Cloudflare AI Gateway) sends the same requests from
    its own network; the user's or the platform's Gemini key still goes with
    them. The token, when set, is the gateway's own (Authenticated Gateway)."""
    gateway = (config.get("LLM") or {}).get("gemini_gateway") or {}
    base_url = (gateway.get("base_url") or "").strip().rstrip("/")
    if not base_url:
        return {}
    token = (gateway.get("token") or "").strip()
    route: dict = {"base_url": base_url}
    if token:
        route["headers"] = {"cf-aig-authorization": f"Bearer {token}"}
    return route


def _validate_google_key(api_key: str) -> None:
    from google import genai
    from google.genai.errors import ClientError
    from google.genai.types import HttpOptions

    try:
        route = _gemini_route()
        client = genai.Client(api_key=api_key, http_options=HttpOptions(**route) if route else None)
        client.models.list()
    except ClientError as exc:
        if exc.code in (401, 403):
            raise ValueError("Invalid Google Gemini API key.")
        raise ValueError(f"Could not validate Google Gemini API key: {exc}")
    except Exception as exc:
        raise ValueError(f"Could not validate Google Gemini API key: {exc}")


# Anthropic requires max_tokens > the thinking budget. Without a max_tokens,
# ChatAnthropic uses the model's own output limit (its profile); this floor is
# only for a model it has no profile for.
_ANTHROPIC_THINKING_BUDGET = 4000
_ANTHROPIC_MIN_MAX_TOKENS = 16000


def _build_openai(model: str, api_key: str, native_reasoning: bool, effort: str | None = None) -> BaseChatModel:
    # Always the Responses API: GPT-6 models can't call tools through Chat
    # Completions ("Tool calling requires the Responses API"), and Abyss's
    # agents need tools. Every GPT-5.x model supports it too, and it is the
    # only way to get reasoning summaries.
    # "detailed", not "auto": with "auto" some models (GPT-6 Sol) reasoned but
    # returned no summary, and the summary is all the chat can show of it.
    settings: dict = {}
    if native_reasoning or effort:
        settings["effort"] = effort or "medium"
    if native_reasoning:
        settings["summary"] = "detailed"
    reasoning = {"reasoning": settings} if settings else {}
    return ChatOpenAI(
        model=model, api_key=api_key, use_responses_api=True, timeout=MODEL_REQUEST_TIMEOUT_SECONDS, **reasoning,
    )


def _build_anthropic(model: str, api_key: str, native_reasoning: bool, effort: str | None = None) -> BaseChatModel:
    # Room for long answers: the model's full output limit, not a small default.
    max_tokens = max(ChatAnthropic(model=model, api_key=api_key).max_tokens or 0, _ANTHROPIC_MIN_MAX_TOKENS)
    base = dict(model=model, api_key=api_key, max_tokens=max_tokens, default_request_timeout=MODEL_REQUEST_TIMEOUT_SECONDS)
    if not native_reasoning:
        return ChatAnthropic(**base)
    if model_effort_levels("anthropic", model):
        # Current Claude models: adaptive thinking (Claude decides how much to
        # think, within the effort), depth set by effort. "summarized": the
        # thinking text is otherwise omitted (empty) on most of these models.
        # A thinking budget (below) is rejected with a 400 on them.
        return ChatAnthropic(
            **base,
            thinking={"type": "adaptive", "display": "summarized"},
            output_config={"effort": effort or "medium"},
        )
    # Claude Haiku 4.5: no effort control; thinking takes a token budget.
    return ChatAnthropic(**base, thinking={"type": "enabled", "budget_tokens": _ANTHROPIC_THINKING_BUDGET})


def _gemini_thinking(llm: ChatGoogleGenerativeAI) -> dict:
    """Thinking settings that make this Gemini model return its thoughts, from
    the model's own profile (no model names here):
    - levels in its profile (Gemini 3+): its default level, at least
      GEMINI_MIN_THINKING_LEVEL;
    - a profile without levels (Gemini 2.5): a token budget;
    - no profile at all: a model newer than the installed library (e.g.
      Gemini 3.8, Gemini 4), which takes thinking levels like every current
      Gemini model -- never the budget, with which they return no thoughts."""
    profile = llm.profile or {}
    levels = list(profile.get("reasoning_effort_levels") or [])
    if not profile:
        return {"include_thoughts": True, "thinking_level": GEMINI_MIN_THINKING_LEVEL}
    if not levels:
        return {"include_thoughts": True, "thinking_budget": GEMINI_THINKING_BUDGET}
    default = profile.get("reasoning_effort_default")
    floor = GEMINI_MIN_THINKING_LEVEL if GEMINI_MIN_THINKING_LEVEL in levels else levels[-1]
    level = max((lvl for lvl in (default, floor) if lvl in levels), key=levels.index)
    return {"include_thoughts": True, "thinking_level": level}


def _build_google(model: str, api_key: str, native_reasoning: bool, effort: str | None = None) -> BaseChatModel:
    route = _gemini_route()
    base = dict(model=model, google_api_key=api_key, timeout=MODEL_REQUEST_TIMEOUT_SECONDS)
    if route:
        base.update(base_url=route["base_url"], additional_headers=route.get("headers"))
    plain = ChatGoogleGenerativeAI(**base)
    if native_reasoning:
        # The user's effort as the thinking level; without one (the platform's
        # own models) the level fixed by the model's profile.
        thinking = {"include_thoughts": True, "thinking_level": effort} if effort else _gemini_thinking(plain)
    elif effort:
        thinking = {"thinking_level": effort}  # thinks at that level; thoughts not returned
    else:
        return plain
    return ChatGoogleGenerativeAI(**base, **thinking)


PROVIDERS: dict[str, ProviderSpec] = {
    "openai": ProviderSpec(
        display_name="OpenAI",
        build=_build_openai,
        validate=_validate_openai_key,
        background_model="gpt-6-luna",
    ),
    "anthropic": ProviderSpec(
        display_name="Anthropic",
        build=_build_anthropic,
        validate=_validate_anthropic_key,
        background_model="claude-haiku-5-5",
    ),
    "google": ProviderSpec(
        display_name="Google Gemini",
        build=_build_google,
        validate=_validate_google_key,
        background_model="gemini-3.5-flash-lite",
    ),
}


def background_model(provider: str, model: str) -> str:
    """The model for background work next to `model`: the provider's small
    model when it costs less per input token, else `model` itself (already the
    cheaper one, or a price we can't compare)."""
    small = PROVIDERS[provider].background_model
    small_price, price = input_price(provider, small), input_price(provider, model)
    return small if small_price is not None and price is not None and small_price < price else model


def get_provider_spec(provider: str) -> ProviderSpec:
    """Look up a provider's spec, raising a clear error for unknown providers."""
    spec = PROVIDERS.get(provider)
    if not spec:
        raise ValueError(
            f"Unknown provider '{provider}'. Supported providers: {', '.join(PROVIDERS)}"
        )
    return spec


class ModelStalled(Exception):
    """A model call that produced nothing for MODEL_SILENCE_SECONDS
    (abyss_agents/middleware.py RestartFailedReply gives up on it)."""


class ModelRefused(Exception):
    """The model stopped its reply for safety reasons (Claude's "refusal", a
    content filter, Gemini's SAFETY): never retried or continued
    (abyss_agents/middleware.py StopOnRefusal)."""


# A 429 that is a used-up quota or billing limit, not a per-minute rate limit:
# waiting won't help (OpenAI "insufficient_quota"; Gemini's per-day quotas).
_QUOTA_TEXT = re.compile(r"insufficient_quota|per ?day|billing|credit balance", re.IGNORECASE)


def _rate_or_quota(name: str, exc: BaseException) -> tuple[str, str]:
    if _QUOTA_TEXT.search(f"{getattr(exc, 'code', '')} {exc}"):
        return "quota_exceeded", f"Your {name} quota or credit is used up. Check your plan and billing."
    return "rate_limited", f"{name} is rate limiting requests right now. Wait a moment and try again."


def _classify_one(exc: BaseException) -> tuple[str, str] | tuple[None, None]:
    """Classify a single exception (no cause chain); see classify_llm_error."""
    if isinstance(exc, ModelStalled):
        return "provider_timeout", "The model stopped responding. Please try again in a minute, or pick another model."
    if isinstance(exc, ModelRefused):
        return "model_refused", "The model declined to continue this request."
    import anthropic
    import httpx
    import openai
    from google.genai.errors import ClientError, ServerError

    for sdk, name in ((openai, "OpenAI"), (anthropic, "Anthropic")):
        if isinstance(exc, sdk.AuthenticationError):
            return "invalid_api_key", f"Your {name} API key was rejected. Check it in Settings."
        if isinstance(exc, sdk.PermissionDeniedError):
            return "permission_denied", f"Your {name} API key doesn't have access to this model."
        if isinstance(exc, sdk.RateLimitError):
            return _rate_or_quota(name, exc)
        if isinstance(exc, sdk.NotFoundError):
            return "model_not_found", f"{name} doesn't recognise this agent's model. Pick another model for the agent."
        if isinstance(exc, sdk.APITimeoutError):
            return "provider_timeout", f"{name} took too long to respond. Please try again."
        if isinstance(exc, sdk.APIConnectionError):
            return "provider_unreachable", f"Abyss couldn't reach {name}. Please try again shortly."
        if isinstance(exc, sdk.InternalServerError):
            return "provider_unavailable", f"{name} is temporarily unavailable. Please try again shortly."
    if isinstance(exc, anthropic.OverloadedError):
        return "provider_unavailable", "Anthropic is overloaded right now. Please try again shortly."
    if isinstance(exc, anthropic.RequestTooLargeError):
        return "request_too_large", "This conversation is too long for the model. Start a new thread to continue."
    if isinstance(exc, anthropic.BadRequestError) and _QUOTA_TEXT.search(str(exc)):
        return _rate_or_quota("Anthropic", exc)  # "Your credit balance is too low"

    if isinstance(exc, ClientError):
        if exc.code in (401, 403):
            return "invalid_api_key", "Your Google Gemini API key was rejected or lacks access to this model."
        if exc.code == 429:
            return _rate_or_quota("Google Gemini", exc)
        if exc.code == 404:
            return "model_not_found", "Google Gemini doesn't recognise this agent's model. Pick another model for the agent."
    if isinstance(exc, ServerError):
        if exc.code == 503:
            return "provider_unavailable", "Google Gemini is busy right now (high demand). Please try again in a minute, or pick another model."
        return "provider_unavailable", "Google Gemini is temporarily unavailable. Please try again shortly."

    if isinstance(exc, (httpx.TimeoutException,)):
        return "provider_timeout", "The model provider took too long to respond. Please try again."
    if isinstance(exc, (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, ConnectionError)):
        return "provider_unreachable", "Abyss couldn't reach the model provider. Please try again shortly."
    return None, None


# Provider outages as they read when an SDK error has been wrapped or re-raised
# as text (e.g. by a LangChain integration): "503 UNAVAILABLE", "overloaded"...
_UNAVAILABLE_TEXT = re.compile(
    r"\b(503|529)\b|\bUNAVAILABLE\b|overloaded|high demand|service unavailable|try again later",
    re.IGNORECASE,
)


def classify_llm_error(exc: BaseException) -> tuple[str, str] | tuple[None, None]:
    """Map a raised provider-SDK exception to a stable error_code + clean message.

    Chat-time errors (a call mid-conversation) are distinct from save-time key
    validation: the SDK exceptions here are the same shape, but at chat time we
    have no ValueError-catching caller to phrase a message -- this is what
    chat_service surfaces directly to the user instead of a raw exception dump.

    Follows the cause chain (integrations often wrap the SDK error), then falls
    back to recognising an outage from the error text. Returns (None, None) for
    anything unrecognized so the caller can fall back to its own handling.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen and len(seen) < 6:
        seen.add(id(current))
        code, message = _classify_one(current)
        if code:
            return code, message
        current = current.__cause__ or current.__context__
    if _UNAVAILABLE_TEXT.search(str(exc)):
        return "provider_unavailable", "The model provider is temporarily unavailable. Please try again shortly."
    return None, None
