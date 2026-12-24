"""Sentinel injection family (detect-and-hold; original values are lost)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS

KNOWN_SENTINELS: tuple[float, ...] = (-9999.0, -999.0, -99.0, -1.0, 0.0, 999.0, 9999.0, 99999.0)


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
            SemanticType.ILLUMINANCE,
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
        ref_lo, ref_hi = float(np.quantile(ref_f, 0.01)), float(np.quantile(ref_f, 0.99))
        outside_ref = cand_val < ref_lo or cand_val > ref_hi

        # Avoid flagging normal zero values when zeros were already common in the baseline.
        if cand_val == 0.0 and ref_freq >= ft.sentinel_zero_already_normal_frac:
            return {}, float("inf")

        if not (is_known or outside_ref):
            return {}, float("inf")

        resid = max(0.0, 1.0 - freq_jump)
        return {
            "sentinel_value": cand_val,
            "injection_fraction": round(new_freq, 4),
            "ref_fraction": round(ref_freq, 4),
        }, float(resid)
