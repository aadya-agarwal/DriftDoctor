"""Phase 5 dev-only R9 window-size sweep and concurrent multi-bug evaluation."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from bench.eval_phase2 import _fmt_ci, _params_match, _stat_pair
from bench.injector.apply import apply_forward_single_column, apply_lat_lon_swap, apply_scenario
from bench.injector.scenarios import load_scenario
from bench.replay.datasets import load_canonical_dataset
from core.types import RecordOutcome
from healing.iceberg_store import InMemorySink
from streaming.operators import DriftDoctorStreamOperator
from streaming.python_runner.runner import default_stream_config

WINDOW_SIZES = (100, 250, 500, 1000, 2000)


def _load_base(dataset: str, seed: int) -> pd.DataFrame:
    if dataset == "orders":
        return load_canonical_dataset("orders", max_records=10_000, seed=seed)
    if dataset == "nyc_tlc":
        return load_canonical_dataset("nyc_tlc", max_records=10_000)
    return load_canonical_dataset("intel_lab", max_records=None)


def run_window_sweep(out_dir: Path = Path("results")) -> dict[str, Any]:
    """R9 window-size sweep strictly on dev scenarios (`orders` + `nyc_tlc` from dev_phase4)."""
    d4_dir = Path(__file__).parent / "scenarios" / "dev_phase4"
    specs = [
        load_scenario(p)
        for p in sorted(d4_dir.glob("*.yaml"))
        if load_scenario(p).dataset in {"orders", "nyc_tlc"}
    ]
    bases = {s.id: _load_base(s.dataset, s.seed) for s in specs}

    rows: list[dict[str, Any]] = []
    for win_sz in WINDOW_SIZES:
        p_ok = 0
        c_n = 0
        leaked = 0
        c_tot = 0
        fh = 0
        h_tot = 0
        ttd_recs: list[int] = []
        tot_recs = 0
        t0 = time.perf_counter()

        for spec in specs:
            base = bases[spec.id]
            mutated, gt, summary = apply_scenario(base, spec)
            tot_recs += len(mutated)
            corr_ids = set(gt.loc[gt["is_corrupted"], "record_id"].astype(str))
            healthy_ids = set(gt.loc[~gt["is_corrupted"], "record_id"].astype(str))
            col = spec.columns[0]
            allow = (
                {(col, p) for p in (spec.affected_producers or ["*"])}
                if spec.allowlisted
                else set()
            )
            cfg = replace(
                default_stream_config(spec.dataset),
                window_records=win_sz,
                allowlisted_events=allow,
            )
            op = DriftDoctorStreamOperator(cfg)
            sink = InMemorySink()
            for row in mutated.to_dict(orient="records"):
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
            hh = set(sink.tables["healed"].keys()) | set(sink.tables["quarantine"].keys())
            leaked += len(corr_ids & clean_ids)
            c_tot += len(corr_ids)
            fh += len(healthy_ids & hh)
            h_tot += len(healthy_ids)

            if spec.kind == "corruption":
                c_n += 1
                col_incs = [i for i in op.all_incidents if i["column_name"] == col]
                if any(
                    i["family"] == spec.family
                    and _params_match(spec.family, spec.params, i["parameter"])
                    for i in col_incs
                ):
                    p_ok += 1
                # Approximate TTD in records from start_index
                aff = summary["affected_producers"]
                for p in aff:
                    det_map = op.states.get(p)
                    if det_map and col in det_map.first_detection:
                        ttd_recs.append(int(det_map.first_detection[col]["records_at_detection"]))

        elapsed = time.perf_counter() - t0
        rows.append(
            {
                "window_records": win_sz,
                "param_acc_stat": _stat_pair(p_ok, c_n),
                "param_acc": p_ok / max(1, c_n),
                "leaked_stat": _stat_pair(leaked, c_tot),
                "leaked_rate": leaked / max(1, c_tot),
                "false_hold_stat": _stat_pair(fh, h_tot),
                "false_hold_rate": fh / max(1, h_tot),
                "events_per_s": tot_recs / max(elapsed, 1e-9),
                "avg_det_records": sum(ttd_recs) / len(ttd_recs) if ttd_recs else 0.0,
            }
        )

    payload = {"dev_scenarios": len(specs), "rows": rows}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "phase5_window_sweep_dev.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    lines = [
        "# Phase 5 R9 Window-Size Sweep (Dev Scenarios Only)",
        "",
        "| Window Size | Family+θ | Leaked-to-clean | False-hold | Events/s | Avg Det Records |",
        "| ---: | --- | --- | --- | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| {r['window_records']} | {_fmt_ci(r['param_acc_stat'])} | "
            f"{_fmt_ci(r['leaked_stat'])} | {_fmt_ci(r['false_hold_stat'])} | "
            f"{r['events_per_s']:,.0f} | {r['avg_det_records']:.0f} |"
        )
    (out_dir / "phase5_window_sweep_dev.md").write_text("\n".join(lines), encoding="utf-8")
    return payload


def run_concurrent_dev_eval(out_dir: Path = Path("results")) -> dict[str, Any]:
    """Evaluate 6 concurrent multi-bug dev scenarios (independent attribution + R5)."""
    cdir = Path(__file__).parent / "scenarios" / "dev_concurrent"
    rows: list[dict[str, Any]] = []
    legs_ok = 0
    legs_total = 0
    conserved_all = True

    for p in sorted(cdir.glob("*.yaml")):
        sc = yaml.safe_load(p.read_text(encoding="utf-8"))
        base = _load_base(str(sc["dataset"]), int(sc["seed"])).copy()
        prod_col = "app_version" if sc["dataset"] == "orders" else "device_id"
        for leg in sc["legs"]:
            start = int(leg["start_index"])
            prods = set(leg["affected_producers"])
            mask = (base.index >= start) & (base[prod_col].astype(str).isin(prods))
            idx = base.index[mask]
            if leg["family"] == "lat_lon_swap":
                c1, c2 = leg["columns"]
                nl, nn = apply_lat_lon_swap(
                    base.loc[idx, c1].to_numpy(), base.loc[idx, c2].to_numpy()
                )
                base.loc[idx, c1] = nl
                base.loc[idx, c2] = nn
            else:
                for col in leg["columns"]:
                    arr = apply_forward_single_column(
                        leg["family"], base.loc[idx, col].to_numpy(), leg["params"]
                    )
                    base.loc[idx, col] = arr

        op = DriftDoctorStreamOperator(default_stream_config(str(sc["dataset"])))
        outputs = []
        for row in base.to_dict(orient="records"):
            hdr = {"region": str(row["region"]), prod_col: str(row[prod_col])}
            out = op.ingest(row, hdr)
            if out is not None:
                outputs.append(out)
        outputs.extend(op.flush())

        # Check R5 conservation across all windows
        for out in outputs:
            if sum(out.outcome_counts.values()) != len(out.raw_records):
                conserved_all = False
            if set(out.outcome_counts.keys()) != {o.value for o in RecordOutcome}:
                conserved_all = False

        leg_results = []
        for leg in sc["legs"]:
            legs_total += 1
            col0 = leg["columns"][0]
            prods = set(leg["affected_producers"])
            hit = any(
                i["column_name"] == col0
                and i["producer_id"] in prods
                and i["family"] == leg["family"]
                and _params_match(leg["family"], leg["params"], i["parameter"])
                for i in op.all_incidents
            )
            legs_ok += int(hit)
            leg_results.append(
                {"col": col0, "producers": sorted(prods), "family": leg["family"], "ok": hit}
            )
        rows.append({"scenario_id": sc["id"], "dataset": sc["dataset"], "legs": leg_results})

    payload = {
        "n_scenarios": len(rows),
        "legs_stat": _stat_pair(legs_ok, legs_total),
        "r5_conserved_all": conserved_all,
        "scenarios": rows,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "phase5_concurrent_dev.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )
    lines = [
        "# Phase 5 Concurrent Multi-Bug Evaluation (Dev Scenarios Only)",
        "",
        f"- Concurrent legs correctly diagnosed & attributed: **{_fmt_ci(payload['legs_stat'])}**",
        f"- R5 strict record conservation across every window: **`{conserved_all}`**",
        "",
        "| Scenario | Dataset | Leg Results |",
        "| --- | --- | --- |",
    ]
    for r in rows:
        leg_str = "; ".join(
            f"{lg['col']}@{','.join(lg['producers'])} ({lg['family']}): "
            f"{'OK' if lg['ok'] else 'MISS'}"
            for lg in r["legs"]
        )
        lines.append(f"| `{r['scenario_id']}` | `{r['dataset']}` | {leg_str} |")
    (out_dir / "phase5_concurrent_dev.md").write_text("\n".join(lines), encoding="utf-8")
    return payload
