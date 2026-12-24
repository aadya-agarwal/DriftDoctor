"""Fraction <-> percent transformation family (x100 / div100)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType


class FractionPercentFamily(TransformationFamily):
    name = "fraction_percent"
    invertible = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {
            SemanticType.PERCENT,
            SemanticType.HUMIDITY,
            SemanticType.CURRENCY,
            SemanticType.UNKNOWN,
        }

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        direction = str(params["direction"])
        arr = np.asarray(x, dtype=np.float64)
        return arr * 100.0 if direction == "to_percent" else arr / 100.0

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        direction = str(params["direction"])
        arr = np.asarray(x, dtype=np.float64)
        return arr / 100.0 if direction == "to_percent" else arr * 100.0

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        ref_nz = np.abs(ref[np.isfinite(ref) & (ref != 0.0)])
        new_nz = np.abs(new[np.isfinite(new) & (new != 0.0)])
        if len(ref_nz) == 0 or len(new_nz) == 0:
            return {"direction": "to_fraction"}, float("inf")

        shift = float(np.median(np.log10(new_nz)) - np.median(np.log10(ref_nz)))
        resid_down = abs(shift - (-2.0))
        resid_up = abs(shift - 2.0)
        if resid_up < resid_down:
            return {"direction": "to_percent"}, float(resid_up)
        return {"direction": "to_fraction"}, float(resid_down)
