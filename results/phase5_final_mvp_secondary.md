# Phase 5 Frozen Evaluation: eval_final (MVP 6 families secondary)

- **Git commit hash (code freeze):** `c51bad2e480cafbfacff0498b4a13a4c86634cce`
- **Evaluated UTC:** `2026-12-24T12:16:32.183181+00:00`
- **Hardware:** `Intel(R) Core(TM) Ultra 5 125H (18 logical cores), 15.4 GB RAM, Windows-10-10.0.26300-SP0`
- **Freeze manifest verified:** `True` (64 scenarios)

## Primary Metrics (k/n + 95% Wilson CI)

| Metric | Value |
| --- | --- |
| Detection recall | 48/49 (98.0%, [89.3, 99.6]%) |
| Genuine-change FPR | 0/15 (0.0%, [0.0, 20.4]%) |
| Family accuracy | 48/49 (98.0%, [89.3, 99.6]%) |
| Family + θ accuracy | 48/49 (98.0%, [89.3, 99.6]%) |
| Verdict accuracy | 63/64 (98.4%, [91.7, 99.7]%) |
| Genuine-change acceptance | 15/15 (100.0%, [79.6, 100.0]%) |
| R6 bug-vs-genuine precision | 48/48 (100.0%, [92.6, 100.0]%) |
| Leaked-to-clean (overall) | 1829/99242 (1.8%, [1.8, 1.9]%) |
| Leaked-to-clean (headerless) | 0/27328 (0.0%, [0.0, 0.0]%) |
| False-hold rate (overall) | 739/1235108 (0.1%, [0.1, 0.1]%) |
| False-hold rate (genuine) | 120/304300 (0.0%, [0.0, 0.0]%) |
| False-hold rate (Intel Lab) | 611/834257 (0.1%, [0.1, 0.1]%) |
| Calibration ECE (raw→iso) | `0.275`→`0.238` |
| Brier score (raw→iso) | `0.206`→`0.205` |
| Operator throughput | `5,792` events/s (230.4s total) |
| Healthy-to-clean delay (recs) | med `1183` / p95 `1380` |
| Healthy-to-clean delay (s) | med `1200` / p95 `1200` |

## Operational Metrics (R12)

- **TTD (median records at detection):** `1618`
- **TTDiag (median records to exact family+θ):** `1618`
- **TTR (median records to heal/quarantine):** `1618`
- **Escalation rate:** 88/414 (21.3%, [17.6, 25.5]%)
- **Remediation precision:** 93003/93117 (99.9%, [99.9, 99.9]%)

## Honest Failure Analysis

| Scenario | Dataset | Family | Failure Reason | Leaked |
| --- | --- | --- | --- | ---: |
| `fin_ord_total_e2_v42` | `orders` | `scale_pow10` | missed_detection | 1118/1118 |
