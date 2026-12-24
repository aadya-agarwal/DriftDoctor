"""Generate 6 concurrent multi-bug dev scenarios (`bench/scenarios/dev_concurrent/`).

Used exclusively on dev to verify independent per-(producer, column) attribution,
no cross-rule contamination, and R5 conservation when 2+ bugs overlap in time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

OUT_DIR = Path(__file__).parent / "scenarios" / "dev_concurrent"


def build_concurrent_scenarios() -> list[dict[str, Any]]:
    return [
        {
            "id": "conc_ord_price_v42_and_disc_web",
            "dataset": "orders",
            "seed": 45001,
            "description": "Concurrent: price x100 on app-v4.2 AND discount_pct->frac on web.",
            "legs": [
                {
                    "family": "scale_pow10",
                    "columns": ["price"],
                    "params": {"exponent": 2},
                    "start_index": 5300,
                    "affected_producers": ["app-v4.2"],
                },
                {
                    "family": "fraction_percent",
                    "columns": ["discount_pct"],
                    "params": {"direction": "to_fraction"},
                    "start_index": 5500,
                    "affected_producers": ["web"],
                },
            ],
        },
        {
            "id": "conc_ord_price_v42_and_swap_v41",
            "dataset": "orders",
            "seed": 45002,
            "description": "Concurrent: price x100 on app-v4.2 AND lat/lon swap on app-v4.1.",
            "legs": [
                {
                    "family": "scale_pow10",
                    "columns": ["price"],
                    "params": {"exponent": 2},
                    "start_index": 5200,
                    "affected_producers": ["app-v4.2"],
                },
                {
                    "family": "lat_lon_swap",
                    "columns": ["lat", "lon"],
                    "params": {},
                    "start_index": 5400,
                    "affected_producers": ["app-v4.1"],
                },
            ],
        },
        {
            "id": "conc_ord_same_col_diff_exp",
            "dataset": "orders",
            "seed": 45003,
            "description": "Concurrent same column: price x100 on app-v4.2 AND price /100 on web.",
            "legs": [
                {
                    "family": "scale_pow10",
                    "columns": ["price"],
                    "params": {"exponent": 2},
                    "start_index": 5300,
                    "affected_producers": ["app-v4.2"],
                },
                {
                    "family": "scale_pow10",
                    "columns": ["price"],
                    "params": {"exponent": -2},
                    "start_index": 5400,
                    "affected_producers": ["web"],
                },
            ],
        },
        {
            "id": "conc_tlc_fare_v2_and_tz_v1",
            "dataset": "nyc_tlc",
            "seed": 45004,
            "description": "Concurrent: fare x100 on vendor-2 AND pickup_ts IST shift on vendor-1.",
            "legs": [
                {
                    "family": "scale_pow10",
                    "columns": ["fare_amount"],
                    "params": {"exponent": 2},
                    "start_index": 5300,
                    "affected_producers": ["vendor-2"],
                },
                {
                    "family": "timezone_offset",
                    "columns": ["pickup_ts"],
                    "params": {"offset_seconds": 19800},
                    "start_index": 5500,
                    "affected_producers": ["vendor-1"],
                },
            ],
        },
        {
            "id": "conc_tlc_fare_and_tip_same_vendor",
            "dataset": "nyc_tlc",
            "seed": 45005,
            "description": "Concurrent same producer: fare x100 AND tip /100 on vendor-1.",
            "legs": [
                {
                    "family": "scale_pow10",
                    "columns": ["fare_amount"],
                    "params": {"exponent": 2},
                    "start_index": 5300,
                    "affected_producers": ["vendor-1"],
                },
                {
                    "family": "scale_pow10",
                    "columns": ["tip_amount"],
                    "params": {"exponent": -2},
                    "start_index": 5300,
                    "affected_producers": ["vendor-1"],
                },
            ],
        },
        {
            "id": "conc_lab_temp_m1_and_volt_m45",
            "dataset": "intel_lab",
            "seed": 45006,
            "description": "Concurrent dev: temp °C->°F on mote-1 AND voltage x1000 on mote-45.",
            "legs": [
                {
                    "family": "affine_unit",
                    "columns": ["temperature"],
                    "params": {"preset": "c_to_f"},
                    "start_index": 5500,
                    "affected_producers": ["mote-1"],
                },
                {
                    "family": "scale_pow10",
                    "columns": ["voltage"],
                    "params": {"exponent": 3},
                    "start_index": 5500,
                    "affected_producers": ["mote-45"],
                },
            ],
        },
    ]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for sc in build_concurrent_scenarios():
        (OUT_DIR / f"{sc['id']}.yaml").write_text(
            yaml.safe_dump(sc, sort_keys=False), encoding="utf-8"
        )
    print(f"Wrote 6 concurrent dev scenarios -> {OUT_DIR}")


if __name__ == "__main__":
    main()
