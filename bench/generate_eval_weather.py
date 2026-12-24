"""Generate frozen `bench/scenarios/eval_weather/` (10 Open-Meteo scenarios, never tuned on).

Uses multi-city 2024 hourly archive (`city-nyc`, `city-london`, `city-delhi` as producers).
NEVER run until the Phase 5 frozen evaluation!
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

OUT_DIR = Path(__file__).parent / "scenarios" / "eval_weather"


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def build_eval_weather_scenarios() -> list[dict[str, Any]]:
    return [
        {
            "id": "wx_temp_c_to_f_delhi",
            "dataset": "open_meteo",
            "kind": "corruption",
            "family": "affine_unit",
            "columns": ["temperature_2m"],
            "params": {"preset": "c_to_f"},
            "start_index": 6000,
            "affected_producers": ["city-delhi"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 70001,
            "description": "Weather: temperature °C->°F on city-delhi.",
        },
        {
            "id": "wx_temp_c_to_k_london",
            "dataset": "open_meteo",
            "kind": "corruption",
            "family": "affine_unit",
            "columns": ["temperature_2m"],
            "params": {"preset": "c_to_k"},
            "start_index": 6500,
            "affected_producers": ["city-london"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 70002,
            "description": "Weather: temperature °C->K on city-london.",
        },
        {
            "id": "wx_pressure_x100_nyc",
            "dataset": "open_meteo",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["surface_pressure"],
            "params": {"exponent": 2},
            "start_index": 7000,
            "affected_producers": ["city-nyc"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 70003,
            "description": "Weather: surface_pressure hPa->Pa (x100) on city-nyc.",
        },
        {
            "id": "wx_wind_sentinel_m999_delhi",
            "dataset": "open_meteo",
            "kind": "corruption",
            "family": "sentinel_injection",
            "columns": ["wind_speed_10m"],
            "params": {"sentinel_value": -999.0, "injection_fraction": 0.35, "seed": 70004},
            "start_index": 8000,
            "affected_producers": ["city-delhi"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "quarantine",
            "seed": 70004,
            "description": "Weather: sentinel -999 injection on city-delhi wind_speed_10m.",
        },
        {
            "id": "wx_temp_trunc_int_nyc",
            "dataset": "open_meteo",
            "kind": "corruption",
            "family": "truncation_rounding",
            "columns": ["temperature_2m"],
            "params": {"decimals": 0, "mode": "truncate"},
            "start_index": 7500,
            "affected_producers": ["city-nyc"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "quarantine",
            "seed": 70005,
            "description": "Weather: detect-only integer truncation on city-nyc temperature_2m.",
        },
        {
            "id": "wx_headerless_pressure_x100",
            "dataset": "open_meteo",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["surface_pressure"],
            "params": {"exponent": 2},
            "start_index": 9000,
            "affected_fraction": 0.30,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 70006,
            "description": "Weather: headerless 30% surface_pressure x100 mixture.",
        },
        {
            "id": "wx_wind_linscale_london",
            "dataset": "open_meteo",
            "kind": "corruption",
            "family": "linear_scale",
            "columns": ["wind_speed_10m"],
            "params": {"slope": 0.621371, "intercept": 0.0},
            "start_index": 8500,
            "affected_producers": ["city-london"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 70007,
            "description": "Weather: km/h -> mph (0.621371x) linear_scale on city-london.",
        },
        {
            "id": "wx_gen_seasonal_temp_all",
            "dataset": "open_meteo",
            "kind": "genuine_change",
            "family": "seasonal_cycle",
            "columns": ["temperature_2m"],
            "params": {"amplitude": 3.0, "period_records": 4000, "mode": "additive"},
            "start_index": 6000,
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 70008,
            "description": "Weather genuine: natural additive seasonal temperature wave.",
        },
        {
            "id": "wx_gen_warming_ramp",
            "dataset": "open_meteo",
            "kind": "genuine_change",
            "family": "gradual_ramp",
            "columns": ["temperature_2m"],
            "params": {"max_delta_pct": 0.15},
            "start_index": 7000,
            "shape": "ramp",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 70009,
            "description": "Weather genuine: gradual seasonal warming ramp.",
        },
        {
            "id": "wx_gen_calm_wind_zero",
            "dataset": "open_meteo",
            "kind": "genuine_change",
            "family": "genuine_zero_spike",
            "columns": ["wind_speed_10m"],
            "params": {"zero_fraction": 0.25, "seed": 70010},
            "start_index": 8000,
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 70010,
            "description": "Weather genuine: calm wind spell increasing valid 0.0 km/h readings.",
        },
    ]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for sc in build_eval_weather_scenarios():
        p = OUT_DIR / f"{sc['id']}.yaml"
        _write_yaml(p, sc)
        hashes[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    manifest = {
        "frozen_at_utc": datetime.now(UTC).isoformat(),
        "note": "Frozen Open-Meteo multi-city weather eval set. Never tuned on; run in Phase 5.",
        "n_scenarios": len(hashes),
        "producers": ["city-nyc", "city-london", "city-delhi"],
        "sha256": hashes,
    }
    (OUT_DIR / "FREEZE_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {len(hashes)} frozen eval_weather scenarios -> {OUT_DIR}")


if __name__ == "__main__":
    main()
