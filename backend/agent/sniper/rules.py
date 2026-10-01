"""
agent/sniper/rules.py — book S0 (deterministic) and its calibration (pure).
================================================================================
Rule A "regime_filter_v1" (approved 2026-10-01): long like BH, out on a
wavelet shock or a collapse of the quantum-dynamics spectral gap, back in
after the risk has been clear on `confirm_bars` consecutive decision bars.

    SHOCK_t = wv_status == ok and wv_shock_frac > 0
              and wv_shock_pctile >= theta_shock
    GAP_t   = qd_status == ok and qd_gap_pctile   <= theta_gap
    RISK_t  = SHOCK_t or GAP_t
    first decision of the session : LONG if not RISK_t else FLAT
    LONG and RISK_t               -> FLAT (immediate)
    FLAT and RISK clear on the last confirm_bars decision bars -> LONG
    otherwise                     -> unchanged
A degraded model switches its flag off (both degraded: S0 = BH from the
first decision bar). Ties: a bar where no scale is significant at 95%
(wv_shock_frac = 0, intensity 0) is never a shock. Most edge intensities
are exactly 0 (about 94% of the AAPL calibration bars), so the q90 of
the percentile can fall inside that point mass; without this condition the
flag would fire on zero-intensity bars depending only on the window's share
of zeros (39% of the calibration flags did, in the replay of 2026-10-01).

Calibration (approval 2-3): theta_shock = q_shock (0.90) quantile of
wv_shock_pctile and theta_gap = q_gap (0.10) quantile of qd_gap_pctile over
the decision bars of the calibration sessions — quantiles of the feature
distributions only, never a P&L input. The spread is the median
Corwin-Schultz estimate of the target's bars of the same sessions (pairs
within a session only), floored at spread_floor_bps; both are frozen.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from agent.nyse import NY
from models.metric_graph.potential import corwin_schultz_daily

LONG, FLAT = "LONG", "FLAT"
RULE = "regime_filter_v1"


@dataclass(frozen=True)
class S0Decision:
    target: str
    reason_code: str
    shock: bool
    gap: bool
    evidence: List[str] = field(default_factory=list)

    @property
    def risk(self) -> bool:
        return self.shock or self.gap


def risk_flags(f: Mapping[str, Any], th: Mapping[str, float]):
    """(shock, gap) of a payload under the frozen thresholds."""
    sp = f.get("wv_shock_pctile")
    sf = f.get("wv_shock_frac")
    gp = f.get("qd_gap_pctile")
    shock = f.get("wv_status") == "ok" and sp is not None and \
        sf is not None and sf > 0 and sp >= th["shock"]
    gap = f.get("qd_status") == "ok" and gp is not None and gp <= th["gap"]
    return bool(shock), bool(gap)


def s0_decide(f: Mapping[str, Any], th: Mapping[str, float], position: str,
              first_decision: bool, prior_risk: Sequence[Optional[bool]],
              confirm_bars: int) -> S0Decision:
    """prior_risk: RISK of the previous decision bars of the session, oldest
    first (None = bar without payload, which breaks the confirmation)."""
    shock, gap = risk_flags(f, th)
    risk = shock or gap
    ev = [k for k, on in (("wv_shock_pctile", shock),
                          ("qd_gap_pctile", gap)) if on]
    code = ("RISK_SHOCK_GAP" if shock and gap else "RISK_SHOCK" if shock
            else "RISK_GAP" if gap else "RISK_CLEAR")
    if risk:
        return S0Decision(FLAT, code, shock, gap, ev)
    if first_decision or position == LONG:
        return S0Decision(LONG, code, shock, gap, ev)
    need = confirm_bars - 1
    prev = list(prior_risk)[-need:] if need > 0 else []
    if len(prev) == need and all(p is False for p in prev):
        return S0Decision(LONG, code, shock, gap, ev)
    return S0Decision(FLAT, "AWAIT_CONFIRM", shock, gap, ev)


# ── calibration ──────────────────────────────────────────────────────────
def calibrate_thresholds(features: Sequence[Mapping[str, Any]],
                         q_shock: float, q_gap: float,
                         min_obs: int = 30) -> Dict[str, Any]:
    """Quantiles of the decision-bar features (no P&L input)."""
    sh = [f["wv_shock_pctile"] for f in features
          if f.get("wv_status") == "ok" and f.get("wv_shock_pctile")
          is not None]
    gp = [f["qd_gap_pctile"] for f in features
          if f.get("qd_status") == "ok" and f.get("qd_gap_pctile")
          is not None]
    if len(sh) < min_obs or len(gp) < min_obs:
        raise ValueError(f"calibration needs >= {min_obs} valid bars per "
                         f"flag (shock {len(sh)}, gap {len(gp)})")
    return {"shock": round(float(np.quantile(sh, q_shock)), 6),
            "gap": round(float(np.quantile(gp, q_gap)), 6),
            "q_shock": q_shock, "q_gap": q_gap,
            "n_shock": len(sh), "n_gap": len(gp)}


def cs_spread_median(bars: pd.DataFrame, floor_bps: float
                     ) -> Dict[str, Any]:
    """Median Corwin-Schultz spread of consecutive bars of the same session
    (fraction), floored."""
    if bars.empty:
        return {"spread": floor_bps * 1e-4, "cs_median": None, "n": 0,
                "floored": True}
    days = [d.date() for d in bars.index.tz_convert(NY)]
    est: List[float] = []
    for _d, g in bars.groupby(days, sort=True):
        if len(g) < 2:
            continue
        s = corwin_schultz_daily(g["High"].to_numpy(float),
                                 g["Low"].to_numpy(float),
                                 g["Close"].to_numpy(float))
        est += [float(x) for x in s if np.isfinite(x)]
    med = float(np.median(est)) if est else None
    floor = floor_bps * 1e-4
    spread = max(floor, med) if med is not None else floor
    return {"spread": round(spread, 8), "cs_median": med, "n": len(est),
            "floored": med is None or med < floor}


def calibration_version(ticker: str, interval: str, window: Sequence[str],
                        thresholds: Mapping[str, Any], spread: float) -> str:
    blob = json.dumps([RULE, ticker, interval, list(window),
                       dict(thresholds), spread], sort_keys=True)
    return f"s0-{ticker}-{window[-1]}-" + \
        hashlib.sha256(blob.encode()).hexdigest()[:10]
