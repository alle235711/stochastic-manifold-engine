"""
§1 — exact P&L identity of a market maker marked to mid (C1_THEORY.md §1, Proposition 1.1, DIMOSTRATO).

Notation (all arrays indexed by fill j, in time order — order is irrelevant for the identity):
    s_j   side, +1 = we BUY (our bid was hit), −1 = we SELL
    q_j   quantity > 0 (base units)
    p_j   execution price
    m_j   mid at the fill ("pre-trade mid": last mid strictly before t_j — any choice keeps the identity exact)
    mu_j  mid at u_j = min(t_j + tau, T)          (markout horizon)
    m_T   mid at the end of the period, m_0 mid at its start, Q_0 initial inventory
    fee_j fee paid in quote currency (negative = rebate); None = unknown (then no net figure exists)
    F     funding paid in quote currency over the period (perpetuals; 0 for spot)

    Pi_T := (X_T + Q_T m_T) − (X_0 + Q_0 m_0)
          = Q_0 (m_T − m_0)                          initial inventory carry
          + sum s_j q_j (m_j  − p_j)                 spread captured
          + sum s_j q_j (mu_j − m_j)                 markout (adverse selection if negative)
          + sum s_j q_j (m_T  − mu_j)                residual inventory
          − sum fee_j − F
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Dict, Optional, Sequence

import numpy as np


@dataclass(frozen=True)
class PnLDecomposition:
    initial_inventory: float
    spread: float
    markout: float
    inventory: float
    funding: float  # paid (positive = cost)
    fees: Optional[float]  # paid (positive = cost); None = unknown
    gross: float  # everything except fees
    net: Optional[float]  # gross − fees, None if fees unknown

    def as_dict(self) -> Dict[str, Optional[float]]:
        return asdict(self)


def _arr(x: Sequence[float]) -> np.ndarray:
    return np.asarray(x, dtype=float).reshape(-1)


def decompose(
    side: Sequence[float],
    qty: Sequence[float],
    price: Sequence[float],
    mid_fill: Sequence[float],
    mid_horizon: Sequence[float],
    mid_end: float,
    fees: Optional[Sequence[float]] = None,
    *,
    q0: float = 0.0,
    mid_start: Optional[float] = None,
    funding_paid: float = 0.0,
) -> PnLDecomposition:
    """Right-hand side of the identity. `fees=None` means unknown (net is None, never a default)."""
    s, q, p = _arr(side), _arr(qty), _arr(price)
    m, mu = _arr(mid_fill), _arr(mid_horizon)
    n = s.size
    if not (q.size == p.size == m.size == mu.size == n):
        raise ValueError("side, qty, price, mid_fill, mid_horizon must have the same length")
    if np.any((s != 1.0) & (s != -1.0)):
        raise ValueError("side must be +1 (buy) or -1 (sell)")
    if q0 != 0.0 and mid_start is None:
        raise ValueError("mid_start is required when q0 != 0")
    sq = s * q
    init = float(q0 * (mid_end - mid_start)) if q0 != 0.0 else 0.0
    spread = float(np.sum(sq * (m - p)))
    markout = float(np.sum(sq * (mu - m)))
    inv = float(np.sum(sq * (mid_end - mu)))
    gross = init + spread + markout + inv - float(funding_paid)
    fee_total: Optional[float] = None
    if fees is not None:
        f = _arr(fees)
        if f.size != n:
            raise ValueError("fees must have one entry per fill")
        fee_total = float(np.sum(f))
    return PnLDecomposition(
        initial_inventory=init,
        spread=spread,
        markout=markout,
        inventory=inv,
        funding=float(funding_paid),
        fees=fee_total,
        gross=gross,
        net=None if fee_total is None else gross - fee_total,
    )


def direct_pnl(
    side: Sequence[float],
    qty: Sequence[float],
    price: Sequence[float],
    mid_end: float,
    fees: Optional[Sequence[float]] = None,
    *,
    q0: float = 0.0,
    mid_start: Optional[float] = None,
    funding_paid: float = 0.0,
) -> float:
    """Left-hand side: cash and inventory accounting, (X_T + Q_T m_T) − (X_0 + Q_0 m_0), with X_0 = 0."""
    s, q, p = _arr(side), _arr(qty), _arr(price)
    cash = -float(np.sum(s * q * p)) - float(funding_paid)
    if fees is not None:
        cash -= float(np.sum(_arr(fees)))
    q_end = q0 + float(np.sum(s * q))
    start_value = q0 * mid_start if q0 != 0.0 else 0.0
    return cash + q_end * mid_end - start_value


def mid_strictly_before(ts: Sequence[int], mid_ts: Sequence[int], mid_val: Sequence[float]) -> np.ndarray:
    """Mid of the last book event with timestamp < ts (NaN if none): the causal 'pre-trade' mid."""
    mt = np.asarray(mid_ts)
    mv = np.asarray(mid_val, dtype=float)
    idx = np.searchsorted(mt, np.asarray(ts), side="left") - 1
    out = np.full(idx.shape, np.nan)
    ok = idx >= 0
    out[ok] = mv[idx[ok]]
    return out


def mid_at_or_before(ts: Sequence[int], mid_ts: Sequence[int], mid_val: Sequence[float]) -> np.ndarray:
    """Mid of the last book event with timestamp <= ts (NaN if none)."""
    mt = np.asarray(mid_ts)
    mv = np.asarray(mid_val, dtype=float)
    idx = np.searchsorted(mt, np.asarray(ts), side="right") - 1
    out = np.full(idx.shape, np.nan)
    ok = idx >= 0
    out[ok] = mv[idx[ok]]
    return out


def funding_paid(inventory_at_settlement: Sequence[float], mark: Sequence[float], rate: Sequence[float]) -> float:
    """Perpetual funding paid over a period: sum_k Q(t_k) * mark_k * r_k (r > 0: longs pay shorts)."""
    return float(np.sum(_arr(inventory_at_settlement) * _arr(mark) * _arr(rate)))


@dataclass(frozen=True)
class DailyMetrics:
    ret: float  # R_d = Pi_d / C
    ret_net: Optional[float]
    bh: float  # buy-and-hold of the same asset over the same day: m_end / m_start − 1
    excess_vs_bh: float  # D_d = R_d − BH_d   (the user's edge metric, gross)
    excess_vs_bh_net: Optional[float]


def daily_metrics(
    pnl_gross: float, pnl_net: Optional[float], capital: float, mid_start: float, mid_end: float
) -> DailyMetrics:
    """§1.4: return on capital and the buy-and-hold comparison (capital C fully invested in the asset)."""
    if capital <= 0:
        raise ValueError("capital must be positive")
    r = pnl_gross / capital
    rn = None if pnl_net is None else pnl_net / capital
    bh = mid_end / mid_start - 1.0
    return DailyMetrics(r, rn, bh, r - bh, None if rn is None else rn - bh)
