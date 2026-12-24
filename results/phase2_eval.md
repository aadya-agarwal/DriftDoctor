# Phase 2 Evaluation (eval_phase2_v1 — NOT truly held-out)

**Methodology disclosure:** `eval_phase2_v1` influenced 3 `core/` bug fixes (per-producer outlier isolation under natural drift, rejecting unsnapped arbitrary linear fits in MVP `affine_unit`, and silencing `statsmodels` FutureWarnings). Treat these numbers as diagnostic only; use `results/phase2_eval_v2.md` for unbiased generalization metrics.

- **Dev set (calibration only):** 64 scenarios (`orders` + `nyc_tlc` only; zero `intel_lab`)
- **Eval set:** 20 scenarios (15 seen, 5 unseen `intel_lab`)
- **Isotonic calibrator fitted:** `True`
- **Intervals:** all proportions show `k/n (pct%, 95% Wilson [lo, hi]%)`.

## Headline Breakdown (Seen vs Unseen vs Slices)

| Slice | N | Detect | Family Acc | θ Acc | Verdict Acc | Genuine Accept | Bug vs Genuine Prec (R6) | ECE (raw → cal) |
| --- | ---: | --- | --- | --- | --- | --- | --- | ---: |
| Overall (20) | 20 | 15/16 (93.8%, [71.7, 98.9]%) | 15/16 (93.8%, [71.7, 98.9]%) | 14/16 (87.5%, [64.0, 96.5]%) | 19/20 (95.0%, [76.4, 99.1]%) | 4/4 (100.0%, [51.0, 100.0]%) | 15/15 (100.0%, [79.6, 100.0]%) | 0.118 → 0.078 |
| Seen (`orders` + `nyc_tlc`) | 15 | 12/12 (100.0%, [75.8, 100.0]%) | 11/12 (91.7%, [64.6, 98.5]%) | 10/12 (83.3%, [55.2, 95.3]%) | 14/15 (93.3%, [70.2, 98.8]%) | 3/3 (100.0%, [43.9, 100.0]%) | 11/11 (100.0%, [74.1, 100.0]%) | 0.101 → 0.051 |
| Unseen (`intel_lab`) | 5 | 3/4 (75.0%, [30.1, 95.4]%) | 4/4 (100.0%, [51.0, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | 5/5 (100.0%, [56.6, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | 0.169 → 0.160 |
| `timezone_offset` only | 2 | 2/2 (100.0%, [34.2, 100.0]%) | 1/2 (50.0%, [9.5, 90.5]%) | 1/2 (50.0%, [9.5, 90.5]%) | 1/2 (50.0%, [9.5, 90.5]%) | n/a | 1/1 (100.0%, [20.7, 100.0]%) | 0.200 → 0.100 |
| Minority producers | 7 | 5/6 (83.3%, [43.6, 97.0]%) | 5/6 (83.3%, [43.6, 97.0]%) | 4/6 (66.7%, [30.0, 90.3]%) | 6/7 (85.7%, [48.7, 97.4]%) | 1/1 (100.0%, [20.7, 100.0]%) | 5/5 (100.0%, [56.6, 100.0]%) | 0.139 → 0.110 |
| Headerless mixtures (R7) | 1 | 1/1 (100.0%, [20.7, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | n/a | 1/1 (100.0%, [20.7, 100.0]%) | 0.010 → 0.000 |
| Corrupted history (R2) | 1 | 1/1 (100.0%, [20.7, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | n/a | 1/1 (100.0%, [20.7, 100.0]%) | 0.004 → 0.000 |

## Per-Scenario Results

| Scenario | Dataset | Split | True Family / θ | Pred Family / θ | Action (exp) | Conf (raw/cal) | Status / Failure Reason |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `eval_lab_genuine_seasonal` | `intel_lab` | unseen | `seasonal_cycle` `{'amplitude': 1.5, 'period_records': 2000, 'mode': 'additive'}` | `genuine_change` `{}` | `accept` (`accept`) | 0.35/0.20 | OK |
| `eval_lab_humidity_to_fraction` | `intel_lab` | unseen | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | `heal` (`heal`) | 0.91/1.00 | OK |
| `eval_lab_temp_c_to_f` | `intel_lab` | unseen | `affine_unit` `{'preset': 'c_to_f'}` | `affine_unit` `{'preset': 'c_to_f', 'slope': 1.8, 'intercept': 32.0}` | `heal` (`heal`) | 0.96/1.00 | OK |
| `eval_lab_temp_c_to_k` | `intel_lab` | unseen | `affine_unit` `{'preset': 'c_to_k'}` | `affine_unit` `{'preset': 'c_to_k', 'slope': 1.0, 'intercept': 273.15}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `eval_lab_voltage_x1000` | `intel_lab` | unseen | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | `heal` (`heal`) | 0.93/1.00 | OK |
| `eval_ord_corrupted_history_x100` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `eval_ord_currency_x100` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `eval_ord_currency_x1000` | `orders` | seen | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `eval_ord_discount_to_fraction` | `orders` | seen | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | `heal` (`heal`) | 0.95/1.00 | OK |
| `eval_ord_discount_to_percent` | `orders` | seen | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `eval_ord_genuine_allowlisted` | `orders` | seen | `allowlisted_step` `{'factor': 1.18}` | `genuine_change` `{}` | `accept` (`accept`) | 0.69/1.00 | OK |
| `eval_ord_genuine_new_producer` | `orders` | seen | `new_producer_shift` `{'factor': 1.15}` | `genuine_change` `{}` | `accept` (`accept`) | 0.35/0.20 | OK |
| `eval_ord_genuine_ramp` | `orders` | seen | `gradual_ramp` `{'max_delta_pct': 0.28}` | `genuine_change` `{}` | `accept` (`accept`) | 0.71/1.00 | OK |
| `eval_ord_headerless_x100` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `eval_ord_lat_lon_swap` | `orders` | seen | `lat_lon_swap` `{}` | `lat_lon_swap` `{}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `eval_tlc_fare_x100` | `nyc_tlc` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `eval_tlc_ts_ms` | `nyc_tlc` | seen | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `eval_tlc_ts_us` | `nyc_tlc` | seen | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'us'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `quarantine` (`heal`) | 0.52/0.83 | FAIL: theta={'from_unit': 's', 'to_unit': 'ms'} (true={'from_unit': 's', 'to_unit': 'us'}) |
| `eval_tlc_tz_est` | `nyc_tlc` | seen | `timezone_offset` `{'offset_seconds': -18000}` | `timezone_offset` `{'offset_seconds': -18000}` | `quarantine` (`heal`) | 0.95/1.00 | OK |
| `eval_tlc_tz_ist` | `nyc_tlc` | seen | `timezone_offset` `{'offset_seconds': 19800}` | `genuine_change` `{}` | `accept` (`heal`) | 0.35/0.20 | FAIL: family=genuine_change (true=timezone_offset); verdict=accept (expected=heal) |
