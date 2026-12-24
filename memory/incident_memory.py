"""Incident memory and recurrence detection (R11).

Stores historical incident signatures (dataset, column, semantic_type, family, params,
producer_id, verdict, resolution) and matches incoming incidents against past ones to
flag recurring bugs and surface prior resolutions/overrides.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class IncidentSignature:
    """Normalized signature of a past incident used for recurrence matching (R11)."""

    incident_id: str
    dataset: str
    column_name: str
    producer_id: str
    semantic_type: str
    family: str
    params: dict[str, Any]
    verdict: str
    resolution: str = "open"
    rule_id: str | None = None
    event_ts_s: float = 0.0
    notes: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RecurrenceMatch:
    """Prior incident matched against an incoming drift incident."""

    prior: IncidentSignature
    match_level: str  # "exact", "same_column_family", or "same_semantic_family"
    similarity_score: float


def _params_close(p1: dict[str, Any], p2: dict[str, Any]) -> bool:
    if not p1 and not p2:
        return True
    if set(p1.keys()) != set(p2.keys()):
        return False
    for k, v1 in p1.items():
        v2 = p2[k]
        if isinstance(v1, (int, float)) and isinstance(v2, (int, float)):
            if abs(float(v1) - float(v2)) > max(1e-6, 0.05 * abs(float(v2))):
                return False
        elif str(v1) != str(v2):
            return False
    return True


class IncidentMemory:
    """In-memory + optional Postgres-backed incident signature store (R11)."""

    def __init__(self, *, postgres_conninfo: str | None = None) -> None:
        self.postgres_conninfo = postgres_conninfo
        self._records: list[IncidentSignature] = []

    def record(self, sig: IncidentSignature) -> None:
        self._records.append(sig)

    def record_from_incident(
        self,
        incident: dict[str, Any],
        *,
        dataset: str,
        semantic_type: str = "unknown",
        resolution: str = "open",
        event_ts_s: float = 0.0,
    ) -> IncidentSignature:
        ev = incident.get("evidence") or {}
        sig = IncidentSignature(
            incident_id=str(incident["incident_id"]),
            dataset=dataset,
            column_name=str(incident["column_name"]),
            producer_id=str(incident.get("producer_id") or "__global__"),
            semantic_type=semantic_type,
            family=str(incident.get("family") or "unknown"),
            params=dict(incident.get("parameter") or {}),
            verdict=str(incident.get("verdict") or "quarantine"),
            resolution=resolution,
            rule_id=str(ev.get("rule_id")) if ev.get("rule_id") else None,
            event_ts_s=event_ts_s,
        )
        self.record(sig)
        return sig

    def find_matches(
        self,
        *,
        dataset: str,
        column_name: str,
        family: str,
        params: dict[str, Any] | None = None,
        producer_id: str | None = None,
        semantic_type: str = "unknown",
        limit: int = 5,
    ) -> list[RecurrenceMatch]:
        """Return nearest matching past incidents ranked by similarity."""
        q_params = params or {}
        matches: list[RecurrenceMatch] = []
        for prior in self._records:
            if prior.family != family:
                continue
            same_ds = prior.dataset == dataset
            same_col = prior.column_name == column_name
            same_prod = producer_id is not None and prior.producer_id == producer_id
            same_params = _params_close(prior.params, q_params)
            same_sem = semantic_type != "unknown" and prior.semantic_type == semantic_type

            if same_ds and same_col and same_params and same_prod:
                matches.append(RecurrenceMatch(prior, "exact", 1.0))
            elif same_ds and same_col and same_params:
                matches.append(RecurrenceMatch(prior, "exact", 0.92))
            elif same_ds and same_col:
                matches.append(RecurrenceMatch(prior, "same_column_family", 0.78))
            elif same_sem:
                matches.append(RecurrenceMatch(prior, "same_semantic_family", 0.55))

        matches.sort(key=lambda m: (m.similarity_score, m.prior.event_ts_s), reverse=True)
        return matches[:limit]

    def load_from_postgres(self, *, dataset: str = "unknown") -> int:
        """Warm in-memory recurrence index from historical Postgres `incidents` rows."""
        if not self.postgres_conninfo:
            return 0
        import psycopg

        loaded = 0
        with psycopg.connect(self.postgres_conninfo) as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT incident_id, column_name, producer_id, status,
                       family, parameter, verdict, evidence
                FROM incidents
                ORDER BY created_at DESC
                LIMIT 500
                """
            )
            for row in cur.fetchall():
                inc_id, col, prod, status, fam, params_raw, verdict, ev_raw = row
                params = (
                    json.loads(params_raw) if isinstance(params_raw, str) else (params_raw or {})
                )
                ev = json.loads(ev_raw) if isinstance(ev_raw, str) else (ev_raw or {})
                self.record(
                    IncidentSignature(
                        incident_id=str(inc_id),
                        dataset=dataset,
                        column_name=str(col),
                        producer_id=str(prod or "__global__"),
                        semantic_type=str(ev.get("semantic_type", "unknown")),
                        family=str(fam or "unknown"),
                        params=dict(params),
                        verdict=str(verdict or "quarantine"),
                        resolution=str(status or "open"),
                        rule_id=str(ev.get("rule_id")) if ev.get("rule_id") else None,
                    )
                )
                loaded += 1
        return loaded

    def __len__(self) -> int:
        return len(self._records)
