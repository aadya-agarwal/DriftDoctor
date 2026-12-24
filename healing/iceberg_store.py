"""Idempotent Apache Iceberg sink on SeaweedFS S3 (path-style access) + Postgres SQL catalog.

Tables under namespace `driftdoctor` (or per-run namespace):
- raw: append-only unmodified event archive
- clean: accepted healthy records
- healed: repaired records with original_values_json, rule_id, family, parameter_json, confidence
- quarantine: held records with incident_id, reason, family, confidence

All S3 endpoint, key, and bucket settings come from env (`.env`) so storage is swappable.
"""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from streaming.operators import WindowOutput


@dataclass(frozen=True)
class S3IcebergConfig:
    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str
    s3_region: str
    postgres_uri: str
    namespace: str = "driftdoctor"

    @classmethod
    def from_env(cls, *, namespace: str = "driftdoctor") -> S3IcebergConfig:
        pg_user = os.getenv("POSTGRES_USER", "driftdoctor")
        pg_pass = os.getenv("POSTGRES_PASSWORD", "driftdoctor")
        pg_host = os.getenv("POSTGRES_HOST", "localhost")
        pg_port = os.getenv("POSTGRES_PORT", "5432")
        pg_db = os.getenv("POSTGRES_DB", "driftdoctor")
        return cls(
            s3_endpoint=os.getenv("S3_ENDPOINT", "http://localhost:8333"),
            s3_access_key=os.getenv("S3_ACCESS_KEY", "driftdoctor-dev"),
            s3_secret_key=os.getenv("S3_SECRET_KEY", "driftdoctor-dev-secret"),
            s3_bucket=os.getenv("S3_BUCKET", "driftdoctor"),
            s3_region=os.getenv("S3_REGION", "us-east-1"),
            postgres_uri=f"postgresql+psycopg://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}",
            namespace=namespace,
        )


_ARROW_SCHEMA = pa.schema(
    [
        ("record_id", pa.string()),
        ("producer_key", pa.string()),
        ("outcome", pa.string()),
        ("payload_json", pa.string()),
        ("incident_id", pa.string()),
        ("rule_id", pa.string()),
        ("family", pa.string()),
        ("parameter_json", pa.string()),
        ("original_values_json", pa.string()),
        ("confidence", pa.float64()),
        ("reason", pa.string()),
    ]
)


def _records_to_arrow(records: list[dict[str, Any]], *, table_kind: str) -> pa.Table:
    """Store each routed record with explicit typed envelope + compact JSON payload."""
    default_outcome = "raw" if table_kind == "raw" else "accepted"
    dumps = json.dumps
    record_ids: list[str] = []
    producer_keys: list[str] = []
    outcomes: list[str] = []
    payloads: list[str] = []
    incident_ids: list[str] = []
    rule_ids: list[str] = []
    families: list[str] = []
    param_jsons: list[str] = []
    orig_jsons: list[str] = []
    confidences: list[float] = []
    reasons: list[str] = []

    for r in records:
        record_ids.append(str(r.get("record_id", "")))
        producer_keys.append(
            str(r.get("_producer_key", r.get("app_version") or r.get("device_id") or "__global__"))
        )
        outcomes.append(str(r.get("_outcome", default_outcome)))
        payloads.append(dumps(r, separators=(",", ":"), default=str))
        incident_ids.append(str(r.get("incident_id", "")))
        rule_ids.append(str(r.get("rule_id", "")))
        families.append(str(r.get("family", "")))
        param_jsons.append(str(r.get("parameter_json", "{}")))
        orig_jsons.append(str(r.get("original_values_json", "{}")))
        confidences.append(float(r.get("confidence", 0.0)))
        reasons.append(str(r.get("reason", "")))

    return pa.Table.from_pydict(
        {
            "record_id": record_ids,
            "producer_key": producer_keys,
            "outcome": outcomes,
            "payload_json": payloads,
            "incident_id": incident_ids,
            "rule_id": rule_ids,
            "family": families,
            "parameter_json": param_jsons,
            "original_values_json": orig_jsons,
            "confidence": confidences,
            "reason": reasons,
        },
        schema=_ARROW_SCHEMA,
    )


class StreamSink(ABC):
    """Interface for idempotent window batch commits (Iceberg or in-memory test sink)."""

    @abstractmethod
    def write_window_batch(self, outputs: list[WindowOutput]) -> dict[str, int]:
        """Commit one or more WindowOutput batches atomically/idempotently on record_id."""


@dataclass
class InMemorySink(StreamSink):
    """Fast idempotent in-memory sink for offline CI unit tests."""

    tables: dict[str, dict[str, dict[str, Any]]] = field(
        default_factory=lambda: {"raw": {}, "clean": {}, "healed": {}, "quarantine": {}}
    )
    commits: int = 0

    def write_window_batch(self, outputs: list[WindowOutput]) -> dict[str, int]:
        counts = {"raw": 0, "clean": 0, "healed": 0, "quarantine": 0}
        for out in outputs:
            for kind, recs in (
                ("raw", out.raw_records),
                ("clean", out.clean_records),
                ("healed", out.healed_records),
                ("quarantine", out.quarantine_records),
            ):
                bucket = self.tables[kind]
                for rec in recs:
                    rid = str(rec.get("record_id", ""))
                    if rid not in bucket:
                        bucket[rid] = dict(rec)
                        counts[kind] += 1
        self.commits += 1
        return counts


def ensure_s3_bucket(cfg: S3IcebergConfig) -> None:
    """Create the configured SeaweedFS S3 bucket if it does not already exist (path-style)."""
    import botocore.session
    from botocore.config import Config
    from botocore.exceptions import ClientError

    session = botocore.session.get_session()
    client = session.create_client(
        "s3",
        endpoint_url=cfg.s3_endpoint,
        aws_access_key_id=cfg.s3_access_key,
        aws_secret_access_key=cfg.s3_secret_key,
        region_name=cfg.s3_region,
        config=Config(s3={"addressing_style": "path"}),
    )
    try:
        client.head_bucket(Bucket=cfg.s3_bucket)
    except ClientError:
        client.create_bucket(Bucket=cfg.s3_bucket)


class IcebergS3Sink(StreamSink):
    """Apache Iceberg sink backed by Postgres SQL catalog + SeaweedFS path-style S3."""

    TABLE_NAMES = ("raw", "clean", "healed", "quarantine")

    def __init__(self, cfg: S3IcebergConfig) -> None:
        from pyiceberg.catalog.sql import SqlCatalog

        self.cfg = cfg
        ensure_s3_bucket(cfg)
        warehouse = f"s3://{cfg.s3_bucket}/iceberg"
        self.catalog = SqlCatalog(
            "driftdoctor",
            **{
                "uri": cfg.postgres_uri,
                "warehouse": warehouse,
                "s3.endpoint": cfg.s3_endpoint,
                "s3.access-key-id": cfg.s3_access_key,
                "s3.secret-access-key": cfg.s3_secret_key,
                "s3.region": cfg.s3_region,
                "s3.path-style-access": "true",
            },
        )
        self.catalog.create_namespace_if_not_exists(cfg.namespace)
        self._tables: dict[str, Any] = {}
        self._seen_ids: dict[str, set[str]] = {}
        for name in self.TABLE_NAMES:
            ident = f"{cfg.namespace}.{name}"
            if self.catalog.table_exists(ident):
                tbl = self.catalog.load_table(ident)
                # Load existing record_ids for idempotent deduplication across restarts.
                try:
                    existing = tbl.scan(selected_fields=("record_id",)).to_arrow()["record_id"]
                    self._seen_ids[name] = {str(x) for x in existing.to_pylist()}
                except Exception:
                    self._seen_ids[name] = set()
            else:
                tbl = self.catalog.create_table(ident, schema=_ARROW_SCHEMA)
                self._seen_ids[name] = set()
            self._tables[name] = tbl

    def write_window_batch(self, outputs: list[WindowOutput]) -> dict[str, int]:
        counts = {"raw": 0, "clean": 0, "healed": 0, "quarantine": 0}
        grouped: dict[str, list[dict[str, Any]]] = {name: [] for name in self.TABLE_NAMES}

        for out in outputs:
            for name, recs in (
                ("raw", out.raw_records),
                ("clean", out.clean_records),
                ("healed", out.healed_records),
                ("quarantine", out.quarantine_records),
            ):
                seen = self._seen_ids[name]
                for rec in recs:
                    rid = str(rec.get("record_id", ""))
                    if rid and rid not in seen:
                        grouped[name].append(rec)
                        seen.add(rid)

        for name in self.TABLE_NAMES:
            batch = grouped[name]
            if not batch:
                continue
            arrow_tbl = _records_to_arrow(batch, table_kind=name)
            self._tables[name].append(arrow_tbl)
            counts[name] = len(batch)
        return counts

    def read_table_records(self, name: str) -> list[dict[str, Any]]:
        """Read back all rows from an Iceberg table (useful for verification & rollback)."""
        if name not in self._tables:
            raise ValueError(f"Unknown table '{name}'; expected {self.TABLE_NAMES}")
        tbl = self.catalog.load_table(f"{self.cfg.namespace}.{name}")
        return tbl.scan().to_arrow().to_pylist()

    def current_snapshot_id(self, name: str) -> int | None:
        """Return current Iceberg snapshot ID for `name` (or None if empty)."""
        if name not in self._tables:
            raise ValueError(f"Unknown table '{name}'; expected {self.TABLE_NAMES}")
        tbl = self.catalog.load_table(f"{self.cfg.namespace}.{name}")
        snap = tbl.current_snapshot()
        return int(snap.snapshot_id) if snap is not None else None

    def overwrite_table_records(self, name: str, records: list[dict[str, Any]]) -> None:
        """Atomically overwrite an Iceberg table (used by rule-scoped rollback)."""
        if name not in self._tables:
            raise ValueError(f"Unknown table '{name}'; expected {self.TABLE_NAMES}")
        tbl = self.catalog.load_table(f"{self.cfg.namespace}.{name}")
        arrow_tbl = _records_to_arrow(records, table_kind=name)
        tbl.overwrite(arrow_tbl)
        self._tables[name] = tbl
        self._seen_ids[name] = {str(r.get("record_id", "")) for r in records if r.get("record_id")}

    def rollback_table_to_snapshot(self, name: str, snapshot_id: int) -> None:
        """EMERGENCY ONLY: roll back an entire Iceberg table to `snapshot_id`."""
        if name not in self._tables:
            raise ValueError(f"Unknown table '{name}'; expected {self.TABLE_NAMES}")
        tbl = self.catalog.load_table(f"{self.cfg.namespace}.{name}")
        tbl.manage_snapshots().set_current_snapshot(int(snapshot_id)).commit()
        self._tables[name] = self.catalog.load_table(f"{self.cfg.namespace}.{name}")
        try:
            existing = (
                self._tables[name].scan(selected_fields=("record_id",)).to_arrow()["record_id"]
            )
            self._seen_ids[name] = {str(x) for x in existing.to_pylist()}
        except Exception:
            self._seen_ids[name] = set()
