# Phase 3 Streaming Operator Report on Frozen `eval_v2` (ALL 44 scenarios)

Uniform runner defaults across **every** dataset (zero per-dataset overrides): `window_records=500`, `window_max_seconds=600`, `min_records_on_time_close=40`, `warmup_windows=2`, `timeout=60s/scenario`. Timeouts and errors are counted as failures.

## Disclosure: Changes Made After Any `eval_v2` Run Started in Phase 3

During Phase 3, after the first `bench.eval_phase3_streaming` run had started, the following code/eval-config changes were made before this final uniform run:

1. `streaming/operators.py`: changed `decide_verdict(diag_df, ...)` → `decide_verdict(win_df, ...)` after an R4 segment-discovery mask-length crash (`ValueError: Item wrong length 100 instead of 30`).
2. `bench/eval_phase3_streaming.py` (earlier draft, now reverted to uniform defaults): adjusted `intel_lab` window sizes (`100 → 250 → 45`) and temporarily added `--datasets orders nyc_tlc` to skip `intel_lab` in the earlier partial report; also corrected the summary label `Overall (44)` → `Overall (len(rows))`.
3. This final report reverts all per-dataset overrides and runs all 44 scenarios with identical runner defaults and a hard per-scenario timeout. Zero edits were made to `core/` or `eval_v2`.

Intervals show `k/n (pct%, 95% Wilson [lo, hi]%)`.

| Slice | N | Detect | Family Acc | θ Acc | Verdict Acc | Genuine Accept | Bug vs Genuine Prec | Leaked to Clean | Timeouts/Errors | Total / Max Runtime |
| --- | ---: | --- | --- | --- | --- | --- | --- | ---: | ---: | ---: |
| Overall (44) | 44 | 25/34 (73.5%, [56.9, 85.4]%) | 25/34 (73.5%, [56.9, 85.4]%) | 25/34 (73.5%, [56.9, 85.4]%) | 32/44 (72.7%, [58.2, 83.7]%) | 7/10 (70.0%, [39.7, 89.2]%) | 25/28 (89.3%, [72.8, 96.3]%) | 2275/48147 (4.73%) | 12/0 | 884.2s / 62.4s |
| Seen (`orders` + `nyc_tlc`) | 32 | 25/25 (100.0%, [86.7, 100.0]%) | 25/25 (100.0%, [86.7, 100.0]%) | 25/25 (100.0%, [86.7, 100.0]%) | 32/32 (100.0%, [89.3, 100.0]%) | 7/7 (100.0%, [64.6, 100.0]%) | 25/25 (100.0%, [86.7, 100.0]%) | 2275/48147 (4.73%) | 0/0 | 161.4s / 10.9s |
| Unseen (`intel_lab`) | 12 | 0/9 (0.0%, [0.0, 29.9]%) | 0/9 (0.0%, [0.0, 29.9]%) | 0/9 (0.0%, [0.0, 29.9]%) | 0/12 (0.0%, [0.0, 24.2]%) | 0/3 (0.0%, [0.0, 56.1]%) | 0/3 (0.0%, [0.0, 56.1]%) | 0/0 (0.00%) | 12/0 | 722.8s / 62.4s |
| `timezone_offset` only | 4 | 4/4 (100.0%, [51.0, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | 4/4 (100.0%, [51.0, 100.0]%) | n/a | 4/4 (100.0%, [51.0, 100.0]%) | 6/8987 (0.07%) | 0/0 | 18.2s / 5.3s |
| Minority producers | 16 | 7/15 (46.7%, [24.8, 69.9]%) | 7/15 (46.7%, [24.8, 69.9]%) | 7/15 (46.7%, [24.8, 69.9]%) | 8/16 (50.0%, [28.0, 72.0]%) | 1/1 (100.0%, [20.7, 100.0]%) | 7/7 (100.0%, [64.6, 100.0]%) | 1438/6428 (22.37%) | 8/0 | 517.4s / 62.4s |
| Headerless mixtures (R7) | 3 | 2/3 (66.7%, [20.8, 93.9]%) | 2/3 (66.7%, [20.8, 93.9]%) | 2/3 (66.7%, [20.8, 93.9]%) | 2/3 (66.7%, [20.8, 93.9]%) | n/a | 2/2 (100.0%, [34.2, 100.0]%) | 697/2664 (26.16%) | 1/0 | 78.0s / 60.0s |

## Per-Scenario Details (including Runtime & Failures)

| Scenario | Dataset | Status | True | Pred | Leaked/True | Runtime (s) | Note |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| `v2_lab_gen_allowlisted_light` | `intel_lab` | `timeout` | `allowlisted_step` `{'factor': 1.25}` | `timeout` `{}` | 0/0 | 60.05 | timeout>60s |
| `v2_lab_gen_ramp_hum` | `intel_lab` | `timeout` | `gradual_ramp` `{'max_delta_pct': 0.2}` | `timeout` `{}` | 0/0 | 60.02 | timeout>60s |
| `v2_lab_gen_seasonal_temp` | `intel_lab` | `timeout` | `seasonal_cycle` `{'amplitude': 1.8, 'period_records': 2400, 'mode': 'additive'}` | `timeout` `{}` | 0/0 | 60.02 | timeout>60s |
| `v2_lab_headerless_volt_e3` | `intel_lab` | `timeout` | `scale_pow10` `{'exponent': 3}` | `timeout` `{}` | 0/0 | 60.01 | timeout>60s |
| `v2_lab_hum_to_frac` | `intel_lab` | `timeout` | `fraction_percent` `{'direction': 'to_fraction'}` | `timeout` `{}` | 0/0 | 60.03 | timeout>60s |
| `v2_lab_hum_to_pct` | `intel_lab` | `timeout` | `fraction_percent` `{'direction': 'to_percent'}` | `timeout` `{}` | 0/0 | 60.03 | timeout>60s |
| `v2_lab_light_e2` | `intel_lab` | `timeout` | `scale_pow10` `{'exponent': 2}` | `timeout` `{}` | 0/0 | 60.03 | timeout>60s |
| `v2_lab_temp_c_to_f` | `intel_lab` | `timeout` | `affine_unit` `{'preset': 'c_to_f'}` | `timeout` `{}` | 0/0 | 60.03 | timeout>60s |
| `v2_lab_temp_c_to_k` | `intel_lab` | `timeout` | `affine_unit` `{'preset': 'c_to_k'}` | `timeout` `{}` | 0/0 | 60.02 | timeout>60s |
| `v2_lab_temp_f_to_c` | `intel_lab` | `timeout` | `affine_unit` `{'preset': 'f_to_c'}` | `timeout` `{}` | 0/0 | 60.08 | timeout>60s |
| `v2_lab_voltage_e3` | `intel_lab` | `timeout` | `scale_pow10` `{'exponent': 3}` | `timeout` `{}` | 0/0 | 60.05 | timeout>60s |
| `v2_lab_voltage_em2` | `intel_lab` | `timeout` | `scale_pow10` `{'exponent': -2}` | `timeout` `{}` | 0/0 | 62.39 | timeout>60s |
| `v2_ord_corrupt_hist_e2_a` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1221 | 3.16 |  |
| `v2_ord_corrupt_hist_e2_b` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1760 | 3.32 |  |
| `v2_ord_disc_to_frac_v42` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | 45/1333 | 3.15 |  |
| `v2_ord_disc_to_frac_web_minority` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_fraction'}` | `fraction_percent` `{'direction': 'to_fraction'}` | 762/981 | 2.28 |  |
| `v2_ord_disc_to_pct_v41` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | 0/1680 | 2.78 |  |
| `v2_ord_disc_to_pct_v42` | `orders` | `ok` | `fraction_percent` `{'direction': 'to_percent'}` | `fraction_percent` `{'direction': 'to_percent'}` | 0/1259 | 5.64 |  |
| `v2_ord_gen_allowlisted_12` | `orders` | `ok` | `allowlisted_step` `{'factor': 1.12}` | `genuine_change` `{}` | 0/0 | 5.15 |  |
| `v2_ord_gen_new_prod` | `orders` | `ok` | `new_producer_shift` `{'factor': 1.25}` | `genuine_change` `{}` | 0/0 | 3.61 |  |
| `v2_ord_gen_ramp_22` | `orders` | `ok` | `gradual_ramp` `{'max_delta_pct': 0.22}` | `genuine_change` `{}` | 0/0 | 3.35 |  |
| `v2_ord_gen_seasonal` | `orders` | `ok` | `seasonal_cycle` `{'amplitude': 0.14, 'period_records': 1200, 'mode': 'multiplicative'}` | `genuine_change` `{}` | 0/0 | 3.55 |  |
| `v2_ord_headerless_e2_25` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 697/1043 | 8.02 |  |
| `v2_ord_headerless_e2_40` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1621 | 9.93 |  |
| `v2_ord_price_e1_v42` | `orders` | `ok` | `scale_pow10` `{'exponent': 1}` | `scale_pow10` `{'exponent': 1}` | 20/1167 | 4.72 |  |
| `v2_ord_price_e2_v42` | `orders` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/1353 | 4.89 |  |
| `v2_ord_price_e3_v41` | `orders` | `ok` | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | 0/1862 | 5.29 |  |
| `v2_ord_price_em2_web_minority` | `orders` | `ok` | `scale_pow10` `{'exponent': -2}` | `scale_pow10` `{'exponent': -2}` | 625/1006 | 4.52 |  |
| `v2_ord_swap_v41` | `orders` | `ok` | `lat_lon_swap` `{}` | `lat_lon_swap` `{}` | 55/1983 | 3.33 |  |
| `v2_ord_swap_web_minority` | `orders` | `ok` | `lat_lon_swap` `{}` | `lat_lon_swap` `{}` | 16/940 | 3.67 |  |
| `v2_tlc_corrupt_hist_fare` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 0/3535 | 5.77 |  |
| `v2_tlc_fare_e2_v1_minority` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 34/920 | 5.65 |  |
| `v2_tlc_fare_e2_v2` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 2}` | `scale_pow10` `{'exponent': 2}` | 8/3844 | 5.90 |  |
| `v2_tlc_gen_allowlisted_fare` | `nyc_tlc` | `ok` | `allowlisted_step` `{'factor': 1.18}` | `genuine_change` `{}` | 0/0 | 4.72 |  |
| `v2_tlc_gen_holiday_spike` | `nyc_tlc` | `ok` | `holiday_spike` `{'factor': 1.3}` | `genuine_change` `{}` | 0/0 | 4.69 |  |
| `v2_tlc_gen_ramp_fare` | `nyc_tlc` | `ok` | `gradual_ramp` `{'max_delta_pct': 0.25}` | `genuine_change` `{}` | 0/0 | 4.52 |  |
| `v2_tlc_tip_e3_v2` | `nyc_tlc` | `ok` | `scale_pow10` `{'exponent': 3}` | `scale_pow10` `{'exponent': 3}` | 0/3535 | 5.56 |  |
| `v2_tlc_ts_ms_v1_minority` | `nyc_tlc` | `ok` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | 0/893 | 5.24 |  |
| `v2_tlc_ts_ms_v2` | `nyc_tlc` | `ok` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'ms'}` | 7/3762 | 9.96 |  |
| `v2_tlc_ts_us_v2` | `nyc_tlc` | `ok` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'us'}` | `timestamp_unit` `{'from_unit': 's', 'to_unit': 'us'}` | 0/3462 | 10.89 |  |
| `v2_tlc_tz_est_v2` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': -18000}` | `timezone_offset` `{'offset_seconds': -18000}` | 0/3498 | 4.00 |  |
| `v2_tlc_tz_ist_v1_minority` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': 19800}` | `timezone_offset` `{'offset_seconds': 19800}` | 1/908 | 4.46 |  |
| `v2_tlc_tz_ist_v2` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': 19800}` | `timezone_offset` `{'offset_seconds': 19800}` | 5/3801 | 4.39 |  |
| `v2_tlc_tz_p08_v1_minority` | `nyc_tlc` | `ok` | `timezone_offset` `{'offset_seconds': 28800}` | `timezone_offset` `{'offset_seconds': 28800}` | 0/780 | 5.33 |  |
