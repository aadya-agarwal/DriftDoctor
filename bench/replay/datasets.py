"""Canonical loaders converting raw dataset Parquet files to Avro-ready DataFrames."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from bench.replay.orders_generator import generate_orders


def _to_epoch_seconds(series: pd.Series) -> np.ndarray:
    """Convert datetime series deterministically to UTC epoch seconds (int64)."""
    ts = pd.to_datetime(series, utc=True, errors="coerce")
    if ts.isna().any():
        raise ValueError(f"Found {int(ts.isna().sum())} unparseable timestamps")
    return ts.dt.as_unit("s").astype("int64").to_numpy(dtype=np.int64)


def load_canonical_nyc_tlc(path: Path, *, max_records: int | None = None) -> pd.DataFrame:
    """Normalize NYC TLC Yellow Taxi Parquet into the canonical Avro schema shape."""
    df = pd.read_parquet(path)
    if max_records is not None:
        df = df.head(max_records)
    df = df.reset_index(drop=True)

    pickup_ts = _to_epoch_seconds(df["tpep_pickup_datetime"])
    dropoff_ts = _to_epoch_seconds(df["tpep_dropoff_datetime"])
    vendor_id = df["VendorID"].fillna(0).astype(np.int32)
    pu_loc = df["PULocationID"].fillna(0).astype(np.int32)
    payment_type = df["payment_type"].fillna(0).astype(np.int32)

    region = np.array([f"zone-{int(loc) % 6}" for loc in pu_loc], dtype=object)
    device_id = np.array([f"vendor-{int(v)}" for v in vendor_id], dtype=object)

    return pd.DataFrame(
        {
            "record_id": [f"tlc-{i:07d}" for i in range(len(df))],
            "pickup_ts": pickup_ts,
            "dropoff_ts": dropoff_ts,
            "trip_distance": df["trip_distance"].fillna(0.0).astype(np.float64),
            "pu_location_id": pu_loc,
            "fare_amount": df["fare_amount"].fillna(0.0).astype(np.float64),
            "tip_amount": df["tip_amount"].fillna(0.0).astype(np.float64),
            "tolls_amount": df["tolls_amount"].fillna(0.0).astype(np.float64),
            "total_amount": df["total_amount"].fillna(0.0).astype(np.float64),
            "vendor_id": vendor_id,
            "payment_type": payment_type,
            "region": region,
            "app_version": device_id,
            "service": "taxi-dispatch",
            "device_id": device_id,
        }
    )


def load_canonical_intel_lab(path: Path, *, max_records: int | None = None) -> pd.DataFrame:
    """Normalize Intel Berkeley Lab Parquet into the canonical Avro schema shape."""
    df = pd.read_parquet(path)
    # Drop rows with missing core sensor values before timestamp parsing.
    df = df.dropna(subset=["date", "time", "moteid", "temperature", "humidity", "light", "voltage"])
    if max_records is not None:
        df = df.head(max_records)
    df = df.reset_index(drop=True)

    combined_ts = df["date"].astype(str) + " " + df["time"].astype(str)
    event_ts = _to_epoch_seconds(combined_ts)
    moteid = df["moteid"].astype(np.int32)
    epoch = df["epoch"].fillna(0).astype(np.int32)

    region = np.array([f"lab-zone-{int(m) % 4}" for m in moteid], dtype=object)
    device_id = np.array([f"mote-{int(m)}" for m in moteid], dtype=object)

    return pd.DataFrame(
        {
            "record_id": [f"lab-{i:07d}" for i in range(len(df))],
            "event_ts": event_ts,
            "epoch": epoch,
            "moteid": moteid,
            "temperature": df["temperature"].astype(np.float64),
            "humidity": df["humidity"].astype(np.float64),
            "light": df["light"].astype(np.float64),
            "voltage": df["voltage"].astype(np.float64),
            "region": region,
            "app_version": "tinyos-v1",
            "service": "sensor-mesh",
            "device_id": device_id,
        }
    )


def load_canonical_open_meteo(path: Path, *, max_records: int | None = None) -> pd.DataFrame:
    """Normalize multi-city Open-Meteo Parquet into the canonical Avro schema shape."""
    df = pd.read_parquet(path)
    df = df.dropna(subset=["time", "temperature_2m", "wind_speed_10m", "surface_pressure"])
    if max_records is not None:
        df = df.head(max_records)
    df = df.reset_index(drop=True)

    event_ts = _to_epoch_seconds(df["time"])
    city = (
        df["city"].astype(str).to_numpy(dtype=object)
        if "city" in df.columns
        else np.full(len(df), "city-default", dtype=object)
    )
    region = (
        df["region"].astype(str).to_numpy(dtype=object)
        if "region" in df.columns
        else np.full(len(df), "global", dtype=object)
    )
    return pd.DataFrame(
        {
            "record_id": [f"wx-{i:07d}" for i in range(len(df))],
            "event_ts": event_ts,
            "temperature_2m": df["temperature_2m"].astype(np.float64),
            "wind_speed_10m": df["wind_speed_10m"].astype(np.float64),
            "surface_pressure": df["surface_pressure"].astype(np.float64),
            "region": region,
            "app_version": "open-meteo-v1",
            "service": "weather-ingest",
            "device_id": city,
        }
    )


def load_canonical_dataset(
    dataset: str,
    *,
    input_path: Path | None = None,
    max_records: int | None = None,
    seed: int = 42,
) -> pd.DataFrame:
    """Load canonical DataFrame for orders, nyc_tlc, intel_lab, or open_meteo."""
    if dataset == "orders":
        if input_path is not None:
            df = pd.read_parquet(input_path)
            return df.head(max_records).reset_index(drop=True) if max_records else df
        count = max_records if max_records is not None else 12_000
        return generate_orders(n_records=count, seed=seed)

    if dataset == "nyc_tlc":
        path = input_path or Path("data/nyc_tlc/yellow_tripdata_2024-01_sample.parquet")
        return load_canonical_nyc_tlc(path, max_records=max_records)

    if dataset == "intel_lab":
        path = input_path or Path("data/intel_lab/intel_lab_sample.parquet")
        return load_canonical_intel_lab(path, max_records=max_records)

    if dataset == "open_meteo":
        path = input_path or Path("data/open_meteo/weather_multicity_2024-01-01_2024-12-31.parquet")
        return load_canonical_open_meteo(path, max_records=max_records)

    raise ValueError(f"Unsupported dataset: {dataset!r}")


def dataframe_row_to_avro_dict(row: dict, schema: dict) -> dict:
    """Coerce a DataFrame row dict to Python primitives matching the Avro schema."""
    out: dict = {}
    for field in schema["fields"]:
        name = field["name"]
        val = row.get(name)
        if val is None or (isinstance(val, float) and np.isnan(val)):
            out[name] = None
            continue
        ftype = field["type"]
        if isinstance(ftype, list):
            non_null = [t for t in ftype if t != "null"][0]
            ftype = non_null
        if ftype == "long" or ftype == "int":
            out[name] = int(val)
        elif ftype == "double" or ftype == "float":
            out[name] = float(val)
        elif ftype == "string":
            out[name] = str(val)
        else:
            out[name] = val
    return out
