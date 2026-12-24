"""Machine-readable YAML domain rule loader and vectorized evaluator (R3)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import yaml

DEFAULT_RULES_DIR = Path(__file__).parent / "rules_library"


@dataclass(frozen=True)
class DomainRule:
    id: str
    rule_type: str  # "identity", "range", or "range_expr"
    description: str
    columns: list[str]
    spec: dict[str, Any]


def load_rules(dataset: str, *, rules_dir: Path = DEFAULT_RULES_DIR) -> list[DomainRule]:
    """Load YAML domain rules for a dataset."""
    path = rules_dir / f"{dataset}.yaml"
    if not path.exists():
        return []
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected mapping in rules file {path}")
    rules: list[DomainRule] = []
    for item in raw.get("rules", []):
        rtype = str(item["type"])
        if rtype == "range":
            cols = [str(item["column"])]
        else:
            cols = [str(c) for c in item.get("columns", [])]
        rules.append(
            DomainRule(
                id=str(item["id"]),
                rule_type=rtype,
                description=str(item.get("description", "")),
                columns=cols,
                spec=dict(item),
            )
        )
    return rules


def _eval_rule_violations(df: pd.DataFrame, rule: DomainRule) -> np.ndarray | None:
    """Return boolean violation mask per row, or None if required columns are absent."""
    if any(col not in df.columns for col in rule.columns):
        return None
    if len(df) == 0:
        return np.zeros(0, dtype=bool)

    env: dict[str, Any] = {col: df[col].to_numpy(dtype=np.float64) for col in rule.columns}
    env["np"] = np
    env["max"] = np.maximum
    env["min"] = np.minimum

    if rule.rule_type == "range":
        vals = env[rule.columns[0]]
        low = float(rule.spec.get("min", -np.inf))
        high = float(rule.spec.get("max", np.inf))
        return ~np.isfinite(vals) | (vals < low) | (vals > high)

    if rule.rule_type == "range_expr":
        expr = str(rule.spec["expression"])
        vals = eval(expr, {"__builtins__": {}}, env)  # noqa: S307 - trusted YAML rule library
        low = float(rule.spec.get("min", -np.inf))
        high = float(rule.spec.get("max", np.inf))
        return ~np.isfinite(vals) | (vals < low) | (vals > high)

    if rule.rule_type == "identity":
        expr = str(rule.spec["expression"])
        residual = np.abs(eval(expr, {"__builtins__": {}}, env))  # noqa: S307
        tol_abs = float(rule.spec.get("tolerance_abs", 1e-2))
        tol_rel = float(rule.spec.get("tolerance_rel", 1e-2))
        scale = np.abs(env[rule.columns[0]])
        return ~np.isfinite(residual) | (residual > tol_abs + tol_rel * scale)

    raise ValueError(f"Unsupported rule type: {rule.rule_type!r}")


def evaluate_rule_violations(
    df: pd.DataFrame,
    rules: list[DomainRule],
    *,
    target_columns: list[str] | None = None,
) -> dict[str, float]:
    """Return {rule_id: violation_rate} for applicable rules."""
    target_set = set(target_columns) if target_columns else None
    rates: dict[str, float] = {}
    for rule in rules:
        if target_set is not None and not target_set.intersection(rule.columns):
            continue
        mask = _eval_rule_violations(df, rule)
        if mask is None or len(mask) == 0:
            continue
        rates[rule.id] = float(np.mean(mask))
    return rates


def aggregate_violation_rate(
    df: pd.DataFrame,
    rules: list[DomainRule],
    *,
    target_columns: list[str] | None = None,
) -> float:
    """Mean violation rate across applicable domain rules (0.0 when none apply)."""
    rates = evaluate_rule_violations(df, rules, target_columns=target_columns)
    if not rates:
        return 0.0
    return float(np.mean(list(rates.values())))
