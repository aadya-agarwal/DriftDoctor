"""Phase 5 pre-freeze setup tests: eval_weather freeze, Open-Meteo loader, quarantine continuity."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from bench.injector.scenarios import load_scenario
from bench.replay.datasets import load_canonical_dataset
from bench.replay.orders_generator import generate_orders
from streaming.operators import DriftDoctorStreamOperator, StreamConfig

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_eval_weather_freeze_manifest_intact() -> None:
    wx_dir = REPO_ROOT / "bench" / "scenarios" / "eval_weather"
    manifest = json.loads((wx_dir / "FREEZE_MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["n_scenarios"] == 10
    for fname, expected in manifest["sha256"].items():
        p = wx_dir / fname
        assert hashlib.sha256(p.read_bytes()).hexdigest() == expected
        sc = load_scenario(p, enforce_warmup=True)
        assert sc.dataset == "open_meteo"


def test_open_meteo_multicity_loader_schema() -> None:
    df = load_canonical_dataset("open_meteo")
    assert len(df) >= 26_000
    assert set(df["device_id"].unique()) == {"city-nyc", "city-london", "city-delhi"}
    for col in ("record_id", "event_ts", "temperature_2m", "wind_speed_10m", "surface_pressure"):
        assert col in df.columns


def test_quarantine_continuity_holds_until_normal_then_clears() -> None:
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
        never_auto_heal_columns={"price"},  # Force quarantine instead of auto-heal.
    )
    op = DriftDoctorStreamOperator(cfg)
    df = generate_orders(800, seed=321)
    df["app_version"] = "svc-q"
    # Windows 0..1 clean, 2..4 corrupted x100 (quarantined!), 5..7 fixed back to normal.
    df.loc[df.index[200:500], "price"] *= 100.0
    corr_ids = set(df.iloc[200:500]["record_id"].astype(str))

    quar_ids: set[str] = set()
    healed_ids: set[str] = set()
    for row in df.to_dict(orient="records"):
        out = op.ingest(row, {"app_version": "svc-q", "region": str(row["region"])})
        if out is not None:
            quar_ids.update(str(r["record_id"]) for r in out.quarantine_records)
            healed_ids.update(str(r["record_id"]) for r in out.healed_records)
    for out in op.flush():
        quar_ids.update(str(r["record_id"]) for r in out.quarantine_records)
        healed_ids.update(str(r["record_id"]) for r in out.healed_records)

    assert len(healed_ids) == 0
    assert len(corr_ids - quar_ids) == 0
    assert any(i.get("family") == "quarantine_cleared" for i in op.all_incidents)
