"""
research/datakit/hyperliquid_archive/markmath.py — pure maths of the Hyperliquid mark-price bracket (numpy only, no
I/O).

The mark price (docs, trading/robust-price-indices) is the median of three inputs
    C1 = O + EMA_150s(mid_HL − O)            O = oracle price, mid_HL = Hyperliquid mid
    C2 = median(best bid, best ask, last trade on Hyperliquid)
    C3 = weighted median of the perp mid prices on Binance (3), OKX (2), Bybit (2), Gate (1), MEXC (1)
    (if exactly two of the three exist, EMA_30s(C2) is added to the inputs of the median)
and margin, unrealised P&L and liquidations are valued at it. Observable here at one minute: an oracle proxy (Binance
index),
the CEX perpetual prices (C3 components) and the extremes of the Hyperliquid 4h / 1d bars. NOT observable: HL mid, bid,
ask,
last, inside the bar. The unobserved HL-local inputs are therefore replaced by four explicit scenarios (all oriented for
a
LONG book, i.e. "pessimistic" = low mark):

    mark_opt        C1 = O, C2 free  =>  median(O, C2, C3) <= max(O, C3) for any C2: the upper limit of the mark
                    (no local dislocation; equals O when the index is above the perps, as in a crash)
    mark_mid        C1 = O (1 + p~),  C2 = O (1 + d^)   with d^ the reconstructed relative HL deviation (CEX basis
    shape,
                    scaled so that its hourly mean equals the hourly average `premium` of fundingHistory, clipped to the
                    range
                    printed by the HL 4h bar) and p~ = EMA_150s(d^)
    mark_pess_sync  the HL bar low L is placed at the CEX panic minute t* (argmin of the CEX basket low inside the 4h
    bar):
                    value = mark_mid − max(mark_mid − L, 0) g(t), g = 1 on [t*−2 min, t*+2 min], exp(−(t−t*−2min)/150 s)
                    after, 0 before
    mark_pess_bar   the bar low L applied to the whole 240 minutes (extreme limit, no intra-bar timestamp)
    ordering enforced:  mark_pess_bar <= mark_pess_sync <= mark_mid <= mark_opt

`premium` is the HOURLY AVERAGE of 5-second samples  (max(impact_bid − O, 0) − max(O − impact_ask, 0)) / O  and is never
turned into a point price. Pointwise |sample| <= |mid − O| / O, hence |P̄_h| <= mean |mid deviation|: P̄_h is a lower
bound of
the average dislocation of the HL mid, used only as an integral constraint (`premium_constrained_deviation`) and as a
duration diagnostic (`dislocation_duration_bound`).
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

import numpy as np

TAU_S = 150.0  # C1 EMA time constant (docs: 150 s = 2.5 minutes)
TAU30_S = 30.0  # EMA of C2 added when exactly two of the three inputs exist
SYNC_HALF_WINDOW_S = 120.0  # ±2 minutes around the CEX panic minute
BASIS_EPS = 1e-6  # a CEX basis below 1e-4 % is "no stress" (declared)


# ── EMA ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def ema_irregular(t_s: np.ndarray, x: np.ndarray, tau_s: float = TAU_S, init: Optional[float] = None) -> np.ndarray:
    """
    EMA of an irregularly sampled series with alpha(dt) = 1 − exp(−dt / tau), dt = time since the previous VALID sample:
        s_i = s_{i-1} + alpha(t_i − t_{i-1}) (x_i − s_{i-1}).
    NaN samples do not update the state (the output there carries the previous state; NaN before the first valid
    sample).
    `init` seeds the state at the first valid sample's predecessor instant (None: the first valid sample is the state).
    Semigroup property: a constant input c from state s0 gives c + (s0 − c) exp(−T/tau) whatever the partition of T.
    """
    t = np.asarray(t_s, dtype=np.float64)
    v = np.asarray(x, dtype=np.float64)
    if t.shape != v.shape:
        raise ValueError("t_s and x must have the same shape")
    out = np.full(v.shape, np.nan)
    state = np.nan if init is None else float(init)
    last_t = t[0] if (init is not None and t.size) else np.nan
    for i in range(v.size):
        if np.isfinite(v[i]):
            if np.isnan(state):
                state = v[i]
            else:
                dt = t[i] - last_t
                if dt < 0:
                    raise ValueError("t_s must be non-decreasing")
                a = -np.expm1(-dt / tau_s)
                state = state + a * (v[i] - state)
            last_t = t[i]
        out[i] = state
    return out


def ema_hl_doc(t_s: np.ndarray, x: np.ndarray, tau_s: float = TAU_S) -> np.ndarray:
    """The update written in the Hyperliquid docs: N = N e^{-t/tau} + sample t,  D = D e^{-t/tau} + t,  ema = N / D
    (t = time since the last update). Same steady state as `ema_irregular`; differs in the transient. Used as a
    sensitivity.
    """
    t = np.asarray(t_s, dtype=np.float64)
    v = np.asarray(x, dtype=np.float64)
    out = np.full(v.shape, np.nan)
    n = d = 0.0
    last = np.nan
    started = False
    for i in range(v.size):
        if np.isfinite(v[i]):
            if not started:
                n, d, started = v[i], 1.0, True  # first sample: ema = sample
            else:
                dt = t[i] - last
                e = np.exp(-dt / tau_s)
                n = n * e + v[i] * dt
                d = d * e + dt
            last = t[i]
        out[i] = n / d if started else np.nan
    return out


# ── medians ──────────────────────────────────────────────────────────────────────────────────────────────────────
def weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    """Weighted median of the finite values: the smallest value whose cumulative weight reaches half the total; when the
    cumulative weight equals exactly half, the midpoint with the next value. NaN values are dropped (weights
    renormalise).
    """
    v = np.asarray(values, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64)
    ok = np.isfinite(v) & (w > 0)
    if not ok.any():
        return float("nan")
    v, w = v[ok], w[ok]
    o = np.argsort(v, kind="stable")
    v, w = v[o], w[o]
    cw = np.cumsum(w)
    half = 0.5 * cw[-1]
    k = int(np.searchsorted(cw, half, side="left"))
    if np.isclose(cw[k], half) and k + 1 < v.size:
        return float(0.5 * (v[k] + v[k + 1]))
    return float(v[k])


def weighted_median_rows(values: np.ndarray, weights: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Row-wise weighted median of an (n, k) matrix (NaN = source absent in that row).
    Returns (median (n,), used mask (n, k), total raw weight of the used sources (n,))."""
    v = np.asarray(values, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64)
    used = np.isfinite(v)
    tot = (used * w[None, :]).sum(axis=1)
    med = np.full(v.shape[0], np.nan)
    for i in np.flatnonzero(used.any(axis=1)):
        med[i] = weighted_median(v[i], w)
    return med, used, tot


def median3(a: np.ndarray, b: np.ndarray, c: np.ndarray, ema30_c2: Optional[np.ndarray] = None) -> np.ndarray:
    """Elementwise median of C1, C2, C3. When exactly two are finite and `ema30_c2` is given, the median is taken over
    the
    two plus EMA_30s(C2) (the docs' rule for a missing input); with fewer than two finite inputs the result is NaN."""
    stack = np.vstack([np.asarray(a, float), np.asarray(b, float), np.asarray(c, float)])
    fin = np.isfinite(stack)
    n = fin.sum(axis=0)
    out = np.full(stack.shape[1], np.nan)
    full = n == 3
    out[full] = np.median(stack[:, full], axis=0) if full.any() else out[full]
    two = n == 2
    if two.any() and ema30_c2 is not None:
        e = np.asarray(ema30_c2, float)
        for i in np.flatnonzero(two & np.isfinite(e)):
            out[i] = np.median(np.append(stack[fin[:, i], i], e[i]))
    return out


# ── premium as an integral constraint ──────────────────────────────────────────────────────────────────────────────
def premium_constrained_deviation(
    x: np.ndarray,
    hour_id: np.ndarray,
    premium_avg: Dict[int, float],
    lo: Optional[np.ndarray] = None,
    hi: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray, Dict[int, float]]:
    """
    Reconstructed relative deviation d^ of the HL mid from the oracle, minute by minute (central scenario).
    x          CEX basis (perp − index)/index per minute (NaN if unobserved): the SHAPE of the stress inside the hour
    hour_id    id of the funding row that averages each minute; premium_avg[hour id] = P̄_h (fundingHistory, an hourly
    mean)
    lo, hi     physical bounds of the deviation per minute: (HL 4h bar low / oracle − 1, HL 4h bar high / oracle − 1);
    the HL mid
               cannot leave the range printed by its own bar. None = unbounded.

    Because |sample premium| <= |mid − O| / O pointwise, P̄_h is a LOWER bound of the hourly mean |deviation|. The
    central
    estimate is the least dislocated path that honours it: d^ = clip(lambda x_s, lo, hi) with x_s the part of x having
    the sign of
    P̄_h, and lambda >= 0 the unique root of  mean_h(d^) = P̄_h  (monotone in lambda: bisection, no arbitrary cap).
    status codes per minute:
        0  constrained   the root exists
        1  constant      no stress of the sign of P̄_h in the hour: d^ = P̄_h (clipped), the premium itself
        2  no_premium    no funding row: d^ = the CEX basis clipped to the bar range (lambda = 1), flagged; NaN where
                         the basis is NaN. Never C1 = O: that is the `mark_opt` scenario only
        3  pinned        even with every stressed minute at the physical bound the mean cannot reach P̄_h: d^ = the
        bound there
    Returns (d^, status, lambda by hour id; inf when pinned).
    """
    x = np.asarray(x, float)
    h = np.asarray(hour_id)
    lo_a = np.full(x.shape, -np.inf) if lo is None else np.where(np.isfinite(lo), lo, -np.inf)
    hi_a = np.full(x.shape, np.inf) if hi is None else np.where(np.isfinite(hi), hi, np.inf)
    d = np.zeros(x.shape)
    status = np.full(x.shape, 2, dtype=np.int8)
    lam: Dict[int, float] = {}
    for hid in np.unique(h):
        idx = np.flatnonzero(h == hid)
        p = premium_avg.get(int(hid), np.nan)
        if not np.isfinite(p):
            # no funding row: NOT "no dislocation" and never C1 = O. The CEX basis itself (lambda = 1, no premium to
            # constrain it) clipped to the range of the HL bar is the only information left; flagged 2.
            idx = np.flatnonzero(h == hid)
            d[idx] = np.where(np.isfinite(x[idx]), np.minimum(np.maximum(x[idx], lo_a[idx]), hi_a[idx]), np.nan)
            continue
        xs = x[idx]
        ok = np.isfinite(xs)
        sgn = np.sign(p)
        xsh = np.where(ok & (np.sign(xs) == sgn) & (sgn != 0), xs, 0.0)  # stress of the sign of the premium only
        l_i, h_i = lo_a[idx], hi_a[idx]

        def mean_d(lmb: float) -> float:
            return float(np.mean(np.where(ok, np.minimum(np.maximum(lmb * xsh, l_i), h_i), 0.0)))

        if p == 0.0:
            d[idx], status[idx], lam[int(hid)] = 0.0, 0, 0.0
        elif not (np.abs(xsh) > BASIS_EPS).any():
            d[idx] = np.minimum(np.maximum(p, l_i), h_i)
            status[idx] = 1
        else:
            tgt = abs(float(p))

            def u(lmb: float) -> float:  # |hourly mean| of the candidate path: nondecreasing in lambda
                return abs(mean_d(lmb))

            top = 1.0
            while u(top) < tgt and top < 1e12:
                top *= 2.0
            if u(top) < tgt - 1e-15:  # even every stressed minute at its physical bound cannot reach the premium:
                # the premium says the dislocation lasted longer than the CEX stress shows -> a flat floor at P̄ under
                # the pinned stress
                flat = np.minimum(np.maximum(p, l_i), h_i)
                pinned = np.minimum(np.maximum(top * xsh, l_i), h_i)
                d[idx] = np.where(ok, np.minimum(pinned, flat) if sgn < 0 else np.maximum(pinned, flat), flat)
                status[idx], lam[int(hid)] = 3, float("inf")
            else:
                a_, b_ = 0.0, top
                for _ in range(100):
                    m_ = 0.5 * (a_ + b_)
                    if u(m_) < tgt:
                        a_ = m_
                    else:
                        b_ = m_
                lmb = 0.5 * (a_ + b_)
                d[idx] = np.where(ok, np.minimum(np.maximum(lmb * xsh, l_i), h_i), 0.0)
                status[idx], lam[int(hid)] = 0, lmb
    return d, status, lam


def dislocation_duration_bound(premium_avg: float, max_dev: float, hour_s: float = 3600.0) -> Dict[str, float]:
    """
    Integral diagnostic of one hour. |sample| <= |mid − O|/O <= D (D = largest relative HL dislocation of the hour, from
    the
    bar low vs the index), so |P̄| <= D f with f the fraction of the hour with a non-zero dislocation:
        ratio  rho = |P̄| / D          (0: the tear lasted seconds, EMA_150s barely moves; ~1: it lasted the whole hour)
        duration lower bound  = min(hour, rho * hour)  seconds.
    No threshold is applied here: the numbers are stored and interpreted by the reader.
    """
    if not (np.isfinite(premium_avg) and np.isfinite(max_dev)) or max_dev == 0:
        return {"rho": float("nan"), "min_duration_s": float("nan")}
    rho = abs(premium_avg) / abs(max_dev)
    return {"rho": float(rho), "min_duration_s": float(min(1.0, rho) * hour_s)}


# ── scenarios ────────────────────────────────────────────────────────────────────────────────────────────────────
def sync_gate(
    t_ms: np.ndarray, t_star_ms: float, tau_s: float = TAU_S, half_window_s: float = SYNC_HALF_WINDOW_S
) -> np.ndarray:
    """g(t): 0 before t*−2 min, 1 on [t*−2 min, t*+2 min], exp(−(t − t* − 2 min)/tau) after."""
    t = np.asarray(t_ms, dtype=np.float64) / 1000.0
    ts = t_star_ms / 1000.0
    g = np.zeros(t.shape)
    inside = (t >= ts - half_window_s) & (t <= ts + half_window_s)
    after = t > ts + half_window_s
    g[inside] = 1.0
    g[after] = np.exp(-(t[after] - (ts + half_window_s)) / tau_s)
    return g


def pess_sync(base: np.ndarray, low: float, gate: np.ndarray) -> np.ndarray:
    """base − max(base − L, 0) g : the bar low is reached only where the gate is 1 and never raises the base."""
    if not np.isfinite(low):
        return np.full(np.shape(base), np.nan)
    b = np.asarray(base, float)
    return b - np.maximum(b - low, 0.0) * gate


def enforce_bracket(
    pess_bar: np.ndarray, pess_sync_: np.ndarray, mid: np.ndarray, opt: np.ndarray
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """pess_bar <= pess_sync <= mid <= opt, elementwise, by successive minima from the top. NaN propagates (np.minimum):
    a minute without an HL bar keeps NaN in both pessimistic columns instead of inheriting the value above."""
    mid_ = np.minimum(mid, opt)
    sync_ = np.minimum(pess_sync_, mid_)
    bar_ = np.minimum(pess_bar, sync_)
    return bar_, sync_, mid_, opt


def gap_ages(valid: np.ndarray) -> np.ndarray:
    """Minutes since the last observed sample at each position (0 = observed now, inf before the first)."""
    v = np.asarray(valid, bool)
    age = np.full(v.shape, np.inf)
    last = -1
    for i in range(v.size):
        if v[i]:
            last = i
        if last >= 0:
            age[i] = i - last
    return age


def carry_forward(x: np.ndarray, max_gap: int) -> np.ndarray:
    """Forward fill of at most `max_gap` consecutive missing minutes (max_gap = 0: no carry)."""
    x = np.asarray(x, float)
    age = gap_ages(np.isfinite(x))
    out = x.copy()
    last = np.nan
    for i in range(x.size):
        if np.isfinite(x[i]):
            last = x[i]
        elif age[i] <= max_gap and np.isfinite(last):
            out[i] = last
    return out
