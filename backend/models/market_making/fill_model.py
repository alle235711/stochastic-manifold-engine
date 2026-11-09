"""
§2 — fill model under the strict trade-through rule (C1_THEORY.md §2).

Conventions
  * order side  +1 = our BID (we buy), −1 = our ASK (we sell)
  * aggressor   +1 = taker BUY (hits asks), −1 = taker SELL (hits bids)
  * prices in integer ticks for every fill decision (exact comparisons; no float equality)
  * depths are RELATIVE to the pre-trade mid: bid side d = (m − p)/m, ask side d = (p − m)/m

The strict rule (DIMOSTRATO as a lower bound, Prop. 2.2): a resting order fills only on a print strictly
through its price by a taker of the opposite side, with trade time strictly after the order became live.
'touch' (price <= bid / >= ask) is the front-of-queue upper bound, used only as a labelled sensitivity.

Estimation (Prop. 2.4/2.5): bid (resp. ask) sweeps with depth beyond delta0 form, under the working hypothesis
lambda(delta, t) = A(t) exp(−k(t) delta), a marked Poisson process with ground rate Lambda0 = A exp(−k delta0)
and Exp(k) marks (d − delta0). The kernel-weighted local likelihood has the closed-form maximiser
    k_hat = n_w / s_w,   Lambda0_hat = n_w / W,   A_hat = Lambda0_hat exp(k_hat delta0),
with n_w = sum w_i, s_w = sum w_i (d_i − delta0), W = int w(s) ds over observed time. With the one-sided causal
kernel w(s) = exp(−(t_info − s)/h) all three are O(1) recursions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy import optimize
from scipy import stats as sps

from .causal import CausalClock, LookAheadError

BID, ASK = 1, -1
TAKER_BUY, TAKER_SELL = 1, -1
FILL_MODES = ("through", "touch")


# ── the rule ─────────────────────────────────────────────────────────────────────────────────────
def fills(
    order_side: int,
    order_px_ticks: int,
    order_live_ts: int,
    trade_aggressor: int,
    trade_px_ticks: int,
    trade_ts: int,
    mode: str = "through",
) -> bool:
    """
    True iff the trade fills the resting order.
      through (main):  bid at b fills on a taker SELL with price < b; ask at a on a taker BUY with price > a;
      touch (upper bound, sensitivity only): <= / >= instead of < / >.
    Always: trade_ts > order_live_ts (an order is in the book only after its latency has elapsed).
    """
    if trade_ts <= order_live_ts:
        return False
    if order_side == BID:
        if trade_aggressor != TAKER_SELL:
            return False
        return trade_px_ticks < order_px_ticks if mode == "through" else trade_px_ticks <= order_px_ticks
    if order_side == ASK:
        if trade_aggressor != TAKER_BUY:
            return False
        return trade_px_ticks > order_px_ticks if mode == "through" else trade_px_ticks >= order_px_ticks
    raise ValueError("order_side must be +1 (bid) or -1 (ask)")


def to_ticks(price: float, tick: float) -> int:
    return int(round(price / tick))


# ── sweeps ───────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Sweeps:
    ts: np.ndarray  # int64
    aggressor: np.ndarray  # +1 taker buy (ask side hit), -1 taker sell (bid side hit)
    depth: np.ndarray  # relative depth of the deepest print w.r.t. the pre-trade mid
    volume: np.ndarray  # base volume of the sweep
    mid: np.ndarray  # pre-trade mid

    def side(self, book_side: int) -> "Sweeps":
        """Sweeps that can fill our order on `book_side` (+1 bid <- taker sells, −1 ask <- taker buys)."""
        m = self.aggressor == (TAKER_SELL if book_side == BID else TAKER_BUY)
        return Sweeps(self.ts[m], self.aggressor[m], self.depth[m], self.volume[m], self.mid[m])


def group_sweeps(
    ts: Sequence[int],
    price: Sequence[float],
    qty: Sequence[float],
    aggressor: Sequence[int],
    mid_ts: Sequence[int],
    mid_val: Sequence[float],
) -> Sweeps:
    """
    One sweep = a maximal run of consecutive prints with the same timestamp and aggressor (one taker order
    walking the book is printed as several trades/aggTrades at the same time). Depth of the sweep =
    deepest print relative to the mid of the last book update STRICTLY before the sweep (causal).
    Sweeps without a prior mid are dropped.
    """
    t = np.asarray(ts, dtype=np.int64)
    p = np.asarray(price, dtype=float)
    q = np.asarray(qty, dtype=float)
    g = np.asarray(aggressor, dtype=np.int64)
    if t.size == 0:
        e = np.array([], dtype=float)
        return Sweeps(np.array([], dtype=np.int64), np.array([], dtype=np.int64), e, e, e)
    new = np.ones(t.size, dtype=bool)
    new[1:] = (t[1:] != t[:-1]) | (g[1:] != g[:-1])
    gid = np.cumsum(new) - 1
    starts = np.nonzero(new)[0]
    n = starts.size
    pmin = np.full(n, np.inf)
    pmax = np.full(n, -np.inf)
    np.minimum.at(pmin, gid, p)
    np.maximum.at(pmax, gid, p)
    vol = np.bincount(gid, weights=q, minlength=n)
    st, sg = t[starts], g[starts]
    mt = np.asarray(mid_ts, dtype=np.int64)
    mv = np.asarray(mid_val, dtype=float)
    idx = np.searchsorted(mt, st, side="left") - 1
    ok = idx >= 0
    mid = np.full(n, np.nan)
    mid[ok] = mv[idx[ok]]
    depth = np.where(sg == TAKER_SELL, (mid - pmin) / mid, (pmax - mid) / mid)
    keep = ok & np.isfinite(depth)
    return Sweeps(st[keep], sg[keep], depth[keep], vol[keep], mid[keep])


# ── exponential intensity: window fit with exact intervals ────────────────────────────────────────
@dataclass(frozen=True)
class ExpFit:
    A: float
    k: float
    Lambda0: float  # rate of sweeps with depth > delta0
    delta0: float
    n: float  # (weighted) number of events beyond delta0
    n_eff: float  # Kish effective sample size (= n for unit weights)
    exposure: float  # (weighted) observed time, seconds
    A_ci: Tuple[float, float]
    k_ci: Tuple[float, float]
    Lambda0_ci: Tuple[float, float]
    # Non-identifiable fit (C1_THEORY Prop. 2.5, "Fit degenere"): A and k are NaN, `reason` says why and `sums` holds
    # the sufficient statistics (n_w, s_w, W) so that the case can be reproduced from a log line.
    degenerate: bool = False
    reason: str = ""
    sums: Tuple[float, float, float] = (0.0, 0.0, 0.0)

    def rate(self, delta: float) -> float:
        return self.A * math.exp(-self.k * delta)


LOG_MAX = 700.0  # exp(709.78) is the float64 limit; 700 leaves room for the products that follow


def safe_A(lam0: float, k: float, delta0: float) -> Optional[float]:
    """A = Lambda0 exp(k delta0), or None when it is not representable (k delta0 > 700 or log A > 700, non-finite)."""
    if not (math.isfinite(k) and math.isfinite(lam0)) or lam0 <= 0.0:
        return None
    x = k * delta0
    if x > LOG_MAX or math.log(lam0) + x > LOG_MAX:
        return None
    return lam0 * math.exp(x)


def _exp_cap(x: float) -> float:
    """exp(x) with an explicit +inf above the float64 range (an unbounded upper limit), 0.0 on underflow."""
    return math.inf if x > LOG_MAX else math.exp(x)


def _degenerate_fit(n_w: float, s_w: float, n2_w: float, W: float, delta0: float, reason: str) -> ExpFit:
    nan = float("nan")
    nan2 = (nan, nan)
    n_eff = n_w * n_w / n2_w if n2_w > 0 else nan
    lam0 = n_w / W if W > 0 else nan
    return ExpFit(nan, nan, lam0, delta0, n_w, n_eff, W, nan2, nan2, nan2, True, reason, (n_w, s_w, W))


def _chi2_ppf(p: float, dof: float) -> float:
    return float(sps.chi2.ppf(p, dof)) if dof > 0 else 0.0


def exp_fit_from_sums(
    n_w: float, s_w: float, n2_w: float, W: float, delta0: float, level: float = 0.95, *, with_ci: bool = True
) -> Optional[ExpFit]:
    """
    MLE and intervals from the sufficient statistics. Unit weights (n2_w = n_w): exact intervals —
    Garwood for Lambda0 (counts are Poisson), chi-square for k (2 k S ~ chi2_{2N} given N). Kernel weights:
    the same formulas with the Kish size n_eff = n_w^2 / n2_w (C1_THEORY Prop. 2.5, approximate).
    A = Lambda0 exp(k delta0): delta-method interval on log A (approximate, declared).

    Returns None when there is nothing to fit (no events or no exposure) and an ExpFit with degenerate=True (A, k and
    the intervals NaN, a reason, the sums) when the events exist but k is not identifiable: s = sum w (d − delta0)
    <= 0, non-finite sums, or k delta0 > 700 (A = Lambda0 e^{k delta0} would overflow float64). It never raises.
    """
    if W <= 0 or n_w <= 0 or n2_w <= 0:
        return None
    if not all(math.isfinite(x) for x in (n_w, s_w, n2_w, W)):
        return _degenerate_fit(n_w, s_w, n2_w, W, delta0, "non-finite sufficient statistics")
    if s_w <= 0:
        return _degenerate_fit(n_w, s_w, n2_w, W, delta0, "s = sum w (d - delta0) <= 0: depths do not exceed delta0")
    k = n_w / s_w
    lam0 = n_w / W
    n_eff = n_w * n_w / n2_w
    A = safe_A(lam0, k, delta0)
    if A is None:
        return _degenerate_fit(
            n_w, s_w, n2_w, W, delta0, f"k*delta0 = {k * delta0:.6g} exceeds {LOG_MAX:g} (k = {k:.6g})"
        )
    if not with_ci:  # hot path of the online policy: point estimates only (intervals cost 5 quantile calls)
        nan2 = (float("nan"), float("nan"))
        return ExpFit(A, k, lam0, delta0, n_w, n_eff, W, nan2, nan2, nan2, False, "", (n_w, s_w, W))
    a = (1 - level) / 2
    lam_lo = lam0 * _chi2_ppf(a, 2 * n_eff) / (2 * n_eff)
    lam_hi = lam0 * _chi2_ppf(1 - a, 2 * n_eff + 2) / (2 * n_eff)
    k_lo = k * _chi2_ppf(a, 2 * n_eff) / (2 * n_eff)
    k_hi = k * _chi2_ppf(1 - a, 2 * n_eff) / (2 * n_eff)
    z = float(sps.norm.ppf(1 - a))
    sd_logA = math.sqrt((1.0 + (k * delta0) ** 2) / n_eff)
    return ExpFit(
        A=A,
        k=k,
        Lambda0=lam0,
        delta0=delta0,
        n=n_w,
        n_eff=n_eff,
        exposure=W,
        A_ci=(A * _exp_cap(-z * sd_logA), A * _exp_cap(z * sd_logA)),
        k_ci=(k_lo, k_hi),
        Lambda0_ci=(lam_lo, lam_hi),
        sums=(n_w, s_w, W),
    )


def fit_exponential(depths: Sequence[float], exposure_s: float, delta0: float, level: float = 0.95) -> Optional[ExpFit]:
    """Fit on one window of sweeps of one side (unit weights, exact intervals)."""
    d = np.asarray(depths, dtype=float)
    d = d[np.isfinite(d) & (d > delta0)]
    n = float(d.size)
    return exp_fit_from_sums(n, float(np.sum(d - delta0)), n, float(exposure_s), delta0, level)


# ── exponential intensity: causal online local likelihood ────────────────────────────────────────
class EWExpIntensity:
    """
    One-sided exponential-kernel local likelihood (bandwidth h seconds), updated in O(1) per event.
    Timestamps are integers in `ts_unit` per second (default ns). Exposure accrues only through `advance`
    (observed time); `skip` jumps over a data gap (decays, no exposure).
    `estimate(decision_ts, latency)` raises LookAheadError unless every ingested event has
    ts < decision_ts − latency, and returns the fit at that information horizon.
    """

    def __init__(
        self, h_s: float, delta0: float, *, ts_unit: float = 1e9, level: float = 0.95, name: str = "intensity"
    ):
        if h_s <= 0:
            raise ValueError("bandwidth must be positive")
        self.h, self.delta0, self.unit, self.level = float(h_s), float(delta0), float(ts_unit), level
        self.t: Optional[int] = None
        self.n_w = self.s_w = self.n2_w = self.W = 0.0
        self.clock = CausalClock(name)

    def _decay(self, dt_units: float, observed: bool) -> None:
        if dt_units <= 0:
            return
        x = dt_units / self.unit / self.h
        f = math.exp(-x)
        self.n_w *= f
        self.s_w *= f
        self.n2_w *= f * f
        self.W = self.W * f + (self.h * (1.0 - f) if observed else 0.0)

    def start(self, ts: int) -> None:
        if self.t is None:
            self.t = ts

    def advance(self, ts: int) -> None:
        """Observed time passes up to ts (no event)."""
        if self.t is None:
            self.t = ts
            return
        if ts > self.t:
            self._decay(ts - self.t, True)
            self.t = ts

    def skip(self, ts: int) -> None:
        """Unobserved time (recorder gap) up to ts."""
        if self.t is None:
            self.t = ts
            return
        if ts > self.t:
            self._decay(ts - self.t, False)
            self.t = ts

    def add(self, ts: int, depth: float) -> None:
        self.clock.ingest(ts)
        self.advance(ts)
        if depth > self.delta0 and math.isfinite(depth):
            self.n_w += 1.0
            self.s_w += depth - self.delta0
            self.n2_w += 1.0

    def sums_at(self, horizon_ts: int) -> Tuple[float, float, float, float]:
        if self.t is None:
            return 0.0, 0.0, 0.0, 0.0
        dt = max(0, horizon_ts - self.t) / self.unit / self.h
        f = math.exp(-dt)
        return self.n_w * f, self.s_w * f, self.n2_w * f * f, self.W * f + self.h * (1.0 - f)

    def estimate(self, decision_ts: int, latency: int, *, with_ci: bool = True) -> Optional[ExpFit]:
        horizon = self.clock.check(decision_ts, latency)
        if self.t is not None and horizon < self.t:
            # state already advanced past the horizon by `advance`/`skip`: the caller let time flow beyond the
            # information horizon, which is look-ahead on exposure.
            raise LookAheadError(f"{self.clock.name}: state advanced to {self.t} beyond horizon {horizon}")
        n_w, s_w, n2_w, W = self.sums_at(horizon)
        return exp_fit_from_sums(n_w, s_w, n2_w, W, self.delta0, self.level, with_ci=with_ci)


class EWVolatility:
    """
    Causal EW estimator of sigma^2 per second from mid log-returns: sigma2 = sum w (dlog m)^2 / W,
    W = observed (kernel-weighted) time. Same causality contract as EWExpIntensity.
    """

    def __init__(self, h_s: float, *, ts_unit: float = 1e9, name: str = "volatility"):
        self.h, self.unit = float(h_s), float(ts_unit)
        self.t: Optional[int] = None
        self.last_logm: Optional[float] = None
        self.q_w = self.W = 0.0
        self.clock = CausalClock(name)

    def _decay(self, dt_units: float, observed: bool) -> None:
        if dt_units <= 0:
            return
        f = math.exp(-dt_units / self.unit / self.h)
        self.q_w *= f
        self.W = self.W * f + (self.h * (1.0 - f) if observed else 0.0)

    def add(self, ts: int, mid: float, *, gap_before: bool = False) -> None:
        self.clock.ingest(ts)
        if self.t is None:
            self.t = ts
        elif ts > self.t:
            self._decay(ts - self.t, not gap_before)
            self.t = ts
        lm = math.log(mid)
        if self.last_logm is not None and not gap_before:
            self.q_w += (lm - self.last_logm) ** 2
        self.last_logm = lm

    def estimate(self, decision_ts: int, latency: int) -> Optional[float]:
        horizon = self.clock.check(decision_ts, latency)
        if self.t is None:
            return None
        f = math.exp(-max(0, horizon - self.t) / self.unit / self.h)
        W = self.W * f + self.h * (1.0 - f)
        return (self.q_w * f) / W if W > 0 and self.q_w > 0 else None


def select_bandwidth(
    event_ts: Sequence[int],
    depths: Sequence[float],
    obs_start: int,
    obs_end: int,
    delta0: float,
    grid_s: Sequence[float],
    *,
    block_s: float = 60.0,
    burn_s: Optional[float] = None,
    ts_unit: float = 1e9,
) -> Dict[str, object]:
    """
    One-step-ahead predictive log-likelihood of each bandwidth (dev data only, C1_THEORY §2.5):
    at the start t of each block the causal estimate (Lambda0, k) from events < t scores the block's events,
        sum_i [log Lambda0 + log k − k (d_i − delta0)] − Lambda0 * block.
    All bandwidths are scored on the same blocks (after a common burn-in); returns scores and the argmax.

    A block whose causal fit is degenerate (k not identifiable, see exp_fit_from_sums) cannot be scored: the band is
    SKIPPED, i.e. excluded from the ranking, and reported in "skipped" ({h: {blocks, first_reason, first_sums}});
    "all_degenerate" is True when every band was skipped (then best_h_s is None). Nothing is substituted.
    """
    t = np.asarray(event_ts)
    d = np.asarray(depths, dtype=float)
    order = np.argsort(t, kind="stable")
    t, d = t[order], d[order]
    block = block_s * ts_unit
    burn = (burn_s if burn_s is not None else 3 * max(grid_s)) * ts_unit
    edges = np.arange(obs_start + burn, obs_end, block)
    scores: Dict[float, float] = {}
    nblocks: Dict[float, int] = {}
    skipped: Dict[float, Dict[str, object]] = {}
    for h in grid_s:
        est = EWExpIntensity(h, delta0, ts_unit=ts_unit)
        est.start(obs_start)
        i = 0
        total, used = 0.0, 0
        for b0 in edges:
            b1 = min(b0 + block, obs_end)
            while i < t.size and t[i] < b0:
                est.add(t[i].item(), float(d[i]))
                i += 1
            fit = est.estimate(b0.item(), 0)
            j = i
            while j < t.size and t[j] < b1:
                j += 1
            dd = d[i:j]
            dd = dd[dd > delta0]
            if fit is None:
                continue
            if fit.degenerate:
                sk = skipped.setdefault(float(h), {"blocks": 0, "first_reason": fit.reason, "first_sums": fit.sums})
                sk["blocks"] += 1
                continue
            dur = (b1 - b0) / ts_unit
            total += dd.size * (math.log(fit.Lambda0) + math.log(fit.k)) - fit.k * float(np.sum(dd - delta0))
            total -= fit.Lambda0 * dur
            used += 1
        scores[float(h)] = total
        nblocks[float(h)] = used
    # compare on equal footing only: bandwidths that could not score every block are ranked last
    ok = {h: n for h, n in nblocks.items() if h not in skipped}
    full = max(ok.values()) if ok else 0
    eligible = {h: s for h, s in scores.items() if h not in skipped and nblocks[h] == full}
    best = max(eligible, key=eligible.get) if eligible else None
    return {
        "scores": scores,
        "blocks": nblocks,
        "best_h_s": best,
        "skipped": skipped,
        "all_degenerate": bool(len(grid_s)) and len(skipped) == len(set(float(h) for h in grid_s)),
    }


# ── nonparametric rates and the two bounds on the fill probability ───────────────────────────────
def through_rates(depths: Sequence[float], exposure_s: float, grid: Sequence[float]) -> Dict[str, np.ndarray]:
    """
    lambda_through(delta) = rate{d > delta} (strict rule); lambda_touch(delta) = rate{d >= delta} (front of queue).
    """
    d = np.sort(np.asarray(depths, dtype=float))
    g = np.asarray(grid, dtype=float)
    gt = d.size - np.searchsorted(d, g, side="right")
    ge = d.size - np.searchsorted(d, g, side="left")
    return {"grid": g, "through": gt / exposure_s, "touch": ge / exposure_s}


def fill_probability_bounds(lam_through: float, lam_touch: float, horizon_s: float) -> Tuple[float, float]:
    """P(at least one fill in horizon) under Poisson arrivals: lower (through) and upper (touch) bound."""
    return 1.0 - math.exp(-lam_through * horizon_s), 1.0 - math.exp(-lam_touch * horizon_s)


# ── diagnostics: marks and time rescaling ────────────────────────────────────────────────────────
def exp_marks_ks(depths: Sequence[float], delta0: float, k: float) -> Dict[str, float]:
    """KS test of d − delta0 ~ Exp(k) for d > delta0 (k estimated ⇒ conservative p-value, Lilliefors-type)."""
    d = np.asarray(depths, dtype=float)
    x = d[d > delta0] - delta0
    if x.size < 5:
        return {"n": float(x.size), "stat": float("nan"), "p": float("nan")}
    r = sps.kstest(x, "expon", args=(0, 1.0 / k))
    return {"n": float(x.size), "stat": float(r.statistic), "p": float(r.pvalue)}


def time_rescaling_ks(compensator_at_events: Sequence[float]) -> Dict[str, float]:
    """
    Time-rescaling theorem: if Lambda(t) is the true compensator, the increments Lambda(t_i) − Lambda(t_{i−1})
    are iid Exp(1). Returns the KS test and the lag-1 autocorrelation of the increments.
    """
    c = np.asarray(compensator_at_events, dtype=float)
    inc = np.diff(c)
    if inc.size < 5:
        return {"n": float(inc.size), "stat": float("nan"), "p": float("nan"), "acf1": float("nan")}
    r = sps.kstest(inc, "expon")
    acf1 = float(np.corrcoef(inc[:-1], inc[1:])[0, 1]) if inc.size > 3 else float("nan")
    return {"n": float(inc.size), "stat": float(r.statistic), "p": float(r.pvalue), "acf1": acf1}


def fano_factor(event_ts: Sequence[int], start: int, end: int, window: int) -> float:
    """Var/mean of counts in disjoint windows (1 for Poisson; > 1 under clustering)."""
    t = np.asarray(event_ts, dtype=np.int64)
    edges = np.arange(start, end + 1, window, dtype=np.int64)
    if edges.size < 3:
        return float("nan")
    c = np.histogram(t, bins=edges)[0].astype(float)
    return float(c.var(ddof=1) / c.mean()) if c.mean() > 0 else float("nan")


# ── Hawkes (exponential kernel) ──────────────────────────────────────────────────────────────────
def hawkes_exp_loglik(mu: float, alpha: float, beta: float, times: Sequence[float], T: float) -> float:
    """Univariate lambda(t) = mu + alpha sum exp(−beta (t − t_i)); exact recursive log-likelihood on [0, T]."""
    t = np.asarray(times, dtype=float)
    ll = 0.0
    r = 0.0
    prev = None
    for ti in t:
        if prev is not None:
            r = math.exp(-beta * (ti - prev)) * (r + 1.0)
        lam = mu + alpha * r
        if lam <= 0:
            return -math.inf
        ll += math.log(lam)
        prev = ti
    ll -= mu * T + (alpha / beta) * float(np.sum(1.0 - np.exp(-beta * (T - t))))
    return ll


def hawkes_exp_compensator(mu: float, alpha: float, beta: float, times: Sequence[float]) -> np.ndarray:
    """Lambda(t_i) = mu t_i + (alpha/beta) sum_{j<i} (1 − exp(−beta (t_i − t_j)))."""
    t = np.asarray(times, dtype=float)
    out = np.empty(t.size)
    r = 0.0  # sum_{j<i} exp(−beta (t_i − t_j))
    cnt = 0
    prev = None
    for i, ti in enumerate(t):
        if prev is not None:
            r = math.exp(-beta * (ti - prev)) * (r + 1.0)
        out[i] = mu * ti + (alpha / beta) * (cnt - r)
        cnt += 1
        prev = ti
    return out


def fit_hawkes_exp(times: Sequence[float], T: float) -> Dict[str, float]:
    """MLE of (mu, alpha, beta) with branching ratio n = alpha/beta < 1 (L-BFGS-B on log-parameters)."""
    t = np.asarray(times, dtype=float)
    n = t.size
    if n < 10:
        return {
            "mu": float("nan"),
            "alpha": float("nan"),
            "beta": float("nan"),
            "n": float("nan"),
            "loglik": float("nan"),
        }
    lam = n / T

    def nll(x: np.ndarray) -> float:
        mu, a, b = np.exp(x)
        if a / b >= 0.999:
            return 1e300
        v = hawkes_exp_loglik(mu, a, b, t, T)
        return -v if np.isfinite(v) else 1e300

    best = None
    for b0 in (1.0 / np.median(np.diff(t)) if n > 2 else 1.0, 10.0 * lam, lam):
        for n0 in (0.2, 0.5):
            x0 = np.log([lam * (1 - n0), n0 * b0, b0])
            r = optimize.minimize(nll, x0, method="L-BFGS-B")
            if best is None or r.fun < best.fun:
                best = r
    mu, a, b = np.exp(best.x)
    return {"mu": float(mu), "alpha": float(a), "beta": float(b), "n": float(a / b), "loglik": float(-best.fun)}


def simulate_bivariate_hawkes(
    mu: Sequence[float], alpha: np.ndarray, beta: float, T: float, rng: np.random.Generator
) -> List[np.ndarray]:
    """
    Ogata thinning for a D-variate exponential Hawkes:
        lambda_i(t) = mu_i + sum_j alpha_ij sum_{t_m in N_j} exp(−beta (t − t_m)).
    (Used to check the inventory-variance formula of Prop. 2.7 numerically.)
    """
    mu = np.asarray(mu, dtype=float)
    alpha = np.asarray(alpha, dtype=float)
    D = mu.size
    exc = np.zeros(D)  # sum_j alpha_ij * excitation_j(t)
    ev: List[List[float]] = [[] for _ in range(D)]
    t = 0.0
    while True:
        lam_bar = float(np.sum(mu + exc))
        w = rng.exponential(1.0 / lam_bar)
        t_new = t + w
        if t_new > T:
            break
        exc *= math.exp(-beta * w)
        t = t_new
        lam = mu + exc
        u = rng.uniform(0, lam_bar)
        cum = np.cumsum(lam)
        if u < cum[-1]:
            i = int(np.searchsorted(cum, u, side="right"))
            ev[i].append(t)
            exc += alpha[:, i]
    return [np.asarray(e) for e in ev]


def inventory_variance_factor(n_self: float, n_cross: float) -> float:
    """
    Prop. 2.7: for a symmetric bivariate Hawkes (branching matrix [[a, c], [c, a]], a + c < 1) the long-run
    variance of N^bid − N^ask per unit time is 2 Lambda / (1 − a + c)^2, i.e. the Poisson value 2 Lambda
    times this factor. Self-excitation inflates inventory risk; cross-excitation deflates it.
    """
    if n_self + n_cross >= 1:
        raise ValueError("unstable: a + c must be < 1")
    return 1.0 / (1.0 - n_self + n_cross) ** 2


def poisson_intensity_from_fit(fit: ExpFit) -> Callable[[float], float]:
    return lambda delta: fit.A * math.exp(-fit.k * delta)
