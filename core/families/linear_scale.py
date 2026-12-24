"""Arbitrary linear scale transformation family (y = a*x + b, beyond unit presets)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS


class LinearScaleFamily(TransformationFamily):
    name = "linear_scale"
    invertible = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {
            SemanticType.CURRENCY,
            SemanticType.TEMPERATURE,
            SemanticType.DISTANCE,
            SemanticType.VOLTAGE,
            SemanticType.HUMIDITY,
            SemanticType.COUNT,
            SemanticType.UNKNOWN,
        }

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        slope = float(params["slope"])
        intercept = float(params.get("intercept", 0.0))
        return np.asarray(x, dtype=np.float64) * slope + intercept

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        slope = float(params["slope"])
        intercept = float(params.get("intercept", 0.0))
        if abs(slope) < 1e-12:
            return np.asarray(x, dtype=np.float64)
        return (np.asarray(x, dtype=np.float64) - intercept) / slope

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        """Fit quantile-matched slope/intercept, skipping near-identity or pow10 shifts."""
        ft = DEFAULT_THRESHOLDS.families
        ref_f = np.asarray(ref, dtype=np.float64)
        new_f = np.asarray(new, dtype=np.float64)
        ref_f = ref_f[np.isfinite(ref_f)]
        new_f = new_f[np.isfinite(new_f)]
        if len(ref_f) < 10 or len(new_f) < 10:
            return {"slope": 1.0, "intercept": 0.0}, float("inf")

        # Yield cleanly to sign_flip when baseline is non-negative and new data flips negative.
        if (
            float(np.mean(ref_f < 0.0)) < ft.sign_flip_max_ref_neg_frac
            and float(np.mean(new_f < 0.0)) >= ft.sign_flip_min_new_neg_frac
        ):
            return {"slope": 1.0, "intercept": 0.0}, float("inf")

        qs = np.linspace(0.1, 0.9, 9)
        rq = np.quantile(ref_f, qs)
        nq = np.quantile(new_f, qs)
        ref_std = float(np.std(rq))
        if ref_std < 1e-6:
            return {"slope": 1.0, "intercept": 0.0}, float("inf")

        slope = float(np.polyfit(rq, nq, 1)[0])
        intercept = float(np.median(nq - slope * rq))
        if slope <= 0.0:
            # Negative slope belongs to sign_flip, not linear_scale.
            return {"slope": round(slope, 4), "intercept": round(intercept, 4)}, float("inf")

        ref_scale = max(float(np.abs(np.median(ref_f))), 1.0)
        rel_shift = abs(slope - 1.0) + abs(intercept) / ref_scale
        if rel_shift < DEFAULT_THRESHOLDS.families.linear_scale_min_rel_shift:
            return {"slope": round(slope, 4), "intercept": round(intercept, 4)}, float("inf")

        # Residual normalized by reference spread/scale.
        resid = float(np.median(np.abs((rq * slope + intercept) - nq))) / ref_scale
        if resid > DEFAULT_THRESHOLDS.families.linear_scale_max_residual:
            return {"slope": round(slope, 4), "intercept": round(intercept, 4)}, max(resid, 1.5)
        return {"slope": round(slope, 4), "intercept": round(intercept, 4)}, resid
