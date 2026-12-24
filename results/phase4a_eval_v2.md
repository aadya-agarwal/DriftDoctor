# Phase 4a Streaming Operator Report on Frozen `eval_v2` (ALL 44 scenarios)

Uniform runner defaults across **every** dataset (zero per-dataset overrides): `window_records=500`, `window_max_seconds=600`, `min_records_on_time_close=40`, `warmup_windows=2`, `timeout=60s/scenario`. Evaluated once after Phase 4a tuning strictly on `dev_phase4/` (zero edits to `eval_v2`; `eval_final` never executed). Timeouts and errors are counted as failures.

Intervals show `k/n (pct%, 95% Wilson [lo, hi]%)`.

| Slice | N | Detect | Family Acc | θ Acc | Verdict Acc | Genuine Accept | Bug vs Genuine Prec | Leaked to Clean | False-Hold | Timeouts/Errors | Total / Max Runtime |
| --- | ---: | --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| Overall (44) | 44 | 33/34 (97.1%, [85.1, 99.5]%) | 33/34 (97.1%, [85.1, 99.5]%) | 33/34 (97.1%, [85.1, 99.5]%) | 42/44 (95.5%, [84.9, 98.7]%) | 9/10 (90.0%, [59.6, 98.2]%) | 33/34 (97.1%, [85.1, 99.5]%) | 1519/64872 (2.34%) | 34688/789453 (4.39%) | 1/0 | 399.9s / 60.0s |
| Seen (`orders` + `nyc_tlc`) | 32 | 25/25 (100.0%, [86.7, 100.0]%) | 25/25 (100.0%, [86.7, 100.0]%) | 25/25 (100.0%, [86.7, 100.0]%) | 32/32 (100.0%, [89.3, 100.0]%) | 7/7 (100.0%, [64.6, 100.0]%) | 25/25 (100.0%, [86.7, 100.0]%) | 37/48147 (0.08%) | 90/271853 (0.03%) | 0/0 | 88.4s / 43.0s |
| Unseen (`intel_lab`) | 12 | 8/9 (88.9%, [56.5, 98.0]%) | 8/9 (88.9%, [56.5, 98.0]%) | 8/9 (88.9%, [56.5, 98.0]%) | 10/12 (83.3%, [55.2, 95.3]%) | 2/3 (66.7%, [20.8, 93.9]%) | 8/9 (88.9%, [56.5, 98.0]%) | 1482/16725 (8.86%) | 34598/517600 (6.68%) | 1/0 | 311.5s / 60.0s |
| `timezone_offset` only | 4 | 4/4 (100.0%, [51.0, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | n/a | 4/4 (100.0%, [51.0, 100.0]%) | 0/8987 (0.00%) | 29/31013 (0.09%) | 0/0 | 3.8s / 1.3s |
| Minority producers | 16 | 15/15 (100.0%, [79.6, 100.0]%) | 15/15 (100.0%, [79.6, 100.0]%) | 15/15 (100.0%, [79.6, 100.0]%) | 16/16 (100.0%, [80.6, 100.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | 15/15 (100.0%, [79.6, 100.0]%) | 1482/23153 (6.40%) | 27506/445447 (6.17%) | 0/0 | 181.7s / 24.4s |
| Headerless mixtures (R7) | 3 | 2/3 (66.7%, [20.8, 93.9]%) | 2/3 (66.7%, [20.8, 93.9]%) | 2/3 (66.7%, [20.8, 93.9]%) | 2/3 (66.7%, [20.8, 93.9]%) | n/a | 2/2 (100.0%, [34.2, 100.0]%) | 0/2664 (0.00%) | 0/17336 (0.00%) | 1/0 | 122.7s / 60.0s |

## Per-Scenario Details (including Runtime & Failures)

| Scenario | Dataset | Status | True | Pred | Leaked/True | Runtime (s) | Note |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| `v2_lab_gen_allowlisted_light` | `intel_lab` | `fail` | `allowlisted_step` `{'factor': 1.25}` | `scale_pow10` `{'exponent': 1}` | 0/0 | 28.66 |  |
| `v2_lab_gen_ramp_hum` | `intel_lab` | `ok` | `gradual_ramp` `{'max_delta_pct': 0.2}` | `genuine_change` `{}` | 0/0 | 26.78 |  |
| `v2_lab_gen_seasonal_temp` | `intel_lab` | `ok` | `seasonal_cycle` `{'amplitude': 1.8, 'period_records': 2400, 'mode': 'additive'}` | `genuine_change` `{}` | 0/0 | 20.88 |  |
| `v2_lab_headerless_volt_e3` | `intel_lab` | `timeout` | `scale_pow10` `{'exponent': 3}` | `timeout` `{}` | 0/0 | 60.02 | timeout>60s |
| `v2_lab_hum_to_frac` | `intel_lab` | `ok` | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | 0/1933 | 24.44 |  |
| `v2_lab_hum_to_pct` | `intel_lab` | `ok` | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | 0/1842 | 21.05 |  |
| `v2_lab_light_e2` | `intel_lab` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 231/1945 | 22.47 |  |
| `v2_lab_temp_c_to_f` | `intel_lab` | `ok` | `affine_unit` `{'preset': 'c_to_f'}` | `affine_unit` `{'preset': 'c_to_f', 'slope': 1.8, 'intercept': 32.0}` | 1239/2425 | 23.12 |  |
| `v2_lab_temp_c_to_k` | `intel_lab` | `ok` | `affine_unit` `{'preset': 'c_to_k'}` | `affine_unit` `{'preset': 'c_to_k', 'slope': 1.0, 'intercept': 273.15}` | 12/2370 | 20.38 |  |
| `v2_lab_temp_f_to_c` | `intel_lab` | `ok` | `affine_unit` `{'preset': 'f_to_c'}` | `affine_unit` `{'preset': 'f_to_c', 'slope': 0.5555555555555556, 'intercept': -17.77777777777778}` | 0/2149 | 20.55 |  |
| `v2_lab_voltage_e3` | `intel_lab` | `ok` | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | 0/2068 | 21.25 |  |
| `v2_lab_voltage_em2` | `intel_lab` | `ok` | `scale_pow10` `{'exponent': -2}` | `scale_pow10` `{'exponent': -2}` | 0/1993 | 21.87 |  |
| `v2_ord_corrupt_hist_e2_a` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1221 | 1.40 |  |
| `v2_ord_corrupt_hist_e2_b` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1760 | 0.77 |  |
| `v2_ord_disc_to_frac_v42` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | 24/1333 | 0.71 |  |
| `v2_ord_disc_to_frac_web_minority` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | 0/981 | 0.84 |  |
| `v2_ord_disc_to_pct_v41` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | 0/1680 | 1.35 |  |
| `v2_ord_disc_to_pct_v42` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | 9/1259 | 0.76 |  |
| `v2_ord_gen_allowlisted_12` | `orders` | `ok` | `allowlisted_step` `{'factor': 1.12}` | `genuine_change` `{}` | 0/0 | 0.47 |  |
| `v2_ord_gen_new_prod` | `orders` | `ok` | `new_producer_shift` `{'factor': 1.25}` | `genuine_change` `{}` | 0/0 | 0.53 |  |
| `v2_ord_gen_ramp_22` | `orders` | `ok` | `gradual_ramp` `{'max_delta_pct': 0.22}` | `genuine_change` `{}` | 0/0 | 0.53 |  |
| `v2_ord_gen_seasonal` | `orders` | `ok` | `seasonal_cycle` `{'amplitude': 0.14, 'period_records': 1200, 'mode': 'multiplicative'}` | `genuine_change` `{}` | 0/0 | 0.49 |  |
| `v2_ord_headerless_e2_25` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1043 | 43.03 |  |
| `v2_ord_headerless_e2_40` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1621 | 19.64 |  |
| `v2_ord_price_e1_v42` | `orders` | `ok` | `scale_pow10` `{'exponent': 1}` | `scale_pow10` `{'exponent': 1}` | 0/1167 | 0.65 |  |
| `v2_ord_price_e2_v42` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1353 | 0.58 |  |
| `v2_ord_price_e3_v41` | `orders` | `ok` | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | 0/1862 | 0.68 |  |
| `v2_ord_price_em2_web_minority` | `orders` | `ok` | `scale_pow10` `{'exponent': -2}` | `scale_pow10` `{'exponent': -2}` | 0/1006 | 0.76 |  |
| `v2_ord_swap_v41` | `orders` | `ok` | `lat_lon_swap` `{}` | `lat_lon_swap` `{}` | 0/1983 | 0.73 |  |
| `v2_ord_swap_web_minority` | `orders` | `ok` | `lat_lon_swap` `{}` | `lat_lon_swap` `{}` | 0/940 | 0.61 |  |
| `v2_tlc_corrupt_hist_fare` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/3535 | 1.04 |  |
| `v2_tlc_fare_e2_v1_minority` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/920 | 0.85 |  |
| `v2_tlc_fare_e2_v2` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/3844 | 1.42 |  |
| `v2_tlc_gen_allowlisted_fare` | `nyc_tlc` | `ok` | `allowlisted_step` `{'factor': 1.18}` | `genuine_change` `{}` | 0/0 | 0.71 |  |
| `v2_tlc_gen_holiday_spike` | `nyc_tlc` | `ok` | `holiday_spike` `{'factor': 1.3}` | `genuine_change` `{}` | 0/0 | 0.67 |  |
| `v2_tlc_gen_ramp_fare` | `nyc_tlc` | `ok` | `gradual_ramp` `{'max_delta_pct': 0.25}` | `genuine_change` `{}` | 0/0 | 0.78 |  |
| `v2_tlc_tip_e3_v2` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | 4/3535 | 1.15 |  |
| `v2_tlc_ts_ms_v1_minority` | `nyc_tlc` | `ok` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | 0/893 | 1.10 |  |
| `v2_tlc_ts_ms_v2` | `nyc_tlc` | `ok` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | 0/3762 | 1.25 |  |
| `v2_tlc_ts_us_v2` | `nyc_tlc` | `ok` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'us'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'us'}` | 0/3462 | 1.14 |  |
| `v2_tlc_tz_est_v2` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': -18000}` | `timezone_offset` `{'offset_seconds': -18000}` | 0/3498 | 0.80 |  |
| `v2_tlc_tz_ist_v1_minority` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': 19800}` | `timezone_offset` `{'offset_seconds': 19800}` | 0/908 | 0.57 |  |
| `v2_tlc_tz_ist_v2` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': 19800}` | `timezone_offset` `{'offset_seconds': 19800}` | 0/3801 | 1.10 |  |
| `v2_tlc_tz_p08_v1_minority` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': 28800}` | `timezone_offset` `{'offset_seconds': 28800}` | 0/780 | 1.32 |  |
