"""Registry of MVP and Phase 4b extended transformation families."""

from __future__ import annotations

from core.families.affine_unit import AffineUnitFamily
from core.families.base import TransformationFamily
from core.families.category_remap import CategoryRemapFamily
from core.families.fraction_percent import FractionPercentFamily
from core.families.lat_lon_swap import LatLonSwapFamily
from core.families.linear_scale import LinearScaleFamily
from core.families.scale_pow10 import ScalePow10Family
from core.families.sentinel_injection import SentinelInjectionFamily
from core.families.sign_flip import SignFlipFamily
from core.families.timestamp_unit import TimestampUnitFamily
from core.families.timezone_offset import TimezoneOffsetFamily
from core.families.truncation_rounding import TruncationRoundingFamily

MVP_FAMILIES: list[TransformationFamily] = [
    ScalePow10Family(),
    TimestampUnitFamily(),
    TimezoneOffsetFamily(),
    AffineUnitFamily(),
    FractionPercentFamily(),
    LatLonSwapFamily(),
]

EXTENDED_FAMILIES: list[TransformationFamily] = [
    LinearScaleFamily(),
    SignFlipFamily(),
    SentinelInjectionFamily(),
    CategoryRemapFamily(),
    TruncationRoundingFamily(),
]

ALL_FAMILIES: list[TransformationFamily] = [*MVP_FAMILIES, *EXTENDED_FAMILIES]

FAMILY_BY_NAME: dict[str, TransformationFamily] = {f.name: f for f in ALL_FAMILIES}

__all__ = [
    "ALL_FAMILIES",
    "AffineUnitFamily",
    "CategoryRemapFamily",
    "EXTENDED_FAMILIES",
    "FAMILY_BY_NAME",
    "FractionPercentFamily",
    "LatLonSwapFamily",
    "LinearScaleFamily",
    "MVP_FAMILIES",
    "ScalePow10Family",
    "SentinelInjectionFamily",
    "SignFlipFamily",
    "TimestampUnitFamily",
    "TimezoneOffsetFamily",
    "TransformationFamily",
    "TruncationRoundingFamily",
]
