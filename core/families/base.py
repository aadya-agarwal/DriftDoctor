"""Base protocol for DriftDoctor transformation families."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import numpy as np

from core.semantic_types import SemanticType


class TransformationFamily(ABC):
    """Interface implemented by every transformation family module."""

    name: str
    invertible: bool = True
    is_pairwise: bool = False

    @abstractmethod
    def applies_to(self, semantic_type: SemanticType) -> bool:
        """Return True if this family is plausible for the given semantic type."""

    @abstractmethod
    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        """Apply forward transformation T(x, θ)."""

    @abstractmethod
    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        """Apply inverse transformation T⁻¹(x, θ)."""

    @abstractmethod
    def estimate(
        self,
        ref: np.ndarray,
        new: np.ndarray,
    ) -> tuple[dict[str, Any], float]:
        """Estimate parameters θ and fit residual from reference and new windows."""
