# DriftDoctor Known Limitations (Engine Final — `2b2991c`)

This document summarizes the verified, unpatched limitations of DriftDoctor's final engine (`v1.1 post-hoc`, commit `2b2991c88c5d2ecf03fc0617ad7eb6920fe30e76`), evaluated once on the frozen fresh set [eval_posthoc](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase51_posthoc.md) (`70` scenarios, `e026335`) and compared with the preregistered [c51bad2](file:///c:/Users/aadya/Projects/DriftDoctor/results/README.md) results and Phase 5.1 burned-set re-checks.

---

## 1. Gradual & Seasonal Genuine Changes Misread as `linear_scale` (and `sign_flip`)

**Observed evidence (`eval_posthoc`, fresh held-out):**
- **Genuine-change acceptance:** **`10/20` (`50.0%`, 95% CI `29.9–70.1%`)** — FPR `10/20` (`50.0%`).
- **5 of 10** genuine false alarms were `gradual_ramp` scenarios diagnosed as `linear_scale`:
  - `ph_adv_ord_gen_ramp_160_all`, `ph_ord_gen_ramp_price_25` (`orders`)
  - `ph_adv_tlc_gen_ramp_062_all`, `ph_tlc_gen_ramp_fare_22` (`nyc_tlc`)
  - `ph_lab_gen_ramp_temp` (`intel_lab`)
- **3 of 10** genuine false alarms were unseen 2023 weather shifts diagnosed as `sign_flip`:
  - `ph_adv_wx_gen_season_18_32`, `ph_wx_gen_season_temp`, `ph_wx_gen_warming_ramp` (`open_meteo`)
- The remaining **2 of 10** were `ph_wx_gen_calm_wind` (`sentinel_injection`) and `ph_lab_gen_diurnal_light` (`scale_pow10`).
- Conversely, **all 5 corruption failures** on `eval_posthoc` were `linear_scale` (`4` missed detections accounting for `13,121/17,659 = 74.3%` of total leakage, plus `1` misclassified as `scale_pow10` on `ph_adv_ord_total_fx_usd_inr_all`, which was still caught and repaired `4,379/4,379`).
- Note that all other **10/11 corruption families** scored **`38/38` (`100%`)** on detection, family, parameter **θ**, and verdict accuracy.

**Likely cause:**
- Window-local quantile regression cannot cleanly separate a sustained monotonic ramp (`×1.22` to `×1.60` over hours) from an affine unit/FX bug once the ramp reaches its plateau inside a sliding reference window. The sharpness gate (`0.65` un-snapped / `0.55` snapped) operates over too short a horizon relative to the ramp duration.
- `linear_scale` and genuine natural shifts occupy overlapping regions of marginal shift space; tightening `linear_scale` enough to reject ramps causes real minority-producer or moderate-ratio conversions (`wind_kmh_mph`, `wind_ms`, `linscale_fx`, `linscale_hum`) to fall below the detection gate.
- On 2023 weather, warm-up windows starting in milder weather leave sub-zero winter temperatures looking like negated values (`sign_flip`) relative to the warm-up sign distribution.

**Future work:**
- Model multi-window trend shape explicitly (piecewise-linear changepoint BIC vs smooth slope/spline test across ≥ 5–10 windows) before invoking `linear_scale`.
- Require cross-producer residual alignment or unit-metadata/physical-constraint checks (e.g., meteorological pressure/wind/temp coupling) instead of single-column marginal quantiles alone.
- Learn a seasonal/annual baseline prior (or Fourier harmonic profile) and track temperature sign-crossing history before permitting `sign_flip` on bipolar physical quantities.

---

## 2. Weaker Generalization on Unseen Domains (`open_meteo` 2023)

**Observed evidence (`eval_posthoc`, `open_meteo` 2023 unseen: `city-tokyo`, `city-sydney`, `city-chicago`):**

| Metric | `orders` (`n=21`) | `nyc_tlc` (`n=18`) | `intel_lab` (`n=16`) | **`open_meteo` 2023 (`n=15`)** |
| --- | ---: | ---: | ---: | ---: |
| Verdict accuracy | `17/21` (`81.0%`) | `16/18` (`88.9%`) | `13/16` (`81.2%`) | **`9/15` (`60.0%`)** |
| Genuine-change accept | `4/6` (`66.7%`) | `3/5` (`60.0%`) | `2/4` (`50.0%`) | **`1/5` (`20.0%`)** |
| False-hold (overall) | `1.3%` | `0.8%` | `1.8%` | **`18.4%`** (`61,048/332,378`) |
| Leaked (overall) | `6.5%` | `4.5%` | `3.7%` | **`21.1%`** (`13,031/61,822`) |
| Remediation precision | `16,418/16,418` (`100.0%`) | `14,750/14,940` (`98.7%`) | `31,080/31,093` (`100.0%`) | **`2,083/2,843` (`73.3%`)** |
| Escalation rate | `64.3%` | `62.1%` | `40.6%` | **`95.5%`** (`1,249/1,308`) |
| Operator throughput | `7,125 ev/s` | `4,423 ev/s` | `1,739 ev/s` | **`1,031 ev/s`** |

- The 3 unseen 2023 cities alone generate **`78.1%` of all false holds** (`61,048/78,170`) and **`73.8%` of all leaked records** (`13,031/17,659`).
- Nearly every 2023 weather scenario incurred a **`40`-record** (one hourly window) mis-repair, pulling weather remediation precision down to `73.3%` (compared to `98.7–100.0%` on the other 3 datasets).
- `ph_wx_gen_calm_wind` triggered `sentinel_injection` just as `wx_gen_calm_wind_zero` did in `c51bad2` `eval_weather`.

**Likely cause:**
- Domain rules, semantic types, and thresholds were developed primarily on `orders` and `nyc_tlc` (business/tabular events with stationary distributions and mostly positive values), then checked against `intel_lab` and 2024 `open_meteo`.
- Unseen climate regimes (winter negatives, calm-wind zero runs, strong multi-month seasonality, 40-row low-traffic time-closed windows) violate the implicit stationarity of a short `warmup_windows=2` baseline (`~80` hours ≈ 3.3 days for an entire year of weather).

**Future work:**
- Adaptive warm-up length scaled to domain periodicity (days vs weeks/seasons) plus automatic regime-change detection that separates recurring calm/zero weather spells from injected `0` sentinels.
- Per-domain or domain-agnostic feature normalization rather than fixed window sizes (`40` records on hourly streams yields noisy quantile fits).
- Require stronger shadow-check / persistence confirmation (≥ 2 consecutive windows) before firing auto-heal on new, low-sample domains so a single anomalous 40-row window cannot mis-repair healthy data.

---

## 3. Confidence Calibration Does Not Transfer Across Datasets

**Observed evidence:**
- In [phase51_calibration_analysis.md](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase51_calibration_analysis.md) (burned sets, fitted on `dev/` `n=64`, `acc=0.453`), 5-bin isotonic calibration looked strong across the combined burned sets (`ECE: 0.186 → 0.084`).
- On the **fresh `eval_posthoc` set (`n=70`)**, overall calibration **did not improve**:
  - **10-bin ECE:** `0.234 → 0.241` (`Brier: 0.232 → 0.243`)
  - **5-bin ECE:** `0.179 → 0.231`
- Per-dataset transfer was inconsistent:
  - `orders` (`n=21`): ECE10 `0.317 → 0.330`, ECE5 `0.274 → 0.330` (worse)
  - `nyc_tlc` (`n=18`): ECE10 `0.343 → 0.321`, ECE5 `0.290 → 0.281` (slightly better)
  - `intel_lab` (`n=16`): ECE10 `0.207 → 0.120`, ECE5 `0.207 → 0.120` (improved)
  - `open_meteo` 2023 (`n=15`): ECE10 `0.332 → 0.150`, ECE5 `0.187 → 0.150` (improved)
- Same pattern appeared in preregistered `c51bad2`: `eval_final` `0.226 → 0.218`, `eval_final_ext` `0.426 → 0.448`, `eval_weather` `0.105 → 0.221`.

**Likely cause:**
- Severe **base-rate and accuracy shift** between the calibration training set (`dev/`, `orders` + `nyc_tlc` only, `n=64`, `acc=0.453`) and target evaluation streams (`intel_lab` `acc=0.229`, `open_meteo` `acc=0.200` on burned sets).
- Fitting a non-parametric isotonic map on only `64` scenarios produces sharp step plateaus (e.g., mapping raw confidences into `0.444` and `1.000` — visible in `bins_cal` of [phase51_posthoc.json](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase51_posthoc.json)), which hurt Brier score when deployed on out-of-distribution scores.

**Future work:**
- Calibrate at the **incident / window level** (thousands of labeled examples via simulation + human-reviewed incidents) rather than `64` scenario-level rows.
- Use **temperature scaling or Beta/Platt calibration** regularized toward the identity, updated online via operator feedback (approve/reject labels from the Phase 6 review UI) with prior-shift correction.
- Expose raw **and** calibrated confidence side-by-side in the UI and avoid gating irreversible actions purely on cross-domain isotonic probability.

---

## 4. Burned-Set vs Fresh-Set Generalization Gap

After `c51bad2` was reported, Phase 5.1 fixes were allowed to inspect the already-reported burned sets (`eval_v2`, `eval_final`, `eval_final_extended`, `eval_weather`) before freezing `2b2991c` and running once on the untouched `eval_posthoc`. The gap between burned-set re-checks and fresh `eval_posthoc` quantifies real post-hoc optimism:

| Metric | Burned `eval_final` (64, All-11 @ `2b2991c`) | Burned `eval_final_ext` (30, All-11 @ `2b2991c`) | Burned `eval_weather` (10, All-11 @ `2b2991c`) | **Fresh `eval_posthoc` (70, All-11 @ `2b2991c`)** |
| --- | ---: | ---: | ---: | ---: |
| Detection recall | `49/49` (`100.0%`) | `17/20` (`85.0%`) | `6/7` (`85.7%`) | **`46/50` (`92.0%`)** |
| Family + θ accuracy | `49/49` (`100.0%`) | `17/20` (`85.0%`) | `6/7` (`85.7%`) | **`45/50` (`90.0%`)** |
| Verdict accuracy | `62/64` (`96.9%`) | `27/30` (`90.0%`) | `6/10` (`60.0%`) | **`55/70` (`78.6%`)** |
| Genuine-change accept | `13/15` (`86.7%`) | `10/10` (`100.0%`) | `0/3` (`0.0%`) | **`10/20` (`50.0%`)** |
| R6 precision | `49/51` (`96.1%`) | `17/17` (`100.0%`) | `6/9` (`66.7%`) | **`46/56` (`82.1%`)** |
| False-hold (overall) | `0.39%` | `0.92%` | `2.00%` | **`5.6%`** (`1.8%` Intel Lab, `18.4%` weather) |
| Leaked (overall) | `0.72%` | `22.83%` | `19.85%` | **`11.0%`** (`2.3%` headerless) |

*(Combined burned all-11 false-hold was `13,514/1,919,142 = 0.70%` vs `78,170/1,401,532 = 5.6%` on fresh `eval_posthoc`.)*

**Likely cause:**
- Even when rules avoid hard-coded dataset constants, choosing threshold values (`linear_scale_min_rel_shift`, `linear_scale_min_sharpness`, `truncation` `0.96` unanimity, spread-relative temperature factor) against burned failure cases implicitly adapts to the exact ramp magnitudes, seed distributions, and 2024 weather cities in those sets.
- `eval_posthoc` was intentionally harder: `20` genuine natural changes (vs `15`/`10`/`3`), `6` adversarial scenarios specifically probing both sides of `linear_scale` (`2/3` non-standard FX bugs caught, `0/3` near-constant genuine ramps/seasonality accepted), and `3` completely unseen cities from a different year (2023).

**Future work:**
- Keep all future benchmark evaluations strictly **single-shot on frozen unseen datasets** (mirroring the `e026335` → `2b2991c` protocol) and report burned vs fresh side-by-side in any paper or release notes.
- Separate hyperparameter tuning into automated nested cross-validation across datasets (leave-one-domain-out: train thresholds on 3 datasets, evaluate on the 4th) so cross-domain brittleness is surfaced during development rather than only at final freeze.
- Expand the benchmark with real-world incident traces (not solely synthetic injections on real streams) and multi-year multi-site seasonality.

---

## 5. Additional Operational Note (Preregistered vs Final Engine)

- **Escalation rate remains high (`82.6%` on `eval_posthoc`, `85.8%–99.8%` on `c51bad2` all-11):** Most non-trivial incidents still route to operator review/quarantine rather than auto-healing. This is conservative by design for safety (protecting remediation precision at `98.5%` on `eval_posthoc`), which makes the **Phase 6 operator review/approve/rollback workflow** essential for day-to-day usability.
- **Historical note:** For `c51bad2`, repository history contains a single combined commit after the frozen test-set commit (`b42a5df`) due to a stale-copy commit mix-up; see [PREREGISTRATION.md](file:///c:/Users/aadya/Projects/DriftDoctor/results/PREREGISTRATION.md#L58-L70) for the `FREEZE_MANIFEST` SHA-256 verification evidence.
