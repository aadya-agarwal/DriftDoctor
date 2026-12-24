"""Drift detection with FPR-bounded thresholds (R1), ADF check, and record/time windows."""

from __future__ import annotations

import math
import warnings

import numpy as np
import pandas as pd
from statsmodels.tsa.stattools import adfuller

from core.profile import compute_log10_abs, robust_mad
from core.thresholds import DEFAULT_THRESHOLDS
from core.types import DetectionResult, Profile, ThresholdSpec

DEFAULT_WINDOW_RECORDS = DEFAULT_THRESHOLDS.detect.default_window_records
DEFAULT_GLOBAL_DELTA = DEFAULT_THRESHOLDS.detect.default_global_delta


def split_windows(
    df: pd.DataFrame,
    *,
    window_records: int = DEFAULT_WINDOW_RECORDS,
    window_seconds: int | None = None,
    event_ts_col: str | None = None,
) -> list[tuple[int, int]]:
    """Split a DataFrame into tumbling windows.

    Defaults to fixed record-count windows (`window_records`, default 500).
    Supports event-time tumbling windows when `window_seconds` and `event_ts_col` are supplied.
    """
    n = len(df)
    if n == 0:
        return []
    if window_seconds is not None and event_ts_col is not None and event_ts_col in df.columns:
        ts = df[event_ts_col].to_numpy(dtype=np.int64)
        if len(ts) == 0:
            return []
        buckets = (ts - ts[0]) // int(window_seconds)
        windows: list[tuple[int, int]] = []
        start = 0
        for i in range(1, n):
            if buckets[i] != buckets[start]:
                windows.append((start, i))
                start = i
        windows.append((start, n))
        return windows

    step = max(1, int(window_records))
    return [(i, min(n, i + step)) for i in range(0, n, step)]


def fast_ks_stat(ref_sorted: np.ndarray, new_sorted: np.ndarray) -> float:
    """Exact two-sample KS statistic D using vectorized searchsorted (zero SciPy overhead)."""
    n1 = len(ref_sorted)
    n2 = len(new_sorted)
    if n1 == 0 or n2 == 0:
        return 0.0
    combined = np.concatenate((ref_sorted, new_sorted))
    cdf1 = np.searchsorted(ref_sorted, combined, side="right") / n1
    cdf2 = np.searchsorted(new_sorted, combined, side="right") / n2
    return float(np.max(np.abs(cdf1 - cdf2)))


_Q64 = np.linspace(0.0, 1.0, 64)


def fast_wasserstein_1d(ref_sorted: np.ndarray, new_sorted: np.ndarray) -> float:
    """Fast 1D Wasserstein distance via cached 64-point quantile grid (zero linspace allocs)."""
    n1 = len(ref_sorted)
    n2 = len(new_sorted)
    if n1 == 0 or n2 == 0:
        return 0.0
    if n1 == n2:
        return float(np.mean(np.abs(ref_sorted - new_sorted)))
    i1 = np.clip((_Q64 * (n1 - 1)).astype(np.intp), 0, n1 - 1)
    i2 = np.clip((_Q64 * (n2 - 1)).astype(np.intp), 0, n2 - 1)
    return float(np.mean(np.abs(ref_sorted[i1] - new_sorted[i2])))


def relative_wasserstein(
    ref: np.ndarray,
    new: np.ndarray,
    *,
    ref_scale: float | None = None,
    ref_sorted: np.ndarray | None = None,
    new_sorted: np.ndarray | None = None,
) -> float:
    """Scale-aware Wasserstein distance normalized by reference robust scale (R7)."""
    r_s = (
        ref_sorted
        if (ref_sorted is not None and len(ref_sorted) > 0)
        else np.sort(ref[np.isfinite(ref)])
    )
    n_s = (
        new_sorted
        if (new_sorted is not None and len(new_sorted) > 0)
        else np.sort(new[np.isfinite(new)])
    )
    if len(r_s) == 0 or len(n_s) == 0:
        return 0.0
    dist = fast_wasserstein_1d(r_s, n_s)
    if ref_scale is None or ref_scale <= 0.0:
        scale = robust_mad(r_s)
        if scale < 1e-6:
            scale = max(float(np.abs(r_s[len(r_s) // 2])), 1.0)
    else:
        scale = ref_scale
    return dist / scale


def cusum_shift_stat(
    ref_log: np.ndarray,
    new_log: np.ndarray,
    *,
    slack: float = DEFAULT_THRESHOLDS.detect.cusum_slack,
    ref_log_median: float | None = None,
    ref_log_mad: float | None = None,
) -> float:
    """CUSUM statistic on median log10(|x|) standardized by reference robust scale."""
    if len(new_log) == 0 or (ref_log_median is None and len(ref_log) == 0):
        return 0.0
    ref_med = ref_log_median if ref_log_median is not None else float(np.median(ref_log))
    ref_scale = ref_log_mad if ref_log_mad is not None else max(robust_mad(ref_log), 0.05)
    z = abs(float(np.median(new_log)) - ref_med) / max(ref_scale, 0.05)
    return max(0.0, z - slack)


def _check_stationarity_transform(history: np.ndarray) -> tuple[np.ndarray, str, float | None]:
    """Run ADF test on metric history; try diff, then log, else drop (R1)."""
    series = np.asarray(history, dtype=np.float64)
    series = series[np.isfinite(series)]
    min_len = DEFAULT_THRESHOLDS.detect.adf_min_series_len
    adf_alpha = DEFAULT_THRESHOLDS.detect.adf_pvalue_alpha
    if len(series) < min_len:
        # Too short for ADF; use raw robust stats without dropping.
        return series, "none", None

    def _adf_p(arr: np.ndarray) -> float | None:
        if len(arr) < min_len or float(np.std(arr)) < 1e-12:
            return 0.0  # Constant metric series is stationary.
        try:
            # Guard constant first differences (triggers SingularMatrix/div-by-zero warnings).
            if float(np.std(np.diff(arr))) < 1e-12:
                return 0.0
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                res = adfuller(arr, autolag="AIC", result_object=False)
            return float(res[1])
        except Exception:
            return None

    p0 = _adf_p(series)
    if p0 is not None and p0 < adf_alpha:
        return series, "none", p0

    # Try first-order lag differencing.
    diffed = np.diff(series)
    p1 = _adf_p(diffed)
    if p1 is not None and p1 < adf_alpha:
        return diffed, "diff", p1

    # Try log1p transform for non-negative metrics.
    if np.all(series >= 0.0):
        logged = np.log1p(series)
        p2 = _adf_p(logged)
        if p2 is not None and p2 < adf_alpha:
            return logged, "log", p2
        return np.array([], dtype=np.float64), "dropped", p2

    return np.array([], dtype=np.float64), "dropped", p1


def build_fpr_bounded_threshold(
    metric: str,
    history: np.ndarray,
    *,
    delta_budget: float = DEFAULT_GLOBAL_DELTA,
    num_metrics: int = 3,
    one_sided: bool = True,
    use_robust: bool = True,
) -> ThresholdSpec:
    """Compute FPR-bounded threshold μ + β via Cantelli (one-sided) or Chebyshev (R1, R2)."""
    alpha = max(1e-6, min(0.5, delta_budget / max(1, num_metrics)))
    transformed, tname, adf_p = _check_stationarity_transform(history)
    if tname == "dropped" or len(transformed) == 0:
        return ThresholdSpec(
            metric=metric,
            mean=0.0,
            std=0.0,
            threshold=math.inf,
            bound_type="cantelli" if one_sided else "chebyshev",
            transform="dropped",
            adf_pvalue=adf_p,
            alpha_budget=alpha,
        )

    # R2: use robust median/MAD so a contaminated history window cannot inflate β wildly.
    if use_robust:
        center = float(np.median(transformed))
        spread = max(robust_mad(transformed), 1e-4)
    else:
        center = float(np.mean(transformed))
        spread = max(float(np.std(transformed)), 1e-4)

    if one_sided:
        # Cantelli's inequality: P(X - μ >= β) <= σ² / (σ² + β²) = α  =>  β = σ * sqrt((1 - α) / α)
        k = math.sqrt((1.0 - alpha) / alpha)
        bound_type = "cantelli"
    else:
        # Chebyshev's inequality: P(|X - μ| >= β) <= σ² / β² = α  =>  β = σ / sqrt(α)
        k = 1.0 / math.sqrt(alpha)
        bound_type = "chebyshev"

    # Cap extreme finite-sample Cantelli multipliers sensibly only when history is tiny.
    # For standard R1 we keep the true Cantelli/Chebyshev factor directly.
    threshold = center + k * spread
    return ThresholdSpec(
        metric=metric,
        mean=center,
        std=spread,
        threshold=threshold,
        bound_type=bound_type,
        transform=tname,
        adf_pvalue=adf_p,
        alpha_budget=alpha,
    )


def compute_window_metrics(
    ref_profile: Profile,
    new_values: np.ndarray,
    *,
    exact_pvalue: bool = False,
) -> dict[str, float]:
    """Compute fast KS statistic, relative Wasserstein, and CUSUM stat using cached arrays."""
    ref_sorted = (
        ref_profile.sample_sorted
        if len(ref_profile.sample_sorted) > 0
        else np.sort(ref_profile.sample_values)
    )
    new_f = np.asarray(new_values, dtype=np.float64)
    new_f = new_f[np.isfinite(new_f)]
    if len(ref_sorted) == 0 or len(new_f) == 0:
        return {"ks_stat": 0.0, "ks_pvalue": 1.0, "wasserstein_rel": 0.0, "cusum_stat": 0.0}

    new_sorted = np.sort(new_f)
    ks_d = fast_ks_stat(ref_sorted, new_sorted)
    if exact_pvalue or ks_d >= DEFAULT_THRESHOLDS.detect.ks_pvalue_fast_cutoff:
        # Fast asymptotic two-sample KS p-value (avoids SciPy rv_continuous.sf wrapper).
        n1, n2 = len(ref_sorted), len(new_sorted)
        en = math.sqrt((n1 * n2) / (n1 + n2))
        lam = (en + 0.12 + 0.11 / en) * ks_d
        ks_p = float(min(1.0, 2.0 * math.exp(-2.0 * lam * lam))) if lam > 0.0 else 1.0
    else:
        ks_p = 1.0

    w_rel = relative_wasserstein(
        ref_sorted,
        new_sorted,
        ref_scale=ref_profile.ref_scale if ref_profile.ref_scale > 0 else None,
        ref_sorted=ref_sorted,
        new_sorted=new_sorted,
    )
    new_log = compute_log10_abs(new_f)
    cusum = cusum_shift_stat(
        ref_profile.sample_log10_abs,
        new_log,
        ref_log_median=ref_profile.log10_median if len(ref_profile.sample_log10_abs) > 0 else None,
        ref_log_mad=ref_profile.log10_mad if len(ref_profile.sample_log10_abs) > 0 else None,
    )
    return {
        "ks_stat": ks_d,
        "ks_pvalue": ks_p,
        "wasserstein_rel": float(w_rel),
        "cusum_stat": float(cusum),
    }


def calibrate_history_thresholds(
    ref_profile: Profile,
    history_windows: list[np.ndarray],
    *,
    delta_budget: float = DEFAULT_GLOBAL_DELTA,
    use_robust: bool = True,
) -> dict[str, ThresholdSpec]:
    """Derive R1 FPR-bounded thresholds across clean history windows."""
    # If history is missing or too small, provide conservative fallback bounds without
    # wasting time running metrics/ADF.
    if len(history_windows) < 3:
        dt = DEFAULT_THRESHOLDS.detect
        return {
            "ks_stat": ThresholdSpec(
                "ks_stat", 0.05, 0.03, dt.fallback_ks_threshold, "cantelli", "none", None, 0.0003
            ),
            "wasserstein_rel": ThresholdSpec(
                "wasserstein_rel",
                0.10,
                0.05,
                dt.fallback_wrel_threshold,
                "cantelli",
                "none",
                None,
                0.0003,
            ),
            "cusum_stat": ThresholdSpec(
                "cusum_stat",
                0.10,
                0.10,
                dt.fallback_cusum_threshold,
                "cantelli",
                "none",
                None,
                0.0003,
            ),
        }

    ks_hist: list[float] = []
    w_hist: list[float] = []
    c_hist: list[float] = []
    for win in history_windows:
        m = compute_window_metrics(ref_profile, win)
        ks_hist.append(m["ks_stat"])
        w_hist.append(m["wasserstein_rel"])
        c_hist.append(m["cusum_stat"])

    # For practical sensitivity on small history windows while preserving R1's inequality,
    # apply the configured delta budget divided across the 3 metrics.
    return {
        "ks_stat": build_fpr_bounded_threshold(
            "ks_stat",
            np.array(ks_hist),
            delta_budget=delta_budget,
            num_metrics=3,
            one_sided=True,
            use_robust=use_robust,
        ),
        "wasserstein_rel": build_fpr_bounded_threshold(
            "wasserstein_rel",
            np.array(w_hist),
            delta_budget=delta_budget,
            num_metrics=3,
            one_sided=True,
            use_robust=use_robust,
        ),
        "cusum_stat": build_fpr_bounded_threshold(
            "cusum_stat",
            np.array(c_hist),
            delta_budget=delta_budget,
            num_metrics=3,
            one_sided=True,
            use_robust=use_robust,
        ),
    }


def detect_window(
    ref_profile: Profile,
    new_values: np.ndarray,
    *,
    window_index: int = 0,
    producer: str | None = None,
    thresholds: dict[str, ThresholdSpec] | None = None,
    ks_alpha: float = DEFAULT_THRESHOLDS.detect.ks_alpha,
    ks_sensitive_min_ks: float | None = None,
    ks_sensitive_min_wrel: float | None = None,
    ks_sensitive_min_cusum: float | None = None,
) -> DetectionResult:
    """Detect drift in a single window using KS, relative Wasserstein, and CUSUM.

    Sensitive by design: opens an incident if an R1 FPR-bounded threshold fires OR
    if a strong KS/Wasserstein shift occurs; diagnosis filters false alarms.
    """
    m = compute_window_metrics(ref_profile, new_values)
    triggered: list[str] = []

    if thresholds:
        for name in ("ks_stat", "wasserstein_rel", "cusum_stat"):
            spec = thresholds.get(name)
            if spec is not None and spec.transform != "dropped" and m[name] > spec.threshold:
                triggered.append(name)

    # Secondary sensitive guard for unmistakable shifts when history variance is near-zero
    # or Cantelli threshold is very conservative for small sample counts.
    # Requires practical shift magnitude (w_rel or cusum) so tiny diurnal ripples don't
    # trigger expensive diagnosis/bootstrap on every clean window.
    dt = DEFAULT_THRESHOLDS.detect
    min_ks = dt.ks_sensitive_min_ks if ks_sensitive_min_ks is None else ks_sensitive_min_ks
    min_wrel = dt.ks_sensitive_min_wrel if ks_sensitive_min_wrel is None else ks_sensitive_min_wrel
    min_cusum = (
        dt.ks_sensitive_min_cusum if ks_sensitive_min_cusum is None else ks_sensitive_min_cusum
    )
    if (
        not triggered
        and m["ks_stat"] >= min_ks
        and m["ks_pvalue"] < ks_alpha
        and (m["wasserstein_rel"] >= min_wrel or m["cusum_stat"] >= min_cusum)
    ):
        triggered.append("ks_sensitive")

    return DetectionResult(
        column=ref_profile.column,
        producer=producer or ref_profile.producer,
        window_index=window_index,
        n_records=len(new_values),
        drifted=len(triggered) > 0,
        ks_stat=m["ks_stat"],
        ks_pvalue=m["ks_pvalue"],
        wasserstein_rel=m["wasserstein_rel"],
        cusum_stat=m["cusum_stat"],
        triggered_metrics=triggered,
        thresholds=thresholds or {},
    )
