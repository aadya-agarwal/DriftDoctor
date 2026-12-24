# Phase 5 Frozen Evaluation: eval_final_extended (all 11 families)

- **Git commit hash (code freeze):** `c51bad2e480cafbfacff0498b4a13a4c86634cce`
- **Evaluated UTC:** `2026-12-24T12:19:19.287504+00:00`
- **Hardware:** `Intel(R) Core(TM) Ultra 5 125H (18 logical cores), 15.4 GB RAM, Windows-10-10.0.26300-SP0`
- **Freeze manifest verified:** `True` (30 scenarios)

## Primary Metrics (k/n + 95% Wilson CI)

| Metric | Value |
| --- | --- |
| Detection recall | 17/20 (85.0%, [64.0, 94.8]%) |
| Genuine-change FPR | 0/10 (0.0%, [0.0, 27.8]%) |
| Family accuracy | 15/20 (75.0%, [53.1, 88.8]%) |
| Family + θ accuracy | 15/20 (75.0%, [53.1, 88.8]%) |
| Verdict accuracy | 25/30 (83.3%, [66.4, 92.7]%) |
| Genuine-change acceptance | 10/10 (100.0%, [72.2, 100.0]%) |
| R6 bug-vs-genuine precision | 17/17 (100.0%, [81.6, 100.0]%) |
| Leaked-to-clean (overall) | 7750/28965 (26.8%, [26.2, 27.3]%) |
| Leaked-to-clean (headerless) | 4811/7622 (63.1%, [62.0, 64.2]%) |
| False-hold rate (overall) | 218941/463910 (47.2%, [47.1, 47.3]%) |
| False-hold rate (genuine) | 40/100000 (0.0%, [0.0, 0.1]%) |
| False-hold rate (Intel Lab) | 218781/241655 (90.5%, [90.4, 90.7]%) |
| Calibration ECE (raw→iso) | `0.426`→`0.448` |
| Brier score (raw→iso) | `0.360`→`0.377` |
| Operator throughput | `3,399` events/s (145.0s total) |
| Healthy-to-clean delay (recs) | med `298` / p95 `1294` |
| Healthy-to-clean delay (s) | med `609` / p95 `1200` |

## Operational Metrics (R12)

- **TTD (median records at detection):** `1243`
- **TTDiag (median records to exact family+θ):** `1343`
- **TTR (median records to heal/quarantine):** `1243`
- **Escalation rate:** 1158/1160 (99.8%, [99.4, 100.0]%)
- **Remediation precision:** 4982/4982 (100.0%, [99.9, 100.0]%)

## Fair Baselines Comparison (Same Warm-Up Data)

| Method | Detection | Gen Accept | Family+θ | R6 Prec | Leaked | False-hold |
| --- | --- | --- | --- | --- | --- | --- |
| **DriftDoctor** | 17/20 (85.0%, [64.0, 94.8]%) | 10/10 (100.0%, [72.2, 100.0]%) | 15/20 (75.0%, [53.1, 88.8]%) | 17/17 (100.0%, [81.6, 100.0]%) | 7750/28965 (26.8%, [26.2, 27.3]%) | 218941/463910 (47.2%, [47.1, 47.3]%) |
| `static_range` | 11/20 (55.0%, [34.2, 74.2]%) | 7/10 (70.0%, [39.7, 89.2]%) | n/a (unsupported) | n/a (unsupported) | 18806/28965 (64.9%, [64.4, 65.5]%) | 1661/300710 (0.6%, [0.5, 0.6]%) |
| `ks_only` | 13/20 (65.0%, [43.3, 81.9]%) | 4/10 (40.0%, [16.8, 68.7]%) | n/a (unsupported) | n/a (unsupported) | 11921/28965 (41.2%, [40.6, 41.7]%) | 254831/300710 (84.7%, [84.6, 84.9]%) |
| `isolation_forest` | 11/20 (55.0%, [34.2, 74.2]%) | 9/10 (90.0%, [59.6, 98.2]%) | n/a (unsupported) | n/a (unsupported) | 19001/28965 (65.6%, [65.1, 66.1]%) | 94618/300710 (31.5%, [31.3, 31.6]%) |
| `avh_fpr_bounded` | 11/20 (55.0%, [34.2, 74.2]%) | 8/10 (80.0%, [49.0, 94.3]%) | n/a (unsupported) | n/a (unsupported) | 15017/28965 (51.8%, [51.3, 52.4]%) | 182652/300710 (60.7%, [60.6, 60.9]%) |

## Honest Failure Analysis

| Scenario | Dataset | Family | Failure Reason | Leaked |
| --- | --- | --- | --- | ---: |
| `ext_lab_sentinel_0_hum_m36` | `intel_lab` | `sentinel_injection` | missed_detection | 76/395 |
| `ext_lab_signflip_temp_m32` | `intel_lab` | `sign_flip` | wrong_family(pred=linear_scale) | 21/374 |
| `ext_lab_trunc_volt_1dec_m49` | `intel_lab` | `truncation_rounding` | wrong_family(pred=linear_scale) | 106/322 |
| `ext_ord_signflip_headerless_30` | `orders` | `sign_flip` | missed_detection | 1391/1391 |
| `ext_tlc_catremap_payment_v1` | `nyc_tlc` | `category_remap` | missed_detection | 893/893 |
