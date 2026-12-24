"""Phase 4a.1 detection-recall check: before vs after stricter ks_sensitive gate (DEV ONLY).

Compares:
- BEFORE (Phase 3 gate): ks_sensitive fires when ks_stat >= 0.22 and ks_pvalue < 0.005
- AFTER  (Phase 4a gate): ks_sensitive also requires (w_rel >= 0.85 or cusum >= 0.85)
- Optional custom (w_rel, cusum) passed via CLI to evaluate tuning adjustments.

NEVER touches eval_v2 or eval_final.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from bench.injector.apply import DATASET_EVENT_TS_COL, DATASET_PRODUCER_COL, apply_scenario
from bench.injector.scenarios import ScenarioSpec, load_scenario
from bench.replay.datasets import load_canonical_dataset
from core.detect import calibrate_history_thresholds, detect_window
from core.profile import build_profile

DEV_DIRS = [
    Path(__file__).parent / "scenarios" / "dev",
    Path(__file__).parent / "scenarios" / "dev_phase3",
    Path(__file__).parent / "scenarios" / "dev_phase4",
    Path(__file__).parent / "scenarios" / "dev_phase4a1",
]


def _load_base(dataset: str, seed: int) -> pd.DataFrame:
    if dataset == "orders":
        return load_canonical_dataset("orders", max_records=10_000, seed=seed)
    if dataset == "nyc_tlc":
        return load_canonical_dataset("nyc_tlc", max_records=10_000)
    return load_canonical_dataset("intel_lab", max_records=None)


def _split_dual_trigger(
    gdf: pd.DataFrame,
    *,
    ts_col: str,
    window_records: int = 500,
    window_max_seconds: int = 600,
    min_records_on_time_close: int = 40,
) -> list[tuple[int, int]]:
    """Match streaming operator dual-trigger windowing (record count OR time span)."""
    n = len(gdf)
    if n == 0:
        return []
    ts = (
        gdf[ts_col].to_numpy(dtype=np.int64)
        if ts_col in gdf.columns
        else np.zeros(n, dtype=np.int64)
    )
    wins: list[tuple[int, int]] = []
    start = 0
    for i in range(n):
        count = i - start + 1
        if count >= window_records or (
            count >= min_records_on_time_close
            and (int(ts[i]) - int(ts[start])) >= window_max_seconds
        ):
            wins.append((start, i + 1))
            start = i + 1
    if start < n:
        wins.append((start, n))
    return wins


def _check_detection(
    spec: ScenarioSpec,
    *,
    min_wrel: float,
    min_cusum: float,
) -> dict[str, Any]:
    """Check whether any post-onset window triggers drift detection (keyed or global)."""
    base = _load_base(spec.dataset, spec.seed)
    mutated_df, gt_df, summary = apply_scenario(base, spec)
    col = spec.columns[0]
    ts_col = DATASET_EVENT_TS_COL[spec.dataset]
    prod_col = DATASET_PRODUCER_COL[spec.dataset]

    # Mirror streaming keying: per-producer when headers exist, global when headerless.
    if spec.strip_producer_header:
        groups = [("__global__", mutated_df, gt_df)]
    else:
        groups = []
        for p in sorted(summary["affected_producers"]):
            mask = base[prod_col].astype(str) == p
            groups.append(
                (
                    p,
                    mutated_df.loc[mask].reset_index(drop=True),
                    gt_df.loc[mask].reset_index(drop=True),
                )
            )

    detected = False
    max_ks = 0.0
    max_wrel = 0.0
    max_cusum = 0.0
    for key, gdf, ggt in groups:
        wins = _split_dual_trigger(gdf, ts_col=ts_col)
        if len(wins) < 3:
            continue
        # Warm up on clean prefix windows.
        clean_slices: list[np.ndarray] = []
        ref_parts: list[np.ndarray] = []
        test_slices: list[np.ndarray] = []
        for s, e in wins:
            vals = gdf.iloc[s:e][col].to_numpy(dtype=np.float64)
            is_corr_win = bool(ggt.iloc[s:e]["is_corrupted"].any())
            if not is_corr_win and len(test_slices) == 0:
                clean_slices.append(vals)
                ref_parts.append(vals)
            elif is_corr_win:
                test_slices.append(vals)

        if not ref_parts or not test_slices:
            continue
        ref_vals = np.concatenate(ref_parts)
        prof = build_profile(ref_vals, column=col, producer=key)
        # Match streaming warmup: calibrate on available clean windows (last <= 8).
        thresholds = calibrate_history_thresholds(prof, clean_slices[-8:])
        for vals in test_slices:
            det = detect_window(
                prof,
                vals,
                producer=key,
                thresholds=thresholds,
                ks_sensitive_min_wrel=min_wrel,
                ks_sensitive_min_cusum=min_cusum,
            )
            max_ks = max(max_ks, det.ks_stat)
            max_wrel = max(max_wrel, det.wasserstein_rel)
            max_cusum = max(max_cusum, det.cusum_stat)
            if det.drifted:
                detected = True
                break
        if detected:
            break

    is_small_frac = spec.affected_fraction is not None and spec.affected_fraction <= 0.10
    is_ramp = spec.shape == "ramp"
    is_minority_tz = spec.family == "timezone_offset" and bool(spec.affected_producers)
    return {
        "id": spec.id,
        "dataset": spec.dataset,
        "family": spec.family,
        "detected": detected,
        "is_small_frac": is_small_frac,
        "is_ramp": is_ramp,
        "is_minority_tz": is_minority_tz,
        "max_ks": max_ks,
        "max_wrel": max_wrel,
        "max_cusum": max_cusum,
    }


def _evaluate(
    specs: list[ScenarioSpec], *, min_wrel: float, min_cusum: float
) -> list[dict[str, Any]]:
    return [_check_detection(s, min_wrel=min_wrel, min_cusum=min_cusum) for s in specs]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--after-wrel", type=float, default=0.85)
    parser.add_argument("--after-cusum", type=float, default=0.85)
    args = parser.parse_args()

    specs: list[ScenarioSpec] = []
    for d in DEV_DIRS:
        if d.exists():
            for p in sorted(d.glob("*.yaml")):
                sc = load_scenario(p)
                if sc.kind == "corruption":
                    specs.append(sc)

    before = _evaluate(specs, min_wrel=0.0, min_cusum=0.0)
    after = _evaluate(specs, min_wrel=args.after_wrel, min_cusum=args.after_cusum)

    by_fam_b: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_fam_a: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for b, a in zip(before, after, strict=True):
        by_fam_b[b["family"]].append(b)
        by_fam_a[a["family"]].append(a)

    print(f"Total dev corruption scenarios: {len(specs)}")
    print(f"AFTER gate: w_rel >= {args.after_wrel} or cusum >= {args.after_cusum}\n")
    print("| Family | BEFORE recall | AFTER recall | Delta |")
    print("| --- | ---: | ---: | ---: |")
    for fam in sorted(by_fam_b):
        nb = len(by_fam_b[fam])
        kb = sum(r["detected"] for r in by_fam_b[fam])
        ka = sum(r["detected"] for r in by_fam_a[fam])
        print(
            f"| `{fam}` | {kb}/{nb} ({100 * kb / nb:.1f}%) "
            f"| {ka}/{nb} ({100 * ka / nb:.1f}%) | {ka - kb:+d} |"
        )

    print("\n## Targeted slices\n")
    print("| Slice | BEFORE recall | AFTER recall | Delta |")
    print("| --- | ---: | ---: | ---: |")
    for label, pred in (
        ("Ramp corruptions", lambda r: r["is_ramp"]),
        ("5-10% affected fraction", lambda r: r["is_small_frac"]),
        ("Minority-producer TZ shift", lambda r: r["is_minority_tz"]),
        ("ALL corruptions", lambda r: True),
    ):
        sb = [r for r in before if pred(r)]
        sa = [r for r in after if pred(r)]
        n = len(sb)
        kb = sum(r["detected"] for r in sb)
        ka = sum(r["detected"] for r in sa)
        if n > 0:
            print(
                f"| {label} | {kb}/{n} ({100 * kb / n:.1f}%) "
                f"| {ka}/{n} ({100 * ka / n:.1f}%) | {ka - kb:+d} |"
            )

    # List any scenario that dropped from BEFORE=True to AFTER=False, or missed overall.
    dropped = [
        (b, a) for b, a in zip(before, after, strict=True) if b["detected"] and not a["detected"]
    ]
    missed = [a for a in after if not a["detected"]]
    if dropped:
        print("\n## Dropped by stricter gate (BEFORE=True, AFTER=False)")
        for _b, a in dropped:
            print(
                f"  - {a['id']} ({a['family']}): max_ks={a['max_ks']:.3f}, "
                f"max_wrel={a['max_wrel']:.3f}, max_cusum={a['max_cusum']:.3f}"
            )
    if missed:
        print("\n## Missed under AFTER gate")
        for a in missed:
            print(
                f"  - {a['id']} ({a['family']}): max_ks={a['max_ks']:.3f}, "
                f"max_wrel={a['max_wrel']:.3f}, max_cusum={a['max_cusum']:.3f}"
            )


if __name__ == "__main__":
    main()
