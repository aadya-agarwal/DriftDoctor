"""Arbitrary linear scale transformation family (y = a*x + b, beyond unit presets).

Phase 5.1 hardening:
- Snaps to known physical unit conversion constants when intercept is negligible.
- Enforces tighter residual & shift floors so routine diurnal/seasonal drift does not
  get absorbed as a fake linear bug.
- Caller (`core/diagnose.py`, `streaming/operators.py`) additionally rejects gradual ramps,
  daily/seasonal patterns, and slow all-producer synchronous drift.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS

KNOWN_CONVERSION_SLOPES: dict[str, float] = {
    "mi_to_km": 1.609344,
    "km_to_mi": 0.621371,
    "kmh_to_ms": 0.277778,
    "ms_to_kmh": 3.6,
    "kg_to_lb": 2.20462,
    "lb_to_kg": 0.453592,
    "in_to_cm": 2.54,
    "cm_to_in": 0.393701,
    "gal_to_l": 3.78541,
    "l_to_gal": 0.264172,
}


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
        """Fit quantile-matched slope/intercept with tight shift and linearity gates."""
        ft = DEFAULT_THRESHOLDS.families
        ref_f = np.asarray(ref, dtype=np.float64)
        new_f = np.asarray(new, dtype=np.float64)
        ref_f = ref_f[np.isfinite(ref_f)]
        new_f = new_f[np.isfinite(new_f)]
        if len(ref_f) < 15 or len(new_f) < 15:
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
            return {"slope": round(slope, 4), "intercept": round(intercept, 4)}, float("inf")

        ref_scale = max(float(np.abs(np.median(ref_f))), 1.0)
        rel_shift = abs(slope - 1.0) + abs(intercept) / ref_scale
        # Reject compensating slope+intercept wobbles (e.g. slope=7.6, intercept=-115 on
        # a warming 18->25°C room, where opposite-sign intercept cancels most of slope*ref_med).
        med_shift = abs(float(np.median(new_f)) - float(np.median(ref_f))) / ref_scale
        slope_term = slope * float(np.median(ref_f))
        cancelling_intercept = slope_term * intercept < 0.0 and abs(intercept) > 0.45 * max(
            abs(slope_term), 1.0
        )
        if rel_shift < ft.linear_scale_min_rel_shift or med_shift < 0.25 or cancelling_intercept:
            return {"slope": round(slope, 4), "intercept": round(intercept, 4)}, float("inf")

        # Snap to known physical conversion constant if intercept is negligible.
        snapped_preset: str | None = None
        if abs(intercept) / ref_scale < 0.08:
            for pname, pslope in KNOWN_CONVERSION_SLOPES.items():
                if abs(slope - pslope) / pslope <= 0.04:
                    p_err = float(np.median(np.abs((rq * pslope) - nq))) / ref_scale
                    if p_err <= ft.linear_scale_max_residual:
                        snapped_preset = pname
                        slope = pslope
                        intercept = 0.0
                        break

        # Tight quantile linearity residual normalized by reference scale.
        resid = float(np.median(np.abs((rq * slope + intercept) - nq))) / ref_scale
        # Also verify the two distributions actually share a strong linear shape (R^2 >= 0.95).
        pred = rq * slope + intercept
        ss_tot = float(np.sum((nq - np.mean(nq)) ** 2))
        ss_res = float(np.sum((nq - pred) ** 2))
        r2 = 1.0 - (ss_res / max(ss_tot, 1e-12)) if ss_tot > 1e-9 else 0.0

        params: dict[str, Any] = {"slope": round(slope, 6), "intercept": round(intercept, 4)}
        if snapped_preset is not None:
            params["preset"] = snapped_preset

        if resid > ft.linear_scale_max_residual or r2 < 0.94:
            return params, max(resid, 1.5)
        params["r2"] = round(r2, 4)
        return params, resid
