"""Generate `bench/scenarios/dev_phase4b/` for tuning the 5 Phase 4b extended families.

Strictly disjoint from `eval_v2/`, `eval_final/`, and frozen `eval_final_extended/`
(Intel Lab uses ONLY dev motes [1, 2, 7, 18, 21, 22, 45, 48]).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEV4B_DIR = Path(__file__).parent / "scenarios" / "dev_phase4b"
DEV_MOTES = {1, 2, 7, 18, 21, 22, 45, 48}


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def build_dev_phase4b_scenarios() -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = [
        {
            "id": "d4b_ord_linscale_v42",
            "dataset": "orders",
            "kind": "corruption",
            "family": "linear_scale",
            "columns": ["price"],
            "params": {"slope": 1.25, "intercept": 15.0},
            "start_index": 5300,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 42001,
            "description": "Dev4b: linear_scale (1.25x + 15) on orders.price.",
        },
        {
            "id": "d4b_ord_signflip_v42",
            "dataset": "orders",
            "kind": "corruption",
            "family": "sign_flip",
            "columns": ["price"],
            "params": {},
            "start_index": 5300,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 42002,
            "description": "Dev4b: sign_flip bug on orders.price.",
        },
        {
            "id": "d4b_ord_gen_refunds",
            "dataset": "orders",
            "kind": "genuine_change",
            "family": "genuine_refunds",
            "columns": ["total"],
            "params": {"refund_fraction": 0.12, "seed": 42003},
            "start_index": 5400,
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 42003,
            "description": "Dev4b: genuine 12% negative refunds on orders.total.",
        },
        {
            "id": "d4b_ord_sentinel_m999",
            "dataset": "orders",
            "kind": "corruption",
            "family": "sentinel_injection",
            "columns": ["price"],
            "params": {"sentinel_value": -999.0, "injection_fraction": 0.40, "seed": 42004},
            "start_index": 5300,
            "affected_producers": ["app-v4.1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "quarantine",
            "seed": 42004,
            "description": "Dev4b: sentinel -999 injection on orders.price.",
        },
        {
            "id": "d4b_ord_gen_zero_promo",
            "dataset": "orders",
            "kind": "genuine_change",
            "family": "genuine_zero_spike",
            "columns": ["discount_pct"],
            "params": {"zero_fraction": 0.35, "seed": 42005},
            "start_index": 5400,
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 42005,
            "description": "Dev4b: genuine zero discount spike.",
        },
        {
            "id": "d4b_ord_catremap_currency",
            "dataset": "orders",
            "kind": "corruption",
            "family": "category_remap",
            "columns": ["currency"],
            "params": {"mapping": {"INR": "RS", "USD": "US$"}},
            "start_index": 5300,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "quarantine",
            "seed": 42006,
            "description": "Dev4b: detect-only currency remap.",
        },
        {
            "id": "d4b_ord_gen_catadd_currency",
            "dataset": "orders",
            "kind": "genuine_change",
            "family": "genuine_category_addition",
            "columns": ["currency"],
            "params": {"new_value": "GBP", "add_fraction": 0.15, "seed": 42007},
            "start_index": 5400,
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 42007,
            "description": "Dev4b: genuine GBP currency addition.",
        },
        {
            "id": "d4b_ord_trunc_price_int",
            "dataset": "orders",
            "kind": "corruption",
            "family": "truncation_rounding",
            "columns": ["price"],
            "params": {"decimals": 0, "mode": "truncate"},
            "start_index": 5300,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "quarantine",
            "seed": 42008,
            "description": "Dev4b: detect-only integer truncation on orders.price.",
        },
        {
            "id": "d4b_lab_linscale_m1",
            "dataset": "intel_lab",
            "kind": "corruption",
            "family": "linear_scale",
            "columns": ["temperature"],
            "params": {"slope": 1.4, "intercept": 5.0},
            "start_index": 5500,
            "affected_producers": ["mote-1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 42009,
            "description": "Dev4b: linear_scale drift on dev mote-1.",
        },
        {
            "id": "d4b_tlc_round_fare_v1",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "truncation_rounding",
            "columns": ["fare_amount"],
            "params": {"decimals": 0, "mode": "round"},
            "start_index": 5400,
            "affected_producers": ["vendor-1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "quarantine",
            "seed": 42010,
            "description": "Dev4b: integer rounding bug on nyc_tlc.fare_amount.",
        },
    ]
    for sc in scenarios:
        if sc["dataset"] == "intel_lab" and sc.get("affected_producers"):
            for p in sc["affected_producers"]:
                assert int(p.split("-")[1]) in DEV_MOTES
    return scenarios


def main() -> None:
    for sc in build_dev_phase4b_scenarios():
        _write(DEV4B_DIR / f"{sc['id']}.yaml", sc)
    print(f"Wrote 10 dev_phase4b scenarios -> {DEV4B_DIR}")


if __name__ == "__main__":
    main()
