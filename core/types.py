"""Core DriftDoctor dataclasses and enums (pure Python, no Kafka/Flink/bench imports)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import numpy as np


class RecordOutcome(StrEnum):
    """Five record-level outcomes required by R5 (never silently delete records)."""

    ACCEPTED = "accepted"
    REPAIRED = "repaired"
    HELD = "held"
    DOWN_WEIGHTED = "down_weighted"
    REJECTED = "rejected"


class VerdictAction(StrEnum):
    """High-level verdict for a drift incident."""

    HEAL = "heal"
    QUARANTINE = "quarantine"
    ACCEPT = "accept"


@dataclass
class Profile:
    """Rolling reference profile for a (column, producer) slice."""

    column: str
    producer: str
    n_records: int
    mean: float
    std: float
    median: float
    mad: float
    min_val: float
    max_val: float
    null_rate: float
    zero_rate: float
    decimal_places_hist: dict[int, float]
    cross_column_ratios: dict[str, float] = field(default_factory=dict)
    kll_values: Any | None = None
    kll_log10_abs: Any | None = None
    # Raw bounded reservoir kept for exact KS/Wasserstein/bootstrap calculations offline.
    sample_values: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.float64))
    sample_log10_abs: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.float64))
    # Cached sorted arrays & robust scale for fast hot-path detection (Phase 4a).
    sample_sorted: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.float64))
    log10_abs_sorted: np.ndarray = field(default_factory=lambda: np.array([], dtype=np.float64))
    ref_scale: float = 1.0
    log10_median: float = 0.0
    log10_mad: float = 0.1
    # Robust daily-pattern phase (circular mean hour-of-day in [0, 24)) for timestamp columns.
    daily_phase_hour: float | None = None
    # Per-hour-of-day log10(|x|) baseline medians (for diurnal signals such as illuminance).
    hourly_log10_medians: dict[int, float] = field(default_factory=dict)
    # Reference cross-column duration medians (e.g. dropoff_ts - pickup_ts).
    paired_duration_medians: dict[str, float] = field(default_factory=dict)
    # Reference event_ts - produced_at median gap (seconds), when available.
    event_produce_gap_median: float | None = None
    # Excluded incident window indices (R2: prevent poisoned history from corrupting baselines).
    excluded_windows: list[tuple[int, int]] = field(default_factory=list)


@dataclass(frozen=True)
class ThresholdSpec:
    """FPR-bounded detection threshold derived from history (R1)."""

    metric: str
    mean: float
    std: float
    threshold: float
    bound_type: str  # "cantelli" or "chebyshev"
    transform: str  # "none", "diff", "log", or "dropped"
    adf_pvalue: float | None
    alpha_budget: float


@dataclass(frozen=True)
class DetectionResult:
    """Window-level drift detection output."""

    column: str
    producer: str | None
    window_index: int
    n_records: int
    drifted: bool
    ks_stat: float
    ks_pvalue: float
    wasserstein_rel: float
    cusum_stat: float
    triggered_metrics: list[str]
    thresholds: dict[str, ThresholdSpec] = field(default_factory=dict)


@dataclass(frozen=True)
class Hypothesis:
    """Candidate explanation (transformation family + parameters) for a drift incident."""

    family: str
    columns: list[str]
    params: dict[str, Any]
    score: float  # Normalized distance reduction in (-inf, 1]
    prior: float  # R8 semantic-type prior in [0, 1]
    weighted_score: float  # Score combined with prior
    residual: float
    raw_confidence: float
    calibrated_confidence: float
    invertible: bool
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MixedUnitCheck:
    """Fast pre-check result for whether a column is a mixture of units (R7)."""

    is_mixed: bool
    bimodality_coeff: float
    bray_curtis_sep: float
    optimal_components: int
    bic_scores: dict[int, float]


@dataclass(frozen=True)
class AttributionResult:
    """Producer attribution and optional headerless mixture posteriors."""

    mode: str  # "header", "mixture", "single_global", or "unattributed"
    attributed_producers: list[str]
    healthy_producers: list[str]
    mixed_check: MixedUnitCheck | None = None
    record_posteriors: np.ndarray | None = None  # P(corrupted | x_i) for headerless mode
    quarantine_mask: np.ndarray | None = None  # Ambiguous band [0.2, 0.8]
    corrupted_mask: np.ndarray | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Verdict:
    """Final decision combining diagnosis, attribution, rules (R3), and priors (R8)."""

    action: VerdictAction
    bug_likelihood: float
    selected_hypothesis: Hypothesis
    attribution: AttributionResult
    reasons: list[str]
    record_outcome_summary: dict[str, int] = field(default_factory=dict)
    rule_violation_before: float = 0.0
    rule_violation_after: float = 0.0
    allowlisted: bool = False


@dataclass(frozen=True)
class HealRule:
    """Versioned, reversible healing rule metadata (used across Phases 2–4)."""

    rule_id: str
    version: int
    column_names: list[str]
    producer_ids: list[str]
    family: str
    params: dict[str, Any]
    confidence: float
    status: str = "proposed"
    max_records_cap: int = 100_000
    ttl_hours: int = 24
