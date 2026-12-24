"""cProfile baseline & post-optimization profiler on a `dev_phase4` Intel Lab scenario."""

from __future__ import annotations

import cProfile
import pstats
import time
from pathlib import Path

from bench.injector.apply import apply_scenario
from bench.injector.scenarios import load_scenario
from bench.replay.datasets import load_canonical_dataset
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator
from streaming.python_runner.runner import default_stream_config

SCENARIO = Path("bench/scenarios/dev_phase4/d4_lab_temp_c_to_f.yaml")


def run_once(max_records: int | None = None) -> tuple[int, float]:
    spec = load_scenario(SCENARIO)
    base_df = load_canonical_dataset("intel_lab", max_records=max_records)
    mutated_df, _, _ = apply_scenario(base_df, spec)
    op = DriftDoctorStreamOperator(default_stream_config("intel_lab"))
    sink = InMemorySink()

    rows = mutated_df.to_dict(orient="records")
    t0 = time.perf_counter()
    for row in rows:
        headers = {
            "device_id": str(row["device_id"]),
            "region": str(row["region"]),
        }
        out = op.ingest(row, headers)
        if out is not None:
            sink.write_window_batch([out])
    flushed = op.flush()
    if flushed:
        sink.write_window_batch(flushed)
    elapsed = time.perf_counter() - t0
    return len(rows), elapsed


def main() -> None:
    prof = cProfile.Profile()
    prof.enable()
    n, elapsed = run_once(max_records=15_000)
    prof.disable()

    eps = n / max(elapsed, 1e-9)
    print(f"Profiled {n} Intel Lab rows in {elapsed:.2f}s ({eps:,.0f} events/s)")
    stats = pstats.Stats(prof).sort_stats("cumtime")
    stats.print_stats(20)


if __name__ == "__main__":
    main()
