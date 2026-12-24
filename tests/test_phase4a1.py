"""Phase 4a.1 tests: config, cohort allowlist, GMM cache, capped lookback, diurnal lux."""

from __future__ import annotations

import inspect

import numpy as np
import yaml

from bench.replay.orders_generator import generate_orders
from core.thresholds import DEFAULT_THRESHOLDS, DEFAULT_THRESHOLDS_PATH, load_thresholds
from streaming.operators import DriftDoctorStreamOperator, StreamConfig
from streaming.python_runner.runner import run_kafka_consumer


def test_centralized_thresholds_yaml_matches_loader() -> None:
    raw = yaml.safe_load(DEFAULT_THRESHOLDS_PATH.read_text(encoding="utf-8"))
    assert set(raw.keys()) == {
        "detect",
        "attribute",
        "segment_discovery",
        "diagnose",
        "verdict",
        "families",
        "streaming",
    }
    loaded = load_thresholds()
    assert loaded == DEFAULT_THRESHOLDS
    assert loaded.attribute.bic_gain_strong > loaded.attribute.bic_gain_moderate
    assert 0.0 < loaded.attribute.ambiguity_band_low < loaded.attribute.ambiguity_band_high < 1.0
    assert loaded.segment_discovery.isolation_score_min >= 1.0
    assert loaded.verdict.auto_heal_confidence >= loaded.verdict.quarantine_min_confidence
    assert loaded.streaming.max_lookback_windows >= 1
    assert loaded.streaming.max_lookback_delay_seconds > 0

    # Every numeric threshold line in YAML should carry an inline '#' explanation comment.
    for line in DEFAULT_THRESHOLDS_PATH.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.endswith(":"):
            continue
        assert "#" in line, f"Missing one-line explanation comment on threshold line: {line!r}"


def test_cohort_cold_start_consults_allowlist() -> None:
    cfg = StreamConfig(
        dataset="orders",
        monitored_columns=["price"],
        event_ts_col="event_ts",
        producer_col="app_version",
        window_records=100,
        window_max_seconds=3_600,
        min_records_on_time_close=100,
        warmup_windows=2,
        enable_cohort_prior=True,
        cohort_min_records=200,
        allowlisted_events={("price", "new-allowlisted-svc")},
    )
    op = DriftDoctorStreamOperator(cfg)
    rng = np.random.default_rng(11)
    base_ts = 1_735_689_600

    # Build clean cohort prior (~800).
    for i in range(300):
        prod = f"healthy-{i % 3}"
        op.ingest(
            {
                "record_id": f"h-{i}",
                "event_ts": base_ts + i,
                "price": float(rng.lognormal(np.log(800.0), 0.25)),
                "quantity": 1,
                "discount_pct": 0.0,
                "total": 800.0,
                "app_version": prod,
                "region": "north",
            },
            {"app_version": prod, "region": "north"},
        )
    assert "price" in op.cohort_profiles

    # New allowlisted producer with 100x shifted price MUST NOT trigger cohort rejection.
    for j in range(100):
        op.ingest(
            {
                "record_id": f"allow-{j}",
                "event_ts": base_ts + 400 + j,
                "price": float(rng.lognormal(np.log(800.0), 0.25) * 100.0),
                "quantity": 1,
                "discount_pct": 0.0,
                "total": 800.0,
                "app_version": "new-allowlisted-svc",
                "region": "north",
            },
            {"app_version": "new-allowlisted-svc", "region": "north"},
        )
    op.flush()
    assert op.cohort_incidents_rejected == 0


def test_headerless_gmm_cache_limits_bic_refits() -> None:
    cfg = StreamConfig(
        dataset="orders",
        monitored_columns=["price"],
        event_ts_col="event_ts",
        producer_col="app_version",
        window_records=200,
        window_max_seconds=3_600,
        min_records_on_time_close=200,
        warmup_windows=2,
        enable_lookback=True,
        gmm_refit_every_windows=6,
    )
    op = DriftDoctorStreamOperator(cfg)
    df = generate_orders(3_000, seed=55)
    df["app_version"] = None
    df["service"] = None
    df["device_id"] = None
    rng = np.random.default_rng(55)
    corr_mask = (np.arange(len(df)) >= 600) & (rng.random(len(df)) < 0.35)
    df.loc[corr_mask, "price"] *= 100.0

    for row in df.to_dict(orient="records"):
        op.ingest(row, None)
    op.flush()

    st = op.states["__global__"]
    assert st.gmm_cache_hits > 0
    assert st.gmm_bic_fits < 6


def test_lookback_delay_cap_emits_pending_window() -> None:
    cfg = StreamConfig(
        dataset="orders",
        monitored_columns=["price"],
        event_ts_col="event_ts",
        producer_col="app_version",
        window_records=50,
        window_max_seconds=3_600,
        min_records_on_time_close=50,
        warmup_windows=1,
        enable_lookback=True,
        max_lookback_windows=2,
        max_lookback_delay_seconds=300,
    )
    op = DriftDoctorStreamOperator(cfg)
    base_ts = 1_735_689_600

    # Producer A closes one window at t=0..49 -> held as pending.
    for i in range(50):
        out = op.ingest(
            {
                "record_id": f"a-{i}",
                "event_ts": base_ts + i,
                "price": 100.0 + (i % 5),
                "quantity": 1,
                "discount_pct": 0.0,
                "total": 100.0,
                "app_version": "prod-a",
                "region": "north",
            },
            {"app_version": "prod-a", "region": "north"},
        )
        assert out is None

    # Another producer advances global event time by 500s (> 300s cap).
    op.ingest(
        {
            "record_id": "b-0",
            "event_ts": base_ts + 500,
            "price": 100.0,
            "quantity": 1,
            "discount_pct": 0.0,
            "total": 100.0,
            "app_version": "prod-b",
            "region": "south",
        },
        {"app_version": "prod-b", "region": "south"},
    )
    drained = op.drain_ready()
    assert len(drained) == 1
    assert drained[0].producer_key == "prod-a"
    assert all(d <= 300 for d in drained[0].clean_delay_seconds)


def test_illuminance_diurnal_wave_suppressed_while_isolated_x100_caught() -> None:
    cfg = StreamConfig(
        dataset="intel_lab",
        monitored_columns=["light"],
        event_ts_col="event_ts",
        producer_col="device_id",
        window_records=50,
        window_max_seconds=3_600,
        min_records_on_time_close=50,
        warmup_windows=2,
        enable_cohort_prior=False,
    )
    op = DriftDoctorStreamOperator(cfg)
    rng = np.random.default_rng(99)
    # 05:00 UTC night baseline -> 07:00 UTC sunrise wave (+100x on shaded motes)
    night_ts = 1_077_944_400  # divisible to hour 05 UTC approx
    night_ts = night_ts - (night_ts % 86_400) + 5 * 3_600

    # Warm up 5 sensors at night (~2 lux).
    for w in range(2):
        for s in range(5):
            prod = f"mote-{s}"
            for i in range(50):
                op.ingest(
                    {
                        "record_id": f"n-{w}-{s}-{i}",
                        "event_ts": night_ts + w * 100 + i,
                        "light": float(max(0.5, rng.normal(2.0, 0.2))),
                        "device_id": prod,
                        "region": "lab-north",
                    },
                    {"device_id": prod, "region": "lab-north"},
                )

    # Sunrise at hour 07: ALL 5 sensors jump ~100x together to ~200 lux (natural day!).
    day_ts = night_ts + 2 * 3_600
    for w in range(2):
        for s in range(5):
            prod = f"mote-{s}"
            for i in range(50):
                op.ingest(
                    {
                        "record_id": f"d-{w}-{s}-{i}",
                        "event_ts": day_ts + w * 100 + i,
                        "light": float(max(10.0, rng.normal(200.0, 15.0))),
                        "device_id": prod,
                        "region": "lab-north",
                    },
                    {"device_id": prod, "region": "lab-north"},
                )
    assert len(op.all_incidents) == 0

    # Now mote-0 alone gets a REAL x100 bug (20,000 lux) across 2 consecutive windows!
    bug_ts = day_ts + 200
    for w in range(2):
        for s in range(5):
            prod = f"mote-{s}"
            mult = 100.0 if s == 0 else 1.0
            for i in range(50):
                op.ingest(
                    {
                        "record_id": f"b-{w}-{s}-{i}",
                        "event_ts": bug_ts + w * 100 + i,
                        "light": float(max(10.0, rng.normal(200.0, 15.0) * mult)),
                        "device_id": prod,
                        "region": "lab-north",
                    },
                    {"device_id": prod, "region": "lab-north"},
                )
    op.flush()
    assert any(
        inc["producer_id"] == "mote-0" and inc["family"] == "scale_pow10"
        for inc in op.all_incidents
    )
    assert not any(inc["producer_id"] != "mote-0" for inc in op.all_incidents)


def test_runner_exposes_batched_commit_controls() -> None:
    sig = inspect.signature(run_kafka_consumer)
    for param in ("consume_batch_size", "commit_batch_records", "commit_interval_s"):
        assert param in sig.parameters
    assert sig.parameters["consume_batch_size"].default >= 100
    assert sig.parameters["commit_batch_records"].default >= 1_000
    assert sig.parameters["commit_interval_s"].default > 0
