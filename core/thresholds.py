"""Loader for centralized DriftDoctor tuned thresholds (`core/thresholds.yaml`)."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DEFAULT_THRESHOLDS_PATH = Path(__file__).resolve().parent / "thresholds.yaml"


@dataclass(frozen=True)
class DetectThresholds:
    default_window_records: int
    default_global_delta: float
    ks_alpha: float
    ks_pvalue_fast_cutoff: float
    ks_sensitive_min_ks: float
    ks_sensitive_min_wrel: float
    ks_sensitive_min_cusum: float
    cusum_slack: float
    fallback_ks_threshold: float
    fallback_wrel_threshold: float
    fallback_cusum_threshold: float
    adf_pvalue_alpha: float
    adf_min_series_len: int


@dataclass(frozen=True)
class AttributeThresholds:
    bic_gain_strong: float
    bic_gain_moderate: float
    bimodality_coeff_threshold: float
    bray_curtis_sep_threshold: float
    ambiguity_band_low: float
    ambiguity_band_high: float
    outlier_max_over_med_ratio: float
    outlier_cutoff_med_mult: float
    outlier_cutoff_max_frac: float
    em_iterations: int
    em_min_samples: int
    gmm_max_components: int
    gmm_n_init: int
    gmm_max_iter: int
    gmm_free_n_init: int
    gmm_refit_every_windows: int


@dataclass(frozen=True)
class SegmentDiscoveryThresholds:
    min_segment_records: int
    max_unique_values: int
    isolation_score_min: float


@dataclass(frozen=True)
class DiagnoseThresholds:
    n_boot: int
    boot_sample_cap: int
    boot_skip_min_score: float
    boot_skip_max_residual: float
    step_ramp_rel_trend: float
    step_ramp_corr_min: float
    tz_duration_delta_min_s: float
    tz_gap_delta_min_s: float
    tz_context_bonus_min: float
    tz_resid_max_hours: float
    no_change_d_base_cutoff: float


@dataclass(frozen=True)
class VerdictThresholds:
    auto_heal_confidence: float
    quarantine_min_confidence: float
    auto_heal_min_bug_likelihood: float
    auto_heal_min_score: float
    quarantine_min_bug_likelihood: float
    genuine_ramp_max_sharpness: float
    genuine_ramp_max_rule_violation: float
    rule_evidence_trigger: float


@dataclass(frozen=True)
class FamilyThresholds:
    scale_pow10_max_log10_residual: float
    affine_unit_max_preset_residual: float
    linear_scale_min_rel_shift: float
    linear_scale_max_residual: float
    linear_scale_min_sharpness: float
    sign_flip_max_ref_neg_frac: float
    sign_flip_min_new_neg_frac: float
    sign_flip_max_mag_residual: float
    sentinel_min_freq_jump: float
    sentinel_zero_already_normal_frac: float
    sentinel_zero_in_range_min_jump: float
    cat_remap_min_unseen_mass: float
    cat_remap_min_lost_mass: float
    trunc_min_coarse_frac: float
    trunc_min_coarse_gain: float


@dataclass(frozen=True)
class StreamingThresholds:
    window_records: int
    window_max_seconds: int
    min_records_on_time_close: int
    warmup_windows: int
    cohort_min_records: int
    cohort_pregate_z_log: float
    cohort_pregate_z_raw: float
    cohort_decisive_min_score: float
    cohort_decisive_max_residual: float
    changepoint_z_threshold: float
    changepoint_min_tail: int
    changepoint_tail_rate_min: float
    changepoint_gap_min: float
    match_log_mad_mult: float
    match_log_abs_min: float
    match_log_inv_improvement: float
    match_zero_active_frac: float
    match_zero_full_frac: float
    match_affine_scale_mult: float
    match_affine_abs_min: float
    match_affine_inv_improvement: float
    poison_guard_cusum_min: float
    poison_guard_wrel_min: float
    illuminance_min_abs_exponent: int
    illuminance_hourly_z_min: float
    illuminance_peer_range_margin: float
    illuminance_persist_windows: int
    illuminance_sync_producers_min: int
    max_lookback_windows: int
    max_lookback_delay_seconds: int


@dataclass(frozen=True)
class DriftDoctorThresholds:
    detect: DetectThresholds
    attribute: AttributeThresholds
    segment_discovery: SegmentDiscoveryThresholds
    diagnose: DiagnoseThresholds
    verdict: VerdictThresholds
    families: FamilyThresholds
    streaming: StreamingThresholds


def _build_section(cls: type[Any], data: dict[str, Any]) -> Any:
    return cls(**{k: data[k] for k in cls.__dataclass_fields__})


@lru_cache(maxsize=4)
def load_thresholds(path: Path | None = None) -> DriftDoctorThresholds:
    """Load centralized thresholds YAML into typed frozen dataclasses."""
    cfg_path = path if path is not None else DEFAULT_THRESHOLDS_PATH
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected mapping in thresholds config: {cfg_path}")
    return DriftDoctorThresholds(
        detect=_build_section(DetectThresholds, raw["detect"]),
        attribute=_build_section(AttributeThresholds, raw["attribute"]),
        segment_discovery=_build_section(SegmentDiscoveryThresholds, raw["segment_discovery"]),
        diagnose=_build_section(DiagnoseThresholds, raw["diagnose"]),
        verdict=_build_section(VerdictThresholds, raw["verdict"]),
        families=_build_section(FamilyThresholds, raw["families"]),
        streaming=_build_section(StreamingThresholds, raw["streaming"]),
    )


DEFAULT_THRESHOLDS = load_thresholds()
