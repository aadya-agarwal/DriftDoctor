"""Single reproducible benchmark entrypoint: `python -m bench.run_bench --all`.

Usage:
- BEFORE code freeze (dev only): `python -m bench.run_bench --dev-only`
- AFTER code freeze (one-shot): `python -m bench.run_bench --all --commit-hash <sha>`
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from bench.baselines import tune_baselines_on_dev
from bench.eval_ablations import run_ablations
from bench.eval_phase2 import _fmt_ci
from bench.eval_phase5_final import run_frozen_suite
from bench.eval_window_sweep import run_concurrent_dev_eval, run_window_sweep
from bench.plots import plot_bar_chart, plot_reliability_diagram, plot_window_sweep


def _write_results_readme(
    out_dir: Path,
    *,
    commit_hash: str,
    final_all: dict[str, Any] | None,
    final_mvp: dict[str, Any] | None,
    final_ext: dict[str, Any] | None,
    final_wx: dict[str, Any] | None,
) -> None:
    lines = [
        "# DriftDoctor Phase 5 Results Summary",
        "",
        f"- **Frozen code commit hash:** `{commit_hash}`",
        "- **Rule:** Zero code changes after the one-shot frozen run; any subsequent fix "
        "is recorded separately as **`post-hoc`**.",
        "- **LLM baseline:** Deferred (optional; no API key configured in `.env`).",
        "",
        "## Frozen One-Shot Evaluation Summary",
        "",
        "| Suite | Config | Detection | Family+θ | Verdict | Gen Accept | R6 Prec | Leaked | FH |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for label, cfg_lbl, payload in (
        ("`eval_final` (64)", "All 11 (**primary**)", final_all),
        ("`eval_final` (64)", "MVP 6 (secondary)", final_mvp),
        ("`eval_final_extended` (30)", "All 11 (**primary**)", final_ext),
        ("`eval_weather` (10)", "All 11 (**primary**)", final_wx),
    ):
        if payload is None:
            continue
        s = payload["summary"]
        lines.append(
            f"| {label} | {cfg_lbl} | {_fmt_ci(s['detection_recall'])} | "
            f"{_fmt_ci(s['param_acc'])} | {_fmt_ci(s['verdict_acc'])} | "
            f"{_fmt_ci(s['genuine_accept'])} | {_fmt_ci(s['r6_precision'])} | "
            f"{_fmt_ci(s['leaked_overall'])} | {_fmt_ci(s['false_hold_overall'])} |"
        )

    lines.extend(
        [
            "",
            "## Artifacts & Reports",
            "- [PREREGISTRATION.md](./PREREGISTRATION.md)",
            "- [phase5_final_all_families.md](./phase5_final_all_families.md)",
            "- [phase5_final_mvp_secondary.md](./phase5_final_mvp_secondary.md)",
            "- [phase5_final_extended.md](./phase5_final_extended.md)",
            "- [phase5_weather.md](./phase5_weather.md)",
            "- [phase5_ablations_dev.md](./phase5_ablations_dev.md)",
            "- [phase5_window_sweep_dev.md](./phase5_window_sweep_dev.md)",
            "- [phase5_concurrent_dev.md](./phase5_concurrent_dev.md)",
            "- [baseline_tuning_dev.json](./baseline_tuning_dev.json)",
            "",
            "## Figures (`results/figures/`)",
            "- `reliability_diagram.svg` — Raw vs isotonic-calibrated confidence",
            "- `baselines_comparison.svg` — DriftDoctor vs 4 tuned baselines",
            "- `ablation_deltas.svg` — Dev ablation impact",
            "- `window_sweep.svg` — R9 window-size tradeoff",
            "- `operational_r12.svg` — R12 TTD / TTDiag / TTR",
        ]
    )
    (out_dir / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Run dev + frozen final suites + plots")
    parser.add_argument("--dev-only", action="store_true", help="Run strictly dev-only tasks")
    parser.add_argument("--final-only", action="store_true", help="Run frozen final suites only")
    parser.add_argument("--commit-hash", default="UNCOMMITTED", help="Frozen git commit SHA")
    parser.add_argument("--out-dir", type=Path, default=Path("results"))
    args = parser.parse_args()

    out_dir: Path = args.out_dir
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    run_dev = args.all or args.dev_only
    run_final = args.all or args.final_only

    if not run_dev and not run_final:
        parser.error("Specify one of --all, --dev-only, or --final-only")

    abl_res = None
    sweep_res = None
    if run_dev:
        tuned = tune_baselines_on_dev(out_dir / "baseline_tuning_dev.json")
        print(f"Tuned baselines on dev: {json.dumps(tuned.to_dict())}")
        abl_res = run_ablations(out_dir)
        sweep_res = run_window_sweep(out_dir)
        run_concurrent_dev_eval(out_dir)
        plot_window_sweep(fig_dir / "window_sweep.svg", sweep_res["rows"])
        plot_bar_chart(
            fig_dir / "ablation_deltas.svg",
            title="Phase 5 Ablations (Dev Scenarios)",
            labels=[r["mode"].replace("_", " ") for r in abl_res["ablations"]],
            series=[
                (
                    "Verdict %",
                    [r["verdict_acc"]["rate"] * 100.0 for r in abl_res["ablations"]],
                    "#2563eb",
                ),
                (
                    "Genuine Accept %",
                    [r["genuine_accept"]["rate"] * 100.0 for r in abl_res["ablations"]],
                    "#10b981",
                ),
                (
                    "Leaked %",
                    [r["leaked_rate"]["rate"] * 100.0 for r in abl_res["ablations"]],
                    "#ef4444",
                ),
            ],
            y_max=100.0,
        )

    final_all = final_mvp = final_ext = final_wx = None
    if run_final:
        final_all = run_frozen_suite(
            "eval_final",
            commit_hash=args.commit_hash,
            include_extended=True,
            out_prefix="phase5_final_all_families",
            run_baselines=True,
            out_dir=out_dir,
        )
        final_mvp = run_frozen_suite(
            "eval_final",
            commit_hash=args.commit_hash,
            include_extended=False,
            out_prefix="phase5_final_mvp_secondary",
            run_baselines=False,
            out_dir=out_dir,
        )
        final_ext = run_frozen_suite(
            "eval_final_extended",
            commit_hash=args.commit_hash,
            include_extended=True,
            out_prefix="phase5_final_extended",
            run_baselines=True,
            out_dir=out_dir,
        )
        final_wx = run_frozen_suite(
            "eval_weather",
            commit_hash=args.commit_hash,
            include_extended=True,
            out_prefix="phase5_weather",
            run_baselines=True,
            out_dir=out_dir,
        )

        s = final_all["summary"]
        plot_reliability_diagram(
            fig_dir / "reliability_diagram.svg",
            title="Calibration Reliability Diagram (eval_final)",
            bins_raw=s["bins_raw"],
            bins_cal=s["bins_cal"],
            ece_raw=s["ece_raw"],
            ece_cal=s["ece_cal"],
        )
        bs = final_all["baselines"]
        b_labels = ["DriftDoctor", *bs.keys()]
        plot_bar_chart(
            fig_dir / "baselines_comparison.svg",
            title="DriftDoctor vs Tuned Baselines (eval_final)",
            labels=b_labels,
            series=[
                (
                    "Detection %",
                    [
                        s["detection_recall"]["rate"] * 100.0,
                        *(bs[k]["detection_recall"]["rate"] * 100.0 for k in bs),
                    ],
                    "#2563eb",
                ),
                (
                    "Genuine Accept %",
                    [
                        s["genuine_accept"]["rate"] * 100.0,
                        *(bs[k]["genuine_accept"]["rate"] * 100.0 for k in bs),
                    ],
                    "#10b981",
                ),
                (
                    "Leaked %",
                    [
                        s["leaked_overall"]["rate"] * 100.0,
                        *(bs[k]["leaked_overall"]["rate"] * 100.0 for k in bs),
                    ],
                    "#ef4444",
                ),
            ],
            y_max=100.0,
        )
        plot_bar_chart(
            fig_dir / "operational_r12.svg",
            title="R12 Operational Latency (Median Records, eval_final)",
            labels=["eval_final", "eval_final_ext", "eval_weather"],
            series=[
                (
                    "TTD",
                    [
                        final_all["summary"]["ttd_med_records"],
                        final_ext["summary"]["ttd_med_records"],
                        final_wx["summary"]["ttd_med_records"],
                    ],
                    "#2563eb",
                ),
                (
                    "TTDiag",
                    [
                        final_all["summary"]["ttdiag_med_records"],
                        final_ext["summary"]["ttdiag_med_records"],
                        final_wx["summary"]["ttdiag_med_records"],
                    ],
                    "#8b5cf6",
                ),
                (
                    "TTR",
                    [
                        final_all["summary"]["ttr_med_records"],
                        final_ext["summary"]["ttr_med_records"],
                        final_wx["summary"]["ttr_med_records"],
                    ],
                    "#10b981",
                ),
            ],
            y_label=" recs",
        )
        _write_results_readme(
            out_dir,
            commit_hash=args.commit_hash,
            final_all=final_all,
            final_mvp=final_mvp,
            final_ext=final_ext,
            final_wx=final_wx,
        )


if __name__ == "__main__":
    main()
