"""Phase 1 offline unit and property-based tests for generator, injector, Avro, and replay."""

from __future__ import annotations

import json
from pathlib import Path

import fastavro
import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from bench.injector.apply import apply_scenario
from bench.injector.scenarios import MIN_WARMUP_RECORDS, ScenarioSpec, load_scenario
from bench.injector.transforms import (
    apply_forward_single_column,
    apply_inverse_single_column,
    apply_lat_lon_swap,
)
from bench.replay.datasets import _to_epoch_seconds, dataframe_row_to_avro_dict
from bench.replay.kafka_producer import build_kafka_headers
from bench.replay.orders_generator import generate_orders
from bench.replay.replayer import run_replay
from bench.replay.schemas import (
    DATASET_SCHEMAS,
    PRODUCER_IDENTIFIER_FIELDS,
    decode_confluent_avro,
    encode_confluent_avro,
    get_schema_for_dataset,
)
from bench.replay.verify_run import verify_messages_against_ground_truth

REPO_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = REPO_ROOT / "bench" / "scenarios"


def _make_nyc_tlc_fixture(n: int = 6_000, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    base_ts = 1_704_067_200  # 2024-01-01T00:00:00Z
    pickup_ts = base_ts + np.arange(n, dtype=np.int64) * 10
    vendor_id = rng.choice([1, 2], size=n).astype(np.int32)
    device_id = np.array([f"vendor-{v}" for v in vendor_id], dtype=object)
    fare = np.round(rng.uniform(5.0, 45.0, size=n), 2)
    tip = np.round(rng.uniform(0.0, 10.0, size=n), 2)
    tolls = np.zeros(n, dtype=np.float64)
    return pd.DataFrame(
        {
            "record_id": [f"tlc-{i:07d}" for i in range(n)],
            "pickup_ts": pickup_ts,
            "dropoff_ts": pickup_ts + 600,
            "trip_distance": np.round(rng.uniform(0.5, 12.0, size=n), 2),
            "pu_location_id": rng.integers(1, 200, size=n).astype(np.int32),
            "fare_amount": fare,
            "tip_amount": tip,
            "tolls_amount": tolls,
            "total_amount": np.round(fare + tip + tolls, 2),
            "vendor_id": vendor_id,
            "payment_type": np.ones(n, dtype=np.int32),
            "region": np.array([f"zone-{i % 6}" for i in range(n)], dtype=object),
            "app_version": device_id,
            "service": "taxi-dispatch",
            "device_id": device_id,
        }
    )


def _make_intel_lab_fixture(n: int = 6_000, seed: int = 2) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    base_ts = 1_077_926_400  # 2004-02-28T00:00:00Z
    moteid = rng.choice([1, 2, 3, 4], size=n).astype(np.int32)
    device_id = np.array([f"mote-{m}" for m in moteid], dtype=object)
    return pd.DataFrame(
        {
            "record_id": [f"lab-{i:07d}" for i in range(n)],
            "event_ts": base_ts + np.arange(n, dtype=np.int64) * 30,
            "epoch": np.arange(n, dtype=np.int32),
            "moteid": moteid,
            "temperature": np.round(rng.normal(21.0, 2.0, size=n), 4),
            "humidity": np.round(rng.normal(40.0, 5.0, size=n), 4),
            "light": np.round(rng.uniform(10.0, 500.0, size=n), 2),
            "voltage": np.round(rng.normal(2.6, 0.1, size=n), 4),
            "region": np.array([f"lab-zone-{m % 4}" for m in moteid], dtype=object),
            "app_version": "tinyos-v1",
            "service": "sensor-mesh",
            "device_id": device_id,
        }
    )


def test_schemas_use_plain_long_timestamps_and_nullable_producer_ids() -> None:
    for dataset, schema in DATASET_SCHEMAS.items():
        fields = {f["name"]: f for f in schema["fields"]}
        for ts_field in ("event_ts", "pickup_ts", "dropoff_ts"):
            if ts_field in fields:
                # Plain Avro long (no logicalType dict!) so unit/TZ bugs pass schema.
                assert fields[ts_field]["type"] == "long", (
                    f"{dataset}.{ts_field} must be plain long"
                )
        assert fields["region"]["type"] == "string", f"{dataset}.region must stay non-null"
        for pid in PRODUCER_IDENTIFIER_FIELDS:
            assert fields[pid]["type"] == ["null", "string"], f"{dataset}.{pid} must be nullable"
            assert fields[pid]["default"] is None


def test_orders_generator_is_deterministic_and_satisfies_identity() -> None:
    df1 = generate_orders(500, seed=7)
    df2 = generate_orders(500, seed=7)
    pd.testing.assert_frame_equal(df1, df2)

    expected_total = np.round(
        df1["price"] * df1["quantity"] * (1.0 - df1["discount_pct"] / 100.0), 2
    )
    assert np.allclose(df1["total"], expected_total, atol=1e-6)
    assert df1["event_ts"].is_monotonic_increasing


@given(
    vals=st.lists(
        st.floats(min_value=0.01, max_value=1e5, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=20,
    ),
    exponent=st.integers(min_value=-3, max_value=3),
)
@settings(max_examples=50)
def test_scale_pow10_roundtrip(vals: list[float], exponent: int) -> None:
    arr = np.array(vals, dtype=np.float64)
    fwd = apply_forward_single_column("scale_pow10", arr, {"exponent": exponent})
    inv = apply_inverse_single_column("scale_pow10", fwd, {"exponent": exponent})
    assert np.allclose(inv, arr, rtol=1e-9, atol=1e-12)


@given(
    ts=st.lists(
        st.integers(min_value=1_000_000_000, max_value=1_900_000_000), min_size=1, max_size=20
    ),
    to_unit=st.sampled_from(["ms", "us"]),
)
@settings(max_examples=40)
def test_timestamp_unit_roundtrip(ts: list[int], to_unit: str) -> None:
    arr = np.array(ts, dtype=np.int64)
    fwd = apply_forward_single_column("timestamp_unit", arr, {"from_unit": "s", "to_unit": to_unit})
    inv = apply_inverse_single_column("timestamp_unit", fwd, {"from_unit": "s", "to_unit": to_unit})
    assert np.array_equal(inv, arr)


@given(
    ts=st.lists(
        st.integers(min_value=1_000_000_000, max_value=1_900_000_000), min_size=1, max_size=20
    ),
    offset=st.sampled_from([-18000, 0, 19800, 32400]),
)
@settings(max_examples=40)
def test_timezone_offset_roundtrip(ts: list[int], offset: int) -> None:
    arr = np.array(ts, dtype=np.int64)
    fwd = apply_forward_single_column("timezone_offset", arr, {"offset_seconds": offset})
    inv = apply_inverse_single_column("timezone_offset", fwd, {"offset_seconds": offset})
    assert np.array_equal(inv, arr)


@given(
    vals=st.lists(
        st.floats(min_value=-40.0, max_value=100.0, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=20,
    ),
    preset=st.sampled_from(["c_to_f", "f_to_c", "c_to_k", "k_to_c"]),
)
@settings(max_examples=40)
def test_affine_unit_roundtrip(vals: list[float], preset: str) -> None:
    arr = np.array(vals, dtype=np.float64)
    fwd = apply_forward_single_column("affine_unit", arr, {"preset": preset})
    inv = apply_inverse_single_column("affine_unit", fwd, {"preset": preset})
    assert np.allclose(inv, arr, rtol=1e-9, atol=1e-9)


def test_fraction_percent_and_lat_lon_swap_roundtrip() -> None:
    arr = np.array([0.0, 5.5, 25.0, 100.0])
    fwd = apply_forward_single_column("fraction_percent", arr, {"direction": "to_fraction"})
    inv = apply_inverse_single_column("fraction_percent", fwd, {"direction": "to_fraction"})
    assert np.allclose(inv, arr)

    lat = np.array([28.6, 12.9])
    lon = np.array([77.2, 77.6])
    s_lat, s_lon = apply_lat_lon_swap(lat, lon)
    r_lat, r_lon = apply_lat_lon_swap(s_lat, s_lon)
    assert np.array_equal(r_lat, lat) and np.array_equal(r_lon, lon)


def test_warmup_and_lat_lon_dataset_validation() -> None:
    with pytest.raises(ValueError, match="minimum clean warm-up"):
        ScenarioSpec(
            id="too_short",
            dataset="orders",
            kind="corruption",
            family="scale_pow10",
            columns=["price"],
            params={"exponent": 2},
            start_index=MIN_WARMUP_RECORDS - 1,
        ).validate()

    with pytest.raises(ValueError, match="only supported on 'orders'"):
        ScenarioSpec(
            id="bad_swap",
            dataset="nyc_tlc",
            kind="corruption",
            family="lat_lon_swap",
            columns=["fare_amount", "tip_amount"],
            params={},
            start_index=5_000,
        ).validate()


def test_all_starter_scenarios_load_and_apply_cleanly() -> None:
    yaml_files = sorted(SCENARIOS_DIR.glob("*.yaml"))
    assert len(yaml_files) == 10

    fixtures = {
        "orders": generate_orders(6_500, seed=42),
        "nyc_tlc": _make_nyc_tlc_fixture(6_000),
        "intel_lab": _make_intel_lab_fixture(6_000),
    }

    for path in yaml_files:
        spec = load_scenario(path)
        assert spec.start_index >= MIN_WARMUP_RECORDS
        mutated, gt, summary = apply_scenario(fixtures[spec.dataset], spec)

        assert summary["warmup_records"] >= MIN_WARMUP_RECORDS
        assert summary["start_index"] == spec.start_index
        assert isinstance(summary["start_event_ts"], int)
        assert summary["region_preserved"] is True

        # Check Avro serialization accepts corrupted values (including ms timestamps!).
        schema = get_schema_for_dataset(spec.dataset)
        parsed = fastavro.parse_schema(schema)
        sample_row = dataframe_row_to_avro_dict(mutated.iloc[spec.start_index].to_dict(), schema)
        encoded = encode_confluent_avro(sample_row, schema_id=7, parsed_schema=parsed)
        sid, decoded = decode_confluent_avro(encoded, {7: parsed})
        assert sid == 7
        assert decoded["record_id"] == sample_row["record_id"]
        assert decoded["region"] is not None

        if spec.kind == "genuine_change":
            assert summary["n_corrupted"] == 0
            assert summary["n_genuine_change"] > 0
            affected = gt[gt["is_genuine_change"]]
            assert (affected["expected_action"] == "accept").all()
        else:
            assert summary["n_corrupted"] > 0
            assert summary["n_genuine_change"] == 0
            affected = gt[gt["is_corrupted"]]
            assert (affected["expected_action"] == spec.resolved_expected_action).all()
            assert (affected["family"] == spec.family).all()
            assert (affected["params_json"] == json.dumps(spec.params, sort_keys=True)).all()

        if spec.strip_producer_header:
            for col in PRODUCER_IDENTIFIER_FIELDS:
                assert mutated[col].isna().all()
            assert mutated["region"].notna().all()


def test_headers_strip_producer_ids_but_keep_region_and_no_gt_leak() -> None:
    record = {
        "record_id": "ord-1",
        "region": "north",
        "app_version": "app-v4.2",
        "service": "checkout-mobile",
        "device_id": "app-v4.2-001",
    }
    headers_normal = dict(
        build_kafka_headers(record, strip_producer_header=False, produced_at_ns=123)
    )
    assert headers_normal["region"] == b"north"
    assert headers_normal["app_version"] == b"app-v4.2"
    assert headers_normal["produced_at_ns"] == b"123"

    headers_stripped = dict(
        build_kafka_headers(record, strip_producer_header=True, produced_at_ns=123)
    )
    assert headers_stripped["region"] == b"north"
    assert headers_stripped["produced_at_ns"] == b"123"
    for pid in PRODUCER_IDENTIFIER_FIELDS:
        assert pid not in headers_stripped


def test_to_epoch_seconds_handles_all_datetime_resolutions() -> None:
    expected = np.array([1_704_067_200, 1_704_067_260], dtype=np.int64)
    for unit in ("s", "ms", "us", "ns"):
        s = pd.Series(
            pd.to_datetime(["2024-01-01T00:00:00Z", "2024-01-01T00:01:00Z"]).as_unit(unit)
        )
        assert np.array_equal(_to_epoch_seconds(s), expected)
    strings = pd.Series(["2024-01-01 00:00:00", "2024-01-01 00:01:00"])
    assert np.array_equal(_to_epoch_seconds(strings), expected)


def test_dry_run_replay_and_verifier_end_to_end(tmp_path: Path) -> None:
    spec = load_scenario(SCENARIOS_DIR / "orders_scale_x100_headerless.yaml")
    summary = run_replay(spec, output_dir=tmp_path, max_records=6_200, dry_run=True)

    run_dir = tmp_path / spec.id
    assert (run_dir / "ground_truth.parquet").exists()
    assert (run_dir / "summary.json").exists()
    assert summary["records_produced"] == 6_200
    assert summary["n_corrupted"] > 0

    df = generate_orders(6_200, seed=spec.seed)
    mutated, gt, _ = apply_scenario(df, spec)
    schema = get_schema_for_dataset("orders")
    records = []
    for row in mutated.to_dict(orient="records"):
        avro_rec = dataframe_row_to_avro_dict(row, schema)
        headers = {
            k: v.decode("utf-8")
            for k, v in build_kafka_headers(
                avro_rec,
                strip_producer_header=spec.strip_producer_header,
                produced_at_ns=999,
            )
        }
        records.append((avro_rec, headers))

    report = verify_messages_against_ground_truth(records, gt, summary)
    assert report["status"] == "ok"
    assert report["region_preserved"] is True
    assert report["strip_producer_header"] is True
