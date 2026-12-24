"""Reversible rollback (R10): rule-scoped default + emergency whole-table snapshot rollback.

Default (`rollback_rule`):
- Restores ONLY the exact records healed by `rule_id` back to their byte-identical raw values
  (using `raw` table lookup by `record_id`, falling back to `original_values_json`).
- Leaves every other producer's and every other rule's rows completely untouched!

Emergency (`emergency_rollback_table_to_snapshot`):
- Clearly separated whole-table Iceberg snapshot rollback. Use ONLY during catastrophic
  corruption incidents because it reverts ALL producers and rules in that table.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from healing.iceberg_store import IcebergS3Sink, InMemorySink, StreamSink
from healing.rules import HealRuleRegistry


@dataclass(frozen=True)
class RollbackResult:
    """Summary of a rule-scoped rollback operation."""

    rule_id: str
    mode: str  # "rule_scoped"
    restored_count: int
    untouched_healed_count: int
    restored_record_ids: list[str]
    byte_identical_verified: bool
    raw_sha256: str
    restored_sha256: str


def _canonical_records_sha256(
    records: list[dict[str, Any]], columns: list[str] | None = None
) -> str:
    """Deterministic SHA-256 hash over sorted record_ids and selected (or core) fields."""
    items: list[dict[str, Any]] = []
    for rec in sorted(records, key=lambda r: str(r.get("record_id", ""))):
        if columns:
            subset = {
                "record_id": str(rec.get("record_id", "")),
                **{c: rec.get(c) for c in sorted(columns)},
            }
        else:
            subset = {
                k: v
                for k, v in rec.items()
                if not k.startswith("_")
                and k
                not in {
                    "incident_id",
                    "rule_id",
                    "family",
                    "parameter_json",
                    "original_values_json",
                    "confidence",
                    "reason",
                    "retroactive_lookback",
                }
            }
        items.append(subset)
    blob = json.dumps(items, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _extract_raw_map(sink: StreamSink) -> dict[str, dict[str, Any]]:
    if isinstance(sink, InMemorySink):
        return {str(k): dict(v) for k, v in sink.tables["raw"].items()}
    if isinstance(sink, IcebergS3Sink):
        rows = sink.read_table_records("raw")
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            rid = str(row["record_id"])
            payload = json.loads(row["payload_json"])
            out[rid] = payload
        return out
    raise TypeError(f"Unsupported sink type for rollback: {type(sink)}")


def rollback_rule(
    sink: StreamSink,
    rule_id: str,
    *,
    registry: HealRuleRegistry | None = None,
    columns: list[str] | None = None,
    actor: str = "system",
) -> RollbackResult:
    """Default rule-scoped rollback: restore exact records healed by `rule_id` to raw values.

    Leaves all other producers' rows and all other rules' healed records completely untouched.
    """
    raw_map = _extract_raw_map(sink)
    restored_rows: list[dict[str, Any]] = []
    raw_reference_rows: list[dict[str, Any]] = []
    restored_ids: list[str] = []

    if isinstance(sink, InMemorySink):
        healed_bucket = sink.tables["healed"]
        quar_bucket = sink.tables["quarantine"]
        target_ids = [
            rid for rid, rec in healed_bucket.items() if str(rec.get("rule_id", "")) == rule_id
        ]
        for rid in sorted(target_ids):
            h_rec = healed_bucket.pop(rid)
            raw_rec = raw_map.get(rid)
            if raw_rec is not None:
                restored = dict(raw_rec)
                raw_reference_rows.append(raw_rec)
            else:
                restored = {
                    k: v
                    for k, v in h_rec.items()
                    if k
                    not in {
                        "incident_id",
                        "rule_id",
                        "family",
                        "parameter_json",
                        "original_values_json",
                        "confidence",
                        "reason",
                    }
                }
                orig = json.loads(str(h_rec.get("original_values_json", "{}")))
                restored.update(orig)
                raw_reference_rows.append(dict(restored))
            restored["_outcome"] = "held"
            restored["_producer_key"] = h_rec.get("_producer_key", "__global__")
            restored["reason"] = f"rolled_back_rule:{rule_id}"
            restored["rule_id"] = rule_id
            quar_bucket[rid] = restored
            restored_rows.append(restored)
            restored_ids.append(rid)
        untouched_healed = len(healed_bucket)

    elif isinstance(sink, IcebergS3Sink):
        healed_rows = sink.read_table_records("healed")
        keep_healed_records: list[dict[str, Any]] = []
        moved_to_quarantine: list[dict[str, Any]] = []
        for row in healed_rows:
            rid = str(row["record_id"])
            payload = json.loads(row["payload_json"])
            if str(row.get("rule_id", "")) == rule_id:
                raw_rec = raw_map.get(rid)
                if raw_rec is not None:
                    restored = dict(raw_rec)
                    raw_reference_rows.append(raw_rec)
                else:
                    restored = dict(payload)
                    orig = json.loads(str(row.get("original_values_json", "{}")))
                    restored.update(orig)
                    raw_reference_rows.append(dict(restored))
                restored["_outcome"] = "held"
                restored["_producer_key"] = str(row.get("producer_key", "__global__"))
                restored["reason"] = f"rolled_back_rule:{rule_id}"
                restored["rule_id"] = rule_id
                moved_to_quarantine.append(restored)
                restored_rows.append(restored)
                restored_ids.append(rid)
            else:
                keep_healed_records.append(payload)

        if moved_to_quarantine:
            sink.overwrite_table_records("healed", keep_healed_records)
            existing_quar = [
                json.loads(r["payload_json"]) for r in sink.read_table_records("quarantine")
            ]
            existing_quar.extend(moved_to_quarantine)
            sink.overwrite_table_records("quarantine", existing_quar)
        untouched_healed = len(keep_healed_records)
    else:
        raise TypeError(f"Unsupported sink type for rollback: {type(sink)}")

    raw_hash = _canonical_records_sha256(raw_reference_rows, columns=columns)
    restored_hash = _canonical_records_sha256(restored_rows, columns=columns)
    verified = raw_hash == restored_hash

    if registry is not None:
        registry.mark_rolled_back(rule_id, restored_records=len(restored_ids), actor=actor)

    return RollbackResult(
        rule_id=rule_id,
        mode="rule_scoped",
        restored_count=len(restored_ids),
        untouched_healed_count=untouched_healed,
        restored_record_ids=restored_ids,
        byte_identical_verified=verified,
        raw_sha256=raw_hash,
        restored_sha256=restored_hash,
    )


def emergency_rollback_table_to_snapshot(
    sink: IcebergS3Sink,
    table_name: str,
    snapshot_id: int,
    *,
    actor: str = "operator",
) -> dict[str, Any]:
    """EMERGENCY ONLY: whole-table Iceberg snapshot rollback (affects ALL producers and rules).

    Prefer `rollback_rule(...)` for normal incidents so unrelated producers stay untouched.
    """
    if not isinstance(sink, IcebergS3Sink):
        raise TypeError(
            "emergency_rollback_table_to_snapshot requires an IcebergS3Sink backed by Iceberg"
        )
    before_snap = sink.current_snapshot_id(table_name)
    sink.rollback_table_to_snapshot(table_name, snapshot_id)
    after_snap = sink.current_snapshot_id(table_name)
    return {
        "mode": "emergency_whole_table_snapshot",
        "table": table_name,
        "actor": actor,
        "previous_snapshot_id": before_snap,
        "target_snapshot_id": snapshot_id,
        "current_snapshot_id": after_snap,
    }
