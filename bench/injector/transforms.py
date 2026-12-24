"""MVP corruption families and genuine-change transforms."""

from __future__ import annotations

from typing import Any

import numpy as np

TIMESTAMP_UNIT_FACTORS: dict[str, int] = {
    "s": 1,
    "ms": 1_000,
    "us": 1_000_000,
}

AFFINE_PRESETS: dict[str, tuple[float, float]] = {
    "c_to_f": (1.8, 32.0),
    "f_to_c": (5.0 / 9.0, -32.0 * 5.0 / 9.0),
    "c_to_k": (1.0, 273.15),
    "k_to_c": (1.0, -273.15),
}

CORRUPTION_FAMILIES = frozenset(
    {
        "scale_pow10",
        "timestamp_unit",
        "timezone_offset",
        "affine_unit",
        "fraction_percent",
        "lat_lon_swap",
        # Phase 4b extended corruption families
        "linear_scale",
        "sign_flip",
        "sentinel_injection",
        "category_remap",
        "truncation_rounding",
    }
)

GENUINE_CHANGE_FAMILIES = frozenset(
    {
        "gradual_ramp",
        "allowlisted_step",
        "seasonal_cycle",
        "holiday_spike",
        "new_producer_shift",
        # Phase 4b genuine-change counterparts for extended families
        "genuine_linear_reprice",
        "genuine_refunds",
        "genuine_rounding_policy",
        "genuine_category_addition",
        "genuine_zero_spike",
    }
)


def _resolve_affine_params(params: dict[str, Any]) -> tuple[float, float]:
    preset = params.get("preset")
    if preset is not None:
        if preset not in AFFINE_PRESETS:
            raise ValueError(f"Unknown affine preset '{preset}'; expected {sorted(AFFINE_PRESETS)}")
        return AFFINE_PRESETS[preset]
    if "slope" not in params or "intercept" not in params:
        raise ValueError("affine_unit requires either 'preset' or both 'slope' and 'intercept'")
    return float(params["slope"]), float(params["intercept"])


def _timestamp_ratio(from_unit: str, to_unit: str) -> float:
    if from_unit not in TIMESTAMP_UNIT_FACTORS or to_unit not in TIMESTAMP_UNIT_FACTORS:
        raise ValueError(f"Unsupported timestamp units: {from_unit!r} -> {to_unit!r}")
    return TIMESTAMP_UNIT_FACTORS[to_unit] / TIMESTAMP_UNIT_FACTORS[from_unit]


def apply_forward_single_column(
    family: str,
    values: np.ndarray,
    params: dict[str, Any],
    *,
    progress: np.ndarray | None = None,
) -> np.ndarray:
    """Apply a forward corruption or genuine-change transform to one column array."""
    if family == "scale_pow10":
        exponent = int(params["exponent"])
        factor = 10.0**exponent
        return values.astype(np.float64) * factor

    if family == "timestamp_unit":
        ratio = _timestamp_ratio(str(params.get("from_unit", "s")), str(params["to_unit"]))
        return np.rint(values.astype(np.float64) * ratio).astype(np.int64)

    if family == "timezone_offset":
        offset = int(params["offset_seconds"])
        return values.astype(np.int64) + offset

    if family == "affine_unit":
        slope, intercept = _resolve_affine_params(params)
        return values.astype(np.float64) * slope + intercept

    if family == "fraction_percent":
        direction = str(params.get("direction", "to_fraction"))
        if direction == "to_fraction":
            return values.astype(np.float64) / 100.0
        if direction == "to_percent":
            return values.astype(np.float64) * 100.0
        raise ValueError(f"Invalid fraction_percent direction: {direction!r}")

    if family == "gradual_ramp":
        max_delta = float(params["max_delta_pct"])
        if progress is None:
            progress = np.linspace(0.0, 1.0, len(values))
        return values.astype(np.float64) * (1.0 + max_delta * progress)

    if family in {"allowlisted_step", "holiday_spike", "new_producer_shift"}:
        factor = float(params.get("factor", 1.0))
        offset = float(params.get("offset", 0.0))
        return values.astype(np.float64) * factor + offset

    if family == "seasonal_cycle":
        amplitude = float(params["amplitude"])
        period = float(params.get("period_records", max(1, len(values))))
        mode = str(params.get("mode", "multiplicative"))
        idx = np.arange(len(values), dtype=np.float64)
        wave = np.sin(2.0 * np.pi * idx / period)
        if mode == "additive":
            return values.astype(np.float64) + amplitude * wave
        if mode == "multiplicative":
            return values.astype(np.float64) * (1.0 + amplitude * wave)
        raise ValueError(f"Invalid seasonal_cycle mode: {mode!r}")

    if family == "linear_scale":
        slope = float(params["slope"])
        intercept = float(params.get("intercept", 0.0))
        return values.astype(np.float64) * slope + intercept

    if family == "sign_flip":
        return -values.astype(np.float64)

    if family == "sentinel_injection":
        sentinel = float(params.get("sentinel_value", -999.0))
        frac = float(params.get("injection_fraction", 1.0))
        out = values.astype(np.float64).copy()
        if frac >= 1.0:
            out[:] = sentinel
        else:
            rng = np.random.default_rng(int(params.get("seed", 42)))
            mask = rng.random(len(out)) < frac
            out[mask] = sentinel
        return out

    if family == "truncation_rounding":
        decimals = int(params.get("decimals", 0))
        mode = str(params.get("mode", "round"))
        arr = values.astype(np.float64)
        factor = 10.0**decimals
        if mode == "truncate":
            return np.trunc(arr * factor) / factor
        return np.round(arr, decimals=decimals)

    if family == "category_remap":
        mapping = dict(params.get("mapping") or {})
        out_list = [mapping.get(v, mapping.get(str(v), v)) for v in values.tolist()]
        if np.issubdtype(values.dtype, np.integer) and all(
            isinstance(x, (int, np.integer)) for x in out_list
        ):
            return np.asarray(out_list, dtype=np.int64)
        return np.asarray(out_list, dtype=object)

    if family == "genuine_linear_reprice":
        slope = float(params.get("slope", 1.0))
        intercept = float(params.get("intercept", 0.0))
        return values.astype(np.float64) * slope + intercept

    if family == "genuine_refunds":
        # Real negative refunds/credits representing a fraction of transactions.
        frac = float(params.get("refund_fraction", 0.15))
        rng = np.random.default_rng(int(params.get("seed", 42)))
        out = values.astype(np.float64).copy()
        mask = rng.random(len(out)) < frac
        out[mask] = -np.abs(out[mask])
        return out

    if family == "genuine_rounding_policy":
        decimals = int(params.get("decimals", 0))
        return np.round(values.astype(np.float64), decimals=decimals)

    if family == "genuine_category_addition":
        new_val = params["new_value"]
        frac = float(params.get("add_fraction", 0.15))
        rng = np.random.default_rng(int(params.get("seed", 42)))
        out_list = values.tolist()
        for i in range(len(out_list)):
            if rng.random() < frac:
                out_list[i] = new_val
        if np.issubdtype(values.dtype, np.integer) and isinstance(new_val, int):
            return np.asarray(out_list, dtype=np.int64)
        return np.asarray(out_list, dtype=object)

    if family == "genuine_zero_spike":
        frac = float(params.get("zero_fraction", 0.25))
        rng = np.random.default_rng(int(params.get("seed", 42)))
        out = values.astype(np.float64).copy()
        mask = rng.random(len(out)) < frac
        out[mask] = 0.0
        return out

    raise ValueError(f"Unsupported single-column family: {family!r}")


def apply_inverse_single_column(
    family: str,
    values: np.ndarray,
    params: dict[str, Any],
) -> np.ndarray:
    """Apply the inverse of an invertible MVP corruption family (for round-trip checks)."""
    if family == "scale_pow10":
        exponent = int(params["exponent"])
        return values.astype(np.float64) / (10.0**exponent)

    if family == "timestamp_unit":
        ratio = _timestamp_ratio(str(params.get("from_unit", "s")), str(params["to_unit"]))
        return np.rint(values.astype(np.float64) / ratio).astype(np.int64)

    if family == "timezone_offset":
        offset = int(params["offset_seconds"])
        return values.astype(np.int64) - offset

    if family == "affine_unit":
        slope, intercept = _resolve_affine_params(params)
        return (values.astype(np.float64) - intercept) / slope

    if family == "fraction_percent":
        direction = str(params.get("direction", "to_fraction"))
        if direction == "to_fraction":
            return values.astype(np.float64) * 100.0
        if direction == "to_percent":
            return values.astype(np.float64) / 100.0
        raise ValueError(f"Invalid fraction_percent direction: {direction!r}")

    if family == "linear_scale":
        slope = float(params["slope"])
        intercept = float(params.get("intercept", 0.0))
        return (values.astype(np.float64) - intercept) / slope

    if family == "sign_flip":
        return -values.astype(np.float64)

    raise ValueError(f"Inverse not defined for family: {family!r}")


def apply_lat_lon_swap(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Swap latitude and longitude arrays (self-inverse)."""
    return lon.copy(), lat.copy()
