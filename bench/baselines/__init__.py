"""Fair baselines for Phase 5 (trained strictly on the same clean warm-up data).

Baselines implemented:
1. `static_range`: Great Expectations style range checks (domain YAML + warm-up quantiles).
2. `ks_only`: Two-sample KS drift alert per window (no diagnosis/attribution/healing).
3. `isolation_forest`: Per-record IsolationForest fitted on warm-up numeric columns.
4. `avh_fpr_bounded`: Cantelli FPR-bounded threshold on drift stat (no R3/R8/diagnosis/healing).

Each baseline explicitly declares its capability matrix (metrics it CANNOT produce are `None`,
never fabricated as `0%`). Thresholds are tuned strictly on dev scenarios via
`tune_baselines_on_dev()`.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from bench.injector.apply import DATASET_EVENT_TS_COL, DATASET_PRODUCER_COL, apply_scenario
from bench.injector.scenarios import ScenarioSpec, load_scenario
from bench.replay.datasets import load_canonical_dataset
from core.detect import (
    build_fpr_bounded_threshold,
    compute_window_metrics,
    fast_ks_stat,
    split_windows,
)
from core.profile import build_profile
from core.rules import load_rules

DEV_TUNE_DIRS = [
    Path(__file__).parent.parent / "scenarios" / "dev",
    Path(__file__).parent.parent / "scenarios" / "dev_phase4",
]
DEFAULT_BASELINE_CONFIG_PATH = Path("results/baseline_tuning_dev.json")

BASELINE_CAPABILITIES: dict[str, dict[str, bool]] = {
    "static_range": {
        "detection": True,
        "fpr": True,
        "family_theta": False,
        "genuine_accept": True,
        "r6_precision": False,
        "leaked_to_clean": True,
        "false_hold": True,
        "calibration": False,
        "healing": False,
    },
    "ks_only": {
        "detection": True,
        "fpr": True,
        "family_theta": False,
        "genuine_accept": True,
        "r6_precision": False,
        "leaked_to_clean": True,
        "false_hold": True,
        "calibration": False,
        "healing": False,
    },
    "isolation_forest": {
        "detection": True,
        "fpr": True,
        "family_theta": False,
        "genuine_accept": True,
        "r6_precision": False,
        "leaked_to_clean": True,
        "false_hold": True,
        "calibration": False,
        "healing": False,
    },
    "avh_fpr_bounded": {
        "detection": True,
        "fpr": True,
        "family_theta": False,
        "genuine_accept": True,
        "r6_precision": False,
        "leaked_to_clean": True,
        "false_hold": True,
        "calibration": False,
        "healing": False,
    },
}


@dataclass(frozen=True)
class TunedBaselineParams:
    static_quantile_pad: float = 0.01
    static_min_violation_frac: float = 0.05
    ks_alpha: float = 0.005
    iforest_contamination: float = 0.02
    iforest_min_flag_frac: float = 0.15
    avh_delta_budget: float = 0.01

    def to_dict(self) -> dict[str, float]:
        return dict(self.__dict__)

    @classmethod
    def from_json(cls, path: Path = DEFAULT_BASELINE_CONFIG_PATH) -> TunedBaselineParams:
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text(encoding="utf-8"))
        chosen = raw.get("chosen", {})
        return cls(**{k: float(chosen[k]) for k in cls.__dataclass_fields__ if k in chosen})


def _asymptotic_ks_pvalue(d: float, n1: int, n2: int) -> float:
    if n1 <= 0 or n2 <= 0 or d <= 0.0:
        return 1.0
    en = math.sqrt((n1 * n2) / (n1 + n2))
    lam = (en + 0.12 + 0.11 / en) * d
    return float(min(1.0, 2.0 * math.exp(-2.0 * lam * lam))) if lam > 0.0 else 1.0


def run_baseline_on_scenario(
    name: str,
    base_df: pd.DataFrame,
    spec: ScenarioSpec,
    params: TunedBaselineParams,
    *,
    window_records: int = 500,
) -> dict[str, Any]:
    """Evaluate one baseline on one scenario with strictly identical clean warm-up data."""
    mutated_df, gt_df, summary = apply_scenario(base_df, spec)
    col = spec.columns[0]
    ts_col = DATASET_EVENT_TS_COL[spec.dataset]
    prod_col = DATASET_PRODUCER_COL[spec.dataset]
    start_idx = int(summary["start_index"])

    warmup_df = mutated_df.iloc[:start_idx]
    test_df = mutated_df.iloc[start_idx:].reset_index(drop=True)
    test_gt = gt_df.iloc[start_idx:].reset_index(drop=True)
    n_test = len(test_df)

    is_numeric = pd.api.types.is_numeric_dtype(mutated_df[col])
    flagged_records = np.zeros(n_test, dtype=bool)
    detected = False
    ttd_records: int | None = None

    if name == "static_range":
        if is_numeric:
            ref_vals = warmup_df[col].to_numpy(dtype=np.float64)
            ref_vals = ref_vals[np.isfinite(ref_vals)]
            new_vals = test_df[col].to_numpy(dtype=np.float64)
            lo = (
                float(np.quantile(ref_vals, params.static_quantile_pad))
                if len(ref_vals)
                else -math.inf
            )
            hi = (
                float(np.quantile(ref_vals, 1.0 - params.static_quantile_pad))
                if len(ref_vals)
                else math.inf
            )
            for rule in load_rules(spec.dataset):
                if rule.rule_type == "range" and col in rule.columns:
                    if rule.spec.get("min") is not None:
                        lo = min(lo, float(rule.spec["min"]))
                    if rule.spec.get("max") is not None:
                        hi = max(hi, float(rule.spec["max"]))
            bad = ~np.isfinite(new_vals) | (new_vals < lo) | (new_vals > hi)
            for s, e in split_windows(test_df, window_records=window_records, event_ts_col=ts_col):
                if float(np.mean(bad[s:e])) >= params.static_min_violation_frac:
                    flagged_records[s:e] = bad[s:e]
                    if not detected:
                        detected = True
                        ttd_records = e
        else:
            ref_set = set(warmup_df[col].dropna().astype(str).unique())
            new_s = test_df[col].astype(str)
            bad = ~new_s.isin(ref_set).to_numpy()
            for s, e in split_windows(test_df, window_records=window_records, event_ts_col=ts_col):
                if float(np.mean(bad[s:e])) >= params.static_min_violation_frac:
                    flagged_records[s:e] = bad[s:e]
                    if not detected:
                        detected = True
                        ttd_records = e

    elif name == "ks_only" and is_numeric:
        ref_vals = warmup_df[col].to_numpy(dtype=np.float64)
        ref_sorted = np.sort(ref_vals[np.isfinite(ref_vals)])
        for s, e in split_windows(test_df, window_records=window_records, event_ts_col=ts_col):
            w_vals = test_df.iloc[s:e][col].to_numpy(dtype=np.float64)
            w_sorted = np.sort(w_vals[np.isfinite(w_vals)])
            d = fast_ks_stat(ref_sorted, w_sorted)
            p = _asymptotic_ks_pvalue(d, len(ref_sorted), len(w_sorted))
            if p < params.ks_alpha:
                flagged_records[s:e] = True
                if not detected:
                    detected = True
                    ttd_records = e

    elif name == "isolation_forest" and is_numeric:
        ref_vals = warmup_df[col].to_numpy(dtype=np.float64).reshape(-1, 1)
        valid_ref = np.isfinite(ref_vals[:, 0])
        if valid_ref.sum() >= 50:
            iso = IsolationForest(
                n_estimators=100,
                contamination=params.iforest_contamination,
                random_state=42,
                n_jobs=-1,
            )
            sample_ref = ref_vals[valid_ref]
            if len(sample_ref) > 2_000:
                rng = np.random.default_rng(42)
                sample_ref = sample_ref[rng.choice(len(sample_ref), 2_000, replace=False)]
            iso.fit(sample_ref)
            new_vals = np.nan_to_num(test_df[col].to_numpy(dtype=np.float64), nan=0.0).reshape(
                -1, 1
            )
            preds = iso.predict(new_vals) == -1
            for s, e in split_windows(test_df, window_records=window_records, event_ts_col=ts_col):
                if float(np.mean(preds[s:e])) >= params.iforest_min_flag_frac:
                    flagged_records[s:e] = preds[s:e]
                    if not detected:
                        detected = True
                        ttd_records = e

    elif name == "avh_fpr_bounded" and is_numeric:
        ref_vals = warmup_df[col].to_numpy(dtype=np.float64)
        prof = build_profile(ref_vals, column=col, producer="global")
        hist_ws: list[float] = []
        for s, e in split_windows(warmup_df, window_records=window_records, event_ts_col=ts_col):
            w_vals = warmup_df.iloc[s:e][col].to_numpy(dtype=np.float64)
            hist_ws.append(compute_window_metrics(prof, w_vals)["wasserstein_rel"])
        tspec = build_fpr_bounded_threshold(
            "wasserstein_rel",
            np.asarray(hist_ws, dtype=np.float64),
            delta_budget=params.avh_delta_budget,
            num_metrics=1,
            one_sided=True,
            use_robust=True,
        )
        for s, e in split_windows(test_df, window_records=window_records, event_ts_col=ts_col):
            w_vals = test_df.iloc[s:e][col].to_numpy(dtype=np.float64)
            w_rel = compute_window_metrics(prof, w_vals)["wasserstein_rel"]
            if tspec.transform != "dropped" and w_rel > tspec.threshold:
                flagged_records[s:e] = True
                if not detected:
                    detected = True
                    ttd_records = e

    corr_mask = test_gt["is_corrupted"].to_numpy(dtype=bool)
    healthy_mask = ~corr_mask
    leaked = int((corr_mask & ~flagged_records).sum())
    n_corr = int(corr_mask.sum())
    false_holds = int((healthy_mask & flagged_records).sum())
    n_healthy = int(healthy_mask.sum())

    _ = prod_col
    return {
        "baseline": name,
        "scenario_id": spec.id,
        "dataset": spec.dataset,
        "kind": spec.kind,
        "family": spec.family,
        "detected": detected,
        "accepted_genuine": (not detected) if spec.kind == "genuine_change" else None,
        "leaked": leaked,
        "n_corrupted": n_corr,
        "false_holds": false_holds,
        "n_healthy": n_healthy,
        "ttd_records": ttd_records,
    }


def _load_base(dataset: str, seed: int) -> pd.DataFrame:
    if dataset == "orders":
        return load_canonical_dataset("orders", max_records=10_000, seed=seed)
    if dataset == "nyc_tlc":
        return load_canonical_dataset("nyc_tlc", max_records=10_000)
    if dataset == "intel_lab":
        return load_canonical_dataset("intel_lab", max_records=None)
    return load_canonical_dataset("open_meteo", max_records=None)


def tune_baselines_on_dev(
    out_path: Path = DEFAULT_BASELINE_CONFIG_PATH,
) -> TunedBaselineParams:
    """Grid-search each baseline's threshold on dev scenarios (balanced recall - 0.5 * FPR)."""
    specs: list[ScenarioSpec] = []
    for d in DEV_TUNE_DIRS:
        if d.exists():
            for p in sorted(d.glob("*.yaml")):
                sc = load_scenario(p)
                if sc.dataset in {"orders", "nyc_tlc"}:
                    specs.append(sc)
    bases = {s.id: _load_base(s.dataset, s.seed) for s in specs}

    def _score_grid(
        name: str, grid: list[TunedBaselineParams]
    ) -> tuple[TunedBaselineParams, float]:
        best_p = grid[0]
        best_obj = -999.0
        for p in grid:
            corr_hit = 0
            corr_n = 0
            gen_fp = 0
            gen_n = 0
            for s in specs:
                r = run_baseline_on_scenario(name, bases[s.id], s, p)
                if s.kind == "corruption":
                    corr_n += 1
                    corr_hit += int(r["detected"])
                else:
                    gen_n += 1
                    gen_fp += int(r["detected"])
            rec = corr_hit / max(1, corr_n)
            fpr = gen_fp / max(1, gen_n)
            obj = rec - 0.5 * fpr
            if obj > best_obj:
                best_obj = obj
                best_p = p
        return best_p, best_obj

    best_static, s_obj = _score_grid(
        "static_range",
        [TunedBaselineParams(static_min_violation_frac=v) for v in (0.02, 0.05, 0.10, 0.20)],
    )
    best_ks, k_obj = _score_grid(
        "ks_only",
        [TunedBaselineParams(ks_alpha=a) for a in (1e-4, 1e-3, 5e-3, 0.01, 0.05)],
    )
    # Cache IsolationForest predictions per contamination so min_flag_frac sweep is O(1).
    best_if = TunedBaselineParams()
    i_obj = -999.0
    for contam in (0.01, 0.02, 0.05):
        cached_preds: dict[str, tuple[np.ndarray, list[tuple[int, int]]]] = {}
        for s in specs:
            mutated_df, _gt_df, summary = apply_scenario(bases[s.id], s)
            col = s.columns[0]
            if not pd.api.types.is_numeric_dtype(mutated_df[col]):
                continue
            ts_col = DATASET_EVENT_TS_COL[s.dataset]
            start_idx = int(summary["start_index"])
            warmup_df = mutated_df.iloc[:start_idx]
            test_df = mutated_df.iloc[start_idx:].reset_index(drop=True)
            ref_vals = warmup_df[col].to_numpy(dtype=np.float64).reshape(-1, 1)
            valid_ref = np.isfinite(ref_vals[:, 0])
            if valid_ref.sum() < 50:
                continue
            sample_ref = ref_vals[valid_ref]
            if len(sample_ref) > 2_000:
                rng = np.random.default_rng(42)
                sample_ref = sample_ref[rng.choice(len(sample_ref), 2_000, replace=False)]
            iso = IsolationForest(
                n_estimators=100,
                contamination=contam,
                random_state=42,
                n_jobs=-1,
            )
            iso.fit(sample_ref)
            new_vals = np.nan_to_num(test_df[col].to_numpy(dtype=np.float64), nan=0.0).reshape(
                -1, 1
            )
            preds = iso.predict(new_vals) == -1
            wins = split_windows(test_df, window_records=500, event_ts_col=ts_col)
            cached_preds[s.id] = (preds, wins)

        for min_frac in (0.10, 0.15, 0.25):
            corr_hit = corr_n = gen_fp = gen_n = 0
            for s in specs:
                item = cached_preds.get(s.id)
                det = False
                if item is not None:
                    preds, wins = item
                    det = any(float(np.mean(preds[ws:we])) >= min_frac for ws, we in wins)
                if s.kind == "corruption":
                    corr_n += 1
                    corr_hit += int(det)
                else:
                    gen_n += 1
                    gen_fp += int(det)
            obj = (corr_hit / max(1, corr_n)) - 0.5 * (gen_fp / max(1, gen_n))
            if obj > i_obj:
                i_obj = obj
                best_if = TunedBaselineParams(
                    iforest_contamination=contam, iforest_min_flag_frac=min_frac
                )
    best_avh, a_obj = _score_grid(
        "avh_fpr_bounded",
        [TunedBaselineParams(avh_delta_budget=d) for d in (1e-3, 5e-3, 0.01, 0.05)],
    )

    tuned = TunedBaselineParams(
        static_quantile_pad=best_static.static_quantile_pad,
        static_min_violation_frac=best_static.static_min_violation_frac,
        ks_alpha=best_ks.ks_alpha,
        iforest_contamination=best_if.iforest_contamination,
        iforest_min_flag_frac=best_if.iforest_min_flag_frac,
        avh_delta_budget=best_avh.avh_delta_budget,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(
            {
                "tuned_on": [str(d) for d in DEV_TUNE_DIRS],
                "datasets": ["orders", "nyc_tlc"],
                "n_dev_scenarios": len(specs),
                "chosen": tuned.to_dict(),
                "objectives": {
                    "static_range": s_obj,
                    "ks_only": k_obj,
                    "isolation_forest": i_obj,
                    "avh_fpr_bounded": a_obj,
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return tuned
