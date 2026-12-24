"""Generate targeted dev_phase4a1 scenarios for recall check (strictly dev-only).

Covers the 3 gaps identified before Phase 4b:
- Ramp-shaped corruptions (canary rollouts ramping 0% -> target fraction/producer).
- 5-10% affected fractions (low-fraction headerless mixtures).
- Minority-producer timezone shifts (already in dev/, added extra nyc_tlc coverage here).

Intel Lab uses ONLY motes [1, 2, 7, 18, 21, 22, 45, 48] (zero overlap with eval_v2/eval_final).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEV4A1_DIR = Path(__file__).parent / "scenarios" / "dev_phase4a1"


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def build_dev_phase4a1_scenarios() -> list[dict[str, Any]]:
    return [
        # --- Ramp-shaped corruptions (canary rollouts) ---
        {
            "id": "d4a1_ord_ramp_price_x100_v42",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 2},
            "start_index": 5200,
            "affected_producers": ["app-v4.2"],
            "shape": "ramp",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41001,
            "description": "Ramp-shaped canary rollout of price x100 on app-v4.2.",
        },
        {
            "id": "d4a1_ord_ramp_disc_frac_headerless",
            "dataset": "orders",
            "kind": "corruption",
            "family": "fraction_percent",
            "columns": ["discount_pct"],
            "params": {"direction": "to_fraction"},
            "start_index": 5200,
            "affected_fraction": 0.45,
            "shape": "ramp",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41002,
            "description": "Headerless ramp rollout of discount_pct %->fraction.",
        },
        {
            "id": "d4a1_tlc_ramp_fare_x100_v2",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["fare_amount"],
            "params": {"exponent": 2},
            "start_index": 5200,
            "affected_producers": ["vendor-2"],
            "shape": "ramp",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41003,
            "description": "Ramp-shaped rollout of fare_amount x100 on vendor-2.",
        },
        {
            "id": "d4a1_lab_ramp_temp_c_to_f",
            "dataset": "intel_lab",
            "kind": "corruption",
            "family": "affine_unit",
            "columns": ["temperature"],
            "params": {"preset": "c_to_f"},
            "start_index": 5500,
            "affected_producers": ["mote-1", "mote-2"],
            "shape": "ramp",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41004,
            "description": "Ramp-shaped rollout of temp °C->°F on motes 1, 2.",
        },
        # --- 5-10% affected fractions ---
        {
            "id": "d4a1_ord_frac05_price_x100",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 2},
            "start_index": 5500,
            "affected_fraction": 0.05,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41005,
            "description": "Low 5% affected fraction headerless price x100.",
        },
        {
            "id": "d4a1_ord_frac10_price_x100",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 2},
            "start_index": 5500,
            "affected_fraction": 0.10,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41006,
            "description": "Low 10% affected fraction headerless price x100.",
        },
        {
            "id": "d4a1_ord_frac08_disc_to_frac",
            "dataset": "orders",
            "kind": "corruption",
            "family": "fraction_percent",
            "columns": ["discount_pct"],
            "params": {"direction": "to_fraction"},
            "start_index": 5500,
            "affected_fraction": 0.08,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41007,
            "description": "Low 8% affected fraction headerless discount_pct to fraction.",
        },
        {
            "id": "d4a1_tlc_frac07_fare_x100",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["fare_amount"],
            "params": {"exponent": 2},
            "start_index": 5500,
            "affected_fraction": 0.07,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41008,
            "description": "Low 7% affected fraction headerless fare_amount x100.",
        },
        {
            "id": "d4a1_lab_frac08_volt_x1000",
            "dataset": "intel_lab",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["voltage"],
            "params": {"exponent": 3},
            "start_index": 5500,
            "affected_fraction": 0.08,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41009,
            "description": "Low 8% affected fraction headerless voltage x1000.",
        },
        {
            "id": "d4a1_ord_frac10_swap_latlon",
            "dataset": "orders",
            "kind": "corruption",
            "family": "lat_lon_swap",
            "columns": ["lat", "lon"],
            "params": {},
            "start_index": 5500,
            "affected_fraction": 0.10,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41010,
            "description": "Low 10% affected fraction headerless lat/lon swap.",
        },
        # --- Extra minority-producer timezone shifts ---
        {
            "id": "d4a1_tlc_tz_utc_m5_v1",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "timezone_offset",
            "columns": ["pickup_ts"],
            "params": {"offset_seconds": -18000},
            "start_index": 5400,
            "affected_producers": ["vendor-1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41011,
            "description": "Minority vendor-1 timezone EST (-18000s) shift.",
        },
        {
            "id": "d4a1_tlc_tz_plus01_v1",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "timezone_offset",
            "columns": ["pickup_ts"],
            "params": {"offset_seconds": 3600},
            "start_index": 5400,
            "affected_producers": ["vendor-1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 41012,
            "description": "Minority vendor-1 subtle +1h timezone shift (+3600s).",
        },
    ]


def main() -> None:
    scenarios = build_dev_phase4a1_scenarios()
    for sc in scenarios:
        _write(DEV4A1_DIR / f"{sc['id']}.yaml", sc)
    print(f"Wrote {len(scenarios)} dev_phase4a1 scenarios -> {DEV4A1_DIR}")


if __name__ == "__main__":
    main()
