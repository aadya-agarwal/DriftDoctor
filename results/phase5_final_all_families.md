# Phase 5 Frozen Evaluation: eval_final (all 11 families)

- **Git commit hash (code freeze):** `c51bad2e480cafbfacff0498b4a13a4c86634cce`
- **Evaluated UTC:** `2026-12-24T12:12:25.448170+00:00`
- **Hardware:** `Intel(R) Core(TM) Ultra 5 125H (18 logical cores), 15.4 GB RAM, Windows-10-10.0.26300-SP0`
- **Freeze manifest verified:** `True` (64 scenarios)

## Primary Metrics (k/n + 95% Wilson CI)

| Metric | Value |
| --- | --- |
| Detection recall | 48/49 (98.0%, [89.3, 99.6]%) |
| Genuine-change FPR | 4/15 (26.7%, [10.9, 52.0]%) |
| Family accuracy | 48/49 (98.0%, [89.3, 99.6]%) |
| Family + θ accuracy | 48/49 (98.0%, [89.3, 99.6]%) |
| Verdict accuracy | 59/64 (92.2%, [83.0, 96.6]%) |
| Genuine-change acceptance | 11/15 (73.3%, [48.0, 89.1]%) |
| R6 bug-vs-genuine precision | 48/52 (92.3%, [81.8, 97.0]%) |
| Leaked-to-clean (overall) | 1288/99242 (1.3%, [1.2, 1.4]%) |
| Leaked-to-clean (headerless) | 0/27328 (0.0%, [0.0, 0.0]%) |
| False-hold rate (overall) | 727361/1235108 (58.9%, [58.8, 59.0]%) |
| False-hold rate (genuine) | 174697/304300 (57.4%, [57.2, 57.6]%) |
| False-hold rate (Intel Lab) | 726792/834257 (87.1%, [87.0, 87.2]%) |
| Calibration ECE (raw→iso) | `0.226`→`0.218` |
| Brier score (raw→iso) | `0.187`→`0.194` |
| Operator throughput | `2,576` events/s (518.1s total) |
| Healthy-to-clean delay (recs) | med `302` / p95 `1325` |
| Healthy-to-clean delay (s) | med `609` / p95 `1200` |

## Operational Metrics (R12)

- **TTD (median records at detection):** `1618`
- **TTDiag (median records to exact family+θ):** `1618`
- **TTR (median records to heal/quarantine):** `1618`
- **Escalation rate:** 1961/2286 (85.8%, [84.3, 87.2]%)
- **Remediation precision:** 83436/83547 (99.9%, [99.8, 99.9]%)

## Fair Baselines Comparison (Same Warm-Up Data)

| Method | Detection | Gen Accept | Family+θ | R6 Prec | Leaked | False-hold |
| --- | --- | --- | --- | --- | --- | --- |
| **DriftDoctor** | 48/49 (98.0%, [89.3, 99.6]%) | 11/15 (73.3%, [48.0, 89.1]%) | 48/49 (98.0%, [89.3, 99.6]%) | 48/52 (92.3%, [81.8, 97.0]%) | 1288/99242 (1.3%, [1.2, 1.4]%) | 727361/1235108 (58.9%, [58.8, 59.0]%) |
| `static_range` | 27/49 (55.1%, [41.3, 68.1]%) | 14/15 (93.3%, [70.2, 98.8]%) | n/a (unsupported) | n/a (unsupported) | 47899/99242 (48.3%, [48.0, 48.6]%) | 50939/871008 (5.8%, [5.8, 5.9]%) |
| `ks_only` | 49/49 (100.0%, [92.7, 100.0]%) | 0/15 (0.0%, [0.0, 20.4]%) | n/a (unsupported) | n/a (unsupported) | 968/99242 (1.0%, [0.9, 1.0]%) | 812176/871008 (93.2%, [93.2, 93.3]%) |
| `isolation_forest` | 47/49 (95.9%, [86.3, 98.9]%) | 11/15 (73.3%, [48.0, 89.1]%) | n/a (unsupported) | n/a (unsupported) | 10328/99242 (10.4%, [10.2, 10.6]%) | 358098/871008 (41.1%, [41.0, 41.2]%) |
| `avh_fpr_bounded` | 33/49 (67.3%, [53.4, 78.8]%) | 9/15 (60.0%, [35.7, 80.2]%) | n/a (unsupported) | n/a (unsupported) | 46169/99242 (46.5%, [46.2, 46.8]%) | 484577/871008 (55.6%, [55.5, 55.7]%) |

## Honest Failure Analysis

| Scenario | Dataset | Family | Failure Reason | Leaked |
| --- | --- | --- | --- | ---: |
| `fin_lab_gen_ramp_hum` | `intel_lab` | `gradual_ramp` | false_alarm(linear_scale) | 0/0 |
| `fin_lab_gen_seasonal_temp` | `intel_lab` | `seasonal_cycle` | false_alarm(linear_scale) | 0/0 |
| `fin_ord_total_e2_v42` | `orders` | `scale_pow10` | missed_detection | 1118/1118 |
| `fin_tlc_gen_ramp_20` | `nyc_tlc` | `gradual_ramp` | false_alarm(linear_scale) | 0/0 |
| `fin_tlc_gen_ramp_32` | `nyc_tlc` | `gradual_ramp` | false_alarm(linear_scale) | 0/0 |
