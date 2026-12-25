# Phase 5.1 Calibration Transfer Analysis (Burned Sets Only)

Fitted strictly on `dev/` (`n=64`, `acc=0.453`, `mean_raw_conf=0.562` — `orders` + `nyc_tlc` only).

| Slice | n | Acc | MeanRaw | RawECE10 | IsoECE10 | IsoECE5 | PlattECE10 | FamECE10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ALL_BURNED` | 143 | 0.371 | 0.520 | 0.186 | 0.092 | 0.084 | 0.120 | 0.134 |
| `orders` | 53 | 0.302 | 0.535 | 0.356 | 0.211 | 0.146 | 0.174 | 0.209 |
| `nyc_tlc` | 45 | 0.600 | 0.603 | 0.127 | 0.158 | 0.094 | 0.218 | 0.164 |
| `intel_lab` | 35 | 0.229 | 0.387 | 0.268 | 0.224 | 0.224 | 0.317 | 0.276 |
| `open_meteo` | 10 | 0.200 | 0.530 | 0.340 | 0.241 | 0.175 | 0.242 | 0.298 |
