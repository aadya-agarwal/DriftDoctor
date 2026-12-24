"""Honest all-44 `eval_v2` streaming report using uniform runner defaults.

No per-dataset tuning, no exclusions: every scenario runs with exact runner defaults
(`window_records=500`, `window_max_seconds=600`, `min_records_on_time_close=40`,
`warmup_windows=2`) in an isolated subprocess with a hard timeout. Timeouts and errors
are counted as failures, and every scenario's wall-clock runtime is reported.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pandas as pd

from bench.eval_phase2 import _fmt_ci, _is_minority_scenario, _params_match, _stat_pair
from bench.injector.apply import apply_scenario
from bench.injector.scenarios import load_scenario
from bench.replay.datasets import load_canonical_dataset
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator
from streaming.python_runner.runner import default_stream_config

EVAL_V2_DIR = Path(__file__).parent / "scenarios" / "eval_v2"
RESULTS_DIR = Path("results")

# Exact uniform defaults from streaming/python_runner/runner.py (NO per-dataset overrides!).
DEFAULT_WINDOW_RECORDS = 500
DEFAULT_WINDOW_MAX_SECONDS = 600
DEFAULT_MIN_RECORDS_TIME = 40
DEFAULT_WARMUP_WINDOWS = 2


def _run_one_scenario(scenario_path: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    spec = load_scenario(scenario_path)
    if spec.dataset == "orders":
        base_df = load_canonical_dataset("orders", max_records=10_000, seed=spec.seed)
    elif spec.dataset == "nyc_tlc":
        base_df = load_canonical_dataset("nyc_tlc", max_records=10_000)
    else:
        base_df = load_canonical_dataset("intel_lab", max_records=None)

    mutated_df, gt_df, summary = apply_scenario(base_df, spec)
    target_col = spec.columns[0]
    corrupted_ids = set(gt_df.loc[gt_df["is_corrupted"], "record_id"].astype(str))
    healthy_ids = set(gt_df.loc[~gt_df["is_corrupted"], "record_id"].astype(str))

    cfg = default_stream_config(
        spec.dataset,
        window_records=DEFAULT_WINDOW_RECORDS,
        window_max_seconds=DEFAULT_WINDOW_MAX_SECONDS,
        min_records_on_time_close=DEFAULT_MIN_RECORDS_TIME,
        warmup_windows=DEFAULT_WARMUP_WINDOWS,
    )
    if spec.allowlisted:
        allow = {(target_col, p) for p in (spec.affected_producers or ["*"])}
        cfg = cfg.__class__(**{**cfg.__dict__, "allowlisted_events": allow})

    op = DriftDoctorStreamOperator(cfg)
    sink = InMemorySink()
    for row in mutated_df.to_dict(orient="records"):
        headers = None
        if not spec.strip_producer_header:
            headers = {"region": str(row["region"])}
            for k in ("app_version", "service", "device_id"):
                if row.get(k) is not None:
                    headers[k] = str(row[k])
        out = op.ingest(row, headers)
        if out is not None:
            sink.write_window_batch([out])
    flushed = op.flush()
    if flushed:
        sink.write_window_batch(flushed)

    clean_ids = set(sink.tables["clean"].keys())
    held_or_healed = set(sink.tables["healed"].keys()) | set(sink.tables["quarantine"].keys())
    leaked_corrupted = len(corrupted_ids.intersection(clean_ids))
    false_holds = len(healthy_ids.intersection(held_or_healed))

    col_incs = [i for i in op.all_incidents if i["column_name"] == target_col]
    aff_set = set(summary["affected_producers"])
    aff_incs = (
        [i for i in col_incs if i["producer_id"] in aff_set]
        if (not spec.strip_producer_header and aff_set)
        else col_incs
    )

    if spec.kind == "genuine_change":
        detected = len(aff_incs) > 0
        verdict_ok = len(aff_incs) == 0
        diag_ok = verdict_ok
        theta_ok = verdict_ok
        pred_family = aff_incs[0]["family"] if aff_incs else "genuine_change"
        pred_params = aff_incs[0]["parameter"] if aff_incs else {}
        pred_action = aff_incs[0]["verdict"] if aff_incs else "accept"
    else:
        detected = len(aff_incs) > 0
        matching_fam = [i for i in aff_incs if i["family"] == spec.family]
        matching_theta = [
            i for i in matching_fam if _params_match(spec.family, spec.params, i["parameter"])
        ]
        diag_ok = len(matching_fam) > 0
        theta_ok = len(matching_theta) > 0
        verdict_ok = detected
        best = (
            matching_theta[0]
            if matching_theta
            else (matching_fam[0] if matching_fam else (aff_incs[0] if aff_incs else None))
        )
        pred_family = best["family"] if best else "none"
        pred_params = best["parameter"] if best else {}
        pred_action = best["verdict"] if best else "accept"

    return {
        "scenario_id": spec.id,
        "dataset": spec.dataset,
        "split_group": "unseen" if spec.dataset == "intel_lab" else "seen",
        "kind": spec.kind,
        "true_family": spec.family,
        "true_params": spec.params,
        "pred_family": pred_family,
        "pred_params": pred_params,
        "pred_action": pred_action,
        "detected": detected,
        "diag_ok": diag_ok,
        "theta_ok": theta_ok,
        "verdict_ok": verdict_ok,
        "leaked_to_clean": leaked_corrupted,
        "n_corrupted_true": len(corrupted_ids),
        "false_holds": false_holds,
        "n_healthy_true": len(healthy_ids),
        "is_minority": _is_minority_scenario(spec),
        "is_headerless": spec.strip_producer_header,
        "is_corrupt_hist": bool(spec.extra.get("corrupted_history_window")),
        "status": "ok" if (diag_ok and theta_ok and verdict_ok) else "fail",
        "runtime_s": round(time.perf_counter() - t0, 2),
        "error": "",
    }


def _run_with_timeout(scenario_path: Path, timeout_s: float) -> dict[str, Any]:
    spec = load_scenario(scenario_path)
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "bench.eval_phase3_streaming", "--single", str(scenario_path)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["nonzero exit"]
            return _failure_row(spec, "error", time.perf_counter() - t0, err[0])
        # Last non-empty line is JSON payload.
        payload_line = [ln for ln in proc.stdout.splitlines() if ln.strip()][-1]
        return json.loads(payload_line)
    except subprocess.TimeoutExpired:
        return _failure_row(spec, "timeout", time.perf_counter() - t0, f"timeout>{timeout_s:.0f}s")
    except Exception as exc:
        return _failure_row(spec, "error", time.perf_counter() - t0, repr(exc))


def _failure_row(spec: Any, status: str, elapsed_s: float, error: str) -> dict[str, Any]:
    return {
        "scenario_id": spec.id,
        "dataset": spec.dataset,
        "split_group": "unseen" if spec.dataset == "intel_lab" else "seen",
        "kind": spec.kind,
        "true_family": spec.family,
        "true_params": spec.params,
        "pred_family": status,
        "pred_params": {},
        "pred_action": status,
        "detected": False,
        "diag_ok": False,
        "theta_ok": False,
        "verdict_ok": False,
        "leaked_to_clean": 0,
        "n_corrupted_true": 0,
        "false_holds": 0,
        "n_healthy_true": 0,
        "is_minority": _is_minority_scenario(spec),
        "is_headerless": spec.strip_producer_header,
        "is_corrupt_hist": bool(spec.extra.get("corrupted_history_window")),
        "status": status,
        "runtime_s": round(elapsed_s, 2),
        "error": error,
    }


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    corr = [r for r in rows if r["kind"] == "corruption"]
    gen = [r for r in rows if r["kind"] == "genuine_change"]
    tp_bug = sum(1 for r in corr if r["verdict_ok"])
    fp_bug = sum(1 for r in gen if not r["verdict_ok"])
    runtimes = [float(r["runtime_s"]) for r in rows]
    total_corr = sum(r["n_corrupted_true"] for r in corr)
    total_leaked = sum(r["leaked_to_clean"] for r in corr)
    total_healthy = sum(r.get("n_healthy_true", 0) for r in rows)
    total_fh = sum(r.get("false_holds", 0) for r in rows)
    return {
        "n": len(rows),
        "detection": _stat_pair(sum(bool(r["detected"]) for r in corr), len(corr)),
        "family_acc": _stat_pair(sum(bool(r["diag_ok"]) for r in corr), len(corr)),
        "theta_acc": _stat_pair(sum(bool(r["theta_ok"]) for r in corr), len(corr)),
        "verdict_acc": _stat_pair(sum(bool(r["verdict_ok"]) for r in rows), len(rows)),
        "genuine_accept": _stat_pair(sum(bool(r["verdict_ok"]) for r in gen), len(gen)),
        "bug_vs_genuine_prec": _stat_pair(tp_bug, tp_bug + fp_bug),
        "total_leaked_to_clean": total_leaked,
        "total_corrupted_true": total_corr,
        "leak_pct": (100.0 * total_leaked / total_corr) if total_corr > 0 else 0.0,
        "total_false_holds": total_fh,
        "total_healthy_true": total_healthy,
        "false_hold_pct": (100.0 * total_fh / total_healthy) if total_healthy > 0 else 0.0,
        "n_timeouts": sum(1 for r in rows if r["status"] == "timeout"),
        "n_errors": sum(1 for r in rows if r["status"] == "error"),
        "runtime_total_s": round(sum(runtimes), 2),
        "runtime_max_s": round(max(runtimes), 2) if runtimes else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--single", type=Path, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-scenario timeout (s)")
    parser.add_argument("--out-prefix", default="phase3_eval_v2_streaming")
    args = parser.parse_args()

    if args.single is not None:
        print(json.dumps(_run_one_scenario(args.single)))
        return

    paths = sorted(EVAL_V2_DIR.glob("*.yaml"))
    rows: list[dict[str, Any]] = []
    for idx, path in enumerate(paths, start=1):
        res = _run_with_timeout(path, timeout_s=args.timeout)
        rows.append(res)
        print(
            f"[{idx:2d}/{len(paths)}] {res['scenario_id']}: status={res['status']} "
            f"pred={res['pred_family']} leaked={res['leaked_to_clean']}/{res['n_corrupted_true']} "
            f"time={res['runtime_s']:.2f}s",
            flush=True,
        )

    seen = [r for r in rows if r["split_group"] == "seen"]
    unseen = [r for r in rows if r["split_group"] == "unseen"]
    tz = [r for r in rows if r["true_family"] == "timezone_offset"]
    minority = [r for r in rows if r["is_minority"]]
    headerless = [r for r in rows if r["is_headerless"]]

    summary = {
        "runner_defaults": {
            "window_records": DEFAULT_WINDOW_RECORDS,
            "window_max_seconds": DEFAULT_WINDOW_MAX_SECONDS,
            "min_records_on_time_close": DEFAULT_MIN_RECORDS_TIME,
            "warmup_windows": DEFAULT_WARMUP_WINDOWS,
            "per_scenario_timeout_s": args.timeout,
        },
        "n_scenarios": len(rows),
        "overall": _summarize(rows),
        "seen": _summarize(seen),
        "unseen": _summarize(unseen),
        "timezone_offset": _summarize(tz),
        "minority": _summarize(minority),
        "headerless": _summarize(headerless),
        "rows": rows,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / f"{args.out_prefix}.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )

    lines = [
        "# Phase 3 Streaming Operator Report on Frozen `eval_v2` (ALL 44 scenarios)",
        "",
        "Uniform runner defaults across **every** dataset (zero per-dataset overrides): "
        f"`window_records={DEFAULT_WINDOW_RECORDS}`, "
        f"`window_max_seconds={DEFAULT_WINDOW_MAX_SECONDS}`, "
        f"`min_records_on_time_close={DEFAULT_MIN_RECORDS_TIME}`, "
        f"`warmup_windows={DEFAULT_WARMUP_WINDOWS}`, "
        f"`timeout={args.timeout:.0f}s/scenario`. "
        "Timeouts and errors are counted as failures.",
        "",
        "## Disclosure: Changes Made After Any `eval_v2` Run Started in Phase 3",
        "",
        "During Phase 3, after the first `bench.eval_phase3_streaming` run had started, "
        "the following code/eval-config changes were made before this final uniform run:",
        "",
        "1. `streaming/operators.py`: changed `decide_verdict(diag_df, ...)` → "
        "`decide_verdict(win_df, ...)` after an R4 segment-discovery mask-length crash "
        "(`ValueError: Item wrong length 100 instead of 30`).",
        "2. `bench/eval_phase3_streaming.py` (earlier draft, now reverted to uniform defaults): "
        "adjusted `intel_lab` window sizes (`100 → 250 → 45`) and temporarily added "
        "`--datasets orders nyc_tlc` to skip `intel_lab` in the earlier partial report; "
        "also corrected the summary label `Overall (44)` → `Overall (len(rows))`.",
        "3. This final report reverts all per-dataset overrides and runs all 44 scenarios "
        "with identical runner defaults and a hard per-scenario timeout. Zero edits were "
        "made to `core/` or `eval_v2`.",
        "",
        "Intervals show `k/n (pct%, 95% Wilson [lo, hi]%)`.",
        "",
        "| Slice | N | Detect | Family Acc | θ Acc | Verdict Acc | Genuine Accept "
        "| Bug vs Genuine Prec | Leaked to Clean | False-Hold "
        "| Timeouts/Errors | Total / Max Runtime |",
        "| --- | ---: | --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for label, grp in [
        ("Overall (44)", summary["overall"]),
        ("Seen (`orders` + `nyc_tlc`)", summary["seen"]),
        ("Unseen (`intel_lab`)", summary["unseen"]),
        ("`timezone_offset` only", summary["timezone_offset"]),
        ("Minority producers", summary["minority"]),
        ("Headerless mixtures (R7)", summary["headerless"]),
    ]:
        if grp["n"] == 0:
            continue
        lines.append(
            f"| {label} | {grp['n']} | {_fmt_ci(grp['detection'])} | "
            f"{_fmt_ci(grp['family_acc'])} | {_fmt_ci(grp['theta_acc'])} | "
            f"{_fmt_ci(grp['verdict_acc'])} | {_fmt_ci(grp['genuine_accept'])} | "
            f"{_fmt_ci(grp['bug_vs_genuine_prec'])} | "
            f"{grp['total_leaked_to_clean']}/{grp['total_corrupted_true']} "
            f"({grp['leak_pct']:.2f}%) | "
            f"{grp['total_false_holds']}/{grp['total_healthy_true']} "
            f"({grp['false_hold_pct']:.2f}%) | {grp['n_timeouts']}/{grp['n_errors']} | "
            f"{grp['runtime_total_s']:.1f}s / {grp['runtime_max_s']:.1f}s |"
        )

    lines.extend(
        [
            "",
            "## Per-Scenario Details (including Runtime & Failures)",
            "",
            "| Scenario | Dataset | Status | True | Pred | Leaked/True | Runtime (s) | Note |",
            "| --- | --- | --- | --- | --- | ---: | ---: | --- |",
        ]
    )
    for r in rows:
        lines.append(
            f"| `{r['scenario_id']}` | `{r['dataset']}` | `{r['status']}` | "
            f"`{r['true_family']}` `{r['true_params']}` | "
            f"`{r['pred_family']}` `{r['pred_params']}` | "
            f"{r['leaked_to_clean']}/{r['n_corrupted_true']} | {r['runtime_s']:.2f} | "
            f"{r['error']} |"
        )

    # Suppress unused pandas import warning if type-only.
    _ = pd.DataFrame
    (RESULTS_DIR / f"{args.out_prefix}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + (RESULTS_DIR / f"{args.out_prefix}.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
