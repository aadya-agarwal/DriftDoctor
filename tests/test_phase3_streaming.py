"""Phase 3 offline tests: R4 segment discovery, buffered operator, idempotency, dev_phase3."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from bench.injector.apply import apply_scenario
from bench.injector.scenarios import load_scenario
from bench.replay.datasets import load_canonical_dataset
from bench.replay.orders_generator import generate_orders
from core.segment_discovery import discover_drifted_segment
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator, StreamConfig
from streaming.python_runner.runner import default_stream_config

REPO_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = REPO_ROOT / "bench" / "scenarios"
DEV3_DIR = SCENARIOS_DIR / "dev_phase3"


def test_prometheus_scrape_target_is_host_docker_internal_8000() -> None:
    cfg = yaml.safe_load(
        (REPO_ROOT / "deploy/prometheus/prometheus.yml").read_text(encoding="utf-8")
    )
    dd_jobs = [j for j in cfg["scrape_configs"] if j["job_name"] == "driftdoctor"]
    assert len(dd_jobs) == 1
    assert dd_jobs[0]["static_configs"][0]["targets"] == ["host.docker.internal:8000"]


def test_r4_segment_discovery_isolates_corrupted_region() -> None:
    df = generate_orders(4_000, seed=55)
    ref_df = df.iloc[:2_000].copy()
    new_df = df.iloc[2_000:].copy()

    # Strip producer identifiers; corrupt ONLY region == "north" by x100.
    for col in ("app_version", "service", "device_id"):
        ref_df[col] = None
        new_df[col] = None
    north_mask = new_df["region"] == "north"
    new_df.loc[north_mask, "price"] = new_df.loc[north_mask, "price"] * 100.0

    finding = discover_drifted_segment(ref_df, new_df, column="price", event_ts_col="event_ts")
    assert finding is not None
    assert finding.segment_key == "region"
    assert finding.drifted_values == ["north"]
    assert set(finding.healthy_values) == {"east", "south", "west"}
    assert finding.isolation_score > 1.0


def test_zero_corrupted_records_reach_clean_for_app_v42_x100() -> None:
    spec = load_scenario(SCENARIOS_DIR / "orders_scale_x100_v42.yaml")
    base_df = generate_orders(10_000, seed=spec.seed)
    mutated_df, gt_df, _ = apply_scenario(base_df, spec)
    corrupted_ids = set(gt_df.loc[gt_df["is_corrupted"], "record_id"].astype(str))
    assert len(corrupted_ids) > 500

    # Align window_records cleanly so warm-up finishes before corruption starts.
    op = DriftDoctorStreamOperator(
        default_stream_config(
            "orders",
            window_records=300,
            window_max_seconds=3_600,
            min_records_on_time_close=30,
            warmup_windows=3,
        )
    )
    sink = InMemorySink()

    for row in mutated_df.to_dict(orient="records"):
        headers = {
            "app_version": str(row["app_version"]),
            "service": str(row["service"]),
            "device_id": str(row["device_id"]),
            "region": str(row["region"]),
        }
        out = op.ingest(row, headers)
        if out is not None:
            sink.write_window_batch([out])
    flushed = op.flush()
    if flushed:
        sink.write_window_batch(flushed)

    clean_ids = set(sink.tables["clean"].keys())
    healed_or_quar = set(sink.tables["healed"].keys()) | set(sink.tables["quarantine"].keys())

    # CRITICAL: zero corrupted records may reach clean!
    leaked = corrupted_ids.intersection(clean_ids)
    assert len(leaked) == 0, f"{len(leaked)} corrupted records leaked into clean!"
    assert corrupted_ids.issubset(healed_or_quar)

    # Healthy producers (app-v4.1 and web) must be completely unaffected.
    for table_name in ("healed", "quarantine"):
        for rec in sink.tables[table_name].values():
            assert rec.get("_producer_key") == "app-v4.2"

    # Correct diagnosis & per-producer latency report.
    price_incs = [i for i in op.all_incidents if i["column_name"] == "price"]
    assert any(i["family"] == "scale_pow10" and i["parameter"]["exponent"] == 2 for i in price_incs)
    latency = op.get_detection_latency_report()
    assert "app-v4.2" in latency
    assert "price" in latency["app-v4.2"]
    assert latency["app-v4.2"]["price"]["records_at_detection"] > 0


def test_idempotent_sink_deduplicates_on_record_id() -> None:
    df = generate_orders(600, seed=77)
    op = DriftDoctorStreamOperator(
        default_stream_config("orders", window_records=100, warmup_windows=1)
    )
    sink = InMemorySink()
    outputs = []
    for row in df.to_dict(orient="records"):
        out = op.ingest(row)
        if out is not None:
            outputs.append(out)
    outputs.extend(op.flush())

    first = sink.write_window_batch(outputs)
    second = sink.write_window_batch(outputs)
    assert first["raw"] == 600
    assert second["raw"] == 0
    assert second["clean"] == 0
    assert len(sink.tables["raw"]) == 600


def test_dual_trigger_closes_low_traffic_producer_by_time() -> None:
    cfg = StreamConfig(
        dataset="orders",
        monitored_columns=["price"],
        event_ts_col="event_ts",
        producer_col="app_version",
        window_records=500,
        window_max_seconds=300,
        min_records_on_time_close=20,
        warmup_windows=1,
        enable_lookback=False,
    )
    op = DriftDoctorStreamOperator(cfg)
    closed = []
    base_ts = 1_735_689_600
    for i in range(25):
        out = op.ingest(
            {
                "record_id": f"lt-{i}",
                "event_ts": base_ts + i * 20,  # 24 * 20 = 480s > 300s
                "price": 100.0 + (i % 5),
                "app_version": "low-traffic-svc",
                "region": "west",
            }
        )
        if out is not None:
            closed.append(out)
    # Must close by event-time span long before hitting 500 records!
    assert len(closed) == 1
    assert closed[0].producer_key == "low-traffic-svc"
    assert len(closed[0].raw_records) < 25


def test_dev3_minority_timezone_shift_isolated_by_producer_key() -> None:
    spec = load_scenario(DEV3_DIR / "dev3_tlc_tz_ist_v1_minority.yaml")
    # Build realistic advancing-clock NYC TLC fixture with 20% minority vendor-1.
    rng = np.random.default_rng(spec.seed)
    n = 9_000
    pickup_ts = 1_704_067_200 + np.arange(n, dtype=np.int64) * 5
    vendor_id = rng.choice([1, 2], size=n, p=[0.20, 0.80]).astype(np.int32)
    device_id = np.array([f"vendor-{v}" for v in vendor_id], dtype=object)
    fare = np.round(rng.uniform(8.0, 40.0, size=n), 2)
    tip = np.round(rng.uniform(0.0, 8.0, size=n), 2)
    base_df = pd.DataFrame(
        {
            "record_id": [f"tlc-{i:06d}" for i in range(n)],
            "pickup_ts": pickup_ts,
            "dropoff_ts": pickup_ts + 600,
            "trip_distance": np.round(rng.uniform(0.5, 10.0, size=n), 2),
            "pu_location_id": rng.integers(1, 100, size=n).astype(np.int32),
            "fare_amount": fare,
            "tip_amount": tip,
            "tolls_amount": np.zeros(n),
            "total_amount": fare + tip,
            "vendor_id": vendor_id,
            "payment_type": np.ones(n, dtype=np.int32),
            "region": np.array([f"zone-{i % 4}" for i in range(n)], dtype=object),
            "app_version": device_id,
            "service": "taxi-dispatch",
            "device_id": device_id,
        }
    )
    mutated_df, _, _ = apply_scenario(base_df, spec)

    op = DriftDoctorStreamOperator(
        default_stream_config(
            "nyc_tlc",
            window_records=250,
            window_max_seconds=3_600,
            min_records_on_time_close=30,
            warmup_windows=3,
        )
    )
    for row in mutated_df.to_dict(orient="records"):
        op.ingest(row, {"device_id": str(row["device_id"]), "region": str(row["region"])})
    op.flush()

    v1_tz = [
        i
        for i in op.all_incidents
        if i["producer_id"] == "vendor-1"
        and i["column_name"] == "pickup_ts"
        and i["family"] == "timezone_offset"
    ]
    assert len(v1_tz) >= 1
    assert v1_tz[0]["parameter"]["offset_seconds"] == 19_800
    v2_tz = [
        i
        for i in op.all_incidents
        if i["producer_id"] == "vendor-2" and i["family"] == "timezone_offset"
    ]
    assert len(v2_tz) == 0


def test_dev3_wide_light_2motes_isolated_by_producer_key() -> None:
    spec = load_scenario(DEV3_DIR / "dev3_lab_light_x100_2motes.yaml")
    sample_path = REPO_ROOT / "data" / "intel_lab" / "intel_lab_sample.parquet"
    if sample_path.exists():
        base_df = load_canonical_dataset("intel_lab", input_path=sample_path)
    else:
        # CI fallback fixture mirroring 54 motes and wide day/night light distribution.
        rng = np.random.default_rng(spec.seed)
        n = 12_000
        moteid = rng.integers(1, 55, size=n).astype(np.int32)
        base_df = pd.DataFrame(
            {
                "record_id": [f"lab-{i:06d}" for i in range(n)],
                "event_ts": 1_077_926_400 + np.arange(n, dtype=np.int64) * 30,
                "epoch": np.arange(n, dtype=np.int32),
                "moteid": moteid,
                "temperature": rng.normal(21.0, 2.0, size=n),
                "humidity": rng.normal(40.0, 4.0, size=n),
                "light": np.exp(rng.normal(np.log(80.0), 1.6, size=n)),
                "voltage": rng.normal(2.6, 0.1, size=n),
                "region": [f"lab-zone-{m % 4}" for m in moteid],
                "app_version": "tinyos-v1",
                "service": "sensor-mesh",
                "device_id": [f"mote-{m}" for m in moteid],
            }
        )
    mutated_df, _, _ = apply_scenario(base_df, spec)

    op = DriftDoctorStreamOperator(
        default_stream_config(
            "intel_lab",
            window_records=100,
            window_max_seconds=3_600,
            min_records_on_time_close=20,
            warmup_windows=2,
        )
    )
    for row in mutated_df.to_dict(orient="records"):
        op.ingest(row, {"device_id": str(row["device_id"]), "region": str(row["region"])})
    op.flush()

    hit_motes = {
        i["producer_id"]
        for i in op.all_incidents
        if i["column_name"] == "light"
        and i["family"] == "scale_pow10"
        and i["parameter"].get("exponent") == 2
    }
    assert {"mote-3", "mote-8"}.issubset(hit_motes)
