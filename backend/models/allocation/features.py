"""
features.py — contract of the compiled features (blueprint §2.1).
================================================================================
Every feature is a scalar float or None, with an explicit unit, a standard
error or a reliability flag, and a deterministic ordinal label. None is NOT
zero: a failed or non-identifiable model gives None, never replaced by 0.
`status` says why a value is None (not_identifiable, not_significant,
failed, disabled, unavailable). No array ever leaves the Compiler.

Label thresholds (approved at GATE 1):
  directional (S_H, S_C)  none |x| < 0.02 <= weak < 0.05 <= moderate < 0.10
                          <= strong
  MODE_STRESS             low < 0.2 <= elevated < 0.5 <= high
  ILLIQ (spread, bps)     low < 10 <= mid <= 30 < high
  LZ_EXP                  normal <= 2 < high
  GAP_Z                   normal <= 2 < high
  DRAWDOWN                ok <= DD_WARN < warning
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

OK = "ok"
NOT_IDENTIFIABLE = "not_identifiable"
NOT_SIGNIFICANT = "not_significant"
FAILED = "failed"
DISABLED = "disabled"
UNAVAILABLE = "unavailable"

DIRECTIONAL_EDGES = (0.02, 0.05, 0.10)


@dataclass(frozen=True)
class Feature:
    """One compiled scalar with its metadata."""
    name: str
    value: Optional[float]
    unit: str
    se: Optional[float] = None
    reliable: Optional[bool] = None
    label: Optional[str] = None
    status: str = OK
    tag: Optional[str] = None

    def __post_init__(self) -> None:
        if self.value is not None:
            v = float(self.value)
            if not math.isfinite(v):
                raise ValueError(f"{self.name}: non-finite value; use None")
            object.__setattr__(self, "value", v)
        if self.value is None and self.status == OK:
            raise ValueError(f"{self.name}: None needs a status")

    @property
    def is_none(self) -> bool:
        return self.value is None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def missing(name: str, unit: str, status: str) -> Feature:
    return Feature(name=name, value=None, unit=unit, status=status)


def directional_label(x: Optional[float]) -> Optional[str]:
    if x is None:
        return None
    a = abs(x)
    if a < DIRECTIONAL_EDGES[0]:
        return "none"
    if a < DIRECTIONAL_EDGES[1]:
        return "weak"
    if a < DIRECTIONAL_EDGES[2]:
        return "moderate"
    return "strong"


def mode_stress_label(s: Optional[float], elevated: float = 0.2,
                      high: float = 0.5) -> Optional[str]:
    if s is None:
        return None
    if s < elevated:
        return "low"
    return "elevated" if s < high else "high"


def illiq_label(spread_bps: Optional[float], mid: float = 10.0,
                high: float = 30.0) -> Optional[str]:
    if spread_bps is None:
        return None
    if spread_bps < mid:
        return "low"
    return "mid" if spread_bps <= high else "high"


def lz_exp_label(e: Optional[float], high: float = 2.0) -> Optional[str]:
    if e is None:
        return None
    return "normal" if e <= high else "high"


def gap_z_label(z: Optional[float], high: float = 2.0) -> Optional[str]:
    if z is None:
        return None
    return "normal" if z <= high else "high"


def drawdown_label(dd: Optional[float], warn: float = 0.10) -> Optional[str]:
    if dd is None:
        return None
    return "ok" if dd <= warn else "warning"
