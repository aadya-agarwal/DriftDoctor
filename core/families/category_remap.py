"""Category remap detection family (detect-only, non-invertible)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType
from core.thresholds import DEFAULT_THRESHOLDS


class CategoryRemapFamily(TransformationFamily):
    """Detects sudden disappearance of baseline categories replaced by unseen tokens."""

    name = "category_remap"
    invertible = False

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {SemanticType.UNKNOWN, SemanticType.COUNT}

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        mapping = dict(params.get("mapping") or {})
        return np.asarray([mapping.get(v, mapping.get(str(v), v)) for v in x], dtype=object)

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        _ = params
        return np.asarray(x, dtype=object).copy()

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        """Distinguish destructive category remaps from genuine category additions.

        A genuine addition keeps baseline categories intact while introducing new ones;
        a remap both introduces unseen tokens AND causes baseline token share to drop.
        """
        ft = DEFAULT_THRESHOLDS.families
        ref_s = [str(v) for v in ref if v is not None and str(v) not in {"None", "nan"}]
        new_s = [str(v) for v in new if v is not None and str(v) not in {"None", "nan"}]
        if len(ref_s) < 10 or len(new_s) < 10:
            return {}, float("inf")

        ref_set = set(ref_s)
        new_set = set(new_s)
        unseen = sorted(new_set - ref_set)
        missing = sorted(ref_set - new_set)
        if not unseen:
            return {}, float("inf")

        unseen_mass = sum(1 for v in new_s if v in set(unseen)) / len(new_s)
        ref_counts = {k: sum(1 for v in ref_s if v == k) / len(ref_s) for k in ref_set}
        new_counts = {k: sum(1 for v in new_s if v == k) / len(new_s) for k in new_set}
        lost_mass = sum(max(0.0, ref_counts[k] - new_counts.get(k, 0.0)) for k in ref_set)

        if unseen_mass < ft.cat_remap_min_unseen_mass:
            return {}, float("inf")

        # Require meaningful disappearance/displacement of existing categories so pure
        # genuine additions (like launching SGD alongside INR/USD/EUR) aren't flagged as bugs.
        if not missing and lost_mass < ft.cat_remap_min_lost_mass:
            return {}, float("inf")

        resid = max(0.0, 1.0 - min(unseen_mass, lost_mass + 0.2))
        return {
            "unseen_values": unseen[:10],
            "missing_values": missing[:10],
            "unseen_mass": round(unseen_mass, 4),
            "lost_mass": round(lost_mass, 4),
        }, float(resid)
