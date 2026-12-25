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

## 8. v1.1 Post-Hoc Changes (Phase 5.1 — Reported Next To, Never Replacing, `c51bad2`)

Frozen test set for v1.1: `bench/scenarios/eval_posthoc/` (`70` scenarios, `20` genuine natural changes, `6` adversarial scenarios, unseen 2023 weather parquet SHA-256 `edc6b985a6d26299d994f7b4b8194b8cfb607ea990ad87def9fdbbf0b145cf16`). Every change below was motivated strictly by dev sets and the already-reported burned sets (`eval_v2`, `eval_final`, `eval_final_extended`, `eval_weather`):

| Change / Rule / Threshold | Value / Rule | Motivating Burned Scenario(s) |
| --- | --- | --- |
| `linear_scale` known conversion presets | `KNOWN_CONVERSION_SLOPES` (`mi↔km`, `kmh↔ms`, `kg↔lb`, `in↔cm`, `gal↔l`), snap when `|intercept|/scale < 0.08` and rel error `<= 0.04` | `wx_wind_linscale_london` |
| `linear_scale_min_rel_shift` | `0.08 → 0.22` | `fin_lab_gen_seasonal_temp`, `fin_lab_gen_ramp_hum`, `wx_gen_seasonal_temp_all`, `wx_gen_warming_ramp` |
| `linear_scale_max_residual` | `0.20 → 0.10`, plus quantile `R² >= 0.94` | `fin_lab_gen_seasonal_temp`, `ext_lab_signflip_temp_m32`, `ext_lab_trunc_volt_1dec_m49` |
| `linear_scale` median-shift & cancelling-intercept guard | Require `|Δmed|/scale >= 0.25`; reject opposite-sign intercept when `|intercept| > 0.45 * |slope * ref_med|` | `fin_lab_gen_seasonal_temp` (warming room fits like `slope=7.6, intercept=-115`) |
| `linear_scale_min_sharpness` | `0.65` (un-snapped) / `0.55` (snapped preset) | `fin_tlc_gen_ramp_20`, `fin_tlc_gen_ramp_32`, `fin_lab_gen_ramp_hum`, `wx_gen_warming_ramp` |
| `linear_scale` temperature/humidity spread-relative guard | Reject un-snapped `|slope - 1| < 0.30`; on temperature, reject `|Δmed| < max(4.0 * max(mad, 0.5), 0.50 * max(|ref_med|, 1.0))` *(no absolute °C constant)* | `fin_lab_gen_seasonal_temp`, `wx_gen_seasonal_temp_all`, `wx_gen_warming_ramp` |
| `linear_scale` peer-cohort synchrony check | Suppress non-massive, non-preset `temperature`/`humidity` alerts when peers shift in the same direction within `0.35` | `wx_gen_seasonal_temp_all`, `wx_gen_warming_ramp`, `fin_lab_gen_seasonal_temp` |
| `sentinel_injection` extreme-outlier & saturation check | Non-canonical sentinels require `>= 10×` baseline magnitude; exclude values hit repeatedly at warm-up `ref_min`/`ref_max` or non-integer ADC ceiling saturation *(no hard-coded lux value)*; exclude `ILLUMINANCE` from non-canonical sentinels | `fin_lab_gen_seasonal_temp` (normal `2.47467V` ADC quantization, daytime `humidity`, ceiling lux) |
| `sentinel_zero_in_range_min_jump` | `0.45` when `0.0` is inside baseline `[ref_min, ref_max]` | `wx_gen_calm_wind_zero` |
| `truncation_rounding` `d=2` unanimity | `0.85 → 0.96` for `decimals=2` (`0.85` kept for `d=0, 1`) | `fin_lab_gen_seasonal_temp` (normal 2-decimal voltage windows) |
| Headerless `sign_flip` negative-mask detector | Detect `SignFlipFamily` directly on `GLOBAL_PRODUCER_KEY` when `|-x| == |x|` hides flip from `log10(|x|)` GMM | `ext_ord_signflip_headerless_30` |
| Default all-column monitoring + categorical allowlist | Monitor all numeric & categorical domain columns (`total`, `total_amount`, `tolls_amount`, `trip_distance`, `currency`, `region`, `payment_type`) unless excluded; respect `allowlisted_events` on categorical checks | `fin_ord_total_e2_v42`, `ext_tlc_catremap_payment_v1`, `ext_ord_catremap_region_web`, `ext_ord_gen_catadd_currency_sgd` |
| Calibration transfer finding | Documented in `results/phase51_calibration_analysis.md`: 5-bin isotonic improves ECE across datasets (`0.186 → 0.084`), while base-rate shift (`dev/` `0.453` vs `intel_lab` `0.229` / `open_meteo` `0.200`) remains a known limitation | Phase 5 `eval_final` / `eval_final_extended` / `eval_weather` calibration ECE |
