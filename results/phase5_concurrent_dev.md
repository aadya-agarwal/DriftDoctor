# Phase 5 Concurrent Multi-Bug Evaluation (Dev Scenarios Only)

- Concurrent legs correctly diagnosed & attributed: **12/12 (100.0%, [75.8, 100.0]%)**
- R5 strict record conservation across every window: **`True`**

| Scenario | Dataset | Leg Results |
| --- | --- | --- |
| `conc_lab_temp_m1_and_volt_m45` | `intel_lab` | temperature@mote-1 (affine_unit): OK; voltage@mote-45 (scale_pow10): OK |
| `conc_ord_price_v42_and_disc_web` | `orders` | price@app-v4.2 (scale_pow10): OK; discount_pct@web (fraction_percent): OK |
| `conc_ord_price_v42_and_swap_v41` | `orders` | price@app-v4.2 (scale_pow10): OK; lat@app-v4.1 (lat_lon_swap): OK |
| `conc_ord_same_col_diff_exp` | `orders` | price@app-v4.2 (scale_pow10): OK; price@web (scale_pow10): OK |
| `conc_tlc_fare_and_tip_same_vendor` | `nyc_tlc` | fare_amount@vendor-1 (scale_pow10): OK; tip_amount@vendor-1 (scale_pow10): OK |
| `conc_tlc_fare_v2_and_tz_v1` | `nyc_tlc` | fare_amount@vendor-2 (scale_pow10): OK; pickup_ts@vendor-1 (timezone_offset): OK |