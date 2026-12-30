"""Opt-in cost-saving model routing.

``/route auto`` sends *lightweight* steps (search, summarisation, read-only
inspection, boilerplate) to a cheap/local model (e.g. Ollama or Haiku) and keeps
complex edits/refactors on the primary model. The classifier is a deliberately
conservative keyword heuristic: anything ambiguous goes to the primary model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping

LIGHT = "light"
HEAVY = "heavy"

# Verbs that imply modifying code or non-trivial reasoning -> always primary.
_HEAVY_RE = re.compile(
    r"\b(refactor|rewrite|re-?implement|implement|migrate|redesign|optimi[sz]e|"
    r"fix|debug|patch|edit|modify|change|update|replace|delete|remove|rename|"
    r"add (a |an |the )?(feature|test|endpoint|function|class|method|support)|"
    r"create|build|write (a |an |the )?(function|class|module|test|script|program)|"
    r"architect|design|resolve|merge|port)\b",
    re.IGNORECASE,
)
# Read-only / low-stakes work -> cheap tier.
_LIGHT_RE = re.compile(
    r"\b(search|find|grep|locate|where is|list|show|print|cat|read|open|"
    r"summari[sz]e|summary|tl;?dr|explain|describe|what (is|does|are)|"
    r"how (does|do)|which|inspect|look at|"
    r"boilerplate|docstring|commit message|changelog|license header|"
    r"scaffold|stub|template)\b",
    re.IGNORECASE,
)

_MAX_LIGHT_CHARS = 600


def classify_step(text: str) -> str:
    """Return ``"light"`` or ``"heavy"`` for a user request."""
    t = (text or "").strip()
    if not t:
        return HEAVY
    if len(t) > _MAX_LIGHT_CHARS or t.count("```") >= 2:
        return HEAVY
    if _HEAVY_RE.search(t):
        return HEAVY
    if _LIGHT_RE.search(t):
        return LIGHT
    return HEAVY


def find_cheap_model(models: list[dict[str, Any]], configured: str = "") -> dict[str, Any] | None:
    """Resolve the cheap-tier model entry.

    Uses *configured* (matched against ``name`` or ``label``) if set; otherwise
    falls back to the first local Ollama model. Returns ``None`` if nothing fits.
    """
    if configured:
        for m in models:
            if configured in (m.get("name"), m.get("label")):
                return m
        return None
    for m in models:
        if m.get("mode") == "ollama":
            return m
    return None


@dataclass
class RouteStats:
    """Session counters for routing, used by ``/cost``."""

    total_calls: int = 0
    routed_calls: int = 0
    routed_input_tokens: int = 0
    routed_output_tokens: int = 0
    saved_usd: float = 0.0
    unpriced_primary_calls: int = 0

    def record_primary(self) -> None:
        self.total_calls += 1

    def record_routed(
        self,
        in_tok: int,
        out_tok: int,
        primary_pricing: tuple[float, float] | None,
        cheap_pricing: tuple[float, float] | None,
    ) -> float:
        """Record one call served by the cheap tier; returns estimated savings."""
        self.total_calls += 1
        self.routed_calls += 1
        self.routed_input_tokens += in_tok
        self.routed_output_tokens += out_tok
        if primary_pricing is None:
            self.unpriced_primary_calls += 1
            return 0.0
        would_cost = (in_tok * primary_pricing[0] + out_tok * primary_pricing[1]) / 1_000_000
        cheap_cost = 0.0
        if cheap_pricing is not None:
            cheap_cost = (in_tok * cheap_pricing[0] + out_tok * cheap_pricing[1]) / 1_000_000
        saved = max(0.0, would_cost - cheap_cost)
        self.saved_usd += saved
        return saved

    def summary_lines(self) -> list[str]:
        pct = (100 * self.routed_calls / self.total_calls) if self.total_calls else 0
        lines = [
            f"  Routed to cheap tier: {self.routed_calls} of {self.total_calls} calls ({pct:.0f}%)",
            f"  Estimated savings:    ~${self.saved_usd:.4f} USD vs. all-primary",
        ]
        if self.unpriced_primary_calls:
            lines.append(
                f"  (no pricing data for the primary model on {self.unpriced_primary_calls} routed call(s); savings counted as $0)"
            )
        return lines


def pricing_for(model: Mapping[str, Any], table: Mapping[str, tuple[float, float]]) -> tuple[float, float] | None:
    """Look up ($/1M in, $/1M out) for a model entry. Local Ollama is free."""
    if model.get("mode") == "ollama":
        host = str(model.get("ollama_url", ""))
        if "localhost" in host or "127.0.0.1" in host or "[::1]" in host:
            return (0.0, 0.0)
    key = model.get("claude_model") or model.get("name", "")
    return table.get(key)
