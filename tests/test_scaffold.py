"""Phase 0 scaffold, Compose config, and dataset utility tests."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from bench.data.common import (
    compute_sha256,
    load_checksums,
    validate_dataframe_schema,
    verify_or_record_checksum,
)
from bench.data.download_intel_lab import parse_intel_lab_gz
from bench.data.download_nyc_tlc import build_url as build_tlc_url
from bench.data.download_open_meteo import parse_open_meteo_payload
from bench.data.sample_coinbase_ws import validate_coinbase_event

REPO_ROOT = Path(__file__).resolve().parent.parent
APPROVED_IMAGES = {
    "apache/kafka:latest",
    "confluentinc/cp-schema-registry:latest",
    "chrislusf/seaweedfs:latest",
    "postgres:16",
    "prom/prometheus:latest",
    "grafana/grafana:latest",
    "python:3.11-slim",
}


def test_docker_compose_uses_approved_images_and_healthchecks() -> None:
    compose_path = REPO_ROOT / "docker-compose.yml"
    assert compose_path.exists()
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    services = compose["services"]

    expected = {"kafka", "schema-registry", "seaweedfs", "postgres", "prometheus", "grafana"}
    assert expected.issubset(services.keys())

    for name, cfg in services.items():
        image = cfg["image"]
        assert "minio" not in image.lower(), f"Service {name} must not use MinIO"
        assert image in APPROVED_IMAGES, f"Unapproved image for {name}: {image}"
        assert "healthcheck" in cfg, f"Service {name} missing healthcheck"
        assert "mem_limit" in cfg, f"Service {name} missing mem_limit"


def test_deploy_configs_exist_and_parse() -> None:
    prom_cfg = yaml.safe_load(
        (REPO_ROOT / "deploy/prometheus/prometheus.yml").read_text(encoding="utf-8")
    )
    assert "scrape_configs" in prom_cfg

    gf_ds = yaml.safe_load(
        (REPO_ROOT / "deploy/grafana/provisioning/datasources/prometheus.yml").read_text(
            encoding="utf-8"
        )
    )
    assert gf_ds["datasources"][0]["url"] == "http://prometheus:9090"
    assert (REPO_ROOT / "deploy/postgres/init.sql").exists()


def test_env_example_and_gitignore() -> None:
    env_text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for key in (
        "KAFKA_BOOTSTRAP_SERVERS",
        "SCHEMA_REGISTRY_URL",
        "S3_ENDPOINT",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "S3_BUCKET",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "LLM_PROVIDER",
        "LLM_API_KEY",
    ):
        assert f"{key}=" in env_text
    assert "LLM_PROVIDER=none" in env_text
    assert "\nLLM_API_KEY=\n" in env_text

    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for entry in (".env", "/data/", ".pytest_cache/", "pgdata/", "seaweedfs-data/"):
        assert entry in gitignore


def test_checksum_verify_record_and_mismatch(tmp_path: Path) -> None:
    sample_file = tmp_path / "fixture.bin"
    sample_file.write_bytes(b"driftdoctor-static-fixture")
    manifest = tmp_path / "checksums.json"

    digest = compute_sha256(sample_file)
    assert verify_or_record_checksum("static_a", sample_file, manifest, record=True) == digest
    assert load_checksums(manifest)["static_a"] == digest

    # Matching check passes.
    assert verify_or_record_checksum("static_a", sample_file, manifest, record=False) == digest

    # Modified file fails verification.
    sample_file.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_or_record_checksum("static_a", sample_file, manifest, record=False)


def test_validate_dataframe_schema() -> None:
    df = pd.DataFrame({"a": [1, 2], "b": [3, 4]})
    validate_dataframe_schema(df, ["a", "b"], min_rows=2, name="ok")

    with pytest.raises(ValueError, match="missing required columns"):
        validate_dataframe_schema(df, ["a", "c"], min_rows=1, name="bad_col")

    with pytest.raises(ValueError, match="expected at least 5 rows"):
        validate_dataframe_schema(df, ["a", "b"], min_rows=5, name="short")


def test_nyc_tlc_url_builder() -> None:
    url = build_tlc_url("2024-01")
    assert url == "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2024-01.parquet"


def test_intel_lab_gzip_parser(tmp_path: Path) -> None:
    gz_path = tmp_path / "data.txt.gz"
    lines = [
        "2004-02-28 00:59:16.02785 3 1 122.153 -3.91901 11.04 2.03397\n",
        "2004-02-28 01:03:16.33393 11 1 19.9884 37.0933 45.08 2.69964\n",
    ]
    with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
        fh.writelines(lines)

    df = parse_intel_lab_gz(gz_path, max_rows=10)
    assert len(df) == 2
    assert df["moteid"].tolist() == [1, 1]
    assert df["temperature"].iloc[1] == pytest.approx(19.9884)


def test_open_meteo_payload_parser() -> None:
    payload = {
        "hourly": {
            "time": ["2024-01-01T00:00", "2024-01-01T01:00"],
            "temperature_2m": [1.2, 0.8],
            "wind_speed_10m": [12.0, 14.5],
            "surface_pressure": [1015.2, 1014.9],
        }
    }
    df = parse_open_meteo_payload(payload, min_rows=2)
    assert len(df) == 2
    assert list(df.columns) == ["time", "temperature_2m", "wind_speed_10m", "surface_pressure"]

    with pytest.raises(ValueError, match="missing 'hourly'"):
        parse_open_meteo_payload({})

    with pytest.raises(ValueError, match="expected at least 5 rows"):
        parse_open_meteo_payload(payload, min_rows=5)


def test_coinbase_event_validation() -> None:
    ticker = {
        "type": "ticker",
        "product_id": "BTC-USD",
        "price": "68450.00",
        "time": "2026-06-06T20:34:01Z",
    }
    match = {
        "type": "match",
        "product_id": "ETH-USD",
        "price": "3500.10",
        "time": "2026-06-06T20:34:02Z",
    }
    heartbeat = {"type": "heartbeat", "last_trade_id": 1}
    incomplete = {"type": "ticker", "product_id": "BTC-USD"}

    assert validate_coinbase_event(ticker) is True
    assert validate_coinbase_event(match) is True
    assert validate_coinbase_event(heartbeat) is False
    assert validate_coinbase_event(incomplete) is False


def test_checksums_manifest_is_valid_json_and_excludes_dynamic_sources() -> None:
    manifest = json.loads((REPO_ROOT / "bench/data/checksums.json").read_text(encoding="utf-8"))
    assert isinstance(manifest, dict)
    for key in manifest:
        assert "open_meteo" not in key
        assert "coinbase" not in key
