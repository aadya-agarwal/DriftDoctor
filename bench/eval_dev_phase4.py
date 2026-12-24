"""Phase 4a dev evaluation: leakage vs false-hold rate, cold start, and lookback delay.

Runs strictly on `bench/scenarios/dev_phase4/` (NEVER touches `eval_v2` or `eval_final`).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import numpy as np

from bench.eval_phase2 import _params_match
from bench.injector.apply import apply_scenario
from bench.injector.scenarios import ScenarioSpec, load_scenario
from bench.replay.datasets import load_canonical_dataset
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator
from streaming.python_runner.runner import default_stream_config

DEV4_DIR = Path(__file__).parent / "scenarios" / "dev_phase4"


def run_dev4_scenario(
    spec: ScenarioSpec,
    *,
    enable_lookback: bool = True,
    headerless_band: tuple[float, float] = (0.08, 0.85),
    changepoint_z: float = 2.8,
) -> dict[str, Any]:
    if spec.dataset == "orders":
        base = load_canonical_dataset("orders", max_records=10_000, seed=spec.seed)
    elif spec.dataset == "nyc_tlc":
        base = load_canonical_dataset("nyc_tlc", max_records=10_000)
    else:
        base = load_canonical_dataset("intel_lab", max_records=None)

    mutated_df, gt_df, summary = apply_scenario(base, spec)
    corrupted_ids = set(gt_df.loc[gt_df["is_corrupted"], "record_id"].astype(str))
    healthy_ids = set(gt_df.loc[~gt_df["is_corrupted"], "record_id"].astype(str))
    target_col = spec.columns[0]

    cfg = default_stream_config(spec.dataset)
    allow = (
        {(target_col, p) for p in (spec.affected_producers or ["*"])} if spec.allowlisted else set()
    )
    cfg = cfg.__class__(
        **{
            **cfg.__dict__,
            "enable_lookback": enable_lookback,
            "headerless_ambiguity_band": headerless_band,
            "changepoint_z_threshold": changepoint_z,
            "allowlisted_events": allow,
        }
    )

    op = DriftDoctorStreamOperator(cfg)
    sink = InMemorySink()
    delay_recs: list[int] = []
    delay_secs: list[int] = []

    t0 = time.perf_counter()
    for i, row in enumerate(mutated_df.to_dict(orient="records")):
        headers = None
        if not spec.strip_producer_header:
            headers = {"region": str(row["region"])}
            for k in ("app_version", "service", "device_id"):
                if row.get(k) is not None:
                    headers[k] = str(row[k])
        out = op.ingest(row, headers)
        if out is not None:
            delay_recs.extend(out.clean_delay_records)
            delay_secs.extend(out.clean_delay_seconds)
            sink.write_window_batch([out])
        if (i + 1) % 250 == 0:
            for rout in op.drain_ready():
                delay_recs.extend(rout.clean_delay_records)
                delay_secs.extend(rout.clean_delay_seconds)
                sink.write_window_batch([rout])
    flushed = op.flush()
    for out in flushed:
        delay_recs.extend(out.clean_delay_records)
        delay_secs.extend(out.clean_delay_seconds)
    if flushed:
        sink.write_window_batch(flushed)
    elapsed = time.perf_counter() - t0

    clean_ids = set(sink.tables["clean"].keys())
    held_or_healed = set(sink.tables["healed"].keys()) | set(sink.tables["quarantine"].keys())
    leaked = len(corrupted_ids.intersection(clean_ids))
    false_holds = len(healthy_ids.intersection(held_or_healed))

    col_incs = [i for i in op.all_incidents if i["column_name"] == target_col]
    aff_set = set(summary["affected_producers"])
    aff_incs = (
        [i for i in col_incs if i["producer_id"] in aff_set]
        if (not spec.strip_producer_header and aff_set)
        else col_incs
    )
    if spec.kind == "genuine_change":
        ok = len(aff_incs) == 0
    else:
        ok = any(
            i["family"] == spec.family and _params_match(spec.family, spec.params, i["parameter"])
            for i in aff_incs
        )

    return {
        "scenario_id": spec.id,
        "dataset": spec.dataset,
        "kind": spec.kind,
        "is_headerless": spec.strip_producer_header,
        "ok": ok,
        "leaked": leaked,
        "n_corrupted": len(corrupted_ids),
        "false_holds": false_holds,
        "n_healthy": len(healthy_ids),
        "runtime_s": elapsed,
        "events_per_s": len(mutated_df) / max(elapsed, 1e-9),
        "delay_recs_med": float(np.median(delay_recs)) if delay_recs else 0.0,
        "delay_recs_p95": float(np.quantile(delay_recs, 0.95)) if delay_recs else 0.0,
        "delay_secs_med": float(np.median(delay_secs)) if delay_secs else 0.0,
        "delay_secs_p95": float(np.quantile(delay_secs, 0.95)) if delay_secs else 0.0,
    }


def main() -> None:
    specs = [load_scenario(p) for p in sorted(DEV4_DIR.glob("*.yaml"))]
    rows = [run_dev4_scenario(s, enable_lookback=True) for s in specs]
    print(f"{'Scenario':32s} {'OK':5s} {'Leaked':>12s} {'FalseHold':>14s} {'Time':>6s} {'EPS':>8s}")
    for r in rows:
        lp = (100.0 * r["leaked"] / r["n_corrupted"]) if r["n_corrupted"] else 0.0
        fp = (100.0 * r["false_holds"] / r["n_healthy"]) if r["n_healthy"] else 0.0
        print(
            f"{r['scenario_id']:32s} {str(r['ok']):5s} "
            f"{r['leaked']:4d}/{r['n_corrupted']:<5d}({lp:4.1f}%) "
            f"{r['false_holds']:4d}/{r['n_healthy']:<5d}({fp:4.1f}%) "
            f"{r['runtime_s']:5.2f}s {r['events_per_s']:7,.0f}"
        )

    tot_l = sum(r["leaked"] for r in rows)
    tot_c = sum(r["n_corrupted"] for r in rows)
    tot_f = sum(r["false_holds"] for r in rows)
    tot_h = sum(r["n_healthy"] for r in rows)
    hl_l = sum(r["leaked"] for r in rows if r["is_headerless"])
    hl_c = sum(r["n_corrupted"] for r in rows if r["is_headerless"])
    gen_ok = sum(r["ok"] for r in rows if r["kind"] == "genuine_change")
    gen_n = sum(1 for r in rows if r["kind"] == "genuine_change")
    print("\n--- dev_phase4 SUMMARY ---")
    print(f"All OK: {sum(r['ok'] for r in rows)}/{len(rows)} | Genuine accept: {gen_ok}/{gen_n}")
    print(f"Overall leaked-to-clean: {tot_l}/{tot_c} ({100 * tot_l / max(1, tot_c):.2f}%)")
    print(f"Headerless leaked-to-clean: {hl_l}/{hl_c} ({100 * hl_l / max(1, hl_c):.2f}%)")
    print(f"Overall false-hold rate: {tot_f}/{tot_h} ({100 * tot_f / max(1, tot_h):.2f}%)")


if __name__ == "__main__":
    main()
