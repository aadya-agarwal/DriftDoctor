"""Unified CLI replayer: loads dataset, applies scenario YAML, writes ground truth & Kafka."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import fastavro

from bench.injector.apply import apply_scenario
from bench.injector.scenarios import ScenarioSpec, load_scenario
from bench.replay.datasets import dataframe_row_to_avro_dict, load_canonical_dataset
from bench.replay.kafka_producer import (
    RateLimiter,
    build_kafka_headers,
    create_kafka_producer,
)
from bench.replay.schemas import (
    SchemaRegistryClient,
    encode_confluent_avro,
    get_schema_for_dataset,
)


def default_topic_for_dataset(dataset: str) -> str:
    return f"driftdoctor.{dataset}.raw"


def run_replay(
    scenario: ScenarioSpec,
    *,
    input_path: Path | None = None,
    output_dir: Path = Path("data/runs"),
    topic: str | None = None,
    bootstrap_servers: str = "localhost:9092",
    schema_registry_url: str = "http://localhost:8081",
    rate: float = 0.0,
    max_records: int | None = None,
    dry_run: bool = False,
    enforce_warmup: bool = True,
) -> dict[str, Any]:
    """Execute one scenario end-to-end and persist separate ground truth + summary.json."""
    df = load_canonical_dataset(
        scenario.dataset,
        input_path=input_path,
        max_records=max_records,
        seed=scenario.seed,
    )
    mutated_df, ground_truth_df, summary = apply_scenario(
        df,
        scenario,
        enforce_warmup=enforce_warmup,
    )

    run_dir = output_dir / scenario.id
    run_dir.mkdir(parents=True, exist_ok=True)
    gt_path = run_dir / "ground_truth.parquet"
    summary_path = run_dir / "summary.json"
    ground_truth_df.to_parquet(gt_path, index=False)

    target_topic = topic or default_topic_for_dataset(scenario.dataset)
    schema = get_schema_for_dataset(scenario.dataset)
    parsed_schema = fastavro.parse_schema(schema)
    limiter = RateLimiter(rate)

    wall_start_ns = time.time_ns()
    produced = 0
    errors: list[str] = []

    if dry_run:
        # Validate Avro serialization locally without requiring Kafka or Schema Registry.
        for row in mutated_df.to_dict(orient="records"):
            avro_rec = dataframe_row_to_avro_dict(row, schema)
            _ = encode_confluent_avro(avro_rec, schema_id=1, parsed_schema=parsed_schema)
            _ = build_kafka_headers(
                avro_rec,
                strip_producer_header=scenario.strip_producer_header,
                produced_at_ns=time.time_ns(),
            )
            produced += 1
        schema_id = None
    else:
        registry = SchemaRegistryClient(schema_registry_url)
        subject = f"{target_topic}-value"
        schema_id = registry.register_schema(subject, schema)
        producer = create_kafka_producer(bootstrap_servers)

        def _delivery_cb(err: Any, _msg: Any) -> None:
            if err is not None:
                errors.append(str(err))

        for i, row in enumerate(mutated_df.to_dict(orient="records")):
            avro_rec = dataframe_row_to_avro_dict(row, schema)
            payload = encode_confluent_avro(
                avro_rec, schema_id=schema_id, parsed_schema=parsed_schema
            )
            headers = build_kafka_headers(
                avro_rec,
                strip_producer_header=scenario.strip_producer_header,
                produced_at_ns=time.time_ns(),
            )
            limiter.wait()
            producer.produce(
                topic=target_topic,
                key=avro_rec["record_id"].encode("utf-8"),
                value=payload,
                headers=headers,
                callback=_delivery_cb,
            )
            produced += 1
            if (i + 1) % 500 == 0:
                producer.poll(0)

        remaining = producer.flush(timeout=30.0)
        if remaining > 0:
            raise RuntimeError(f"Kafka flush timed out with {remaining} undelivered messages")
        if errors:
            raise RuntimeError(f"Kafka delivery errors ({len(errors)}): {errors[0]}")

    wall_end_ns = time.time_ns()
    summary.update(
        {
            "topic": target_topic,
            "schema_id": schema_id,
            "dry_run": dry_run,
            "records_produced": produced,
            "ground_truth_path": str(gt_path),
            "produce_started_at_ns": wall_start_ns,
            "produce_finished_at_ns": wall_end_ns,
            "produce_duration_s": round((wall_end_ns - wall_start_ns) / 1e9, 4),
        }
    )
    summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", type=Path, required=True, help="Path to scenario YAML")
    parser.add_argument("--input", type=Path, default=None, help="Optional input Parquet path")
    parser.add_argument(
        "--output-dir", type=Path, default=Path("data/runs"), help="Ground truth dir"
    )
    parser.add_argument("--topic", default=None, help="Override Kafka topic")
    parser.add_argument(
        "--bootstrap-servers",
        default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
    )
    parser.add_argument(
        "--schema-registry-url",
        default=os.getenv("SCHEMA_REGISTRY_URL", "http://localhost:8081"),
    )
    parser.add_argument("--rate", type=float, default=0.0, help="Messages/sec (0 = unlimited)")
    parser.add_argument("--max-records", type=int, default=None, help="Limit dataset records")
    parser.add_argument("--dry-run", action="store_true", help="Serialize locally without Kafka")
    args = parser.parse_args()

    spec = load_scenario(args.scenario)
    summary = run_replay(
        spec,
        input_path=args.input,
        output_dir=args.output_dir,
        topic=args.topic,
        bootstrap_servers=args.bootstrap_servers,
        schema_registry_url=args.schema_registry_url,
        rate=args.rate,
        max_records=args.max_records,
        dry_run=args.dry_run,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
