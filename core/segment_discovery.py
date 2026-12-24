"""Conditional (segmented) drift discovery when producer headers are absent (R4)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from core.detect import detect_window, relative_wasserstein
from core.profile import build_profile
from core.semantic_types import wilson_lower_bound
from core.thresholds import DEFAULT_THRESHOLDS


@dataclass(frozen=True)
class SegmentFinding:
    """Best candidate segment key isolating a drift within an unlabelled stream."""

    segment_key: str
    drifted_values: list[str]
    healthy_values: list[str]
    isolation_score: float  # Higher = sharper separation between drifted and healthy segments
    per_segment_wrel: dict[str, float]
    per_segment_support_lb: dict[str, float]


DEFAULT_CANDIDATE_KEYS: tuple[str, ...] = ("region", "device_id", "currency", "hour_of_day")


def _extract_segment_series(
    df: pd.DataFrame,
    key: str,
    event_ts_col: str | None = None,
) -> pd.Series | None:
    if key in df.columns:
        s = df[key].dropna()
        if len(s) == 0:
            return None
        return df[key].astype(str)
    if key == "hour_of_day" and event_ts_col and event_ts_col in df.columns:
        ts = df[event_ts_col].to_numpy(dtype=np.int64)
        hours = ((ts % 86_400) // 3_600).astype(int)
        return pd.Series([f"{h:02d}" for h in hours], index=df.index)
    return None


def discover_drifted_segment(
    ref_df: pd.DataFrame,
    new_df: pd.DataFrame,
    *,
    column: str,
    candidate_keys: tuple[str, ...] = DEFAULT_CANDIDATE_KEYS,
    event_ts_col: str | None = None,
    min_segment_records: int = DEFAULT_THRESHOLDS.segment_discovery.min_segment_records,
) -> SegmentFinding | None:
    """Search candidate segment keys to find the split that best isolates drift (R4).

    Uses relative (scale-aware) Wasserstein separation across segments and Wilson lower
    bounds on per-segment drifted detection counts.
    """
    if column not in ref_df.columns or column not in new_df.columns:
        return None
    if len(new_df) < min_segment_records:
        return None

    best: SegmentFinding | None = None
    global_ref_vals = ref_df[column].to_numpy(dtype=np.float64)
    global_ref_prof = build_profile(global_ref_vals, column=column, producer="global")

    for key in candidate_keys:
        new_seg = _extract_segment_series(new_df, key, event_ts_col=event_ts_col)
        ref_seg = _extract_segment_series(ref_df, key, event_ts_col=event_ts_col)
        if new_seg is None or ref_seg is None:
            continue

        unique_vals = sorted(new_seg.dropna().unique())
        # Skip degenerate single-value or ultra-high-cardinality keys.
        if (
            len(unique_vals) < 2
            or len(unique_vals) > DEFAULT_THRESHOLDS.segment_discovery.max_unique_values
        ):
            continue

        drifted_vals: list[str] = []
        healthy_vals: list[str] = []
        per_seg_wrel: dict[str, float] = {}
        per_seg_lb: dict[str, float] = {}

        for seg_val in unique_vals:
            if seg_val in {"None", "nan", ""}:
                continue
            n_mask = (new_seg == seg_val).to_numpy()
            if int(n_mask.sum()) < min_segment_records:
                continue
            new_slice = new_df.loc[n_mask, column].to_numpy(dtype=np.float64)

            r_mask = (ref_seg == seg_val).to_numpy()
            if int(r_mask.sum()) >= 20:
                ref_slice = ref_df.loc[r_mask, column].to_numpy(dtype=np.float64)
                ref_prof = build_profile(ref_slice, column=column, producer=f"{key}={seg_val}")
            else:
                ref_slice = global_ref_vals
                ref_prof = global_ref_prof

            w_rel = relative_wasserstein(ref_slice, new_slice)
            det = detect_window(ref_prof, new_slice, producer=f"{key}={seg_val}")
            per_seg_wrel[seg_val] = float(w_rel)
            n_seg = int(n_mask.sum())
            per_seg_lb[seg_val] = wilson_lower_bound(n_seg if det.drifted else 0, n_seg)
            if det.drifted:
                drifted_vals.append(seg_val)
            else:
                healthy_vals.append(seg_val)

        if not drifted_vals or not healthy_vals:
            continue

        mean_drifted = float(np.mean([per_seg_wrel[v] for v in drifted_vals]))
        mean_healthy = float(np.mean([per_seg_wrel[v] for v in healthy_vals]))
        gap = mean_drifted - mean_healthy
        # Isolation score favors a large gap AND clean healthy segments.
        isolation = gap / max(mean_healthy + 0.15, 0.15)
        if best is None or isolation > best.isolation_score:
            best = SegmentFinding(
                segment_key=key,
                drifted_values=drifted_vals,
                healthy_values=healthy_vals,
                isolation_score=float(isolation),
                per_segment_wrel=per_seg_wrel,
                per_segment_support_lb=per_seg_lb,
            )

    return best
