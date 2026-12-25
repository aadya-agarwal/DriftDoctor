"""Hypothesis scoring, R8 semantic prior weighting, bootstrap confidence, and calibration."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression

from core.detect import relative_wasserstein
from core.families import ALL_FAMILIES, FAMILY_BY_NAME, MVP_FAMILIES
from core.families.lat_lon_swap import LatLonSwapFamily
from core.families.timezone_offset import TimezoneOffsetFamily
from core.profile import circular_mean_hour
from core.semantic_types import SemanticType, get_family_prior, infer_semantic_type
from core.thresholds import DEFAULT_THRESHOLDS
from core.types import Hypothesis, Profile


def _distance_reduction_score(
    ref: np.ndarray,
    new: np.ndarray,
    restored: np.ndarray,
    *,
    ref_scale: float | None = None,
    ref_sorted: np.ndarray | None = None,
    d_before: float | None = None,
) -> float:
    """score(T, θ) = [D(ref, new) - D(ref, T⁻¹(new))] / D(ref, new)."""
    db = (
        d_before
        if d_before is not None
        else relative_wasserstein(ref, new, ref_scale=ref_scale, ref_sorted=ref_sorted)
    )
    if db < 1e-6:
        return 0.0
    da = relative_wasserstein(ref, restored, ref_scale=ref_scale, ref_sorted=ref_sorted)
    return float(max(-1.0, min(1.0, (db - da) / db)))


def _bootstrap_raw_confidence(
    ref: np.ndarray,
    new: np.ndarray,
    restored: np.ndarray,
    *,
    prior: float,
    residual: float,
    ref_scale: float | None = None,
    n_boot: int = DEFAULT_THRESHOLDS.diagnose.n_boot,
    seed: int = 42,
) -> float:
    """Estimate raw confidence via fast bootstrap score stability weighted by prior & fit."""
    if len(ref) < 5 or len(new) < 5:
        return 0.0
    rng = np.random.default_rng(seed)
    cap = DEFAULT_THRESHOLDS.diagnose.boot_sample_cap
    n_r = min(len(ref), cap)
    n_n = min(len(new), cap)
    scores: list[float] = []
    for _ in range(n_boot):
        ri = rng.integers(0, len(ref), size=n_r)
        ni = rng.integers(0, len(new), size=n_n)
        r_s = np.sort(ref[ri])
        scores.append(
            _distance_reduction_score(
                r_s,
                new[ni],
                restored[ni],
                ref_scale=ref_scale,
                ref_sorted=r_s,
            )
        )
    mean_score = max(0.0, float(np.mean(scores)))
    win_frac = float(np.mean(np.array(scores) > 0.5))
    resid_penalty = math.exp(-min(max(residual, 0.0), 5.0))
    raw = (
        (0.55 * mean_score + 0.45 * win_frac) * (0.35 + 0.65 * prior) * (0.5 + 0.5 * resid_penalty)
    )
    return float(max(0.0, min(0.999, raw)))


@dataclass
class ConfidenceCalibrator:
    """Isotonic regression calibrator fitted strictly on dev-split (raw_conf, is_correct)."""

    _iso: IsotonicRegression | None = None

    def fit(self, raw_confidences: list[float], is_correct: list[int]) -> None:
        if len(raw_confidences) < 5 or len(set(is_correct)) < 2:
            self._iso = None
            return
        iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip")
        iso.fit(
            np.asarray(raw_confidences, dtype=np.float64), np.asarray(is_correct, dtype=np.float64)
        )
        self._iso = iso

    def transform_one(self, raw_conf: float) -> float:
        if self._iso is None:
            return float(max(0.0, min(1.0, raw_conf)))
        return float(self._iso.predict([raw_conf])[0])

    @property
    def is_fitted(self) -> bool:
        return self._iso is not None


def _detect_step_vs_ramp(new_values: np.ndarray) -> float:
    """Return sharpness score in [0, 1] (~1 = flat step, ~0 = gradual monotonic ramp)."""
    arr = np.asarray(new_values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    if len(arr) < 20:
        return 0.5
    chunks = np.array_split(arr, min(6, max(3, len(arr) // 50)))
    medians = np.array([float(np.median(c)) for c in chunks if len(c) > 0])
    if len(medians) < 3:
        return 0.5
    x = np.arange(len(medians), dtype=np.float64)
    slope = float(np.polyfit(x, medians, 1)[0])
    total_range = float(np.max(medians) - np.min(medians))
    denom = max(abs(float(np.median(arr))), 1e-6)
    rel_trend = abs(slope * (len(medians) - 1)) / denom
    # Correlation with monotonic time index indicates a ramp.
    corr = abs(float(np.corrcoef(x, medians)[0, 1])) if np.std(medians) > 1e-9 else 0.0
    dt_diag = DEFAULT_THRESHOLDS.diagnose
    if rel_trend > dt_diag.step_ramp_rel_trend and corr > dt_diag.step_ramp_corr_min:
        return float(max(0.0, 1.0 - corr))
    if total_range / denom < 0.15:
        return 0.90
    return 0.65


def diagnose_window(
    ref_profile: Profile,
    new_values: np.ndarray,
    *,
    column_name: str,
    doc_string: str = "",
    paired_column: str | None = None,
    ref_paired_values: np.ndarray | None = None,
    new_paired_values: np.ndarray | None = None,
    new_df_context: pd.DataFrame | None = None,
    duration_pair: tuple[str, str] | None = None,
    new_produced_at_s: np.ndarray | None = None,
    calibrator: ConfidenceCalibrator | None = None,
    is_mixed_subset: bool = False,
    subset_new_values: np.ndarray | None = None,
    include_extended: bool = False,
) -> list[Hypothesis]:
    """Score all applicable MVP transformation families plus no_change and genuine_change.

    Returns hypotheses sorted descending by `weighted_score`.
    """
    ref_vals = ref_profile.sample_values
    ref_sorted = (
        ref_profile.sample_sorted if len(ref_profile.sample_sorted) > 0 else np.sort(ref_vals)
    )
    ref_scale = ref_profile.ref_scale if ref_profile.ref_scale > 0 else None
    # When mixed-unit attribution isolates the corrupted component, diagnose on that slice
    # so healthy records don't wash out the estimated parameter θ.
    diag_new = (
        np.asarray(subset_new_values, dtype=np.float64)
        if (is_mixed_subset and subset_new_values is not None and len(subset_new_values) >= 10)
        else np.asarray(new_values, dtype=np.float64)
    )
    diag_new = diag_new[np.isfinite(diag_new)]
    sem_type = infer_semantic_type(column_name, ref_vals, doc_string=doc_string)

    hypotheses: list[Hypothesis] = []
    d_base = relative_wasserstein(ref_vals, diag_new, ref_scale=ref_scale, ref_sorted=ref_sorted)

    # Always include no_change hypothesis.
    no_change_score = (
        1.0
        if d_base < DEFAULT_THRESHOLDS.diagnose.no_change_d_base_cutoff
        else max(0.0, 1.0 - d_base)
    )
    no_change_raw = float(max(0.0, min(0.95, no_change_score * 0.8)))
    hypotheses.append(
        Hypothesis(
            family="no_change",
            columns=[column_name],
            params={},
            score=float(no_change_score),
            prior=1.0,
            weighted_score=float(0.35 * no_change_score),
            residual=float(d_base),
            raw_confidence=no_change_raw,
            calibrated_confidence=(
                calibrator.transform_one(no_change_raw) if calibrator else no_change_raw
            ),
            invertible=False,
            evidence={"semantic_type": sem_type.value, "d_base": d_base},
        )
    )

    # Always include genuine_change hypothesis (favored on small/gradual shifts).
    step_sharpness = _detect_step_vs_ramp(new_values)
    genuine_raw = float(max(0.1, min(0.92, 0.5 * (1.0 - step_sharpness) + 0.3)))
    hypotheses.append(
        Hypothesis(
            family="genuine_change",
            columns=[column_name],
            params={},
            score=0.35,
            prior=1.0,
            weighted_score=float(0.32 + 0.30 * (1.0 - step_sharpness)),
            residual=0.0,
            raw_confidence=genuine_raw,
            calibrated_confidence=(
                calibrator.transform_one(genuine_raw) if calibrator else genuine_raw
            ),
            invertible=False,
            evidence={"semantic_type": sem_type.value, "step_sharpness": step_sharpness},
        )
    )

    active_families = ALL_FAMILIES if include_extended else MVP_FAMILIES
    for family in active_families:
        prior = get_family_prior(sem_type, family.name)
        if not family.applies_to(sem_type) or prior <= 0.0:
            continue

        if isinstance(family, LatLonSwapFamily):
            if (
                paired_column is None
                or ref_paired_values is None
                or new_paired_values is None
                or len(new_paired_values) == 0
            ):
                continue
            params, resid = family.estimate_pair(
                ref_vals, ref_paired_values, diag_new, new_paired_values[: len(diag_new)]
            )
            inv_a, inv_b = family.inverse_pair(diag_new, new_paired_values[: len(diag_new)])
            score_a = _distance_reduction_score(ref_vals, diag_new, inv_a)
            score_b = _distance_reduction_score(
                ref_paired_values, new_paired_values[: len(diag_new)], inv_b
            )
            score = 0.5 * (score_a + score_b)
            # Pairwise swap is decisive when residual < 0.8 and score improves substantially.
            weighted = score * (0.25 + 0.75 * prior) * (1.0 if resid < 1.5 else 0.4)
            raw_conf = _bootstrap_raw_confidence(
                ref_vals, diag_new, inv_a, prior=prior, residual=resid
            )
            hypotheses.append(
                Hypothesis(
                    family=family.name,
                    columns=[column_name, paired_column],
                    params=params,
                    score=score,
                    prior=prior,
                    weighted_score=float(weighted),
                    residual=float(resid),
                    raw_confidence=raw_conf,
                    calibrated_confidence=(
                        calibrator.transform_one(raw_conf) if calibrator else raw_conf
                    ),
                    invertible=family.invertible,
                    evidence={
                        "semantic_type": sem_type.value,
                        "score_col_a": score_a,
                        "score_col_b": score_b,
                    },
                )
            )
            continue

        if isinstance(family, TimezoneOffsetFamily):
            ref_dur = None
            new_dur = None
            if duration_pair is not None and new_df_context is not None:
                s_col, e_col = duration_pair
                key = f"{e_col}-{s_col}"
                ref_dur = ref_profile.paired_duration_medians.get(key)
                if s_col in new_df_context.columns and e_col in new_df_context.columns:
                    s_arr = new_df_context[s_col].to_numpy(dtype=np.float64)
                    e_arr = new_df_context[e_col].to_numpy(dtype=np.float64)
                    valid = np.isfinite(s_arr) & np.isfinite(e_arr)
                    if np.any(valid):
                        new_dur = float(np.median(e_arr[valid] - s_arr[valid]))

            new_phase = circular_mean_hour(diag_new) if sem_type == SemanticType.TIMESTAMP else None
            new_gap = None
            if new_produced_at_s is not None and len(new_produced_at_s) == len(new_values):
                valid = np.isfinite(new_values) & np.isfinite(new_produced_at_s)
                if np.any(valid):
                    new_gap = float(np.median(new_produced_at_s[valid] - new_values[valid]))

            params, resid, tz_ev = family.estimate_with_context(
                ref_vals,
                diag_new,
                ref_paired_duration=ref_dur,
                new_paired_duration=new_dur,
                ref_daily_phase_hour=ref_profile.daily_phase_hour,
                new_daily_phase_hour=new_phase,
                ref_event_produce_gap=ref_profile.event_produce_gap_median,
                new_event_produce_gap=new_gap,
            )
            restored = family.inverse(diag_new, params)
            marginal_score = _distance_reduction_score(ref_vals, diag_new, restored)

            # Combine marginal reduction with duration/gap/daily-phase restoration evidence!
            dt_diag = DEFAULT_THRESHOLDS.diagnose
            context_bonus = 0.0
            if (
                ref_dur is not None
                and new_dur is not None
                and abs(new_dur - ref_dur) > dt_diag.tz_duration_delta_min_s
            ):
                restored_dur = new_dur + float(params["offset_seconds"])
                dur_imp = (abs(new_dur - ref_dur) - abs(restored_dur - ref_dur)) / max(
                    abs(new_dur - ref_dur), 1.0
                )
                context_bonus = max(context_bonus, float(dur_imp))
            if (
                ref_profile.event_produce_gap_median is not None
                and new_gap is not None
                and abs(new_gap - ref_profile.event_produce_gap_median) > dt_diag.tz_gap_delta_min_s
            ):
                ref_g = ref_profile.event_produce_gap_median
                restored_g = new_gap + float(params["offset_seconds"])
                g_imp = (abs(new_gap - ref_g) - abs(restored_g - ref_g)) / max(
                    abs(new_gap - ref_g), 1.0
                )
                context_bonus = max(context_bonus, 0.85 * float(g_imp))

            score = max(marginal_score, context_bonus)
            # Penalize timezone_offset if there is NO duration/gap/phase shift and offset is weak.
            if context_bonus < dt_diag.tz_context_bonus_min and resid > dt_diag.tz_resid_max_hours:
                weighted = score * prior * 0.3
            else:
                weighted = score * (0.25 + 0.75 * prior) * math.exp(-0.25 * min(resid, 4.0))

            raw_conf = float(
                max(
                    0.0,
                    min(
                        0.99,
                        (0.65 * score + 0.35 * max(0.0, 1.0 - resid / 2.0)) * (0.35 + 0.65 * prior),
                    ),
                )
            )
            hypotheses.append(
                Hypothesis(
                    family=family.name,
                    columns=[column_name],
                    params=params,
                    score=float(score),
                    prior=prior,
                    weighted_score=float(weighted),
                    residual=float(resid),
                    raw_confidence=raw_conf,
                    calibrated_confidence=(
                        calibrator.transform_one(raw_conf) if calibrator else raw_conf
                    ),
                    invertible=family.invertible,
                    evidence={
                        "semantic_type": sem_type.value,
                        "marginal_score": marginal_score,
                        "context_bonus": context_bonus,
                        **tz_ev,
                    },
                )
            )
            continue

        # Standard single-column families (MVP + extended).
        if family.name == "category_remap":
            continue
        params, resid = family.estimate(ref_vals, diag_new)
        # Skip degenerate no-op estimates or unsnapped affine fits.
        if family.name == "scale_pow10" and params.get("exponent", 0) == 0:
            continue
        if family.name == "timestamp_unit" and params.get("from_unit") == params.get("to_unit"):
            continue
        if family.name == "affine_unit" and "preset" not in params:
            continue
        if family.name == "linear_scale":
            # Phase 5.1: reject un-snapped linear_scale on gradual ramps, noisy fits, or
            # natural indoor/outdoor temperature & humidity seasonal shifts.
            if resid >= 1.0:
                continue
            slope_v = float(params.get("slope", 1.0))
            if "preset" not in params:
                if step_sharpness < DEFAULT_THRESHOLDS.families.linear_scale_min_sharpness:
                    continue
                if (
                    sem_type in {SemanticType.TEMPERATURE, SemanticType.HUMIDITY}
                    and abs(slope_v - 1.0) < 0.30
                ):
                    continue
                # On temperature, reject pure seasonal additive shifts where |Δmed| is small
                # relative to the column's own warm-up spread and baseline magnitude.
                if sem_type == SemanticType.TEMPERATURE:
                    ref_med_t = float(np.median(ref_vals))
                    min_shift_t = max(
                        4.0 * max(ref_profile.mad, 0.5),
                        0.50 * max(abs(ref_med_t), 1.0),
                    )
                    if abs(float(np.median(diag_new)) - ref_med_t) < min_shift_t:
                        continue
            elif step_sharpness < 0.45:
                continue
        if family.name == "sign_flip" and not params.get("negated"):
            continue
        if family.name in {"sentinel_injection", "truncation_rounding"} and not params:
            continue

        if family.invertible:
            restored = family.inverse(diag_new, params)
            score = _distance_reduction_score(
                ref_vals,
                diag_new,
                restored,
                ref_scale=ref_scale,
                ref_sorted=ref_sorted,
                d_before=d_base,
            )
            resid_gate = math.exp(-0.6 * min(max(resid, 0.0), 5.0))
            weighted = score * (0.25 + 0.75 * prior) * (0.45 + 0.55 * resid_gate)
        else:
            # Non-invertible detect-only families (sentinel, truncation) carry decisive
            # structural evidence even when median/Wasserstein shifts slightly.
            restored = diag_new
            evidence_strength = (
                min(1.0, float(params.get("injection_fraction", 0.0)) * 2.5)
                if family.name == "sentinel_injection"
                else min(1.0, float(params.get("precision_drop", 0.0)) * 1.4)
            )
            score = float(max(0.0, min(1.0, max(1.0 - resid, evidence_strength))))
            weighted = score * (0.40 + 0.60 * prior)
            resid_gate = 1.0
        # Skip expensive bootstrap for clearly weak hypotheses.
        dt_diag = DEFAULT_THRESHOLDS.diagnose
        if not family.invertible:
            raw_conf = float(max(0.0, min(0.92, score * (0.5 + 0.5 * prior))))
        elif score < dt_diag.boot_skip_min_score or resid > dt_diag.boot_skip_max_residual:
            raw_conf = max(0.0, min(0.5, score * prior))
        else:
            raw_conf = _bootstrap_raw_confidence(
                ref_vals,
                diag_new,
                restored,
                prior=prior,
                residual=resid,
                ref_scale=ref_scale,
            )
        hypotheses.append(
            Hypothesis(
                family=family.name,
                columns=[column_name],
                params=params,
                score=float(score),
                prior=prior,
                weighted_score=float(weighted),
                residual=float(resid),
                raw_confidence=raw_conf,
                calibrated_confidence=(
                    calibrator.transform_one(raw_conf) if calibrator else raw_conf
                ),
                invertible=family.invertible,
                evidence={"semantic_type": sem_type.value, "step_sharpness": step_sharpness},
            )
        )

    hypotheses.sort(key=lambda h: h.weighted_score, reverse=True)
    return hypotheses


def apply_inverse_hypothesis(
    df: pd.DataFrame,
    hypothesis: Hypothesis,
    *,
    mask: np.ndarray | None = None,
) -> pd.DataFrame:
    """Apply a hypothesis's inverse transformation to a copy of df (optionally only on mask)."""
    out = df.copy()
    if not hypothesis.invertible or hypothesis.family not in FAMILY_BY_NAME:
        return out
    family = FAMILY_BY_NAME[hypothesis.family]
    idx = np.arange(len(out)) if mask is None else np.flatnonzero(mask)
    if len(idx) == 0:
        return out

    if isinstance(family, LatLonSwapFamily) and len(hypothesis.columns) == 2:
        c1, c2 = hypothesis.columns
        inv1, inv2 = family.inverse_pair(
            out[c1].to_numpy()[idx],
            out[c2].to_numpy()[idx],
        )
        out.iloc[idx, out.columns.get_loc(c1)] = inv1
        out.iloc[idx, out.columns.get_loc(c2)] = inv2
        return out

    for col in hypothesis.columns:
        vals = out[col].to_numpy()[idx]
        inv = family.inverse(vals, hypothesis.params)
        if np.issubdtype(inv.dtype, np.integer):
            out[col] = out[col].astype(np.int64)
        else:
            out[col] = out[col].astype(np.float64)
        out.iloc[idx, out.columns.get_loc(col)] = inv
    return out


def recalibrate_hypotheses(
    hypotheses: list[Hypothesis],
    calibrator: ConfidenceCalibrator,
) -> list[Hypothesis]:
    """Return copy of hypotheses with updated calibrated_confidence."""
    return [
        replace(h, calibrated_confidence=calibrator.transform_one(h.raw_confidence))
        for h in hypotheses
    ]
