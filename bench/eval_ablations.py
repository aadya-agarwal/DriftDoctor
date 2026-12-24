"""Phase 5 ablations — strictly on DEV scenarios (never touches frozen eval sets).

Ablations measured with k/n + 95% Wilson CIs:
- `full`: Full DriftDoctor
- `no_verdict`: Force every drifted window to `heal`/bug (no genuine-change logic)
- `no_mixture_attribution`: Disable R7 headerless GMM mixture handling
- `no_calibration`: Raw confidence instead of isotonic calibrator
- `no_robust_r2`: Non-robust mean/std thresholds on poisoned history windows
- `no_segment_r4`: Disable R4 conditional segment discovery
- `no_lookback`: Disable 1-window pending lookback buffer
"""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from bench.eval_phase2 import _fmt_ci, _params_match, _stat_pair
from bench.injector.apply import DATASET_EVENT_TS_COL, DATASET_PRODUCER_COL, apply_scenario
from bench.injector.scenarios import ScenarioSpec, load_scenario
from bench.replay.datasets import load_canonical_dataset
from core.attribute import attribute_drift
from core.detect import calibrate_history_thresholds, detect_window, split_windows
from core.diagnose import ConfidenceCalibrator, diagnose_window
from core.profile import build_profile
from core.rules import load_rules
from core.verdict import decide_verdict
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator
from streaming.python_runner.runner import default_stream_config

DEV_DIRS = [
    Path(__file__).parent / "scenarios" / "dev_phase4",
    Path(__file__).parent / "scenarios" / "dev_phase4b",
]


def _load_base(dataset: str, seed: int) -> pd.DataFrame:
    if dataset == "orders":
        return load_canonical_dataset("orders", max_records=10_000, seed=seed)
    if dataset == "nyc_tlc":
        return load_canonical_dataset("nyc_tlc", max_records=10_000)
    return load_canonical_dataset("intel_lab", max_records=None)


def fit_dev_calibrator() -> ConfidenceCalibrator:
    """Fit isotonic calibrator strictly on `bench/scenarios/dev/` (orders + nyc_tlc)."""
    raw_confs: list[float] = []
    labels: list[int] = []
    dev_dir = Path(__file__).parent / "scenarios" / "dev"
    for p in sorted(dev_dir.glob("*.yaml")):
        spec = load_scenario(p)
        base = _load_base(spec.dataset, spec.seed)
        mutated, _gt, summary = apply_scenario(base, spec)
        col = spec.columns[0]
        ts_col = DATASET_EVENT_TS_COL[spec.dataset]
        start_idx = int(summary["start_index"])
        ref_df = mutated.iloc[:start_idx]
        if not pd.api.types.is_numeric_dtype(ref_df[col]):
            continue
        prof = build_profile(ref_df[col].to_numpy(dtype=np.float64), column=col, producer="global")
        wins = split_windows(mutated.iloc[start_idx:], window_records=500, event_ts_col=ts_col)
        if not wins:
            continue
        s, e = wins[0]
        w_df = mutated.iloc[start_idx + s : start_idx + e]
        hyps = diagnose_window(
            prof,
            w_df[col].to_numpy(dtype=np.float64),
            column_name=col,
            new_df_context=w_df,
        )
        top = hyps[0]
        ok = (
            (top.family in {"no_change", "genuine_change"})
            if spec.kind == "genuine_change"
            else (top.family == spec.family and _params_match(spec.family, spec.params, top.params))
        )
        raw_confs.append(float(top.raw_confidence))
        labels.append(1 if ok else 0)
    cal = ConfidenceCalibrator()
    cal.fit(raw_confs, labels)
    return cal


def _run_stream_ablation(
    specs: list[ScenarioSpec],
    bases: dict[str, pd.DataFrame],
    *,
    mode: str,
    calibrator: ConfidenceCalibrator,
) -> dict[str, Any]:
    verdict_ok = 0
    gen_ok = 0
    gen_n = 0
    param_ok = 0
    corr_n = 0
    leaked_tot = 0
    corr_rec_tot = 0
    fh_tot = 0
    healthy_rec_tot = 0
    r6_tp = 0
    r6_pred_bug = 0

    for spec in specs:
        base = bases[spec.id]
        col = spec.columns[0]
        if not pd.api.types.is_numeric_dtype(base[col]):
            continue
        mutated, gt, summary = apply_scenario(base, spec)
        corr_ids = set(gt.loc[gt["is_corrupted"], "record_id"].astype(str))
        healthy_ids = set(gt.loc[~gt["is_corrupted"], "record_id"].astype(str))

        cfg = default_stream_config(spec.dataset)
        allow = (
            {(col, p) for p in (spec.affected_producers or ["*"])} if spec.allowlisted else set()
        )
        cfg = replace(
            cfg,
            allowlisted_events=allow,
            enable_lookback=(mode != "no_lookback"),
            enable_segment_discovery=(mode != "no_segment_r4"),
            include_extended_families=True,
        )
        cal = None if mode == "no_calibration" else calibrator
        op = DriftDoctorStreamOperator(cfg, calibrator=cal)
        sink = InMemorySink()

        for row in mutated.to_dict(orient="records"):
            headers = None
            if not spec.strip_producer_header:
                headers = {"region": str(row["region"])}
                for k in ("app_version", "service", "device_id"):
                    if row.get(k) is not None:
                        headers[k] = str(row[k])
            if mode == "no_mixture_attribution" and spec.strip_producer_header:
                headers = {"region": str(row["region"]), "app_version": "__single__"}
            out = op.ingest(row, headers)
            if out is not None:
                sink.write_window_batch([out])
        flushed = op.flush()
        if flushed:
            sink.write_window_batch(flushed)

        clean_ids = set(sink.tables["clean"].keys())
        held_or_healed = set(sink.tables["healed"].keys()) | set(sink.tables["quarantine"].keys())
        leaked_tot += len(corr_ids & clean_ids)
        corr_rec_tot += len(corr_ids)
        fh_tot += len(healthy_ids & held_or_healed)
        healthy_rec_tot += len(healthy_ids)

        col_incs = [
            i
            for i in op.all_incidents
            if i["column_name"] == col
            and i.get("family") not in {"rule_suspended", "quarantine_cleared"}
        ]
        if mode == "no_verdict":
            # Every drift treated as bug -> genuine changes always rejected.
            is_bug_pred = len(col_incs) > 0
            if spec.kind == "genuine_change":
                gen_n += 1
                gen_ok += int(not is_bug_pred)
                if is_bug_pred:
                    r6_pred_bug += 1
            else:
                corr_n += 1
                if is_bug_pred:
                    r6_pred_bug += 1
                    r6_tp += 1
                p_hit = any(
                    i["family"] == spec.family
                    and _params_match(spec.family, spec.params, i["parameter"])
                    for i in col_incs
                )
                param_ok += int(p_hit)
                verdict_ok += int(is_bug_pred and p_hit)
            continue

        is_bug_pred = any(i["verdict"] in {"heal", "quarantine"} for i in col_incs)
        if spec.kind == "genuine_change":
            gen_n += 1
            ok = not is_bug_pred
            gen_ok += int(ok)
            verdict_ok += int(ok)
            if is_bug_pred:
                r6_pred_bug += 1
        else:
            corr_n += 1
            p_hit = any(
                i["family"] == spec.family
                and _params_match(spec.family, spec.params, i["parameter"])
                for i in col_incs
            )
            param_ok += int(p_hit)
            verdict_ok += int(is_bug_pred)
            if is_bug_pred:
                r6_pred_bug += 1
                r6_tp += 1

    _ = (attribute_drift, decide_verdict, load_rules)
    return {
        "mode": mode,
        "verdict_acc": _stat_pair(verdict_ok, corr_n + gen_n),
        "param_acc": _stat_pair(param_ok, corr_n),
        "genuine_accept": _stat_pair(gen_ok, gen_n),
        "r6_precision": _stat_pair(r6_tp, r6_pred_bug),
        "leaked_rate": _stat_pair(leaked_tot, corr_rec_tot),
        "false_hold_rate": _stat_pair(fh_tot, healthy_rec_tot),
    }


def _run_r2_ablation(specs: list[ScenarioSpec], bases: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Compare robust R2 (median/MAD) vs non-robust (mean/std) under a poisoned history window."""
    results: dict[str, Any] = {}
    for use_robust in (True, False):
        detected = 0
        total = 0
        for spec in specs:
            if spec.kind != "corruption" or spec.dataset != "orders":
                continue
            col = spec.columns[0]
            if not pd.api.types.is_numeric_dtype(bases[spec.id][col]):
                continue
            mutated, _gt, summary = apply_scenario(bases[spec.id], spec)
            # Poison one history window [1000:1500] x100 to test R2 resilience.
            mutated = mutated.copy()
            mutated.iloc[1000:1500, mutated.columns.get_loc(col)] = (
                mutated.iloc[1000:1500][col].to_numpy(dtype=np.float64) * 100.0
            )
            start_idx = int(summary["start_index"])
            ref_vals = mutated.iloc[:start_idx][col].to_numpy(dtype=np.float64)
            prof = build_profile(ref_vals, column=col, producer="global")
            hist = [
                mutated.iloc[s:e][col].to_numpy(dtype=np.float64)
                for s, e in split_windows(mutated.iloc[:start_idx], window_records=500)
            ]
            th = calibrate_history_thresholds(prof, hist, use_robust=use_robust)
            w_vals = mutated.iloc[start_idx : start_idx + 500][col].to_numpy(dtype=np.float64)
            det = detect_window(prof, w_vals, thresholds=th)
            total += 1
            detected += int(det.drifted)
        key = "r2_robust_on" if use_robust else "r2_robust_off"
        results[key] = _stat_pair(detected, total)
    return results


def run_ablations(out_dir: Path = Path("results")) -> dict[str, Any]:
    specs: list[ScenarioSpec] = []
    for d in DEV_DIRS:
        if d.exists():
            for p in sorted(d.glob("*.yaml")):
                sc = load_scenario(p)
                if sc.dataset in {"orders", "nyc_tlc"}:
                    specs.append(sc)
    bases = {s.id: _load_base(s.dataset, s.seed) for s in specs}
    calibrator = fit_dev_calibrator()

    modes = (
        "full",
        "no_verdict",
        "no_mixture_attribution",
        "no_calibration",
        "no_segment_r4",
        "no_lookback",
    )
    rows = [_run_stream_ablation(specs, bases, mode=m, calibrator=calibrator) for m in modes]
    r2_cmp = _run_r2_ablation(specs, bases)

    payload = {"dev_scenarios": len(specs), "ablations": rows, "r2_poisoned_history": r2_cmp}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "phase5_ablations_dev.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )

    lines = [
        "# Phase 5 Ablations (Dev Scenarios Only)",
        "",
        f"Evaluated strictly on `dev_phase4/` + `dev_phase4b/` ({len(specs)} numeric scenarios, "
        "zero `eval_final` / `eval_final_extended` / `eval_weather` access).",
        "",
        "| Variant | Verdict | Family+θ | Genuine Accept | R6 Prec | Leaked | False-hold |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        lines.append(
            f"| `{r['mode']}` | {_fmt_ci(r['verdict_acc'])} | {_fmt_ci(r['param_acc'])} | "
            f"{_fmt_ci(r['genuine_accept'])} | {_fmt_ci(r['r6_precision'])} | "
            f"{_fmt_ci(r['leaked_rate'])} | {_fmt_ci(r['false_hold_rate'])} |"
        )
    lines.extend(
        [
            "",
            "## R2 Robust History Check (Poisoned Window `[1000:1500] ×100`)",
            f"- With R2 robust median/MAD: **{_fmt_ci(r2_cmp['r2_robust_on'])}**",
            f"- Without R2 (mean/std): **{_fmt_ci(r2_cmp['r2_robust_off'])}**",
        ]
    )
    (out_dir / "phase5_ablations_dev.md").write_text("\n".join(lines), encoding="utf-8")
    _ = (math.nan, DATASET_PRODUCER_COL)
    return payload
