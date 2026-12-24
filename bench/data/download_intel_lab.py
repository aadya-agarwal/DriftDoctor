"""Download Intel Berkeley Research Lab sensor dataset (static archive, checksummed)."""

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

DATA_URL = "https://db.csail.mit.edu/labdata/data.txt.gz"
# 50k chronologically sorted rows keeps all motes interleaved and ensures
# targeting mote-1/mote-2 after the 5,500-row warm-up corrupts >1,000 records.
DEFAULT_SAMPLE_ROWS = 50_000
COLUMNS = [
    "date",
    "time",
    "epoch",
    "moteid",
    "temperature",
    "humidity",
    "light",
    "voltage",
]
REQUIRED_COLUMNS = ["date", "time", "moteid", "temperature", "humidity", "light", "voltage"]


def parse_intel_lab_gz(raw_path: Path, *, max_rows: int | None = None) -> pd.DataFrame:
    """Parse gzip-compressed Intel Lab whitespace-separated readings."""
    df = pd.read_csv(
        raw_path,
        sep=r"\s+",
        header=None,
        names=COLUMNS,
        nrows=max_rows,
        compression="gzip",
        on_bad_lines="skip",
    )
    validate_dataframe_schema(df, REQUIRED_COLUMNS, min_rows=1, name="intel_lab")
    return df


def download_intel_lab(
    *,
    output_dir: Path = DEFAULT_DATA_DIR / "intel_lab",
    sample: bool = False,
    sample_rows: int = DEFAULT_SAMPLE_ROWS,
    force: bool = False,
    record_checksum: bool = False,
) -> Path:
    raw_path = output_dir / "data.txt.gz"
    download_file(DATA_URL, raw_path, force=force)
    verify_or_record_checksum("intel_lab_data_txt_gz", raw_path, record=record_checksum)

    # When sampling, sort chronologically so multiple motes interleave realistically
    # (the raw archive is grouped by moteid, so head(10_000) would contain only mote 1).
    df = parse_intel_lab_gz(raw_path, max_rows=None)
    if sample:
        df = (
            df.sort_values(["date", "time"], kind="mergesort")
            .head(sample_rows)
            .reset_index(drop=True)
        )

    suffix = "_sample" if sample else ""
    out_path = output_dir / f"intel_lab{suffix}.parquet"
    df.to_parquet(out_path, index=False)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_DATA_DIR / "intel_lab",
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

    out = download_intel_lab(
        output_dir=args.output_dir,
        sample=args.sample,
        sample_rows=args.sample_rows,
        force=args.force,
        record_checksum=args.record_checksum,
    )
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()
