# Phase 2 Frozen Held-Out Evaluation (eval_v2 — 44 scenarios)

**Frozen held-out set:** `eval_v2` was generated with fresh seeds (`20001-20044`) and unused Intel Lab motes (disjoint from `eval_phase2_v1`'s `{1, 2, 7, 18, 21, 22, 45, 48}`) after Phase 2 code was frozen. Evaluated with **zero** changes to `core/`. Minority-producer failures on `nyc_tlc` (`vendor-1`) and small-subset `intel_lab` (`light`) are known issues deferred to Phase 3's keyed `(column, producer)` streaming detection.

- **Dev set (calibration only):** 64 scenarios (`orders` + `nyc_tlc` only; zero `intel_lab`)
- **Eval set:** 44 scenarios (32 seen, 12 unseen `intel_lab`)
- **Isotonic calibrator fitted:** `True`
- **Intervals:** all proportions show `k/n (pct%, 95% Wilson [lo, hi]%)`.

## Headline Breakdown (Seen vs Unseen vs Slices)

| Slice | N | Detect | Family Acc | θ Acc | Verdict Acc | Genuine Accept | Bug vs Genuine Prec (R6) | ECE (raw → cal) |
| --- | ---: | --- | --- | --- | --- | --- | --- | ---: |
| Overall (44) | 44 | 31/34 (91.2%, [77.0, 97.0]%) | 31/34 (91.2%, [77.0, 97.0]%) | 31/34 (91.2%, [77.0, 97.0]%) | 41/44 (93.2%, [81.8, 97.7]%) | 10/10 (100.0%, [72.2, 100.0]%) | 31/31 (100.0%, [89.0, 100.0]%) | 0.119 → 0.060 |
| Seen (`orders` + `nyc_tlc`) | 32 | 25/25 (100.0%, [86.7, 100.0]%) | 23/25 (92.0%, [75.0, 97.8]%) | 23/25 (92.0%, [75.0, 97.8]%) | 30/32 (93.8%, [79.9, 98.3]%) | 7/7 (100.0%, [64.6, 100.0]%) | 23/23 (100.0%, [85.7, 100.0]%) | 0.115 → 0.039 |
| Unseen (`intel_lab`) | 12 | 6/9 (66.7%, [35.4, 87.9]%) | 8/9 (88.9%, [56.5, 98.0]%) | 8/9 (88.9%, [56.5, 98.0]%) | 11/12 (91.7%, [64.6, 98.5]%) | 3/3 (100.0%, [43.9, 100.0]%) | 8/8 (100.0%, [67.6, 100.0]%) | 0.137 → 0.117 |
| `timezone_offset` only | 4 | 4/4 (100.0%, [51.0, 100.0]%) | 2/4 (50.0%, [15.0, 85.0]%) | 2/4 (50.0%, [15.0, 85.0]%) | 2/4 (50.0%, [15.0, 85.0]%) | n/a | 2/2 (100.0%, [34.2, 100.0]%) | 0.199 → 0.100 |
| Minority producers | 16 | 12/15 (80.0%, [54.8, 93.0]%) | 12/15 (80.0%, [54.8, 93.0]%) | 12/15 (80.0%, [54.8, 93.0]%) | 13/16 (81.2%, [57.0, 93.4]%) | 1/1 (100.0%, [20.7, 100.0]%) | 12/12 (100.0%, [75.8, 100.0]%) | 0.149 → 0.048 |
| Headerless mixtures (R7) | 3 | 3/3 (100.0%, [43.9, 100.0]%) | 3/3 (100.0%, [43.9, 100.0]%) | 3/3 (100.0%, [43.9, 100.0]%) | 3/3 (100.0%, [43.9, 100.0]%) | n/a | 3/3 (100.0%, [43.9, 100.0]%) | 0.023 → 0.000 |
| Corrupted history (R2) | 3 | 3/3 (100.0%, [43.9, 100.0]%) | 3/3 (100.0%, [43.9, 100.0]%) | 3/3 (100.0%, [43.9, 100.0]%) | 3/3 (100.0%, [43.9, 100.0]%) | n/a | 3/3 (100.0%, [43.9, 100.0]%) | 0.006 → 0.000 |

## Per-Scenario Results

| Scenario | Dataset | Split | True Family / θ | Pred Family / θ | Action (exp) | Conf (raw/cal) | Status / Failure Reason |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `v2_lab_gen_allowlisted_light` | `intel_lab` | unseen | `allowlisted_step` `{'factor': 1.25}` | `genuine_change` `{}` | `accept` (`accept`) | 0.73/1.00 | OK |
| `v2_lab_gen_ramp_hum` | `intel_lab` | unseen | `gradual_ramp` `{'max_delta_pct': 0.2}` | `genuine_change` `{}` | `accept` (`accept`) | 0.35/0.20 | OK |
| `v2_lab_gen_seasonal_temp` | `intel_lab` | unseen | `seasonal_cycle` `{'amplitude': 1.8, 'period_records': 2400, 'mode': 'additive'}` | `genuine_change` `{}` | `accept` (`accept`) | 0.35/0.20 | OK |
| `v2_lab_headerless_volt_e3` | `intel_lab` | unseen | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | `heal` (`heal`) | 0.94/1.00 | OK |
| `v2_lab_hum_to_frac` | `intel_lab` | unseen | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | `heal` (`heal`) | 0.91/1.00 | OK |
| `v2_lab_hum_to_pct` | `intel_lab` | unseen | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | `heal` (`heal`) | 0.93/1.00 | OK |
| `v2_lab_light_e2` | `intel_lab` | unseen | `scale_pow10` `{'exponent': 2}` | `genuine_change` `{}` | `accept` (`heal`) | 0.35/0.20 | FAIL: family=genuine_change (true=scale_pow10); verdict=accept (expected=heal); detector did not fire |
| `v2_lab_temp_c_to_f` | `intel_lab` | unseen | `affine_unit` `{'preset': 'c_to_f'}` | `affine_unit` `{'preset': 'c_to_f', 'slope': 1.8, 'intercept': 32.0}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_lab_temp_c_to_k` | `intel_lab` | unseen | `affine_unit` `{'preset': 'c_to_k'}` | `affine_unit` `{'preset': 'c_to_k', 'slope': 1.0, 'intercept': 273.15}` | `heal` (`heal`) | 0.98/1.00 | OK |
| `v2_lab_temp_f_to_c` | `intel_lab` | unseen | `affine_unit` `{'preset': 'f_to_c'}` | `affine_unit` `{'preset': 'f_to_c', 'slope': 0.5555555555555556, 'intercept': -17.77777777777778}` | `heal` (`heal`) | 0.97/1.00 | OK |
| `v2_lab_voltage_e3` | `intel_lab` | unseen | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | `heal` (`heal`) | 0.93/1.00 | OK |
| `v2_lab_voltage_em2` | `intel_lab` | unseen | `scale_pow10` `{'exponent': -2}` | `scale_pow10` `{'exponent': -2}` | `heal` (`heal`) | 0.93/1.00 | OK |
| `v2_ord_corrupt_hist_e2_a` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_ord_corrupt_hist_e2_b` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_ord_disc_to_frac_v42` | `orders` | seen | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | `heal` (`heal`) | 0.95/1.00 | OK |
| `v2_ord_disc_to_frac_web_minority` | `orders` | seen | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | `heal` (`heal`) | 0.95/1.00 | OK |
| `v2_ord_disc_to_pct_v41` | `orders` | seen | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_ord_disc_to_pct_v42` | `orders` | seen | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_ord_gen_allowlisted_12` | `orders` | seen | `allowlisted_step` `{'factor': 1.12}` | `genuine_change` `{}` | `accept` (`accept`) | 0.35/0.20 | OK |
| `v2_ord_gen_new_prod` | `orders` | seen | `new_producer_shift` `{'factor': 1.25}` | `genuine_change` `{}` | `accept` (`accept`) | 0.70/1.00 | OK |
| `v2_ord_gen_ramp_22` | `orders` | seen | `gradual_ramp` `{'max_delta_pct': 0.22}` | `genuine_change` `{}` | `accept` (`accept`) | 0.67/1.00 | OK |
| `v2_ord_gen_seasonal` | `orders` | seen | `seasonal_cycle` `{'amplitude': 0.14, 'period_records': 1200, 'mode': 'multiplicative'}` | `genuine_change` `{}` | `accept` (`accept`) | 0.47/0.83 | OK |
| `v2_ord_headerless_e2_25` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_ord_headerless_e2_40` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_ord_price_e1_v42` | `orders` | seen | `scale_pow10` `{'exponent': 1}` | `scale_pow10` `{'exponent': 1}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_ord_price_e2_v42` | `orders` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_ord_price_e3_v41` | `orders` | seen | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_ord_price_em2_web_minority` | `orders` | seen | `scale_pow10` `{'exponent': -2}` | `scale_pow10` `{'exponent': -2}` | `heal` (`heal`) | 0.96/1.00 | OK |
| `v2_ord_swap_v41` | `orders` | seen | `lat_lon_swap` `{}` | `lat_lon_swap` `{}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_ord_swap_web_minority` | `orders` | seen | `lat_lon_swap` `{}` | `lat_lon_swap` `{}` | `heal` (`heal`) | 0.89/1.00 | OK |
| `v2_tlc_corrupt_hist_fare` | `nyc_tlc` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_tlc_fare_e2_v1_minority` | `nyc_tlc` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_tlc_fare_e2_v2` | `nyc_tlc` | seen | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | `heal` (`heal`) | 0.99/1.00 | OK |
| `v2_tlc_gen_allowlisted_fare` | `nyc_tlc` | seen | `allowlisted_step` `{'factor': 1.18}` | `genuine_change` `{}` | `accept` (`accept`) | 0.47/0.83 | OK |
| `v2_tlc_gen_holiday_spike` | `nyc_tlc` | seen | `holiday_spike` `{'factor': 1.3}` | `genuine_change` `{}` | `accept` (`accept`) | 0.47/0.83 | OK |
| `v2_tlc_gen_ramp_fare` | `nyc_tlc` | seen | `gradual_ramp` `{'max_delta_pct': 0.25}` | `genuine_change` `{}` | `accept` (`accept`) | 0.47/0.83 | OK |
| `v2_tlc_tip_e3_v2` | `nyc_tlc` | seen | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_tlc_ts_ms_v1_minority` | `nyc_tlc` | seen | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `quarantine` (`heal`) | 0.52/0.83 | OK |
| `v2_tlc_ts_ms_v2` | `nyc_tlc` | seen | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_tlc_ts_us_v2` | `nyc_tlc` | seen | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'us'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'us'}` | `heal` (`heal`) | 1.00/1.00 | OK |
| `v2_tlc_tz_est_v2` | `nyc_tlc` | seen | `timezone_offset` `{'offset_seconds': -18000}` | `timezone_offset` `{'offset_seconds': -18000}` | `quarantine` (`heal`) | 0.95/1.00 | OK |
| `v2_tlc_tz_ist_v1_minority` | `nyc_tlc` | seen | `timezone_offset` `{'offset_seconds': 19800}` | `genuine_change` `{}` | `accept` (`heal`) | 0.35/0.20 | FAIL: family=genuine_change (true=timezone_offset); verdict=accept (expected=heal) |
| `v2_tlc_tz_ist_v2` | `nyc_tlc` | seen | `timezone_offset` `{'offset_seconds': 19800}` | `timezone_offset` `{'offset_seconds': 19800}` | `heal` (`heal`) | 0.95/1.00 | OK |
| `v2_tlc_tz_p08_v1_minority` | `nyc_tlc` | seen | `timezone_offset` `{'offset_seconds': 28800}` | `genuine_change` `{}` | `accept` (`heal`) | 0.35/0.20 | FAIL: family=genuine_change (true=timezone_offset); verdict=accept (expected=heal) |
