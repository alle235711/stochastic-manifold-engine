"""
§4.2 / §5 — the cost per unit of turnover, from data (docs/research/CEILING_THEORY.md), pure numpy/scipy.

All costs are fractions of the notional traded, ONE WAY (0.0005 = 5 bp); a round trip costs twice as much.

  aggressive (taker)   c_T = taker fee + half spread
  passive (maker)      c_M(delta) = maker fee − delta − mu(delta, tau)      delta = depth captured from the mid,
                       mu = markout of the fills (signed: negative = adverse selection; C1 Prop. 4.1), so the
                       adverse selection a = −mu enters with a plus sign (Prop. 4.10)
  pessimistic          the taker cost; the passive cost replaces it ONLY when it was measured and is lower
  without a book       half spread from OHLC bars: Corwin–Schultz (2012), Abdi–Ranaldo (2017), their mean
                       (the same formulas as crypto/f1/spread.py; estimates of the bounce of the traded price,
                       not of the depth an order would sweep)

Unknown is not zero (repository rule): a fee of None gives a cost of None, never a default.
"""

from __future__ import annotations

import math
from typing import Dict, Optional, Sequence

import numpy as np
from scipy.stats import norm

_K2 = 3.0 - 2.0 * math.sqrt(2.0)


class CostInputError(ValueError):
    pass


def half_spread_from_quotes(
    bid: Sequence[float], ask: Sequence[float], weights: Optional[Sequence[float]] = None
) -> Dict[str, float]:
    """
    Relative half spread (ask − bid) / (ask + bid) of top-of-book samples: weighted mean (weights = time each quote
    was in force; equal weights if None) and unweighted quartiles. Crossed or non-positive quotes are dropped and
    counted.
    """
    b, a = np.asarray(bid, dtype=float), np.asarray(ask, dtype=float)
    if b.shape != a.shape or b.ndim != 1:
        raise CostInputError("bid and ask must be one-dimensional arrays of the same length")
    w = np.ones(b.size) if weights is None else np.asarray(weights, dtype=float)
    if w.shape != b.shape:
        raise CostInputError("weights must match the quotes")
    ok = np.isfinite(a) & np.isfinite(b) & (b > 0) & (a >= b) & np.isfinite(w) & (w >= 0)
    if not ok.any() or w[ok].sum() <= 0:
        return {"mean": float("nan"), "median": float("nan"), "p25": float("nan"), "p75": float("nan"),
                "n": 0.0, "dropped": float(b.size)}
    hs = (a[ok] - b[ok]) / (a[ok] + b[ok])
    q = np.quantile(hs, [0.25, 0.5, 0.75])
    return {"mean": float(hs @ w[ok] / w[ok].sum()), "median": float(q[1]), "p25": float(q[0]), "p75": float(q[2]),
            "n": float(ok.sum()), "dropped": float(b.size - ok.sum())}


def corwin_schultz(high: Sequence[float], low: Sequence[float]) -> float:
    """
    Corwin–Schultz estimate of the FULL relative spread from consecutive bars: mean over pairs of
    max(0, 2(e^a − 1)/(1 + e^a)), a = (sqrt(2b) − sqrt(b))/(3 − 2 sqrt 2) − sqrt(g/(3 − 2 sqrt 2)),
    b = ln(H_t/L_t)^2 + ln(H_{t+1}/L_{t+1})^2, g = ln(max H / min L)^2. NaN with fewer than 2 valid bars.
    """
    h, lw = np.asarray(high, dtype=float), np.asarray(low, dtype=float)
    if h.shape != lw.shape or h.ndim != 1:
        raise CostInputError("high and low must be one-dimensional arrays of the same length")
    if h.size < 2:
        return float("nan")
    with np.errstate(invalid="ignore", divide="ignore"):
        hl = np.log(h / lw) ** 2
        beta = hl[:-1] + hl[1:]
        gam = np.log(np.maximum(h[:-1], h[1:]) / np.minimum(lw[:-1], lw[1:])) ** 2
        alpha = (np.sqrt(2.0 * beta) - np.sqrt(beta)) / _K2 - np.sqrt(gam / _K2)
        s = 2.0 * (np.exp(alpha) - 1.0) / (1.0 + np.exp(alpha))
    s = s[np.isfinite(s)]
    return float(np.maximum(s, 0.0).mean()) if s.size else float("nan")


def abdi_ranaldo(close: Sequence[float], high: Sequence[float], low: Sequence[float]) -> float:
    """
    Abdi–Ranaldo estimate of the FULL relative spread: sqrt(max(0, mean 4 (c_t − eta_t)(c_t − eta_{t+1}))),
    c = ln close, eta = ln((H + L)/2). NaN with fewer than 2 valid bars.
    """
    c, h, lw = (np.asarray(v, dtype=float) for v in (close, high, low))
    if not (c.shape == h.shape == lw.shape) or c.ndim != 1:
        raise CostInputError("close, high and low must be one-dimensional arrays of the same length")
    if c.size < 2:
        return float("nan")
    with np.errstate(invalid="ignore", divide="ignore"):
        cl = np.log(c)
        eta = np.log((h + lw) / 2.0)
        prod = 4.0 * (cl[:-1] - eta[:-1]) * (cl[:-1] - eta[1:])
    prod = prod[np.isfinite(prod)]
    return float(math.sqrt(max(float(prod.mean()), 0.0))) if prod.size else float("nan")


def ohlc_half_spread(close: Sequence[float], high: Sequence[float], low: Sequence[float]) -> Dict[str, float]:
    """Half-spread proxy from OHLC bars: half of the mean of the two estimators that are finite."""
    cs, ar = corwin_schultz(high, low), abdi_ranaldo(close, high, low)
    vals = [v for v in (cs, ar) if math.isfinite(v)]
    full = float(np.mean(vals)) if vals else float("nan")
    return {"corwin_schultz": cs, "abdi_ranaldo": ar, "spread": full, "half_spread": full / 2.0}


def taker_cost(fee_taker: Optional[float], half_spread: Optional[float]) -> Optional[float]:
    """c_T = taker fee + half spread (one way); None if either is unknown."""
    if fee_taker is None or half_spread is None or not math.isfinite(half_spread):
        return None
    if half_spread < 0:
        raise CostInputError("half spread must be >= 0")
    return float(fee_taker) + float(half_spread)


def maker_cost(fee_maker: Optional[float], depth: Optional[float], markout: Optional[float]) -> Optional[float]:
    """
    c_M = maker fee − depth − markout (one way). `markout` is the signed markout of the fills at that depth,
    relative to the mid at the decision (negative = the mid moved against the fill). None if anything is unknown.
    A NEGATIVE value means the passive mode is paid to trade.
    """
    if fee_maker is None or depth is None or markout is None:
        return None
    if not (math.isfinite(depth) and math.isfinite(markout)):
        return None
    return float(fee_maker) - float(depth) - float(markout)


def effective_cost(taker: Optional[float], maker: Optional[float] = None) -> Dict[str, Optional[float]]:
    """
    The cost used by the ceilings. Pessimistic rule: the taker cost; the measured passive cost replaces it only if
    it is lower. A passive cost below zero is floored at 0 for the ceilings (a negative cost is a different regime:
    the bound of Prop. 4.11 applies, with the fill rate as the binding constraint) and flagged.
    """
    if taker is None and maker is None:
        return {"one_way": None, "round_trip": None, "mode": None, "negative_passive": None}
    if maker is not None and (taker is None or maker < taker):
        c, mode = max(maker, 0.0), "passive"
    else:
        c, mode = float(taker), "taker"
    return {"one_way": c, "round_trip": 2.0 * c, "mode": mode,
            "negative_passive": bool(maker is not None and maker < 0)}


def informed_adverse_selection(depth: float, sigma_info: float) -> float:
    """
    Adverse selection per fill against informed flow (C2 Prop. 4.1): a counterparty who knows V with V − F ~
    N(0, sigma_info^2) hits a bid at F − depth iff V < F − depth; then E[F − V | fill] = sigma lambda(depth/sigma),
    lambda = phi / Phi(−.) (inverse Mills ratio), which exceeds `depth` for every depth.
    """
    if sigma_info <= 0 or depth < 0:
        raise CostInputError("need sigma_info > 0 and depth >= 0")
    x = depth / sigma_info
    return float(sigma_info * math.exp(norm.logpdf(x) - norm.logsf(x)))


def passive_cost_lag_model(
    fee_maker: float, depth: float, sigma_per_sqrt_s: float, lag_s: float, informed_share: float
) -> float:
    """
    Passive cost in the lead–lag model of C2: c_M = fee − depth + omega a(depth), a = informed adverse selection
    with sigma_info = sigma sqrt(lag) (the information the counterparties have and the quoter lacks), omega = share
    of informed fills.
    """
    if not 0.0 <= informed_share <= 1.0 or lag_s <= 0:
        raise CostInputError("need 0 <= informed_share <= 1 and lag > 0")
    a = informed_adverse_selection(depth, sigma_per_sqrt_s * math.sqrt(lag_s))
    return fee_maker - depth + informed_share * a


def adverse_selection_bound(variance_proxy: float, fill_information: float, fill_probability: float) -> float:
    """
    Prop. 4.12: |a(x)| <= sqrt(2 v I(F; r | X = x) / phi(x)): a fill that carries no information about the return
    has no adverse selection.
    """
    if variance_proxy <= 0 or fill_information < 0 or not 0.0 < fill_probability <= 1.0:
        raise CostInputError("need v > 0, information >= 0, 0 < fill probability <= 1")
    return math.sqrt(2.0 * variance_proxy * fill_information / fill_probability)


def markout_summary(
    side: Sequence[float], mid_at_fill: Sequence[float], mid_later: Sequence[float]
) -> Dict[str, float]:
    """
    Signed relative markout of fills: side (+1 we bought, −1 we sold) × (mid later − mid at the fill) / mid at the
    fill; mean and standard error (plain; the caller supplies HAC errors when fills overlap).
    """
    s, m0, m1 = (np.asarray(v, dtype=float) for v in (side, mid_at_fill, mid_later))
    if not (s.shape == m0.shape == m1.shape):
        raise CostInputError("side, mid_at_fill and mid_later must have the same shape")
    ok = np.isfinite(m0) & np.isfinite(m1) & (m0 > 0)
    if ok.sum() == 0:
        return {"mean": float("nan"), "se": float("nan"), "n": 0.0}
    mk = s[ok] * (m1[ok] - m0[ok]) / m0[ok]
    se = float(mk.std(ddof=1) / math.sqrt(mk.size)) if mk.size > 1 else float("nan")
    return {"mean": float(mk.mean()), "se": se, "n": float(mk.size)}
