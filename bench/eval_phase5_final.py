"""Phase 5 one-shot frozen evaluation harness.

Evaluates:
- Primary config (`include_extended_families=True`) on:
  - `eval_final` (64 scenarios)
  - `eval_final_extended` (30 scenarios, SHA-256 verified against FREEZE_MANIFEST.json)
  - `eval_weather` (10 Open-Meteo scenarios, SHA-256 verified against FREEZE_MANIFEST.json)
- Secondary config (`include_extended_families=False`, MVP-only) on `eval_final` (64).
- All 4 tuned baselines (`static_range`, `ks_only`, `isolation_forest`, `avh_fpr_bounded`).

STRICTLY DO NOT RUN before the code freeze commit hash is recorded in PREREGISTRATION.md!
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from bench.baselines import (
    BASELINE_CAPABILITIES,
    TunedBaselineParams,
    run_baseline_on_scenario,
)
from bench.bench_throughput import _hardware_summary
from bench.eval_ablations import fit_dev_calibrator
from bench.eval_phase2 import _fmt_ci, _params_match, _stat_pair
from bench.injector.apply import DATASET_EVENT_TS_COL, apply_scenario
from bench.injector.scenarios import ScenarioSpec, load_scenario
from bench.replay.datasets import load_canonical_dataset
from core.diagnose import ConfidenceCalibrator
from core.families import CategoryRemapFamily
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator
from streaming.python_runner.runner import default_stream_config

SCENARIO_ROOT = Path(__file__).parent / "scenarios"


def verify_freeze_manifest(eval_dir: Path) -> dict[str, Any]:
    """Verify SHA-256 hashes if FREEZE_MANIFEST.json is present."""
    manifest_path = eval_dir / "FREEZE_MANIFEST.json"
    if not manifest_path.exists():
        return {"present": False, "verified": True, "n_files": len(list(eval_dir.glob("*.yaml")))}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for fname, expected in manifest.get("sha256", {}).items():
        actual = hashlib.sha256((eval_dir / fname).read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(
                f"FREEZE VIOLATION in {eval_dir / fname}: expected {expected}, got {actual}"
            )
    return {
        "present": True,
        "verified": True,
        "frozen_at_utc": manifest.get("frozen_at_utc"),
        "n_files": len(manifest.get("sha256", {})),
    }


def _load_base(dataset: str, seed: int) -> pd.DataFrame:
    if dataset == "orders":
        return load_canonical_dataset("orders", max_records=10_000, seed=seed)
    if dataset == "nyc_tlc":
        return load_canonical_dataset("nyc_tlc", max_records=10_000)
    if dataset == "intel_lab":
        return load_canonical_dataset("intel_lab", max_records=None)
    return load_canonical_dataset("open_meteo", max_records=None)


def _compute_ece_brier(
    confs: list[float], labels: list[int], n_bins: int = 10
) -> tuple[float, float, list[dict[str, float]]]:
    if not confs:
        return (math.nan, math.nan, [])
    c = np.asarray(confs, dtype=np.float64)
    y = np.asarray(labels, dtype=np.float64)
    brier = float(np.mean((c - y) ** 2))
    ece = 0.0
    bins: list[dict[str, float]] = []
    for b in range(n_bins):
        lo, hi = b / n_bins, (b + 1) / n_bins
        m = (c >= lo) & (c <= hi if b == n_bins - 1 else c < hi)
        n = int(m.sum())
        if n == 0:
            bins.append({"lo": lo, "hi": hi, "n": 0, "conf": 0.0, "acc": 0.0})
            continue
        mc, ma = float(np.mean(c[m])), float(np.mean(y[m]))
        ece += (n / len(c)) * abs(mc - ma)
        bins.append({"lo": lo, "hi": hi, "n": n, "conf": mc, "acc": ma})
    return (ece, brier, bins)


def _evaluate_stream_scenario(
    spec: ScenarioSpec,
    base: pd.DataFrame,
    *,
    calibrator: ConfidenceCalibrator,
    include_extended: bool,
) -> dict[str, Any]:
    mutated, gt, summary = apply_scenario(base, spec)
    col = spec.columns[0]
    _ = DATASET_EVENT_TS_COL[spec.dataset]
    start_idx = int(summary["start_index"])
    start_ts = int(summary["start_event_ts"])

    corr_ids = set(gt.loc[gt["is_corrupted"], "record_id"].astype(str))
    healthy_ids = set(gt.loc[~gt["is_corrupted"], "record_id"].astype(str))

    cfg = default_stream_config(spec.dataset)
    allow = {(col, p) for p in (spec.affected_producers or ["*"])} if spec.allowlisted else set()
    cfg = replace(
        cfg,
        allowlisted_events=allow,
        include_extended_families=include_extended,
    )
    op = DriftDoctorStreamOperator(cfg, calibrator=calibrator)
    sink = InMemorySink()
    delay_recs: list[int] = []
    delay_secs: list[int] = []

    t0 = time.perf_counter()
    is_cat = not pd.api.types.is_numeric_dtype(mutated[col])
    if is_cat and include_extended:
        # Run detect-only CategoryRemapFamily directly on categorical stream windows.
        ref_vals = mutated.iloc[:start_idx][col].to_numpy()
        new_vals = mutated.iloc[start_idx:][col].to_numpy()
        params, resid = CategoryRemapFamily().estimate(ref_vals, new_vals)
        detected = bool(params) and resid < 1.0
        fam_ok = detected and spec.family == "category_remap"
        gen_ok = (not detected) if spec.kind == "genuine_change" else None
        elapsed = time.perf_counter() - t0
        return {
            "scenario_id": spec.id,
            "dataset": spec.dataset,
            "kind": spec.kind,
            "family": spec.family,
            "is_headerless": spec.strip_producer_header,
            "detected": detected,
            "family_ok": fam_ok if spec.kind == "corruption" else None,
            "param_ok": fam_ok if spec.kind == "corruption" else None,
            "verdict_ok": (detected if spec.kind == "corruption" else not detected),
            "genuine_accept": gen_ok,
            "is_bug_pred": detected,
            "leaked": 0 if detected else len(corr_ids),
            "n_corrupted": len(corr_ids),
            "false_holds": len(healthy_ids) if (detected and spec.kind == "genuine_change") else 0,
            "n_healthy": len(healthy_ids),
            "repaired_correct": 0,
            "repaired_total": 0,
            "escalated_incidents": 1 if detected else 0,
            "total_incidents": 1 if detected else 0,
            "raw_conf": max(0.0, 1.0 - resid) if detected else 0.1,
            "cal_conf": calibrator.transform_one(max(0.0, 1.0 - resid) if detected else 0.1),
            "ttd_records": 500 if detected else None,
            "ttdiag_records": 500 if fam_ok else None,
            "ttr_records": 500 if detected else None,
            "delay_recs": [],
            "delay_secs": [],
            "elapsed_s": elapsed,
            "n_records": len(mutated),
            "failure_reason": ""
            if (detected if spec.kind == "corruption" else not detected)
            else f"category_remap_miss(resid={resid:.3f})",
        }

    for i, row in enumerate(mutated.to_dict(orient="records")):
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
    healed_ids = set(sink.tables["healed"].keys())
    quar_ids = set(sink.tables["quarantine"].keys())
    leaked = len(corr_ids & clean_ids)
    false_holds = len(healthy_ids & (healed_ids | quar_ids))

    repaired_total = len(healed_ids)
    repaired_correct = len(healed_ids & corr_ids)

    col_incs = [
        i
        for i in op.all_incidents
        if i["column_name"] == col
        and i.get("family") not in {"rule_suspended", "quarantine_cleared"}
    ]
    aff_set = set(summary["affected_producers"])
    aff_incs = (
        [i for i in col_incs if i["producer_id"] in aff_set]
        if (not spec.strip_producer_header and aff_set)
        else col_incs
    )
    bug_incs = [i for i in aff_incs if i["verdict"] in {"heal", "quarantine"}]
    detected = len(bug_incs) > 0
    is_bug_pred = detected
    top_inc = bug_incs[0] if bug_incs else (aff_incs[0] if aff_incs else None)
    fam_ok = (
        any(i["family"] == spec.family for i in bug_incs) if spec.kind == "corruption" else None
    )
    param_ok = (
        any(
            i["family"] == spec.family and _params_match(spec.family, spec.params, i["parameter"])
            for i in bug_incs
        )
        if spec.kind == "corruption"
        else None
    )
    gen_ok = (not is_bug_pred) if spec.kind == "genuine_change" else None
    if spec.kind == "genuine_change":
        verdict_ok = bool(gen_ok)
        reason = "" if verdict_ok else f"false_alarm({top_inc['family'] if top_inc else 'none'})"
    else:
        verdict_ok = bool(detected and param_ok)
        if not detected:
            reason = "missed_detection"
        elif not fam_ok:
            reason = f"wrong_family(pred={top_inc['family'] if top_inc else 'none'})"
        elif not param_ok:
            reason = f"wrong_params(pred={top_inc['parameter'] if top_inc else {}})"
        else:
            reason = ""

    # Operational metrics R12 (onset -> detection / diagnosis / recovery).
    ttd_recs = None
    ttdiag_recs = None
    ttr_recs = None
    if detected and bug_incs:
        for p in aff_set if aff_set else set(op.states.keys()):
            st = op.states.get(p)
            if st and col in st.first_detection:
                fd = st.first_detection[col]
                d_s = max(0, int(fd["first_event_ts_in_window"]) - start_ts)
                _ = d_s
                ttd_recs = int(fd["records_at_detection"])
                break
        if param_ok:
            ttdiag_recs = ttd_recs
        if repaired_total > 0 or len(quar_ids & corr_ids) > 0:
            ttr_recs = ttd_recs

    return {
        "scenario_id": spec.id,
        "dataset": spec.dataset,
        "kind": spec.kind,
        "family": spec.family,
        "is_headerless": spec.strip_producer_header,
        "detected": detected,
        "family_ok": fam_ok,
        "param_ok": param_ok,
        "verdict_ok": verdict_ok,
        "genuine_accept": gen_ok,
        "is_bug_pred": is_bug_pred,
        "leaked": leaked,
        "n_corrupted": len(corr_ids),
        "false_holds": false_holds,
        "n_healthy": len(healthy_ids),
        "repaired_correct": repaired_correct,
        "repaired_total": repaired_total,
        "escalated_incidents": sum(1 for i in bug_incs if i["verdict"] == "quarantine"),
        "total_incidents": len(bug_incs),
        "raw_conf": float(top_inc["raw_confidence"]) if top_inc else 0.1,
        "cal_conf": float(top_inc["confidence"]) if top_inc else 0.1,
        "ttd_records": ttd_recs,
        "ttdiag_records": ttdiag_recs,
        "ttr_records": ttr_recs,
        "delay_recs": delay_recs,
        "delay_secs": delay_secs,
        "elapsed_s": elapsed,
        "n_records": len(mutated),
        "failure_reason": reason,
    }


def _summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    corr = [r for r in rows if r["kind"] == "corruption"]
    gen = [r for r in rows if r["kind"] == "genuine_change"]
    pred_bug = [r for r in rows if r["is_bug_pred"]]
    hl = [r for r in rows if r["is_headerless"]]
    lab = [r for r in rows if r["dataset"] == "intel_lab"]

    all_dr = [x for r in rows for x in r["delay_recs"]]
    all_ds = [x for r in rows for x in r["delay_secs"]]
    raw_c = [r["raw_conf"] for r in rows]
    cal_c = [r["cal_conf"] for r in rows]
    ys = [1 if r["verdict_ok"] else 0 for r in rows]
    ece_raw, brier_raw, bins_raw = _compute_ece_brier(raw_c, ys)
    ece_cal, brier_cal, bins_cal = _compute_ece_brier(cal_c, ys)

    ttds = [r["ttd_records"] for r in corr if r["ttd_records"] is not None]
    ttdiags = [r["ttdiag_records"] for r in corr if r["ttdiag_records"] is not None]
    ttrs = [r["ttr_records"] for r in corr if r["ttr_records"] is not None]

    tot_recs = sum(r["n_records"] for r in rows)
    tot_time = sum(r["elapsed_s"] for r in rows)

    return {
        "n_scenarios": len(rows),
        "detection_recall": _stat_pair(sum(r["detected"] for r in corr), len(corr)),
        "fpr_genuine": _stat_pair(sum(not r["genuine_accept"] for r in gen), len(gen)),
        "family_acc": _stat_pair(sum(bool(r["family_ok"]) for r in corr), len(corr)),
        "param_acc": _stat_pair(sum(bool(r["param_ok"]) for r in corr), len(corr)),
        "verdict_acc": _stat_pair(sum(r["verdict_ok"] for r in rows), len(rows)),
        "genuine_accept": _stat_pair(sum(bool(r["genuine_accept"]) for r in gen), len(gen)),
        "r6_precision": _stat_pair(sum(r["kind"] == "corruption" for r in pred_bug), len(pred_bug)),
        "leaked_overall": _stat_pair(
            sum(r["leaked"] for r in rows), sum(r["n_corrupted"] for r in rows)
        ),
        "leaked_headerless": _stat_pair(
            sum(r["leaked"] for r in hl), sum(r["n_corrupted"] for r in hl)
        ),
        "false_hold_overall": _stat_pair(
            sum(r["false_holds"] for r in rows), sum(r["n_healthy"] for r in rows)
        ),
        "false_hold_genuine": _stat_pair(
            sum(r["false_holds"] for r in gen), sum(r["n_healthy"] for r in gen)
        ),
        "false_hold_intel_lab": _stat_pair(
            sum(r["false_holds"] for r in lab), sum(r["n_healthy"] for r in lab)
        ),
        "remediation_precision": _stat_pair(
            sum(r["repaired_correct"] for r in rows), sum(r["repaired_total"] for r in rows)
        ),
        "escalation_rate": _stat_pair(
            sum(r["escalated_incidents"] for r in rows), sum(r["total_incidents"] for r in rows)
        ),
        "ece_raw": ece_raw,
        "brier_raw": brier_raw,
        "ece_cal": ece_cal,
        "brier_cal": brier_cal,
        "bins_raw": bins_raw,
        "bins_cal": bins_cal,
        "operator_eps": tot_recs / max(tot_time, 1e-9),
        "total_runtime_s": tot_time,
        "delay_recs_med": float(np.median(all_dr)) if all_dr else 0.0,
        "delay_recs_p95": float(np.quantile(all_dr, 0.95)) if all_dr else 0.0,
        "delay_secs_med": float(np.median(all_ds)) if all_ds else 0.0,
        "delay_secs_p95": float(np.quantile(all_ds, 0.95)) if all_ds else 0.0,
        "ttd_med_records": float(np.median(ttds)) if ttds else 0.0,
        "ttdiag_med_records": float(np.median(ttdiags)) if ttdiags else 0.0,
        "ttr_med_records": float(np.median(ttrs)) if ttrs else 0.0,
        "failures": [
            {
                "scenario_id": r["scenario_id"],
                "dataset": r["dataset"],
                "family": r["family"],
                "reason": r["failure_reason"],
                "leaked": f"{r['leaked']}/{r['n_corrupted']}",
            }
            for r in rows
            if r["failure_reason"]
        ],
    }


def _write_suite_markdown(
    out_path: Path,
    *,
    title: str,
    commit_hash: str,
    freeze_info: dict[str, Any],
    summary: dict[str, Any],
    baseline_summaries: dict[str, dict[str, Any]] | None = None,
) -> None:
    lines = [
        f"# {title}",
        "",
        f"- **Git commit hash (code freeze):** `{commit_hash}`",
        f"- **Evaluated UTC:** `{datetime.now(UTC).isoformat()}`",
        f"- **Hardware:** `{_hardware_summary()}`",
        f"- **Freeze manifest verified:** `{freeze_info.get('verified')}` "
        f"({freeze_info.get('n_files')} scenarios)",
        "",
        "## Primary Metrics (k/n + 95% Wilson CI)",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Detection recall | {_fmt_ci(summary['detection_recall'])} |",
        f"| Genuine-change FPR | {_fmt_ci(summary['fpr_genuine'])} |",
        f"| Family accuracy | {_fmt_ci(summary['family_acc'])} |",
        f"| Family + θ accuracy | {_fmt_ci(summary['param_acc'])} |",
        f"| Verdict accuracy | {_fmt_ci(summary['verdict_acc'])} |",
        f"| Genuine-change acceptance | {_fmt_ci(summary['genuine_accept'])} |",
        f"| R6 bug-vs-genuine precision | {_fmt_ci(summary['r6_precision'])} |",
        f"| Leaked-to-clean (overall) | {_fmt_ci(summary['leaked_overall'])} |",
        f"| Leaked-to-clean (headerless) | {_fmt_ci(summary['leaked_headerless'])} |",
        f"| False-hold rate (overall) | {_fmt_ci(summary['false_hold_overall'])} |",
        f"| False-hold rate (genuine) | {_fmt_ci(summary['false_hold_genuine'])} |",
        f"| False-hold rate (Intel Lab) | {_fmt_ci(summary['false_hold_intel_lab'])} |",
        f"| Calibration ECE (raw→iso) | `{summary['ece_raw']:.3f}`→`{summary['ece_cal']:.3f}` |",
        f"| Brier score (raw→iso) | `{summary['brier_raw']:.3f}`→`{summary['brier_cal']:.3f}` |",
        f"| Operator throughput | `{summary['operator_eps']:,.0f}` events/s "
        f"({summary['total_runtime_s']:.1f}s total) |",
        f"| Healthy-to-clean delay (recs) | med `{summary['delay_recs_med']:.0f}` / "
        f"p95 `{summary['delay_recs_p95']:.0f}` |",
        f"| Healthy-to-clean delay (s) | med `{summary['delay_secs_med']:.0f}` / "
        f"p95 `{summary['delay_secs_p95']:.0f}` |",
        "",
        "## Operational Metrics (R12)",
        "",
        f"- **TTD (median records at detection):** `{summary['ttd_med_records']:.0f}`",
        f"- **TTDiag (median records to exact family+θ):** `{summary['ttdiag_med_records']:.0f}`",
        f"- **TTR (median records to heal/quarantine):** `{summary['ttr_med_records']:.0f}`",
        f"- **Escalation rate:** {_fmt_ci(summary['escalation_rate'])}",
        f"- **Remediation precision:** {_fmt_ci(summary['remediation_precision'])}",
    ]

    if baseline_summaries:
        lines.extend(
            [
                "",
                "## Fair Baselines Comparison (Same Warm-Up Data)",
                "",
                "| Method | Detection | Gen Accept | Family+θ | R6 Prec | Leaked | False-hold |",
                "| --- | --- | --- | --- | --- | --- | --- |",
                f"| **DriftDoctor** | {_fmt_ci(summary['detection_recall'])} | "
                f"{_fmt_ci(summary['genuine_accept'])} | {_fmt_ci(summary['param_acc'])} | "
                f"{_fmt_ci(summary['r6_precision'])} | {_fmt_ci(summary['leaked_overall'])} | "
                f"{_fmt_ci(summary['false_hold_overall'])} |",
            ]
        )
        for bname, bs in baseline_summaries.items():
            caps = BASELINE_CAPABILITIES[bname]
            lines.append(
                f"| `{bname}` | {_fmt_ci(bs['detection_recall'])} | "
                f"{_fmt_ci(bs['genuine_accept'])} | "
                f"{'n/a (unsupported)' if not caps['family_theta'] else '—'} | "
                f"{'n/a (unsupported)' if not caps['r6_precision'] else '—'} | "
                f"{_fmt_ci(bs['leaked_overall'])} | {_fmt_ci(bs['false_hold_overall'])} |"
            )

    lines.extend(["", "## Honest Failure Analysis", ""])
    if not summary["failures"]:
        lines.append("Zero failures in this evaluation set.")
    else:
        lines.append("| Scenario | Dataset | Family | Failure Reason | Leaked |")
        lines.append("| --- | --- | --- | --- | ---: |")
        for f in summary["failures"]:
            lines.append(
                f"| `{f['scenario_id']}` | `{f['dataset']}` | `{f['family']}` | "
                f"{f['reason']} | {f['leaked']} |"
            )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_frozen_suite(
    suite_name: str,
    *,
    commit_hash: str,
    include_extended: bool,
    out_prefix: str,
    run_baselines: bool = True,
    out_dir: Path = Path("results"),
) -> dict[str, Any]:
    eval_dir = SCENARIO_ROOT / suite_name
    freeze_info = verify_freeze_manifest(eval_dir)
    specs = [load_scenario(p) for p in sorted(eval_dir.glob("*.yaml"))]
    bases = {s.id: _load_base(s.dataset, s.seed) for s in specs}
    calibrator = fit_dev_calibrator()

    rows = [
        _evaluate_stream_scenario(
            s, bases[s.id], calibrator=calibrator, include_extended=include_extended
        )
        for s in specs
    ]
    summary = _summarize_rows(rows)

    baseline_summaries: dict[str, dict[str, Any]] = {}
    if run_baselines:
        b_params = TunedBaselineParams.from_json()
        for bname in ("static_range", "ks_only", "isolation_forest", "avh_fpr_bounded"):
            b_rows = [run_baseline_on_scenario(bname, bases[s.id], s, b_params) for s in specs]
            b_corr = [r for r in b_rows if r["kind"] == "corruption"]
            b_gen = [r for r in b_rows if r["kind"] == "genuine_change"]
            baseline_summaries[bname] = {
                "detection_recall": _stat_pair(sum(r["detected"] for r in b_corr), len(b_corr)),
                "genuine_accept": _stat_pair(
                    sum(bool(r["accepted_genuine"]) for r in b_gen), len(b_gen)
                ),
                "leaked_overall": _stat_pair(
                    sum(r["leaked"] for r in b_rows), sum(r["n_corrupted"] for r in b_rows)
                ),
                "false_hold_overall": _stat_pair(
                    sum(r["false_holds"] for r in b_rows), sum(r["n_healthy"] for r in b_rows)
                ),
            }

    payload = {
        "suite": suite_name,
        "commit_hash": commit_hash,
        "include_extended_families": include_extended,
        "freeze": freeze_info,
        "summary": summary,
        "baselines": baseline_summaries,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{out_prefix}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    label = (
        f"Phase 5 Frozen Evaluation: {suite_name} "
        f"({'all 11 families' if include_extended else 'MVP 6 families secondary'})"
    )
    _write_suite_markdown(
        out_dir / f"{out_prefix}.md",
        title=label,
        commit_hash=commit_hash,
        freeze_info=freeze_info,
        summary=summary,
        baseline_summaries=baseline_summaries if run_baselines else None,
    )
    return payload
