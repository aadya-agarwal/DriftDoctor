"""Optional incident explainer interface (R11/R13).

Disabled/stubbed by default (`LLM_PROVIDER=none`, blank `LLM_API_KEY`) so DriftDoctor
makes ZERO external network calls unless an operator explicitly configures a provider.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ExplanationResult:
    """Structured explanation returned by any IncidentExplainer implementation."""

    provider: str
    used_llm: bool
    summary: str
    likely_cause: str
    recommended_action: str


class IncidentExplainer(Protocol):
    """Protocol for pluggable deterministic or LLM-backed incident explainers."""

    def explain(
        self,
        incident: dict[str, Any],
        *,
        recurrence_count: int = 0,
    ) -> ExplanationResult: ...


class NoOpTemplateExplainer:
    """Deterministic zero-LLM template explainer (default when LLM_PROVIDER=none)."""

    provider = "none"

    def explain(
        self,
        incident: dict[str, Any],
        *,
        recurrence_count: int = 0,
    ) -> ExplanationResult:
        col = str(incident.get("column_name", "unknown"))
        prod = str(incident.get("producer_id", "__global__"))
        fam = str(incident.get("family", "unknown"))
        params = dict(incident.get("parameter") or {})
        verdict = str(incident.get("verdict", "quarantine"))
        conf = float(incident.get("confidence", 0.0))

        rec_note = (
            f" Matches {recurrence_count} prior incident(s) in memory."
            if recurrence_count > 0
            else ""
        )
        summary = (
            f"Detected `{fam}` on `{col}` (producer `{prod}`) with params={params} "
            f"and calibrated confidence {conf:.2f}.{rec_note}"
        )
        cause = f"Semantic transformation `{fam}` shifted `{col}` outside its clean baseline."
        action_map = {
            "heal": "Apply reversible inverse rule with shadow check and blast-radius cap.",
            "quarantine": "Hold affected records in quarantine for operator review.",
            "accept": "Treat as genuine change and update rolling baseline.",
        }
        return ExplanationResult(
            provider=self.provider,
            used_llm=False,
            summary=summary,
            likely_cause=cause,
            recommended_action=action_map.get(verdict, "Review incident evidence manually."),
        )


class LLMExplainerStub:
    """Stubbed LLM explainer interface — raises no network call until wired to an API key."""

    def __init__(self, *, provider: str, api_key: str) -> None:
        self.provider = provider
        self._has_key = bool(api_key.strip())
        self._fallback = NoOpTemplateExplainer()

    def explain(
        self,
        incident: dict[str, Any],
        *,
        recurrence_count: int = 0,
    ) -> ExplanationResult:
        if not self._has_key or self.provider.lower() == "none":
            return self._fallback.explain(incident, recurrence_count=recurrence_count)
        # Future hook: call configured LLM provider here. Intentionally disabled in Phase 4b.
        base = self._fallback.explain(incident, recurrence_count=recurrence_count)
        return ExplanationResult(
            provider=f"{self.provider}-stub",
            used_llm=False,
            summary=f"[LLM stub: {self.provider} configured but client disabled] {base.summary}",
            likely_cause=base.likely_cause,
            recommended_action=base.recommended_action,
        )


def build_explainer_from_env() -> IncidentExplainer:
    """Return configured IncidentExplainer (always zero-network template by default)."""
    provider = os.getenv("LLM_PROVIDER", "none").strip()
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not provider or provider.lower() == "none" or not api_key:
        return NoOpTemplateExplainer()
    return LLMExplainerStub(provider=provider, api_key=api_key)
