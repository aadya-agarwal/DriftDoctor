"""Shared caching, SHA-256 verification (static files only), and schema checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pandas as pd

DEFAULT_DATA_DIR = Path("data")
CHECKSUMS_PATH = Path(__file__).parent / "checksums.json"


def compute_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute hex-encoded SHA-256 digest for a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def load_checksums(path: Path = CHECKSUMS_PATH) -> dict[str, str]:
    """Load recorded SHA-256 checksums for static dataset downloads."""
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return {str(k): str(v) for k, v in raw.items()}


def save_checksums(checksums: dict[str, str], path: Path = CHECKSUMS_PATH) -> None:
    """Persist SHA-256 checksums sorted by key for deterministic diffs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(sorted(checksums.items())), indent=2) + "\n", encoding="utf-8")


def verify_or_record_checksum(
    key: str,
    file_path: Path,
    checksums_path: Path = CHECKSUMS_PATH,
    record: bool = False,
) -> str:
    """Verify SHA-256 against recorded manifest, or record when requested.

    Use only for static downloads (NYC TLC Parquet, Intel Lab archive).
    """
    actual = compute_sha256(file_path)
    checksums = load_checksums(checksums_path)
    if key in checksums:
        expected = checksums[key]
        if actual != expected:
            raise ValueError(
                f"SHA-256 mismatch for {key}: expected {expected}, got {actual} ({file_path})"
            )
        return actual
    if record:
        checksums[key] = actual
        save_checksums(checksums, checksums_path)
    return actual


def download_file(
    url: str,
    dest: Path,
    *,
    force: bool = False,
    timeout: float = 120.0,
) -> Path:
    """Stream a remote file to disk atomically, skipping download if cached."""
    if dest.exists() and not force:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=timeout) as response:
            response.raise_for_status()
            with tmp_path.open("wb") as fh:
                for chunk in response.iter_bytes(chunk_size=1024 * 256):
                    fh.write(chunk)
        tmp_path.replace(dest)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return dest


def validate_dataframe_schema(
    df: pd.DataFrame,
    required_columns: list[str],
    *,
    min_rows: int = 1,
    name: str = "dataset",
) -> None:
    """Validate that required columns exist and row count meets the minimum."""
    missing = [col for col in required_columns if col not in df.columns]
    if missing:
        raise ValueError(f"{name}: missing required columns: {missing}")
    if len(df) < min_rows:
        raise ValueError(f"{name}: expected at least {min_rows} rows, got {len(df)}")
