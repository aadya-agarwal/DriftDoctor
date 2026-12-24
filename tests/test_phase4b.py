"""Phase 4b tests: shadow-check continuity, rule-scoped rollback (R10), clock modes,
5 R5 outcomes, incident memory (R11), LLM explainer stub, 5 extended families, and freeze."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pytest
import yaml

from bench.replay.orders_generator import generate_orders
from core.explainer import LLMExplainerStub, NoOpTemplateExplainer, build_explainer_from_env
from core.families import (
    CategoryRemapFamily,
    LinearScaleFamily,
    SentinelInjectionFamily,
    SignFlipFamily,
    TruncationRoundingFamily,
)
from core.types import AttributionResult, Hypothesis, RecordOutcome
from core.verdict import decide_verdict
from healing.iceberg_store import IcebergS3Sink, InMemorySink, S3IcebergConfig
from healing.rollback import emergency_rollback_table_to_snapshot, rollback_rule
from healing.rules import HealRuleRegistry
from memory.incident_memory import IncidentMemory
from streaming.operators import DriftDoctorStreamOperator, StreamConfig, WindowOutput

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_eval_final_extended_frozen_manifest_and_disjoint_motes() -> None:
    ext_dir = REPO_ROOT / "bench" / "scenarios" / "eval_final_extended"
    manifest = json.loads((ext_dir / "FREEZE_MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["n_scenarios"] == 30

    ext_ids: set[str] = set()
    ext_motes: set[int] = set()
    for fname, expected_sha in manifest["sha256"].items():
        p = ext_dir / fname
        assert hashlib.sha256(p.read_bytes()).hexdigest() == expected_sha
        sc = yaml.safe_load(p.read_text(encoding="utf-8"))
        ext_ids.add(str(sc["id"]))
        if sc["dataset"] == "intel_lab" and sc.get("affected_producers"):
            for m in sc["affected_producers"]:
                ext_motes.add(int(str(m).split("-")[1]))

    for other in ("dev_phase4", "dev_phase4b", "eval_v2", "eval_final"):
        other_dir = REPO_ROOT / "bench" / "scenarios" / other
        if not other_dir.exists():
            continue
        for p in other_dir.glob("*.yaml"):
            sc = yaml.safe_load(p.read_text(encoding="utf-8"))
            assert str(sc["id"]) not in ext_ids
            if sc["dataset"] == "intel_lab" and sc.get("affected_producers"):
                for m in sc["affected_producers"]:
                    assert int(str(m).split("-")[1]) not in ext_motes


def test_shadow_check_suspends_rule_on_midstream_fix_zero_healthy_healed() -> None:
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
        enable_shadow_check_continuity=True,
        auto_heal_confidence=0.80,
    )
    op = DriftDoctorStreamOperator(cfg)
    df = generate_orders(900, seed=101)
    df["app_version"] = "app-v4.2"

    # Windows 0..1 (0..199): clean warm-up.
    # Windows 2..4 (200..499): corrupted x100 -> rule activates and heals!
    # Windows 5..8 (500..899): FIXED back to normal -> shadow check MUST suspend rule!
    df.loc[df.index[200:500], "price"] *= 100.0
    post_fix_ids = set(df.iloc[500:]["record_id"].astype(str))

    healed_ids: set[str] = set()
    for row in df.to_dict(orient="records"):
        out = op.ingest(row, {"app_version": "app-v4.2", "region": str(row["region"])})
        if out is not None:
            healed_ids.update(str(r["record_id"]) for r in out.healed_records)
    for out in op.flush():
        healed_ids.update(str(r["record_id"]) for r in out.healed_records)

    # Rule MUST have been suspended automatically when app-v4.2 returned to normal!
    suspended_incs = [i for i in op.all_incidents if i.get("family") == "rule_suspended"]
    assert len(suspended_incs) >= 1
    assert suspended_incs[0]["status"] == "suspended"

    # ZERO correct records after the fix may be healed!
    assert len(post_fix_ids.intersection(healed_ids)) == 0


def test_rule_scoped_rollback_byte_identical_and_preserves_other_producers() -> None:
    reg = HealRuleRegistry(clock_mode="event_time")
    r_v42 = reg.register_rule(
        column_names=["price"],
        producer_ids=["app-v4.2"],
        family="scale_pow10",
        params={"exponent": 2},
        confidence=0.98,
        now_event_ts_s=1_000.0,
    )
    r_web = reg.register_rule(
        column_names=["price"],
        producer_ids=["web"],
        family="scale_pow10",
        params={"exponent": 2},
        confidence=0.98,
        now_event_ts_s=1_000.0,
    )

    sink = InMemorySink()
    raw_v42 = [
        {"record_id": "v42-1", "price": 50000.0, "app_version": "app-v4.2"},
        {"record_id": "v42-2", "price": 80000.0, "app_version": "app-v4.2"},
    ]
    healed_v42 = [
        {
            "record_id": "v42-1",
            "price": 500.0,
            "app_version": "app-v4.2",
            "rule_id": r_v42.rule_id,
            "original_values_json": json.dumps({"price": 50000.0}),
            "_producer_key": "app-v4.2",
            "_outcome": "repaired",
        },
        {
            "record_id": "v42-2",
            "price": 800.0,
            "app_version": "app-v4.2",
            "rule_id": r_v42.rule_id,
            "original_values_json": json.dumps({"price": 80000.0}),
            "_producer_key": "app-v4.2",
            "_outcome": "repaired",
        },
    ]
    raw_web = [{"record_id": "web-1", "price": 30000.0, "app_version": "web"}]
    healed_web = [
        {
            "record_id": "web-1",
            "price": 300.0,
            "app_version": "web",
            "rule_id": r_web.rule_id,
            "original_values_json": json.dumps({"price": 30000.0}),
            "_producer_key": "web",
            "_outcome": "repaired",
        }
    ]
    sink.write_window_batch(
        [
            WindowOutput(
                producer_key="app-v4.2",
                window_index=0,
                raw_records=raw_v42,
                clean_records=[],
                healed_records=healed_v42,
                quarantine_records=[],
                incidents=[],
            ),
            WindowOutput(
                producer_key="web",
                window_index=0,
                raw_records=raw_web,
                clean_records=[],
                healed_records=healed_web,
                quarantine_records=[],
                incidents=[],
            ),
        ]
    )

    res = rollback_rule(sink, r_v42.rule_id, registry=reg, columns=["price"], actor="test")
    assert res.mode == "rule_scoped"
    assert res.restored_count == 2
    assert res.untouched_healed_count == 1
    assert res.byte_identical_verified is True
    assert res.raw_sha256 == res.restored_sha256

    # app-v4.2 rows restored to exact raw values in quarantine; web row UNTOUCHED in healed!
    assert "web-1" in sink.tables["healed"]
    assert sink.tables["healed"]["web-1"]["price"] == 300.0
    assert sink.tables["quarantine"]["v42-1"]["price"] == 50000.0
    assert sink.tables["quarantine"]["v42-2"]["price"] == 80000.0
    assert reg.rules[r_v42.rule_id].status == "rolled_back"
    assert reg.rules[r_web.rule_id].status == "active"

    # Emergency whole-table rollback strictly rejects non-Iceberg sinks.
    with pytest.raises(TypeError):
        emergency_rollback_table_to_snapshot(sink, "healed", 12345)  # type: ignore[arg-type]


def test_rule_expiry_and_blast_radius_clock_modes() -> None:
    # 1. Event-time mode (default for deterministic replay).
    ev_reg = HealRuleRegistry(
        clock_mode="event_time",
        default_ttl_seconds=600.0,
        default_max_records_cap=150,
        default_blast_window_seconds=300.0,
    )
    ev_rule = ev_reg.register_rule(
        column_names=["price"],
        producer_ids=["app-v4.2"],
        family="scale_pow10",
        params={"exponent": 2},
        confidence=0.98,
        now_event_ts_s=1_000.0,
    )
    ok, _ = ev_reg.check_eligible(ev_rule, event_ts_s=1_200.0, n_records=100)
    assert ok is True
    ev_reg.record_healed(ev_rule, 100, event_ts_s=1_200.0)
    # Hits blast-radius cap (100 + 80 > 150) -> paused!
    ok2, reason2 = ev_reg.check_eligible(ev_rule, event_ts_s=1_250.0, n_records=80)
    assert ok2 is False
    assert reason2 == "blast_radius_cap_exceeded"
    assert ev_rule.status == "paused"

    # Event-time TTL expiry (even though wall clock hasn't moved).
    ev_rule2 = ev_reg.register_rule(
        column_names=["price"],
        producer_ids=["web"],
        family="scale_pow10",
        params={"exponent": 2},
        confidence=0.98,
        now_event_ts_s=1_000.0,
    )
    ok3, reason3 = ev_reg.check_eligible(ev_rule2, event_ts_s=1_700.0, n_records=10)
    assert ok3 is False
    assert reason3 == "rule_expired"
    assert ev_rule2.status == "expired"

    # 2. Wall-time mode (live production).
    wt_reg = HealRuleRegistry(clock_mode="wall_time", default_ttl_seconds=0.05)
    wt_rule = wt_reg.register_rule(
        column_names=["price"],
        producer_ids=["app-v4.2"],
        family="scale_pow10",
        params={"exponent": 2},
        confidence=0.98,
    )
    time.sleep(0.08)
    ok4, reason4 = wt_reg.check_eligible(wt_rule, event_ts_s=0.0, n_records=1)
    assert ok4 is False
    assert reason4 == "rule_expired"


def test_five_r5_outcomes_and_stream_conservation() -> None:
    import pandas as pd

    df = pd.DataFrame({"price": [100.0, 200.0, 300.0, 400.0, 500.0]})
    hyp = Hypothesis(
        family="scale_pow10",
        columns=["price"],
        params={"exponent": 2},
        score=0.95,
        prior=1.0,
        weighted_score=0.95,
        residual=0.01,
        raw_confidence=0.97,
        calibrated_confidence=0.97,
        invertible=True,
    )
    attr = AttributionResult(
        mode="single_global", attributed_producers=["<global>"], healthy_producers=[]
    )
    verdict = decide_verdict(df, [hyp], attr)
    assert set(verdict.record_outcome_summary.keys()) == {o.value for o in RecordOutcome}
    assert sum(verdict.record_outcome_summary.values()) == len(df)

    # Stream conservation invariant across all 5 outcome buckets.
    cfg = StreamConfig(
        dataset="orders",
        monitored_columns=["price"],
        window_records=100,
        window_max_seconds=3_600,
        min_records_on_time_close=100,
        warmup_windows=2,
    )
    op = DriftDoctorStreamOperator(cfg)
    orders = generate_orders(400, seed=7)
    outputs: list[WindowOutput] = []
    for row in orders.to_dict(orient="records"):
        out = op.ingest(row, {"app_version": str(row["app_version"]), "region": str(row["region"])})
        if out is not None:
            outputs.append(out)
    outputs.extend(op.flush())
    for out in outputs:
        assert set(out.outcome_counts.keys()) == {o.value for o in RecordOutcome}
        assert sum(out.outcome_counts.values()) == len(out.raw_records)


def test_incident_memory_and_disabled_explainer(monkeypatch: pytest.MonkeyPatch) -> None:
    mem = IncidentMemory()
    mem.record_from_incident(
        {
            "incident_id": "inc-old-1",
            "column_name": "price",
            "producer_id": "app-v4.2",
            "family": "scale_pow10",
            "parameter": {"exponent": 2},
            "verdict": "heal",
        },
        dataset="orders",
        semantic_type="currency",
    )
    matches = mem.find_matches(
        dataset="orders",
        column_name="price",
        family="scale_pow10",
        params={"exponent": 2},
        producer_id="app-v4.2",
        semantic_type="currency",
    )
    assert len(matches) == 1
    assert matches[0].match_level == "exact"
    assert matches[0].similarity_score == 1.0

    # Disabled default explainer makes zero network calls.
    monkeypatch.setenv("LLM_PROVIDER", "none")
    monkeypatch.setenv("LLM_API_KEY", "")
    explainer = build_explainer_from_env()
    assert isinstance(explainer, NoOpTemplateExplainer)
    res = explainer.explain(
        {"column_name": "price", "producer_id": "app-v4.2", "family": "scale_pow10"},
        recurrence_count=1,
    )
    assert res.used_llm is False
    assert "1 prior incident" in res.summary

    # Stubbed LLM interface also stays offline.
    stub = LLMExplainerStub(provider="gemini", api_key="dummy-key")
    res_stub = stub.explain({"column_name": "price", "family": "scale_pow10"})
    assert res_stub.used_llm is False
    assert "LLM stub" in res_stub.summary


def test_five_extended_families_and_genuine_counterparts() -> None:
    rng = np.random.default_rng(123)

    # 1. linear_scale
    ref_ls = rng.normal(100.0, 15.0, size=500)
    new_ls = ref_ls * 1.35 + 12.0
    params_ls, resid_ls = LinearScaleFamily().estimate(ref_ls, new_ls)
    assert resid_ls < 0.05
    assert params_ls["slope"] == pytest.approx(1.35, abs=0.05)
    assert params_ls["intercept"] == pytest.approx(12.0, abs=2.0)

    # 2. sign_flip (bug caught, normal negatives & small refunds protected!)
    sf = SignFlipFamily()
    ref_pos = np.abs(rng.normal(200.0, 30.0, size=500)) + 10.0
    p_bug, r_bug = sf.estimate(ref_pos, -ref_pos)
    assert p_bug["negated"] is True
    assert r_bug < 0.1
    # Baseline ALREADY has 10% negative refunds -> MUST NOT diagnose sign_flip!
    ref_with_refunds = ref_pos.copy()
    ref_with_refunds[:50] *= -1.0
    p_ref, r_ref = sf.estimate(ref_with_refunds, -ref_with_refunds)
    assert p_ref["negated"] is False
    assert r_ref == float("inf")
    # Small 12% genuine refund spike -> MUST NOT diagnose sign_flip!
    new_small_refund = ref_pos.copy()
    new_small_refund[:60] *= -1.0
    p_sr, _ = sf.estimate(ref_pos, new_small_refund)
    assert p_sr["negated"] is False

    # 3. sentinel_injection (detect-only; normal zeros protected!)
    si = SentinelInjectionFamily()
    assert si.invertible is False
    new_sent = ref_pos.copy()
    new_sent[:150] = -999.0
    p_si, r_si = si.estimate(ref_pos, new_sent)
    assert p_si["sentinel_value"] == -999.0
    assert r_si < 0.8
    ref_zeros = ref_pos.copy()
    ref_zeros[:80] = 0.0
    new_zeros = ref_pos.copy()
    new_zeros[:180] = 0.0
    p_z, _ = si.estimate(ref_zeros, new_zeros)
    assert p_z == {}

    # 4. category_remap (destructive remap caught; genuine addition NOT flagged!)
    cr = CategoryRemapFamily()
    assert cr.invertible is False
    ref_cat = np.array(["INR", "USD", "EUR"] * 100, dtype=object)
    new_remap = np.array(["RS", "US$", "EUR"] * 100, dtype=object)
    p_cr, r_cr = cr.estimate(ref_cat, new_remap)
    assert "RS" in p_cr["unseen_values"]
    assert r_cr < 0.6
    new_add = np.array(["INR", "USD", "EUR"] * 90 + ["SGD"] * 30, dtype=object)
    p_add, _ = cr.estimate(ref_cat, new_add)
    assert p_add == {}

    # 5. truncation_rounding (detect-only precision collapse!)
    tr = TruncationRoundingFamily()
    assert tr.invertible is False
    ref_dec = rng.uniform(10.0, 200.0, size=500)
    new_trunc = np.trunc(ref_dec)
    p_tr, r_tr = tr.estimate(ref_dec, new_trunc)
    assert p_tr["decimals"] == 0
    assert r_tr < 0.2


@pytest.mark.docker
def test_live_iceberg_rule_scoped_rollback_byte_identical() -> None:
    """R10 live SeaweedFS Iceberg + Postgres rule-scoped rollback test."""
    from streaming.python_runner.runner import _load_dotenv_if_present

    _load_dotenv_if_present(REPO_ROOT / ".env")
    ns = f"dd_rb_{int(time.time_ns()) % 10_000_000}"
    sink = IcebergS3Sink(S3IcebergConfig.from_env(namespace=ns))
    reg = HealRuleRegistry(clock_mode="event_time")

    r_a = reg.register_rule(
        column_names=["price"],
        producer_ids=["app-v4.2"],
        family="scale_pow10",
        params={"exponent": 2},
        confidence=0.98,
        now_event_ts_s=1_000.0,
    )
    r_b = reg.register_rule(
        column_names=["price"],
        producer_ids=["web"],
        family="scale_pow10",
        params={"exponent": 2},
        confidence=0.98,
        now_event_ts_s=1_000.0,
    )
    sink.write_window_batch(
        [
            WindowOutput(
                producer_key="app-v4.2",
                window_index=0,
                raw_records=[
                    {"record_id": "a1", "price": 50000.0, "app_version": "app-v4.2"},
                    {"record_id": "a2", "price": 75000.0, "app_version": "app-v4.2"},
                ],
                clean_records=[],
                healed_records=[
                    {
                        "record_id": "a1",
                        "price": 500.0,
                        "app_version": "app-v4.2",
                        "rule_id": r_a.rule_id,
                        "original_values_json": json.dumps({"price": 50000.0}),
                        "_producer_key": "app-v4.2",
                        "_outcome": "repaired",
                    },
                    {
                        "record_id": "a2",
                        "price": 750.0,
                        "app_version": "app-v4.2",
                        "rule_id": r_a.rule_id,
                        "original_values_json": json.dumps({"price": 75000.0}),
                        "_producer_key": "app-v4.2",
                        "_outcome": "repaired",
                    },
                ],
                quarantine_records=[],
                incidents=[],
            ),
            WindowOutput(
                producer_key="web",
                window_index=0,
                raw_records=[{"record_id": "b1", "price": 20000.0, "app_version": "web"}],
                clean_records=[],
                healed_records=[
                    {
                        "record_id": "b1",
                        "price": 200.0,
                        "app_version": "web",
                        "rule_id": r_b.rule_id,
                        "original_values_json": json.dumps({"price": 20000.0}),
                        "_producer_key": "web",
                        "_outcome": "repaired",
                    }
                ],
                quarantine_records=[],
                incidents=[],
            ),
        ]
    )

    pre_snap = sink.current_snapshot_id("healed")
    assert pre_snap is not None

    rb = rollback_rule(sink, r_a.rule_id, registry=reg, columns=["price"], actor="pytest-docker")
    assert rb.mode == "rule_scoped"
    assert rb.restored_count == 2
    assert rb.untouched_healed_count == 1
    assert rb.byte_identical_verified is True

    # Confirm b1 is untouched in Iceberg `healed` and a1/a2 restored in `quarantine`.
    healed_after = sink.read_table_records("healed")
    assert [r["record_id"] for r in healed_after] == ["b1"]
    quar_after = {
        r["record_id"]: json.loads(r["payload_json"]) for r in sink.read_table_records("quarantine")
    }
    assert quar_after["a1"]["price"] == 50000.0
    assert quar_after["a2"]["price"] == 75000.0

    # Verify separate emergency whole-table snapshot rollback restores prior snapshot.
    em = emergency_rollback_table_to_snapshot(sink, "healed", pre_snap, actor="pytest-emergency")
    assert em["mode"] == "emergency_whole_table_snapshot"
    assert em["current_snapshot_id"] == pre_snap
    assert len(sink.read_table_records("healed")) == 3
