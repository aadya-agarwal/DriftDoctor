# DriftDoctor Phase 5 Results Summary

- **Frozen code commit hash:** `c51bad2e480cafbfacff0498b4a13a4c86634cce`
- **Rule:** Zero code changes after the one-shot frozen run; any subsequent fix is recorded separately as **`post-hoc`**.
- **LLM baseline:** Deferred (optional; no API key configured in `.env`).

## Frozen One-Shot Evaluation Summary

| Suite | Config | Detection | Family+θ | Verdict | Gen Accept | R6 Prec | Leaked | FH |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `eval_final` (64) | All 11 (**primary**) | 48/49 (98.0%, [89.3, 99.6]%) | 48/49 (98.0%, [89.3, 99.6]%) | 59/64 (92.2%, [83.0, 96.6]%) | 11/15 (73.3%, [48.0, 89.1]%) | 48/52 (92.3%, [81.8, 97.0]%) | 1288/99242 (1.3%, [1.2, 1.4]%) | 727361/1235108 (58.9%, [58.8, 59.0]%) |
| `eval_final` (64) | MVP 6 (secondary) | 48/49 (98.0%, [89.3, 99.6]%) | 48/49 (98.0%, [89.3, 99.6]%) | 63/64 (98.4%, [91.7, 99.7]%) | 15/15 (100.0%, [79.6, 100.0]%) | 48/48 (100.0%, [92.6, 100.0]%) | 1829/99242 (1.8%, [1.8, 1.9]%) | 739/1235108 (0.1%, [0.1, 0.1]%) |
| `eval_final_extended` (30) | All 11 (**primary**) | 17/20 (85.0%, [64.0, 94.8]%) | 15/20 (75.0%, [53.1, 88.8]%) | 25/30 (83.3%, [66.4, 92.7]%) | 10/10 (100.0%, [72.2, 100.0]%) | 17/17 (100.0%, [81.6, 100.0]%) | 7750/28965 (26.8%, [26.2, 27.3]%) | 218941/463910 (47.2%, [47.1, 47.3]%) |
| `eval_weather` (10) | All 11 (**primary**) | 6/7 (85.7%, [48.7, 97.4]%) | 6/7 (85.7%, [48.7, 97.4]%) | 6/10 (60.0%, [31.3, 83.2]%) | 0/3 (0.0%, [0.0, 56.1]%) | 6/9 (66.7%, [35.4, 87.9]%) | 311/43396 (0.7%, [0.6, 0.8]%) | 194865/220124 (88.5%, [88.4, 88.7]%) |

## Artifacts & Reports
- [PREREGISTRATION.md](./PREREGISTRATION.md)
- [phase5_final_all_families.md](./phase5_final_all_families.md)
- [phase5_final_mvp_secondary.md](./phase5_final_mvp_secondary.md)
- [phase5_final_extended.md](./phase5_final_extended.md)
- [phase5_weather.md](./phase5_weather.md)
- [phase5_ablations_dev.md](./phase5_ablations_dev.md)
- [phase5_window_sweep_dev.md](./phase5_window_sweep_dev.md)
- [phase5_concurrent_dev.md](./phase5_concurrent_dev.md)
- [baseline_tuning_dev.json](./baseline_tuning_dev.json)

## Figures (`results/figures/`)
- `reliability_diagram.svg` — Raw vs isotonic-calibrated confidence
- `baselines_comparison.svg` — DriftDoctor vs 4 tuned baselines
- `ablation_deltas.svg` — Dev ablation impact
- `window_sweep.svg` — R9 window-size tradeoff
- `operational_r12.svg` — R12 TTD / TTDiag / TTR
