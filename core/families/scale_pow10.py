"""Power-of-10 scaling transformation family (e.g., INR <-> paise, kg <-> g)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS


class ScalePow10Family(TransformationFamily):
    name = "scale_pow10"
    invertible = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {
            SemanticType.CURRENCY,
            SemanticType.PERCENT,
            SemanticType.DISTANCE,
            SemanticType.VOLTAGE,
            SemanticType.HUMIDITY,
            SemanticType.ILLUMINANCE,
            SemanticType.TEMPERATURE,
            SemanticType.COUNT,
            SemanticType.UNKNOWN,
        }

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        exp = int(params["exponent"])
        return np.asarray(x, dtype=np.float64) * (10.0**exp)

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        exp = int(params["exponent"])
        return np.asarray(x, dtype=np.float64) / (10.0**exp)

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        ref_nz = np.abs(ref[np.isfinite(ref) & (ref != 0.0)])
        new_nz = np.abs(new[np.isfinite(new) & (new != 0.0)])
        if len(ref_nz) == 0 or len(new_nz) == 0:
            return {"exponent": 0}, float("inf")

        raw_k = float(np.median(np.log10(new_nz)) - np.median(np.log10(ref_nz)))
        snapped_k = int(round(raw_k))
        residual = abs(raw_k - snapped_k)

        # Only accept non-zero integer exponents when residual in log10 space is small.
        if snapped_k == 0 or residual > DEFAULT_THRESHOLDS.families.scale_pow10_max_log10_residual:
            return {"exponent": snapped_k}, max(residual, 1.0 if snapped_k == 0 else residual)

        return {"exponent": snapped_k}, residual
