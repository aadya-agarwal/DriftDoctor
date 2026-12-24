"""Timezone offset transformation family (UTC <-> IST +05:30, EST -05:00, etc.)."""

from __future__ import annotations

from typing import Any

import numpy as np

from core.families.base import TransformationFamily
from core.semantic_types import SemanticType

# Common UTC offsets in seconds (covers half-hour and quarter-hour zones too).
COMMON_OFFSETS_S: tuple[int, ...] = (
    -36_000,  # -10:00
    -28_800,  # -08:00
    -25_200,  # -07:00
    -21_600,  # -06:00
    -18_000,  # -05:00
    -14_400,  # -04:00
    -10_800,  # -03:00
    3_600,  # +01:00
    7_200,  # +02:00
    10_800,  # +03:00
    14_400,  # +04:00
    19_800,  # +05:30 (IST)
    20_700,  # +05:45 (NPT)
    28_800,  # +08:00
    32_400,  # +09:00
    36_000,  # +10:00
)


class TimezoneOffsetFamily(TransformationFamily):
    name = "timezone_offset"
    invertible = True

    def applies_to(self, semantic_type: SemanticType) -> bool:
        return semantic_type in {SemanticType.TIMESTAMP, SemanticType.UNKNOWN}

    def forward(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        return np.asarray(x, dtype=np.int64) + int(params["offset_seconds"])

    def inverse(self, x: np.ndarray, params: dict[str, Any]) -> np.ndarray:
        return np.asarray(x, dtype=np.int64) - int(params["offset_seconds"])

    def estimate(self, ref: np.ndarray, new: np.ndarray) -> tuple[dict[str, Any], float]:
        """Estimate offset from marginal shift, snapping to known UTC offsets."""
        ref_f = ref[np.isfinite(ref)]
        new_f = new[np.isfinite(new)]
        if len(ref_f) == 0 or len(new_f) == 0:
            return {"offset_seconds": 0}, float("inf")

        raw_delta = float(np.median(new_f) - np.median(ref_f))
        best_offset = min(COMMON_OFFSETS_S, key=lambda o: abs(raw_delta - o))
        # Normalized residual in hours.
        residual_hours = abs(raw_delta - best_offset) / 3_600.0
        return {"offset_seconds": int(best_offset)}, float(residual_hours)

    def estimate_with_context(
        self,
        ref: np.ndarray,
        new: np.ndarray,
        *,
        ref_paired_duration: float | None = None,
        new_paired_duration: float | None = None,
        ref_daily_phase_hour: float | None = None,
        new_daily_phase_hour: float | None = None,
        ref_event_produce_gap: float | None = None,
        new_event_produce_gap: float | None = None,
    ) -> tuple[dict[str, Any], float, dict[str, float | None]]:
        """Estimate timezone offset using extra evidence beyond the marginal distribution.

        Priority of evidence:
        1. Cross-column duration shift (e.g., dropoff_ts - pickup_ts changes by -offset when
           only pickup_ts is shifted).
        2. Event-time vs produce-time gap shift.
        3. Circular daily-pattern phase shift (hour-of-day).
        4. Marginal median shift (weak fallback when stream is strictly advancing).
        """
        candidates: list[float] = []
        evidence: dict[str, float | None] = {
            "duration_implied_offset_s": None,
            "event_produce_gap_offset_s": None,
            "daily_phase_offset_s": None,
            "marginal_delta_s": None,
        }

        if ref_paired_duration is not None and new_paired_duration is not None:
            # If pickup_ts shifted by +offset and dropoff_ts stayed clean:
            # (dropoff - (pickup + offset)) - (dropoff - pickup) = -offset
            dur_offset = -(new_paired_duration - ref_paired_duration)
            evidence["duration_implied_offset_s"] = float(dur_offset)
            if abs(dur_offset) >= 1_800.0:
                candidates.extend(
                    [dur_offset, dur_offset]
                )  # Double weight: strongest exact signal.

        if ref_event_produce_gap is not None and new_event_produce_gap is not None:
            gap_offset = -(new_event_produce_gap - ref_event_produce_gap)
            evidence["event_produce_gap_offset_s"] = float(gap_offset)
            if abs(gap_offset) >= 1_800.0:
                candidates.append(gap_offset)

        if ref_daily_phase_hour is not None and new_daily_phase_hour is not None:
            dh = (new_daily_phase_hour - ref_daily_phase_hour + 12.0) % 24.0 - 12.0
            phase_offset = dh * 3_600.0
            evidence["daily_phase_offset_s"] = float(phase_offset)
            if abs(phase_offset) >= 1_800.0:
                candidates.append(phase_offset)

        if len(ref) > 0 and len(new) > 0:
            marginal = float(np.median(new) - np.median(ref))
            evidence["marginal_delta_s"] = marginal
            if not candidates:
                candidates.append(marginal)

        if not candidates:
            return {"offset_seconds": 0}, float("inf"), evidence

        raw_est = float(np.median(candidates))
        best_offset = min(COMMON_OFFSETS_S, key=lambda o: abs(raw_est - o))
        resid_hours = abs(raw_est - best_offset) / 3_600.0

        # If duration evidence strongly disagrees with zero offset, return tight residual.
        return {"offset_seconds": int(best_offset)}, float(resid_hours), evidence
