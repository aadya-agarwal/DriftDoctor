"""Sign flip transformation family (y = -x) with negative-normalcy guard."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS


class SignFlipFamily(TransformationFamily):
    name = "sign_flip"
    invertible = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {
            SemanticType.CURRENCY,
            SemanticType.TEMPERATURE,
            SemanticType.DISTANCE,
            SemanticType.VOLTAGE,
            SemanticType.HUMIDITY,
            SemanticType.ILLUMINANCE,
            SemanticType.COUNT,
            SemanticType.UNKNOWN,
        }

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        _ = params
        return -np.asarray(x, dtype=np.float64)

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        _ = params
        return -np.asarray(x, dtype=np.float64)

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        """Diagnose sign flip ONLY when negative values were NOT already normal in reference.

        Protects genuine refund/credit streams (ref already contains negatives) and small
        partial refund spikes from false sign_flip diagnoses.
        """
        ft = DEFAULT_THRESHOLDS.families
        ref_f = np.asarray(ref, dtype=np.float64)
        new_f = np.asarray(new, dtype=np.float64)
        ref_f = ref_f[np.isfinite(ref_f) & (ref_f != 0.0)]
        new_f = new_f[np.isfinite(new_f) & (new_f != 0.0)]
        if len(ref_f) < 10 or len(new_f) < 5:
            return {"negated": False}, float("inf")

        ref_neg_frac = float(np.mean(ref_f < 0.0))
        new_neg_frac = float(np.mean(new_f < 0.0))

        # Guard: if negatives were ALREADY normal (refunds, credits, sub-zero temps), skip!
        if ref_neg_frac >= ft.sign_flip_max_ref_neg_frac:
            return {"negated": False, "ref_neg_frac": ref_neg_frac}, float("inf")

        # Guard: small minority of negative values (e.g. genuine 8-15% refunds) is not a flip!
        if new_neg_frac < ft.sign_flip_min_new_neg_frac:
            return {
                "negated": False,
                "ref_neg_frac": ref_neg_frac,
                "new_neg_frac": new_neg_frac,
            }, float("inf")

        # Compare |new_neg| magnitude against reference positive distribution.
        ref_pos = ref_f[ref_f > 0.0]
        new_neg_abs = -new_f[new_f < 0.0]
        if len(ref_pos) < 5 or len(new_neg_abs) < 5:
            return {"negated": False}, float("inf")

        ref_med = float(np.median(ref_pos))
        neg_med = float(np.median(new_neg_abs))
        resid = abs(neg_med - ref_med) / max(abs(ref_med), 1.0)
        if resid > ft.sign_flip_max_mag_residual:
            return {"negated": False, "mag_resid": resid}, max(resid, 1.5)

        return {
            "negated": True,
            "ref_neg_frac": round(ref_neg_frac, 4),
            "new_neg_frac": round(new_neg_frac, 4),
        }, float(resid)
