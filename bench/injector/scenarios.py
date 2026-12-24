"""Scenario specification dataclass and YAML loader/validator."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from bench.injector.transforms import CORRUPTION_FAMILIES, GENUINE_CHANGE_FAMILIES

MIN_WARMUP_RECORDS = 5_000
VALID_DATASETS = frozenset({"orders", "nyc_tlc", "intel_lab", "open_meteo"})
VALID_KINDS = frozenset({"corruption", "genuine_change"})
VALID_SHAPES = frozenset({"step", "ramp"})
VALID_ACTIONS = frozenset({"accept", "heal", "quarantine"})


@dataclass(frozen=True)
class ScenarioSpec:
    """Declarative definition of a semantic-corruption or genuine-change scenario."""

    id: str
    dataset: str
    kind: str
    family: str
    columns: list[str]
    params: dict[str, Any]
    start_index: int
    duration_records: int | None = None
    affected_producers: list[str] | None = None
    affected_fraction: float | None = None
    shape: str = "step"
    strip_producer_header: bool = False
    allowlisted: bool = False
    expected_action: str | None = None
    seed: int = 42
    description: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def resolved_expected_action(self) -> str:
        if self.expected_action is not None:
            return self.expected_action
        return "accept" if self.kind == "genuine_change" else "heal"

    def validate(self, *, enforce_warmup: bool = True) -> None:
        if not self.id:
            raise ValueError("Scenario id must be non-empty")
        if self.dataset not in VALID_DATASETS:
            raise ValueError(
                f"{self.id}: invalid dataset {self.dataset!r}; expected {sorted(VALID_DATASETS)}"
            )
        if self.kind not in VALID_KINDS:
            raise ValueError(
                f"{self.id}: invalid kind {self.kind!r}; expected {sorted(VALID_KINDS)}"
            )
        if self.kind == "corruption" and self.family not in CORRUPTION_FAMILIES:
            raise ValueError(
                f"{self.id}: unknown corruption family {self.family!r}; "
                f"expected {sorted(CORRUPTION_FAMILIES)}"
            )
        if self.kind == "genuine_change" and self.family not in GENUINE_CHANGE_FAMILIES:
            raise ValueError(
                f"{self.id}: unknown genuine_change family {self.family!r}; "
                f"expected {sorted(GENUINE_CHANGE_FAMILIES)}"
            )
        if not self.columns:
            raise ValueError(f"{self.id}: must specify at least one column")
        if self.family == "lat_lon_swap":
            if len(self.columns) != 2:
                raise ValueError(f"{self.id}: lat_lon_swap requires exactly 2 columns")
            if self.dataset != "orders":
                raise ValueError(
                    f"{self.id}: lat_lon_swap is only supported on 'orders' "
                    "(2024 NYC TLC data has no coordinates)"
                )
        if enforce_warmup and self.start_index < MIN_WARMUP_RECORDS:
            raise ValueError(
                f"{self.id}: start_index={self.start_index} violates minimum clean warm-up "
                f"of {MIN_WARMUP_RECORDS} records"
            )
        if self.start_index < 0:
            raise ValueError(f"{self.id}: start_index must be >= 0")
        if self.duration_records is not None and self.duration_records <= 0:
            raise ValueError(f"{self.id}: duration_records must be > 0 when set")
        if self.affected_fraction is not None and not (0.0 < self.affected_fraction <= 1.0):
            raise ValueError(f"{self.id}: affected_fraction must be in (0, 1]")
        if self.shape not in VALID_SHAPES:
            raise ValueError(
                f"{self.id}: invalid shape {self.shape!r}; expected {sorted(VALID_SHAPES)}"
            )
        action = self.resolved_expected_action
        if action not in VALID_ACTIONS:
            raise ValueError(
                f"{self.id}: invalid expected_action {action!r}; expected {sorted(VALID_ACTIONS)}"
            )
        if self.kind == "genuine_change" and action != "accept":
            raise ValueError(
                f"{self.id}: genuine_change scenarios must have expected_action='accept'"
            )


def load_scenario(path: Path, *, enforce_warmup: bool = True) -> ScenarioSpec:
    """Load and validate a single YAML scenario definition."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping in {path}")
    known_keys = {
        "id",
        "dataset",
        "kind",
        "family",
        "columns",
        "params",
        "start_index",
        "duration_records",
        "affected_producers",
        "affected_fraction",
        "shape",
        "strip_producer_header",
        "allowlisted",
        "expected_action",
        "seed",
        "description",
    }
    extra = {k: v for k, v in raw.items() if k not in known_keys}
    spec = ScenarioSpec(
        id=str(raw["id"]),
        dataset=str(raw["dataset"]),
        kind=str(raw["kind"]),
        family=str(raw["family"]),
        columns=[str(c) for c in raw["columns"]],
        params=dict(raw.get("params") or {}),
        start_index=int(raw["start_index"]),
        duration_records=(
            int(raw["duration_records"]) if raw.get("duration_records") is not None else None
        ),
        affected_producers=(
            [str(p) for p in raw["affected_producers"]]
            if raw.get("affected_producers") is not None
            else None
        ),
        affected_fraction=(
            float(raw["affected_fraction"]) if raw.get("affected_fraction") is not None else None
        ),
        shape=str(raw.get("shape", "step")),
        strip_producer_header=bool(raw.get("strip_producer_header", False)),
        allowlisted=bool(raw.get("allowlisted", False)),
        expected_action=(
            str(raw["expected_action"]) if raw.get("expected_action") is not None else None
        ),
        seed=int(raw.get("seed", 42)),
        description=str(raw.get("description", "")),
        extra=extra,
    )
    spec.validate(enforce_warmup=enforce_warmup)
    return spec
