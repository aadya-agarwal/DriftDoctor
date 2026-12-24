"""Live Docker e2e test for Phase 3 Python runner + SeaweedFS Iceberg + Postgres."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd
import pytest

from bench.injector.scenarios import load_scenario
from bench.replay.replayer import run_replay
from healing.iceberg_store import IcebergS3Sink, S3IcebergConfig
from healing.incident_store import PostgresIncidentStore
from streaming.python_runner.runner import _load_dotenv_if_present, run_kafka_consumer

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.docker
def test_live_kafka_to_seaweedfs_iceberg_and_postgres(tmp_path: Path) -> None:
    _load_dotenv_if_present(REPO_ROOT / ".env")
    spec = load_scenario(REPO_ROOT / "bench/scenarios/orders_scale_x100_v42.yaml")
    run_id = str(time.time_ns())
    topic = f"driftdoctor.p3.{run_id}"
    namespace = f"dd_p3_{run_id[-8:]}"

    summary = run_replay(
        spec,
        output_dir=tmp_path,
        topic=topic,
        max_records=10_000,
        dry_run=False,
    )
    gt_df = pd.read_parquet(tmp_path / spec.id / "ground_truth.parquet")
    corrupted_ids = set(gt_df.loc[gt_df["is_corrupted"], "record_id"].astype(str))
    assert summary["records_produced"] == 10_000
    assert len(corrupted_ids) > 500

    sink = IcebergS3Sink(S3IcebergConfig.from_env(namespace=namespace))
    report = run_kafka_consumer(
        topic=topic,
        dataset="orders",
        sink=sink,
        incident_store=PostgresIncidentStore(),
        namespace=namespace,
        window_records=300,
        window_max_seconds=3_600,
        min_records_on_time_close=30,
        warmup_windows=3,
        max_messages=10_000,
        idle_timeout_s=5.0,
        metrics_port=None,
    )

    assert report["consumed"] == 10_000
    assert report["incidents"] >= 1

    raw_rows = sink.read_table_records("raw")
    clean_rows = sink.read_table_records("clean")
    healed_rows = sink.read_table_records("healed")
    quar_rows = sink.read_table_records("quarantine")

    assert len(raw_rows) == 10_000
    clean_ids = {r["record_id"] for r in clean_rows}
    # ZERO corrupted records may land in Iceberg clean!
    assert len(corrupted_ids.intersection(clean_ids)) == 0

    # Healthy producers (app-v4.1 and web) stay untouched in clean!
    for r in healed_rows + quar_rows:
        assert r["producer_key"] == "app-v4.2"

    # Healed/quarantined preserve originals & diagnosis metadata.
    assert len(healed_rows) + len(quar_rows) >= len(corrupted_ids)
    healed_sample = healed_rows[0] if healed_rows else quar_rows[0]
    assert healed_sample["family"] == "scale_pow10"
    assert json.loads(healed_sample["parameter_json"])["exponent"] == 2
