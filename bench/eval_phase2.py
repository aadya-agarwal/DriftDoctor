"""Offline Phase 2 evaluation: calibrate on 64 dev scenarios, report on 20 held-out scenarios.

Strictly respects isolation: ONLY this bench module reads ground truth and scenario specs;
`core/` receives only raw DataFrames, column names, rules, and runtime allowlist flags.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from bench.injector.apply import DATASET_EVENT_TS_COL, DATASET_PRODUCER_COL, apply_scenario
from bench.injector.scenarios import ScenarioSpec, load_scenario
from bench.replay.datasets import load_canonical_dataset
from core.attribute import attribute_drift
from core.detect import calibrate_history_thresholds, detect_window, split_windows
from core.diagnose import ConfidenceCalibrator, diagnose_window, recalibrate_hypotheses
from core.profile import build_profile, exclude_incident_indices
from core.rules import load_rules
from core.semantic_types import infer_semantic_type
from core.verdict import decide_verdict

DEV_DIR = Path(__file__).parent / "scenarios" / "dev"
EVAL_V1_DIR = Path(__file__).parent / "scenarios" / "eval_phase2_v1"
EVAL_V2_DIR = Path(__file__).parent / "scenarios" / "eval_v2"
RESULTS_DIR = Path("results")


def _wilson_ci_95(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Return exact 95% Wilson score confidence interval (lo, hi) for k/n."""
    if n <= 0:
        return (math.nan, math.nan)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _stat_pair(k: int, n: int) -> dict[str, Any]:
    if n <= 0:
        return {"k": 0, "n": 0, "rate": math.nan, "ci_lo": math.nan, "ci_hi": math.nan}
    lo, hi = _wilson_ci_95(k, n)
    return {"k": k, "n": n, "rate": k / n, "ci_lo": lo, "ci_hi": hi}


def _fmt_ci(stat: dict[str, Any]) -> str:
    if stat["n"] <= 0:
        return "n/a"
    k, n = stat["k"], stat["n"]
    pct = stat["rate"] * 100.0
    lo = stat["ci_lo"] * 100.0
    hi = stat["ci_hi"] * 100.0
    return f"{k}/{n} ({pct:.1f}%, [{lo:.1f}, {hi:.1f}]%)"


def _params_match(
    true_family: str, true_params: dict[str, Any], pred_params: dict[str, Any]
) -> bool:
    if true_family == "scale_pow10":
        return int(pred_params.get("exponent", 999)) == int(true_params["exponent"])
    if true_family == "timestamp_unit":
        return pred_params.get("to_unit") == true_params.get("to_unit")
    if true_family == "timezone_offset":
        return int(pred_params.get("offset_seconds", 0)) == int(true_params["offset_seconds"])
    if true_family == "affine_unit":
        return pred_params.get("preset") == true_params.get("preset")
    if true_family == "fraction_percent":
        return pred_params.get("direction") == true_params.get("direction")
    if true_family == "lat_lon_swap":
        return True
    return True


def _paired_context_for_column(
    dataset: str, column: str
) -> tuple[str | None, tuple[str, str] | None]:
    if dataset == "orders" and column == "lat":
        return "lon", None
    if dataset == "orders" and column == "lon":
        return "lat", None
    if dataset == "nyc_tlc" and column == "pickup_ts":
        return None, ("pickup_ts", "dropoff_ts")
    if dataset == "nyc_tlc" and column == "dropoff_ts":
        return None, ("pickup_ts", "dropoff_ts")
    return None, None


def _run_core_on_scenario(
    base_df: pd.DataFrame,
    spec: ScenarioSpec,
    *,
    calibrator: ConfidenceCalibrator | None = None,
    window_records: int = 500,
) -> dict[str, Any]:
    """Run core pipeline strictly without leaking labels or ground truth into core/."""
    mutated_df, _gt_df, summary = apply_scenario(base_df, spec)

    # Optional R2 test: inject a poisoned past window into history [1000, 2000) and tell core
    # which window indices were flagged as a past incident so it excludes them from the baseline.
    excluded_windows: list[tuple[int, int]] = []
    corr_win = spec.extra.get("corrupted_history_window")
    if isinstance(corr_win, list) and len(corr_win) == 2:
        s, e = int(corr_win[0]), int(corr_win[1])
        mutated_df = mutated_df.copy()
        col0 = spec.columns[0]
        mutated_df.iloc[s:e, mutated_df.columns.get_loc(col0)] = (
            mutated_df.iloc[s:e][col0].to_numpy(dtype=np.float64) * 100.0
        )
        excluded_windows.append((s, e))

    target_col = spec.columns[0]
    event_ts_col = DATASET_EVENT_TS_COL[spec.dataset]
    producer_col = None if spec.strip_producer_header else DATASET_PRODUCER_COL[spec.dataset]
    paired_col, dur_pair = _paired_context_for_column(spec.dataset, target_col)

    # Warm-up slice strictly before scenario start_index.
    ref_full = mutated_df.iloc[: spec.start_index]
    keep_mask = exclude_incident_indices(len(ref_full), excluded_windows)
    ref_df = ref_full.loc[keep_mask].reset_index(drop=True)

    # Active evaluation slice (first affected records up to 2000 records to mirror streaming).
    active_df = mutated_df.iloc[spec.start_index : min(len(mutated_df), spec.start_index + 3_000)]

    # Build clean reference profile + R1 history thresholds over 500-record tumbling windows.
    ref_vals = ref_df[target_col].to_numpy(dtype=np.float64)
    duration_pairs = [dur_pair] if dur_pair else None
    ref_profile = build_profile(
        ref_vals,
        column=target_col,
        producer="global",
        df_context=ref_df,
        duration_pairs=duration_pairs,
    )
    hist_wins = [
        ref_df.iloc[s:e][target_col].to_numpy(dtype=np.float64)
        for s, e in split_windows(ref_df, window_records=window_records, event_ts_col=event_ts_col)
    ]
    thresholds = calibrate_history_thresholds(ref_profile, hist_wins)

    # Run detection across active window (first tumbling window that triggers, or full active).
    det_res = detect_window(
        ref_profile,
        active_df[target_col].to_numpy(dtype=np.float64),
        window_index=0,
        producer="global",
        thresholds=thresholds,
    )

    # Run attribution first (so header-mode isolates faulty producer slice for diagnosis!).
    attr_res = attribute_drift(
        ref_df,
        active_df,
        column=target_col,
        producer_col=producer_col,
    )

    # Isolate targeted slice for diagnosis when headers or mixture isolate a subset.
    diag_df = active_df
    is_mixed_subset = False
    subset_vals = None
    if attr_res.mode == "header" and producer_col and attr_res.attributed_producers:
        mask = active_df[producer_col].astype(str).isin(set(attr_res.attributed_producers))
        if mask.sum() >= 10:
            diag_df = active_df.loc[mask]
    elif (
        attr_res.mode == "mixture"
        and attr_res.corrupted_mask is not None
        and attr_res.corrupted_mask.sum() >= 10
    ):
        is_mixed_subset = True
        subset_vals = active_df[target_col].to_numpy(dtype=np.float64)[attr_res.corrupted_mask]

    ref_paired = (
        ref_df[paired_col].to_numpy(dtype=np.float64)
        if paired_col and paired_col in ref_df.columns
        else None
    )
    new_paired = (
        diag_df[paired_col].to_numpy(dtype=np.float64)
        if paired_col and paired_col in diag_df.columns
        else None
    )

    hyps = diagnose_window(
        ref_profile,
        diag_df[target_col].to_numpy(dtype=np.float64),
        column_name=target_col,
        paired_column=paired_col,
        ref_paired_values=ref_paired,
        new_paired_values=new_paired,
        new_df_context=diag_df,
        duration_pair=dur_pair,
        calibrator=calibrator,
        is_mixed_subset=is_mixed_subset,
        subset_new_values=subset_vals,
    )

    # If headerless mixture, re-run attribution with fixed offset from diagnosed scale.
    if attr_res.mode == "mixture" and hyps and hyps[0].family == "scale_pow10":
        exp = float(hyps[0].params.get("exponent", 0.0))
        attr_res = attribute_drift(
            ref_df,
            active_df,
            column=target_col,
            producer_col=None,
            diagnosed_log_offset=exp,
        )

    rules = load_rules(spec.dataset)
    verdict = decide_verdict(
        active_df,
        hyps,
        attr_res,
        domain_rules=rules,
        producer_col=producer_col,
        allowlisted=spec.allowlisted,
    )

    top = verdict.selected_hypothesis
    if spec.kind == "genuine_change":
        diag_ok = top.family in {"no_change", "genuine_change"} or verdict.action.value == "accept"
        theta_ok = True
        verdict_ok = verdict.action.value == "accept"
    else:
        diag_ok = top.family == spec.family
        theta_ok = diag_ok and _params_match(spec.family, spec.params, top.params)
        # For corruptions, "heal" or "quarantine" counts as catching the bug (not accepting).
        verdict_ok = verdict.action.value in {"heal", "quarantine"}

    sem_type = infer_semantic_type(target_col, ref_vals)
    failure_reason = ""
    if not diag_ok or not theta_ok or not verdict_ok:
        reasons = []
        if not diag_ok:
            reasons.append(f"family={top.family} (true={spec.family})")
        elif not theta_ok:
            reasons.append(f"theta={top.params} (true={spec.params})")
        if not verdict_ok:
            reasons.append(
                f"verdict={verdict.action.value} (expected={spec.resolved_expected_action})"
            )
        if not det_res.drifted:
            reasons.append("detector did not fire")
        if attr_res.mode == "unattributed":
            reasons.append("attribution returned unattributed")
        failure_reason = "; ".join(reasons)

    return {
        "scenario_id": spec.id,
        "dataset": spec.dataset,
        "split_group": "unseen" if spec.dataset == "intel_lab" else "seen",
        "kind": spec.kind,
        "semantic_type": sem_type.value,
        "true_family": spec.family,
        "true_params": spec.params,
        "expected_action": spec.resolved_expected_action,
        "detected": det_res.drifted,
        "pred_family": top.family,
        "pred_params": top.params,
        "pred_action": verdict.action.value,
        "attr_mode": attr_res.mode,
        "attr_producers": attr_res.attributed_producers,
        "raw_confidence": round(top.raw_confidence, 4),
        "calibrated_confidence": round(top.calibrated_confidence, 4),
        "score": round(top.score, 4),
        "prior": round(top.prior, 4),
        "bug_likelihood": round(verdict.bug_likelihood, 4),
        "diag_ok": bool(diag_ok),
        "theta_ok": bool(theta_ok),
        "verdict_ok": bool(verdict_ok),
        "failure_reason": failure_reason,
        "n_corrupted_true": int(summary["n_corrupted"]),
        "n_genuine_true": int(summary["n_genuine_change"]),
        "raw_hypotheses": hyps,
    }


def _compute_ece(confs: list[float], corrects: list[int], n_bins: int = 5) -> float:
    if not confs:
        return 0.0
    c_arr = np.asarray(confs, dtype=np.float64)
    y_arr = np.asarray(corrects, dtype=np.float64)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        mask = (c_arr >= lo) & (c_arr < hi if i < n_bins - 1 else c_arr <= hi)
        if np.any(mask):
            ece += float(np.mean(mask)) * abs(
                float(np.mean(y_arr[mask])) - float(np.mean(c_arr[mask]))
            )
    return ece


def _summarize_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"n": 0}
    corr = [r for r in rows if r["kind"] == "corruption"]
    gen = [r for r in rows if r["kind"] == "genuine_change"]
    tp_bug = sum(1 for r in corr if r["pred_action"] in {"heal", "quarantine"})
    fp_bug = sum(1 for r in gen if r["pred_action"] in {"heal", "quarantine"})
    return {
        "n": len(rows),
        "detection": _stat_pair(sum(bool(r["detected"]) for r in corr), len(corr)),
        "family_acc": _stat_pair(sum(bool(r["diag_ok"]) for r in corr), len(corr)),
        "theta_acc": _stat_pair(sum(bool(r["theta_ok"]) for r in corr), len(corr)),
        "verdict_acc": _stat_pair(sum(bool(r["verdict_ok"]) for r in rows), len(rows)),
        "genuine_accept": _stat_pair(sum(r["pred_action"] == "accept" for r in gen), len(gen)),
        "bug_vs_genuine_prec": _stat_pair(tp_bug, tp_bug + fp_bug),
        "ece_raw": _compute_ece(
            [r["raw_confidence"] for r in rows], [int(r["verdict_ok"]) for r in rows]
        ),
        "ece_cal": _compute_ece(
            [r["calibrated_confidence"] for r in rows], [int(r["verdict_ok"]) for r in rows]
        ),
    }


def _is_minority_scenario(spec: ScenarioSpec) -> bool:
    if spec.affected_producers is None:
        return False
    prods = set(spec.affected_producers)
    if spec.dataset == "nyc_tlc" and prods == {"vendor-1"}:
        return True
    if spec.dataset == "orders" and prods == {"web"}:
        return True
    return spec.dataset == "intel_lab" and len(prods) <= 2


def run_phase2_evaluation(
    *,
    dev_dir: Path = DEV_DIR,
    eval_dir: Path = EVAL_V1_DIR,
    results_dir: Path = RESULTS_DIR,
    out_prefix: str = "phase2_eval",
    title: str = "Phase 2 Evaluation (eval_phase2_v1 — NOT truly held-out)",
    note: str = (
        "**Methodology disclosure:** `eval_phase2_v1` influenced 3 `core/` bug fixes "
        "(per-producer outlier isolation under natural drift, rejecting unsnapped arbitrary "
        "linear fits in MVP `affine_unit`, and silencing `statsmodels` FutureWarnings). "
        "Treat these numbers as diagnostic only; use `results/phase2_eval_v2.md` "
        "for unbiased generalization metrics."
    ),
) -> dict[str, Any]:
    dev_specs = [load_scenario(p) for p in sorted(dev_dir.glob("*.yaml"))]
    eval_specs = [load_scenario(p) for p in sorted(eval_dir.glob("*.yaml"))]

    # Verify strict dev/eval isolation.
    dev_ids = {s.id for s in dev_specs}
    eval_ids = {s.id for s in eval_specs}
    overlap = dev_ids.intersection(eval_ids)
    if overlap:
        raise AssertionError(f"Dev/eval leakage detected: {sorted(overlap)}")
    if any(s.dataset == "intel_lab" for s in dev_specs):
        raise AssertionError("Dev split must contain orders and nyc_tlc ONLY (no intel_lab)")

    # Cache canonical datasets in memory (deterministic).
    orders_cache: dict[int, pd.DataFrame] = {}
    tlc_base = load_canonical_dataset("nyc_tlc", max_records=10_000)
    lab_base = load_canonical_dataset("intel_lab", max_records=None)

    def _get_base(spec: ScenarioSpec) -> pd.DataFrame:
        if spec.dataset == "orders":
            if spec.seed not in orders_cache:
                orders_cache[spec.seed] = load_canonical_dataset(
                    "orders", max_records=10_000, seed=spec.seed
                )
            return orders_cache[spec.seed]
        if spec.dataset == "nyc_tlc":
            return tlc_base
        return lab_base

    # Step 1: Fit isotonic confidence calibrator strictly on dev scenarios!
    raw_confs: list[float] = []
    is_corrects: list[int] = []
    for spec in dev_specs:
        res = _run_core_on_scenario(_get_base(spec), spec, calibrator=None)
        raw_confs.append(res["raw_confidence"])
        is_corrects.append(int(res["diag_ok"] and res["theta_ok"] and res["verdict_ok"]))

    calibrator = ConfidenceCalibrator()
    calibrator.fit(raw_confs, is_corrects)

    # Step 2: Evaluate strictly on target eval scenarios with unchanged core/.
    eval_rows: list[dict[str, Any]] = []
    minority_ids = {s.id for s in eval_specs if _is_minority_scenario(s)}
    headerless_ids = {s.id for s in eval_specs if s.strip_producer_header}
    corrupt_hist_ids = {s.id for s in eval_specs if s.extra.get("corrupted_history_window")}
    for spec in eval_specs:
        res = _run_core_on_scenario(_get_base(spec), spec, calibrator=calibrator)
        res["raw_hypotheses"] = recalibrate_hypotheses(res["raw_hypotheses"], calibrator)
        res.pop("raw_hypotheses")
        res["is_minority"] = spec.id in minority_ids
        res["is_headerless"] = spec.id in headerless_ids
        res["is_corrupt_hist"] = spec.id in corrupt_hist_ids
        eval_rows.append(res)

    seen_rows = [r for r in eval_rows if r["split_group"] == "seen"]
    unseen_rows = [r for r in eval_rows if r["split_group"] == "unseen"]
    tz_rows = [r for r in eval_rows if r["true_family"] == "timezone_offset"]
    minority_rows = [r for r in eval_rows if r["is_minority"]]
    headerless_rows = [r for r in eval_rows if r["is_headerless"]]
    corrupt_hist_rows = [r for r in eval_rows if r["is_corrupt_hist"]]

    summary = {
        "eval_dir": str(eval_dir),
        "n_dev_scenarios": len(dev_specs),
        "n_eval_scenarios": len(eval_specs),
        "calibrator_fitted": calibrator.is_fitted,
        "overall": _summarize_group(eval_rows),
        "seen_orders_nyc_tlc": _summarize_group(seen_rows),
        "unseen_intel_lab": _summarize_group(unseen_rows),
        "timezone_offset_only": _summarize_group(tz_rows),
        "minority_producers": _summarize_group(minority_rows),
        "headerless": _summarize_group(headerless_rows),
        "corrupted_history_r2": _summarize_group(corrupt_hist_rows),
        "failures": [r for r in eval_rows if r["failure_reason"]],
        "rows": eval_rows,
    }

    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / f"{out_prefix}.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )

    md_lines = [
        f"# {title}",
        "",
        note,
        "",
        f"- **Dev set (calibration only):** {len(dev_specs)} scenarios "
        "(`orders` + `nyc_tlc` only; zero `intel_lab`)",
        f"- **Eval set:** {len(eval_specs)} scenarios "
        f"({len(seen_rows)} seen, {len(unseen_rows)} unseen `intel_lab`)",
        f"- **Isotonic calibrator fitted:** `{calibrator.is_fitted}`",
        "- **Intervals:** all proportions show `k/n (pct%, 95% Wilson [lo, hi]%)`.",
        "",
        "## Headline Breakdown (Seen vs Unseen vs Slices)",
        "",
        "| Slice | N | Detect | Family Acc | θ Acc | Verdict Acc | Genuine Accept "
        "| Bug vs Genuine Prec (R6) | ECE (raw → cal) |",
        "| --- | ---: | --- | --- | --- | --- | --- | --- | ---: |",
    ]
    for label, grp in [
        (f"Overall ({len(eval_rows)})", summary["overall"]),
        ("Seen (`orders` + `nyc_tlc`)", summary["seen_orders_nyc_tlc"]),
        ("Unseen (`intel_lab`)", summary["unseen_intel_lab"]),
        ("`timezone_offset` only", summary["timezone_offset_only"]),
        ("Minority producers", summary["minority_producers"]),
        ("Headerless mixtures (R7)", summary["headerless"]),
        ("Corrupted history (R2)", summary["corrupted_history_r2"]),
    ]:
        if grp["n"] == 0:
            continue
        md_lines.append(
            f"| {label} | {grp['n']} | {_fmt_ci(grp['detection'])} | "
            f"{_fmt_ci(grp['family_acc'])} | {_fmt_ci(grp['theta_acc'])} | "
            f"{_fmt_ci(grp['verdict_acc'])} | {_fmt_ci(grp['genuine_accept'])} | "
            f"{_fmt_ci(grp['bug_vs_genuine_prec'])} | "
            f"{grp['ece_raw']:.3f} → {grp['ece_cal']:.3f} |"
        )

    md_lines.extend(
        [
            "",
            "## Per-Scenario Results",
            "",
            "| Scenario | Dataset | Split | True Family / θ | Pred Family / θ "
            "| Action (exp) | Conf (raw/cal) | Status / Failure Reason |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for r in eval_rows:
        status = "OK" if not r["failure_reason"] else f"FAIL: {r['failure_reason']}"
        md_lines.append(
            f"| `{r['scenario_id']}` | `{r['dataset']}` | {r['split_group']} | "
            f"`{r['true_family']}` `{r['true_params']}` | "
            f"`{r['pred_family']}` `{r['pred_params']}` | "
            f"`{r['pred_action']}` (`{r['expected_action']}`) | "
            f"{r['raw_confidence']:.2f}/{r['calibrated_confidence']:.2f} | {status} |"
        )

    (results_dir / f"{out_prefix}.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-dir", type=Path, default=EVAL_V1_DIR)
    parser.add_argument("--out-prefix", default="phase2_eval")
    parser.add_argument(
        "--title",
        default="Phase 2 Evaluation (eval_phase2_v1 — NOT truly held-out)",
    )
    parser.add_argument(
        "--note",
        default=(
            "**Methodology disclosure:** `eval_phase2_v1` influenced 3 `core/` bug fixes "
            "(per-producer outlier isolation under natural drift, rejecting unsnapped arbitrary "
            "linear fits in MVP `affine_unit`, and silencing `statsmodels` FutureWarnings). "
            "Treat these numbers as diagnostic only; use `results/phase2_eval_v2.md` "
            "for unbiased generalization metrics."
        ),
    )
    args = parser.parse_args()
    summary = run_phase2_evaluation(
        eval_dir=args.eval_dir,
        out_prefix=args.out_prefix,
        title=args.title,
        note=args.note,
    )
    print((RESULTS_DIR / f"{args.out_prefix}.md").read_text(encoding="utf-8"))
    print(f"Total failures: {len(summary['failures'])} / {summary['n_eval_scenarios']}")


if __name__ == "__main__":
    main()
