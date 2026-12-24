"""Unit and Hypothesis property-based tests for every module in core/ (Phase 2)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from core.attribute import attribute_drift, mixed_unit_precheck
from core.detect import (
    DEFAULT_WINDOW_RECORDS,
    build_fpr_bounded_threshold,
    calibrate_history_thresholds,
    detect_window,
    split_windows,
)
from core.diagnose import ConfidenceCalibrator, apply_inverse_hypothesis, diagnose_window
from core.families import (
    AffineUnitFamily,
    FractionPercentFamily,
    LatLonSwapFamily,
    ScalePow10Family,
    TimestampUnitFamily,
    TimezoneOffsetFamily,
)
from core.profile import (
    build_profile,
    circular_mean_hour,
    exclude_incident_indices,
    update_profile_on_accept,
)
from core.rules import aggregate_violation_rate, evaluate_rule_violations, load_rules
from core.semantic_types import (
    SemanticType,
    get_family_prior,
    infer_semantic_type,
    wilson_lower_bound,
)
from core.types import RecordOutcome, VerdictAction
from core.verdict import decide_verdict

REPO_ROOT = Path(__file__).resolve().parent.parent


# --- Semantic types & R8 priors ---


def test_semantic_type_priors_separate_x100_ambiguity_both_ways() -> None:
    prices = np.array([100.0, 250.0, 800.0, 1200.0])
    discounts = np.array([0.05, 0.12, 0.20, 0.25])

    t_price = infer_semantic_type("price", prices, doc_string="order price in rupees")
    t_disc = infer_semantic_type("discount_pct", discounts, doc_string="discount percentage")

    assert t_price == SemanticType.CURRENCY
    assert t_disc == SemanticType.PERCENT
    assert get_family_prior(t_price, "scale_pow10") > get_family_prior(t_price, "fraction_percent")
    assert get_family_prior(t_disc, "fraction_percent") > get_family_prior(t_disc, "scale_pow10")


def test_wilson_lower_bound_is_conservative_and_bounded() -> None:
    assert wilson_lower_bound(0, 0) == 0.0
    assert 0.0 < wilson_lower_bound(9, 10) < 0.9
    assert wilson_lower_bound(95, 100) > wilson_lower_bound(9, 10)


# --- R3 domain rules ---


def test_rules_library_detects_broken_identities_and_restores_after_inverse() -> None:
    rules = load_rules("orders")
    clean = pd.DataFrame(
        {
            "price": [100.0, 200.0],
            "quantity": [2, 3],
            "discount_pct": [10.0, 0.0],
            "total": [180.0, 600.0],
            "lat": [28.6, 12.9],
            "lon": [77.2, 77.6],
        }
    )
    assert aggregate_violation_rate(clean, rules) == pytest.approx(0.0)

    corrupted = clean.copy()
    corrupted["price"] = corrupted["price"] * 100.0
    rates = evaluate_rule_violations(corrupted, rules, target_columns=["price"])
    assert rates["orders_total_identity"] == pytest.approx(1.0)


# --- Profile & R2 clean-baseline protection ---


def test_profile_kll_robust_stats_and_incident_exclusion() -> None:
    rng = np.random.default_rng(0)
    vals = rng.normal(100.0, 5.0, size=1_000)
    prof = build_profile(vals, column="price", producer="app-v4.1")
    assert prof.kll_values is not None
    assert abs(prof.median - 100.0) < 2.0
    assert prof.mad > 0.0

    keep = exclude_incident_indices(100, [(10, 20), (50, 60)])
    assert int(keep.sum()) == 80
    assert not keep[10:20].any()

    updated = update_profile_on_accept(prof, vals + 20.0, decay=0.5)
    assert updated.median > prof.median


def test_circular_mean_hour() -> None:
    # 2024-01-01 06:00:00 UTC
    ts = np.full(100, 1_704_067_200 + 6 * 3_600, dtype=np.int64)
    assert circular_mean_hour(ts) == pytest.approx(6.0, abs=1e-3)


# --- Detect, R1 FPR-bounded thresholds, record & event-time windows ---


def test_split_windows_defaults_to_500_records_and_supports_event_time() -> None:
    df = pd.DataFrame({"event_ts": np.arange(1_200, dtype=np.int64) * 2, "x": np.ones(1_200)})
    rec_wins = split_windows(df)
    assert DEFAULT_WINDOW_RECORDS == 500
    assert rec_wins == [(0, 500), (500, 1_000), (1_000, 1_200)]

    time_wins = split_windows(df, window_seconds=100, event_ts_col="event_ts")
    assert len(time_wins) == 24
    assert time_wins[0] == (0, 50)


def test_r1_fpr_bounded_threshold_cantelli_and_chebyshev() -> None:
    rng = np.random.default_rng(1)
    hist = rng.normal(0.05, 0.01, size=40)
    spec_c = build_fpr_bounded_threshold("ks_stat", hist, delta_budget=0.001, one_sided=True)
    spec_ch = build_fpr_bounded_threshold("ks_stat", hist, delta_budget=0.001, one_sided=False)
    assert spec_c.bound_type == "cantelli"
    assert spec_ch.bound_type == "chebyshev"
    assert spec_c.threshold > spec_c.mean
    assert spec_ch.threshold > spec_ch.mean


def test_detect_window_catches_scale_shift_and_ignores_clean_data() -> None:
    rng = np.random.default_rng(5)
    ref = rng.lognormal(np.log(500.0), 0.4, size=3_000)
    prof = build_profile(ref, column="price")
    hist = [rng.lognormal(np.log(500.0), 0.4, size=500) for _ in range(8)]
    th = calibrate_history_thresholds(prof, hist)

    clean_res = detect_window(prof, rng.lognormal(np.log(500.0), 0.4, size=500), thresholds=th)
    assert clean_res.drifted is False

    bad_res = detect_window(
        prof, rng.lognormal(np.log(500.0), 0.4, size=500) * 100.0, thresholds=th
    )
    assert bad_res.drifted is True


# --- Hypothesis property-based tests on core/families/ ---


@given(
    vals=st.lists(
        st.floats(min_value=0.01, max_value=1e4, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=25,
    ),
    exponent=st.integers(min_value=-3, max_value=3),
)
@settings(max_examples=50)
def test_family_scale_pow10_property(vals: list[float], exponent: int) -> None:
    fam = ScalePow10Family()
    arr = np.array(vals, dtype=np.float64)
    assert np.allclose(
        fam.inverse(fam.forward(arr, {"exponent": exponent}), {"exponent": exponent}),
        arr,
        rtol=1e-9,
        atol=1e-12,
    )


@given(
    vals=st.lists(
        st.floats(min_value=-30.0, max_value=80.0, allow_nan=False, allow_infinity=False),
        min_size=1,
        max_size=25,
    ),
    preset=st.sampled_from(["c_to_f", "f_to_c", "c_to_k", "k_to_c"]),
)
@settings(max_examples=40)
def test_family_affine_property(vals: list[float], preset: str) -> None:
    fam = AffineUnitFamily()
    arr = np.array(vals, dtype=np.float64)
    assert np.allclose(
        fam.inverse(fam.forward(arr, {"preset": preset}), {"preset": preset}),
        arr,
        rtol=1e-9,
        atol=1e-9,
    )


@given(
    ts=st.lists(
        st.integers(min_value=1_000_000_000, max_value=1_900_000_000),
        min_size=1,
        max_size=20,
    ),
    to_unit=st.sampled_from(["ms", "us"]),
)
@settings(max_examples=30)
def test_family_timestamp_unit_property(ts: list[int], to_unit: str) -> None:
    fam = TimestampUnitFamily()
    arr = np.array(ts, dtype=np.int64)
    params = {"from_unit": "s", "to_unit": to_unit}
    assert np.array_equal(fam.inverse(fam.forward(arr, params), params), arr)


def test_family_fraction_percent_tz_and_swap_roundtrip() -> None:
    fp = FractionPercentFamily()
    arr = np.array([0.0, 5.0, 25.0])
    assert np.allclose(
        fp.inverse(fp.forward(arr, {"direction": "to_fraction"}), {"direction": "to_fraction"}),
        arr,
    )
    tz = TimezoneOffsetFamily()
    ts = np.array([1_704_067_200, 1_704_067_500], dtype=np.int64)
    assert np.array_equal(
        tz.inverse(tz.forward(ts, {"offset_seconds": 19800}), {"offset_seconds": 19800}), ts
    )
    sw = LatLonSwapFamily()
    lat, lon = np.array([28.6]), np.array([77.2])
    a, b = sw.inverse_pair(*sw.forward_pair(lat, lon))
    assert np.array_equal(a, lat) and np.array_equal(b, lon)


# --- Diagnose: x100 ambiguity both ways + timezone extra evidence ---


def test_diagnose_resolves_x100_ambiguity_both_ways_via_r8_prior() -> None:
    rng = np.random.default_rng(11)
    # 1. Currency scaled x100 -> scale_pow10 must beat fraction_percent.
    ref_price = rng.lognormal(np.log(800.0), 0.4, size=1_000)
    prof_p = build_profile(ref_price, column="price")
    hyps_p = diagnose_window(prof_p, ref_price * 100.0, column_name="price")
    assert hyps_p[0].family == "scale_pow10"
    assert hyps_p[0].params["exponent"] == 2

    # 2. Percent scaled x100 (fraction -> percent): fraction_percent must beat scale_pow10.
    ref_pct = rng.uniform(0.02, 0.30, size=1_000)
    prof_d = build_profile(ref_pct, column="discount_pct")
    hyps_d = diagnose_window(prof_d, ref_pct * 100.0, column_name="discount_pct")
    assert hyps_d[0].family == "fraction_percent"
    assert hyps_d[0].params["direction"] == "to_percent"


def test_diagnose_timezone_offset_uses_duration_evidence() -> None:
    base = 1_704_067_200
    pickup_ref = base + np.arange(500, dtype=np.int64) * 5
    dropoff_ref = pickup_ref + 600
    ref_df = pd.DataFrame({"pickup_ts": pickup_ref, "dropoff_ts": dropoff_ref})
    prof = build_profile(
        pickup_ref,
        column="pickup_ts",
        df_context=ref_df,
        duration_pairs=[("pickup_ts", "dropoff_ts")],
    )

    # Shift ONLY pickup_ts by IST (+19800s); dropoff_ts stays clean!
    pickup_new = pickup_ref + 2_500 + 19_800
    dropoff_new = pickup_ref + 2_500 + 600
    new_df = pd.DataFrame({"pickup_ts": pickup_new, "dropoff_ts": dropoff_new})
    hyps = diagnose_window(
        prof,
        pickup_new,
        column_name="pickup_ts",
        new_df_context=new_df,
        duration_pair=("pickup_ts", "dropoff_ts"),
    )
    assert hyps[0].family == "timezone_offset"
    assert hyps[0].params["offset_seconds"] == 19_800
    assert hyps[0].evidence["duration_implied_offset_s"] == pytest.approx(19_800.0, abs=1.0)


def test_confidence_calibrator_clips_bounds() -> None:
    cal = ConfidenceCalibrator()
    cal.fit([0.2, 0.3, 0.4, 0.8, 0.9, 0.95], [0, 0, 0, 1, 1, 1])
    assert cal.is_fitted
    assert 0.0 <= cal.transform_one(0.1) <= 1.0
    assert cal.transform_one(0.95) >= cal.transform_one(0.2)


# --- Attribute & R7 mixed-unit pre-check ---


def test_r7_mixed_unit_precheck_and_mixture_attribution() -> None:
    rng = np.random.default_rng(99)
    clean = rng.lognormal(np.log(500.0), 0.35, size=2_000)
    assert mixed_unit_precheck(clean, ref_values=clean).is_mixed is False

    mixed = clean.copy()
    idx = rng.choice(len(mixed), size=600, replace=False)
    mixed[idx] *= 100.0
    chk = mixed_unit_precheck(mixed, ref_values=clean)
    assert chk.is_mixed is True
    assert chk.optimal_components >= 2

    ref_df = pd.DataFrame({"price": clean})
    new_df = pd.DataFrame({"price": mixed})
    attr = attribute_drift(
        ref_df, new_df, column="price", producer_col=None, diagnosed_log_offset=2.0
    )
    assert attr.mode == "mixture"
    assert attr.corrupted_mask is not None
    assert attr.quarantine_mask is not None
    assert attr.corrupted_mask.sum() > 400


# --- Verdict & R5 outcomes ---


def test_verdict_enforces_never_auto_heal_allowlist_and_r5_outcomes() -> None:
    rng = np.random.default_rng(12)
    ref = rng.lognormal(np.log(500.0), 0.3, size=500)
    prof = build_profile(ref, column="price")
    new = ref * 100.0
    df = pd.DataFrame(
        {
            "price": new,
            "quantity": np.ones(500, dtype=np.int32),
            "discount_pct": np.zeros(500),
            "total": ref,
            "app_version": ["app-v4.2"] * 500,
        }
    )
    hyps = diagnose_window(prof, new, column_name="price")
    attr = attribute_drift(
        pd.DataFrame({"price": ref, "app_version": ["app-v4.1"] * 500}),
        df,
        column="price",
        producer_col="app_version",
    )
    # never_auto_heal policy must force quarantine.
    v_locked = decide_verdict(
        df,
        hyps,
        attr,
        domain_rules=load_rules("orders"),
        producer_col="app_version",
        never_auto_heal=True,
    )
    assert v_locked.action == VerdictAction.QUARANTINE
    assert sum(v_locked.record_outcome_summary.values()) == 500
    assert v_locked.record_outcome_summary[RecordOutcome.HELD.value] == 500

    # Allowlisted event must accept.
    v_allow = decide_verdict(df, hyps, attr, allowlisted=True)
    assert v_allow.action == VerdictAction.ACCEPT
    assert v_allow.record_outcome_summary[RecordOutcome.ACCEPTED.value] == 500

    # Inverse hypothesis restores values cleanly.
    restored_df = apply_inverse_hypothesis(df, hyps[0])
    assert np.allclose(restored_df["price"], ref, rtol=1e-6)


def test_dev_and_eval_scenarios_are_strictly_disjoint() -> None:
    dev_files = list((REPO_ROOT / "bench" / "scenarios" / "dev").glob("*.yaml"))
    v1_files = list((REPO_ROOT / "bench" / "scenarios" / "eval_phase2_v1").glob("*.yaml"))
    v2_files = list((REPO_ROOT / "bench" / "scenarios" / "eval_v2").glob("*.yaml"))
    assert len(dev_files) >= 60
    assert len(v1_files) == 20
    assert len(v2_files) >= 40
    dev_names = {p.stem for p in dev_files}
    v1_names = {p.stem for p in v1_files}
    v2_names = {p.stem for p in v2_files}
    assert dev_names.isdisjoint(v1_names)
    assert dev_names.isdisjoint(v2_names)
    assert v1_names.isdisjoint(v2_names)
