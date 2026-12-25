"""Sentinel injection family (detect-and-hold; original values are lost)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS

KNOWN_SENTINELS: tuple[float, ...] = (-9999.0, -999.0, -99.0, -1.0, 0.0, 999.0, 9999.0, 99999.0)


def sem_is_bounded_max(cand_val: float, ref_f: np.ndarray) -> bool:
    """True when non-round value looks like a sensor saturation ceiling rather than a sentinel."""
    # Canonical sentinel codes are round integers (-999, 9999); fractional ADC ceilings repeat
    # at a non-integer hardware maximum during saturation.
    _ = ref_f
    return abs(cand_val - round(cand_val)) > 1e-3


class SentinelInjectionFamily(TransformationFamily):
    name = "sentinel_injection"
    invertible = False  # Original overwritten value cannot be recovered automatically.

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {
            SemanticType.CURRENCY,
            SemanticType.PERCENT,
            SemanticType.TEMPERATURE,
            SemanticType.DISTANCE,
            SemanticType.HUMIDITY,
            SemanticType.VOLTAGE,
            SemanticType.COUNT,
            SemanticType.UNKNOWN,
        }

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        sentinel = float(params["sentinel_value"])
        out = np.asarray(x, dtype=np.float64).copy()
        out[:] = sentinel
        return out

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        # Non-invertible: return unchanged copy so callers hold sentinel rows instead.
        _ = params
        return np.asarray(x, dtype=np.float64).copy()

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        """Detect sudden point-mass spike at a known sentinel or extreme repeated constant."""
        ft = DEFAULT_THRESHOLDS.families
        ref_f = np.asarray(ref, dtype=np.float64)
        new_f = np.asarray(new, dtype=np.float64)
        ref_f = ref_f[np.isfinite(ref_f)]
        new_f = new_f[np.isfinite(new_f)]
        if len(ref_f) < 10 or len(new_f) < 10:
            return {}, float("inf")

        vals, counts = np.unique(new_f, return_counts=True)
        top_idx = int(np.argmax(counts))
        cand_val = float(vals[top_idx])
        new_freq = float(counts[top_idx] / len(new_f))
        ref_freq = float(np.mean(ref_f == cand_val))
        freq_jump = new_freq - ref_freq

        if freq_jump < ft.sentinel_min_freq_jump:
            return {}, float("inf")

        is_known = any(abs(cand_val - s) < 1e-6 for s in KNOWN_SENTINELS)
        ref_min, ref_max = float(np.min(ref_f)), float(np.max(ref_f))
        ref_med = float(np.median(ref_f))
        # Detect sensor saturation purely from warm-up data: a value hit repeatedly at the
        # observed warm-up maximum/minimum (e.g. bright-room lux ceiling) is saturation, not
        # a sentinel bug. Canonical sentinels (-999, 9999, etc.) are still checked normally.
        ref_sat_max = ref_max if int(np.sum(ref_f == ref_max)) >= 2 else None
        ref_sat_min = ref_min if int(np.sum(ref_f == ref_min)) >= 2 else None
        is_saturated_reading = not is_known and (
            (ref_sat_max is not None and abs(cand_val - ref_sat_max) < 1e-6)
            or (ref_sat_min is not None and abs(cand_val - ref_sat_min) < 1e-6)
            or (
                cand_val == float(np.max(new_f))
                and cand_val > ref_max
                and sem_is_bounded_max(cand_val, ref_f)
            )
        )
        if is_saturated_reading:
            return {}, float("inf")

        # Non-canonical sentinels must be extreme outliers in magnitude (not normal daytime
        # humidity/light drifts escaping a narrow overnight warm-up range).
        extreme_outlier = (cand_val < ref_min or cand_val > ref_max) and (
            abs(cand_val) >= 10.0 * max(abs(ref_med), abs(ref_max), abs(ref_min), 1.0)
        )

        # Avoid flagging normal zero values when zeros were already common or inside the
        # natural physical range of the column (e.g. calm wind = 0.0 km/h, discount = 0.0).
        if cand_val == 0.0:
            if ref_freq >= ft.sentinel_zero_already_normal_frac:
                return {}, float("inf")
            if ref_min <= 0.0 and freq_jump < ft.sentinel_zero_in_range_min_jump:
                return {}, float("inf")

        if not (is_known or extreme_outlier):
            return {}, float("inf")

        resid = max(0.0, 1.0 - freq_jump)
        return {
            "sentinel_value": cand_val,
            "injection_fraction": round(new_freq, 4),
            "ref_fraction": round(ref_freq, 4),
        }, float(resid)
