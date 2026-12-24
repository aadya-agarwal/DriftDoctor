"""Generate frozen `bench/scenarios/eval_posthoc/` (64 scenarios, Phase 5.1 post-hoc).

MUST be generated and committed BEFORE any Phase 5.1 code changes.
Uses brand-new seeds (80001–80064) and genuinely unseen 2023 weather data
(`city-tokyo`, `city-sydney`, `city-chicago`), recording SHA-256 checksums for every
YAML file AND the 2023 weather parquet in `FREEZE_MANIFEST.json`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

OUT_DIR = Path(__file__).parent / "scenarios" / "eval_posthoc"
WEATHER_2023_PATH = Path("data/open_meteo/weather_multicity_2023-01-01_2023-12-31.parquet")


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def build_eval_posthoc() -> list[dict[str, Any]]:
    scenarios: list[dict[str, Any]] = []
    seed = 80001

    def add(**kwargs: Any) -> None:
        nonlocal seed
        sc = {
            "shape": "step",
            "strip_producer_header": False,
            "allowlisted": False,
            "expected_action": "accept" if kwargs["kind"] == "genuine_change" else "heal",
            "seed": seed,
            **kwargs,
        }
        seed += 1
        scenarios.append(sc)

    # --- ORDERS (18 scenarios: 13 corruptions + 5 genuine) ---
    add(
        id="ph_ord_total_x100_v42",
        dataset="orders",
        kind="corruption",
        family="scale_pow10",
        columns=["total"],
        params={"exponent": 2},
        start_index=5350,
        affected_producers=["app-v4.2"],
    )
    add(
        id="ph_ord_price_em2_web",
        dataset="orders",
        kind="corruption",
        family="scale_pow10",
        columns=["price"],
        params={"exponent": -2},
        start_index=5450,
        affected_producers=["web"],
    )
    add(
        id="ph_ord_disc_to_frac_v41",
        dataset="orders",
        kind="corruption",
        family="fraction_percent",
        columns=["discount_pct"],
        params={"direction": "to_fraction"},
        start_index=5550,
        affected_producers=["app-v4.1"],
    )
    add(
        id="ph_ord_disc_to_pct_hdrless",
        dataset="orders",
        kind="corruption",
        family="fraction_percent",
        columns=["discount_pct"],
        params={"direction": "to_percent"},
        start_index=5600,
        affected_fraction=0.30,
        strip_producer_header=True,
    )
    add(
        id="ph_ord_swap_latlon_web",
        dataset="orders",
        kind="corruption",
        family="lat_lon_swap",
        columns=["lat", "lon"],
        params={},
        start_index=5400,
        affected_producers=["web"],
    )
    add(
        id="ph_ord_linscale_step_v42",
        dataset="orders",
        kind="corruption",
        family="linear_scale",
        columns=["price"],
        params={"slope": 1.85, "intercept": 40.0},
        start_index=5300,
        affected_producers=["app-v4.2"],
    )
    add(
        id="ph_ord_linscale_fx_web",
        dataset="orders",
        kind="corruption",
        family="linear_scale",
        columns=["total"],
        params={"slope": 0.621371, "intercept": 0.0},
        start_index=5500,
        affected_producers=["web"],
    )
    add(
        id="ph_ord_signflip_total_v42",
        dataset="orders",
        kind="corruption",
        family="sign_flip",
        columns=["total"],
        params={},
        start_index=5400,
        affected_producers=["app-v4.2"],
    )
    add(
        id="ph_ord_signflip_hdrless_35",
        dataset="orders",
        kind="corruption",
        family="sign_flip",
        columns=["price"],
        params={},
        start_index=5500,
        affected_fraction=0.35,
        strip_producer_header=True,
    )
    add(
        id="ph_ord_sentinel_m999_v41",
        dataset="orders",
        kind="corruption",
        family="sentinel_injection",
        columns=["price"],
        params={"sentinel_value": -999.0, "injection_fraction": 0.35, "seed": 80010},
        start_index=5300,
        affected_producers=["app-v4.1"],
        expected_action="quarantine",
    )
    add(
        id="ph_ord_catremap_curr_v42",
        dataset="orders",
        kind="corruption",
        family="category_remap",
        columns=["currency"],
        params={"mapping": {"INR": "RS", "USD": "US$"}},
        start_index=5400,
        affected_producers=["app-v4.2"],
        expected_action="quarantine",
    )
    add(
        id="ph_ord_trunc_price_v42",
        dataset="orders",
        kind="corruption",
        family="truncation_rounding",
        columns=["price"],
        params={"decimals": 0, "mode": "truncate"},
        start_index=5450,
        affected_producers=["app-v4.2"],
        expected_action="quarantine",
    )
    add(
        id="ph_ord_hdrless_price_x100",
        dataset="orders",
        kind="corruption",
        family="scale_pow10",
        columns=["price"],
        params={"exponent": 2},
        start_index=5650,
        affected_fraction=0.25,
        strip_producer_header=True,
    )
    # Orders genuine (5)
    add(
        id="ph_ord_gen_ramp_price_25",
        dataset="orders",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["price"],
        params={"max_delta_pct": 0.25},
        start_index=5300,
        shape="ramp",
    )
    add(
        id="ph_ord_gen_season_total",
        dataset="orders",
        kind="genuine_change",
        family="seasonal_cycle",
        columns=["total"],
        params={"amplitude": 0.18, "period_records": 2000, "mode": "multiplicative"},
        start_index=5400,
    )
    add(
        id="ph_ord_gen_refunds_total",
        dataset="orders",
        kind="genuine_change",
        family="genuine_refunds",
        columns=["total"],
        params={"refund_fraction": 0.10, "seed": 80016},
        start_index=5450,
    )
    add(
        id="ph_ord_gen_catadd_currency",
        dataset="orders",
        kind="genuine_change",
        family="genuine_category_addition",
        columns=["currency"],
        params={"new_value": "CAD", "add_fraction": 0.12, "seed": 80017},
        start_index=5500,
        allowlisted=True,
    )
    add(
        id="ph_ord_gen_holiday_price",
        dataset="orders",
        kind="genuine_change",
        family="holiday_spike",
        columns=["price"],
        params={"factor": 1.28},
        start_index=5500,
        duration_records=1000,
        allowlisted=True,
    )

    # --- NYC_TLC (16 scenarios: 12 corruptions + 4 genuine) ---
    add(
        id="ph_tlc_fare_x100_v2",
        dataset="nyc_tlc",
        kind="corruption",
        family="scale_pow10",
        columns=["fare_amount"],
        params={"exponent": 2},
        start_index=5350,
        affected_producers=["vendor-2"],
    )
    add(
        id="ph_tlc_tip_em2_v1",
        dataset="nyc_tlc",
        kind="corruption",
        family="scale_pow10",
        columns=["tip_amount"],
        params={"exponent": -2},
        start_index=5450,
        affected_producers=["vendor-1"],
    )
    add(
        id="ph_tlc_total_x100_v1",
        dataset="nyc_tlc",
        kind="corruption",
        family="scale_pow10",
        columns=["total_amount"],
        params={"exponent": 2},
        start_index=5500,
        affected_producers=["vendor-1"],
    )
    add(
        id="ph_tlc_ts_ms_v2",
        dataset="nyc_tlc",
        kind="corruption",
        family="timestamp_unit",
        columns=["pickup_ts"],
        params={"from_unit": "s", "to_unit": "ms"},
        start_index=5400,
        affected_producers=["vendor-2"],
    )
    add(
        id="ph_tlc_tz_est_v1",
        dataset="nyc_tlc",
        kind="corruption",
        family="timezone_offset",
        columns=["pickup_ts"],
        params={"offset_seconds": -18000},
        start_index=5400,
        affected_producers=["vendor-1"],
    )
    add(
        id="ph_tlc_tz_ist_v2",
        dataset="nyc_tlc",
        kind="corruption",
        family="timezone_offset",
        columns=["pickup_ts"],
        params={"offset_seconds": 19800},
        start_index=5500,
        affected_producers=["vendor-2"],
    )
    add(
        id="ph_tlc_dist_mi_to_km_v1",
        dataset="nyc_tlc",
        kind="corruption",
        family="linear_scale",
        columns=["trip_distance"],
        params={"slope": 1.609344, "intercept": 0.0},
        start_index=5400,
        affected_producers=["vendor-1"],
    )
    add(
        id="ph_tlc_fare_linscale_v2",
        dataset="nyc_tlc",
        kind="corruption",
        family="linear_scale",
        columns=["fare_amount"],
        params={"slope": 2.40, "intercept": 6.0},
        start_index=5500,
        affected_producers=["vendor-2"],
    )
    add(
        id="ph_tlc_sentinel_9999_v1",
        dataset="nyc_tlc",
        kind="corruption",
        family="sentinel_injection",
        columns=["fare_amount"],
        params={"sentinel_value": 9999.0, "injection_fraction": 0.30, "seed": 80027},
        start_index=5450,
        affected_producers=["vendor-1"],
        expected_action="quarantine",
    )
    add(
        id="ph_tlc_catremap_pay_v2",
        dataset="nyc_tlc",
        kind="corruption",
        family="category_remap",
        columns=["payment_type"],
        params={"mapping": {1: 91, 2: 92}},
        start_index=5400,
        affected_producers=["vendor-2"],
        expected_action="quarantine",
    )
    add(
        id="ph_tlc_round_fare_v1",
        dataset="nyc_tlc",
        kind="corruption",
        family="truncation_rounding",
        columns=["fare_amount"],
        params={"decimals": 0, "mode": "round"},
        start_index=5450,
        affected_producers=["vendor-1"],
        expected_action="quarantine",
    )
    add(
        id="ph_tlc_hdrless_fare_x100",
        dataset="nyc_tlc",
        kind="corruption",
        family="scale_pow10",
        columns=["fare_amount"],
        params={"exponent": 2},
        start_index=5550,
        affected_fraction=0.35,
        strip_producer_header=True,
    )
    # NYC TLC genuine (4)
    add(
        id="ph_tlc_gen_ramp_fare_22",
        dataset="nyc_tlc",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["fare_amount"],
        params={"max_delta_pct": 0.22},
        start_index=5300,
        shape="ramp",
    )
    add(
        id="ph_tlc_gen_ramp_dist_18",
        dataset="nyc_tlc",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["trip_distance"],
        params={"max_delta_pct": 0.18},
        start_index=5400,
        shape="ramp",
    )
    add(
        id="ph_tlc_gen_holiday_fare",
        dataset="nyc_tlc",
        kind="genuine_change",
        family="holiday_spike",
        columns=["fare_amount"],
        params={"factor": 1.32},
        start_index=5500,
        duration_records=1000,
        allowlisted=True,
    )
    add(
        id="ph_tlc_gen_zero_tip",
        dataset="nyc_tlc",
        kind="genuine_change",
        family="genuine_zero_spike",
        columns=["tip_amount"],
        params={"zero_fraction": 0.30, "seed": 80034},
        start_index=5500,
    )

    # --- INTEL_LAB (16 scenarios: 12 corruptions + 4 genuine) ---
    add(
        id="ph_lab_temp_c2f_m10",
        dataset="intel_lab",
        kind="corruption",
        family="affine_unit",
        columns=["temperature"],
        params={"preset": "c_to_f"},
        start_index=5600,
        affected_producers=["mote-10", "mote-20"],
    )
    add(
        id="ph_lab_temp_c2k_m24",
        dataset="intel_lab",
        kind="corruption",
        family="affine_unit",
        columns=["temperature"],
        params={"preset": "c_to_k"},
        start_index=5700,
        affected_producers=["mote-24"],
    )
    add(
        id="ph_lab_hum_frac_m31",
        dataset="intel_lab",
        kind="corruption",
        family="fraction_percent",
        columns=["humidity"],
        params={"direction": "to_fraction"},
        start_index=5600,
        affected_producers=["mote-31"],
    )
    add(
        id="ph_lab_volt_x1000_m40",
        dataset="intel_lab",
        kind="corruption",
        family="scale_pow10",
        columns=["voltage"],
        params={"exponent": 3},
        start_index=5600,
        affected_producers=["mote-40"],
    )
    add(
        id="ph_lab_light_x100_m4",
        dataset="intel_lab",
        kind="corruption",
        family="scale_pow10",
        columns=["light"],
        params={"exponent": 2},
        start_index=5600,
        affected_producers=["mote-4", "mote-9"],
    )
    add(
        id="ph_lab_hdrless_volt_x1000",
        dataset="intel_lab",
        kind="corruption",
        family="scale_pow10",
        columns=["voltage"],
        params={"exponent": 3},
        start_index=5600,
        affected_fraction=0.30,
        strip_producer_header=True,
    )
    add(
        id="ph_lab_linscale_temp_m25",
        dataset="intel_lab",
        kind="corruption",
        family="linear_scale",
        columns=["temperature"],
        params={"slope": 1.65, "intercept": 10.0},
        start_index=5600,
        affected_producers=["mote-25"],
    )
    add(
        id="ph_lab_linscale_hum_m26",
        dataset="intel_lab",
        kind="corruption",
        family="linear_scale",
        columns=["humidity"],
        params={"slope": 0.55, "intercept": 2.0},
        start_index=5600,
        affected_producers=["mote-26"],
    )
    add(
        id="ph_lab_signflip_temp_m46",
        dataset="intel_lab",
        kind="corruption",
        family="sign_flip",
        columns=["temperature"],
        params={},
        start_index=5600,
        affected_producers=["mote-46"],
    )
    add(
        id="ph_lab_sentinel_m999_m47",
        dataset="intel_lab",
        kind="corruption",
        family="sentinel_injection",
        columns=["temperature"],
        params={"sentinel_value": -999.0, "injection_fraction": 0.40, "seed": 80044},
        start_index=5600,
        affected_producers=["mote-47"],
        expected_action="quarantine",
    )
    add(
        id="ph_lab_trunc_volt_m51",
        dataset="intel_lab",
        kind="corruption",
        family="truncation_rounding",
        columns=["voltage"],
        params={"decimals": 1, "mode": "truncate"},
        start_index=5600,
        affected_producers=["mote-51"],
        expected_action="quarantine",
    )
    add(
        id="ph_lab_hdrless_temp_c2k",
        dataset="intel_lab",
        kind="corruption",
        family="affine_unit",
        columns=["temperature"],
        params={"preset": "c_to_k"},
        start_index=5700,
        affected_fraction=0.35,
        strip_producer_header=True,
    )
    # Intel Lab genuine (4)
    add(
        id="ph_lab_gen_season_temp",
        dataset="intel_lab",
        kind="genuine_change",
        family="seasonal_cycle",
        columns=["temperature"],
        params={"amplitude": 2.0, "period_records": 3000, "mode": "additive"},
        start_index=5500,
    )
    add(
        id="ph_lab_gen_ramp_hum",
        dataset="intel_lab",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["humidity"],
        params={"max_delta_pct": 0.18},
        start_index=5600,
        shape="ramp",
    )
    add(
        id="ph_lab_gen_ramp_temp",
        dataset="intel_lab",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["temperature"],
        params={"max_delta_pct": 0.12},
        start_index=5700,
        shape="ramp",
    )
    add(
        id="ph_lab_gen_diurnal_light",
        dataset="intel_lab",
        kind="genuine_change",
        family="seasonal_cycle",
        columns=["light"],
        params={"amplitude": 0.15, "period_records": 2500, "mode": "multiplicative"},
        start_index=5600,
    )

    # --- OPEN_METEO 2023 UNSEEN CITIES (14 scenarios: 10 corruptions + 4 genuine) ---
    wx_extra = {"weather_parquet": str(WEATHER_2023_PATH)}
    add(
        id="ph_wx_temp_c2f_tokyo",
        dataset="open_meteo",
        kind="corruption",
        family="affine_unit",
        columns=["temperature_2m"],
        params={"preset": "c_to_f"},
        start_index=6000,
        affected_producers=["city-tokyo"],
        **wx_extra,
    )
    add(
        id="ph_wx_temp_c2k_sydney",
        dataset="open_meteo",
        kind="corruption",
        family="affine_unit",
        columns=["temperature_2m"],
        params={"preset": "c_to_k"},
        start_index=6500,
        affected_producers=["city-sydney"],
        **wx_extra,
    )
    add(
        id="ph_wx_press_x100_chicago",
        dataset="open_meteo",
        kind="corruption",
        family="scale_pow10",
        columns=["surface_pressure"],
        params={"exponent": 2},
        start_index=7000,
        affected_producers=["city-chicago"],
        **wx_extra,
    )
    add(
        id="ph_wx_wind_kmh_mph_tokyo",
        dataset="open_meteo",
        kind="corruption",
        family="linear_scale",
        columns=["wind_speed_10m"],
        params={"slope": 0.621371, "intercept": 0.0},
        start_index=7200,
        affected_producers=["city-tokyo"],
        **wx_extra,
    )
    add(
        id="ph_wx_wind_ms_sydney",
        dataset="open_meteo",
        kind="corruption",
        family="linear_scale",
        columns=["wind_speed_10m"],
        params={"slope": 0.277778, "intercept": 0.0},
        start_index=7400,
        affected_producers=["city-sydney"],
        **wx_extra,
    )
    add(
        id="ph_wx_press_lin_chicago",
        dataset="open_meteo",
        kind="corruption",
        family="linear_scale",
        columns=["surface_pressure"],
        params={"slope": 1.35, "intercept": 100.0},
        start_index=7600,
        affected_producers=["city-chicago"],
        **wx_extra,
    )
    add(
        id="ph_wx_sentinel_m999_tokyo",
        dataset="open_meteo",
        kind="corruption",
        family="sentinel_injection",
        columns=["wind_speed_10m"],
        params={"sentinel_value": -999.0, "injection_fraction": 0.35, "seed": 80057},
        start_index=8000,
        affected_producers=["city-tokyo"],
        expected_action="quarantine",
        **wx_extra,
    )
    add(
        id="ph_wx_trunc_temp_sydney",
        dataset="open_meteo",
        kind="corruption",
        family="truncation_rounding",
        columns=["temperature_2m"],
        params={"decimals": 0, "mode": "truncate"},
        start_index=8200,
        affected_producers=["city-sydney"],
        expected_action="quarantine",
        **wx_extra,
    )
    add(
        id="ph_wx_signflip_press_chi",
        dataset="open_meteo",
        kind="corruption",
        family="sign_flip",
        columns=["surface_pressure"],
        params={},
        start_index=8500,
        affected_producers=["city-chicago"],
        **wx_extra,
    )
    add(
        id="ph_wx_hdrless_press_x100",
        dataset="open_meteo",
        kind="corruption",
        family="scale_pow10",
        columns=["surface_pressure"],
        params={"exponent": 2},
        start_index=9000,
        affected_fraction=0.30,
        strip_producer_header=True,
        **wx_extra,
    )
    # Weather genuine (4)
    add(
        id="ph_wx_gen_season_temp",
        dataset="open_meteo",
        kind="genuine_change",
        family="seasonal_cycle",
        columns=["temperature_2m"],
        params={"amplitude": 3.5, "period_records": 4380, "mode": "additive"},
        start_index=6000,
        **wx_extra,
    )
    add(
        id="ph_wx_gen_warming_ramp",
        dataset="open_meteo",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["temperature_2m"],
        params={"max_delta_pct": 0.15},
        start_index=7000,
        shape="ramp",
        **wx_extra,
    )
    add(
        id="ph_wx_gen_calm_wind",
        dataset="open_meteo",
        kind="genuine_change",
        family="genuine_zero_spike",
        columns=["wind_speed_10m"],
        params={"zero_fraction": 0.25, "seed": 80063},
        start_index=8000,
        **wx_extra,
    )
    add(
        id="ph_wx_gen_press_season",
        dataset="open_meteo",
        kind="genuine_change",
        family="seasonal_cycle",
        columns=["surface_pressure"],
        params={"amplitude": 8.0, "period_records": 4000, "mode": "additive"},
        start_index=6500,
        **wx_extra,
    )

    # --- ADVERSARIAL (6: 3 all-producer non-standard linear_scale + 3 near-constant genuine) ---
    add(
        id="ph_adv_ord_price_fx_inr_usd_all",
        dataset="orders",
        kind="corruption",
        family="linear_scale",
        columns=["price"],
        params={"slope": 0.012, "intercept": 0.0},
        start_index=5400,
    )
    add(
        id="ph_adv_ord_total_fx_usd_inr_all",
        dataset="orders",
        kind="corruption",
        family="linear_scale",
        columns=["total"],
        params={"slope": 83.2, "intercept": 0.0},
        start_index=5500,
    )
    add(
        id="ph_adv_tlc_fare_custom_all",
        dataset="nyc_tlc",
        kind="corruption",
        family="linear_scale",
        columns=["fare_amount"],
        params={"slope": 1.73, "intercept": 4.2},
        start_index=5450,
    )
    add(
        id="ph_adv_ord_gen_ramp_160_all",
        dataset="orders",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["price"],
        params={"max_delta_pct": 0.61},
        start_index=5300,
        shape="ramp",
    )
    add(
        id="ph_adv_tlc_gen_ramp_062_all",
        dataset="nyc_tlc",
        kind="genuine_change",
        family="gradual_ramp",
        columns=["trip_distance"],
        params={"max_delta_pct": -0.38},
        start_index=5350,
        shape="ramp",
    )
    add(
        id="ph_adv_wx_gen_season_18_32",
        dataset="open_meteo",
        kind="genuine_change",
        family="seasonal_cycle",
        columns=["temperature_2m"],
        params={"amplitude": 16.0, "period_records": 4380, "mode": "additive"},
        start_index=6000,
        **wx_extra,
    )

    assert len(scenarios) == 70, f"Expected 70 scenarios, got {len(scenarios)}"
    n_gen = sum(1 for s in scenarios if s["kind"] == "genuine_change")
    assert n_gen == 20, f"Expected 20 genuine changes, got {n_gen}"
    return scenarios


def main() -> None:
    if not WEATHER_2023_PATH.exists():
        raise FileNotFoundError(f"Missing unseen 2023 weather parquet: {WEATHER_2023_PATH}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for sc in build_eval_posthoc():
        p = OUT_DIR / f"{sc['id']}.yaml"
        _write_yaml(p, sc)
        hashes[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    pq_sha = hashlib.sha256(WEATHER_2023_PATH.read_bytes()).hexdigest()
    manifest = {
        "frozen_at_utc": datetime.now(UTC).isoformat(),
        "note": (
            "Frozen Phase 5.1 post-hoc held-out set (70 scenarios, 20 genuine natural changes, "
            "including 6 adversarial scenarios). Generated and committed BEFORE any Phase 5.1 "
            "code change. Weather uses unseen 2023 archive (tokyo, sydney, chicago)."
        ),
        "n_scenarios": len(hashes),
        "n_genuine_changes": 20,
        "dataset_parquet_weather_2023": {
            "path": WEATHER_2023_PATH.as_posix(),
            "sha256": pq_sha,
            "size_bytes": WEATHER_2023_PATH.stat().st_size,
            "cities": ["city-tokyo", "city-sydney", "city-chicago"],
            "year": 2023,
        },
        "sha256": hashes,
    }
    (OUT_DIR / "FREEZE_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote {len(hashes)} frozen eval_posthoc scenarios -> {OUT_DIR}")
    print(f"2023 weather parquet SHA-256: {pq_sha}")


if __name__ == "__main__":
    main()
