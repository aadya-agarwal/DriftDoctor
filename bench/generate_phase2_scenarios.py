"""Generate 64 dev scenarios (orders + nyc_tlc only) and 20 disjoint held-out eval scenarios."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEV_DIR = Path(__file__).parent / "scenarios" / "dev"
EVAL_DIR = Path(__file__).parent / "scenarios" / "eval_phase2_v1"


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def build_dev_scenarios() -> list[dict[str, Any]]:
    """Build 64 dev scenarios strictly on `orders` and `nyc_tlc` (zero intel_lab)."""
    scenarios: list[dict[str, Any]] = []
    seed = 1000

    # 1. orders scale_pow10 (16 scenarios: varied exponents, producers, headerless, ramp)
    for exp in (-2, -1, 1, 2, 3):
        for prod, strip, frac in [
            (["app-v4.2"], False, None),
            (["web"], False, None),
            (None, True, 0.30),
        ]:
            seed += 1
            sid = f"dev_ord_scale_e{exp}_{'mix' if strip else prod[0].replace('.', '')}"
            scenarios.append(
                {
                    "id": sid,
                    "dataset": "orders",
                    "kind": "corruption",
                    "family": "scale_pow10",
                    "columns": ["price"],
                    "params": {"exponent": exp},
                    "start_index": 5200 + (seed % 900),
                    "affected_producers": prod,
                    "affected_fraction": frac,
                    "shape": "step",
                    "strip_producer_header": strip,
                    "allowlisted": False,
                    "expected_action": "heal",
                    "seed": seed,
                    "description": f"Dev scale_pow10 exponent={exp} on orders.price",
                }
            )
    # Extra x100 with higher fraction
    seed += 1
    scenarios.append(
        {
            "id": "dev_ord_scale_e2_mix50",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 2},
            "start_index": 5800,
            "affected_fraction": 0.50,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": seed,
            "description": "Dev headerless 50% x100 on orders.price",
        }
    )

    # 2. orders fraction_percent (8 scenarios, both directions)
    for direction in ("to_fraction", "to_percent"):
        for prod, strip, frac in [
            (["app-v4.2"], False, None),
            (["app-v4.1"], False, None),
            (["web"], False, None),
            (None, True, 0.35),
        ]:
            seed += 1
            tag = "mix" if strip else prod[0].replace(".", "")
            scenarios.append(
                {
                    "id": f"dev_ord_pct_{direction}_{tag}",
                    "dataset": "orders",
                    "kind": "corruption",
                    "family": "fraction_percent",
                    "columns": ["discount_pct"],
                    "params": {"direction": direction},
                    "start_index": 5100 + (seed % 800),
                    "affected_producers": prod,
                    "affected_fraction": frac,
                    "shape": "step",
                    "strip_producer_header": strip,
                    "allowlisted": False,
                    "expected_action": "heal",
                    "seed": seed,
                    "description": f"Dev fraction_percent {direction} on orders.discount_pct",
                }
            )

    # 3. orders lat_lon_swap (4 scenarios)
    for prod in (["app-v4.2"], ["app-v4.1"], ["web"], ["app-v4.2", "web"]):
        seed += 1
        tag = "_".join(p.replace(".", "") for p in prod)
        scenarios.append(
            {
                "id": f"dev_ord_swap_{tag}",
                "dataset": "orders",
                "kind": "corruption",
                "family": "lat_lon_swap",
                "columns": ["lat", "lon"],
                "params": {},
                "start_index": 5300 + (seed % 700),
                "affected_producers": prod,
                "shape": "step",
                "strip_producer_header": False,
                "allowlisted": False,
                "expected_action": "heal",
                "seed": seed,
                "description": f"Dev lat_lon_swap on orders ({tag})",
            }
        )

    # 4. nyc_tlc scale_pow10 (8 scenarios)
    for col in ("fare_amount", "tip_amount"):
        for exp in (1, 2, 3, -2):
            seed += 1
            scenarios.append(
                {
                    "id": f"dev_tlc_{col}_e{exp}",
                    "dataset": "nyc_tlc",
                    "kind": "corruption",
                    "family": "scale_pow10",
                    "columns": [col],
                    "params": {"exponent": exp},
                    "start_index": 5000 + (seed % 600),
                    "affected_producers": ["vendor-2"],
                    "shape": "step",
                    "strip_producer_header": False,
                    "allowlisted": False,
                    "expected_action": "heal",
                    "seed": seed,
                    "description": f"Dev scale_pow10 exponent={exp} on nyc_tlc.{col}",
                }
            )

    # 5. nyc_tlc timestamp_unit (4 scenarios)
    for to_unit in ("ms", "us"):
        for prod in (["vendor-1"], ["vendor-2"]):
            seed += 1
            scenarios.append(
                {
                    "id": f"dev_tlc_ts_{to_unit}_{prod[0]}",
                    "dataset": "nyc_tlc",
                    "kind": "corruption",
                    "family": "timestamp_unit",
                    "columns": ["pickup_ts"],
                    "params": {"from_unit": "s", "to_unit": to_unit},
                    "start_index": 5000 + (seed % 700),
                    "affected_producers": prod,
                    "shape": "step",
                    "strip_producer_header": False,
                    "allowlisted": False,
                    "expected_action": "heal",
                    "seed": seed,
                    "description": f"Dev timestamp_unit s->{to_unit} on nyc_tlc.pickup_ts",
                }
            )

    # 6. nyc_tlc timezone_offset (8 scenarios)
    for offset in (-28800, -18000, 19800, 32400):
        for prod in (["vendor-1"], ["vendor-2"]):
            seed += 1
            scenarios.append(
                {
                    "id": f"dev_tlc_tz_{offset}_{prod[0]}",
                    "dataset": "nyc_tlc",
                    "kind": "corruption",
                    "family": "timezone_offset",
                    "columns": ["pickup_ts"],
                    "params": {"offset_seconds": offset},
                    "start_index": 5000 + (seed % 600),
                    "affected_producers": prod,
                    "shape": "step",
                    "strip_producer_header": False,
                    "allowlisted": False,
                    "expected_action": "heal",
                    "seed": seed,
                    "description": f"Dev timezone_offset {offset}s on nyc_tlc.pickup_ts",
                }
            )

    # 7. Genuine changes on orders & nyc_tlc (16 scenarios)
    for delta in (0.10, 0.20, 0.30, 0.40):
        seed += 1
        scenarios.append(
            {
                "id": f"dev_ord_gen_ramp_{int(delta * 100)}",
                "dataset": "orders",
                "kind": "genuine_change",
                "family": "gradual_ramp",
                "columns": ["price"],
                "params": {"max_delta_pct": delta},
                "start_index": 5000 + (seed % 600),
                "shape": "ramp",
                "strip_producer_header": False,
                "allowlisted": False,
                "expected_action": "accept",
                "seed": seed,
                "description": f"Dev genuine gradual ramp +{int(delta * 100)}% on orders.price",
            }
        )
    for factor in (1.08, 1.15, 1.25, 1.50):
        seed += 1
        scenarios.append(
            {
                "id": f"dev_tlc_gen_step_{int(factor * 100)}",
                "dataset": "nyc_tlc",
                "kind": "genuine_change",
                "family": "allowlisted_step",
                "columns": ["fare_amount"],
                "params": {"factor": factor},
                "start_index": 5100 + (seed % 600),
                "shape": "step",
                "strip_producer_header": False,
                "allowlisted": True,
                "expected_action": "accept",
                "seed": seed,
                "description": f"Dev allowlisted fare step x{factor}",
            }
        )
    for amp in (0.10, 0.15, 0.20, 0.25):
        seed += 1
        scenarios.append(
            {
                "id": f"dev_ord_gen_season_{int(amp * 100)}",
                "dataset": "orders",
                "kind": "genuine_change",
                "family": "seasonal_cycle",
                "columns": ["price"],
                "params": {"amplitude": amp, "period_records": 1000, "mode": "multiplicative"},
                "start_index": 5200,
                "shape": "step",
                "strip_producer_header": False,
                "allowlisted": False,
                "expected_action": "accept",
                "seed": seed,
                "description": f"Dev genuine seasonal cycle amp={amp}",
            }
        )
    for factor in (1.12, 1.22, 1.35, 1.45):
        seed += 1
        scenarios.append(
            {
                "id": f"dev_ord_gen_newprod_{int(factor * 100)}",
                "dataset": "orders",
                "kind": "genuine_change",
                "family": "new_producer_shift",
                "columns": ["price"],
                "params": {"factor": factor},
                "start_index": 5500,
                "affected_producers": ["web"],
                "shape": "step",
                "strip_producer_header": False,
                "allowlisted": True,
                "expected_action": "accept",
                "seed": seed,
                "description": f"Dev genuine new-producer shift x{factor} on web",
            }
        )

    assert len(scenarios) == 64
    return scenarios


def build_heldout_eval_scenarios() -> list[dict[str, Any]]:
    """Build 20 held-out eval scenarios (15 seen orders/nyc_tlc + 5 unseen intel_lab)."""
    return [
        # --- Seen: orders (10 scenarios, including x100 ambiguity both ways & R2) ---
        {
            "id": "eval_ord_currency_x100",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 2},
            "start_index": 6000,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9001,
            "description": "x100 ambiguity test (currency): price sent in paise (scale_pow10).",
        },
        {
            "id": "eval_ord_currency_x1000",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 3},
            "start_index": 6100,
            "affected_producers": ["app-v4.1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9002,
            "description": "Currency scaled x1000 on orders.price.",
        },
        {
            "id": "eval_ord_discount_to_fraction",
            "dataset": "orders",
            "kind": "corruption",
            "family": "fraction_percent",
            "columns": ["discount_pct"],
            "params": {"direction": "to_fraction"},
            "start_index": 6000,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9003,
            "description": "Percent sent as 0-1 fraction on orders.discount_pct.",
        },
        {
            "id": "eval_ord_discount_to_percent",
            "dataset": "orders",
            "kind": "corruption",
            "family": "fraction_percent",
            "columns": ["discount_pct"],
            "params": {"direction": "to_percent"},
            "start_index": 6000,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9004,
            "description": "x100 ambiguity test (percent): discount_pct x100 (to_percent).",
        },
        {
            "id": "eval_ord_lat_lon_swap",
            "dataset": "orders",
            "kind": "corruption",
            "family": "lat_lon_swap",
            "columns": ["lat", "lon"],
            "params": {},
            "start_index": 6000,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9005,
            "description": "Swapped lat/lon coordinates on orders.",
        },
        {
            "id": "eval_ord_headerless_x100",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 2},
            "start_index": 6000,
            "affected_fraction": 0.30,
            "shape": "step",
            "strip_producer_header": True,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9006,
            "description": "Headerless 30% mixed-stream x100 corruption (region preserved).",
        },
        {
            "id": "eval_ord_corrupted_history_x100",
            "dataset": "orders",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["price"],
            "params": {"exponent": 2},
            "start_index": 6000,
            "affected_producers": ["app-v4.2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9007,
            "description": "R2 test: past corruption window injected in history [1000, 2000).",
            "corrupted_history_window": [1000, 2000],
        },
        {
            "id": "eval_ord_genuine_ramp",
            "dataset": "orders",
            "kind": "genuine_change",
            "family": "gradual_ramp",
            "columns": ["price"],
            "params": {"max_delta_pct": 0.28},
            "start_index": 5500,
            "shape": "ramp",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 9008,
            "description": "R6 test: genuine gradual +28% price ramp across all producers.",
        },
        {
            "id": "eval_ord_genuine_allowlisted",
            "dataset": "orders",
            "kind": "genuine_change",
            "family": "allowlisted_step",
            "columns": ["price"],
            "params": {"factor": 1.18},
            "start_index": 5500,
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": True,
            "expected_action": "accept",
            "seed": 9009,
            "description": "R6 test: allowlisted +18% catalog repricing across all producers.",
        },
        {
            "id": "eval_ord_genuine_new_producer",
            "dataset": "orders",
            "kind": "genuine_change",
            "family": "new_producer_shift",
            "columns": ["price"],
            "params": {"factor": 1.15},
            "start_index": 6000,
            "affected_producers": ["web"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": True,
            "expected_action": "accept",
            "seed": 9010,
            "description": "R6 test: valid +15% basket distribution shift on web.",
        },
        # --- Seen: nyc_tlc (5 scenarios, including 2 timezone_offset tests) ---
        {
            "id": "eval_tlc_fare_x100",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["fare_amount"],
            "params": {"exponent": 2},
            "start_index": 5500,
            "affected_producers": ["vendor-2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9011,
            "description": "NYC TLC fare_amount sent in cents (x100) by vendor-2.",
        },
        {
            "id": "eval_tlc_ts_ms",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "timestamp_unit",
            "columns": ["pickup_ts"],
            "params": {"from_unit": "s", "to_unit": "ms"},
            "start_index": 5500,
            "affected_producers": ["vendor-2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9012,
            "description": "NYC TLC pickup_ts emitted in ms instead of s by vendor-2.",
        },
        {
            "id": "eval_tlc_ts_us",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "timestamp_unit",
            "columns": ["pickup_ts"],
            "params": {"from_unit": "s", "to_unit": "us"},
            "start_index": 5500,
            "affected_producers": ["vendor-1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9013,
            "description": "NYC TLC pickup_ts emitted in microseconds instead of seconds.",
        },
        {
            "id": "eval_tlc_tz_ist",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "timezone_offset",
            "columns": ["pickup_ts"],
            "params": {"offset_seconds": 19800},
            "start_index": 5500,
            "affected_producers": ["vendor-1"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9014,
            "description": "TZ test: NYC TLC pickup_ts shifted +05:30 (IST).",
        },
        {
            "id": "eval_tlc_tz_est",
            "dataset": "nyc_tlc",
            "kind": "corruption",
            "family": "timezone_offset",
            "columns": ["pickup_ts"],
            "params": {"offset_seconds": -18000},
            "start_index": 5500,
            "affected_producers": ["vendor-2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9015,
            "description": "TZ test: NYC TLC pickup_ts shifted -05:00 (EST).",
        },
        # --- Unseen: intel_lab (5 scenarios — ZERO intel_lab in dev/) ---
        {
            "id": "eval_lab_temp_c_to_f",
            "dataset": "intel_lab",
            "kind": "corruption",
            "family": "affine_unit",
            "columns": ["temperature"],
            "params": {"preset": "c_to_f"},
            "start_index": 5500,
            "affected_producers": ["mote-1", "mote-2"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9016,
            "description": "Unseen dataset: Intel Lab temperature °C -> °F on mote-1, mote-2.",
        },
        {
            "id": "eval_lab_temp_c_to_k",
            "dataset": "intel_lab",
            "kind": "corruption",
            "family": "affine_unit",
            "columns": ["temperature"],
            "params": {"preset": "c_to_k"},
            "start_index": 5500,
            "affected_producers": ["mote-7", "mote-18"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9017,
            "description": "Unseen dataset: Intel Lab temperature °C -> K on mote-7, mote-18.",
        },
        {
            "id": "eval_lab_humidity_to_fraction",
            "dataset": "intel_lab",
            "kind": "corruption",
            "family": "fraction_percent",
            "columns": ["humidity"],
            "params": {"direction": "to_fraction"},
            "start_index": 5500,
            "affected_producers": ["mote-21", "mote-22"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9018,
            "description": "Unseen dataset: Intel Lab humidity % -> 0-1 fraction.",
        },
        {
            "id": "eval_lab_voltage_x1000",
            "dataset": "intel_lab",
            "kind": "corruption",
            "family": "scale_pow10",
            "columns": ["voltage"],
            "params": {"exponent": 3},
            "start_index": 5500,
            "affected_producers": ["mote-45", "mote-48"],
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "heal",
            "seed": 9019,
            "description": "Unseen dataset: Intel Lab voltage V -> mV (x1000).",
        },
        {
            "id": "eval_lab_genuine_seasonal",
            "dataset": "intel_lab",
            "kind": "genuine_change",
            "family": "seasonal_cycle",
            "columns": ["temperature"],
            "params": {"amplitude": 1.5, "period_records": 2000, "mode": "additive"},
            "start_index": 5500,
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept",
            "seed": 9020,
            "description": "Unseen dataset (R6): genuine daily temperature cycle across all motes.",
        },
    ]


def main() -> None:
    dev = build_dev_scenarios()
    for sc in dev:
        _write_yaml(DEV_DIR / f"{sc['id']}.yaml", sc)
    heldout = build_heldout_eval_scenarios()
    for sc in heldout:
        _write_yaml(EVAL_DIR / f"{sc['id']}.yaml", sc)
    print(f"Wrote {len(dev)} dev scenarios -> {DEV_DIR}")
    print(f"Wrote {len(heldout)} held-out eval scenarios -> {EVAL_DIR}")


if __name__ == "__main__":
    main()
