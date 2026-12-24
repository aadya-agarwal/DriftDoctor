"""Versioned healing rules, TTL expiry, blast-radius caps, and shadow-check continuity.

Clock semantics (explicit & configurable):
- `clock_mode="event_time"` (DEFAULT): TTL expiry and rolling blast-radius windows are
  evaluated against record event timestamps (`event_ts`, epoch seconds). Required for
  deterministic offline/accelerated replay of historical datasets.
- `clock_mode="wall_time"`: evaluated against `time.time()` for live production streams.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from core.detect import relative_wasserstein
from core.families import FAMILY_BY_NAME
from core.types import Profile

ClockMode = Literal["event_time", "wall_time"]
RuleStatus = Literal["proposed", "active", "paused", "suspended", "expired", "rolled_back"]


@dataclass
class VersionedHealRule:
    """Mutable stateful metadata for a versioned, reversible healing rule."""

    rule_id: str
    version: int
    column_names: list[str]
    producer_ids: list[str]
    family: str
    params: dict[str, Any]
    confidence: float
    status: RuleStatus = "active"
    clock_mode: ClockMode = "event_time"
    created_at_s: float = 0.0
    ttl_seconds: float = 86_400.0
    expires_at_s: float = 86_400.0
    max_records_cap: int = 100_000
    blast_window_seconds: float = 3_600.0
    records_healed_total: int = 0
    window_healed_events: list[tuple[float, int]] = field(default_factory=list)
    pre_snapshot_id: int | None = None
    incident_id: str | None = None
    status_reason: str = ""

    def resolve_now(self, event_ts_s: float | None = None) -> float:
        """Return current timestamp according to the rule's configured `clock_mode`."""
        if self.clock_mode == "wall_time":
            return time.time()
        return float(event_ts_s) if event_ts_s is not None else self.created_at_s


@dataclass(frozen=True)
class ShadowCheckResult:
    """Outcome of testing whether an active rule's inverse still restores incoming data."""

    still_corrupted: bool
    d_raw: float
    d_inverse: float
    improvement: float
    reason: str


def shadow_check_rule(
    rule: VersionedHealRule,
    ref_profile: Profile,
    col_values: np.ndarray,
    *,
    min_raw_dist: float = 0.35,
    min_improvement: float = 0.25,
    max_inv_ratio: float = 0.65,
) -> ShadowCheckResult:
    """Verify incoming data STILL matches the rule's corruption before applying its inverse.

    Returns `still_corrupted=False` if the producer returned to normal (or shifted elsewhere)
    so the caller automatically suspends the rule instead of corrupting healthy records.
    """
    arr = np.asarray(col_values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    if len(arr) < 5:
        return ShadowCheckResult(False, 0.0, 0.0, 0.0, "insufficient_samples")

    fam = FAMILY_BY_NAME.get(rule.family)
    if fam is None or not fam.invertible:
        return ShadowCheckResult(False, 0.0, 0.0, 0.0, f"non_invertible_family:{rule.family}")

    ref_sorted = (
        ref_profile.sample_sorted
        if len(ref_profile.sample_sorted) > 0
        else np.sort(ref_profile.sample_values)
    )
    ref_scale = ref_profile.ref_scale if ref_profile.ref_scale > 0 else None
    d_raw = relative_wasserstein(ref_sorted, arr, ref_scale=ref_scale, ref_sorted=ref_sorted)
    if d_raw < min_raw_dist:
        return ShadowCheckResult(
            still_corrupted=False,
            d_raw=d_raw,
            d_inverse=d_raw,
            improvement=0.0,
            reason=f"producer_returned_to_normal (d_raw={d_raw:.3f} < {min_raw_dist:.2f})",
        )

    inv = fam.inverse(arr, rule.params)
    d_inv = relative_wasserstein(ref_sorted, inv, ref_scale=ref_scale, ref_sorted=ref_sorted)
    improvement = d_raw - d_inv
    # Inverse must substantially outperform leaving the data untouched AND land closer to ref.
    if improvement >= min_improvement and d_inv < d_raw * max_inv_ratio:
        return ShadowCheckResult(
            still_corrupted=True,
            d_raw=d_raw,
            d_inverse=d_inv,
            improvement=improvement,
            reason="corrupted_pattern_confirmed",
        )
    return ShadowCheckResult(
        still_corrupted=False,
        d_raw=d_raw,
        d_inverse=d_inv,
        improvement=improvement,
        reason=(
            f"inverse_no_longer_improves (d_raw={d_raw:.3f}, d_inv={d_inv:.3f}, "
            f"improvement={improvement:.3f})"
        ),
    )


class HealRuleRegistry:
    """Versioned heal-rule store with TTL expiry, blast-radius caps, and audit trail."""

    def __init__(
        self,
        *,
        clock_mode: ClockMode = "event_time",
        default_ttl_seconds: float = 86_400.0,
        default_max_records_cap: int = 100_000,
        default_blast_window_seconds: float = 3_600.0,
        postgres_conninfo: str | None = None,
    ) -> None:
        self.clock_mode: ClockMode = clock_mode
        self.default_ttl_seconds = default_ttl_seconds
        self.default_max_records_cap = default_max_records_cap
        self.default_blast_window_seconds = default_blast_window_seconds
        self.postgres_conninfo = postgres_conninfo
        self.rules: dict[str, VersionedHealRule] = {}
        self._active_key_to_rule_id: dict[tuple[str, str], str] = {}
        self._key_versions: dict[tuple[str, str], int] = {}
        self.audit_events: list[dict[str, Any]] = []

    def _log(
        self,
        rule: VersionedHealRule,
        action: str,
        *,
        actor: str = "driftdoctor",
        details: dict[str, Any] | None = None,
    ) -> None:
        self.audit_events.append(
            {
                "rule_id": rule.rule_id,
                "incident_id": rule.incident_id,
                "version": rule.version,
                "action": action,
                "actor": actor,
                "clock_mode": rule.clock_mode,
                "details": dict(details or {}),
            }
        )

    def register_rule(
        self,
        *,
        column_names: list[str],
        producer_ids: list[str],
        family: str,
        params: dict[str, Any],
        confidence: float,
        incident_id: str | None = None,
        now_event_ts_s: float | None = None,
        ttl_seconds: float | None = None,
        max_records_cap: int | None = None,
        blast_window_seconds: float | None = None,
        pre_snapshot_id: int | None = None,
        status: RuleStatus = "active",
    ) -> VersionedHealRule:
        """Create a new versioned rule (incrementing version for same column/producer key)."""
        primary_col = column_names[0]
        primary_prod = producer_ids[0] if producer_ids else "__global__"
        key = (primary_col, primary_prod)
        version = self._key_versions.get(key, 0) + 1
        self._key_versions[key] = version

        # Supersede prior active rule on the same key.
        prev_id = self._active_key_to_rule_id.get(key)
        if prev_id and prev_id in self.rules and self.rules[prev_id].status == "active":
            self.rules[prev_id].status = "suspended"
            self.rules[prev_id].status_reason = f"superseded_by_v{version}"
            self._log(self.rules[prev_id], "rule_superseded", details={"new_version": version})

        ttl = self.default_ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        created = time.time() if self.clock_mode == "wall_time" else float(now_event_ts_s or 0.0)
        rule_id = f"rule-{primary_prod}-{primary_col}-v{version}-{uuid.uuid4().hex[:6]}"
        rule = VersionedHealRule(
            rule_id=rule_id,
            version=version,
            column_names=list(column_names),
            producer_ids=list(producer_ids),
            family=family,
            params=dict(params),
            confidence=float(confidence),
            status=status,
            clock_mode=self.clock_mode,
            created_at_s=created,
            ttl_seconds=ttl,
            expires_at_s=created + ttl,
            max_records_cap=(
                self.default_max_records_cap if max_records_cap is None else int(max_records_cap)
            ),
            blast_window_seconds=(
                self.default_blast_window_seconds
                if blast_window_seconds is None
                else float(blast_window_seconds)
            ),
            pre_snapshot_id=pre_snapshot_id,
            incident_id=incident_id,
        )
        self.rules[rule_id] = rule
        if status == "active":
            self._active_key_to_rule_id[key] = rule_id
        self._log(
            rule,
            "rule_registered",
            details={
                "family": family,
                "params": params,
                "status": status,
                "expires_at_s": rule.expires_at_s,
                "max_records_cap": rule.max_records_cap,
            },
        )
        return rule

    def get_active_rule(self, column: str, producer_id: str) -> VersionedHealRule | None:
        rule_id = self._active_key_to_rule_id.get((column, producer_id))
        if not rule_id:
            return None
        rule = self.rules.get(rule_id)
        if rule is None or rule.status != "active":
            return None
        return rule

    def check_eligible(
        self,
        rule: VersionedHealRule,
        *,
        event_ts_s: float | None = None,
        n_records: int = 0,
    ) -> tuple[bool, str]:
        """Enforce rule status, TTL expiry, and rolling blast-radius cap."""
        if rule.status != "active":
            return False, f"rule_not_active:{rule.status}"

        now_s = rule.resolve_now(event_ts_s)
        if rule.ttl_seconds > 0 and now_s >= rule.expires_at_s:
            rule.status = "expired"
            rule.status_reason = (
                f"ttl_expired ({rule.clock_mode}: {now_s:.0f} >= {rule.expires_at_s:.0f})"
            )
            self._log(
                rule,
                "rule_expired",
                details={"now_s": now_s, "expires_at_s": rule.expires_at_s},
            )
            return False, "rule_expired"

        # Prune stale blast-radius entries outside rolling window.
        cutoff = now_s - rule.blast_window_seconds
        rule.window_healed_events = [
            (ts, cnt) for ts, cnt in rule.window_healed_events if ts >= cutoff
        ]
        recent_healed = sum(cnt for _, cnt in rule.window_healed_events)
        if (
            rule.records_healed_total + n_records > rule.max_records_cap
            or recent_healed + n_records > rule.max_records_cap
        ):
            rule.status = "paused"
            rule.status_reason = (
                f"blast_radius_cap_exceeded ({rule.records_healed_total + n_records} > "
                f"{rule.max_records_cap}, clock={rule.clock_mode})"
            )
            self._log(
                rule,
                "rule_paused_blast_radius",
                details={
                    "records_healed_total": rule.records_healed_total,
                    "recent_healed": recent_healed,
                    "requested": n_records,
                    "cap": rule.max_records_cap,
                },
            )
            return False, "blast_radius_cap_exceeded"
        return True, "eligible"

    def record_healed(
        self,
        rule: VersionedHealRule,
        n_records: int,
        *,
        event_ts_s: float | None = None,
    ) -> None:
        if n_records <= 0:
            return
        now_s = rule.resolve_now(event_ts_s)
        rule.records_healed_total += int(n_records)
        rule.window_healed_events.append((now_s, int(n_records)))

    def suspend_rule(self, rule: VersionedHealRule, *, reason: str) -> None:
        rule.status = "suspended"
        rule.status_reason = reason
        key = (
            rule.column_names[0],
            rule.producer_ids[0] if rule.producer_ids else "__global__",
        )
        if self._active_key_to_rule_id.get(key) == rule.rule_id:
            del self._active_key_to_rule_id[key]
        self._log(rule, "rule_suspended", details={"reason": reason})

    def mark_rolled_back(
        self,
        rule_id: str,
        *,
        restored_records: int,
        actor: str = "system",
    ) -> None:
        rule = self.rules.get(rule_id)
        if rule is None:
            return
        rule.status = "rolled_back"
        rule.status_reason = f"rolled_back:{restored_records}_records"
        key = (
            rule.column_names[0],
            rule.producer_ids[0] if rule.producer_ids else "__global__",
        )
        if self._active_key_to_rule_id.get(key) == rule_id:
            del self._active_key_to_rule_id[key]
        self._log(
            rule,
            "rule_rolled_back",
            actor=actor,
            details={"restored_records": restored_records},
        )

    def persist_rule_to_postgres(self, rule: VersionedHealRule) -> None:
        """Persist rule state into Postgres `heal_rules` (schema-safe extension)."""
        if not self.postgres_conninfo:
            return
        import psycopg

        with psycopg.connect(self.postgres_conninfo) as conn, conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO heal_rules (
                    rule_id, version, column_name, producer_id,
                    family, parameter, status
                )
                VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s)
                ON CONFLICT (rule_id) DO UPDATE SET
                    status = EXCLUDED.status,
                    parameter = EXCLUDED.parameter
                """,
                (
                    rule.rule_id,
                    rule.version,
                    rule.column_names[0],
                    rule.producer_ids[0] if rule.producer_ids else None,
                    rule.family,
                    json.dumps(rule.params, sort_keys=True),
                    rule.status,
                ),
            )
            conn.commit()
