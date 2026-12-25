"""Producer-keyed stateful streaming operator shared by Python runner and PyFlink job.

Phase 4a upgrades:
1. Hot-path performance: incremental profile updates, cached reference DataFrames/sorted
   arrays/MADs, skipping redundant `attribute_drift` when already keyed by producer.
2. Clean-table leakage fix: 1-window lookback hold buffer (`pending_window`) + in-window
   change-point split + conservative headerless quarantine band (`[0.08, 0.85]`).
3. Cold-start shared cohort priors (R2 poison-proof): robust median/MAD baseline pooled
   ONLY from clean windows; applied during cold start only for large, decisive shifts
   (`scale_pow10`, `timestamp_unit`, `affine_unit`, `lat_lon_swap`).
4. Delay & latency tracking: records per-producer detection latency and healthy-to-clean
   lookback buffer delay (median/p95).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pandas as pd

from core.attribute import attribute_drift
from core.detect import calibrate_history_thresholds, detect_window
from core.diagnose import ConfidenceCalibrator, apply_inverse_hypothesis, diagnose_window
from core.profile import build_profile, update_profile_on_accept
from core.rules import DomainRule, load_rules
from core.segment_discovery import SegmentFinding, discover_drifted_segment
from core.thresholds import DEFAULT_THRESHOLDS
from core.types import (
    AttributionResult,
    Hypothesis,
    Profile,
    RecordOutcome,
    ThresholdSpec,
    Verdict,
    VerdictAction,
)
from core.verdict import decide_verdict
from healing.rules import ClockMode, HealRuleRegistry, VersionedHealRule, shadow_check_rule
from memory.incident_memory import IncidentMemory

GLOBAL_PRODUCER_KEY = "__global__"
COHORT_DECISIVE_FAMILIES = frozenset(
    {"scale_pow10", "timestamp_unit", "affine_unit", "lat_lon_swap"}
)


@dataclass(frozen=True)
class StreamConfig:
    """Configuration for the producer-keyed streaming operator."""

    dataset: str
    monitored_columns: list[str]
    event_ts_col: str = "event_ts"
    producer_col: str = "app_version"
    window_records: int = DEFAULT_THRESHOLDS.streaming.window_records
    window_max_seconds: int = DEFAULT_THRESHOLDS.streaming.window_max_seconds
    min_records_on_time_close: int = DEFAULT_THRESHOLDS.streaming.min_records_on_time_close
    warmup_windows: int = DEFAULT_THRESHOLDS.streaming.warmup_windows
    auto_heal_confidence: float = DEFAULT_THRESHOLDS.verdict.auto_heal_confidence
    quarantine_threshold: float = DEFAULT_THRESHOLDS.verdict.quarantine_min_confidence
    paired_columns: dict[str, str] = field(default_factory=dict)
    duration_pairs: dict[str, tuple[str, str]] = field(default_factory=dict)
    never_auto_heal_columns: set[str] = field(default_factory=set)
    allowlisted_events: set[tuple[str, str]] = field(default_factory=set)
    # Phase 4a/4a.1 controls (leakage vs false-hold, cold start, capped lookback).
    enable_lookback: bool = True
    max_lookback_windows: int = DEFAULT_THRESHOLDS.streaming.max_lookback_windows
    max_lookback_delay_seconds: int = DEFAULT_THRESHOLDS.streaming.max_lookback_delay_seconds
    enable_cohort_prior: bool = True
    cohort_min_records: int = DEFAULT_THRESHOLDS.streaming.cohort_min_records
    headerless_ambiguity_band: tuple[float, float] = (
        DEFAULT_THRESHOLDS.attribute.ambiguity_band_low,
        DEFAULT_THRESHOLDS.attribute.ambiguity_band_high,
    )
    # Tuned on dev_phase4 only against BOTH leakage & false-hold.
    changepoint_z_threshold: float = DEFAULT_THRESHOLDS.streaming.changepoint_z_threshold
    changepoint_min_tail: int = DEFAULT_THRESHOLDS.streaming.changepoint_min_tail
    gmm_refit_every_windows: int = DEFAULT_THRESHOLDS.attribute.gmm_refit_every_windows
    # Phase 4b healing safety & extended family controls.
    clock_mode: ClockMode = "event_time"
    rule_ttl_seconds: float = 86_400.0
    rule_max_records_cap: int = 100_000
    rule_blast_window_seconds: float = 3_600.0
    enable_shadow_check_continuity: bool = True
    enable_segment_discovery: bool = True
    include_extended_families: bool = False
    # Phase 5.1: monitor all numeric & categorical columns unless explicitly excluded.
    categorical_columns: set[str] = field(default_factory=set)
    excluded_columns: set[str] = field(
        default_factory=lambda: {"record_id", "app_version", "service", "device_id", "moteid"}
    )


@dataclass
class WindowOutput:
    """Routed output batch produced ONLY after window verdict (+ optional lookback check)."""

    producer_key: str
    window_index: int
    raw_records: list[dict[str, Any]]
    clean_records: list[dict[str, Any]]
    healed_records: list[dict[str, Any]]
    quarantine_records: list[dict[str, Any]]
    incidents: list[dict[str, Any]]
    # Healthy-to-clean delay samples (records & event-time seconds) for lookback overhead reporting.
    clean_delay_records: list[int] = field(default_factory=list)
    clean_delay_seconds: list[int] = field(default_factory=list)
    # Explicit counts across all five R5 outcomes (sum == len(raw_records), zero drops).
    outcome_counts: dict[str, int] = field(
        default_factory=lambda: {o.value: 0 for o in RecordOutcome}
    )


@dataclass
class _PendingWindow:
    """Window t held unrouted until window t+1 closes (for retroactive leakage prevention)."""

    window_index: int
    records: list[dict[str, Any]]
    win_df: pd.DataFrame
    record_status: np.ndarray
    record_meta: list[dict[str, Any]]
    healed_df: pd.DataFrame
    incidents: list[dict[str, Any]]
    emitted_at_global_seq: int
    last_event_ts: int


@dataclass
class ProducerState:
    """Per-producer state holding whole-record buffer, pending lookback, and cached profiles."""

    producer_key: str
    buffer: list[dict[str, Any]] = field(default_factory=list)
    window_index: int = 0
    warmup_records: list[dict[str, Any]] = field(default_factory=list)
    warmup_windows_seen: int = 0
    ref_df: pd.DataFrame | None = None
    history_by_col: dict[str, list[np.ndarray]] = field(default_factory=dict)
    profiles: dict[str, Profile] = field(default_factory=dict)
    thresholds: dict[str, dict[str, ThresholdSpec]] = field(default_factory=dict)
    pending_window: _PendingWindow | None = None
    # Active incident memory for consecutive-window continuity / fast lookup.
    active_col_verdicts: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Active quarantine continuity: keeps matching records held until shadow check clears.
    active_quarantine: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Cached headerless GMM fit metadata per column to avoid repeated BIC refits (Phase 4a.1).
    cached_gmm_state: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Consecutive anomalous illuminance windows seen per column (persistence guard).
    illuminance_streak: dict[str, int] = field(default_factory=dict)
    # Per-producer detection latency tracking.
    first_detection: dict[str, dict[str, Any]] = field(default_factory=dict)
    first_event_ts: int | None = None
    records_processed: int = 0
    gmm_bic_fits: int = 0
    gmm_cache_hits: int = 0

    @property
    def is_warmed_up(self) -> bool:
        return bool(self.profiles)


def _find_changepoint_tail_mask(
    values: np.ndarray,
    ref_profile: Profile,
    *,
    z_thresh: float = 2.8,
    min_tail: int = 3,
    is_log_family: bool = True,
) -> np.ndarray:
    """Detect a sharp step onset inside a window so corrupted tails are NOT routed to clean.

    Scans backward/forward using standardized distance from the clean baseline in log10(|x|)
    space (for scale/unit shifts) and raw robust-z space (for affine/offset/swap shifts).
    Returns boolean mask of rows belonging to the shifted tail (empty if no sharp onset).
    """
    n = len(values)
    if n < min_tail:
        return np.zeros(n, dtype=bool)
    arr = np.asarray(values, dtype=np.float64)
    finite = np.isfinite(arr)

    # Compute per-record deviation score z_i.
    z = np.zeros(n, dtype=np.float64)
    if is_log_family and len(ref_profile.sample_log10_abs) > 0:
        nz = finite & (arr != 0.0)
        if np.any(nz):
            log_x = np.log10(np.abs(arr[nz]))
            z_log = np.abs(log_x - ref_profile.log10_median) / max(ref_profile.log10_mad, 0.05)
            z[nz] = np.maximum(z[nz], z_log)

    if np.any(finite):
        z_raw = np.abs(arr[finite] - ref_profile.median) / max(ref_profile.ref_scale, 1e-6)
        z[finite] = np.maximum(z[finite], z_raw)

    # Vectorized flag of strongly shifted rows.
    flag = (z >= z_thresh).astype(np.int32)
    if int(flag.sum()) < min_tail:
        return np.zeros(n, dtype=bool)

    st = DEFAULT_THRESHOLDS.streaming
    # Fast change-point maximizing (tail_flag_rate - prefix_flag_rate) * sqrt(tail_len).
    csum = np.cumsum(flag)
    total_flags = int(csum[-1])
    # Evaluate candidate split positions cleanly.
    best_cp = -1
    best_score = 0.0
    for cp in range(0, n - min_tail + 1):
        pref_flags = int(csum[cp - 1]) if cp > 0 else 0
        tail_flags = total_flags - pref_flags
        tail_len = n - cp
        tail_rate = tail_flags / tail_len
        pref_rate = (pref_flags / cp) if cp > 0 else 0.0
        if (
            tail_rate >= st.changepoint_tail_rate_min
            and (tail_rate - pref_rate) >= st.changepoint_gap_min
        ):
            score = (tail_rate - pref_rate) * float(np.sqrt(tail_len))
            if score > best_score:
                best_score = score
                best_cp = cp

    if best_cp >= 0:
        mask = np.zeros(n, dtype=bool)
        mask[best_cp:] = True
        return mask
    return np.zeros(n, dtype=bool)


def _find_hypothesis_match_mask(
    col_values: np.ndarray,
    hypothesis: Hypothesis,
    ref_profile: Profile,
    *,
    z_thresh: float = 2.8,
) -> np.ndarray:
    """Identify individual rows in a lookback window that match a newly detected corruption.

    Only marks rows whose own deviation drops drastically under T⁻¹ (or exceeds z_thresh),
    preventing healthy prefix records from being falsely held!
    """
    n = len(col_values)
    if n == 0:
        return np.zeros(0, dtype=bool)
    arr = np.asarray(col_values, dtype=np.float64)
    finite = np.isfinite(arr)

    if hypothesis.family in {"scale_pow10", "fraction_percent", "timestamp_unit"}:
        # Clean vs corrupted log10-distance test (precise, very low false-hold!).
        nz = finite & (arr != 0.0)
        mask = np.zeros(n, dtype=bool)
        if not np.any(nz):
            return mask
        from core.families import FAMILY_BY_NAME

        fam = FAMILY_BY_NAME.get(hypothesis.family)
        if fam is None:
            return mask
        log_orig = np.log10(np.abs(arr[nz]))
        inv_vals = fam.inverse(arr[nz], hypothesis.params)
        inv_nz = np.maximum(np.abs(inv_vals), 1e-12)
        log_inv = np.log10(inv_nz)
        st = DEFAULT_THRESHOLDS.streaming
        d_orig = np.abs(log_orig - ref_profile.log10_median)
        d_inv = np.abs(log_inv - ref_profile.log10_median)
        # Flag row if raw value is far from baseline AND inverse moves it closer.
        flagged = (
            d_orig > max(st.match_log_mad_mult * ref_profile.log10_mad, st.match_log_abs_min)
        ) & (d_inv + st.match_log_inv_improvement < d_orig)
        mask[nz] = flagged
        # For keyed windows where the majority of non-zero rows match the corruption
        # (e.g. discount_pct == 0.0 unchanged by /100), include zeros within the active span.
        if int(flagged.sum()) >= max(3, int(st.match_zero_active_frac * int(nz.sum()))):
            hit_idx = np.flatnonzero(mask)
            if len(hit_idx) > 0:
                start_hit = (
                    0
                    if int(flagged.sum()) >= int(st.match_zero_full_frac * int(nz.sum()))
                    else int(hit_idx[0])
                )
                mask[start_hit:] = True
        return mask

    if hypothesis.family == "affine_unit":
        from core.families import FAMILY_BY_NAME

        fam = FAMILY_BY_NAME.get("affine_unit")
        if fam is None:
            return np.zeros(n, dtype=bool)
        st = DEFAULT_THRESHOLDS.streaming
        inv_vals = fam.inverse(arr, hypothesis.params)
        d_orig = np.abs(arr - ref_profile.median)
        d_inv = np.abs(inv_vals - ref_profile.median)
        mask = (
            finite
            & (
                d_orig
                > max(st.match_affine_scale_mult * ref_profile.ref_scale, st.match_affine_abs_min)
            )
            & (d_inv + st.match_affine_inv_improvement < d_orig)
        )
        return mask

    # Fallback for timezone/swap: sharp tail change-point scan.
    return _find_changepoint_tail_mask(
        arr,
        ref_profile,
        z_thresh=z_thresh,
        min_tail=1,
        is_log_family=False,
    )


class DriftDoctorStreamOperator:
    """Portable, framework-agnostic stateful operator (Python runner + PyFlink adapter)."""

    def __init__(
        self,
        config: StreamConfig,
        *,
        calibrator: ConfidenceCalibrator | None = None,
        domain_rules: list[DomainRule] | None = None,
        rule_registry: HealRuleRegistry | None = None,
        incident_memory: IncidentMemory | None = None,
    ) -> None:
        self.config = config
        self.calibrator = calibrator
        self.domain_rules = domain_rules if domain_rules is not None else load_rules(config.dataset)
        self.rule_registry = (
            rule_registry
            if rule_registry is not None
            else HealRuleRegistry(
                clock_mode=config.clock_mode,
                default_ttl_seconds=config.rule_ttl_seconds,
                default_max_records_cap=config.rule_max_records_cap,
                default_blast_window_seconds=config.rule_blast_window_seconds,
            )
        )
        self.incident_memory = incident_memory if incident_memory is not None else IncidentMemory()
        self.states: dict[str, ProducerState] = {}
        self.all_incidents: list[dict[str, Any]] = []
        self._global_seq: int = 0
        # R2 poison-proof shared cohort baseline across producers (clean windows ONLY!).
        self._cohort_buffers: dict[str, list[np.ndarray]] = {}
        self._cohort_records: list[dict[str, Any]] = []
        self.cohort_profiles: dict[str, Profile] = {}
        self.cohort_thresholds: dict[str, dict[str, ThresholdSpec]] = {}
        self._cohort_frozen: bool = False
        self._cohort_record_count: int = 0
        self.cohort_incidents_rejected: int = 0
        self._global_max_event_ts: int = 0
        # Track per-(column, hour, producer) log10 deltas & medians to distinguish global diurnal
        # illuminance cycles (sunrise/sunset + sunlit shaded motes) from scale bugs (Phase 4a.1).
        self._env_hour_deltas: dict[tuple[str, int], dict[str, float]] = {}
        self._env_hour_medians: dict[tuple[str, int], dict[str, float]] = {}

    def resolve_producer_key(self, record: dict[str, Any], headers: dict[str, str] | None) -> str:
        """Extract producer key from headers or record body; `__global__` when headerless."""
        if headers:
            for key in (self.config.producer_col, "app_version", "device_id", "service"):
                val = headers.get(key)
                if val:
                    return str(val)
        val = record.get(self.config.producer_col)
        if val is not None and str(val) not in {"", "None", "nan"}:
            return str(val)
        for fallback in ("device_id", "app_version"):
            v = record.get(fallback)
            if v is not None and str(v) not in {"", "None", "nan"}:
                return str(v)
        return GLOBAL_PRODUCER_KEY

    def _should_close_window(self, state: ProducerState) -> bool:
        buf = state.buffer
        if not buf:
            return False
        if len(buf) >= self.config.window_records:
            return True
        if len(buf) >= self.config.min_records_on_time_close:
            ts_col = self.config.event_ts_col
            t0 = int(buf[0].get(ts_col, 0))
            t1 = int(buf[-1].get(ts_col, 0))
            if t1 - t0 >= self.config.window_max_seconds:
                return True
        return False

    def ingest(
        self,
        record: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> WindowOutput | None:
        """Ingest one record into its producer key's buffer; emits WindowOutput on close."""
        self._global_seq += 1
        key = self.resolve_producer_key(record, headers)
        state = self.states.setdefault(key, ProducerState(producer_key=key))
        state.buffer.append(record)
        if self.config.event_ts_col in record:
            ev_ts = int(record[self.config.event_ts_col])
            if state.first_event_ts is None:
                state.first_event_ts = ev_ts
            if ev_ts > self._global_max_event_ts:
                self._global_max_event_ts = ev_ts

        if self._should_close_window(state):
            return self._process_window(state)
        return None

    def drain_ready(self) -> list[WindowOutput]:
        """Emit pending lookback windows that hit max_lookback_delay_seconds (Phase 4a.1)."""
        if not self.config.enable_lookback or self.config.max_lookback_delay_seconds <= 0:
            return []
        outputs: list[WindowOutput] = []
        cap_s = self.config.max_lookback_delay_seconds
        now_ts = self._global_max_event_ts
        for state in self.states.values():
            pw = state.pending_window
            if pw is None:
                continue
            if now_ts - pw.last_event_ts >= cap_s:
                outputs.append(
                    self._emit_pending(
                        state,
                        pw,
                        next_window_last_ts=min(now_ts, pw.last_event_ts + cap_s),
                    )
                )
                state.pending_window = None
        return outputs

    def flush(self) -> list[WindowOutput]:
        """Flush all buffered AND pending lookback windows cleanly (end-of-stream drain)."""
        outputs: list[WindowOutput] = []
        for state in self.states.values():
            if state.buffer:
                out = self._process_window(state)
                if out is not None:
                    outputs.append(out)
            if state.pending_window is not None:
                outputs.append(self._emit_pending(state, state.pending_window))
                state.pending_window = None
        return outputs

    def _maybe_update_cohort(self, win_df: pd.DataFrame, records: list[dict[str, Any]]) -> None:
        """Append ONLY clean windows into the shared cohort prior; freeze once robust (R2)."""
        if not self.config.enable_cohort_prior or self._cohort_frozen:
            return
        if len(records) == 0:
            return
        for col in self.config.monitored_columns:
            if col in self.config.excluded_columns or col not in win_df.columns:
                continue
            if col in self.config.categorical_columns or not pd.api.types.is_numeric_dtype(
                win_df[col]
            ):
                continue
            self._cohort_buffers.setdefault(col, []).append(win_df[col].to_numpy(dtype=np.float64))
        self._cohort_records.extend(records)
        self._cohort_record_count += len(records)

        if self._cohort_record_count >= self.config.cohort_min_records:
            cdf = pd.DataFrame(self._cohort_records)
            for col in self.config.monitored_columns:
                if col in self.config.excluded_columns or col not in cdf.columns:
                    continue
                if col in self.config.categorical_columns or not pd.api.types.is_numeric_dtype(
                    cdf[col]
                ):
                    continue
                dur_pair = self.config.duration_pairs.get(col)
                ev_ts_arr = (
                    cdf[self.config.event_ts_col].to_numpy(dtype=np.int64)
                    if self.config.event_ts_col in cdf.columns
                    else None
                )
                prof = build_profile(
                    cdf[col].to_numpy(dtype=np.float64),
                    column=col,
                    producer="__cohort__",
                    df_context=cdf,
                    duration_pairs=[dur_pair] if dur_pair else None,
                    event_ts_s=ev_ts_arr,
                )
                self.cohort_profiles[col] = prof
                self.cohort_thresholds[col] = calibrate_history_thresholds(
                    prof, self._cohort_buffers.get(col, [])
                )
            self._cohort_frozen = True
            self._cohort_records = []  # Release memory after robust snapshot is built.
            self._cohort_buffers = {}

    def _finalize_warmup(self, state: ProducerState) -> None:
        ref_df = pd.DataFrame(state.warmup_records)
        state.ref_df = ref_df
        ev_ts_arr = (
            ref_df[self.config.event_ts_col].to_numpy(dtype=np.int64)
            if self.config.event_ts_col in ref_df.columns
            else None
        )
        for col in self.config.monitored_columns:
            if col in self.config.excluded_columns or col not in ref_df.columns:
                continue
            if col in self.config.categorical_columns or not pd.api.types.is_numeric_dtype(
                ref_df[col]
            ):
                continue
            dur_pair = self.config.duration_pairs.get(col)
            prof = build_profile(
                ref_df[col].to_numpy(dtype=np.float64),
                column=col,
                producer=state.producer_key,
                df_context=ref_df,
                duration_pairs=[dur_pair] if dur_pair else None,
                event_ts_s=ev_ts_arr,
            )
            state.profiles[col] = prof
            hist_wins = state.history_by_col.get(col, [])
            state.thresholds[col] = calibrate_history_thresholds(prof, hist_wins)

    def _emit_pending(
        self,
        state: ProducerState,
        pw: _PendingWindow,
        *,
        next_window_last_ts: int | None = None,
    ) -> WindowOutput:
        """Finalize and emit a pending window after lookback validation."""
        n_rows = len(pw.records)
        clean_out: list[dict[str, Any]] = []
        healed_out: list[dict[str, Any]] = []
        quarantine_out: list[dict[str, Any]] = []
        clean_delay_recs: list[int] = []
        clean_delay_secs: list[int] = []

        rec_lag = max(0, self._global_seq - pw.emitted_at_global_seq)
        now_ts = next_window_last_ts if next_window_last_ts is not None else pw.last_event_ts
        time_lag = max(0, now_ts - pw.last_event_ts)
        if self.config.max_lookback_delay_seconds > 0:
            time_lag = min(time_lag, self.config.max_lookback_delay_seconds)

        healed_rows: list[dict[str, Any]] | None = None
        outcome_counts = {o.value: 0 for o in RecordOutcome}
        for i in range(n_rows):
            status = str(pw.record_status[i])
            if status in outcome_counts:
                outcome_counts[status] += 1
            else:
                outcome_counts[RecordOutcome.HELD.value] += 1
            meta = pw.record_meta[i]
            if status == RecordOutcome.ACCEPTED.value:
                clean_out.append(
                    {
                        **pw.records[i],
                        "_outcome": status,
                        "_producer_key": state.producer_key,
                    }
                )
                clean_delay_recs.append(rec_lag)
                clean_delay_secs.append(time_lag)
            elif status == RecordOutcome.REPAIRED.value:
                if healed_rows is None:
                    healed_rows = pw.healed_df.to_dict(orient="records")
                healed_out.append(
                    {
                        **healed_rows[i],
                        "_outcome": status,
                        "_producer_key": state.producer_key,
                        **meta,
                    }
                )
            else:
                # `held`, `down_weighted`, and `rejected` all land in quarantine with explicit
                # `_outcome` so nothing is ever silently deleted (R5).
                quarantine_out.append(
                    {
                        **pw.records[i],
                        "_outcome": status,
                        "_producer_key": state.producer_key,
                        **meta,
                    }
                )

        return WindowOutput(
            producer_key=state.producer_key,
            window_index=pw.window_index,
            raw_records=pw.records,
            clean_records=clean_out,
            healed_records=healed_out,
            quarantine_records=quarantine_out,
            incidents=pw.incidents,
            clean_delay_records=clean_delay_recs,
            clean_delay_seconds=clean_delay_secs,
            outcome_counts=outcome_counts,
        )

    def _retro_reroute_pending(
        self,
        state: ProducerState,
        col: str,
        top: Hypothesis,
        ref_profile: Profile,
        verdict: Verdict,
        incident_id: str,
        rule_id: str,
    ) -> None:
        """Retroactively re-scan & re-route the held pending window when window t+1 fires."""
        pw = state.pending_window
        if pw is None or col not in pw.win_df.columns:
            return
        vals = pw.win_df[col].to_numpy(dtype=np.float64)
        hit_mask = _find_hypothesis_match_mask(
            vals,
            top,
            ref_profile,
            z_thresh=self.config.changepoint_z_threshold,
        )
        if not np.any(hit_mask):
            return

        if verdict.action == VerdictAction.HEAL and top.invertible:
            pw.healed_df = apply_inverse_hypothesis(pw.healed_df, top, mask=hit_mask)
            for idx in np.flatnonzero(hit_mask):
                if pw.record_status[idx] == RecordOutcome.ACCEPTED.value:
                    pw.record_status[idx] = RecordOutcome.REPAIRED.value
                    pw.record_meta[idx] = {
                        "incident_id": incident_id,
                        "rule_id": rule_id,
                        "family": top.family,
                        "parameter_json": json.dumps(top.params, sort_keys=True),
                        "confidence": float(top.calibrated_confidence),
                        "original_values_json": json.dumps(
                            {c: pw.records[idx].get(c) for c in top.columns}, default=str
                        ),
                        "retroactive_lookback": True,
                    }
        else:
            for idx in np.flatnonzero(hit_mask):
                if pw.record_status[idx] == RecordOutcome.ACCEPTED.value:
                    pw.record_status[idx] = RecordOutcome.HELD.value
                    pw.record_meta[idx] = {
                        "incident_id": incident_id,
                        "reason": "retroactive_lookback_on_next_window_incident",
                        "family": top.family,
                        "confidence": float(top.calibrated_confidence),
                    }

    def _fast_attribution(self, state: ProducerState) -> AttributionResult:
        """O(1) attribution when stream is already keyed by producer."""
        healthy = sorted(k for k in self.states if k != state.producer_key)
        return AttributionResult(
            mode="header",
            attributed_producers=[state.producer_key],
            healthy_producers=healthy,
            evidence={"keyed_by_producer": True},
        )

    def _process_window(self, state: ProducerState) -> WindowOutput | None:
        records = state.buffer
        state.buffer = []
        win_idx = state.window_index
        state.window_index += 1
        win_df = pd.DataFrame(records)
        state.records_processed += len(records)
        n_rows = len(records)
        ts_col = self.config.event_ts_col
        last_ts = int(records[-1].get(ts_col, 0)) if records and ts_col in records[-1] else 0

        record_status = np.full(n_rows, RecordOutcome.ACCEPTED.value, dtype=object)
        record_meta: list[dict[str, Any]] = [{} for _ in range(n_rows)]
        healed_df = win_df.copy()
        incidents: list[dict[str, Any]] = []
        any_incident_in_window = False

        # --- COLD START: producer not yet locally warmed up ---
        if not state.is_warmed_up:
            # Check against robust shared cohort prior ONLY for decisive shifts (R2).
            if self.config.enable_cohort_prior and self.cohort_profiles:
                for col in self.config.monitored_columns:
                    c_prof = self.cohort_profiles.get(col)
                    if c_prof is None or col not in win_df.columns:
                        continue
                    # Phase 4a.1 fix: respect allowlisted events on cold-start cohort check too!
                    allowlisted = (col, state.producer_key) in self.config.allowlisted_events or (
                        col,
                        "*",
                    ) in self.config.allowlisted_events
                    if allowlisted:
                        continue
                    # Skip cold-start cohort alert on multi-decade illuminance unless |exp|>=2
                    # and value leaves cohort range decisively (avoids sunrise false-holds).
                    from core.semantic_types import SemanticType, infer_semantic_type

                    is_lux_col = (
                        infer_semantic_type(col, c_prof.sample_values) == SemanticType.ILLUMINANCE
                    )
                    # Phase 5 pre-freeze fix: respect quarantine continuity during cold start
                    # so a corrupted producer cannot slip past cohort checks and poison warmup!
                    if (
                        self.config.enable_shadow_check_continuity
                        and state.producer_key != GLOBAL_PRODUCER_KEY
                        and col in state.active_quarantine
                    ):
                        q_meta = state.active_quarantine[col]
                        q_rule = VersionedHealRule(
                            rule_id=str(q_meta["rule_id"]),
                            version=1,
                            column_names=list(q_meta["columns"]),
                            producer_ids=[state.producer_key],
                            family=str(q_meta["family"]),
                            params=dict(q_meta["params"]),
                            confidence=float(q_meta["confidence"]),
                            status="active",
                            clock_mode=self.config.clock_mode,
                            incident_id=str(q_meta["incident_id"]),
                        )
                        col_vals_q = win_df[col].to_numpy(dtype=np.float64)
                        q_sc = shadow_check_rule(q_rule, c_prof, col_vals_q)
                        if q_sc.still_corrupted:
                            any_incident_in_window = True
                            for idx in range(n_rows):
                                record_status[idx] = RecordOutcome.HELD.value
                                record_meta[idx] = {
                                    "incident_id": q_rule.incident_id or "",
                                    "rule_id": q_rule.rule_id,
                                    "reason": "cohort_quarantine_continuity_shadow_confirmed",
                                    "family": q_rule.family,
                                    "confidence": float(q_rule.confidence),
                                    "quarantine_continuity": True,
                                }
                            continue
                        state.active_quarantine.pop(col, None)

                    col_vals = win_df[col].to_numpy(dtype=np.float64)
                    # Cheap decisive-shift pre-gate BEFORE calling diagnose/bootstrap on cold start!
                    finite = col_vals[np.isfinite(col_vals)]
                    if len(finite) == 0:
                        continue
                    med_new = float(np.median(finite))
                    z_raw = abs(med_new - c_prof.median) / max(c_prof.ref_scale, 1e-6)
                    nz = np.abs(finite[finite != 0.0])
                    z_log = (
                        abs(float(np.median(np.log10(nz))) - c_prof.log10_median)
                        if len(nz) > 0
                        else 0.0
                    )
                    st = DEFAULT_THRESHOLDS.streaming
                    if z_log < st.cohort_pregate_z_log and z_raw < st.cohort_pregate_z_raw:
                        continue
                    if is_lux_col and len(nz) > 0:
                        ev_ts_last = int(win_df[ts_col].iloc[-1]) if ts_col in win_df.columns else 0
                        h_now = ((ev_ts_last % 86_400) // 3_600) if ev_ts_last > 0 else -1
                        peer_meds = list(self._env_hour_medians.get((col, h_now), {}).values())
                        if len(peer_meds) >= st.illuminance_sync_producers_min:
                            cur_m = float(np.median(np.log10(nz)))
                            q05, q95 = (
                                float(np.quantile(peer_meds, 0.05)),
                                float(np.quantile(peer_meds, 0.95)),
                            )
                            margin = st.illuminance_peer_range_margin
                            if (q05 - margin) <= cur_m <= (q95 + margin):
                                continue
                    det = detect_window(
                        c_prof,
                        col_vals,
                        window_index=win_idx,
                        producer=state.producer_key,
                        thresholds=self.cohort_thresholds.get(col),
                    )
                    if not det.drifted:
                        continue
                    hyps = diagnose_window(
                        c_prof,
                        col_vals,
                        column_name=col,
                        paired_column=self.config.paired_columns.get(col),
                        ref_paired_values=None,
                        new_paired_values=(
                            win_df[self.config.paired_columns[col]].to_numpy(dtype=np.float64)
                            if col in self.config.paired_columns
                            and self.config.paired_columns[col] in win_df.columns
                            else None
                        ),
                        new_df_context=win_df,
                        duration_pair=self.config.duration_pairs.get(col),
                        calibrator=self.calibrator,
                    )
                    top = hyps[0]
                    # Apply cohort prior ONLY to large, decisive known families!
                    if (
                        top.family in COHORT_DECISIVE_FAMILIES
                        and top.score >= st.cohort_decisive_min_score
                        and top.residual <= st.cohort_decisive_max_residual
                    ):
                        any_incident_in_window = True
                        incident_id = f"inc-{uuid.uuid4().hex[:10]}"
                        rule_id = f"rule-cohort-{state.producer_key}-{col}-v1"
                        inc_dict = {
                            "incident_id": incident_id,
                            "column_name": col,
                            "producer_id": state.producer_key,
                            "window_index": win_idx,
                            "status": "open",
                            "family": top.family,
                            "parameter": top.params,
                            "confidence": float(top.calibrated_confidence),
                            "raw_confidence": float(top.raw_confidence),
                            "verdict": VerdictAction.QUARANTINE.value,
                            "bug_likelihood": 0.90,
                            "evidence": {
                                "source": "cohort_cold_start_prior",
                                "triggered_metrics": det.triggered_metrics,
                                "ks_stat": det.ks_stat,
                                "wasserstein_rel": det.wasserstein_rel,
                                "rule_id": rule_id,
                            },
                        }
                        incidents.append(inc_dict)
                        self.all_incidents.append(inc_dict)
                        self.cohort_incidents_rejected += 1
                        if top.invertible and state.producer_key != GLOBAL_PRODUCER_KEY:
                            state.active_quarantine[col] = {
                                "incident_id": incident_id,
                                "rule_id": rule_id,
                                "columns": list(top.columns),
                                "family": top.family,
                                "params": dict(top.params),
                                "confidence": float(top.calibrated_confidence),
                                "use_cohort_ref": True,
                            }
                        for idx in range(n_rows):
                            record_status[idx] = RecordOutcome.HELD.value
                            record_meta[idx] = {
                                "incident_id": incident_id,
                                "reason": "cohort_cold_start_decisive_shift",
                                "family": top.family,
                                "confidence": float(top.calibrated_confidence),
                            }
                        if state.pending_window is not None:
                            self._retro_reroute_pending(
                                state,
                                col,
                                top,
                                c_prof,
                                Verdict(
                                    action=VerdictAction.QUARANTINE,
                                    bug_likelihood=0.90,
                                    selected_hypothesis=top,
                                    attribution=self._fast_attribution(state),
                                    reasons=["cohort_cold_start_decisive_shift"],
                                ),
                                incident_id,
                                rule_id,
                            )

            if not any_incident_in_window:
                # Safe clean warm-up data -> feed local baseline AND clean cohort prior!
                state.warmup_records.extend(records)
                state.warmup_windows_seen += 1
                for col in self.config.monitored_columns:
                    if (
                        col in self.config.excluded_columns
                        or col not in win_df.columns
                        or col in self.config.categorical_columns
                        or not pd.api.types.is_numeric_dtype(win_df[col])
                    ):
                        continue
                    state.history_by_col.setdefault(col, []).append(
                        win_df[col].to_numpy(dtype=np.float64)
                    )
                self._maybe_update_cohort(win_df, records)
                if state.warmup_windows_seen >= self.config.warmup_windows:
                    self._finalize_warmup(state)

            pw_new = _PendingWindow(
                window_index=win_idx,
                records=records,
                win_df=win_df,
                record_status=record_status,
                record_meta=record_meta,
                healed_df=healed_df,
                incidents=incidents,
                emitted_at_global_seq=self._global_seq,
                last_event_ts=last_ts,
            )
            return self._swap_pending(state, pw_new)

        # --- WARMED-UP: fast per-producer detection across monitored columns ---
        ref_df = state.ref_df if state.ref_df is not None else pd.DataFrame(state.warmup_records)

        for col in self.config.monitored_columns:
            if col in self.config.excluded_columns or col not in win_df.columns:
                continue
            # Phase 5.1: categorical monitoring (string/object + integer code columns)
            if col in self.config.categorical_columns or not pd.api.types.is_numeric_dtype(
                win_df[col]
            ):
                allowlisted_cat = (col, state.producer_key) in self.config.allowlisted_events or (
                    col,
                    "*",
                ) in self.config.allowlisted_events
                if self.config.include_extended_families and not allowlisted_cat:
                    from core.families.category_remap import CategoryRemapFamily

                    cat_p, cat_r = CategoryRemapFamily().estimate(
                        ref_df[col].to_numpy(), win_df[col].to_numpy()
                    )
                    if cat_p and cat_r < 0.85:
                        any_incident_in_window = True
                        inc_id = f"inc-{uuid.uuid4().hex[:10]}"
                        rule_id = f"rule-{state.producer_key}-{col}-cat-v1"
                        inc_dict = {
                            "incident_id": inc_id,
                            "column_name": col,
                            "producer_id": state.producer_key,
                            "window_index": win_idx,
                            "status": "open",
                            "family": "category_remap",
                            "parameter": cat_p,
                            "confidence": float(max(0.0, min(0.92, 1.0 - cat_r))),
                            "raw_confidence": float(max(0.0, min(0.92, 1.0 - cat_r))),
                            "verdict": VerdictAction.QUARANTINE.value,
                            "bug_likelihood": 0.85,
                            "evidence": {
                                "reason": "category_remap_detected",
                                "attribution_mode": (
                                    "single_global"
                                    if state.producer_key == GLOBAL_PRODUCER_KEY
                                    else "header"
                                ),
                                "rule_id": rule_id,
                            },
                        }
                        incidents.append(inc_dict)
                        self.all_incidents.append(inc_dict)
                        for idx in range(n_rows):
                            if record_status[idx] == RecordOutcome.ACCEPTED.value:
                                record_status[idx] = RecordOutcome.HELD.value
                                record_meta[idx] = {
                                    "incident_id": inc_id,
                                    "rule_id": rule_id,
                                    "reason": "category_remap_detect_only",
                                    "family": "category_remap",
                                    "confidence": float(inc_dict["confidence"]),
                                }
                continue
            if col not in state.profiles:
                continue
            prof = state.profiles[col]
            col_vals = win_df[col].to_numpy(dtype=np.float64)
            # Record current-hour log10 shift & median for diurnal peer-adjustment (illuminance)
            # across ALL active windows (both healthy and drifted) so sunrise/sunset is accurate.
            win_hour = ((last_ts % 86_400) // 3_600) if last_ts > 0 else -1
            nz_cur = np.abs(col_vals[np.isfinite(col_vals) & (col_vals != 0.0)])
            if len(nz_cur) > 0 and win_hour >= 0 and state.producer_key != GLOBAL_PRODUCER_KEY:
                cur_log_med = float(np.median(np.log10(nz_cur)))
                cur_log_delta = cur_log_med - prof.log10_median
                self._env_hour_deltas.setdefault((col, win_hour), {})[state.producer_key] = (
                    cur_log_delta
                )
                self._env_hour_medians.setdefault((col, win_hour), {})[state.producer_key] = (
                    cur_log_med
                )

            # Phase 4b: Shadow-check any active heal rule BEFORE healing (and BEFORE skipping
            # on `!det.drifted`) so that a mid-stream fix immediately suspends the rule and
            # heals ZERO correct records!
            if (
                self.config.enable_shadow_check_continuity
                and state.producer_key != GLOBAL_PRODUCER_KEY
            ):
                active_rule = self.rule_registry.get_active_rule(col, state.producer_key)
                if active_rule is not None:
                    sc = shadow_check_rule(active_rule, prof, col_vals)
                    if not sc.still_corrupted:
                        self.rule_registry.suspend_rule(active_rule, reason=sc.reason)
                        state.active_col_verdicts.pop(col, None)
                        susp_inc_id = f"inc-{uuid.uuid4().hex[:10]}"
                        susp_inc = {
                            "incident_id": susp_inc_id,
                            "column_name": col,
                            "producer_id": state.producer_key,
                            "window_index": win_idx,
                            "status": "suspended",
                            "family": "rule_suspended",
                            "parameter": {"rule_id": active_rule.rule_id},
                            "confidence": 1.0,
                            "raw_confidence": 1.0,
                            "verdict": VerdictAction.ACCEPT.value,
                            "bug_likelihood": 0.0,
                            "evidence": {
                                "reason": sc.reason,
                                "d_raw": sc.d_raw,
                                "d_inverse": sc.d_inverse,
                                "improvement": sc.improvement,
                                "suspended_rule_id": active_rule.rule_id,
                                "rule_id": active_rule.rule_id,
                            },
                        }
                        incidents.append(susp_inc)
                        self.all_incidents.append(susp_inc)
                    else:
                        eligible, elig_reason = self.rule_registry.check_eligible(
                            active_rule, event_ts_s=last_ts, n_records=n_rows
                        )
                        if eligible:
                            # Apply active rule safely on confirmed corrupted records!
                            hyp_rule = Hypothesis(
                                family=active_rule.family,
                                columns=list(active_rule.column_names),
                                params=dict(active_rule.params),
                                score=1.0,
                                prior=1.0,
                                weighted_score=1.0,
                                residual=sc.d_inverse,
                                raw_confidence=active_rule.confidence,
                                calibrated_confidence=active_rule.confidence,
                                invertible=True,
                            )
                            corr_m = np.ones(n_rows, dtype=bool)
                            if active_rule.family in {
                                "scale_pow10",
                                "fraction_percent",
                                "timestamp_unit",
                                "affine_unit",
                            }:
                                match_m = _find_hypothesis_match_mask(
                                    col_vals,
                                    hyp_rule,
                                    prof,
                                    z_thresh=self.config.changepoint_z_threshold,
                                )
                                if 0 < int(match_m.sum()) < n_rows:
                                    corr_m = match_m
                            healed_df = apply_inverse_hypothesis(healed_df, hyp_rule, mask=corr_m)
                            n_healed = int(corr_m.sum())
                            self.rule_registry.record_healed(
                                active_rule, n_healed, event_ts_s=last_ts
                            )
                            any_incident_in_window = True
                            for idx in np.flatnonzero(corr_m):
                                record_status[idx] = RecordOutcome.REPAIRED.value
                                record_meta[idx] = {
                                    "incident_id": active_rule.incident_id or "",
                                    "rule_id": active_rule.rule_id,
                                    "family": active_rule.family,
                                    "parameter_json": json.dumps(
                                        active_rule.params, sort_keys=True
                                    ),
                                    "confidence": float(active_rule.confidence),
                                    "original_values_json": json.dumps(
                                        {c: records[idx].get(c) for c in active_rule.column_names},
                                        default=str,
                                    ),
                                    "active_rule_continuity": True,
                                }
                            continue
                        else:
                            # Rule expired or hit blast-radius cap -> hold affected records!
                            any_incident_in_window = True
                            cap_inc_id = f"inc-{uuid.uuid4().hex[:10]}"
                            cap_inc = {
                                "incident_id": cap_inc_id,
                                "column_name": col,
                                "producer_id": state.producer_key,
                                "window_index": win_idx,
                                "status": active_rule.status,
                                "family": active_rule.family,
                                "parameter": dict(active_rule.params),
                                "confidence": float(active_rule.confidence),
                                "raw_confidence": float(active_rule.confidence),
                                "verdict": VerdictAction.QUARANTINE.value,
                                "bug_likelihood": 0.90,
                                "evidence": {
                                    "reason": elig_reason,
                                    "rule_id": active_rule.rule_id,
                                    "clock_mode": active_rule.clock_mode,
                                },
                            }
                            incidents.append(cap_inc)
                            self.all_incidents.append(cap_inc)
                            for idx in range(n_rows):
                                record_status[idx] = RecordOutcome.HELD.value
                                record_meta[idx] = {
                                    "incident_id": cap_inc_id,
                                    "rule_id": active_rule.rule_id,
                                    "reason": elig_reason,
                                    "family": active_rule.family,
                                    "confidence": float(active_rule.confidence),
                                }
                            continue

            det = detect_window(
                prof,
                col_vals,
                window_index=win_idx,
                producer=state.producer_key,
                thresholds=state.thresholds.get(col),
            )
            trunc_forced = False
            if not det.drifted and self.config.include_extended_families:
                # Truncation/rounding moves values by < 0.1%, invisible to KS/Wasserstein;
                # run cheap decimal-places precision check directly on non-drifted windows.
                from core.families.truncation_rounding import TruncationRoundingFamily

                tr_p, tr_r = TruncationRoundingFamily().estimate(prof.sample_values, col_vals)
                if tr_p and tr_r < 0.85:
                    trunc_forced = True

            # Quarantine continuity (non-drifted windows only, OR fallback if diagnosis accepts
            # while still corrupted): allows confident future windows to PROMOTE an open
            # quarantine incident to an active `heal` rule instead of freezing forever!
            if (
                not det.drifted
                and not trunc_forced
                and self.config.enable_shadow_check_continuity
                and state.producer_key != GLOBAL_PRODUCER_KEY
                and col in state.active_quarantine
            ):
                q_meta = state.active_quarantine[col]
                q_rule = VersionedHealRule(
                    rule_id=str(q_meta["rule_id"]),
                    version=1,
                    column_names=list(q_meta["columns"]),
                    producer_ids=[state.producer_key],
                    family=str(q_meta["family"]),
                    params=dict(q_meta["params"]),
                    confidence=float(q_meta["confidence"]),
                    status="active",
                    clock_mode=self.config.clock_mode,
                    incident_id=str(q_meta["incident_id"]),
                )
                q_sc = shadow_check_rule(
                    q_rule,
                    prof,
                    col_vals,
                    min_raw_dist=0.18 if q_rule.family == "linear_scale" else 0.35,
                    min_improvement=0.08 if q_rule.family == "linear_scale" else 0.25,
                    max_inv_ratio=0.80 if q_rule.family == "linear_scale" else 0.65,
                )
                if not q_sc.still_corrupted:
                    state.active_quarantine.pop(col, None)
                    state.active_col_verdicts.pop(col, None)
                    clr_inc = {
                        "incident_id": f"inc-{uuid.uuid4().hex[:10]}",
                        "column_name": col,
                        "producer_id": state.producer_key,
                        "window_index": win_idx,
                        "status": "suspended",
                        "family": "quarantine_cleared",
                        "parameter": {"rule_id": q_rule.rule_id},
                        "confidence": 1.0,
                        "raw_confidence": 1.0,
                        "verdict": VerdictAction.ACCEPT.value,
                        "bug_likelihood": 0.0,
                        "evidence": {
                            "reason": q_sc.reason,
                            "d_raw": q_sc.d_raw,
                            "d_inverse": q_sc.d_inverse,
                            "cleared_incident_id": q_rule.incident_id,
                            "rule_id": q_rule.rule_id,
                        },
                    }
                    incidents.append(clr_inc)
                    self.all_incidents.append(clr_inc)
                else:
                    any_incident_in_window = True
                    hyp_q = Hypothesis(
                        family=q_rule.family,
                        columns=list(q_rule.column_names),
                        params=dict(q_rule.params),
                        score=1.0,
                        prior=1.0,
                        weighted_score=1.0,
                        residual=q_sc.d_inverse,
                        raw_confidence=q_rule.confidence,
                        calibrated_confidence=q_rule.confidence,
                        invertible=True,
                    )
                    hold_m = np.ones(n_rows, dtype=bool)
                    if q_rule.family in {
                        "scale_pow10",
                        "fraction_percent",
                        "timestamp_unit",
                        "affine_unit",
                    }:
                        match_m = _find_hypothesis_match_mask(
                            col_vals,
                            hyp_q,
                            prof,
                            z_thresh=self.config.changepoint_z_threshold,
                        )
                        if 0 < int(match_m.sum()) < n_rows:
                            hold_m = match_m
                    for idx in np.flatnonzero(hold_m):
                        if record_status[idx] == RecordOutcome.ACCEPTED.value:
                            record_status[idx] = RecordOutcome.HELD.value
                            record_meta[idx] = {
                                "incident_id": q_rule.incident_id or "",
                                "rule_id": q_rule.rule_id,
                                "reason": "quarantine_continuity_shadow_confirmed",
                                "family": q_rule.family,
                                "confidence": float(q_rule.confidence),
                                "quarantine_continuity": True,
                            }
                    continue

            if not det.drifted and not trunc_forced:
                state.illuminance_streak[col] = 0
                continue

            # R4 segment discovery & R7 mixture only when global headerless stream!
            seg_finding: SegmentFinding | None = None
            target_mask = np.ones(n_rows, dtype=bool)
            diag_df = win_df
            is_mixed_subset = False
            subset_vals: np.ndarray | None = None

            if state.producer_key == GLOBAL_PRODUCER_KEY:
                # Phase 5.1: headerless sign_flip check (invisible to log10(|x|) GMM!).
                if self.config.include_extended_families:
                    from core.families.sign_flip import SignFlipFamily

                    sf_p, sf_r = SignFlipFamily().estimate(prof.sample_values, col_vals)
                    if sf_p.get("negated") and sf_r < 0.35:
                        neg_m = np.isfinite(col_vals) & (col_vals < 0.0)
                        if int(neg_m.sum()) >= 5:
                            any_incident_in_window = True
                            inc_id = f"inc-{uuid.uuid4().hex[:10]}"
                            rule_id = f"rule-global-{col}-signflip-v1"
                            sf_hyp = Hypothesis(
                                family="sign_flip",
                                columns=[col],
                                params=sf_p,
                                score=0.95,
                                prior=0.88,
                                weighted_score=0.90,
                                residual=float(sf_r),
                                raw_confidence=0.92,
                                calibrated_confidence=(
                                    self.calibrator.transform_one(0.92) if self.calibrator else 0.92
                                ),
                                invertible=True,
                            )
                            inc_dict = {
                                "incident_id": inc_id,
                                "column_name": col,
                                "producer_id": GLOBAL_PRODUCER_KEY,
                                "window_index": win_idx,
                                "status": "open",
                                "family": "sign_flip",
                                "parameter": sf_p,
                                "confidence": float(sf_hyp.calibrated_confidence),
                                "raw_confidence": 0.92,
                                "verdict": VerdictAction.QUARANTINE.value,
                                "bug_likelihood": 0.90,
                                "evidence": {
                                    "reason": "headerless_sign_flip_negative_mask",
                                    "attribution_mode": "mixture",
                                    "rule_id": rule_id,
                                },
                            }
                            incidents.append(inc_dict)
                            self.all_incidents.append(inc_dict)
                            for idx in np.flatnonzero(neg_m):
                                if record_status[idx] == RecordOutcome.ACCEPTED.value:
                                    record_status[idx] = RecordOutcome.HELD.value
                                    record_meta[idx] = {
                                        "incident_id": inc_id,
                                        "rule_id": rule_id,
                                        "reason": "headerless_sign_flip_negative_value",
                                        "family": "sign_flip",
                                        "confidence": float(sf_hyp.calibrated_confidence),
                                    }
                            continue

                gmm_cache = state.cached_gmm_state.get(col)
                skip_seg_search = (not self.config.enable_segment_discovery) or (
                    gmm_cache is not None
                    and gmm_cache.get("is_mixed")
                    and (win_idx - int(gmm_cache.get("last_fit_window", -999)))
                    < self.config.gmm_refit_every_windows
                )
                cand_seg = (
                    None
                    if skip_seg_search
                    else discover_drifted_segment(ref_df, win_df, column=col, event_ts_col=ts_col)
                )
                # Trust R4 segment isolation only when separation between drifted and
                # healthy segments is genuinely strong (not random noise across uniform mix).
                if (
                    cand_seg is not None
                    and cand_seg.isolation_score
                    >= DEFAULT_THRESHOLDS.segment_discovery.isolation_score_min
                    and cand_seg.segment_key in win_df.columns
                ):
                    seg_finding = cand_seg
                    target_mask = (
                        win_df[seg_finding.segment_key]
                        .astype(str)
                        .isin(set(seg_finding.drifted_values))
                        .to_numpy()
                    )
                    if target_mask.sum() >= 10:
                        diag_df = win_df.loc[target_mask]

                # Phase 4a.1: Reuse cached GMM offset between BIC refits on active headerless
                # incidents so long streams (e.g. 48k rows) don't run 80+ BIC GMM sweeps.
                gmm_cache = state.cached_gmm_state.get(col)
                use_cached_em = (
                    seg_finding is None
                    and gmm_cache is not None
                    and gmm_cache.get("is_mixed")
                    and abs(float(gmm_cache.get("log_offset", 0.0))) > 0.3
                    and (win_idx - int(gmm_cache.get("last_fit_window", -999)))
                    < self.config.gmm_refit_every_windows
                )
                if use_cached_em:
                    state.gmm_cache_hits += 1
                    attr_res = attribute_drift(
                        ref_df,
                        win_df,
                        column=col,
                        producer_col=None,
                        diagnosed_log_offset=float(gmm_cache["log_offset"]),
                        ambiguity_band=self.config.headerless_ambiguity_band,
                        skip_gmm_precheck=True,
                    )
                else:
                    state.gmm_bic_fits += 1
                    attr_res = attribute_drift(
                        ref_df,
                        win_df,
                        column=col,
                        producer_col=None,
                        ambiguity_band=self.config.headerless_ambiguity_band,
                    )
                    if attr_res.mode == "mixture":
                        est_shift = float(
                            attr_res.evidence.get("log_offset")
                            or attr_res.evidence.get("estimated_log_shift")
                            or 0.0
                        )
                        state.cached_gmm_state[col] = {
                            "is_mixed": True,
                            "log_offset": est_shift,
                            "last_fit_window": win_idx,
                        }
                if (
                    seg_finding is None
                    and attr_res.mode != "mixture"
                    and col in state.active_col_verdicts
                    and state.active_col_verdicts[col]["family"] == "scale_pow10"
                ):
                    active_exp = float(
                        state.active_col_verdicts[col]["params"].get("exponent", 0.0)
                    )
                    if abs(active_exp) >= 1.0:
                        attr_res = attribute_drift(
                            ref_df,
                            win_df,
                            column=col,
                            producer_col=None,
                            diagnosed_log_offset=active_exp,
                            ambiguity_band=self.config.headerless_ambiguity_band,
                            skip_gmm_precheck=True,
                        )
                        state.cached_gmm_state[col] = {
                            "is_mixed": True,
                            "log_offset": active_exp,
                            "last_fit_window": win_idx,
                        }
                if (
                    seg_finding is None
                    and attr_res.mode == "mixture"
                    and attr_res.corrupted_mask is not None
                    and attr_res.corrupted_mask.sum() >= 10
                ):
                    is_mixed_subset = True
                    subset_vals = col_vals[attr_res.corrupted_mask]
            else:
                # Keyed by producer -> skip O(P) attribute_drift!
                attr_res = self._fast_attribution(state)

            paired_col = self.config.paired_columns.get(col)
            ref_paired = (
                ref_df[paired_col].to_numpy(dtype=np.float64)
                if paired_col and paired_col in ref_df.columns
                else None
            )
            new_paired = (
                diag_df[paired_col].to_numpy(dtype=np.float64)
                if paired_col and paired_col in diag_df.columns
                else None
            )
            dur_pair = self.config.duration_pairs.get(col)

            hyps = diagnose_window(
                prof,
                diag_df[col].to_numpy(dtype=np.float64),
                column_name=col,
                paired_column=paired_col,
                ref_paired_values=ref_paired,
                new_paired_values=new_paired,
                new_df_context=diag_df,
                duration_pair=dur_pair,
                calibrator=self.calibrator,
                is_mixed_subset=is_mixed_subset,
                subset_new_values=subset_vals,
                include_extended=self.config.include_extended_families,
            )

            if (
                state.producer_key == GLOBAL_PRODUCER_KEY
                and seg_finding is None
                and attr_res.mode == "mixture"
                and hyps
                and hyps[0].family == "scale_pow10"
            ):
                diagnosed_exp = float(hyps[0].params.get("exponent", 0.0))
                gmm_cache = state.cached_gmm_state.get(col)
                if (
                    gmm_cache is None
                    or abs(float(gmm_cache.get("log_offset", 0.0)) - diagnosed_exp) > 0.15
                ):
                    attr_res = attribute_drift(
                        ref_df,
                        win_df,
                        column=col,
                        producer_col=None,
                        diagnosed_log_offset=diagnosed_exp,
                        ambiguity_band=self.config.headerless_ambiguity_band,
                        skip_gmm_precheck=True,
                    )
                    state.cached_gmm_state[col] = {
                        "is_mixed": True,
                        "log_offset": diagnosed_exp,
                        "last_fit_window": win_idx,
                    }

            allowlisted = (col, state.producer_key) in self.config.allowlisted_events or (
                col,
                "*",
            ) in self.config.allowlisted_events
            verdict: Verdict = decide_verdict(
                win_df,
                hyps,
                attr_res,
                domain_rules=self.domain_rules,
                producer_col=(
                    None if state.producer_key == GLOBAL_PRODUCER_KEY else self.config.producer_col
                ),
                allowlisted=allowlisted,
                never_auto_heal=col in self.config.never_auto_heal_columns,
                auto_heal_threshold=self.config.auto_heal_confidence,
                quarantine_threshold=self.config.quarantine_threshold,
            )
            top = verdict.selected_hypothesis

            # Phase 5.1: Suppress moderate/gradual linear_scale alerts that follow diurnal/
            # seasonal cycles or move multiple healthy producers together in the same direction.
            # Keep sharp single-producer steps, snapped constants on steps, AND sharp massive
            # all-producer steps (e.g. FX x83.2, x0.012, x1.73+4.2).
            if top.family == "linear_scale":
                slope_v = float(top.params.get("slope", 1.0))
                inter_v = float(top.params.get("intercept", 0.0))
                sharp_v = float(top.evidence.get("step_sharpness", 0.0))
                rel_mag = abs(slope_v - 1.0) + abs(inter_v) / max(prof.ref_scale, 1.0)
                is_massive_sharp = sharp_v >= 0.75 and rel_mag >= 0.65
                is_known_const = "preset" in top.params
                # Reject gradual/seasonal movements on all datasets.
                if sharp_v < DEFAULT_THRESHOLDS.families.linear_scale_min_sharpness and not (
                    is_known_const and sharp_v >= 0.55
                ):
                    continue
                # Require persistence/isolation on natural temperature/humidity seasonal drift
                # unless it is a massive sharp step or a snapped conversion constant.
                if (
                    not is_massive_sharp
                    and not is_known_const
                    and str(top.evidence.get("semantic_type")) in {"temperature", "humidity"}
                    and state.producer_key != GLOBAL_PRODUCER_KEY
                ):
                    peer_map = self._env_hour_deltas.get((col, win_hour), {})
                    if len(peer_map) >= 2:
                        peer_vals = [d for p, d in peer_map.items() if p != state.producer_key]
                        if peer_vals:
                            peer_med = float(np.median(peer_vals))
                            my_delta = peer_map.get(state.producer_key, 0.0)
                            if my_delta * peer_med > 0.0 and abs(my_delta - peer_med) < 0.35:
                                continue

            # Phase 4a.1: Diurnal cycle guard for multi-decade illuminance/lux columns:
            # 1) Require |exponent| >= illuminance_min_abs_exponent.
            # 2) Compare against per-sensor hourly baseline when seen before.
            # 3) Subtract synchronous peer-sensor median log10 shift at the same hour
            #    (removes global sunrise/sunset jumps while keeping isolated x100 bugs!).
            # 4) Require persistence across `illuminance_persist_windows` consecutive windows.
            if (
                top.family == "scale_pow10"
                and str(top.evidence.get("semantic_type")) == "illuminance"
            ):
                st = DEFAULT_THRESHOLDS.streaming
                exp_abs = abs(int(top.params.get("exponent", 0)))
                if exp_abs < st.illuminance_min_abs_exponent:
                    state.illuminance_streak[col] = 0
                    continue

                # Check per-sensor hourly baseline first (when hour bucket is populated).
                if len(nz_cur) > 0 and win_hour in prof.hourly_log10_medians:
                    hourly_diff = abs(
                        float(np.median(np.log10(nz_cur))) - prof.hourly_log10_medians[win_hour]
                    )
                    if hourly_diff < st.illuminance_hourly_z_min:
                        state.illuminance_streak[col] = 0
                        continue

                # Check peer-cohort synchronous shift AND current-hour peer envelope (sunrise/sunset
                # moves shaded motes from ~1 lux directly into the healthy cohort daytime range).
                peer_map = self._env_hour_deltas.get((col, win_hour), {})
                peer_med_map = self._env_hour_medians.get((col, win_hour), {})
                if (
                    len(nz_cur) > 0
                    and state.producer_key != GLOBAL_PRODUCER_KEY
                    and len(peer_map) >= st.illuminance_sync_producers_min
                ):
                    peer_vals = [d for p, d in peer_map.items() if p != state.producer_key]
                    peer_abs = [m for p, m in peer_med_map.items() if p != state.producer_key]
                    if peer_vals:
                        peer_med = float(np.median(peer_vals))
                        my_delta = peer_map.get(state.producer_key, 0.0)
                        peer_adj_delta = abs(my_delta - peer_med)
                        # 1) Sensor tracks the synchronous sunrise/sunset wave.
                        if peer_adj_delta < st.illuminance_hourly_z_min:
                            state.illuminance_streak[col] = 0
                            continue
                        # 2) Sensor shifted in the same direction as peers INTO the healthy peer
                        #    [q05, q95] ambient range (e.g., shaded mote illuminated at sunrise).
                        if peer_abs and my_delta * peer_med > 0.0:
                            my_med = peer_med_map.get(state.producer_key, 0.0)
                            q05, q95 = (
                                float(np.quantile(peer_abs, 0.05)),
                                float(np.quantile(peer_abs, 0.95)),
                            )
                            margin = st.illuminance_peer_range_margin
                            if (q05 - margin) <= my_med <= (q95 + margin):
                                state.illuminance_streak[col] = 0
                                continue

                # Persistence check: ignore single-window transient spikes on lux sensors.
                streak = state.illuminance_streak.get(col, 0) + 1
                state.illuminance_streak[col] = streak
                if col not in state.active_col_verdicts and streak < st.illuminance_persist_windows:
                    continue

            # Advancing-clock guard: marginal timestamp advance without context corroboration
            # is normal clock progression, not a timezone bug.
            if (
                top.family == "timezone_offset"
                and float(top.evidence.get("context_bonus", 0.0))
                < DEFAULT_THRESHOLDS.diagnose.tz_context_bonus_min
            ):
                ev_ts_arr = (
                    win_df[ts_col].to_numpy(dtype=np.int64) if ts_col in win_df.columns else None
                )
                merged = update_profile_on_accept(prof, col_vals, event_ts_s=ev_ts_arr)
                state.profiles[col] = replace(
                    merged,
                    paired_duration_medians=dict(prof.paired_duration_medians),
                    event_produce_gap_median=prof.event_produce_gap_median,
                    daily_phase_hour=prof.daily_phase_hour,
                    hourly_log10_medians=dict(merged.hourly_log10_medians),
                )
                continue

            if verdict.action == VerdictAction.ACCEPT:
                # Guard against silently dropping a still-corrupted window back to clean
                # while an open quarantine incident exists (e.g., noisy diagnosis hiccup).
                if (
                    self.config.enable_shadow_check_continuity
                    and state.producer_key != GLOBAL_PRODUCER_KEY
                    and col in state.active_quarantine
                ):
                    q_meta = state.active_quarantine[col]
                    q_rule = VersionedHealRule(
                        rule_id=str(q_meta["rule_id"]),
                        version=1,
                        column_names=list(q_meta["columns"]),
                        producer_ids=[state.producer_key],
                        family=str(q_meta["family"]),
                        params=dict(q_meta["params"]),
                        confidence=float(q_meta["confidence"]),
                        status="active",
                        clock_mode=self.config.clock_mode,
                        incident_id=str(q_meta["incident_id"]),
                    )
                    q_sc = shadow_check_rule(
                        q_rule,
                        prof,
                        col_vals,
                        min_raw_dist=0.18 if q_rule.family == "linear_scale" else 0.35,
                        min_improvement=0.08 if q_rule.family == "linear_scale" else 0.25,
                        max_inv_ratio=0.80 if q_rule.family == "linear_scale" else 0.65,
                    )
                    if q_sc.still_corrupted:
                        any_incident_in_window = True
                        for idx in range(n_rows):
                            if record_status[idx] == RecordOutcome.ACCEPTED.value:
                                record_status[idx] = RecordOutcome.HELD.value
                                record_meta[idx] = {
                                    "incident_id": q_rule.incident_id or "",
                                    "rule_id": q_rule.rule_id,
                                    "reason": "quarantine_continuity_shadow_confirmed",
                                    "family": q_rule.family,
                                    "confidence": float(q_rule.confidence),
                                    "quarantine_continuity": True,
                                }
                        continue
                    state.active_quarantine.pop(col, None)
                    state.active_col_verdicts.pop(col, None)

                # Guard against poisoning the local baseline on a mid-window 50/50 transition
                # (which can mimic a gradual ramp inside a single short window).
                st = DEFAULT_THRESHOLDS.streaming
                is_large_unconfirmed_jump = not allowlisted and (
                    det.cusum_stat >= st.poison_guard_cusum_min
                    or det.wasserstein_rel >= st.poison_guard_wrel_min
                )
                if not is_large_unconfirmed_jump:
                    ev_ts_arr = (
                        win_df[ts_col].to_numpy(dtype=np.int64)
                        if ts_col in win_df.columns
                        else None
                    )
                    merged = update_profile_on_accept(prof, col_vals, event_ts_s=ev_ts_arr)
                    state.profiles[col] = replace(
                        merged,
                        paired_duration_medians=dict(prof.paired_duration_medians),
                        event_produce_gap_median=prof.event_produce_gap_median,
                        daily_phase_hour=prof.daily_phase_hour,
                        hourly_log10_medians=dict(merged.hourly_log10_medians),
                    )
                continue

            # --- REAL INCIDENT DETECTED ---
            any_incident_in_window = True
            if col not in state.first_detection:
                first_ts = int(win_df[ts_col].iloc[0]) if ts_col in win_df.columns else 0
                state.first_detection[col] = {
                    "window_index": win_idx,
                    "records_at_detection": state.records_processed,
                    "first_event_ts_in_window": first_ts,
                    "elapsed_from_stream_start_s": (
                        first_ts - state.first_event_ts if state.first_event_ts is not None else 0
                    ),
                }

            incident_id = f"inc-{uuid.uuid4().hex[:10]}"
            rule_id = f"rule-{state.producer_key}-{col}-v1"
            sem_type = str(top.evidence.get("semantic_type", "unknown"))
            prior_matches = self.incident_memory.find_matches(
                dataset=self.config.dataset,
                column_name=col,
                family=top.family,
                params=top.params,
                producer_id=state.producer_key,
                semantic_type=sem_type,
            )
            if verdict.action == VerdictAction.HEAL and top.invertible:
                # Promoting a previously quarantined incident to active auto-heal clears quarantine.
                state.active_quarantine.pop(col, None)
                v_rule = self.rule_registry.register_rule(
                    column_names=list(top.columns),
                    producer_ids=[state.producer_key],
                    family=top.family,
                    params=top.params,
                    confidence=float(top.calibrated_confidence),
                    incident_id=incident_id,
                    now_event_ts_s=float(last_ts),
                    status="active",
                )
                rule_id = v_rule.rule_id
            else:
                v_rule = None
                if (
                    state.producer_key != GLOBAL_PRODUCER_KEY
                    and verdict.action == VerdictAction.QUARANTINE
                    and top.invertible
                    and top.family not in {"no_change", "genuine_change"}
                ):
                    state.active_quarantine[col] = {
                        "incident_id": incident_id,
                        "rule_id": rule_id,
                        "columns": list(top.columns),
                        "family": top.family,
                        "params": dict(top.params),
                        "confidence": float(top.calibrated_confidence),
                    }

            inc_dict = {
                "incident_id": incident_id,
                "column_name": col,
                "producer_id": state.producer_key,
                "window_index": win_idx,
                "status": "open",
                "family": top.family,
                "parameter": top.params,
                "confidence": float(top.calibrated_confidence),
                "raw_confidence": float(top.raw_confidence),
                "verdict": verdict.action.value,
                "bug_likelihood": float(verdict.bug_likelihood),
                "evidence": {
                    "triggered_metrics": det.triggered_metrics,
                    "ks_stat": det.ks_stat,
                    "wasserstein_rel": det.wasserstein_rel,
                    "reasons": verdict.reasons,
                    "semantic_type": sem_type,
                    "recurrence_matches": len(prior_matches),
                    "recurrence_top_match": (
                        {
                            "incident_id": prior_matches[0].prior.incident_id,
                            "match_level": prior_matches[0].match_level,
                            "similarity_score": prior_matches[0].similarity_score,
                        }
                        if prior_matches
                        else None
                    ),
                    "rule_violation_before": verdict.rule_violation_before,
                    "rule_violation_after": verdict.rule_violation_after,
                    "segment_discovery": (
                        {
                            "segment_key": seg_finding.segment_key,
                            "drifted_values": seg_finding.drifted_values,
                            "healthy_values": seg_finding.healthy_values,
                            "isolation_score": seg_finding.isolation_score,
                        }
                        if seg_finding is not None
                        else None
                    ),
                    "attribution_mode": attr_res.mode,
                    "rule_id": rule_id,
                },
            }
            incidents.append(inc_dict)
            self.all_incidents.append(inc_dict)
            self.incident_memory.record_from_incident(
                inc_dict,
                dataset=self.config.dataset,
                semantic_type=sem_type,
                event_ts_s=float(last_ts),
            )
            state.active_col_verdicts[col] = {"family": top.family, "params": top.params}

            # Phase 4a: Retroactively re-scan & re-route held pending window (window t-1)!
            if state.pending_window is not None:
                self._retro_reroute_pending(state, col, top, prof, verdict, incident_id, rule_id)

            # Determine per-record mask for current window.
            if (
                state.producer_key == GLOBAL_PRODUCER_KEY
                and seg_finding is None
                and attr_res.mode == "mixture"
                and attr_res.corrupted_mask is not None
            ):
                corr_m = attr_res.corrupted_mask
                quar_m = (
                    attr_res.quarantine_mask
                    if attr_res.quarantine_mask is not None
                    else np.zeros(n_rows, dtype=bool)
                )
            else:
                # For keyed producer windows with mid-window onset, split cleanly at change point!
                corr_m = target_mask
                quar_m = np.zeros(n_rows, dtype=bool)
                if state.producer_key != GLOBAL_PRODUCER_KEY and top.family in {
                    "scale_pow10",
                    "fraction_percent",
                    "timestamp_unit",
                }:
                    match_m = _find_hypothesis_match_mask(
                        col_vals,
                        top,
                        prof,
                        z_thresh=self.config.changepoint_z_threshold,
                    )
                    if 0 < int(match_m.sum()) < n_rows:
                        corr_m = match_m

            if verdict.action == VerdictAction.HEAL and top.invertible:
                healed_df = apply_inverse_hypothesis(healed_df, top, mask=corr_m)
                if v_rule is not None:
                    self.rule_registry.record_healed(
                        v_rule, int(corr_m.sum()), event_ts_s=float(last_ts)
                    )
                for idx in np.flatnonzero(corr_m):
                    record_status[idx] = RecordOutcome.REPAIRED.value
                    record_meta[idx] = {
                        "incident_id": incident_id,
                        "rule_id": rule_id,
                        "family": top.family,
                        "parameter_json": json.dumps(top.params, sort_keys=True),
                        "confidence": float(top.calibrated_confidence),
                        "original_values_json": json.dumps(
                            {c: records[idx].get(c) for c in top.columns}, default=str
                        ),
                    }
                for idx in np.flatnonzero(quar_m):
                    if record_status[idx] == RecordOutcome.ACCEPTED.value:
                        record_status[idx] = RecordOutcome.HELD.value
                        record_meta[idx] = {
                            "incident_id": incident_id,
                            "reason": "ambiguous_mixture_posterior",
                            "family": top.family,
                            "confidence": float(top.calibrated_confidence),
                        }
            else:
                for idx in np.flatnonzero(corr_m | quar_m):
                    if record_status[idx] != RecordOutcome.HELD.value:
                        record_status[idx] = RecordOutcome.HELD.value
                        record_meta[idx] = {
                            "incident_id": incident_id,
                            "reason": "; ".join(verdict.reasons),
                            "family": top.family,
                            "confidence": float(top.calibrated_confidence),
                        }

        # Feed clean non-incident window into cohort pool (if not yet frozen).
        if not any_incident_in_window:
            self._maybe_update_cohort(win_df, records)

        pw_new = _PendingWindow(
            window_index=win_idx,
            records=records,
            win_df=win_df,
            record_status=record_status,
            record_meta=record_meta,
            healed_df=healed_df,
            incidents=incidents,
            emitted_at_global_seq=self._global_seq,
            last_event_ts=last_ts,
        )
        return self._swap_pending(state, pw_new)

    def _swap_pending(self, state: ProducerState, pw_new: _PendingWindow) -> WindowOutput | None:
        if not self.config.enable_lookback or self.config.max_lookback_windows <= 0:
            return self._emit_pending(state, pw_new)
        prev = state.pending_window
        state.pending_window = pw_new
        if prev is None:
            return None
        return self._emit_pending(state, prev, next_window_last_ts=pw_new.last_event_ts)

    def get_detection_latency_report(self) -> dict[str, dict[str, Any]]:
        """Return per-producer first-detection latency summary."""
        return {
            key: dict(state.first_detection)
            for key, state in sorted(self.states.items())
            if state.first_detection
        }
