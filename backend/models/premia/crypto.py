"""
crypto.py — the pre-registered crypto premia of docs/research/premia_x2/prereg.py on a daily panel (pure: arrays in,
arrays out; no I/O). Day d: decision at 00:00 UTC with the close C[d] (= price at 00:00 d, last bar before the
decision), fill at the open O[d] of the 01:00 bar, holding return R[d] = O_exit[d] / O[d] - 1 to 01:00 d+1, funding
F[d] = sum of settlements in (01:00 d, 01:00 d+1] (positive => longs pay).

Every quantity used at day d is a function of C[: d + 1] only (no look-ahead; tested by truncation invariance).
"""

from __future__ import annotations

from typing import Dict, Sequence

import numpy as np

LOOKBACKS = (7, 30, 90)
SIGMA_TARGET = 0.40
HALFLIFE = 30.0
MIN_VOL_OBS = 30


def trend_signal(C: np.ndarray, lookbacks: Sequence[int] = LOOKBACKS) -> np.ndarray:
    """s[d, i] = mean_h sign(log C[d] - log C[d-h]); NaN without C[d-max(h)]. C: (D, N) with NaN where absent."""
    lc = np.log(C)
    D = C.shape[0]
    out = np.zeros_like(C, dtype=float)
    for h in lookbacks:
        past = np.full_like(lc, np.nan)
        past[h:] = lc[:-h]
        out += np.sign(lc - past)
    out /= len(lookbacks)
    hmax = max(lookbacks)
    valid = np.full_like(lc, False, dtype=bool)
    valid[hmax:] = np.isfinite(lc[hmax:]) & np.isfinite(lc[:-hmax])
    out[~valid] = np.nan
    assert out.shape[0] == D
    return out


def ewma_vol(C: np.ndarray, halflife: float = HALFLIFE, min_obs: int = MIN_VOL_OBS, periods: float = 365.0
             ) -> np.ndarray:
    """Annualised EWMA volatility of daily close-to-close log returns known at d (returns up to C[d])."""
    lam = 0.5 ** (1.0 / halflife)
    lc = np.log(C)
    r = np.full_like(lc, np.nan)
    r[1:] = lc[1:] - lc[:-1]
    D, N = C.shape
    out = np.full((D, N), np.nan)
    for i in range(N):
        v, cnt = np.nan, 0
        for d in range(D):
            x = r[d, i]
            if np.isfinite(x):
                v = x * x if not np.isfinite(v) else lam * v + (1 - lam) * x * x
                cnt += 1
            elif not np.isfinite(C[d, i]):
                v, cnt = np.nan, 0  # history broken (symbol absent): restart
            if cnt >= min_obs and np.isfinite(v):
                out[d, i] = np.sqrt(v * periods)
    return out


def trend_weights(C: np.ndarray, members: np.ndarray, tradable: np.ndarray) -> np.ndarray:
    """w[d, i] = s (0.40 / sigma_hat) / N_d over members with a valid signal, vol and a fill price at d."""
    s = trend_signal(C)
    sig = ewma_vol(C)
    ok = members & tradable & np.isfinite(s) & np.isfinite(sig) & (sig > 0)
    n = ok.sum(axis=1, keepdims=True).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        w = np.where(ok, s * (SIGMA_TARGET / sig) / np.where(n > 0, n, 1.0), 0.0)
    return np.nan_to_num(w)


def equal_weights(members: np.ndarray, tradable: np.ndarray) -> np.ndarray:
    ok = members & tradable
    n = ok.sum(axis=1, keepdims=True).astype(float)
    return np.where(ok, 1.0 / np.where(n > 0, n, 1.0), 0.0)


def unit_returns(w: np.ndarray, R: np.ndarray, F: np.ndarray, cost: np.ndarray) -> Dict[str, np.ndarray]:
    """Net unit return per day: sum w R - sum w F - sum c |w_d - w_{d-1}| (absent R/F count as 0 for w = 0)."""
    Rz = np.where(np.isfinite(R), R, 0.0)
    Fz = np.where(np.isfinite(F), F, 0.0)
    if np.any((w != 0) & ~np.isfinite(R)):
        raise ValueError("a position has no holding return")
    prev = np.vstack([np.zeros((1, w.shape[1])), w[:-1]])
    turn = np.abs(w - prev)
    gross = (w * Rz).sum(axis=1)
    fund = (w * Fz).sum(axis=1)
    c = (turn * cost[None, :]).sum(axis=1)
    return {"x": gross - fund - c, "gross": gross, "funding_paid": fund, "cost": c,
            "turnover": turn.sum(axis=1), "gross_notional": np.abs(w).sum(axis=1)}


def cap_leverage(x_unit_parts: Dict[str, np.ndarray], k: float, cap: float) -> np.ndarray:
    """Account return per day at leverage k with a hard cap on gross notional: on a day with k G_d > cap the
    whole book of that day is scaled by cap / (k G_d) (decided at d: G_d is known at the decision)."""
    G = x_unit_parts["gross_notional"]
    scale = np.where(k * G > cap, cap / np.maximum(k * G, 1e-300), 1.0)
    return k * scale * x_unit_parts["x"]


def carry_account(Ps: np.ndarray, Pp: np.ndarray, Hp: np.ndarray, F: np.ndarray, L: float, c_spot: float,
                  c_perp: float, band=(0.75, 1.25), closeout: float = 0.5) -> Dict[str, np.ndarray]:
    """Cash-and-carry account over N coins with equal notional: long spot (fully paid) + short perp (margin N/L,
    cross). Ps, Pp: (D+1, N) fill prices at 01:00 (spot, perp); Hp: (D, N) perp high in (01:00 d, 01:00 d+1];
    F: (D, N) funding received by the short. Rebalance to target when the margin equity leaves band x initial
    margin; ESMA-style close-out (positions closed and reopened at the high, full costs) if the equity at the
    perp high falls below `closeout` x initial margin. Returns daily account returns and counters."""
    D, N = F.shape
    E = 1.0
    notional_total = E / (1.0 + 1.0 / L)
    q = np.full(N, notional_total / N)       # perp short notional (value) per coin
    vs = q.copy()                            # spot value per coin
    m = notional_total / L                   # margin equity
    cost0 = (c_spot + c_perp) * notional_total
    m -= cost0                               # entry costs paid from the margin account
    ret = np.zeros(D)
    n_reb = n_close = 0
    e_prev = 1.0  # equity before the entry costs
    for d in range(D):
        rs = Ps[d + 1] / Ps[d] - 1.0
        rp = Pp[d + 1] / Pp[d] - 1.0
        # intraday worst case for the short: equity at the high of the perp
        hi = Hp[d] / Pp[d] - 1.0
        im = q.sum() / L
        m_at_high = m - float(q @ np.maximum(hi, 0.0))
        m += -float(q @ rp) + float(q @ np.nan_to_num(F[d]))
        vs = vs * (1.0 + rs)
        q = q * (1.0 + rp)
        closed = m_at_high < closeout * im
        im_now = q.sum() / L
        if closed or m < band[0] * im_now or m > band[1] * im_now:
            e = vs.sum() + m
            tgt = e / (1.0 + 1.0 / L) / N
            traded_s = np.abs(vs - tgt).sum()
            traded_p = (q.sum() + tgt * N) if closed else np.abs(q - tgt).sum()
            fee = c_spot * traded_s + c_perp * traded_p
            vs = np.full(N, tgt)
            q = np.full(N, tgt)
            m = e - vs.sum() - fee
            n_reb += 1
            n_close += int(closed)
        e1 = vs.sum() + m
        ret[d] = e1 / e_prev - 1.0
        e_prev = e1
    return {"r": ret, "rebalances": n_reb, "closeouts": n_close}
