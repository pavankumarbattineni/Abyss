"""Token usage of a run: what each model call used, and what it cost.

LangChain's ``usage_metadata`` gives every provider's counts in one shape:
``input_tokens`` includes the cache reads and writes, ``output_tokens``
includes the reasoning ("thinking") tokens. A run's calls are kept per part
(the main agent, its specialists, background calls such as the title, a
summary or a visual repair) and per model, so each is priced at its own
model's rates and an answer can show where its cost went.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, fields

from utils.pricing import compute_cost_usd

logger = logging.getLogger(__name__)

PART_MAIN = "main"
PART_SPECIALISTS = "specialists"
PART_BACKGROUND = "background"
PARTS = (PART_MAIN, PART_SPECIALISTS, PART_BACKGROUND)

# LangChain's ls_provider names -> Abyss's provider names (utils/model_prices.json).
_PROVIDERS = {"google_genai": "google", "google_vertexai": "google"}


def abyss_provider(name: str | None) -> str | None:
    """A LangChain provider name (ls_provider) as Abyss names it."""
    return _PROVIDERS.get(name or "", name)


def cache_usage(usage: dict) -> tuple[int, int]:
    """(tokens read from cache, tokens written to it) in a LangChain usage_metadata.

    Both are part of its input_tokens. Writes come as `cache_creation`, or split
    by cache length (LangChain then zeroes `cache_creation`)."""
    details = usage.get("input_token_details") or {}
    read = details.get("cache_read") or 0
    written = sum(
        details.get(key) or 0
        for key in ("cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens")
    )
    return read, written


@dataclass
class TokenCount:
    """Tokens of one or more model calls. Cache reads/writes are part of
    input_tokens; reasoning tokens are part of output_tokens."""

    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0

    @classmethod
    def from_usage(cls, usage: dict) -> TokenCount:
        read, written = cache_usage(usage)
        return cls(
            input_tokens=usage.get("input_tokens") or 0,
            cache_read_tokens=read,
            cache_write_tokens=written,
            output_tokens=usage.get("output_tokens") or 0,
            reasoning_tokens=(usage.get("output_token_details") or {}).get("reasoning") or 0,
        )

    def __add__(self, other: TokenCount) -> TokenCount:
        return TokenCount(*(getattr(self, f.name) + getattr(other, f.name) for f in fields(self)))

    def __bool__(self) -> bool:
        return bool(self.input_tokens or self.output_tokens)

    def cost_usd(self, provider: str | None, model: str | None) -> float | None:
        """Priced at `model`'s rates; None when its price isn't known."""
        cost = compute_cost_usd(
            provider, model, self.input_tokens, self.cache_read_tokens, self.output_tokens, self.cache_write_tokens,
        )
        if cost is None and provider and model and self:
            logger.warning("No price listed for %s/%s; cost left empty", provider, model)
        return cost


def _add(costs: list[float | None]) -> float | None:
    """Sum of the known costs; None only when none is known."""
    known = [cost for cost in costs if cost is not None]
    return round(sum(known), 6) if known else None


class UsageLedger:
    """A run's tokens per (part, provider, model).

    A call whose model isn't named (an older run's totals, a call without
    LangChain's model metadata) is priced at the run's own model, set with
    ``run_model`` once the model is resolved.
    """

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str | None, str | None], TokenCount] = {}
        # Per entry: (model calls, the largest one call's input tokens) -- known
        # for calls added one by one; a run's saved totals alone don't tell.
        self._calls: dict[tuple[str, str | None, str | None], tuple[int, int]] = {}
        self.run_model: tuple[str | None, str | None] = (None, None)

    def add(
        self, part: str, provider: str | None, model: str | None, usage: dict | TokenCount,
        *, calls: int | None = None, largest_input: int | None = None,
    ) -> None:
        """Adds one model call's usage (a usage dict), or a TokenCount -- of
        `calls` calls whose largest input was `largest_input`, when known."""
        count = usage if isinstance(usage, TokenCount) else TokenCount.from_usage(usage)
        if not count:
            return
        key = (part, abyss_provider(provider), model)
        self._entries[key] = self._entries.get(key, TokenCount()) + count
        if not isinstance(usage, TokenCount):
            calls, largest_input = 1, count.input_tokens
        if calls:
            seen, largest = self._calls.get(key, (0, 0))
            self._calls[key] = (seen + calls, max(largest, largest_input or 0))

    def calls(self, part: str | None = None) -> tuple[int, int]:
        """(model calls, the largest one call's input tokens) of a part, or of the run."""
        known = [v for (p, _, _), v in self._calls.items() if part is None or p == part]
        return sum(c for c, _ in known), max((largest for _, largest in known), default=0)

    def _priced(self, provider: str | None, model: str | None) -> tuple[str | None, str | None]:
        return (provider, model) if model else self.run_model

    def total(self, part: str | None = None) -> TokenCount:
        return sum(
            (count for (p, _, _), count in self._entries.items() if part is None or p == part), TokenCount(),
        )

    def cost_usd(self, part: str | None = None) -> float | None:
        return _add([
            count.cost_usd(*self._priced(provider, model))
            for (p, provider, model), count in self._entries.items()
            if part is None or p == part
        ])

    def parts(self) -> dict[str, dict]:
        """Each part's tokens and cost (parts with no calls left out), with its
        model calls and largest call's input where known."""
        out = {}
        for part in PARTS:
            if not self.total(part):
                continue
            calls, largest = self.calls(part)
            out[part] = {
                **asdict(self.total(part)), "cost_usd": self.cost_usd(part),
                **({"calls": calls, "largest_call_input_tokens": largest} if calls else {}),
            }
        return out

    # Saved on the run (StreamRecord.usage_breakdown), so a run paused for a
    # tool approval continues its own ledger when it resumes.
    def to_json(self) -> list[dict]:
        out = []
        for key, count in self._entries.items():
            part, provider, model = key
            entry = {"part": part, "provider": provider, "model": model, **asdict(count)}
            if key in self._calls:
                entry["calls"], entry["largest_call_input_tokens"] = self._calls[key]
            out.append(entry)
        return out

    @classmethod
    def from_json(cls, data: list[dict] | None) -> UsageLedger:
        ledger = cls()
        names = {f.name for f in fields(TokenCount)}
        for entry in data or []:
            count = TokenCount(**{k: int(v or 0) for k, v in entry.items() if k in names})
            ledger.add(
                entry.get("part") or PART_MAIN, entry.get("provider"), entry.get("model"), count,
                calls=int(entry.get("calls") or 0), largest_input=int(entry.get("largest_call_input_tokens") or 0),
            )
        return ledger


def run_parts(
    breakdown: list[dict] | None,
    totals: TokenCount,
    run_model: tuple[str | None, str | None],
    cost_usd: float | None,
) -> dict[str, dict]:
    """A saved run's tokens and cost per part. A run from before the per-part
    breakdown (no `breakdown`) counts as the main agent's, at its saved cost."""
    if breakdown is None:
        return {PART_MAIN: {**asdict(totals), "cost_usd": cost_usd}} if totals else {}
    ledger = UsageLedger.from_json(breakdown)
    ledger.run_model = run_model
    return ledger.parts()
