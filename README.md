# DriftDoctor

Catch *semantic* data corruption in streaming pipelines (₹ sent as paise, seconds sent as milliseconds, °C sent as °F, latitude/longitude swapped), diagnose the exact transformation and parameter, attribute it to the faulty producer, and heal it reversibly with calibrated confidence — while leaving genuine data changes alone.

## Status

**Phase 3 (Streaming)** complete: producer-keyed buffered operator (`streaming/operators.py`), R4 conditional segment discovery (`core/segment_discovery.py`), plain-Python Kafka runner with Prometheus metrics (`:8000/metrics`) and commit-after-Iceberg offset semantics, path-style SeaweedFS Iceberg sink + Postgres incident store, and optional PyFlink adapter (`streaming/flink_job/`; see honest Windows notes there).

## Quick start (local)

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), and Docker Desktop (WSL 2 on Windows).

```powershell
# 1. Copy environment template (never commit .env)
Copy-Item .env.example .env

# 2. Install Python dependencies (dev + tests + lint)
uv sync --extra dev

# 3. Start local infrastructure (Kafka, Schema Registry, SeaweedFS S3, Postgres, Prometheus, Grafana)
docker compose up -d --wait

# 4. Run lint and unit tests
uv run ruff check .
uv run ruff format --check .
uv run pytest -m "not network and not docker"
```

On Linux/WSL/macOS you can also use `make install`, `make up`, `make lint`, and `make test`. On Windows PowerShell, `.\scripts\dev.ps1 <install|up|down|status|lint|format|test>` provides the same tasks.

## Services & Docker images

`docker-compose.yml` uses only the pre-pulled local images below (no MinIO). Actual inspected versions/digests are recorded here from `docker image inspect`:

| Service | Image tag | Port(s) | Inspected version | Image ID (short) & build date |
| --- | --- | --- | --- | --- |
| Kafka (KRaft) | `apache/kafka:latest` | `9092` | `4.3.1` (JDK `21.0.11+10`) | `sha256:77e3df905404` (2026-06-17) |
| Schema Registry | `confluentinc/cp-schema-registry:latest` | `8081` | `8.4.1` (`8.4.1-11`) | `sha256:fbc6b579ae0d` (2026-11-21) |
| SeaweedFS S3 | `chrislusf/seaweedfs:latest` | `8333` (S3), `9333` (master), `8888` (filer) | `4.58` | `sha256:f26673b1a6c7` (2026-12-15) |
| Postgres | `postgres:16` | `5432` | `16.16` (`16.16-1.pgdg13+1`) | `sha256:a58e0deb74f7` (2026-12-16) |
| Prometheus | `prom/prometheus:latest` | `9090` | `3.17.0` | `sha256:a6f2ddb4d32d` (2026-12-11) |
| Grafana | `grafana/grafana:latest` | `3000` | `13.4.0` | `sha256:0dcf4655bb13` (2026-12-07) |
| Python base (utility/jobs) | `python:3.11-slim` | — | `3.11.18` | `sha256:7032841967d0` (2026-11-24) |

## Datasets

Raw datasets are cached under `data/` (gitignored — never commit downloaded datasets). Static downloads record SHA-256 checksums in `bench/data/checksums.json`; dynamic API/stream sources validate schema and row counts instead of checksums.

```powershell
# Verify endpoint reachability
uv run python -m bench.data.verify_urls

# Download samples (NYC TLC: 10k rows; Intel Lab: 50k chronologically sorted rows)
uv run python -m bench.data.download_nyc_tlc --sample --record-checksum
uv run python -m bench.data.download_intel_lab --sample --record-checksum
uv run python -m bench.data.download_open_meteo --sample
uv run python -m bench.data.sample_coinbase_ws --count 20
```

## Run a scenario

Run these PowerShell commands from the repo root:

```powershell
# 1. Start the local stack (Kafka, Schema Registry, SeaweedFS S3, Postgres, Prometheus, Grafana)
docker compose up -d --wait

# 2. Dry-run a scenario locally (validates Avro encoding + writes separate ground truth, no Kafka)
uv run python -m bench.replay.replayer --scenario bench/scenarios/orders_scale_x100_v42.yaml --dry-run

# 3. Replay a scenario live into Kafka + Schema Registry (use a fresh topic per clean verification run)
uv run python -m bench.replay.replayer `
  --scenario bench/scenarios/orders_scale_x100_v42.yaml `
  --topic driftdoctor.orders.demo `
  --rate 500

# 4. Consume back from Kafka and verify every message against ground_truth.parquet
uv run python -m bench.replay.verify_run --run-dir data/runs/orders_scale_x100_v42
```

For real-dataset scenarios (after downloading samples above):

```powershell
uv run python -m bench.replay.replayer --scenario bench/scenarios/nyc_tlc_ts_unit_ms.yaml --dry-run
uv run python -m bench.replay.replayer --scenario bench/scenarios/intel_lab_temp_c_to_f.yaml --dry-run
```

## Configuration & safety

- S3 endpoint, credentials, and bucket live in `.env` (`S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET`) so the object store can be swapped.
- The optional LLM explainer and LLM baseline are disabled by default (`LLM_PROVIDER=none`, `LLM_API_KEY=`).
- Never commit `.env`, API keys, or downloaded datasets.

## Research requirements

Planned mapping of requirements R1–R13 (implemented across Phases 2–5) will be tracked here as each module lands.
