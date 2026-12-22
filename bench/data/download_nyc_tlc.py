"""Download NYC TLC Yellow Taxi monthly Parquet records (static file, checksummed)."""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from bench.data.common import (
    DEFAULT_DATA_DIR,
    download_file,
    validate_dataframe_schema,
    verify_or_record_checksum,
)

BASE_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data"
DEFAULT_MONTH = "2024-01"
DEFAULT_SAMPLE_ROWS = 10_000
REQUIRED_COLUMNS = [
    "tpep_pickup_datetime",
    "tpep_dropoff_datetime",
    "trip_distance",
    "PULocationID",
    "fare_amount",
    "tip_amount",
    "total_amount",
]


def build_url(month: str = DEFAULT_MONTH) -> str:
    return f"{BASE_URL}/yellow_tripdata_{month}.parquet"


def download_nyc_tlc(
    *,
    month: str = DEFAULT_MONTH,
    output_dir: Path = DEFAULT_DATA_DIR / "nyc_tlc",
    sample: bool = False,
    sample_rows: int = DEFAULT_SAMPLE_ROWS,
    force: bool = False,
    record_checksum: bool = False,
) -> Path:
    url = build_url(month)
    raw_path = output_dir / f"yellow_tripdata_{month}.parquet"
    download_file(url, raw_path, force=force)

    key = f"nyc_tlc_yellow_{month}"
    verify_or_record_checksum(key, raw_path, record=record_checksum)

    df = pd.read_parquet(raw_path)
    validate_dataframe_schema(df, REQUIRED_COLUMNS, min_rows=1, name=key)

    if sample:
        sample_path = output_dir / f"yellow_tripdata_{month}_sample.parquet"
        df.head(sample_rows).to_parquet(sample_path, index=False)
        return sample_path
    return raw_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", default=DEFAULT_MONTH, help="YYYY-MM month (default: 2024-01)")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_DATA_DIR / "nyc_tlc",
        help="Local cache directory (gitignored)",
    )
    parser.add_argument("--sample", action="store_true", help="Write a small sample Parquet file")
    parser.add_argument(
        "--sample-rows",
        type=int,
        default=DEFAULT_SAMPLE_ROWS,
        help="Rows to keep when --sample is set",
    )
    parser.add_argument("--force", action="store_true", help="Re-download even if cached")
    parser.add_argument(
        "--record-checksum",
        action="store_true",
        help="Save SHA-256 into bench/data/checksums.json if not yet recorded",
    )
    args = parser.parse_args()

    out = download_nyc_tlc(
        month=args.month,
        output_dir=args.output_dir,
        sample=args.sample,
        sample_rows=args.sample_rows,
        force=args.force,
        record_checksum=args.record_checksum,
    )
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()
