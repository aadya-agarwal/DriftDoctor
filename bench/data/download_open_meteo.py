"""Fetch Open-Meteo historical weather archive data (dynamic API: schema & row-count checks)."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import httpx
import pandas as pd

from bench.data.common import DEFAULT_DATA_DIR, validate_dataframe_schema

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
HOURLY_VARS = ["temperature_2m", "wind_speed_10m", "surface_pressure"]
REQUIRED_COLUMNS = ["time", *HOURLY_VARS]
DEFAULT_CITIES: tuple[tuple[str, float, float, str], ...] = (
    ("city-nyc", 40.7128, -74.0060, "americas"),
    ("city-london", 51.5074, -0.1278, "europe"),
    ("city-delhi", 28.6139, 77.2090, "asia"),
)


def parse_open_meteo_payload(payload: dict, *, min_rows: int = 1) -> pd.DataFrame:
    """Convert Open-Meteo archive JSON payload to a validated DataFrame."""
    hourly = payload.get("hourly")
    if not isinstance(hourly, dict):
        raise ValueError("Open-Meteo response missing 'hourly' object")
    df = pd.DataFrame(hourly)
    validate_dataframe_schema(df, REQUIRED_COLUMNS, min_rows=min_rows, name="open_meteo")
    return df


def fetch_open_meteo(
    *,
    latitude: float = 40.7128,
    longitude: float = -74.0060,
    start_date: str = "2024-01-01",
    end_date: str = "2024-03-31",
    output_dir: Path = DEFAULT_DATA_DIR / "open_meteo",
    sample: bool = False,
    timeout: float = 60.0,
) -> Path:
    if sample:
        start_dt = date.fromisoformat(start_date)
        end_date = (start_dt + timedelta(days=6)).isoformat()

    start_dt = date.fromisoformat(start_date)
    end_dt = date.fromisoformat(end_date)
    expected_min_rows = max(1, (end_dt - start_dt).days + 1) * 24

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": start_date,
        "end_date": end_date,
        "hourly": ",".join(HOURLY_VARS),
        "timezone": "UTC",
    }
    response = httpx.get(ARCHIVE_URL, params=params, timeout=timeout, follow_redirects=True)
    response.raise_for_status()
    df = parse_open_meteo_payload(response.json(), min_rows=expected_min_rows)

    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = "_sample" if sample else ""
    out_path = output_dir / f"weather_{start_date}_{end_date}{suffix}.parquet"
    df.to_parquet(out_path, index=False)
    return out_path


def fetch_open_meteo_multi_city_year(
    *,
    start_date: str = "2024-01-01",
    end_date: str = "2024-12-31",
    cities: tuple[tuple[str, float, float, str], ...] = DEFAULT_CITIES,
    output_dir: Path = DEFAULT_DATA_DIR / "open_meteo",
    timeout: float = 60.0,
) -> Path:
    """Fetch 1-year hourly Open-Meteo archive for multiple cities (cities = producers).

    Dynamic API response: validates schema and row counts (no SHA-256 checksum per Phase 0 rule).
    Interleaves cities chronologically by timestamp so streaming replay sees all producers live.
    """
    start_dt = date.fromisoformat(start_date)
    end_dt = date.fromisoformat(end_date)
    expected_min_per_city = max(1, (end_dt - start_dt).days + 1) * 24

    frames: list[pd.DataFrame] = []
    for city_id, lat, lon, region in cities:
        params = {
            "latitude": lat,
            "longitude": lon,
            "start_date": start_date,
            "end_date": end_date,
            "hourly": ",".join(HOURLY_VARS),
            "timezone": "UTC",
        }
        response = httpx.get(ARCHIVE_URL, params=params, timeout=timeout, follow_redirects=True)
        response.raise_for_status()
        cdf = parse_open_meteo_payload(response.json(), min_rows=expected_min_per_city)
        cdf["city"] = city_id
        cdf["region"] = region
        frames.append(cdf)

    combined = pd.concat(frames, ignore_index=True)
    combined = combined.sort_values(["time", "city"], kind="stable").reset_index(drop=True)
    validate_dataframe_schema(
        combined,
        [*REQUIRED_COLUMNS, "city", "region"],
        min_rows=expected_min_per_city * len(cities),
        name="open_meteo_multi_city",
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"weather_multicity_{start_date}_{end_date}.parquet"
    combined.to_parquet(out_path, index=False)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lat", type=float, default=40.7128, help="Latitude (default: NYC)")
    parser.add_argument("--lon", type=float, default=-74.0060, help="Longitude (default: NYC)")
    parser.add_argument("--start-date", default="2024-01-01", help="YYYY-MM-DD start date")
    parser.add_argument("--end-date", default="2024-03-31", help="YYYY-MM-DD end date")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_DATA_DIR / "open_meteo",
        help="Local cache directory (gitignored)",
    )
    parser.add_argument("--sample", action="store_true", help="Fetch 7 days (168 hourly rows)")
    parser.add_argument(
        "--multi-city-year",
        action="store_true",
        help="Fetch 1-year hourly archive across 3 cities (nyc, london, delhi)",
    )
    args = parser.parse_args()

    if args.multi_city_year:
        end = "2024-12-31" if args.end_date == "2024-03-31" else args.end_date
        out = fetch_open_meteo_multi_city_year(
            start_date=args.start_date,
            end_date=end,
            output_dir=args.output_dir,
        )
    else:
        out = fetch_open_meteo(
            latitude=args.lat,
            longitude=args.lon,
            start_date=args.start_date,
            end_date=args.end_date,
            output_dir=args.output_dir,
            sample=args.sample,
        )
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()
