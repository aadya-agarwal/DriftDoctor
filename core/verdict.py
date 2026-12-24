"""Verdict engine: bug vs genuine change, heal safety policy, and R5 record outcomes."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from core.diagnose import apply_inverse_hypothesis
from core.rules import DomainRule, aggregate_violation_rate
from core.thresholds import DEFAULT_THRESHOLDS
from core.types import (
    AttributionResult,
    Hypothesis,
    RecordOutcome,
    Verdict,
    VerdictAction,
)

AUTO_HEAL_CONFIDENCE = DEFAULT_THRESHOLDS.verdict.auto_heal_confidence
QUARANTINE_MIN_CONFIDENCE = DEFAULT_THRESHOLDS.verdict.quarantine_min_confidence


def _compute_record_outcomes(
    n_total: int,
    action: VerdictAction,
    attribution: AttributionResult,
    affected_mask: np.ndarray | None,
    *,
    down_weighted_mask: np.ndarray | None = None,
    rejected_mask: np.ndarray | None = None,
) -> dict[str, int]:
    """Summarize record counts across ALL five R5 outcomes (strict conservation, zero drops)."""
    counts = {o.value: 0 for o in RecordOutcome}
    dw_mask = (
        down_weighted_mask
        if (down_weighted_mask is not None and len(down_weighted_mask) == n_total)
        else np.zeros(n_total, dtype=bool)
    )
    rej_mask = (
        rejected_mask
        if (rejected_mask is not None and len(rejected_mask) == n_total)
        else np.zeros(n_total, dtype=bool)
    )
    special = dw_mask | rej_mask
    counts[RecordOutcome.DOWN_WEIGHTED.value] = int(dw_mask.sum())
    counts[RecordOutcome.REJECTED.value] = int((rej_mask & ~dw_mask).sum())

    if action == VerdictAction.ACCEPT:
        counts[RecordOutcome.ACCEPTED.value] = int((~special).sum())
        return counts

    if attribution.mode == "mixture" and attribution.corrupted_mask is not None:
        corr = attribution.corrupted_mask & ~special
        quar = (
            attribution.quarantine_mask
            if attribution.quarantine_mask is not None
            else np.zeros(n_total, dtype=bool)
        )
        quar = quar & ~special
        healthy = ~corr & ~quar & ~special
        counts[RecordOutcome.ACCEPTED.value] = int(healthy.sum())
        if action == VerdictAction.HEAL:
            counts[RecordOutcome.REPAIRED.value] = int(corr.sum())
            counts[RecordOutcome.HELD.value] = int(quar.sum())
        else:
            counts[RecordOutcome.HELD.value] = int((corr | quar).sum())
        return counts

    if affected_mask is not None:
        aff = affected_mask & ~special
        counts[RecordOutcome.ACCEPTED.value] = int((~aff & ~special).sum())
        if action == VerdictAction.HEAL:
            counts[RecordOutcome.REPAIRED.value] = int(aff.sum())
        else:
            counts[RecordOutcome.HELD.value] = int(aff.sum())
        return counts

    rem = int((~special).sum())
    if action == VerdictAction.HEAL:
        counts[RecordOutcome.REPAIRED.value] = rem
    else:
        counts[RecordOutcome.HELD.value] = rem
    return counts


def decide_verdict(
    new_df: pd.DataFrame,
    hypotheses: list[Hypothesis],
    attribution: AttributionResult,
    *,
    domain_rules: list[DomainRule] | None = None,
    producer_col: str | None = None,
    allowlisted: bool = False,
    never_auto_heal: bool = False,
    auto_heal_threshold: float = AUTO_HEAL_CONFIDENCE,
    quarantine_threshold: float = QUARANTINE_MIN_CONFIDENCE,
) -> Verdict:
    """Combine diagnosis, attribution, cross-column rules (R3), and policy into a Verdict."""
    if not hypotheses:
        raise ValueError("Cannot decide verdict with empty hypotheses list")

    top = hypotheses[0]
    reasons: list[str] = []
    n_total = len(new_df)

    # Identify mask of records targeted by attribution (for rule checks & outcome counts).
    affected_mask: np.ndarray | None = None
    if (
        attribution.mode == "header"
        and producer_col
        and producer_col in new_df.columns
        and attribution.attributed_producers
    ):
        affected_mask = (
            new_df[producer_col].astype(str).isin(set(attribution.attributed_producers)).to_numpy()
        )
    elif attribution.mode == "mixture" and attribution.corrupted_mask is not None:
        affected_mask = attribution.corrupted_mask

    # Evaluate R3 cross-column / range domain rules before and after candidate inverse!
    v_before = 0.0
    v_after = 0.0
    if domain_rules:
        eval_df = (
            new_df[affected_mask] if (affected_mask is not None and affected_mask.any()) else new_df
        )
        v_before = aggregate_violation_rate(eval_df, domain_rules, target_columns=top.columns)
        if top.invertible:
            healed_eval_df = apply_inverse_hypothesis(eval_df, top)
            v_after = aggregate_violation_rate(
                healed_eval_df, domain_rules, target_columns=top.columns
            )
        else:
            v_after = v_before

    if allowlisted:
        reasons.append("Event is allowlisted as a known genuine change")
        outcomes = _compute_record_outcomes(
            n_total, VerdictAction.ACCEPT, attribution, affected_mask
        )
        return Verdict(
            action=VerdictAction.ACCEPT,
            bug_likelihood=0.05,
            selected_hypothesis=top,
            attribution=attribution,
            reasons=reasons,
            record_outcome_summary=outcomes,
            rule_violation_before=v_before,
            rule_violation_after=v_after,
            allowlisted=True,
        )

    if top.family in {"no_change", "genuine_change"}:
        reasons.append(f"Top hypothesis is {top.family} (weighted_score={top.weighted_score:.2f})")
        outcomes = _compute_record_outcomes(
            n_total, VerdictAction.ACCEPT, attribution, affected_mask
        )
        return Verdict(
            action=VerdictAction.ACCEPT,
            bug_likelihood=0.10 if top.family == "no_change" else 0.20,
            selected_hypothesis=top,
            attribution=attribution,
            reasons=reasons,
            record_outcome_summary=outcomes,
            rule_violation_before=v_before,
            rule_violation_after=v_after,
        )

    # Combine evidence into bug_likelihood in [0, 1].
    sharpness = float(top.evidence.get("step_sharpness", 0.7))
    exact_fit = math.exp(-0.8 * min(max(top.residual, 0.0), 4.0))
    subset_bonus = (
        1.0
        if (
            (attribution.mode == "header" and len(attribution.healthy_producers) > 0)
            or attribution.mode == "mixture"
        )
        else 0.25
    )
    vt = DEFAULT_THRESHOLDS.verdict
    rule_evidence = max(
        0.0,
        min(
            1.0, (v_before - v_after) * 1.5 + (0.2 if v_before > vt.rule_evidence_trigger else 0.0)
        ),
    )
    if v_before > vt.rule_evidence_trigger and v_after < vt.genuine_ramp_max_rule_violation:
        reasons.append(f"Cross-column/range rules fixed ({v_before:.2f} -> {v_after:.2f})")

    bug_likelihood = float(
        max(
            0.0,
            min(
                0.999,
                0.28 * sharpness
                + 0.27 * exact_fit
                + 0.20 * subset_bonus
                + 0.15 * top.prior
                + 0.10 * rule_evidence,
            ),
        )
    )

    if subset_bonus > 0.5:
        reasons.append(
            f"Isolated to subset ({attribution.mode}: {attribution.attributed_producers})"
        )
    else:
        reasons.append("All producers shifted together (weak bug attribution signal)")

    # Genuine-change override: gradual ramp across all producers without broken domain rules.
    if (
        sharpness < vt.genuine_ramp_max_sharpness
        and subset_bonus < 0.5
        and v_before < vt.genuine_ramp_max_rule_violation
    ):
        reasons.append("Gradual trend across all producers with domain rules preserved -> accept")
        outcomes = _compute_record_outcomes(
            n_total, VerdictAction.ACCEPT, attribution, affected_mask
        )
        return Verdict(
            action=VerdictAction.ACCEPT,
            bug_likelihood=min(bug_likelihood, 0.30),
            selected_hypothesis=top,
            attribution=attribution,
            reasons=reasons,
            record_outcome_summary=outcomes,
            rule_violation_before=v_before,
            rule_violation_after=v_after,
        )

    conf = top.calibrated_confidence
    if never_auto_heal:
        reasons.append("Column policy never_auto_heal=True -> quarantine for approval")
        action = VerdictAction.QUARANTINE
    elif (
        top.invertible
        and conf >= auto_heal_threshold
        and bug_likelihood >= vt.auto_heal_min_bug_likelihood
        and top.score >= vt.auto_heal_min_score
    ):
        reasons.append(
            f"Auto-heal eligible (conf={conf:.2f} >= {auto_heal_threshold:.2f}, "
            f"bug_likelihood={bug_likelihood:.2f})"
        )
        action = VerdictAction.HEAL
    elif (
        top.invertible
        and conf >= quarantine_threshold
        and bug_likelihood >= vt.quarantine_min_bug_likelihood
    ):
        reasons.append(
            f"Quarantine & propose fix (conf={conf:.2f} in [{quarantine_threshold:.2f}, "
            f"{auto_heal_threshold:.2f}))"
        )
        action = VerdictAction.QUARANTINE
    else:
        reasons.append(
            f"Quarantine as uncertain/unknown drift (conf={conf:.2f}, "
            f"bug_likelihood={bug_likelihood:.2f})"
        )
        action = VerdictAction.QUARANTINE

    outcomes = _compute_record_outcomes(n_total, action, attribution, affected_mask)
    return Verdict(
        action=action,
        bug_likelihood=bug_likelihood,
        selected_hypothesis=top,
        attribution=attribution,
        reasons=reasons,
        record_outcome_summary=outcomes,
        rule_violation_before=v_before,
        rule_violation_after=v_after,
    )
