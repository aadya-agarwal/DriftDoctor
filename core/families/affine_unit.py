"""Affine unit conversion family (°C <-> °F <-> K)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS

KNOWN_AFFINE_PRESETS: dict[str, tuple[float, float]] = {
    "c_to_f": (1.8, 32.0),
    "f_to_c": (5.0 / 9.0, -32.0 * 5.0 / 9.0),
    "c_to_k": (1.0, 273.15),
    "k_to_c": (1.0, -273.15),
}


class AffineUnitFamily(TransformationFamily):
    name = "affine_unit"
    invertible = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {
            SemanticType.TEMPERATURE,
            SemanticType.DISTANCE,
            SemanticType.CURRENCY,
            SemanticType.UNKNOWN,
        }

    def _slope_intercept(self, params: dict[str, Any]) -> tuple[float, float]:
        preset = params.get("preset")
        if preset is not None:
            return KNOWN_AFFINE_PRESETS[str(preset)]
        return float(params["slope"]), float(params["intercept"])

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        a, b = self._slope_intercept(params)
        return np.asarray(x, dtype=np.float64) * a + b

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        a, b = self._slope_intercept(params)
        return (np.asarray(x, dtype=np.float64) - b) / a

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        """Quantile-match slope and intercept, snapping to known unit constants."""
        ref_f = ref[np.isfinite(ref)]
        new_f = new[np.isfinite(new)]
        if len(ref_f) < 5 or len(new_f) < 5:
            return {"slope": 1.0, "intercept": 0.0}, float("inf")

        qs = np.linspace(0.1, 0.9, 9)
        rq = np.quantile(ref_f, qs)
        nq = np.quantile(new_f, qs)
        ref_std = float(np.std(rq))
        if ref_std < 1e-6:
            return {"slope": 1.0, "intercept": float(np.median(new_f) - np.median(ref_f))}, 1.0

        slope = float(np.polyfit(rq, nq, 1)[0])
        intercept = float(np.median(nq - slope * rq))

        # Snap to nearest known preset if slope & intercept match closely.
        best_preset: str | None = None
        best_resid = float("inf")
        ref_scale = max(float(np.abs(np.median(ref_f))), 1.0)
        for preset_name, (pa, pb) in KNOWN_AFFINE_PRESETS.items():
            # Compare transformed reference quantiles against observed new quantiles.
            err = float(np.median(np.abs((rq * pa + pb) - nq))) / ref_scale
            if err < best_resid:
                best_resid = err
                best_preset = preset_name

        if (
            best_preset is not None
            and best_resid < DEFAULT_THRESHOLDS.families.affine_unit_max_preset_residual
        ):
            pa, pb = KNOWN_AFFINE_PRESETS[best_preset]
            return {"preset": best_preset, "slope": pa, "intercept": pb}, best_resid

        # Do not claim an arbitrary unsnapped linear fit as a known unit conversion.
        # (Phase 4 adds arbitrary linear scale as a separate family.)
        raw_err = float(np.median(np.abs((rq * slope + intercept) - nq))) / ref_scale
        return {"slope": round(slope, 4), "intercept": round(intercept, 4)}, max(raw_err, 2.0)
