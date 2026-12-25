"""Truncation/rounding detection family (detect-only, non-invertible)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS


def _decimal_counts(values: np.ndarray, max_decimals: int = 4) -> np.ndarray:
    """Return normalized histogram over decimal places 0..max_decimals."""
    hist = np.zeros(max_decimals + 1, dtype=np.float64)
    sample = values[: min(len(values), 1_000)]
    total = 0
    for v in sample:
        fv = float(v)
        if not math.isfinite(fv):
            continue
        s = f"{fv:.6f}".rstrip("0")
        dec = len(s.split(".")[1]) if "." in s and s.split(".")[1] else 0
        hist[min(dec, max_decimals)] += 1.0
        total += 1
    if total > 0:
        hist /= total
    return hist


class TruncationRoundingFamily(TransformationFamily):
    """Detects loss of fractional precision via decimal-places histogram shift (detect-only)."""

    name = "truncation_rounding"
    invertible = False

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {
            SemanticType.CURRENCY,
            SemanticType.PERCENT,
            SemanticType.TEMPERATURE,
            SemanticType.DISTANCE,
            SemanticType.HUMIDITY,
            SemanticType.VOLTAGE,
            SemanticType.UNKNOWN,
        }

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        decimals = int(params.get("decimals", 0))
        arr = np.asarray(x, dtype=np.float64)
        mode = str(params.get("mode", "round"))
        factor = 10.0**decimals
        if mode == "truncate":
            return np.trunc(arr * factor) / factor
        return np.round(arr, decimals=decimals)

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        _ = params
        return np.asarray(x, dtype=np.float64).copy()

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        ft = DEFAULT_THRESHOLDS.families
        ref_f = np.asarray(ref, dtype=np.float64)
        new_f = np.asarray(new, dtype=np.float64)
        ref_f = ref_f[np.isfinite(ref_f)]
        new_f = new_f[np.isfinite(new_f)]
        if len(ref_f) < 15 or len(new_f) < 15:
            return {}, float("inf")

        h_ref = _decimal_counts(ref_f, max_decimals=4)
        h_new = _decimal_counts(new_f, max_decimals=4)

        # Find finest decimal bucket d in {0, 1, 2} where precision collapsed into <= d.
        # Require tighter unanimity for d=2 so natural 2-decimal sensor quantization isn't flagged.
        best_d = -1
        best_gain = 0.0
        for d in (0, 1, 2):
            ref_coarse = float(np.sum(h_ref[: d + 1]))
            new_coarse = float(np.sum(h_new[: d + 1]))
            gain = new_coarse - ref_coarse
            min_frac = 0.96 if d == 2 else ft.trunc_min_coarse_frac
            if new_coarse >= min_frac and gain >= ft.trunc_min_coarse_gain:
                best_d = d
                best_gain = gain
                break

        if best_d < 0:
            return {}, float("inf")

        resid = max(0.0, 1.0 - best_gain)
        return {
            "decimals": best_d,
            "coarse_fraction_before": round(float(np.sum(h_ref[: best_d + 1])), 4),
            "coarse_fraction_after": round(float(np.sum(h_new[: best_d + 1])), 4),
            "precision_drop": round(best_gain, 4),
        }, float(resid)
