"""Apply corruption or genuine-change scenarios and emit separate ground truth."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from bench.injector.scenarios import ScenarioSpec
from bench.injector.transforms import apply_forward_single_column, apply_lat_lon_swap

DATASET_EVENT_TS_COL: dict[str, str] = {
    "orders": "event_ts",
    "nyc_tlc": "pickup_ts",
    "intel_lab": "event_ts",
    "open_meteo": "event_ts",
}

DATASET_PRODUCER_COL: dict[str, str] = {
    "orders": "app_version",
    "nyc_tlc": "device_id",
    "intel_lab": "device_id",
    "open_meteo": "device_id",
}

HEADER_IDENTIFIERS_TO_STRIP: tuple[str, ...] = ("app_version", "service", "device_id")


def _select_affected_mask(
    df: pd.DataFrame, scenario: ScenarioSpec, producer_col: str
) -> np.ndarray:
    """Select boolean mask of rows affected by the scenario."""
    n = len(df)
    start = scenario.start_index
    if start >= n:
        raise ValueError(f"{scenario.id}: start_index={start} >= dataset length {n}")
    end = n if scenario.duration_records is None else min(n, start + scenario.duration_records)

    in_window = np.zeros(n, dtype=bool)
    in_window[start:end] = True

    if scenario.affected_producers is not None:
        producers = df[producer_col].astype(str)
        producer_mask = producers.isin(set(scenario.affected_producers)).to_numpy()
        selected = in_window & producer_mask
    else:
        selected = in_window.copy()

    if scenario.affected_fraction is not None:
        rng = np.random.default_rng(scenario.seed)
        draws = rng.random(n)
        if scenario.kind == "corruption" and scenario.shape == "ramp":
            # Canary rollout: linearly ramp corruption probability 0 -> affected_fraction.
            sel_idx = np.flatnonzero(selected)
            probs = np.zeros(n, dtype=np.float64)
            if len(sel_idx) > 0:
                probs[sel_idx] = np.linspace(0.0, float(scenario.affected_fraction), len(sel_idx))
            selected = selected & (draws < probs)
        else:
            selected = selected & (draws < scenario.affected_fraction)
    elif scenario.kind == "corruption" and scenario.shape == "ramp":
        rng = np.random.default_rng(scenario.seed)
        draws = rng.random(n)
        sel_idx = np.flatnonzero(selected)
        probs = np.zeros(n, dtype=np.float64)
        if len(sel_idx) > 0:
            probs[sel_idx] = np.linspace(0.0, 1.0, len(sel_idx))
        selected = selected & (draws < probs)

    return selected


def _serialize_scalar(value: Any) -> Any:
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.bool_):
        return bool(value)
    return value


def _build_change_json_column(
    df: pd.DataFrame,
    mask: np.ndarray,
    columns: list[str],
) -> list[str]:
    out = ["{}"] * len(df)
    indices = np.flatnonzero(mask)
    col_arrays = {c: df[c].to_numpy() for c in columns}
    for i in indices:
        payload = {c: _serialize_scalar(col_arrays[c][i]) for c in columns}
        out[i] = json.dumps(payload, sort_keys=True)
    return out


def apply_scenario(
    df: pd.DataFrame,
    scenario: ScenarioSpec,
    *,
    enforce_warmup: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Apply a scenario to a canonical dataset DataFrame without mutating input.

    Returns (mutated_df, ground_truth_df, summary_dict).
    """
    scenario.validate(enforce_warmup=enforce_warmup)
    if len(df) == 0:
        raise ValueError("Cannot apply scenario to an empty DataFrame")

    event_ts_col = DATASET_EVENT_TS_COL[scenario.dataset]
    producer_col = DATASET_PRODUCER_COL[scenario.dataset]

    for col in (*scenario.columns, "record_id", event_ts_col, "region", producer_col):
        if col not in df.columns:
            raise ValueError(f"{scenario.id}: required column {col!r} missing from DataFrame")

    mutated = df.copy()
    original_event_ts = df[event_ts_col].to_numpy(dtype=np.int64)
    original_producers = df[producer_col].astype(str).to_numpy()
    regions = df["region"].astype(str).to_numpy()

    affected_mask = _select_affected_mask(df, scenario, producer_col)
    affected_indices = np.flatnonzero(affected_mask)

    original_values_json = _build_change_json_column(df, affected_mask, scenario.columns)

    if len(affected_indices) > 0:
        if scenario.family == "lat_lon_swap":
            lat_col, lon_col = scenario.columns
            new_lat, new_lon = apply_lat_lon_swap(
                mutated[lat_col].to_numpy()[affected_indices],
                mutated[lon_col].to_numpy()[affected_indices],
            )
            mutated.loc[mutated.index[affected_indices], lat_col] = new_lat
            mutated.loc[mutated.index[affected_indices], lon_col] = new_lon
        else:
            # Progress vector across affected window for ramp transforms.
            if scenario.shape == "ramp" or scenario.family == "gradual_ramp":
                progress = np.linspace(0.0, 1.0, len(affected_indices))
            else:
                progress = np.ones(len(affected_indices), dtype=np.float64)

            for col in scenario.columns:
                col_values = mutated[col].to_numpy()[affected_indices]
                transformed = apply_forward_single_column(
                    scenario.family,
                    col_values,
                    scenario.params,
                    progress=progress,
                )
                if np.issubdtype(transformed.dtype, np.integer):
                    mutated[col] = mutated[col].astype(np.int64)
                elif transformed.dtype == object:
                    mutated[col] = mutated[col].astype(object)
                else:
                    mutated[col] = mutated[col].astype(np.float64)
                mutated.iloc[affected_indices, mutated.columns.get_loc(col)] = transformed

    corrupted_values_json = _build_change_json_column(mutated, affected_mask, scenario.columns)

    # Strip producer identifiers on the stream copy while ALWAYS keeping `region` (R4).
    stripped_fields: list[str] = []
    if scenario.strip_producer_header:
        for col in HEADER_IDENTIFIERS_TO_STRIP:
            if col in mutated.columns:
                mutated[col] = None
                stripped_fields.append(col)
        if scenario.dataset == "intel_lab" and "moteid" in mutated.columns:
            mutated["moteid"] = None
            stripped_fields.append("moteid")

    is_corruption = scenario.kind == "corruption"
    is_genuine = scenario.kind == "genuine_change"
    action = scenario.resolved_expected_action
    params_json = json.dumps(scenario.params, sort_keys=True)
    columns_json = json.dumps(scenario.columns)

    is_corrupted_col = np.where(affected_mask & is_corruption, True, False)
    is_genuine_col = np.where(affected_mask & is_genuine, True, False)
    expected_action_col = np.where(affected_mask, action, "accept")
    family_col = np.where(affected_mask, scenario.family, "")
    cols_col = np.where(affected_mask, columns_json, "[]")
    params_col = np.where(affected_mask, params_json, "{}")

    ground_truth = pd.DataFrame(
        {
            "record_id": df["record_id"].astype(str).to_numpy(),
            "event_ts": original_event_ts,
            "producer_id": original_producers,
            "region": regions,
            "is_corrupted": is_corrupted_col,
            "is_genuine_change": is_genuine_col,
            "expected_action": expected_action_col,
            "scenario_id": scenario.id,
            "family": family_col,
            "columns_affected": cols_col,
            "params_json": params_col,
            "original_values_json": original_values_json,
            "corrupted_values_json": corrupted_values_json,
        }
    )

    end_index = (
        len(df) - 1
        if scenario.duration_records is None
        else min(len(df) - 1, scenario.start_index + scenario.duration_records - 1)
    )
    affected_producers_seen = sorted(set(original_producers[affected_indices]))

    summary: dict[str, Any] = {
        "scenario_id": scenario.id,
        "dataset": scenario.dataset,
        "kind": scenario.kind,
        "family": scenario.family,
        "columns": scenario.columns,
        "params": scenario.params,
        "shape": scenario.shape,
        "allowlisted": scenario.allowlisted,
        "expected_action": action,
        "strip_producer_header": scenario.strip_producer_header,
        "stripped_fields": stripped_fields,
        "region_preserved": True,
        "seed": scenario.seed,
        "description": scenario.description,
        "total_records": len(df),
        "warmup_records": scenario.start_index,
        "start_index": scenario.start_index,
        "start_event_ts": int(original_event_ts[scenario.start_index]),
        "end_index": int(end_index),
        "end_event_ts": int(original_event_ts[end_index]),
        "event_ts_column": event_ts_col,
        "n_corrupted": int(is_corrupted_col.sum()),
        "n_genuine_change": int(is_genuine_col.sum()),
        "n_unaffected": int((~affected_mask).sum()),
        "affected_producers": affected_producers_seen,
    }

    return mutated, ground_truth, summary
