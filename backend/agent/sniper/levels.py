"""
agent/sniper/levels.py — horizon volatility, direction rules, levels and null
probabilities of the simulated intraday signals (pure; no I/O, no state).
================================================================================
Bars of width Delta (5m or 15m), regular NYSE hours only; session t, slots
k = 1..n_b (1-based in the formulas, 0-based in the arrays).

Returns (causal, the overnight gap is excluded):
    r_{t,1} = ln(C_{t,1} / O_{t,1}),   r_{t,k} = ln(C_{t,k} / C_{t,k-1}).

Intraday seasonality profile over the last W_p complete sessions strictly
before t:
    v_k = sum_s r_{s,k}^2 / sum_s sum_j r_{s,j}^2,   sum_k v_k = 1,
    V_k = sum_{j<=k} v_j.

Session variance: RV^w_s = (1/n_b) sum_k r_{s,k}^2 / v_k, so that
E[RV^w_s] = Sigma when E[r_{s,k}^2] = Sigma v_k. The forecast Sigma_hat_t is
the EWMA (lambda = 0.94) of RV^w over the complete sessions before t (at most
`max_sessions` of them, oldest first), initialised with the mean of the first
`n_init`; it is computed once with the data available at the open of t and
then frozen for the whole session. Every RV^w uses the profile of session t
(the profile is itself a function of data before t), so the whole state is a
function of the sessions strictly before t: changing anything at or after t
cannot change it (causality).

Score of bar k:   z_{t,k} = ln(C_{t,k} / O_{t,1}) / sqrt(Sigma_hat_t V_k).

Levels: horizon H = min(H_max, n_b - k) bars; horizon scale
S = sqrt(Sigma_hat_t sum_{j=k+1}^{k+H} v_j); reference E_ref = C_{t,k};
simulated entry E = O_{t,k+1} (1 +- spread/2) (+ LONG, - SHORT);
a = k_tp S, b = k_sl S; LONG: TP = E e^a, SL = E e^-b; SHORT: TP = E e^-a,
SL = E e^b. Exit at the Close of bar k+H at the latest (never overnight).

Null hypothesis H0: the price is a martingale over the horizon. In variance
time the log-price x = ln(P/E) is a Brownian motion with drift -1/2 (unit
variance), scale function s(x) = e^x, horizon T = S^2:
    P_inf_TP(LONG)  = (1 - e^-b) / (e^a - e^-b)
    P_inf_TP(SHORT) = (e^b - 1) / (e^b - e^-a)
and, by optional stopping (bounded stopping time), E_H0[P_tau / E - 1] = 0
for every TP, SL and expiry: the expected net result of a trade under H0 is
minus its round-trip costs.

Finite horizon (Cox & Miller 1965, §5.7): for the drifted Brownian motion on
(l, u) with absorbing barriers, started at 0, L = u - l, y0 = -l and
lambda_n = mu^2/2 + n^2 pi^2 / (2 L^2), the exit densities through the
upper and the lower barrier are
    f_u(t) = e^{mu u} (pi/L^2) sum_n n (-1)^{n+1} sin(n pi y0 / L) e^{-lambda_n t}
    f_l(t) = e^{mu l} (pi/L^2) sum_n n            sin(n pi y0 / L) e^{-lambda_n t}
so P(exit through u before T) = P_inf_u - e^{mu u} (pi/L^2)
sum_n n (-1)^{n+1} sin(n pi y0/L) e^{-lambda_n T} / lambda_n (and likewise for
l): the tail series converges like exp(-n^2), the infinite-horizon part is
the closed form above. LONG: u = a (TP), l = -b (SL); SHORT: u = b (SL),
l = -a (TP).

The direction rules and z* = 2.0 are DECLARED hypotheses, not validated
(status "uncalibrated" in sniper_signals_config.json).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

LONG, SHORT = "LONG", "SHORT"
DIRECTIONS = (LONG, SHORT)
RULES = ("breakout_z", "reversion_z", "s0_filter")
MU_H0 = -0.5                      # drift of ln P in variance time under H0


# ── returns, profile, variance ───────────────────────────────────────────
def session_returns(opens: Sequence[float], closes: Sequence[float]
                    ) -> np.ndarray:
    """r_1 = ln(C_1/O_1), r_k = ln(C_k/C_{k-1}): no overnight gap."""
    o = np.asarray(opens, dtype=float)
    c = np.asarray(closes, dtype=float)
    if o.shape != c.shape or o.ndim != 1 or o.size == 0:
        raise ValueError("opens and closes: equal non-empty 1-d arrays")
    if not (np.all(np.isfinite(o)) and np.all(np.isfinite(c)) and
            np.all(o > 0) and np.all(c > 0)):
        raise ValueError("prices must be finite and > 0")
    r = np.empty_like(c)
    r[0] = math.log(c[0] / o[0])
    r[1:] = np.log(c[1:] / c[:-1])
    return r


def intraday_profile(returns: Sequence[Sequence[float]]) -> np.ndarray:
    """v_k = sum_s r_{s,k}^2 / sum_{s,j} r_{s,j}^2 over equal-length
    sessions; ValueError when a slot (or the total) has zero variance."""
    R = np.asarray(returns, dtype=float)
    if R.ndim != 2 or R.shape[0] == 0 or R.shape[1] == 0:
        raise ValueError("returns: a non-empty sessions x slots matrix")
    num = np.sum(R * R, axis=0)
    den = float(np.sum(num))
    if not den > 0 or np.any(num <= 0):
        raise ValueError("degenerate profile: a slot has zero variance")
    return num / den


def weighted_rv(r: Sequence[float], v: Sequence[float]) -> float:
    """RV^w = (1/n_b) sum_k r_k^2 / v_k."""
    r = np.asarray(r, dtype=float)
    v = np.asarray(v, dtype=float)
    if r.shape != v.shape:
        raise ValueError("r and v must have the same length")
    return float(np.mean(r * r / v))


def ewma_forecast(rv: Sequence[float], lam: float = 0.94, n_init: int = 10
                  ) -> float:
    """Initialised with the mean of the first n_init values, then
    sigma <- lam sigma + (1 - lam) rv for the rest; the result is the
    forecast for the session after the last value."""
    x = [float(v) for v in rv]
    if len(x) < n_init or n_init < 1:
        raise ValueError(f"EWMA needs >= {n_init} sessions, got {len(x)}")
    if not 0.0 < lam < 1.0:
        raise ValueError("lambda must lie in (0, 1)")
    s = float(np.mean(x[:n_init]))
    for v in x[n_init:]:
        s = lam * s + (1.0 - lam) * v
    return s


@dataclass(frozen=True)
class VolState:
    """Profile and variance forecast of one session (frozen at its open)."""
    session: str
    n_b: int
    v: Tuple[float, ...]
    sigma2: float
    profile_sessions: Tuple[str, ...]
    ewma_sessions: Tuple[str, ...]

    @property
    def V(self) -> np.ndarray:
        return np.cumsum(np.asarray(self.v, dtype=float))

    def as_dict(self) -> Dict:
        return {"session": self.session, "n_b": self.n_b,
                "v": list(self.v), "sigma2": self.sigma2,
                "profile_sessions": list(self.profile_sessions),
                "ewma_sessions": list(self.ewma_sessions)}


def vol_state(session: str, history: Sequence[Tuple[str, Sequence[float]]],
              n_b: int, profile_sessions: int = 20, lam: float = 0.94,
              n_init: int = 10, max_sessions: int = 40) -> VolState:
    """history: (session, returns) of COMPLETE full sessions, oldest first.
    Only sessions strictly before `session` are used (anything else is
    ignored), and of those the last `max_sessions`. ValueError when there are
    fewer than max(profile_sessions, n_init) of them or the profile is
    degenerate."""
    past = [(s, np.asarray(r, dtype=float)) for s, r in history
            if s < session]
    past.sort(key=lambda x: x[0])
    if any(r.shape != (n_b,) for _, r in past):
        raise ValueError(f"every history session must have {n_b} returns")
    need = max(profile_sessions, n_init)
    if len(past) < need:
        raise ValueError(f"{len(past)} complete sessions before {session}, "
                         f"need {need}")
    past = past[-max_sessions:]
    prof = past[-profile_sessions:]
    v = intraday_profile([r for _, r in prof])
    rv = [weighted_rv(r, v) for _, r in past]
    sigma2 = ewma_forecast(rv, lam, n_init)
    return VolState(session, n_b, tuple(float(x) for x in v), sigma2,
                    tuple(s for s, _ in prof), tuple(s for s, _ in past))


def score(close_k: float, open_1: float, sigma2: float, V_k: float) -> float:
    """z_{t,k} = ln(C_k / O_1) / sqrt(Sigma_hat V_k)."""
    if not (close_k > 0 and open_1 > 0 and sigma2 > 0 and V_k > 0):
        raise ValueError("score needs positive prices, variance and V_k")
    return math.log(close_k / open_1) / math.sqrt(sigma2 * V_k)


# ── direction rules (declared hypotheses) ────────────────────────────────
def direction(rule: str, z: Optional[float], z_star: float,
              s0_long: Optional[bool] = None) -> Optional[str]:
    """LONG / SHORT / None under the rule (spec §3.2)."""
    if rule == "s0_filter":
        return LONG if s0_long else None
    if z is None or not math.isfinite(z):
        return None
    if rule == "breakout_z":
        return LONG if z >= z_star else SHORT if z <= -z_star else None
    if rule == "reversion_z":
        return LONG if z <= -z_star else SHORT if z >= z_star else None
    raise ValueError(f"unknown direction rule {rule!r}")


# ── levels ───────────────────────────────────────────────────────────────
def horizon_bars(k: int, n_b: int, h_max: int) -> int:
    """H = min(H_max, n_b - k): exit at the close of bar k+H <= n_b."""
    if not 1 <= k <= n_b:
        raise ValueError("slot k must lie in 1..n_b")
    return min(int(h_max), int(n_b - k))


def horizon_scale(sigma2: float, v: Sequence[float], k: int, H: int
                  ) -> float:
    """S = sqrt(Sigma_hat sum_{j=k+1}^{k+H} v_j) (k 1-based)."""
    v = np.asarray(v, dtype=float)
    if H < 1 or k + H > v.size:
        raise ValueError("horizon outside the session")
    return math.sqrt(sigma2 * float(np.sum(v[k:k + H])))


def entry_price(open_next: float, side: str, spread: float) -> float:
    """E = O_{k+1} (1 + spread/2) LONG, (1 - spread/2) SHORT."""
    if side not in DIRECTIONS:
        raise ValueError(f"side must be LONG or SHORT, got {side!r}")
    if not open_next > 0 or spread < 0 or spread >= 2:
        raise ValueError("open > 0 and 0 <= spread < 2 required")
    return open_next * (1.0 + 0.5 * spread if side == LONG else
                        1.0 - 0.5 * spread)


def barriers(entry: float, side: str, a: float, b: float
             ) -> Tuple[float, float]:
    """(TP, SL): LONG E e^a, E e^-b; SHORT E e^-a, E e^b."""
    if side == LONG:
        return entry * math.exp(a), entry * math.exp(-b)
    if side == SHORT:
        return entry * math.exp(-a), entry * math.exp(b)
    raise ValueError(f"side must be LONG or SHORT, got {side!r}")


@dataclass(frozen=True)
class Levels:
    side: str
    k: int
    H: int
    S: float
    a: float
    b: float
    k_tp: float
    k_sl: float
    e_ref: float
    tp_ref: float
    sl_ref: float
    p_tp_T: float
    p_sl_T: float
    p_tp_inf: float
    extra: Dict = field(default_factory=dict)

    @property
    def rr(self) -> float:
        return self.k_tp / self.k_sl


def make_levels(side: str, k: int, n_b: int, close_k: float,
                vol: VolState, k_tp: float, k_sl: float, h_max: int
                ) -> Levels:
    """Provisional levels on E_ref = C_k (before the fill) and the null
    probabilities (they depend on a, b, S only, not on the entry price)."""
    H = horizon_bars(k, n_b, h_max)
    S = horizon_scale(vol.sigma2, vol.v, k, H)
    a, b = k_tp * S, k_sl * S
    tp, sl = barriers(close_k, side, a, b)
    p_tp, p_sl, _ = exit_probabilities(a, b, S * S, side)
    return Levels(side, k, H, S, a, b, k_tp, k_sl, close_k, tp, sl, p_tp,
                  p_sl, p_tp_infinite(a, b, side))


# ── null probabilities ───────────────────────────────────────────────────
def p_tp_infinite(a: float, b: float, side: str) -> float:
    """P(TP before SL) with no expiry, under H0 (scale function e^x)."""
    if not (a > 0 and b > 0):
        raise ValueError("a and b must be > 0")
    if side == LONG:
        return -math.expm1(-b) / (math.expm1(a) - math.expm1(-b))
    if side == SHORT:
        return math.expm1(b) / (math.expm1(b) - math.expm1(-a))
    raise ValueError(f"side must be LONG or SHORT, got {side!r}")


def _hit_infinite(lo: float, u: float, mu: float = MU_H0
                  ) -> Tuple[float, float]:
    """(P exit at u, P exit at lo) with no expiry, start 0, drift mu."""
    if mu == 0.0:
        pu = -lo / (u - lo)
    else:
        # scale function s(x) = exp(-2 mu x)
        c = -2.0 * mu
        su, sl = math.expm1(c * u), math.expm1(c * lo)
        pu = -sl / (su - sl)
    return pu, 1.0 - pu


def _tail_terms(lo: float, u: float, T: float, mu: float,
                max_terms: int = 1_000_000) -> Tuple[float, float]:
    """sum_n of the e^{-lambda_n T} / lambda_n tails (upper, lower), with
    their e^{mu x} (pi/L^2) prefactors."""
    L = u - lo
    y0 = -lo
    # lambda_n T >= 40 + log terms: the neglected tail is below e^-40
    n_max = int(math.ceil(L / math.pi * math.sqrt(2.0 * 45.0 / T))) + 2
    if n_max > max_terms:
        raise ValueError("horizon too short for the eigenfunction series")
    n = np.arange(1, n_max + 1, dtype=float)
    lam = 0.5 * mu * mu + (n * math.pi / L) ** 2 / 2.0
    w = n * np.sin(n * math.pi * y0 / L) * np.exp(-lam * T) / lam
    sign = np.where(n % 2 == 1, 1.0, -1.0)          # (-1)^(n+1)
    k = math.pi / (L * L)
    upper = math.exp(mu * u) * k * float(np.sum(sign * w))
    lower = math.exp(mu * lo) * k * float(np.sum(w))
    return upper, lower


def exit_probabilities(a: float, b: float, T: float, side: str,
                       mu: float = MU_H0) -> Tuple[float, float, float]:
    """(P_TP, P_SL, P_expiry) before the horizon T (variance time) under
    H0: Brownian motion with drift mu on (-b, a) (LONG) or (-a, b) (SHORT),
    absorbing barriers, started at 0 (Cox-Miller eigenfunction series)."""
    if not (a > 0 and b > 0):
        raise ValueError("a and b must be > 0")
    if side == LONG:
        lo, u = -b, a
    elif side == SHORT:
        lo, u = -a, b
    else:
        raise ValueError(f"side must be LONG or SHORT, got {side!r}")
    if T is None or math.isinf(T):
        pu, pl = _hit_infinite(lo, u, mu)
        pe = 0.0
    elif T <= 0:
        pu = pl = 0.0
        pe = 1.0
    else:
        iu, il = _hit_infinite(lo, u, mu)
        tu, tl = _tail_terms(lo, u, T, mu)
        pu = min(max(iu - tu, 0.0), 1.0)
        pl = min(max(il - tl, 0.0), 1.0)
        pe = max(0.0, 1.0 - pu - pl)
    return (pu, pl, pe) if side == LONG else (pl, pu, pe)


def p_tp_finite(a: float, b: float, T: float, side: str) -> float:
    return exit_probabilities(a, b, T, side)[0]


# ── costs under H0 ───────────────────────────────────────────────────────
def h0_expected_net(side: str, spread: float,
                    commission_usd: Optional[float], notional: float
                    ) -> Optional[float]:
    """Expected net simple return of a round trip under H0 (= minus the
    round-trip costs): the mid price is a martingale from O_{k+1}; the
    entry pays half the spread, the exit the other half, plus two
    commissions. LONG (1 - s/2)/(1 + s/2) - 1 - 2c/N; SHORT
    1 - (1 + s/2)/(1 - s/2) - 2c/N. None without a commission."""
    if commission_usd is None or not notional > 0:
        return None
    h = 0.5 * spread
    if side == LONG:
        g = (1.0 - h) / (1.0 + h) - 1.0
    elif side == SHORT:
        g = 1.0 - (1.0 + h) / (1.0 - h)
    else:
        raise ValueError(f"side must be LONG or SHORT, got {side!r}")
    return g - 2.0 * commission_usd / notional
