"""Producer attribution and R7 cheap mixed-unit pre-check + GMM mixture attribution."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from scipy.spatial.distance import braycurtis
from sklearn.mixture import GaussianMixture

from core.detect import detect_window
from core.profile import build_profile, compute_log10_abs
from core.thresholds import DEFAULT_THRESHOLDS
from core.types import AttributionResult, MixedUnitCheck


def _sarles_bimodality_coefficient(x: np.ndarray) -> float:
    """Sarle's bimodality coefficient (> 0.555 suggests bimodal/multimodal distribution)."""
    n = len(x)
    if n < 10 or float(np.std(x)) < 1e-9:
        return 0.0
    g = float(stats.skew(x, bias=False))
    k = float(stats.kurtosis(x, fisher=True, bias=False))
    finite_corr = 3.0 * ((n - 1) ** 2) / ((n - 2) * (n - 3))
    denom = k + finite_corr
    if denom <= 1e-9:
        return 0.0
    return float((g * g + 1.0) / denom)


def _bray_curtis_split_separation(x: np.ndarray, ref_x: np.ndarray | None = None) -> float:
    """Scale-aware Bray–Curtis dissimilarity between lower and upper log-space halves (R7)."""
    if len(x) < 20:
        return 0.0
    bins = np.linspace(float(np.min(x)), float(np.max(x)), 16)
    if bins[-1] - bins[0] < 1e-6:
        return 0.0
    mid = float(np.median(x))
    h_low, _ = np.histogram(x[x <= mid], bins=bins)
    h_high, _ = np.histogram(x[x > mid], bins=bins)
    if h_low.sum() == 0 or h_high.sum() == 0:
        return 0.0
    sep = float(braycurtis(h_low.astype(np.float64), h_high.astype(np.float64)))
    if ref_x is not None and len(ref_x) >= 20:
        h_ref, _ = np.histogram(ref_x, bins=bins)
        if h_ref.sum() > 0:
            # Measure how much new differs from single-mode reference.
            h_all, _ = np.histogram(x, bins=bins)
            ref_diff = float(braycurtis(h_ref.astype(np.float64), h_all.astype(np.float64)))
            return float(0.5 * (sep + ref_diff))
    return sep


def mixed_unit_precheck(
    values: np.ndarray,
    *,
    ref_values: np.ndarray | None = None,
    max_components: int = DEFAULT_THRESHOLDS.attribute.gmm_max_components,
    seed: int = 42,
) -> MixedUnitCheck:
    """Cheap pre-check for mixed-unit data in log10(|x|) space (R7).

    Selects optimal number of components (1–4) by minimum BIC.
    """
    at = DEFAULT_THRESHOLDS.attribute
    log_x = compute_log10_abs(values)
    ref_log = compute_log10_abs(ref_values) if ref_values is not None else None
    if len(log_x) < at.em_min_samples:
        return MixedUnitCheck(
            is_mixed=False,
            bimodality_coeff=0.0,
            bray_curtis_sep=0.0,
            optimal_components=1,
            bic_scores={1: 0.0},
        )

    bc = _sarles_bimodality_coefficient(log_x)
    bcs = _bray_curtis_split_separation(log_x, ref_log)

    # Fit 1..max_components GMMs in log space and pick minimum BIC.
    data = log_x.reshape(-1, 1)
    bic_scores: dict[int, float] = {}
    for k in range(1, max_components + 1):
        try:
            gmm = GaussianMixture(
                n_components=k,
                random_state=seed,
                n_init=at.gmm_n_init,
                max_iter=at.gmm_max_iter,
            )
            gmm.fit(data)
            bic_scores[k] = float(gmm.bic(data))
        except Exception:
            continue

    optimal_k = min(bic_scores, key=bic_scores.get) if bic_scores else 1
    # Consider mixed if BIC strongly prefers >=2 components (handles asymmetric 75/25 splits)
    # OR moderately prefers >=2 components corroborated by bimodality/Bray-Curtis.
    bic_gain = bic_scores.get(1, 0.0) - bic_scores.get(optimal_k, 0.0)
    is_mixed = optimal_k >= 2 and (
        bic_gain > at.bic_gain_strong
        or (
            bic_gain > at.bic_gain_moderate
            and (bc > at.bimodality_coeff_threshold or bcs > at.bray_curtis_sep_threshold)
        )
    )
    return MixedUnitCheck(
        is_mixed=bool(is_mixed),
        bimodality_coeff=bc,
        bray_curtis_sep=bcs,
        optimal_components=optimal_k,
        bic_scores=bic_scores,
    )


def _fixed_offset_mixture_posteriors(
    ref_values: np.ndarray,
    new_values: np.ndarray,
    *,
    log_offset: float,
    ambiguity_band: tuple[float, float] = (
        DEFAULT_THRESHOLDS.attribute.ambiguity_band_low,
        DEFAULT_THRESHOLDS.attribute.ambiguity_band_high,
    ),
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Two-component Gaussian mixture in log10(|x|) space with offset fixed to θ."""
    at = DEFAULT_THRESHOLDS.attribute
    ref_log = compute_log10_abs(ref_values)
    mu0 = float(np.median(ref_log)) if len(ref_log) > 0 else 0.0
    sigma = max(float(np.std(ref_log)) if len(ref_log) > 1 else 0.3, 0.12)
    mu1 = mu0 + log_offset

    arr = np.asarray(new_values, dtype=np.float64)
    post = np.zeros(len(arr), dtype=np.float64)
    valid = np.isfinite(arr) & (arr != 0.0)
    if not np.any(valid):
        return post, np.zeros(len(arr), dtype=bool), np.zeros(len(arr), dtype=bool)

    x = np.log10(np.abs(arr[valid]))
    # Quick EM to estimate mixing weight π of corrupted component with fixed means/variances.
    pi = 0.5
    p0 = stats.norm.pdf(x, loc=mu0, scale=sigma)
    p1 = stats.norm.pdf(x, loc=mu1, scale=sigma)
    for _ in range(at.em_iterations):
        num = pi * p1
        denom = np.maximum((1.0 - pi) * p0 + num, 1e-300)
        r = num / denom
        pi = float(np.clip(np.mean(r), 0.01, 0.99))

    post_valid = (pi * p1) / np.maximum((1.0 - pi) * p0 + pi * p1, 1e-300)
    post[valid] = post_valid

    low, high = ambiguity_band
    quarantine_mask = (post >= low) & (post <= high)
    corrupted_mask = post > high
    return post, corrupted_mask, quarantine_mask


def attribute_drift(
    ref_df: pd.DataFrame,
    new_df: pd.DataFrame,
    *,
    column: str,
    producer_col: str | None = None,
    diagnosed_log_offset: float | None = None,
    ambiguity_band: tuple[float, float] = (
        DEFAULT_THRESHOLDS.attribute.ambiguity_band_low,
        DEFAULT_THRESHOLDS.attribute.ambiguity_band_high,
    ),
    skip_gmm_precheck: bool = False,
) -> AttributionResult:
    """Attribute drift to faulty producers via headers or R7 mixture modeling."""
    # Mode 1: Producer headers present -> compare per-producer profiles!
    if producer_col and producer_col in new_df.columns and producer_col in ref_df.columns:
        non_null_new = new_df[producer_col].dropna()
        if len(non_null_new) > 0:
            drifted_prods: list[tuple[str, float]] = []
            healthy: list[str] = []
            per_producer_ks: dict[str, float] = {}
            per_producer_wrel: dict[str, float] = {}
            global_ref = build_profile(
                ref_df[column].to_numpy(dtype=np.float64), column=column, producer="global"
            )
            for prod in sorted(non_null_new.astype(str).unique()):
                new_slice = new_df[new_df[producer_col].astype(str) == prod][column].to_numpy(
                    dtype=np.float64
                )
                if len(new_slice) < 5:
                    continue
                ref_slice_df = ref_df[ref_df[producer_col].astype(str) == prod]
                ref_prof = (
                    build_profile(
                        ref_slice_df[column].to_numpy(dtype=np.float64),
                        column=column,
                        producer=prod,
                    )
                    if len(ref_slice_df) >= 20
                    else global_ref
                )
                det = detect_window(ref_prof, new_slice, producer=prod)
                per_producer_ks[prod] = det.ks_stat
                per_producer_wrel[prod] = det.wasserstein_rel
                if det.drifted:
                    drifted_prods.append((prod, max(det.wasserstein_rel, det.cusum_stat)))
                else:
                    healthy.append(prod)

            if drifted_prods:
                # Isolate extreme-outlier producers when natural background drift triggers
                # many healthy producers (e.g., advancing clocks or diurnal sensor drift).
                severities = np.array([s for _, s in drifted_prods], dtype=np.float64)
                med_sev = float(np.median(severities))
                max_sev = float(np.max(severities))
                at = DEFAULT_THRESHOLDS.attribute
                if (
                    len(drifted_prods) >= 2
                    and med_sev > 1e-6
                    and max_sev > at.outlier_max_over_med_ratio * med_sev
                ):
                    cutoff = max(
                        at.outlier_cutoff_med_mult * med_sev,
                        at.outlier_cutoff_max_frac * max_sev,
                    )
                    attributed = [p for p, s in drifted_prods if s >= cutoff]
                    healthy.extend([p for p, s in drifted_prods if s < cutoff])
                else:
                    attributed = [p for p, _ in drifted_prods]
                return AttributionResult(
                    mode="header",
                    attributed_producers=sorted(attributed),
                    healthy_producers=sorted(healthy),
                    evidence={
                        "per_producer_ks": per_producer_ks,
                        "per_producer_wasserstein_rel": per_producer_wrel,
                    },
                )
            return AttributionResult(
                mode="unattributed",
                attributed_producers=[],
                healthy_producers=sorted(healthy),
                evidence={
                    "per_producer_ks": per_producer_ks,
                    "per_producer_wasserstein_rel": per_producer_wrel,
                },
            )

    # Mode 2: Headerless -> run fast cached fixed-offset EM or R7 BIC GMM pre-check!
    ref_vals = ref_df[column].to_numpy(dtype=np.float64)
    new_vals = new_df[column].to_numpy(dtype=np.float64)
    if skip_gmm_precheck and diagnosed_log_offset is not None and abs(diagnosed_log_offset) > 0.3:
        post, corr_mask, quar_mask = _fixed_offset_mixture_posteriors(
            ref_vals,
            new_vals,
            log_offset=diagnosed_log_offset,
            ambiguity_band=ambiguity_band,
        )
        return AttributionResult(
            mode="mixture",
            attributed_producers=["<unlabelled-mixture-component>"],
            healthy_producers=["<unlabelled-healthy-component>"],
            mixed_check=None,
            record_posteriors=post,
            quarantine_mask=quar_mask,
            corrupted_mask=corr_mask,
            evidence={
                "log_offset": diagnosed_log_offset,
                "cached_fixed_offset_em": True,
                "n_corrupted_est": int(corr_mask.sum()),
                "n_quarantine_est": int(quar_mask.sum()),
                "n_healthy_est": int((~corr_mask & ~quar_mask).sum()),
            },
        )
    precheck = mixed_unit_precheck(new_vals, ref_values=ref_vals)

    if precheck.is_mixed and diagnosed_log_offset is not None and abs(diagnosed_log_offset) > 0.3:
        post, corr_mask, quar_mask = _fixed_offset_mixture_posteriors(
            ref_vals,
            new_vals,
            log_offset=diagnosed_log_offset,
            ambiguity_band=ambiguity_band,
        )
        return AttributionResult(
            mode="mixture",
            attributed_producers=["<unlabelled-mixture-component>"],
            healthy_producers=["<unlabelled-healthy-component>"],
            mixed_check=precheck,
            record_posteriors=post,
            quarantine_mask=quar_mask,
            corrupted_mask=corr_mask,
            evidence={
                "log_offset": diagnosed_log_offset,
                "n_corrupted_est": int(corr_mask.sum()),
                "n_quarantine_est": int(quar_mask.sum()),
                "n_healthy_est": int((~corr_mask & ~quar_mask).sum()),
            },
        )

    if precheck.is_mixed:
        # Fit free 2-component GMM when offset isn't yet known, isolating the shifted mode.
        log_new = compute_log10_abs(new_vals)
        ref_med = float(np.median(compute_log10_abs(ref_vals))) if len(ref_vals) > 0 else 0.0
        gmm = GaussianMixture(
            n_components=2,
            random_state=42,
            n_init=DEFAULT_THRESHOLDS.attribute.gmm_free_n_init,
        )
        gmm.fit(log_new.reshape(-1, 1))
        means = gmm.means_.ravel()
        bad_comp = int(np.argmax(np.abs(means - ref_med)))
        arr_valid = np.isfinite(new_vals) & (new_vals != 0.0)
        post = np.zeros(len(new_vals), dtype=np.float64)
        post[arr_valid] = gmm.predict_proba(log_new.reshape(-1, 1))[:, bad_comp]
        low, high = ambiguity_band
        quar_mask = (post >= low) & (post <= high)
        corr_mask = post > high
        return AttributionResult(
            mode="mixture",
            attributed_producers=["<unlabelled-mixture-component>"],
            healthy_producers=["<unlabelled-healthy-component>"],
            mixed_check=precheck,
            record_posteriors=post,
            quarantine_mask=quar_mask,
            corrupted_mask=corr_mask,
            evidence={
                "estimated_log_shift": float(means[bad_comp] - ref_med),
                "n_corrupted_est": int(corr_mask.sum()),
                "n_quarantine_est": int(quar_mask.sum()),
            },
        )

    return AttributionResult(
        mode="single_global",
        attributed_producers=["<global>"],
        healthy_producers=[],
        mixed_check=precheck,
        evidence={"note": "No producer headers and not strongly bimodal; global drift assumed"},
    )
