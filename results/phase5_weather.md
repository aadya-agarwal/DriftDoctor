# Phase 5 Frozen Evaluation: eval_weather (all 11 families)

- **Git commit hash (code freeze):** `c51bad2e480cafbfacff0498b4a13a4c86634cce`
- **Evaluated UTC:** `2026-12-24T12:22:52.700372+00:00`
- **Hardware:** `Intel(R) Core(TM) Ultra 5 125H (18 logical cores), 15.4 GB RAM, Windows-10-10.0.26300-SP0`
- **Freeze manifest verified:** `True` (10 scenarios)

## Primary Metrics (k/n + 95% Wilson CI)

| Metric | Value |
| --- | --- |
| Detection recall | 6/7 (85.7%, [48.7, 97.4]%) |
| Genuine-change FPR | 3/3 (100.0%, [43.9, 100.0]%) |
| Family accuracy | 6/7 (85.7%, [48.7, 97.4]%) |
| Family + θ accuracy | 6/7 (85.7%, [48.7, 97.4]%) |
| Verdict accuracy | 6/10 (60.0%, [31.3, 83.2]%) |
| Genuine-change acceptance | 0/3 (0.0%, [0.0, 56.1]%) |
| R6 bug-vs-genuine precision | 6/9 (66.7%, [35.4, 87.9]%) |
| Leaked-to-clean (overall) | 311/43396 (0.7%, [0.6, 0.8]%) |
| Leaked-to-clean (headerless) | 287/5192 (5.5%, [4.9, 6.2]%) |
| False-hold rate (overall) | 194865/220124 (88.5%, [88.4, 88.7]%) |
| False-hold rate (genuine) | 76041/79056 (96.2%, [96.1, 96.3]%) |
| False-hold rate (Intel Lab) | n/a |
| Calibration ECE (raw→iso) | `0.105`→`0.221` |
| Brier score (raw→iso) | `0.207`→`0.259` |
| Operator throughput | `1,330` events/s (198.2s total) |
| Healthy-to-clean delay (recs) | med `40` / p95 `120` |
| Healthy-to-clean delay (s) | med `1200` / p95 `1200` |

## Operational Metrics (R12)

- **TTD (median records at detection):** `280`
- **TTDiag (median records to exact family+θ):** `280`
- **TTR (median records to heal/quarantine):** `280`
- **Escalation rate:** 2040/2076 (98.3%, [97.6, 98.7]%)
- **Remediation precision:** 144/144 (100.0%, [97.4, 100.0]%)

## Fair Baselines Comparison (Same Warm-Up Data)

| Method | Detection | Gen Accept | Family+θ | R6 Prec | Leaked | False-hold |
| --- | --- | --- | --- | --- | --- | --- |
| **DriftDoctor** | 6/7 (85.7%, [48.7, 97.4]%) | 0/3 (0.0%, [0.0, 56.1]%) | 6/7 (85.7%, [48.7, 97.4]%) | 6/9 (66.7%, [35.4, 87.9]%) | 311/43396 (0.7%, [0.6, 0.8]%) | 194865/220124 (88.5%, [88.4, 88.7]%) |
| `static_range` | 5/7 (71.4%, [35.9, 91.8]%) | 3/3 (100.0%, [43.9, 100.0]%) | n/a (unsupported) | n/a (unsupported) | 16442/43396 (37.9%, [37.4, 38.3]%) | 0/146624 (0.0%, [0.0, 0.0]%) |
| `ks_only` | 7/7 (100.0%, [64.6, 100.0]%) | 0/3 (0.0%, [0.0, 56.1]%) | n/a (unsupported) | n/a (unsupported) | 167/43396 (0.4%, [0.3, 0.4]%) | 146291/146624 (99.8%, [99.7, 99.8]%) |
| `isolation_forest` | 6/7 (85.7%, [48.7, 97.4]%) | 0/3 (0.0%, [0.0, 56.1]%) | n/a (unsupported) | n/a (unsupported) | 16656/43396 (38.4%, [37.9, 38.8]%) | 34000/146624 (23.2%, [23.0, 23.4]%) |
| `avh_fpr_bounded` | 4/7 (57.1%, [25.0, 84.2]%) | 1/3 (33.3%, [6.1, 79.2]%) | n/a (unsupported) | n/a (unsupported) | 25019/43396 (57.7%, [57.2, 58.1]%) | 53531/146624 (36.5%, [36.3, 36.8]%) |

## Honest Failure Analysis

| Scenario | Dataset | Family | Failure Reason | Leaked |
| --- | --- | --- | --- | ---: |
| `wx_gen_calm_wind_zero` | `open_meteo` | `genuine_zero_spike` | false_alarm(sentinel_injection) | 0/0 |
| `wx_gen_seasonal_temp_all` | `open_meteo` | `seasonal_cycle` | false_alarm(linear_scale) | 0/0 |
| `wx_gen_warming_ramp` | `open_meteo` | `gradual_ramp` | false_alarm(linear_scale) | 0/0 |
| `wx_wind_linscale_london` | `open_meteo` | `linear_scale` | missed_detection | 24/5951 |
