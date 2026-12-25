# Phase 5.1 — `v1.1 post-hoc` Evaluation on Frozen `eval_posthoc` (70 Scenarios)

> **Reporting label:** **`v1.1 post-hoc`**. This report is presented **next to** — never replacing — the preregistered Phase 5 results frozen at commit `c51bad2e480cafbfacff0498b4a13a4c86634cce` ([phase5_final_all_families.md](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase5_final_all_families.md), [phase5_final_extended.md](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase5_final_extended.md), [phase5_weather.md](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase5_weather.md)).

## Provenance & Freeze Verification

- **Phase 5.1 code freeze commit (`v1.1 post-hoc`):** `2b2991c88c5d2ecf03fc0617ad7eb6920fe30e76`
- **`eval_posthoc` dataset freeze commit:** `e026335` (directly preceding `2b2991c` in history; frozen prior to Phase 5.1 code changes)
- **Evaluated (UTC):** `2026-12-25T16:14:36.869647+00:00`
- **Hardware:** `Intel(R) Core(TM) Ultra 5 125H (18 logical cores), 15.4 GB RAM, Windows-10-10.0.26300-SP0`
- **Config:** All 11 families enabled (`include_extended_families: true`), one-shot run, no code changes after the run.
- **`FREEZE_MANIFEST.json` verification:** `present=true`, `verified=true` (`70/70` scenario YAMLs matched, frozen `2026-12-24T14:34:09.736083+00:00`).
- **Unseen 2023 Open-Meteo archive:** `data/open_meteo/weather_multicity_2023-01-01_2023-12-31.parquet` (`184,938` bytes, `city-tokyo`, `city-sydney`, `city-chicago`, year `2023`), SHA-256 `edc6b985a6d26299d994f7b4b8194b8cfb607ea990ad87def9fdbbf0b145cf16` (matched).
- **Composition:** `70` scenarios (`50` corruptions, `20` genuine natural changes, `7` headerless, `6` adversarial) across `orders` (`21`), `nyc_tlc` (`18`), `intel_lab` (`16`), and unseen 2023 `open_meteo` (`15`).
- **Raw JSON:** [phase51_posthoc.json](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase51_posthoc.json)

---

## Side-by-Side: Preregistered `c51bad2` vs `v1.1 post-hoc` (`2b2991c`)

All proportions show raw counts (`k/n`), percentages, and 95% Wilson confidence intervals.

| Metric | `c51bad2` `eval_final` (64, All-11) | `c51bad2` `eval_final_ext` (30, All-11) | `c51bad2` `eval_weather` (10, All-11) | **`v1.1 post-hoc` `eval_posthoc` (70, All-11)** |
| --- | --- | --- | --- | --- |
| **Detection recall** | `48/49` (`98.0%`, `89.3–99.6%`) | `17/20` (`85.0%`, `64.0–94.8%`) | `6/7` (`85.7%`, `48.7–97.4%`) | **`46/50` (`92.0%`, `81.2–96.8%`)** |
| **FPR on genuine** | `4/15` (`26.7%`, `10.9–52.0%`) | `0/10` (`0.0%`, `0.0–27.8%`) | `3/3` (`100.0%`, `43.9–100.0%`) | **`10/20` (`50.0%`, `29.9–70.1%`)** |
| **Family accuracy** | `48/49` (`98.0%`, `89.3–99.6%`) | `15/20` (`75.0%`, `53.1–88.8%`) | `6/7` (`85.7%`, `48.7–97.4%`) | **`45/50` (`90.0%`, `78.6–95.7%`)** |
| **Param (θ) accuracy** | `48/49` (`98.0%`, `89.3–99.6%`) | `15/20` (`75.0%`, `53.1–88.8%`) | `6/7` (`85.7%`, `48.7–97.4%`) | **`45/50` (`90.0%`, `78.6–95.7%`)** |
| **Verdict accuracy** | `59/64` (`92.2%`, `83.0–96.6%`) | `25/30` (`83.3%`, `66.4–92.7%`) | `6/10` (`60.0%`, `31.3–83.2%`) | **`55/70` (`78.6%`, `67.6–86.6%`)** |
| **Genuine-change accept** | `11/15` (`73.3%`, `48.0–89.1%`) | `10/10` (`100.0%`, `72.2–100.0%`) | `0/3` (`0.0%`, `0.0–56.1%`) | **`10/20` (`50.0%`, `29.9–70.1%`)** |
| **R6 precision** | `48/52` (`92.3%`, `81.8–97.0%`) | `17/17` (`100.0%`, `81.6–100.0%`) | `6/9` (`66.7%`, `35.4–87.9%`) | **`46/56` (`82.1%`, `70.2–90.0%`)** |
| **Leaked to clean (overall)** | `1,288/99,242` (`1.3%`, `1.2–1.4%`) | `7,750/28,965` (`26.8%`, `26.2–27.3%`) | `311/43,396` (`0.7%`, `0.6–0.8%`) | **`17,659/159,868` (`11.0%`, `10.9–11.2%`)** |
| **Leaked to clean (headerless)** | `0/27,328` (`0.0%`, `0.0–0.0%`) | `4,811/7,622` (`63.1%`, `62.0–64.2%`) | `287/5,192` (`5.5%`, `4.9–6.2%`) | **`889/38,830` (`2.3%`, `2.1–2.4%`)** |
| **False-hold (overall)** | `727,361/1,235,108` (`58.9%`, `58.8–59.0%`) | `218,941/463,910` (`47.2%`, `47.1–47.3%`) | `194,865/220,124` (`88.5%`, `88.4–88.7%`) | **`78,170/1,401,532` (`5.6%`, `5.5–5.6%`)** |
| **False-hold (genuine)** | `174,697/304,300` (`57.4%`, `57.2–57.6%`) | `40/100,000` (`0.0%`, `0.0–0.1%`) | `76,041/79,056` (`96.2%`, `96.1–96.3%`) | **`33,529/435,700` (`7.7%`, `7.6–7.8%`)** |
| **False-hold (Intel Lab)** | `726,792/834,257` (`87.1%`, `87.0–87.2%`) | `218,781/241,655` (`90.5%`, `90.4–90.7%`) | n/a | **`13,450/736,600` (`1.8%`, `1.8–1.9%`)** |
| **Remediation precision** | `83,436/83,547` (`99.9%`, `99.8–99.9%`) | `4,982/4,982` (`100.0%`, `99.9–100.0%`) | `144/144` (`100.0%`, `97.4–100.0%`) | **`64,331/65,294` (`98.5%`, `98.4–98.6%`)** |
| **Escalation rate** | `1,961/2,286` (`85.8%`, `84.3–87.2%`) | `1,158/1,160` (`99.8%`, `99.4–100.0%`) | `2,040/2,076` (`98.3%`, `97.6–98.7%`) | **`1,552/1,879` (`82.6%`, `80.8–84.2%`)** |
| **ECE (10-bin, raw → cal)** | `0.226 → 0.218` | `0.426 → 0.448` | `0.105 → 0.221` | **`0.234 → 0.241`** |
| **Brier (10-bin, raw → cal)** | `0.187 → 0.194` | `0.360 → 0.377` | `0.207 → 0.259` | **`0.232 → 0.243`** |
| **ECE (5-bin, raw → cal)** | n/a | n/a | n/a | **`0.179 → 0.231`** |
| **Operator throughput** | `2,576 ev/s` (`518.1s`) | `3,399 ev/s` (`145.0s`) | `1,330 ev/s` (`198.2s`) | **`1,736 ev/s` (`899.4s`)** |
| **Clean delay (med / p95 recs)** | `302 / 1,325` | `298 / 1,294` | `40 / 120` | **`500 / 1,372`** |
| **Clean delay (med / p95 s)** | `609 / 1,200` | `609 / 1,200` | `1,200 / 1,200` | **`1,200 / 1,200`** |
| **R12 TTD / TTDiag / TTR (med recs)** | `1,618 / 1,618 / 1,618` | `1,243 / 1,343 / 1,243` | `280 / 280 / 280` | **`1,482 / 1,553 / 1,482`** |

> Note: Preregistered `c51bad2` secondary MVP-6 result on `eval_final` (64 scenarios, extended families disabled) remains unchanged for reference: `48/49` det/fam/θ, `63/64` verdict, `15/15` genuine accept, `48/48` R6 precision, `739/1,235,108 (0.1%)` false-hold ([phase5_final_mvp_secondary.md](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase5_final_mvp_secondary.md)).

---

## Per-Dataset Breakdown (`v1.1 post-hoc`, `eval_posthoc`)

`open_meteo` uses the **genuinely unseen 2023 archive** (`city-tokyo`, `city-sydney`, `city-chicago`), reported separately below.

| Metric | `orders` (`n=21`) | `nyc_tlc` (`n=18`) | `intel_lab` (`n=16`) | **`open_meteo` 2023 unseen (`n=15`)** |
| --- | --- | --- | --- | --- |
| **Detection recall** | `14/15` (`93.3%`, `70.2–98.8%`) | `13/13` (`100.0%`, `77.2–100.0%`) | `11/12` (`91.7%`, `64.6–98.5%`) | `8/10` (`80.0%`, `49.0–94.3%`) |
| **FPR on genuine** | `2/6` (`33.3%`, `9.7–70.0%`) | `2/5` (`40.0%`, `11.8–76.9%`) | `2/4` (`50.0%`, `15.0–85.0%`) | `4/5` (`80.0%`, `37.6–96.4%`) |
| **Family accuracy** | `13/15` (`86.7%`, `62.1–96.3%`) | `13/13` (`100.0%`, `77.2–100.0%`) | `11/12` (`91.7%`, `64.6–98.5%`) | `8/10` (`80.0%`, `49.0–94.3%`) |
| **Param (θ) accuracy** | `13/15` (`86.7%`, `62.1–96.3%`) | `13/13` (`100.0%`, `77.2–100.0%`) | `11/12` (`91.7%`, `64.6–98.5%`) | `8/10` (`80.0%`, `49.0–94.3%`) |
| **Verdict accuracy** | `17/21` (`81.0%`, `60.0–92.3%`) | `16/18` (`88.9%`, `67.2–96.9%`) | `13/16` (`81.2%`, `57.0–93.4%`) | `9/15` (`60.0%`, `35.7–80.2%`) |
| **Genuine-change accept** | `4/6` (`66.7%`, `30.0–90.3%`) | `3/5` (`60.0%`, `23.1–88.2%`) | `2/4` (`50.0%`, `15.0–85.0%`) | `1/5` (`20.0%`, `3.6–62.4%`) |
| **R6 precision** | `14/16` (`87.5%`, `64.0–96.5%`) | `13/15` (`86.7%`, `62.1–96.3%`) | `11/13` (`84.6%`, `57.8–95.7%`) | `8/12` (`66.7%`, `39.1–86.2%`) |
| **Leaked (overall)** | `1,780/27,571` (`6.5%`, `6.2–6.8%`) | `1,356/29,875` (`4.5%`, `4.3–4.8%`) | `1,492/40,600` (`3.7%`, `3.5–3.9%`) | `13,031/61,822` (`21.1%`, `20.8–21.4%`) |
| **Leaked (headerless)** | `549/4,073` (`13.5%`, `12.5–14.6%`) | `0/1,574` (`0.0%`, `0.0–0.2%`) | `1/28,066` (`0.0%`, `0.0–0.0%`) | `339/5,117` (`6.6%`, `6.0–7.3%`) |
| **False-hold (overall)** | `2,436/182,429` (`1.3%`, `1.3–1.4%`) | `1,236/150,125` (`0.8%`, `0.8–0.9%`) | `13,450/736,600` (`1.8%`, `1.8–1.9%`) | `61,048/332,378` (`18.4%`, `18.2–18.5%`) |
| **False-hold (genuine)** | `2,063/60,000` (`3.4%`, `3.3–3.6%`) | `684/50,000` (`1.4%`, `1.3–1.5%`) | `2,184/194,300` (`1.1%`, `1.1–1.2%`) | `28,598/131,400` (`21.8%`, `21.5–22.0%`) |
| **Remediation precision** | `16,418/16,418` (`100.0%`, `100.0–100.0%`) | `14,750/14,940` (`98.7%`, `98.5–99.0%`) | `31,080/31,093` (`100.0%`, `99.9–100.0%`) | `2,083/2,843` (`73.3%`, `71.6–74.9%`) |
| **Escalation rate** | `99/154` (`64.3%`, `56.5–71.4%`) | `100/161` (`62.1%`, `54.4–69.2%`) | `104/256` (`40.6%`, `34.8–46.7%`) | `1,249/1,308` (`95.5%`, `94.2–96.5%`) |
| **ECE10 / Brier (raw → cal)** | `0.317→0.330` / `0.274→0.304` | `0.343→0.321` / `0.233→0.249` | `0.207→0.120` / `0.181→0.165` | `0.332→0.150` / `0.227→0.231` |
| **ECE5 (raw → cal)** | `0.274 → 0.330` | `0.290 → 0.281` | `0.207 → 0.120` | `0.187 → 0.150` |
| **Operator throughput** | `7,125 ev/s` (`29.5s`) | `4,423 ev/s` (`40.7s`) | `1,739 ev/s` (`446.8s`) | `1,031 ev/s` (`382.4s`) |
| **Clean delay (med/p95 recs, s)** | `304/319`, `607/625s` | `52/638`, `670/1,200s` | `1,249/1,391`, `1,200/1,200s` | `120/120`, `1,200/1,200s` |
| **R12 TTD / TTDiag / TTR** | `1,653.5 / 1,683 / 1,653.5` | `1,876 / 1,876 / 1,876` | `200 / 200 / 200` | `2,680 / 2,680 / 2,680` |

---

## Adversarial Scenarios (6 Individual Results)

Three all-producer sharp-step non-standard `linear_scale` FX/custom bugs and three genuine natural changes near known conversion constants.

| Scenario | Dataset | Kind | True Family | Det | Fam/θ | Verdict | Leaked | False Holds | Repaired (OK/Total) | Escalated | Raw → Cal Conf | Failure Reason |
| --- | --- | --- | --- | :---: | :---: | :---: | --- | --- | --- | --- | --- | --- |
| `ph_adv_ord_price_fx_inr_usd_all` | `orders` | corruption | `linear_scale` | Yes | **Yes** | **Pass** | `0/4,600` (`0.0%`) | `0/5,400` (`0.0%`) | `3,223/3,223` | `13/15` | `0.760 → 0.444` | — |
| `ph_adv_ord_total_fx_usd_inr_all` | `orders` | corruption | `linear_scale` | Yes | No | **Fail** | `0/4,500` (`0.0%`) | `23/5,500` (`0.4%`) | `4,379/4,379` | `1/4` | `0.940 → 1.000` | `wrong_family(pred=scale_pow10)` |
| `ph_adv_tlc_fare_custom_all` | `nyc_tlc` | corruption | `linear_scale` | Yes | **Yes** | **Pass** | `894/4,550` (`19.6%`) | `0/5,450` (`0.0%`) | `0/0` | `20/20` | `0.554 → 0.444` | — |
| `ph_adv_ord_gen_ramp_160_all` | `orders` | genuine | `gradual_ramp` | Yes | n/a | **Fail** | `0/0` | `1,900/10,000` (`19.0%`) | `0/0` | `10/10` | `0.457 → 0.326` | `false_alarm(linear_scale)` |
| `ph_adv_tlc_gen_ramp_062_all` | `nyc_tlc` | genuine | `gradual_ramp` | Yes | n/a | **Fail** | `0/0` | `564/10,000` (`5.6%`) | `0/0` | `3/3` | `0.278 → 0.286` | `false_alarm(linear_scale)` |
| `ph_adv_wx_gen_season_18_32` | `open_meteo` | genuine | `seasonal_cycle` | Yes | n/a | **Fail** | `0/0` | `6,558/26,280` (`25.0%`) | `0/240` | `47/53` | `0.694 → 0.444` | `false_alarm(sign_flip)` |

Summary: **2/3** adversarial non-standard `linear_scale` bugs diagnosed correctly (`0` leaked on 2/3, 1 misclassified as `scale_pow10` though still caught and repaired `4,379/4,379`), and **0/3** adversarial genuine changes near known constants accepted.

---

## Full Failure Table (15 / 70 Scenarios)

| # | Scenario ID | Dataset | Kind | True Family | Headerless | Reason | Leaked | False Holds | Repaired (OK/Total) | Raw → Cal Conf |
| ---: | --- | --- | --- | --- | :---: | --- | --- | --- | --- | --- |
| 1 | `ph_adv_ord_gen_ramp_160_all` | `orders` | genuine | `gradual_ramp` | No | `false_alarm(linear_scale)` | `0/0` | `1,900/10,000` | `0/0` | `0.457 → 0.326` |
| 2 | `ph_adv_ord_total_fx_usd_inr_all` | `orders` | corruption | `linear_scale` | No | `wrong_family(pred=scale_pow10)` | `0/4,500` | `23/5,500` | `4,379/4,379` | `0.940 → 1.000` |
| 3 | `ph_adv_tlc_gen_ramp_062_all` | `nyc_tlc` | genuine | `gradual_ramp` | No | `false_alarm(linear_scale)` | `0/0` | `564/10,000` | `0/0` | `0.278 → 0.286` |
| 4 | `ph_adv_wx_gen_season_18_32` | `open_meteo` | genuine | `seasonal_cycle` | No | `false_alarm(sign_flip)` | `0/0` | `6,558/26,280` | `0/240` | `0.694 → 0.444` |
| 5 | `ph_lab_gen_diurnal_light` | `intel_lab` | genuine | `seasonal_cycle` | No | `false_alarm(scale_pow10)` | `0/0` | `171/48,575` | `0/0` | `0.751 → 0.444` |
| 6 | `ph_lab_gen_ramp_temp` | `intel_lab` | genuine | `gradual_ramp` | No | `false_alarm(linear_scale)` | `0/0` | `1,802/48,575` | `0/0` | `0.671 → 0.444` |
| 7 | `ph_lab_linscale_hum_m26` | `intel_lab` | corruption | `linear_scale` | No | `missed_detection` | `895/895` | `171/47,680` | `0/0` | `0.100 → 0.100` |
| 8 | `ph_ord_gen_ramp_price_25` | `orders` | genuine | `gradual_ramp` | No | `false_alarm(linear_scale)` | `0/0` | `163/10,000` | `0/0` | `0.466 → 0.330` |
| 9 | `ph_ord_linscale_fx_web` | `orders` | corruption | `linear_scale` | No | `missed_detection` | `1,133/1,133` | `0/8,867` | `0/0` | `0.100 → 0.100` |
| 10 | `ph_tlc_gen_ramp_fare_22` | `nyc_tlc` | genuine | `gradual_ramp` | No | `false_alarm(linear_scale)` | `0/0` | `40/10,000` | `0/0` | `0.481 → 0.362` |
| 11 | `ph_wx_gen_calm_wind` | `open_meteo` | genuine | `genuine_zero_spike` | No | `false_alarm(sentinel_injection)` | `0/0` | `5,560/26,280` | `0/40` | `0.670 → 0.444` |
| 12 | `ph_wx_gen_season_temp` | `open_meteo` | genuine | `seasonal_cycle` | No | `false_alarm(sign_flip)` | `0/0` | `5,760/26,280` | `0/40` | `0.694 → 0.444` |
| 13 | `ph_wx_gen_warming_ramp` | `open_meteo` | genuine | `gradual_ramp` | No | `false_alarm(sign_flip)` | `0/0` | `5,440/26,280` | `0/40` | `0.694 → 0.444` |
| 14 | `ph_wx_wind_kmh_mph_tokyo` | `open_meteo` | corruption | `linear_scale` | No | `missed_detection` | `4,800/6,360` | `3,720/19,920` | `0/40` | `0.100 → 0.100` |
| 15 | `ph_wx_wind_ms_sydney` | `open_meteo` | corruption | `linear_scale` | No | `missed_detection` | `6,293/6,293` | `5,280/19,987` | `0/40` | `0.100 → 0.100` |

---

## Per-Family Breakdown (`eval_posthoc`)

| Family | Scenarios (`n`) | Detected | Family OK | Verdict OK | Leaked / Corrupted | False Holds / Healthy |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `affine_unit` | 5 | 5 | 5 | 5 | `315 / 31,602` | `17,097 / 166,683` |
| `category_remap` | 2 | 2 | 2 | 2 | `0 / 5,045` | `177 / 14,955` |
| `fraction_percent` | 3 | 3 | 3 | 3 | `586 / 4,457` | `171 / 64,118` |
| `lat_lon_swap` | 1 | 1 | 1 | 1 | `0 / 1,134` | `0 / 8,866` |
| `linear_scale` | 12 | 8 | 7 | 7 | `15,379 / 41,420` | `11,255 / 204,570` |
| `scale_pow10` | 12 | 12 | 12 | 12 | `432 / 38,304` | `4,316 / 229,981` |
| `sentinel_injection` | 4 | 4 | 4 | 4 | `804 / 10,249` | `3,968 / 84,606` |
| `sign_flip` | 4 | 4 | 4 | 4 | `42 / 10,125` | `1,939 / 84,730` |
| `timestamp_unit` | 1 | 1 | 1 | 1 | `0 / 3,680` | `0 / 6,320` |
| `timezone_offset` | 2 | 2 | 2 | 2 | `0 / 4,527` | `227 / 15,473` |
| `truncation_rounding` | 4 | 4 | 4 | 4 | `101 / 9,325` | `5,491 / 85,530` |
| `genuine_category_addition` | 1 | — | — | 1 | `0 / 0` | `0 / 10,000` |
| `genuine_refunds` | 1 | — | — | 1 | `0 / 0` | `0 / 10,000` |
| `genuine_zero_spike` | 2 | — | — | 1 | `0 / 0` | `5,600 / 36,280` |
| `gradual_ramp` | 8 | — | — | 2 | `0 / 0` | `10,120 / 173,430` |
| `holiday_spike` | 2 | — | — | 2 | `0 / 0` | `0 / 20,000` |
| `seasonal_cycle` | 6 | — | — | 3 | `0 / 0` | `17,809 / 185,990` |

**10 of 11 corruption families achieved `100%` detection, family, param, and verdict accuracy** (`38/38` scenarios). Every single corruption failure (`5/5`) was on `linear_scale`.

---

## Headerless Scenarios (7 Scenarios)

| Scenario ID | Dataset | True Family | Det | Verdict | Leaked / Corrupted | False Holds / Healthy |
| --- | --- | --- | :---: | :---: | --- | --- |
| `ph_lab_hdrless_temp_c2k` | `intel_lab` | `affine_unit` | Yes | Yes | `0 / 15,082` (`0.0%`) | `7,655 / 33,493` (`22.9%`) |
| `ph_lab_hdrless_volt_x1000` | `intel_lab` | `scale_pow10` | Yes | Yes | `1 / 12,984` (`0.0%`) | `1,880 / 35,591` (`5.3%`) |
| `ph_ord_disc_to_pct_hdrless` | `orders` | `fraction_percent` | Yes | Yes | `545 / 1,350` (`40.4%`) | `0 / 8,650` (`0.0%`) |
| `ph_ord_hdrless_price_x100` | `orders` | `scale_pow10` | Yes | Yes | `4 / 1,139` (`0.4%`) | `0 / 8,861` (`0.0%`) |
| `ph_ord_signflip_hdrless_35` | `orders` | `sign_flip` | Yes | Yes | `0 / 1,584` (`0.0%`) | `0 / 8,416` (`0.0%`) |
| `ph_tlc_hdrless_fare_x100` | `nyc_tlc` | `scale_pow10` | Yes | Yes | `0 / 1,574` (`0.0%`) | `4 / 8,426` (`0.0%`) |
| `ph_wx_hdrless_press_x100` | `open_meteo` | `scale_pow10` | Yes | Yes | `339 / 5,117` (`6.6%`) | `69 / 21,163` (`0.3%`) |

---

## Honest Findings & Limitations

1. **Major false-hold win held out:** Overall false-hold dropped from `47.2%–88.5%` (`c51bad2`) to **`5.6%`** (`78,170/1,401,532`), and **Intel Lab false-hold dropped from `87.1%–90.5%` to `1.8%`** (`13,450/736,600`). Non-weather datasets are near/under 1–2% (`orders` `1.3%`, `nyc_tlc` `0.8%`, `intel_lab` `1.8%`).
2. **Unseen 2023 weather reveals clear overfitting / generalization gap:** The 3 new cities (`tokyo`, `sydney`, `chicago`) account for **`78.1%` of all false holds (`61,048/78,170`)** and **`73.8%` of all leaked records (`13,031/17,659`)**. Almost every 2023 weather scenario shows a `40`-record (one hourly window) mis-repair (`2,083/2,843 = 73.3%` remediation precision), and 3 of 4 weather genuine-change false alarms triggered `sign_flip` (consistent with sub-zero winter temperatures in unseen cities with warm-up starting in milder weather). `ph_wx_gen_calm_wind` still triggered `sentinel_injection` (matching `c51bad2` `eval_weather`).
3. **`linear_scale` remains the sole corruption failure mode & main genuine-ramp false alarm:** All 5 corruption failures are `linear_scale` (`4` missed detections — `ph_wx_wind_ms_sydney`, `ph_wx_wind_kmh_mph_tokyo`, `ph_ord_linscale_fx_web`, `ph_lab_linscale_hum_m26` — plus `1` misclassified as `scale_pow10` on `ph_adv_ord_total_fx_usd_inr_all`, which was still caught and repaired `4,379/4,379`). Conversely, **5 of 10 genuine-change false alarms** were `gradual_ramp` scenarios firing `linear_scale` (including both adversarial ramps `ph_adv_ord_gen_ramp_160_all` and `ph_adv_tlc_gen_ramp_062_all`).
4. **Leakage (`11.0%` overall, `2.3%` headerless) is dominated by the 4 missed `linear_scale` runs:** Together those 4 scenarios account for `13,121 / 17,659` (`74.3%`) of all leaked records. Excluding them, leakage across the other 66 scenarios is `4,538/145,187` (`3.1%`), with headerless leakage at `2.3%` (`889/38,830`, led by `ph_ord_disc_to_pct_hdrless` at `545/1,350`).
5. **Calibration transfer did not improve overall:** Overall isotonic calibration worsened slightly from `0.234 → 0.241` (10-bin ECE) and `0.179 → 0.231` (5-bin ECE), though it **improved on both non-tuned datasets** (`intel_lab` `0.207 → 0.120`, `open_meteo` `0.332 → 0.150` 10-bin / `0.187 → 0.150` 5-bin). Base-rate shift between `dev/` and held-out datasets remains a documented limitation (see [phase51_calibration_analysis.md](file:///c:/Users/aadya/Projects/DriftDoctor/results/phase51_calibration_analysis.md)).
6. **Zero post-freeze edits:** None of the findings above were patched; `2b2991c88c5d2ecf03fc0617ad7eb6920fe30e76` stands unmodified.
