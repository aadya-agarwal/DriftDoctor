"""Numeric semantic-type inference and family priors (R8)."""

from __future__ import annotations

import math
import re
from enum import StrEnum
from functools import lru_cache

import numpy as np


class SemanticType(StrEnum):
    CURRENCY = "currency"
    TIMESTAMP = "timestamp"
    TEMPERATURE = "temperature"
    PERCENT = "percent"
    COORDINATE = "coordinate"
    DISTANCE = "distance"
    HUMIDITY = "humidity"
    ILLUMINANCE = "illuminance"
    VOLTAGE = "voltage"
    COUNT = "count"
    UNKNOWN = "unknown"


# R8 priors over transformation families per semantic type.
# Crucially separates the x100 ambiguity between currency (scale_pow10) and percent
# (fraction_percent) in both directions.
FAMILY_PRIORS: dict[SemanticType, dict[str, float]] = {
    SemanticType.CURRENCY: {
        "scale_pow10": 1.00,
        "fraction_percent": 0.08,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "affine_unit": 0.05,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.55,
        "sign_flip": 0.88,
        "sentinel_injection": 0.88,
        "category_remap": 0.00,
        "truncation_rounding": 0.85,
    },
    SemanticType.PERCENT: {
        "fraction_percent": 1.00,
        "scale_pow10": 0.12,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "affine_unit": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.25,
        "sign_flip": 0.50,
        "sentinel_injection": 0.65,
        "category_remap": 0.00,
        "truncation_rounding": 0.70,
    },
    SemanticType.TIMESTAMP: {
        "timestamp_unit": 1.00,
        "timezone_offset": 0.95,
        "scale_pow10": 0.05,
        "fraction_percent": 0.00,
        "affine_unit": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.00,
        "sign_flip": 0.00,
        "sentinel_injection": 0.50,
        "category_remap": 0.00,
        "truncation_rounding": 0.00,
    },
    SemanticType.TEMPERATURE: {
        "affine_unit": 1.00,
        "scale_pow10": 0.20,
        "fraction_percent": 0.00,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.50,
        "sign_flip": 0.88,
        "sentinel_injection": 0.88,
        "category_remap": 0.00,
        "truncation_rounding": 0.85,
    },
    SemanticType.COORDINATE: {
        "lat_lon_swap": 1.00,
        "scale_pow10": 0.10,
        "affine_unit": 0.05,
        "fraction_percent": 0.00,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "linear_scale": 0.10,
        "sign_flip": 0.40,
        "sentinel_injection": 0.60,
        "category_remap": 0.00,
        "truncation_rounding": 0.65,
    },
    SemanticType.DISTANCE: {
        "scale_pow10": 0.85,
        "affine_unit": 0.40,
        "fraction_percent": 0.00,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.60,
        "sign_flip": 0.60,
        "sentinel_injection": 0.70,
        "category_remap": 0.00,
        "truncation_rounding": 0.70,
    },
    SemanticType.HUMIDITY: {
        "fraction_percent": 0.90,
        "scale_pow10": 0.20,
        "affine_unit": 0.15,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.50,
        "sign_flip": 0.60,
        "sentinel_injection": 0.75,
        "category_remap": 0.00,
        "truncation_rounding": 0.65,
    },
    SemanticType.ILLUMINANCE: {
        "scale_pow10": 0.85,
        "fraction_percent": 0.00,
        "affine_unit": 0.00,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.20,
        "sign_flip": 0.60,
        "sentinel_injection": 0.60,
        "category_remap": 0.00,
        "truncation_rounding": 0.40,
    },
    SemanticType.VOLTAGE: {
        "scale_pow10": 0.90,
        "affine_unit": 0.20,
        "fraction_percent": 0.00,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.60,
        "sign_flip": 0.60,
        "sentinel_injection": 0.70,
        "category_remap": 0.00,
        "truncation_rounding": 0.75,
    },
    SemanticType.COUNT: {
        "scale_pow10": 0.40,
        "fraction_percent": 0.05,
        "affine_unit": 0.05,
        "timestamp_unit": 0.00,
        "timezone_offset": 0.00,
        "lat_lon_swap": 0.00,
        "linear_scale": 0.40,
        "sign_flip": 0.55,
        "sentinel_injection": 0.70,
        "category_remap": 0.65,
        "truncation_rounding": 0.00,
    },
    SemanticType.UNKNOWN: {
        "scale_pow10": 0.60,
        "fraction_percent": 0.40,
        "affine_unit": 0.40,
        "timestamp_unit": 0.25,
        "timezone_offset": 0.20,
        "lat_lon_swap": 0.20,
        "linear_scale": 0.55,
        "sign_flip": 0.55,
        "sentinel_injection": 0.70,
        "category_remap": 0.80,
        "truncation_rounding": 0.65,
    },
}

_NAME_PATTERNS: list[tuple[SemanticType, tuple[str, ...]]] = [
    (
        SemanticType.TIMESTAMP,
        ("ts", "time", "timestamp", "epoch", "datetime", "pickup", "dropoff"),
    ),
    (
        SemanticType.CURRENCY,
        ("price", "fare", "tip", "toll", "tolls", "total", "amount", "cost", "revenue", "fee"),
    ),
    (
        SemanticType.PERCENT,
        ("pct", "percent", "percentage", "discount", "ratio", "fraction", "rate"),
    ),
    (
        SemanticType.TEMPERATURE,
        ("temp", "temperature", "celsius", "fahrenheit", "kelvin"),
    ),
    (
        SemanticType.COORDINATE,
        ("lat", "latitude", "lon", "lng", "longitude"),
    ),
    (
        SemanticType.DISTANCE,
        ("distance", "dist", "miles", "mileage", "km"),
    ),
    (
        SemanticType.HUMIDITY,
        ("humidity", "rh"),
    ),
    (
        SemanticType.ILLUMINANCE,
        ("light", "lux", "illuminance", "luminance", "brightness"),
    ),
    (
        SemanticType.VOLTAGE,
        ("voltage", "volt", "batt"),
    ),
    (
        SemanticType.COUNT,
        ("qty", "quantity", "count", "num", "epoch"),
    ),
]

_DOC_KEYWORDS: list[tuple[SemanticType, tuple[str, ...]]] = [
    (SemanticType.CURRENCY, ("rupee", "paise", "usd", "inr", "dollar", "cent", "currency", "fare")),
    (SemanticType.TIMESTAMP, ("epoch", "utc", "unix", "timestamp", "seconds since")),
    (SemanticType.TEMPERATURE, ("celsius", "fahrenheit", "kelvin", "°c", "°f", "temperature")),
    (SemanticType.PERCENT, ("percent", "percentage", "fraction", "0-100", "0-1", "discount")),
    (SemanticType.COORDINATE, ("latitude", "longitude", "coord", "degree")),
    (SemanticType.DISTANCE, ("mile", "kilometer", "km", "distance")),
    (SemanticType.HUMIDITY, ("relative humidity", "humidity")),
    (SemanticType.ILLUMINANCE, ("lux", "illuminance", "ambient light")),
    (SemanticType.VOLTAGE, ("volt", "battery")),
]


def _tokenize(text: str) -> set[str]:
    return {tok for tok in re.split(r"[^a-z0-9]+", text.lower()) if tok}


@lru_cache(maxsize=256)
def _infer_from_name_doc(
    column_name: str, doc_string: str
) -> tuple[tuple[SemanticType, float], ...]:
    scores: dict[SemanticType, float] = {t: 0.0 for t in SemanticType}
    tokens = _tokenize(column_name)

    for sem_type, keywords in _NAME_PATTERNS:
        hits = sum(1 for kw in keywords if kw in tokens)
        if hits:
            scores[sem_type] += 3.0 * hits

    if doc_string:
        doc_low = doc_string.lower()
        for sem_type, keywords in _DOC_KEYWORDS:
            if any(kw in doc_low for kw in keywords):
                scores[sem_type] += 2.0
    return tuple(scores.items())


def infer_semantic_type(
    column_name: str,
    values: np.ndarray | None = None,
    doc_string: str = "",
) -> SemanticType:
    """Infer a column's numeric semantic type from name, doc string, and value distribution."""
    scores: dict[SemanticType, float] = dict(_infer_from_name_doc(column_name, doc_string))

    # Distribution-based weak evidence (useful when names are cryptic).
    if values is not None and len(values) > 0:
        finite = values[np.isfinite(values)]
        if len(finite) > 0:
            med = float(np.median(finite))
            q05, q95 = float(np.quantile(finite, 0.05)), float(np.quantile(finite, 0.95))
            if 9e8 <= med <= 2.5e9:
                scores[SemanticType.TIMESTAMP] += 2.5
            if q05 >= 0.0 and q95 <= 1.0:
                scores[SemanticType.PERCENT] += 1.0
            elif q05 >= 0.0 and q95 <= 100.0:
                scores[SemanticType.PERCENT] += 0.4
                scores[SemanticType.HUMIDITY] += 0.3
            if q05 >= -90.0 and q95 <= 90.0 and float(np.min(finite)) >= -180.0:
                scores[SemanticType.COORDINATE] += 0.2
            if q05 >= -10.0 and q95 <= 55.0:
                scores[SemanticType.TEMPERATURE] += 0.2

    best_type, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_type if best_score > 0.0 else SemanticType.UNKNOWN


def get_family_prior(semantic_type: SemanticType, family: str) -> float:
    """Return R8 prior probability/weight in [0, 1] for a family given a semantic type."""
    return FAMILY_PRIORS.get(semantic_type, FAMILY_PRIORS[SemanticType.UNKNOWN]).get(family, 0.1)


def wilson_lower_bound(successes: int, total: int, *, z: float = 1.96) -> float:
    """Conservative Wilson score lower bound for proportion confidence (R8)."""
    if total <= 0:
        return 0.0
    p = max(0.0, min(1.0, successes / total))
    z2 = z * z
    denom = 1.0 + z2 / total
    center = p + z2 / (2.0 * total)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)
    return max(0.0, min(1.0, (center - margin) / denom))
