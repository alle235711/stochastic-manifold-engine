"""
agent/sniper/outcomes.py — first-touch resolution of a simulated signal, its
metrics and the forward statistics against the null (pure; spec §3.5-§3.6).
================================================================================
Bars after the fill: 1m bars when they cover the window (Yahoo serves them
for 7 days only), otherwise the signal-interval bars. Walk forward from the
fill bar (bar k+1, whose Open is the fill reference):

  LONG   Open >= TP or Open <= SL  -> gap: exit at that Open (not at the
                                      barrier);
         High >= TP and Low <= SL  -> "ambiguous": resolved as SL at SL
                                      (conservative), the optimistic variant
                                      (TP at TP) is kept alongside;
         High >= TP                -> TP at TP;   Low <= SL -> SL at SL;
  SHORT  symmetric (TP below, SL above).
  No touch through bar k+H -> exit at the Close of bar k+H (time exit).

A walk over an incomplete window (missing bars) stops at the first gap: a
touch in the contiguous prefix is final, otherwise the signal stays open.

Metrics of a resolved signal: net log return rho = ln(1 + R_net) with
R_net = X/E - 1 - 2c/N (LONG) or 1 - X/E - 2c/N (SHORT), X = exit price
-+ half the spread, c the commission in USD, N the notional; R-multiple
rho / b; the TP indicator (ambiguous -> 0, conservative).

Forward statistics (resolved signals of one ticker, rule and interval):
  * TP frequency against the null: Z = (sum TP - sum p) / sqrt(sum p(1-p)),
    with the exact Poisson-binomial upper tail P(X >= x) (dynamic
    programming) when n <= 500, the normal tail of Z above;
  * mean net return: Newey-West HAC standard error with the protocol lag
    floor(4 (T/100)^(2/9)) (agent.report.hac_mean_test), one-sided H1 > 0;
  * n < 30: "insufficient sample", no inferential statistic at all.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from agent.sniper.levels import LONG, SHORT

TP, SL, EXPIRY = "tp", "sl", "expiry"
MIN_N = 30
EXACT_MAX_N = 500


@dataclass(frozen=True)
class Touch:
    reason: str                    # tp | sl | expiry
    price: float
    index: int                     # row of the exit bar
    gap: bool
    ambiguous: bool
    optimistic_reason: Optional[str] = None
    optimistic_price: Optional[float] = None


def first_touch_arrays(o: Sequence[float], h: Sequence[float],
                       lo: Sequence[float], side: str, tp: float, sl: float
                       ) -> Optional[Touch]:
    """First barrier event over time-ordered bars given as arrays."""
    if side not in (LONG, SHORT):
        raise ValueError(f"side must be LONG or SHORT, got {side!r}")
    for i in range(len(o)):
        if side == LONG:
            if o[i] >= tp:
                return Touch(TP, float(o[i]), i, True, False)
            if o[i] <= sl:
                return Touch(SL, float(o[i]), i, True, False)
            up, down = h[i] >= tp, lo[i] <= sl
            if up and down:
                return Touch(SL, sl, i, False, True, TP, tp)
            if up:
                return Touch(TP, tp, i, False, False)
            if down:
                return Touch(SL, sl, i, False, False)
        else:
            if o[i] <= tp:
                return Touch(TP, float(o[i]), i, True, False)
            if o[i] >= sl:
                return Touch(SL, float(o[i]), i, True, False)
            up, down = h[i] >= sl, lo[i] <= tp
            if up and down:
                return Touch(SL, sl, i, False, True, TP, tp)
            if down:
                return Touch(TP, tp, i, False, False)
            if up:
                return Touch(SL, sl, i, False, False)
    return None


def first_touch(bars: pd.DataFrame, side: str, tp: float, sl: float
                ) -> Optional[Touch]:
    """First barrier event in time-ordered bars (columns open, high, low,
    close); None when no barrier is touched."""
    return first_touch_arrays(bars["open"].to_numpy(dtype=float),
                              bars["high"].to_numpy(dtype=float),
                              bars["low"].to_numpy(dtype=float),
                              side, tp, sl)


def window_starts(session_open, session_close, minutes: int, k: int,
                  H: int) -> List[pd.Timestamp]:
    """Starts of the bars k+1 .. k+H (1-based slots) of the session grid;
    ValueError when a bar of the window would start at or after the close
    (the time exit is never overnight)."""
    op = pd.Timestamp(session_open)
    cl = pd.Timestamp(session_close)
    step = pd.Timedelta(minutes=minutes)
    starts = [op + (k + j) * step for j in range(H)]
    if not starts or starts[-1] >= cl:
        raise ValueError("horizon past the session close")
    return starts


def fine_starts(first_start, last_end, minutes: int
                ) -> List[pd.Timestamp]:
    """Fine-grid bar starts covering [first_start, last_end)."""
    t = pd.Timestamp(first_start)
    end = pd.Timestamp(last_end)
    step = pd.Timedelta(minutes=minutes)
    out = []
    while t < end:
        out.append(t)
        t = t + step
    return out


def _prefix_end(bars: pd.DataFrame, starts: Sequence[pd.Timestamp],
                minutes: int, empty_end) -> pd.Timestamp:
    pre = contiguous_prefix(bars, starts)
    if pre.empty:
        return pd.Timestamp(empty_end)
    return pre.index[-1] + pd.Timedelta(minutes=minutes)


def pick_resolution_bars(coarse: pd.DataFrame,
                         coarse_starts: Sequence[pd.Timestamp],
                         coarse_minutes: int, window_end,
                         fine: Optional[pd.DataFrame], fine_minutes: int,
                         coarse_label: str, fine_label: str = "1m"):
    """(bars, expected starts, label) for resolve_window: the fine (1m)
    bars when their contiguous coverage of the window reaches at least as
    far as the signal-interval bars (and is not empty), else the
    signal-interval bars."""
    starts = list(coarse_starts)
    if fine is not None and not fine.empty and starts:
        f_starts = fine_starts(starts[0], window_end, fine_minutes)
        f_end = _prefix_end(fine, f_starts, fine_minutes, starts[0])
        c_end = _prefix_end(coarse, starts, coarse_minutes, starts[0])
        if f_end > pd.Timestamp(starts[0]) and f_end >= c_end:
            return fine, f_starts, fine_label
    return coarse, starts, coarse_label


def contiguous_prefix(bars: pd.DataFrame, starts: Sequence[pd.Timestamp]
                      ) -> pd.DataFrame:
    """Rows of `bars` on the expected grid `starts`, up to the first missing
    one (bars indexed by bar start)."""
    keep = []
    for s in starts:
        if s not in bars.index:
            break
        keep.append(s)
    return bars.loc[keep]


def resolve_window(bars: pd.DataFrame, starts: Sequence[pd.Timestamp],
                   side: str, tp: float, sl: float) -> Optional[Touch]:
    """Touch on the contiguous prefix, or the time exit when the whole
    window is present; None while unresolved."""
    pre = contiguous_prefix(bars, starts)
    t = first_touch(pre, side, tp, sl)
    if t is not None:
        return t
    if len(pre) == len(starts) and len(starts) > 0:
        return Touch(EXPIRY, float(pre["close"].iloc[-1]), len(pre) - 1,
                     False, False)
    return None


def net_returns(side: str, entry: float, exit_ref: float, spread: float,
                commission_usd: float, notional: float) -> Dict[str, float]:
    """Gross and net returns of a round trip (exit pays half the spread)."""
    h = 0.5 * spread
    cost = 2.0 * commission_usd / notional
    if side == LONG:
        gross = exit_ref / entry - 1.0
        net = exit_ref * (1.0 - h) / entry - 1.0 - cost
        g_log = math.log(exit_ref / entry)
    elif side == SHORT:
        gross = 1.0 - exit_ref / entry
        net = 1.0 - exit_ref * (1.0 + h) / entry - cost
        g_log = -math.log(exit_ref / entry)
    else:
        raise ValueError(f"side must be LONG or SHORT, got {side!r}")
    if net <= -1.0:
        raise ValueError("net loss beyond the notional")
    return {"ret_gross_simple": gross, "ret_gross_log": g_log,
            "ret_net_simple": net, "ret_net_log": math.log1p(net)}


@dataclass(frozen=True)
class Outcome:
    reason: str
    exit_price: float
    exit_bar_start: str
    gap: bool
    ambiguous: bool
    optimistic_reason: Optional[str]
    optimistic_price: Optional[float]
    optimistic_ret_net_log: Optional[float]
    bars_used: str
    ret_gross_simple: float
    ret_gross_log: float
    ret_net_simple: float
    ret_net_log: float
    r_multiple: float
    tp_hit: int

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def outcome_of(touch: Touch, bars: pd.DataFrame, side: str, entry: float,
               b: float, spread: float, commission_usd: float,
               notional: float, bars_used: str) -> Outcome:
    m = net_returns(side, entry, touch.price, spread, commission_usd,
                    notional)
    opt = None
    if touch.ambiguous and touch.optimistic_price is not None:
        opt = net_returns(side, entry, touch.optimistic_price, spread,
                          commission_usd, notional)["ret_net_log"]
    start = bars.index[touch.index]
    return Outcome(touch.reason, float(touch.price),
                   pd.Timestamp(start).strftime("%Y-%m-%d %H:%M:%S"),
                   touch.gap, touch.ambiguous, touch.optimistic_reason,
                   touch.optimistic_price, opt, bars_used,
                   m["ret_gross_simple"], m["ret_gross_log"],
                   m["ret_net_simple"], m["ret_net_log"],
                   m["ret_net_log"] / b, int(touch.reason == TP))


# ── forward statistics ───────────────────────────────────────────────────
def poisson_binomial_pmf(p: Sequence[float]) -> np.ndarray:
    """pmf of the number of successes of independent Bernoulli(p_i), by
    dynamic programming (O(n^2), exact up to rounding)."""
    pmf = np.zeros(len(p) + 1)
    pmf[0] = 1.0
    for i, q in enumerate(p):
        q = float(q)
        if not 0.0 <= q <= 1.0:
            raise ValueError("probabilities must lie in [0, 1]")
        pmf[1:i + 2] = pmf[1:i + 2] * (1.0 - q) + pmf[0:i + 1] * q
        pmf[0] *= (1.0 - q)
    return pmf


def poisson_binomial_pvalues(x: int, p: Sequence[float],
                             u: Optional[float] = None) -> Dict[str, float]:
    """Upper-tail p-values of X = x: exact P(X >= x), mid-p
    P(X > x) + P(X = x)/2 and, with u ~ U(0,1), the randomised
    P(X > x) + u P(X = x) (exactly uniform under H0)."""
    pmf = poisson_binomial_pmf(p)
    x = int(x)
    gt = float(np.sum(pmf[x + 1:]))
    eq = float(pmf[x]) if 0 <= x < pmf.size else 0.0
    out = {"p_exact": min(1.0, gt + eq), "p_mid": min(1.0, gt + 0.5 * eq)}
    if u is not None:
        out["p_randomized"] = min(1.0, gt + float(u) * eq)
    return out


def tp_frequency_test(tp: Sequence[int], p: Sequence[float],
                      exact_max_n: int = EXACT_MAX_N) -> Dict[str, Any]:
    """TP frequency against the null probabilities p_i (one-sided, H1: more
    TP than the null)."""
    from scipy.stats import norm
    tp = np.asarray(tp, dtype=int)
    p = np.asarray(p, dtype=float)
    n = int(tp.size)
    obs, exp = int(tp.sum()), float(p.sum())
    var = float(np.sum(p * (1.0 - p)))
    z = (obs - exp) / math.sqrt(var) if var > 0 else None
    out: Dict[str, Any] = {"n": n, "tp": obs, "expected": exp,
                           "freq": obs / n if n else None,
                           "p_bar": exp / n if n else None, "z": z}
    if n <= exact_max_n:
        pv = poisson_binomial_pvalues(obs, p)
        out.update(method="exact_poisson_binomial", p_value=pv["p_exact"],
                   p_mid=pv["p_mid"])
    else:
        out.update(method="normal", p_value=None if z is None else
                   float(norm.sf(z)), p_mid=None)
    return out


def forward_stats(rows: Sequence[Mapping[str, Any]], min_n: int = MIN_N,
                  exact_max_n: int = EXACT_MAX_N) -> Dict[str, Any]:
    """rows: resolved signals in time order with tp_hit, p_tp_T,
    ret_net_log (and ambiguous). Below min_n: descriptive counts only."""
    n = len(rows)
    tp = [int(r["tp_hit"]) for r in rows]
    rho = [float(r["ret_net_log"]) for r in rows]
    desc = {"n": n, "tp": int(sum(tp)),
            "ambiguous": int(sum(1 for r in rows if r.get("ambiguous"))),
            "min_n": min_n}
    if n < min_n:
        return {**desc, "status": "insufficient_sample"}
    from agent.report import hac_mean_test
    test = hac_mean_test(np.asarray(rho) * 1e4)
    return {**desc, "status": "ok",
            "tp_test": tp_frequency_test(tp, [float(r["p_tp_T"])
                                              for r in rows], exact_max_n),
            "net_return_bps": {
                "mean": test["mean"], "se_hac": test["se"],
                "t": test["t"], "p_one_sided": test["p_one_sided"],
                "lag": test["lag"], "status": test["status"],
                "h1": "E[rho] > 0"}}


def summarize_outcomes(rows: Sequence[Mapping[str, Any]]
                       ) -> Dict[str, Any]:
    """Descriptive breakdown (exit reasons, mean R) for any n."""
    out: Dict[str, Any] = {TP: 0, SL: 0, EXPIRY: 0}
    for r in rows:
        out[r["reason"]] = out.get(r["reason"], 0) + 1
    rr = [float(r["r_multiple"]) for r in rows]
    out["mean_r"] = float(np.mean(rr)) if rr else None
    return out


def to_rows(objs: Sequence[Any]) -> List[Dict[str, Any]]:
    return [o.as_dict() if hasattr(o, "as_dict") else dict(o) for o in objs]
