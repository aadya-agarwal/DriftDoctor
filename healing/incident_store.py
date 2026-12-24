"""Postgres incident and audit-log writer (reuses Phase 0 init.sql schema).

Phase 4a.1: keeps a persistent connection and writes incidents + audit_log using
batched `executemany` inside a single transaction per flush.
"""

from __future__ import annotations

import json
import os
from typing import Any


def build_postgres_conninfo() -> str:
    pg_user = os.getenv("POSTGRES_USER", "driftdoctor")
    pg_pass = os.getenv("POSTGRES_PASSWORD", "driftdoctor")
    pg_host = os.getenv("POSTGRES_HOST", "localhost")
    pg_port = os.getenv("POSTGRES_PORT", "5432")
    pg_db = os.getenv("POSTGRES_DB", "driftdoctor")
    return f"postgresql://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}"


class PostgresIncidentStore:
    """Persist detected incidents and audit entries into Postgres (idempotent on incident_id)."""

    def __init__(self, conninfo: str | None = None) -> None:
        self.conninfo = conninfo or build_postgres_conninfo()
        self._conn: Any | None = None

    def _get_conn(self) -> Any:
        import psycopg

        if self._conn is None or self._conn.closed:
            self._conn = psycopg.connect(self.conninfo)
        return self._conn

    def close(self) -> None:
        if self._conn is not None and not self._conn.closed:
            self._conn.close()
        self._conn = None

    def record_incidents(self, incidents: list[dict[str, Any]]) -> int:
        if not incidents:
            return 0
        inc_rows = [
            (
                str(inc["incident_id"]),
                str(inc["column_name"]),
                inc.get("producer_id"),
                str(inc.get("status", "open")),
                inc.get("family"),
                json.dumps(inc.get("parameter") or {}, separators=(",", ":")),
                float(inc.get("confidence", 0.0)),
                inc.get("verdict"),
                json.dumps(inc.get("evidence") or {}, separators=(",", ":")),
            )
            for inc in incidents
        ]
        audit_rows = [
            (
                str(inc["incident_id"]),
                f"verdict:{inc.get('verdict', 'unknown')}",
                "driftdoctor-stream",
                json.dumps(
                    {
                        "family": inc.get("family"),
                        "parameter": inc.get("parameter"),
                        "confidence": inc.get("confidence"),
                        "bug_likelihood": inc.get("bug_likelihood"),
                    },
                    separators=(",", ":"),
                ),
            )
            for inc in incidents
        ]

        try:
            conn = self._get_conn()
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO incidents (
                        incident_id, column_name, producer_id, status,
                        family, parameter, confidence, verdict, evidence
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb)
                    ON CONFLICT (incident_id) DO NOTHING
                    """,
                    inc_rows,
                )
                cur.executemany(
                    """
                    INSERT INTO audit_log (incident_id, action, actor, details)
                    VALUES (%s, %s, %s, %s::jsonb)
                    """,
                    audit_rows,
                )
            conn.commit()
        except Exception:
            # Drop stale connection and retry once on transient disconnect.
            self.close()
            conn = self._get_conn()
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO incidents (
                        incident_id, column_name, producer_id, status,
                        family, parameter, confidence, verdict, evidence
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb)
                    ON CONFLICT (incident_id) DO NOTHING
                    """,
                    inc_rows,
                )
                cur.executemany(
                    """
                    INSERT INTO audit_log (incident_id, action, actor, details)
                    VALUES (%s, %s, %s, %s::jsonb)
                    """,
                    audit_rows,
                )
            conn.commit()
        return len(inc_rows)
