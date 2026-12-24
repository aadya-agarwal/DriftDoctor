"""Latitude / longitude swap transformation family (pairwise, self-inverse)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType


class LatLonSwapFamily(TransformationFamily):
    name = "lat_lon_swap"
    invertible = True
    is_pairwise = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {SemanticType.COORDINATE, SemanticType.UNKNOWN}

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        # Pairwise helper uses forward_pair / inverse_pair; single-array is identity placeholder.
        return np.asarray(x, dtype=np.float64).copy()

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        return np.asarray(x, dtype=np.float64).copy()

    def forward_pair(self, lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return np.asarray(lon, dtype=np.float64).copy(), np.asarray(lat, dtype=np.float64).copy()

    def inverse_pair(self, lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return np.asarray(lon, dtype=np.float64).copy(), np.asarray(lat, dtype=np.float64).copy()

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        return {}, 1.0

    def estimate_pair(
        self,
        ref_lat: np.ndarray,
        ref_lon: np.ndarray,
        new_lat: np.ndarray,
        new_lon: np.ndarray,
    ) -> tuple[dict[str, Any], float]:
        """Residual measures how closely swapping (new_lat, new_lon) matches (ref_lat, ref_lon)."""
        scale_lat = max(float(np.std(ref_lat)), 1.0)
        scale_lon = max(float(np.std(ref_lon)), 1.0)
        err_lat = abs(float(np.median(new_lon)) - float(np.median(ref_lat))) / scale_lat
        err_lon = abs(float(np.median(new_lat)) - float(np.median(ref_lon))) / scale_lon
        return {}, float(0.5 * (err_lat + err_lon))
