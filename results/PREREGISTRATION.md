# DriftDoctor Phase 5 Preregistration

**Status:** PREREGISTERED BEFORE CODE FREEZE — NO FINAL TEST SET HAS BEEN EXECUTED.

## 1. Frozen Test Sets (Never Used for Tuning)

| Set | Scenarios | Datasets | Freeze Manifest |
| --- | ---: | --- | --- |
| `bench/scenarios/eval_final/` | `64` | `orders`, `nyc_tlc`, `intel_lab` (unused motes) | Committed in Phase 3 freeze |
| `bench/scenarios/eval_final_extended/` | `30` | `orders`, `nyc_tlc`, `intel_lab` (unused motes `[15, 28, 32, 36, 49]`) | `FREEZE_MANIFEST.json` (SHA-256, created before Phase 4b detection code) |
| `bench/scenarios/eval_weather/` | `10` | `open_meteo` (2024 multi-city hourly archive: `city-nyc`, `city-london`, `city-delhi`, `26,352` rows, parquet SHA-256 `2ef75fdc0d10001201a23039381c83d2d946449cab6c90516ef5e6cdc3a7d588`) | `FREEZE_MANIFEST.json` (SHA-256, never tuned on) |

## 2. Configurations

- **Primary configuration (all 3 suites: `eval_final`, `eval_final_extended`, `eval_weather`):**
  - `include_extended_families=True` (all 11 transformation families enabled: 6 MVP + 5 extended)
  - Centralized thresholds from `core/thresholds.yaml` (no edits permitted after freeze)
  - Isotonic calibrator fitted strictly on `bench/scenarios/dev/` (`orders` + `nyc_tlc` only)
  - Uniform streaming defaults: `window_records=500`, `window_max_seconds=600`, `min_records_on_time_close=40`, `warmup_windows=2`, `enable_lookback=True`, `max_lookback_windows=2`, `max_lookback_delay_seconds=1200`, `clock_mode="event_time"`, `enable_shadow_check_continuity=True` (including active-heal & quarantine continuity)
- **Secondary configuration (`eval_final` only, computed in the same single run):**
  - `include_extended_families=False` (MVP 6 families only)

## 3. Primary Metrics (All Proportions as `k/n` + 95% Wilson CI)

1. Detection recall (corruptions) & genuine-change FPR
2. Family accuracy & exact parameter **θ** accuracy
3. Verdict accuracy
4. Genuine-change acceptance rate
5. Bug-vs-genuine precision (**R6**)
6. Leaked-to-clean rate (overall, headerless, per dataset)
7. False-hold rate (overall, genuine-change, Intel Lab)
8. Calibration error: 10-bin **ECE** and **Brier score** (raw vs isotonic)
9. Throughput (operator-only `events/s` + end-to-end Kafka → runner → SeaweedFS Iceberg `events/s`) & healthy-to-clean delay (median / p95 in records & seconds)
10. Operational metrics (**R12**): TTD, TTDiag, TTR, escalation rate, remediation precision

## 4. Fair Baselines (Dev-Tuned on `dev/` + `dev_phase4/`, `orders` + `nyc_tlc`, `n=74`)

Chosen values stored in `results/baseline_tuning_dev.json` (objective: `recall - 0.5 * FPR`):
- `static_range`: `static_quantile_pad=0.01`, `static_min_violation_frac=0.02`
- `ks_only`: `ks_alpha=0.0001`
- `isolation_forest`: `iforest_contamination=0.05`, `iforest_min_flag_frac=0.15` (`n_estimators=100`, `2,000`-row warm-up cap)
- `avh_fpr_bounded`: `avh_delta_budget=0.01`
- Optional LLM baseline: **skipped for this run** (explicitly excluded by user decision prior to freeze).

## 5. Dev-Only Supporting Studies

- **Ablations** (`results/phase5_ablations_dev.md`): `no_verdict`, `no_mixture_attribution`, `no_calibration`, `no_robust_r2`, `no_segment_r4`, `no_lookback` — run strictly on dev sets.
- **R9 window-size sweep** (`results/phase5_window_sweep_dev.md`): `{100, 250, 500, 1000, 2000}` records on dev sets.
- **Concurrent multi-bug dev eval** (`results/phase5_concurrent_dev.md`): `6` multi-bug scenarios (12 legs).

## 6. Post-Run Integrity Rule

- Once the user supplies the code-freeze git commit hash, `python -m bench.run_bench --final-only --commit-hash <sha>` runs **once** on `eval_final`, `eval_final_extended`, and `eval_weather`.
- **NO code or threshold changes are allowed after that run.** Any subsequent change or re-run must be clearly separated and labelled **`post-hoc`**.
- **Commit hash to be recorded on execution:** `c51bad2e480cafbfacff0498b4a13a4c86634cce`

## 7. Post-Hoc History & Provenance Note

- **Executed UTC:** `2026-12-24` (one-shot run exited `0` with zero code changes afterward).
- **Frozen code commit hash:** `c51bad2e480cafbfacff0498b4a13a4c86634cce`
- **Repository history note:** Earlier Phase 1–4b commits were mistakenly created in a stale copy of the repository, so git history contains a single combined commit (`c51bad2`) after the frozen test-set commit (`b42a5df`).
- **Integrity evidence:** All `FREEZE_MANIFEST.json` SHA-256 checksums were verified immediately prior to the one-shot run:
  - `eval_final_extended/`: `30/30` YAML SHA-256 checksums matched
  - `eval_weather/`: `10/10` YAML SHA-256 checksums matched + Open-Meteo parquet SHA-256 `2ef75fdc0d10001201a23039381c83d2d946449cab6c90516ef5e6cdc3a7d588` matched
  - `eval_final/`: `64` YAML scenarios (frozen at `b42a5df`)
- **Zero code changes** were made after `c51bad2e480cafbfacff0498b4a13a4c86634cce`. All reported findings—including the `linear_scale` false-hold regressions under the all-11 config—reflect the exact frozen code.
