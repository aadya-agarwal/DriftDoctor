"""Phase 4a tests: fast KS, incremental profile, lookback leakage, cohort poison-guard."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import yaml
from scipy import stats

from bench.replay.orders_generator import generate_orders
from core.detect import fast_ks_stat
from core.families import ScalePow10Family
from core.profile import build_profile, update_profile_on_accept
from core.semantic_types import SemanticType, get_family_prior, infer_semantic_type
from streaming.operators import DriftDoctorStreamOperator, StreamConfig

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_dev_phase4_disjoint_from_eval_v2_and_eval_final() -> None:
    def _load(subdir: str) -> tuple[set[str], set[int]]:
        ids: set[str] = set()
        motes: set[int] = set()
        for p in (REPO_ROOT / "bench" / "scenarios" / subdir).glob("*.yaml"):
            sc = yaml.safe_load(p.read_text(encoding="utf-8"))
            ids.add(str(sc["id"]))
            if sc["dataset"] == "intel_lab" and sc.get("affected_producers"):
                for m in sc["affected_producers"]:
                    motes.add(int(str(m).split("-")[1]))
        return ids, motes

    d4_ids, d4_motes = _load("dev_phase4")
    v2_ids, v2_motes = _load("eval_v2")
    fin_ids, fin_motes = _load("eval_final")

    assert len(d4_ids) == 17
    assert d4_ids.isdisjoint(v2_ids)
    assert d4_ids.isdisjoint(fin_ids)
    assert d4_motes.isdisjoint(v2_motes)
    assert d4_motes.isdisjoint(fin_motes)


def test_fast_ks_stat_matches_scipy_exact() -> None:
    rng = np.random.default_rng(7)
    a = rng.normal(10.0, 2.0, size=300)
    b = rng.normal(10.5, 2.2, size=250)
    d_fast = fast_ks_stat(np.sort(a), np.sort(b))
    d_scipy = float(stats.ks_2samp(a, b).statistic)
    assert d_fast == pytest.approx(d_scipy, abs=1e-12)


def test_illuminance_semantic_prior_prevents_percent_false_alarms() -> None:
    lux = np.array([10.0, 25.0, 45.0, 80.0])
    sem = infer_semantic_type("light", lux)
    assert sem == SemanticType.ILLUMINANCE
    assert get_family_prior(sem, "fraction_percent") == 0.0
    assert get_family_prior(sem, "scale_pow10") > 0.5
    assert ScalePow10Family().applies_to(sem) is True


def test_incremental_profile_update_preserves_kll_and_context() -> None:
    rng = np.random.default_rng(3)
    vals = rng.normal(100.0, 5.0, size=500)
    prof = build_profile(vals, column="price", producer="app-v4.1")
    prof_with_ctx = prof.__class__(
        **{
            **prof.__dict__,
            "paired_duration_medians": {"dropoff_ts-pickup_ts": 600.0},
            "event_produce_gap_median": 5.0,
        }
    )
    updated = update_profile_on_accept(prof_with_ctx, vals + 10.0, decay=0.25)
    assert updated.kll_values is not None
    assert updated.n_records == 1_000
    assert updated.median > prof.median
    assert updated.paired_duration_medians == {"dropoff_ts-pickup_ts": 600.0}
    assert updated.event_produce_gap_median == 5.0
    assert len(updated.sample_sorted) == len(updated.sample_values)


def test_lookback_buffer_reroutes_previous_window_tail_before_clean() -> None:
    cfg = StreamConfig(
        dataset="orders",
        monitored_columns=["price"],
        event_ts_col="event_ts",
        producer_col="app_version",
        window_records=100,
        window_max_seconds=3_600,
        min_records_on_time_close=100,
        warmup_windows=2,
        enable_lookback=True,
    )
    op = DriftDoctorStreamOperator(cfg)
    df = generate_orders(500, seed=123)
    df["app_version"] = "single-svc"
    # Inject x100 ONLY into the last 10 rows of window 2 (idx 290..299) and all of window 3+4!
    corrupted_idx = set(range(290, 500))
    corrupted_ids = set(df.iloc[sorted(corrupted_idx)]["record_id"].astype(str))
    df.loc[df.index[sorted(corrupted_idx)], "price"] *= 100.0

    clean_ids: set[str] = set()
    for row in df.to_dict(orient="records"):
        out = op.ingest(row, {"app_version": "single-svc", "region": str(row["region"])})
        if out is not None:
            clean_ids.update(str(r["record_id"]) for r in out.clean_records)
    for out in op.flush():
        clean_ids.update(str(r["record_id"]) for r in out.clean_records)

    # ZERO corrupted tail rows from window 2 may leak into clean!
    assert len(corrupted_ids.intersection(clean_ids)) == 0


def test_cohort_prior_not_poisoned_when_majority_producers_corrupt_simultaneously() -> None:
    cfg = StreamConfig(
        dataset="orders",
        monitored_columns=["price"],
        event_ts_col="event_ts",
        producer_col="app_version",
        window_records=100,
        window_max_seconds=3_600,
        min_records_on_time_close=100,
        warmup_windows=2,
        enable_cohort_prior=True,
        cohort_min_records=200,
    )
    op = DriftDoctorStreamOperator(cfg)
    rng = np.random.default_rng(77)

    # First, 3 healthy producers build a clean cohort prior (~800 INR).
    base_ts = 1_735_689_600
    for i in range(300):
        prod = f"healthy-{i % 3}"
        op.ingest(
            {
                "record_id": f"h-{i}",
                "event_ts": base_ts + i,
                "price": float(rng.lognormal(np.log(800.0), 0.3)),
                "quantity": 1,
                "discount_pct": 0.0,
                "total": 800.0,
                "app_version": prod,
                "region": "north",
            },
            {"app_version": prod, "region": "north"},
        )
    assert "price" in op.cohort_profiles
    orig_cohort_med = op.cohort_profiles["price"].median

    # Now introduce 6 brand-new producers ALL simultaneously corrupted x100!
    for p in range(6):
        prod = f"bad-{p}"
        for j in range(100):
            op.ingest(
                {
                    "record_id": f"b-{p}-{j}",
                    "event_ts": base_ts + 500 + p * 100 + j,
                    "price": float(rng.lognormal(np.log(800.0), 0.3) * 100.0),
                    "quantity": 1,
                    "discount_pct": 0.0,
                    "total": 800.0,
                    "app_version": prod,
                    "region": "south",
                },
                {"app_version": prod, "region": "south"},
            )
    op.flush()

    # Cohort median MUST stay clean (~800, NOT poisoned toward 80,000)!
    assert op.cohort_profiles["price"].median == pytest.approx(orig_cohort_med, rel=1e-9)
    assert op.cohort_incidents_rejected >= 6
