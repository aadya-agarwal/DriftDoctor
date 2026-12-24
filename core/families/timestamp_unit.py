"""Timestamp unit transformation family (s <-> ms <-> us)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType

UNIT_FACTORS: dict[str, float] = {
    "s": 1.0,
    "ms": 1_000.0,
    "us": 1_000_000.0,
}

CANDIDATE_TRANSITIONS: list[tuple[str, str, float]] = [
    ("s", "ms", 1_000.0),
    ("s", "us", 1_000_000.0),
    ("ms", "s", 1e-3),
    ("us", "s", 1e-6),
]


class TimestampUnitFamily(TransformationFamily):
    name = "timestamp_unit"
    invertible = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {SemanticType.TIMESTAMP, SemanticType.UNKNOWN}

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        from_u = str(params.get("from_unit", "s"))
        to_u = str(params["to_unit"])
        ratio = UNIT_FACTORS[to_u] / UNIT_FACTORS[from_u]
        return np.rint(np.asarray(x, dtype=np.float64) * ratio).astype(np.int64)

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        from_u = str(params.get("from_unit", "s"))
        to_u = str(params["to_unit"])
        ratio = UNIT_FACTORS[to_u] / UNIT_FACTORS[from_u]
        return np.rint(np.asarray(x, dtype=np.float64) / ratio).astype(np.int64)

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        ref_f = np.abs(ref[np.isfinite(ref) & (ref > 0)])
        new_f = np.abs(new[np.isfinite(new) & (new > 0)])
        if len(ref_f) == 0 or len(new_f) == 0:
            return {"from_unit": "s", "to_unit": "s"}, float("inf")

        log_shift = float(np.median(np.log10(new_f)) - np.median(np.log10(ref_f)))
        best = ("s", "s", float("inf"))
        for from_u, to_u, ratio in CANDIDATE_TRANSITIONS:
            resid = abs(log_shift - np.log10(ratio))
            if resid < best[2]:
                best = (from_u, to_u, float(resid))

        return {"from_unit": best[0], "to_unit": best[1]}, best[2]
