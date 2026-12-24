"""Rolling reference profiling with KLL sketches and R2 clean-baseline protection."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from core.types import Profile

try:
    from datasketches import kll_floats_sketch
except ImportError:  # pragma: no cover - optional runtime fallback
    kll_floats_sketch = None

MAX_SAMPLE_RESERVOIR = 5_000


def _build_kll(values: np.ndarray, k: int = 200) -> Any | None:
    if kll_floats_sketch is None or len(values) == 0:
        return None
    sketch = kll_floats_sketch(k)
    for v in values.astype(np.float32):
        if math.isfinite(float(v)):
            sketch.update(float(v))
    return sketch


def _decimal_places_histogram(values: np.ndarray, max_decimals: int = 6) -> dict[int, float]:
    """Fraction of values rounded to each decimal-place bucket (0..max_decimals)."""
    if len(values) == 0:
        return {}
    counts: dict[int, int] = {}
    sample = values[: min(len(values), 1_000)]
    for v in sample:
        if not math.isfinite(float(v)):
            continue
        s = f"{float(v):.8f}".rstrip("0")
        dec = len(s.split(".")[1]) if "." in s and s.split(".")[1] else 0
        dec = min(dec, max_decimals)
        counts[dec] = counts.get(dec, 0) + 1
    total = sum(counts.values())
    if total == 0:
        return {}
    return {k: v / total for k, v in sorted(counts.items())}


def circular_mean_hour(timestamps_s: np.ndarray) -> float | None:
    """Compute circular mean hour-of-day in [0, 24) for UTC epoch-second timestamps."""
    if len(timestamps_s) == 0:
        return None
    finite = timestamps_s[np.isfinite(timestamps_s)]
    if len(finite) == 0:
        return None
    frac_day = (finite % 86_400.0) / 86_400.0
    angles = 2.0 * np.pi * frac_day
    mean_sin = float(np.mean(np.sin(angles)))
    mean_cos = float(np.mean(np.cos(angles)))
    if math.hypot(mean_sin, mean_cos) < 1e-6:
        return None
    theta = math.atan2(mean_sin, mean_cos)
    if theta < 0.0:
        theta += 2.0 * np.pi
    return 24.0 * theta / (2.0 * np.pi)


def robust_mad(values: np.ndarray) -> float:
    """Scaled median absolute deviation (consistent with std for Gaussian)."""
    if len(values) == 0:
        return 0.0
    med = float(np.median(values))
    return float(1.4826 * np.median(np.abs(values - med)))


def compute_log10_abs(values: np.ndarray) -> np.ndarray:
    """Compute log10(|x|) for non-zero finite values."""
    finite = values[np.isfinite(values)]
    nonzero = np.abs(finite[finite != 0.0])
    if len(nonzero) == 0:
        return np.array([], dtype=np.float64)
    return np.log10(nonzero)


def _build_hourly_log10_medians(
    values: np.ndarray,
    event_ts_s: np.ndarray | None,
) -> dict[int, float]:
    """Compute per-UTC-hour median log10(|x|) for diurnal cycle adjustment (Phase 4a.1)."""
    if event_ts_s is None or len(values) == 0 or len(event_ts_s) != len(values):
        return {}
    arr = np.asarray(values, dtype=np.float64)
    ts = np.asarray(event_ts_s, dtype=np.int64)
    valid = np.isfinite(arr) & (arr != 0.0) & (ts > 0)
    if not np.any(valid):
        return {}
    hours = ((ts[valid] % 86_400) // 3_600).astype(int)
    log_v = np.log10(np.abs(arr[valid]))
    out: dict[int, float] = {}
    for h in np.unique(hours):
        slice_v = log_v[hours == h]
        if len(slice_v) >= 5:
            out[int(h)] = float(np.median(slice_v))
    return out


def build_profile(
    values: np.ndarray,
    *,
    column: str,
    producer: str = "global",
    df_context: pd.DataFrame | None = None,
    ratio_pairs: list[tuple[str, str]] | None = None,
    duration_pairs: list[tuple[str, str]] | None = None,
    event_ts_s: np.ndarray | None = None,
    produced_at_s: np.ndarray | None = None,
    excluded_windows: list[tuple[int, int]] | None = None,
    seed: int = 42,
) -> Profile:
    """Build a robust Profile from a clean reference slice (R2)."""
    arr = np.asarray(values, dtype=np.float64)
    n_total = len(arr)
    finite_mask = np.isfinite(arr)
    finite = arr[finite_mask]
    null_rate = float(1.0 - np.mean(finite_mask)) if n_total > 0 else 0.0
    zero_rate = float(np.mean(finite == 0.0)) if len(finite) > 0 else 0.0

    log10_abs = compute_log10_abs(finite)

    rng = np.random.default_rng(seed)
    if len(finite) > MAX_SAMPLE_RESERVOIR:
        idx = rng.choice(len(finite), size=MAX_SAMPLE_RESERVOIR, replace=False)
        sample_vals = finite[idx].copy()
    else:
        sample_vals = finite.copy()

    if len(log10_abs) > MAX_SAMPLE_RESERVOIR:
        idx_l = rng.choice(len(log10_abs), size=MAX_SAMPLE_RESERVOIR, replace=False)
        sample_log = log10_abs[idx_l].copy()
    else:
        sample_log = log10_abs.copy()

    # Cross-column ratios (R3 evidence).
    cross_ratios: dict[str, float] = {}
    if df_context is not None and ratio_pairs:
        for num_col, den_col in ratio_pairs:
            if num_col in df_context.columns and den_col in df_context.columns:
                num = df_context[num_col].to_numpy(dtype=np.float64)
                den = df_context[den_col].to_numpy(dtype=np.float64)
                valid = np.isfinite(num) & np.isfinite(den) & (np.abs(den) > 1e-9)
                if np.any(valid):
                    cross_ratios[f"{num_col}/{den_col}"] = float(np.median(num[valid] / den[valid]))

    # Paired timestamp duration medians (extra evidence for timezone_offset).
    paired_durations: dict[str, float] = {}
    if df_context is not None and duration_pairs:
        for start_col, end_col in duration_pairs:
            if start_col in df_context.columns and end_col in df_context.columns:
                s = df_context[start_col].to_numpy(dtype=np.float64)
                e = df_context[end_col].to_numpy(dtype=np.float64)
                valid = np.isfinite(s) & np.isfinite(e)
                if np.any(valid):
                    paired_durations[f"{end_col}-{start_col}"] = float(
                        np.median(e[valid] - s[valid])
                    )

    # Timestamp daily-cycle phase & event-produce gap.
    med = float(np.median(finite)) if len(finite) > 0 else 0.0
    mad = robust_mad(finite)
    ref_scale = mad if mad >= 1e-6 else max(abs(med), 1.0)
    sample_sorted = np.sort(sample_vals) if len(sample_vals) > 0 else np.array([], dtype=np.float64)
    log_sorted = np.sort(sample_log) if len(sample_log) > 0 else np.array([], dtype=np.float64)
    log_med = float(np.median(sample_log)) if len(sample_log) > 0 else 0.0
    log_mad = max(robust_mad(sample_log), 0.05) if len(sample_log) > 0 else 0.05
    daily_phase = None
    ev_gap = None
    if len(finite) > 0 and 9e8 <= med <= 2.5e9:
        daily_phase = circular_mean_hour(finite)
        if produced_at_s is not None and len(produced_at_s) == len(arr):
            p_arr = np.asarray(produced_at_s, dtype=np.float64)
            valid = np.isfinite(arr) & np.isfinite(p_arr)
            if np.any(valid):
                ev_gap = float(np.median(p_arr[valid] - arr[valid]))

    return Profile(
        column=column,
        producer=producer,
        n_records=n_total,
        mean=float(np.mean(finite)) if len(finite) > 0 else 0.0,
        std=float(np.std(finite)) if len(finite) > 0 else 0.0,
        median=med,
        mad=mad,
        min_val=float(np.min(finite)) if len(finite) > 0 else 0.0,
        max_val=float(np.max(finite)) if len(finite) > 0 else 0.0,
        null_rate=null_rate,
        zero_rate=zero_rate,
        decimal_places_hist=_decimal_places_histogram(finite),
        cross_column_ratios=cross_ratios,
        kll_values=_build_kll(sample_vals),
        kll_log10_abs=_build_kll(sample_log),
        sample_values=sample_vals,
        sample_log10_abs=sample_log,
        sample_sorted=sample_sorted,
        log10_abs_sorted=log_sorted,
        ref_scale=ref_scale,
        log10_median=log_med,
        log10_mad=log_mad,
        daily_phase_hour=daily_phase,
        hourly_log10_medians=_build_hourly_log10_medians(arr, event_ts_s),
        paired_duration_medians=paired_durations,
        event_produce_gap_median=ev_gap,
        excluded_windows=list(excluded_windows or []),
    )


def exclude_incident_indices(
    n_records: int,
    excluded_windows: list[tuple[int, int]],
) -> np.ndarray:
    """Return boolean mask keeping only records NOT belonging to excluded incident windows (R2)."""
    keep = np.ones(n_records, dtype=bool)
    for start, end in excluded_windows:
        s = max(0, start)
        e = min(n_records, end)
        if s < e:
            keep[s:e] = False
    return keep


def update_profile_on_accept(
    profile: Profile,
    new_values: np.ndarray,
    *,
    event_ts_s: np.ndarray | None = None,
    decay: float = 0.25,
) -> Profile:
    """Incrementally merge accepted genuine-change values without rebuilding histograms/KLL."""
    finite = np.asarray(new_values, dtype=np.float64)
    finite = finite[np.isfinite(finite)]
    if len(finite) == 0:
        return profile

    n_old = profile.n_records
    n_new = len(finite)
    n_tot = n_old + n_new
    new_mean = (profile.mean * n_old + float(np.sum(finite))) / n_tot
    new_var = (profile.std * profile.std * n_old + float(np.sum((finite - new_mean) ** 2))) / n_tot
    new_std = math.sqrt(max(0.0, new_var))

    keep_n = max(1, int(len(profile.sample_values) * (1.0 - decay)))
    merged = np.concatenate([profile.sample_values[-keep_n:], finite])
    if len(merged) > MAX_SAMPLE_RESERVOIR:
        merged = merged[-MAX_SAMPLE_RESERVOIR:]
    merged_sorted = np.sort(merged)
    med = float(np.median(merged_sorted))
    mad = robust_mad(merged_sorted)
    ref_scale = mad if mad >= 1e-6 else max(abs(med), 1.0)

    new_log = compute_log10_abs(finite)
    merged_log = (
        np.concatenate([profile.sample_log10_abs[-keep_n:], new_log])
        if len(new_log) > 0
        else profile.sample_log10_abs
    )
    if len(merged_log) > MAX_SAMPLE_RESERVOIR:
        merged_log = merged_log[-MAX_SAMPLE_RESERVOIR:]
    log_sorted = np.sort(merged_log) if len(merged_log) > 0 else profile.log10_abs_sorted
    log_med = float(np.median(log_sorted)) if len(log_sorted) > 0 else profile.log10_median
    log_mad = max(robust_mad(log_sorted), 0.05) if len(log_sorted) > 0 else profile.log10_mad

    # Incremental KLL sketch update (no rebuild from scratch!).
    kll_v = profile.kll_values
    if kll_v is not None:
        for v in finite.astype(np.float32):
            kll_v.update(float(v))
    kll_l = profile.kll_log10_abs
    if kll_l is not None and len(new_log) > 0:
        for v in new_log.astype(np.float32):
            kll_l.update(float(v))

    hourly = dict(profile.hourly_log10_medians)
    if event_ts_s is not None and len(event_ts_s) == len(new_values):
        new_h = _build_hourly_log10_medians(new_values, event_ts_s)
        for h, med_h in new_h.items():
            if h in hourly:
                hourly[h] = (1.0 - decay) * hourly[h] + decay * med_h
            else:
                hourly[h] = med_h

    return Profile(
        column=profile.column,
        producer=profile.producer,
        n_records=n_tot,
        mean=new_mean,
        std=new_std,
        median=med,
        mad=mad,
        min_val=min(profile.min_val, float(np.min(finite))),
        max_val=max(profile.max_val, float(np.max(finite))),
        null_rate=profile.null_rate,
        zero_rate=float(np.mean(merged == 0.0)),
        decimal_places_hist=profile.decimal_places_hist,
        cross_column_ratios=dict(profile.cross_column_ratios),
        kll_values=kll_v,
        kll_log10_abs=kll_l,
        sample_values=merged,
        sample_log10_abs=merged_log,
        sample_sorted=merged_sorted,
        log10_abs_sorted=log_sorted,
        ref_scale=ref_scale,
        log10_median=log_med,
        log10_mad=log_mad,
        daily_phase_hour=profile.daily_phase_hour,
        hourly_log10_medians=hourly,
        paired_duration_medians=dict(profile.paired_duration_medians),
        event_produce_gap_median=profile.event_produce_gap_median,
        excluded_windows=list(profile.excluded_windows),
    )
