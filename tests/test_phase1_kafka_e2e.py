"""Live Docker Kafka + Schema Registry end-to-end tests for Phase 1."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from bench.injector.scenarios import load_scenario
from bench.replay.replayer import run_replay
from bench.replay.verify_run import verify_kafka_run

REPO_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = REPO_ROOT / "bench" / "scenarios"


@pytest.mark.docker
@pytest.mark.parametrize(
    "scenario_file",
    [
        "orders_scale_x100_v42.yaml",
        "orders_scale_x100_headerless.yaml",
    ],
)
def test_kafka_replay_and_label_verification(tmp_path: Path, scenario_file: str) -> None:
    spec = load_scenario(SCENARIOS_DIR / scenario_file)
    topic = f"driftdoctor.test.{spec.id}.{time.time_ns()}"
    summary = run_replay(
        spec,
        output_dir=tmp_path,
        topic=topic,
        max_records=6_200,
        dry_run=False,
    )
    assert summary["records_produced"] == 6_200
    assert summary["schema_id"] is not None

    report = verify_kafka_run(tmp_path / spec.id, timeout_s=30.0)
    assert report["status"] == "ok"
    assert report["verified_messages"] == 6_200
    assert report["n_corrupted"] > 0
    assert report["region_preserved"] is True
    assert report["strip_producer_header"] is spec.strip_producer_header
