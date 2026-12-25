"""Plain-Python Kafka streaming runner using DriftDoctorStreamOperator.

Guarantees:
- Keyed by producer (`__global__` when headerless) with whole-record buffers.
- Batches Iceberg commits per closed window and commits Kafka offsets ONLY AFTER
  the Iceberg commit succeeds.
- Idempotent writes keyed on `record_id`.
- Exposes Prometheus metrics on `:8000/metrics` (scraped at `host.docker.internal:8000`).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

from prometheus_client import Counter, Gauge, start_http_server

from bench.replay.schemas import SchemaRegistryClient, decode_confluent_avro
from healing.iceberg_store import IcebergS3Sink, InMemorySink, S3IcebergConfig, StreamSink
from healing.incident_store import PostgresIncidentStore
from streaming.operators import DriftDoctorStreamOperator, StreamConfig, WindowOutput

RECORDS_ROUTED = Counter(
    "driftdoctor_records_routed_total",
    "Total records routed by DriftDoctor streaming runner",
    ["table", "producer"],
)
INCIDENTS_OPENED = Counter(
    "driftdoctor_incidents_opened_total",
    "Total incidents opened by verdict, family, and producer",
    ["verdict", "family", "producer"],
)
ICEBERG_COMMITS = Counter(
    "driftdoctor_iceberg_commits_total",
    "Total successful sink batch commits",
)
DETECTION_LATENCY_RECORDS = Gauge(
    "driftdoctor_detection_latency_records",
    "Records observed for a producer before first drift detection",
    ["producer", "column"],
)


def _load_dotenv_if_present(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def default_stream_config(
    dataset: str,
    *,
    window_records: int = 500,
    window_max_seconds: int = 600,
    min_records_on_time_close: int = 40,
    warmup_windows: int = 2,
    exclude_columns: set[str] | None = None,
) -> StreamConfig:
    """Monitor ALL numeric and categorical domain columns by default unless explicitly excluded."""
    excl = set(exclude_columns or set()) | {
        "record_id",
        "app_version",
        "service",
        "device_id",
        "moteid",
    }
    if dataset == "orders":
        cols = [
            c
            for c in ("price", "total", "discount_pct", "lat", "lon", "currency", "region")
            if c not in excl
        ]
        return StreamConfig(
            dataset="orders",
            monitored_columns=cols,
            categorical_columns={"currency", "region"},
            excluded_columns=excl,
            event_ts_col="event_ts",
            producer_col="app_version",
            window_records=window_records,
            window_max_seconds=window_max_seconds,
            min_records_on_time_close=min_records_on_time_close,
            warmup_windows=warmup_windows,
            paired_columns={"lat": "lon", "lon": "lat"},
        )
    if dataset == "nyc_tlc":
        cols = [
            c
            for c in (
                "fare_amount",
                "tip_amount",
                "tolls_amount",
                "total_amount",
                "trip_distance",
                "pickup_ts",
                "payment_type",
            )
            if c not in excl
        ]
        return StreamConfig(
            dataset="nyc_tlc",
            monitored_columns=cols,
            categorical_columns={"payment_type"},
            excluded_columns=excl,
            event_ts_col="pickup_ts",
            producer_col="device_id",
            window_records=window_records,
            window_max_seconds=window_max_seconds,
            min_records_on_time_close=min_records_on_time_close,
            warmup_windows=warmup_windows,
            duration_pairs={"pickup_ts": ("pickup_ts", "dropoff_ts")},
        )
    if dataset == "intel_lab":
        cols = [c for c in ("temperature", "humidity", "light", "voltage") if c not in excl]
        return StreamConfig(
            dataset="intel_lab",
            monitored_columns=cols,
            excluded_columns=excl,
            event_ts_col="event_ts",
            producer_col="device_id",
            window_records=window_records,
            window_max_seconds=window_max_seconds,
            min_records_on_time_close=min_records_on_time_close,
            warmup_windows=warmup_windows,
        )
    if dataset == "open_meteo":
        cols = [
            c for c in ("temperature_2m", "wind_speed_10m", "surface_pressure") if c not in excl
        ]
        return StreamConfig(
            dataset="open_meteo",
            monitored_columns=cols,
            excluded_columns=excl,
            event_ts_col="event_ts",
            producer_col="device_id",
            window_records=window_records,
            window_max_seconds=window_max_seconds,
            min_records_on_time_close=min_records_on_time_close,
            warmup_windows=warmup_windows,
        )
    raise ValueError(f"Unsupported dataset: {dataset!r}")


def _record_metrics(
    outputs: list[WindowOutput], counts: dict[str, int], op: DriftDoctorStreamOperator
) -> None:
    ICEBERG_COMMITS.inc()
    for out in outputs:
        for table_name, recs in (
            ("raw", out.raw_records),
            ("clean", out.clean_records),
            ("healed", out.healed_records),
            ("quarantine", out.quarantine_records),
        ):
            if recs:
                RECORDS_ROUTED.labels(table=table_name, producer=out.producer_key).inc(len(recs))
        for inc in out.incidents:
            INCIDENTS_OPENED.labels(
                verdict=inc["verdict"],
                family=inc["family"],
                producer=inc["producer_id"],
            ).inc()
    for prod_key, col_map in op.get_detection_latency_report().items():
        for col, meta in col_map.items():
            DETECTION_LATENCY_RECORDS.labels(producer=prod_key, column=col).set(
                float(meta["records_at_detection"])
            )
    _ = counts


def run_kafka_consumer(
    *,
    topic: str,
    dataset: str,
    bootstrap_servers: str = "localhost:9092",
    schema_registry_url: str = "http://localhost:8081",
    group_id: str | None = None,
    sink: StreamSink | None = None,
    incident_store: PostgresIncidentStore | None = None,
    namespace: str = "driftdoctor",
    window_records: int = 500,
    window_max_seconds: int = 600,
    min_records_on_time_close: int = 40,
    warmup_windows: int = 2,
    max_messages: int | None = None,
    idle_timeout_s: float = 10.0,
    metrics_port: int | None = 8000,
    consume_batch_size: int = 500,
    commit_batch_records: int = 5_000,
    commit_interval_s: float = 2.0,
) -> dict[str, Any]:
    """Consume Kafka topic in batches, commit Iceberg/Postgres in batches, then commit offsets."""
    from confluent_kafka import Consumer

    _load_dotenv_if_present()
    if metrics_port is not None:
        start_http_server(metrics_port)

    cfg = default_stream_config(
        dataset,
        window_records=window_records,
        window_max_seconds=window_max_seconds,
        min_records_on_time_close=min_records_on_time_close,
        warmup_windows=warmup_windows,
    )
    operator = DriftDoctorStreamOperator(cfg)
    active_sink = sink or IcebergS3Sink(S3IcebergConfig.from_env(namespace=namespace))
    pg_store = incident_store if incident_store is not None else PostgresIncidentStore()

    registry = SchemaRegistryClient(schema_registry_url)
    schema_cache = registry.cache
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": group_id or f"driftdoctor-runner-{dataset}-{time.time_ns()}",
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,  # Commit offsets strictly AFTER Iceberg commit!
            "fetch.min.bytes": 65_536,
            "fetch.wait.max.ms": 50,
        }
    )
    consumer.subscribe([topic])

    t_start = time.perf_counter()
    total_consumed = 0
    total_counts = {"raw": 0, "clean": 0, "healed": 0, "quarantine": 0}
    total_commits = 0
    last_msg_time = time.monotonic()
    last_commit_time = last_msg_time
    pending_outputs: list[WindowOutput] = []
    pending_records = 0

    def _flush_batch() -> None:
        nonlocal last_commit_time, pending_records, total_commits
        if not pending_outputs:
            return
        batch = pending_outputs[:]
        pending_outputs.clear()
        pending_records = 0
        counts = active_sink.write_window_batch(batch)
        for k, v in counts.items():
            total_counts[k] += v
        incidents = [inc for out in batch for inc in out.incidents]
        if incidents and pg_store is not None:
            pg_store.record_incidents(incidents)
        _record_metrics(batch, counts, operator)
        total_commits += 1
        # Offset commit occurs strictly AFTER successful batched Iceberg + Postgres persistence.
        consumer.commit(asynchronous=False)
        last_commit_time = time.monotonic()

    def _enqueue_output(out: WindowOutput) -> None:
        nonlocal pending_records
        pending_outputs.append(out)
        pending_records += len(out.raw_records)

    try:
        while True:
            if max_messages is not None and total_consumed >= max_messages:
                break
            remaining = (
                min(consume_batch_size, max_messages - total_consumed)
                if max_messages is not None
                else consume_batch_size
            )
            msgs = consumer.consume(num_messages=max(1, remaining), timeout=0.05)
            if not msgs:
                now = time.monotonic()
                if pending_outputs and (now - last_commit_time) >= commit_interval_s:
                    _flush_batch()
                if now - last_msg_time >= idle_timeout_s:
                    break
                continue

            last_msg_time = time.monotonic()
            for msg in msgs:
                if msg.error():
                    raise RuntimeError(f"Kafka consume error: {msg.error()}")
                raw = msg.value()
                if raw is None:
                    continue
                schema_id = int.from_bytes(raw[1:5], byteorder="big")
                if schema_id not in schema_cache:
                    registry.get_parsed_schema(schema_id)
                _, decoded = decode_confluent_avro(raw, schema_cache)
                raw_headers = msg.headers()
                headers = (
                    {k: (v.decode("utf-8") if v is not None else "") for k, v in raw_headers}
                    if raw_headers
                    else None
                )
                total_consumed += 1
                out = operator.ingest(decoded, headers)
                if out is not None:
                    _enqueue_output(out)

            # Drain any pending lookback windows that hit max_lookback_delay_seconds.
            for rout in operator.drain_ready():
                _enqueue_output(rout)

            if pending_outputs and (
                pending_records >= commit_batch_records
                or (time.monotonic() - last_commit_time) >= commit_interval_s
            ):
                _flush_batch()

        for fout in operator.flush():
            _enqueue_output(fout)
        _flush_batch()
    finally:
        consumer.close()
        if pg_store is not None and hasattr(pg_store, "close"):
            pg_store.close()

    elapsed_s = time.perf_counter() - t_start
    return {
        "topic": topic,
        "dataset": dataset,
        "consumed": total_consumed,
        "routed": total_counts,
        "iceberg_commits": total_commits,
        "elapsed_s": elapsed_s,
        "events_per_s": total_consumed / max(elapsed_s, 1e-9),
        "incidents": len(operator.all_incidents),
        "incident_details": operator.all_incidents,
        "detection_latency": operator.get_detection_latency_report(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--topic", required=True, help="Kafka topic to consume")
    parser.add_argument(
        "--dataset",
        required=True,
        choices=["orders", "nyc_tlc", "intel_lab"],
    )
    parser.add_argument("--namespace", default="driftdoctor")
    parser.add_argument("--sink", choices=["iceberg", "memory"], default="iceberg")
    parser.add_argument("--window-records", type=int, default=500)
    parser.add_argument("--window-max-seconds", type=int, default=600)
    parser.add_argument("--warmup-windows", type=int, default=2)
    parser.add_argument("--max-messages", type=int, default=None)
    parser.add_argument("--idle-timeout", type=float, default=10.0)
    parser.add_argument("--metrics-port", type=int, default=8000)
    parser.add_argument("--no-metrics", action="store_true")
    parser.add_argument("--group-id", default=None)
    parser.add_argument("--consume-batch-size", type=int, default=500)
    parser.add_argument("--commit-batch-records", type=int, default=5_000)
    parser.add_argument("--commit-interval-s", type=float, default=2.0)
    parser.add_argument(
        "--bootstrap-servers",
        default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
    )
    parser.add_argument(
        "--schema-registry-url",
        default=os.getenv("SCHEMA_REGISTRY_URL", "http://localhost:8081"),
    )
    args = parser.parse_args()

    sink: StreamSink | None = InMemorySink() if args.sink == "memory" else None
    report = run_kafka_consumer(
        topic=args.topic,
        dataset=args.dataset,
        bootstrap_servers=args.bootstrap_servers,
        schema_registry_url=args.schema_registry_url,
        group_id=args.group_id,
        sink=sink,
        namespace=args.namespace,
        window_records=args.window_records,
        window_max_seconds=args.window_max_seconds,
        warmup_windows=args.warmup_windows,
        max_messages=args.max_messages,
        idle_timeout_s=args.idle_timeout,
        metrics_port=None if args.no_metrics else args.metrics_port,
        consume_batch_size=args.consume_batch_size,
        commit_batch_records=args.commit_batch_records,
        commit_interval_s=args.commit_interval_s,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
