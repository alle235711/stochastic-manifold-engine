"""
detectors.py — intraday scores and events (pure).
================================================================================
Score of ticker i at the close of bar k of session t:
    z_{i,t,k} = ln(P_{i,t,k} / C_{i,t-1}) / (sigma_hat_{1,i,t-1} sqrt(V_k))
Events at a bar (the thresholds come from calibration):
    shock_down   z <= -z*          breakout_up   z >= z*
    systemic_pulse  B_k >= B*, B_k = fraction of the tickers with a score
                    whose |z| >= 2
Exit proximity (positions held in any book, EOD levels frozen):
    protective_breach_intraday  ln P <= l_s;   target_reached_intraday
    ln P >= l_t.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

SHOCK_DOWN = "shock_down"
BREAKOUT_UP = "breakout_up"
SYSTEMIC = "systemic_pulse"
PROTECTIVE_BREACH = "protective_breach_intraday"
TARGET_REACHED = "target_reached_intraday"
BREADTH_Z = 2.0


def cumulative_z(price, prev_close, sigma1, v_cum_k: float) -> np.ndarray:
    """Vectorised z at one bar (NaN where an input is missing)."""
    p = np.asarray(price, dtype=float)
    c = np.asarray(prev_close, dtype=float)
    s = np.asarray(sigma1, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.log(p / c) / (s * math.sqrt(float(v_cum_k)))
    z[~(np.isfinite(z) & (s > 0))] = np.nan
    return z


def classify_bar(z, z_star: float) -> List[Optional[str]]:
    """Per-ticker event type at one bar (None = no event)."""
    out: List[Optional[str]] = []
    for x in np.asarray(z, dtype=float):
        if not np.isfinite(x):
            out.append(None)
        elif x <= -z_star:
            out.append(SHOCK_DOWN)
        elif x >= z_star:
            out.append(BREAKOUT_UP)
        else:
            out.append(None)
    return out


def breadth(z, threshold: float = BREADTH_Z) -> Optional[float]:
    """B_k: fraction of the tickers with a finite score and |z| >= 2."""
    z = np.asarray(z, dtype=float)
    ok = np.isfinite(z)
    if not ok.any():
        return None
    return float(np.mean(np.abs(z[ok]) >= threshold))


def exit_proximity(price: float, level_s: Optional[float],
                   level_t: Optional[float]) -> Optional[str]:
    """Intraday crossing of an EOD exit level (protective first)."""
    if not price > 0:
        return None
    lp = math.log(price)
    if level_s is not None and lp <= level_s:
        return PROTECTIVE_BREACH
    if level_t is not None and lp >= level_t:
        return TARGET_REACHED
    return None


def magnitude(z: float, z_star: float) -> float:
    return abs(float(z)) / float(z_star)


def summary(z, types: List[Optional[str]]) -> Dict[str, int]:
    return {"scored": int(np.isfinite(np.asarray(z, dtype=float)).sum()),
            SHOCK_DOWN: types.count(SHOCK_DOWN),
            BREAKOUT_UP: types.count(BREAKOUT_UP)}
