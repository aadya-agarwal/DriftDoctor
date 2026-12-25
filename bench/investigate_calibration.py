"""Phase 5.1 calibration transfer investigation (burned sets only, never eval_posthoc)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression

from bench.eval_ablations import fit_dev_calibrator
from bench.eval_phase2 import _params_match
from bench.eval_phase5_final import _load_base
from bench.injector.apply import DATASET_EVENT_TS_COL, apply_scenario
from bench.injector.scenarios import load_scenario
from core.detect import split_windows
from core.diagnose import diagnose_window
from core.profile import build_profile

BURNED_SUITES = ("eval_v2", "eval_final", "eval_final_extended", "eval_weather")


def _ece_brier(c: np.ndarray, y: np.ndarray, n_bins: int = 10) -> tuple[float, float]:
    if len(c) == 0:
        return (math.nan, math.nan)
    brier = float(np.mean((c - y) ** 2))
    ece = 0.0
    for b in range(n_bins):
        lo, hi = b / n_bins, (b + 1) / n_bins
        m = (c >= lo) & (c <= hi if b == n_bins - 1 else c < hi)
        if m.any():
            ece += (float(m.sum()) / len(c)) * abs(float(np.mean(c[m])) - float(np.mean(y[m])))
    return (ece, brier)


def _collect_points(suite_dir: Path) -> list[dict[str, Any]]:
    pts: list[dict[str, Any]] = []
    for p in sorted(suite_dir.glob("*.yaml")):
        spec = load_scenario(p)
        base = _load_base(spec)
        mut, _gt, summary = apply_scenario(base, spec)
        col = spec.columns[0]
        if not np.issubdtype(mut[col].dtype, np.number):
            continue
        start_idx = int(summary["start_index"])
        ref_vals = mut.iloc[:start_idx][col].to_numpy(dtype=np.float64)
        prof = build_profile(ref_vals, column=col, producer="global")
        ts_col = DATASET_EVENT_TS_COL[spec.dataset]
        wins = split_windows(mut.iloc[start_idx:], window_records=500, event_ts_col=ts_col)
        if not wins:
            continue
        s, e = wins[0]
        w_df = mut.iloc[start_idx + s : start_idx + e]
        hyps = diagnose_window(
            prof,
            w_df[col].to_numpy(dtype=np.float64),
            column_name=col,
            new_df_context=w_df,
            include_extended=True,
        )
        top = hyps[0]
        ok = (
            (top.family in {"no_change", "genuine_change"})
            if spec.kind == "genuine_change"
            else (top.family == spec.family and _params_match(spec.family, spec.params, top.params))
        )
        pts.append(
            {
                "dataset": spec.dataset,
                "family": top.family,
                "raw_conf": float(top.raw_confidence),
                "correct": 1 if ok else 0,
            }
        )
    return pts


def main() -> None:
    root = Path(__file__).parent / "scenarios"
    dev_pts = _collect_points(root / "dev")
    eval_pts: list[dict[str, Any]] = []
    for s in BURNED_SUITES:
        eval_pts.extend(_collect_points(root / s))

    # Fit calibrators strictly on dev/
    dev_x = np.array([p["raw_conf"] for p in dev_pts], dtype=np.float64)
    dev_y = np.array([p["correct"] for p in dev_pts], dtype=np.float64)
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(dev_x, dev_y)
    platt = LogisticRegression(C=1.0).fit(dev_x.reshape(-1, 1), dev_y)

    # Shrunk per-family mean bias calibration
    global_acc = float(np.mean(dev_y))
    fam_acc: dict[str, float] = {}
    for fam in {p["family"] for p in dev_pts}:
        ys = [p["correct"] for p in dev_pts if p["family"] == fam]
        n = len(ys)
        fam_acc[fam] = (sum(ys) + 5.0 * global_acc) / (n + 5.0)

    def _eval_slice(name: str, pts: list[dict[str, Any]]) -> dict[str, Any]:
        x = np.array([p["raw_conf"] for p in pts], dtype=np.float64)
        y = np.array([p["correct"] for p in pts], dtype=np.float64)
        c_iso = iso.predict(x)
        c_platt = platt.predict_proba(x.reshape(-1, 1))[:, 1]
        c_fam = np.array(
            [0.5 * p["raw_conf"] + 0.5 * fam_acc.get(p["family"], global_acc) for p in pts],
            dtype=np.float64,
        )
        return {
            "slice": name,
            "n": len(pts),
            "acc": float(np.mean(y)),
            "mean_raw_conf": float(np.mean(x)),
            "raw_ece10": _ece_brier(x, y, 10)[0],
            "raw_ece5": _ece_brier(x, y, 5)[0],
            "iso_ece10": _ece_brier(c_iso, y, 10)[0],
            "iso_ece5": _ece_brier(c_iso, y, 5)[0],
            "platt_ece10": _ece_brier(c_platt, y, 10)[0],
            "shrunk_fam_ece10": _ece_brier(c_fam, y, 10)[0],
            "raw_brier": _ece_brier(x, y, 10)[1],
            "platt_brier": _ece_brier(c_platt, y, 10)[1],
            "iso_brier": _ece_brier(c_iso, y, 10)[1],
        }

    rows = [_eval_slice("ALL_BURNED", eval_pts)]
    for ds in ("orders", "nyc_tlc", "intel_lab", "open_meteo"):
        sub = [p for p in eval_pts if p["dataset"] == ds]
        if sub:
            rows.append(_eval_slice(ds, sub))

    out = Path("results/phase51_calibration_analysis.json")
    out.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    md_lines = [
        "# Phase 5.1 Calibration Transfer Analysis (Burned Sets Only)",
        "",
        f"Fitted strictly on `dev/` (`n={len(dev_pts)}`, `acc={global_acc:.3f}`, "
        f"`mean_raw_conf={float(np.mean(dev_x)):.3f}` — `orders` + `nyc_tlc` only).",
        "",
        "| Slice | n | Acc | MeanRaw | RawECE10 | IsoECE10 | IsoECE5 | PlattECE10 | FamECE10 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        md_lines.append(
            f"| `{r['slice']}` | {r['n']} | {r['acc']:.3f} | {r['mean_raw_conf']:.3f} | "
            f"{r['raw_ece10']:.3f} | {r['iso_ece10']:.3f} | {r['iso_ece5']:.3f} | "
            f"{r['platt_ece10']:.3f} | {r['shrunk_fam_ece10']:.3f} |"
        )
    Path("results/phase51_calibration_analysis.md").write_text(
        "\n".join(md_lines) + "\n", encoding="utf-8"
    )
    print("\n".join(md_lines))
    _ = fit_dev_calibrator


if __name__ == "__main__":
    main()
