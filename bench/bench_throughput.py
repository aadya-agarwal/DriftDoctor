"""Phase 4a throughput & lookback-delay benchmark.

Measures:
1. Operator-only sustained `events/s` and per-record `p50/p95/p99` latency (µs) across
   `orders`, `nyc_tlc`, and `intel_lab` (target >= 5,000 events/s).
2. Lookback buffer delay: median & p95 time/records until healthy records reach `clean`,
   comparing `enable_lookback=False` vs `enable_lookback=True` per dataset.
3. Optional `--live-kafka`: end-to-end Kafka -> Python runner -> SeaweedFS Iceberg `events/s`.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import platform
import time
from pathlib import Path

import numpy as np

from bench.replay.datasets import load_canonical_dataset
from bench.replay.orders_generator import generate_orders
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator
from streaming.python_runner.runner import default_stream_config


def _hardware_summary() -> str:
    cpu = platform.processor()
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
        ) as k:
            cpu = str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
    except Exception:
        pass
    ram_gb = 0.0
    try:

        class _Mem(ctypes.Structure):
            _fields_ = [
                ("l", ctypes.c_ulong),
                ("p", ctypes.c_ulong),
                ("tp", ctypes.c_ulonglong),
                ("ap", ctypes.c_ulonglong),
                ("tpf", ctypes.c_ulonglong),
                ("apf", ctypes.c_ulonglong),
                ("tv", ctypes.c_ulonglong),
                ("av", ctypes.c_ulonglong),
                ("ae", ctypes.c_ulonglong),
            ]

        m = _Mem()
        m.l = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))  # type: ignore[attr-defined]
        ram_gb = m.tp / (1024**3)
    except Exception:
        pass
    return f"{cpu} ({os.cpu_count()} logical cores), {ram_gb:.1f} GB RAM, {platform.platform()}"


def bench_operator(dataset: str, *, enable_lookback: bool) -> dict[str, float]:
    if dataset == "orders":
        df = generate_orders(20_000, seed=42)
    elif dataset == "nyc_tlc":
        df = load_canonical_dataset("nyc_tlc", max_records=10_000)
    else:
        df = load_canonical_dataset("intel_lab", max_records=20_000)

    cfg = default_stream_config(dataset)
    cfg = cfg.__class__(**{**cfg.__dict__, "enable_lookback": enable_lookback})
    op = DriftDoctorStreamOperator(cfg)
    sink = InMemorySink()

    rows = df.to_dict(orient="records")
    hdr_key = "app_version" if dataset == "orders" else "device_id"
    headers_list = [{hdr_key: str(r[hdr_key]), "region": str(r["region"])} for r in rows]

    lat_us = np.empty(len(rows), dtype=np.float64)
    delay_recs: list[int] = []
    delay_secs: list[int] = []

    t_start = time.perf_counter()
    for i, (row, hdr) in enumerate(zip(rows, headers_list, strict=True)):
        ti = time.perf_counter()
        out = op.ingest(row, hdr)
        if out is not None:
            delay_recs.extend(out.clean_delay_records)
            delay_secs.extend(out.clean_delay_seconds)
            sink.write_window_batch([out])
        if (i + 1) % 250 == 0:
            for rout in op.drain_ready():
                delay_recs.extend(rout.clean_delay_records)
                delay_secs.extend(rout.clean_delay_seconds)
                sink.write_window_batch([rout])
        lat_us[i] = (time.perf_counter() - ti) * 1e6
    flushed = op.flush()
    for out in flushed:
        delay_recs.extend(out.clean_delay_records)
        delay_secs.extend(out.clean_delay_seconds)
    if flushed:
        sink.write_window_batch(flushed)
    total_s = time.perf_counter() - t_start

    return {
        "n_records": float(len(rows)),
        "elapsed_s": total_s,
        "events_per_s": len(rows) / max(total_s, 1e-9),
        "p50_us": float(np.quantile(lat_us, 0.50)),
        "p95_us": float(np.quantile(lat_us, 0.95)),
        "p99_us": float(np.quantile(lat_us, 0.99)),
        "delay_recs_med": float(np.median(delay_recs)) if delay_recs else 0.0,
        "delay_recs_p95": float(np.quantile(delay_recs, 0.95)) if delay_recs else 0.0,
        "delay_secs_med": float(np.median(delay_secs)) if delay_secs else 0.0,
        "delay_secs_p95": float(np.quantile(delay_secs, 0.95)) if delay_secs else 0.0,
    }


def bench_live_kafka_iceberg() -> dict[str, float]:
    from bench.injector.scenarios import load_scenario
    from bench.replay.replayer import run_replay
    from healing.iceberg_store import IcebergS3Sink, S3IcebergConfig
    from healing.incident_store import PostgresIncidentStore
    from streaming.python_runner.runner import _load_dotenv_if_present, run_kafka_consumer

    _load_dotenv_if_present(Path(".env"))
    spec = load_scenario(Path("bench/scenarios/orders_scale_x100_v42.yaml"))
    run_id = str(time.time_ns())
    topic = f"driftdoctor.bench.{run_id}"
    ns = f"dd_b_{run_id[-8:]}"
    tmp = Path("data/runs_bench")
    run_replay(spec, output_dir=tmp, topic=topic, max_records=10_000, dry_run=False)

    sink = IcebergS3Sink(S3IcebergConfig.from_env(namespace=ns))
    t0 = time.perf_counter()
    report = run_kafka_consumer(
        topic=topic,
        dataset="orders",
        sink=sink,
        incident_store=PostgresIncidentStore(),
        namespace=ns,
        max_messages=10_000,
        idle_timeout_s=3.0,
        metrics_port=None,
    )
    elapsed = time.perf_counter() - t0
    return {
        "n_records": float(report["consumed"]),
        "elapsed_s": elapsed,
        "events_per_s": report["consumed"] / max(elapsed, 1e-9),
        "iceberg_commits": float(report.get("iceberg_commits", 0)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-kafka", action="store_true")
    args = parser.parse_args()

    print(f"Hardware: {_hardware_summary()}")
    print("\n## Operator-only throughput & lookback delay\n")
    print(
        "| Dataset | Lookback | Records | Events/s | p50/p95/p99 (µs) "
        "| Clean Delay med/p95 (recs) | Clean Delay med/p95 (s) |"
    )
    print("| --- | --- | ---: | ---: | --- | --- | --- |")
    for ds in ("orders", "nyc_tlc", "intel_lab"):
        for lb in (False, True):
            r = bench_operator(ds, enable_lookback=lb)
            print(
                f"| `{ds}` | {lb} | {int(r['n_records']):,} | {r['events_per_s']:,.0f} | "
                f"{r['p50_us']:.0f}/{r['p95_us']:.0f}/{r['p99_us']:.0f} | "
                f"{r['delay_recs_med']:.0f}/{r['delay_recs_p95']:.0f} | "
                f"{r['delay_secs_med']:.0f}/{r['delay_secs_p95']:.0f} |"
            )

    if args.live_kafka:
        k = bench_live_kafka_iceberg()
        print(
            f"\nEnd-to-end Kafka -> Python runner -> SeaweedFS Iceberg: "
            f"{int(k['n_records']):,} records in {k['elapsed_s']:.2f}s "
            f"({k['events_per_s']:,.0f} events/s, {int(k['iceberg_commits'])} Iceberg commits)"
        )


if __name__ == "__main__":
    main()
