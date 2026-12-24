"""Consume a replayed Kafka topic and verify records against ground_truth.parquet."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import pandas as pd

from bench.replay.schemas import (
    PRODUCER_IDENTIFIER_FIELDS,
    SchemaRegistryClient,
    decode_confluent_avro,
)


def verify_messages_against_ground_truth(
    records: list[tuple[dict[str, Any], dict[str, str]]],
    ground_truth_df: pd.DataFrame,
    summary: dict[str, Any],
) -> dict[str, Any]:
    """Verify decoded (avro_record, headers_dict) pairs against ground truth and summary."""
    expected_count = int(summary["total_records"])
    if len(records) != expected_count:
        raise AssertionError(f"Expected {expected_count} messages, got {len(records)}")

    gt_by_id = ground_truth_df.set_index("record_id")
    strip_headers = bool(summary["strip_producer_header"])
    seen_ids: set[str] = set()
    mismatched_values = 0
    header_violations = 0
    leaked_gt_headers = 0
    missing_region = 0

    forbidden_headers = {
        "is_corrupted",
        "is_genuine_change",
        "expected_action",
        "family",
        "scenario_id",
    }

    for rec, headers in records:
        rec_id = str(rec["record_id"])
        if rec_id not in gt_by_id.index:
            raise AssertionError(f"Unexpected record_id {rec_id!r} not in ground truth")
        seen_ids.add(rec_id)

        if any(h in headers for h in forbidden_headers):
            leaked_gt_headers += 1

        if "region" not in headers or not rec.get("region"):
            missing_region += 1

        if "produced_at_ns" not in headers:
            header_violations += 1

        if strip_headers:
            for key in PRODUCER_IDENTIFIER_FIELDS:
                if key in headers or rec.get(key) is not None:
                    header_violations += 1
        else:
            if not any(key in headers for key in PRODUCER_IDENTIFIER_FIELDS):
                header_violations += 1

        gt_row = gt_by_id.loc[rec_id]
        corrupted_json = str(gt_row["corrupted_values_json"])
        if corrupted_json and corrupted_json != "{}":
            expected_vals = json.loads(corrupted_json)
            for col, exp in expected_vals.items():
                actual = rec.get(col)
                if isinstance(exp, float):
                    if actual is None or abs(float(actual) - exp) > 1e-6 * max(1.0, abs(exp)):
                        mismatched_values += 1
                elif actual != exp:
                    mismatched_values += 1

    if len(seen_ids) != expected_count:
        raise AssertionError(f"Unique record IDs {len(seen_ids)} != expected {expected_count}")
    if leaked_gt_headers:
        raise AssertionError(f"Ground-truth label leaked in {leaked_gt_headers} message headers")
    if missing_region:
        raise AssertionError(f"Missing region in {missing_region} messages")
    if header_violations:
        raise AssertionError(f"Header/nullable-ID violations: {header_violations}")
    if mismatched_values:
        raise AssertionError(f"Value mismatches vs ground truth: {mismatched_values}")

    return {
        "scenario_id": summary["scenario_id"],
        "verified_messages": len(records),
        "n_corrupted": int(ground_truth_df["is_corrupted"].sum()),
        "n_genuine_change": int(ground_truth_df["is_genuine_change"].sum()),
        "strip_producer_header": strip_headers,
        "region_preserved": missing_region == 0,
        "status": "ok",
    }


def verify_kafka_run(
    run_dir: Path,
    *,
    bootstrap_servers: str = "localhost:9092",
    schema_registry_url: str = "http://localhost:8081",
    timeout_s: float = 30.0,
) -> dict[str, Any]:
    """Read a scenario topic from earliest offset and validate against ground_truth.parquet."""
    from confluent_kafka import Consumer

    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    gt_df = pd.read_parquet(run_dir / "ground_truth.parquet")
    topic = str(summary["topic"])
    expected_count = int(summary["total_records"])

    registry = SchemaRegistryClient(schema_registry_url)
    group_id = f"driftdoctor-verify-{summary['scenario_id']}-{time.time_ns()}"
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": group_id,
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([topic])

    records: list[tuple[dict[str, Any], dict[str, str]]] = []
    deadline = time.monotonic() + timeout_s
    try:
        while len(records) < expected_count and time.monotonic() < deadline:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                raise RuntimeError(f"Kafka consume error: {msg.error()}")
            raw = msg.value()
            if raw is None:
                continue
            schema_id = int.from_bytes(raw[1:5], byteorder="big")
            if schema_id not in registry.cache:
                registry.get_parsed_schema(schema_id)
            _, decoded = decode_confluent_avro(raw, registry.cache)
            headers = {
                k: (v.decode("utf-8") if v is not None else "") for k, v in (msg.headers() or [])
            }
            records.append((decoded, headers))
    finally:
        consumer.close()

    return verify_messages_against_ground_truth(records, gt_df, summary)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-dir", type=Path, required=True, help="Path to data/runs/<scenario_id>"
    )
    parser.add_argument(
        "--bootstrap-servers",
        default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
    )
    parser.add_argument(
        "--schema-registry-url",
        default=os.getenv("SCHEMA_REGISTRY_URL", "http://localhost:8081"),
    )
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    report = verify_kafka_run(
        args.run_dir,
        bootstrap_servers=args.bootstrap_servers,
        schema_registry_url=args.schema_registry_url,
        timeout_s=args.timeout,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
