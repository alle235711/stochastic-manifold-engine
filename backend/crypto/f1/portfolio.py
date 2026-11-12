# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
crypto/f1/portfolio.py — daily portfolio simulation of the funding-extreme rule (pure: arrays in, series out; no I/O).

RULE (fixed before looking at any portfolio result; one tail, one pct, one H per run):
  * enter EVERY event of the chosen (pct, tail) at the Open of its entry bar and hold H hours (exit = Open of the bar H later);
    a delisting before the exit closes the position at the last Close of the series;
  * weight: at every entry hour, w = NAV / max(n_positions_after_entry, K). Existing positions above w are trimmed to w
    (the trade is charged), new positions get w, capped by the participation limit
        notional <= participation x (trailing-24h quote volume at the entry) / 24      (a causal hourly volume)
    and by the cash available. Leverage 1: gross equity never exceeds NAV. Below K positions the book is partly in cash;
  * one position per symbol (an event on a symbol already held is skipped and counted);
  * no event is entered whose exit would fall beyond the development window (never marked with a holdout price).

ACCOUNTING (hourly clock, UTC). Position: initial notional N0 per leg, scale s (trims), entry prices P0p (perp), P0s (spot).
  perp only   E(t) = s N0 P_p(t)/P0p                         (a fully funded long)
  delta-neutral  E(t) = s N0 (P_p(t)/P0p + 1 - P_s(t)/P0s)   (long perp, short spot; the short proceeds are collateral)
  funding: at each settlement s* in (t-1h, t] of a position held since before t, cash -= notional_perp(t) x rate  (a long pays
           a positive rate); an order sent at T acts after the snapshot at T, so entry-hour settlements are not paid and
           exit-hour settlements are (crypto.f1.carry). Notional uses the Open of the hour as the mark price.
  borrow (delta-neutral): cash -= notional_spot(t) x r_ann / 8760 per hour held.
  costs per trade of notional X (entry, exit, trim): X x taker fee (perp, and spot for the pair) + X x mult x S / 2 per leg
           (half the spread proxy per crossing). mode "gross" charges nothing (borrow is a separate parameter).
NAV is read at every UTC midnight (Open of the 00:00 bar); r_d = NAV_d / NAV_{d-1} - 1. Days with no position are cash days
(return 0: no interest is credited). Everything here is EXPLORATORY and descriptive: no threshold of success exists.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from models.market_making import stats as st

from .carry import HOUR_MS, FundingSeries

DAY_MS = 24 * HOUR_MS
HOURS_PER_YEAR = 8760.0
MODES = ("gross", "net")
VARIANTS = ("perp", "dn")


@dataclass
class MarketSeries:
    """Hourly Open of one market on a regular grid (NaN = missing bar) + the last Close (the delisting price)."""

    t0: int
    open: np.ndarray
    last_close: float
    _ffill: Optional[np.ndarray] = field(default=None, repr=False)

    @property
    def end_ms(self) -> int:
        """Exclusive end of the last bar of the series."""
        return self.t0 + int(self.open.size) * HOUR_MS

    def raw(self, t_ms: int) -> float:
        g = (t_ms - self.t0) // HOUR_MS
        return float(self.open[g]) if 0 <= g < self.open.size else float("nan")

    def px(self, t_ms: int) -> float:
        """Mark price at t: the Open of the hour (last known Open across missing bars; last Close after the series ends)."""
        if t_ms >= self.end_ms:
            return self.last_close
        if self._ffill is None:
            self._ffill = pd.Series(self.open).ffill().to_numpy(float)
        g = (t_ms - self.t0) // HOUR_MS
        return float(self._ffill[g]) if 0 <= g < self._ffill.size else float("nan")


@dataclass(frozen=True)
class PortfolioParams:
    pct: float = 1.0
    tail: str = "lo"
    horizon_h: int = 24
    variant: str = "perp"  # perp | dn
    mode: str = "net"  # gross | net
    capital: float = 1000.0
    K: int = 10
    participation: float = 0.01
    fee_perp: Optional[float] = None
    fee_spot: Optional[float] = None
    spread_mult: float = 1.0
    borrow_rate_ann: float = 0.0
    start_ms: Optional[int] = None  # first day of the series (default: day of the first executable event)
    end_ms: Optional[int] = None  # development window end, EXCLUSIVE (the holdout start)

    def validate(self) -> None:
        if self.variant not in VARIANTS or self.mode not in MODES:
            raise ValueError("variant must be perp|dn, mode gross|net")
        if self.K < 1 or self.capital <= 0 or not (0 < self.participation <= 1):
            raise ValueError("K >= 1, capital > 0, 0 < participation <= 1")
        if self.tail != "lo":
            raise ValueError(
                "the portfolio trades the LOW-funding tail (long perp; the delta-neutral variant is long perp / short spot)"
            )
        if self.mode == "net":
            if self.fee_perp is None:
                raise ValueError("net mode needs the perp taker fee (unknown in fees.json -> run mode gross)")
            if self.variant == "dn" and self.fee_spot is None:
                raise ValueError("delta-neutral net needs the spot taker fee (unknown -> only gross is shown)")


@dataclass
class _Pos:
    sym: str
    entry: int
    exit: int
    n0: float
    p0p: float
    p0s: float
    sp_perp: float
    sp_spot: float
    perp: MarketSeries
    spot: Optional[MarketSeries]
    fund: FundingSeries
    s: float = 1.0

    def notional_perp(self, t: int) -> float:
        return self.s * self.n0 * self.perp.px(t) / self.p0p

    def notional_spot(self, t: int) -> float:
        return 0.0 if self.spot is None else self.s * self.n0 * self.spot.px(t) / self.p0s

    def equity(self, t: int) -> float:
        e = self.notional_perp(t)
        if self.spot is not None:
            e += self.s * self.n0 - self.notional_spot(t)
        return e


@dataclass
class PortfolioResult:
    params: PortfolioParams
    nav: pd.Series  # NAV at each UTC midnight, index = ISO date
    counters: Dict[str, int]
    exposure: pd.Series  # gross perp notional / NAV at each midnight
    invested_days: pd.Series  # bool per day (index = date): a position was open at some hour of the day
    n_trades: int = 0
    turnover: float = 0.0  # traded notional (all legs) / capital
    costs_paid: float = 0.0
    funding_net: float = 0.0
    borrow_paid: float = 0.0


def _day(ms: int) -> str:
    return pd.Timestamp(ms, unit="ms", tz="UTC").strftime("%Y-%m-%d")


def prepare_events(
    ev: pd.DataFrame,
    p: PortfolioParams,
    perp: Mapping[str, MarketSeries],
    spot: Mapping[str, MarketSeries],
    dev_end_ms: int,
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Executable events of the rule (only the information available at the entry) + counts of what was skipped."""
    g = ev[(ev["pct"] == p.pct) & (ev["tail"] == p.tail)].sort_values(["entry_ms", "symbol"], kind="stable")
    c: Dict[str, int] = {
        "events": int(len(g)),
        "skip_no_series": 0,
        "skip_no_entry_bar": 0,
        "skip_exit_beyond_window": 0,
        "skip_no_volume": 0,
        "skip_no_spread": 0,
        "skip_no_spot": 0,
        "skip_symbol_open": 0,
        "skip_nothing_to_invest": 0,
        "closed_at_delisting": 0,
    }
    out: List[Dict[str, Any]] = []
    H = p.horizon_h * HOUR_MS
    for r in g.itertuples(index=False):
        sym, e = str(r.symbol), int(r.entry_ms)
        ms = perp.get(sym)
        if ms is None:
            c["skip_no_series"] += 1
            continue
        if not np.isfinite(ms.raw(e)):
            c["skip_no_entry_bar"] += 1
            continue
        if not np.isfinite(getattr(r, "qv24")) or r.qv24 <= 0:
            c["skip_no_volume"] += 1
            continue
        exit_t = e + H
        sp_series = None
        end_sym = ms.end_ms
        if p.variant == "dn":
            sp_series = spot.get(sym)
            if sp_series is None or not np.isfinite(sp_series.raw(e)):
                c["skip_no_spot"] += 1
                continue
            end_sym = min(end_sym, sp_series.end_ms)
        delisted = end_sym < dev_end_ms
        if delisted:
            if exit_t >= end_sym:
                exit_t = end_sym  # closed at the last Close of the series
                c["closed_at_delisting"] += 1
        elif exit_t > dev_end_ms - HOUR_MS:
            c["skip_exit_beyond_window"] += 1
            continue
        if exit_t <= e:
            c["skip_no_entry_bar"] += 1
            continue
        if p.mode == "net" and p.spread_mult > 0:
            need = float(r.spread_perp) + (float(r.spread_spot) if p.variant == "dn" else 0.0)
            if not np.isfinite(need):
                c["skip_no_spread"] += 1
                continue
        out.append(
            {
                "sym": sym,
                "entry": e,
                "exit": int(exit_t),
                "cap": p.participation * float(r.qv24) / 24.0,
                "sp_perp": float(r.spread_perp) if np.isfinite(r.spread_perp) else 0.0,
                "sp_spot": float(r.spread_spot) if (p.variant == "dn" and np.isfinite(r.spread_spot)) else 0.0,
            }
        )
    return out, c


def run(
    ev: pd.DataFrame,
    p: PortfolioParams,
    perp: Mapping[str, MarketSeries],
    spot: Mapping[str, MarketSeries],
    funding: Mapping[str, FundingSeries],
    dev_end_ms: int,
) -> PortfolioResult:
    p.validate()
    end_ms = dev_end_ms if p.end_ms is None else min(p.end_ms, dev_end_ms)
    queue, counters = prepare_events(ev, p, perp, spot, end_ms)
    if not queue:
        return PortfolioResult(p, pd.Series(dtype=float), counters, pd.Series(dtype=float), pd.Series(dtype=bool))
    gross = p.mode == "gross"
    fee_p = 0.0 if gross else float(p.fee_perp or 0.0)
    fee_s = 0.0 if (gross or p.variant != "dn") else float(p.fee_spot or 0.0)
    mult = 0.0 if gross else p.spread_mult
    borrow_h = p.borrow_rate_ann / HOURS_PER_YEAR
    t_first = queue[0]["entry"]
    day0 = t_first - t_first % DAY_MS if p.start_ms is None else p.start_ms
    last_t = end_ms - HOUR_MS
    cash = float(p.capital)
    open_pos: List[_Pos] = []
    nav_rec: Dict[int, float] = {}
    expo_rec: Dict[int, float] = {}
    invested: Dict[str, bool] = {}
    qi = 0
    res = PortfolioResult(p, pd.Series(dtype=float), counters, pd.Series(dtype=float), pd.Series(dtype=bool))
    cost_of = lambda pos, t, f: f * (  # noqa: E731
        (fee_p + mult * pos.sp_perp / 2.0) * pos.notional_perp(t)
        + (fee_s + mult * pos.sp_spot / 2.0) * pos.notional_spot(t)
    )

    def nav(t: int) -> float:
        return cash + sum(x.equity(t) for x in open_pos)

    t = day0
    while t <= last_t:
        if not open_pos and (qi >= len(queue) or queue[qi]["entry"] > t):
            # idle: nothing changes until the next event; record the midnights in between
            nxt = queue[qi]["entry"] if qi < len(queue) else last_t + HOUR_MS
            m = t if t % DAY_MS == 0 else t + (DAY_MS - t % DAY_MS)
            while m < min(nxt, last_t + HOUR_MS):
                nav_rec[m] = cash
                expo_rec[m] = 0.0
                m += DAY_MS
            t = max(t + HOUR_MS, nxt)
            continue
        # 1) funding and borrow accrued over (t-1h, t] by positions held since before t
        for pos in open_pos:
            if pos.entry < t:
                rate = float(pos.fund.carry_long(t - HOUR_MS, t))  # sum of the settlements in (t-1h, t]
                if rate != 0.0:
                    pay = pos.notional_perp(t) * rate
                    cash -= pay
                    res.funding_net -= pay
                if borrow_h and pos.spot is not None:
                    b = pos.notional_spot(t) * borrow_h
                    cash -= b
                    res.borrow_paid += b
        # 2) exits
        still: List[_Pos] = []
        for pos in open_pos:
            if pos.exit <= t:
                c = cost_of(pos, t, 1.0)
                cash += pos.equity(t) - c
                res.costs_paid += c
                res.n_trades += 1
                res.turnover += (pos.notional_perp(t) + pos.notional_spot(t)) / p.capital
            else:
                still.append(pos)
        open_pos = still
        # 3) entries (batch of the hour)
        batch = []
        while qi < len(queue) and queue[qi]["entry"] <= t:
            if queue[qi]["entry"] == t:
                batch.append(queue[qi])
            qi += 1
        if batch:
            held = {x.sym for x in open_pos}
            ok = []
            for b in batch:
                if b["sym"] in held:
                    counters["skip_symbol_open"] += 1
                else:
                    held.add(b["sym"])
                    ok.append(b)
            if ok:
                nav_t = nav(t)
                w = nav_t / max(len(open_pos) + len(ok), p.K)
                for pos in open_pos:  # trim what exceeds the target weight
                    e = pos.equity(t)
                    if e > w * (1.0 + 1e-12) and e > 0:
                        f = (e - w) / e
                        c = cost_of(pos, t, f)
                        cash += f * e - c
                        res.costs_paid += c
                        res.n_trades += 1
                        res.turnover += f * (pos.notional_perp(t) + pos.notional_spot(t)) / p.capital
                        pos.s *= 1.0 - f
                for b in ok:
                    mp = perp[b["sym"]]
                    p0p = mp.raw(t)
                    ms_ = spot.get(b["sym"]) if p.variant == "dn" else None
                    p0s = ms_.raw(t) if ms_ is not None else float("nan")
                    unit_cost = (fee_p + mult * b["sp_perp"] / 2.0) + (
                        (fee_s + mult * b["sp_spot"] / 2.0) if p.variant == "dn" else 0.0
                    )
                    n0 = min(w, b["cap"], cash / (1.0 + unit_cost))
                    if n0 <= 0 or not np.isfinite(n0):
                        counters["skip_nothing_to_invest"] += 1
                        continue
                    c = unit_cost * n0
                    cash -= n0 + c
                    res.costs_paid += c
                    res.n_trades += 1
                    res.turnover += n0 * (2.0 if p.variant == "dn" else 1.0) / p.capital
                    open_pos.append(
                        _Pos(
                            b["sym"], t, b["exit"], n0, p0p, p0s, b["sp_perp"], b["sp_spot"], mp, ms_, funding[b["sym"]]
                        )
                    )
        if open_pos:
            invested[_day(t)] = True
        if t % DAY_MS == 0:
            v = nav(t)
            nav_rec[t] = v
            expo_rec[t] = sum(x.notional_perp(t) for x in open_pos) / v if v > 0 else float("nan")
        t += HOUR_MS
    # positions still open at the end are valued at the last readable hour (never exited, no exit cost)
    idx = [_day(m) for m in sorted(nav_rec)]
    res.nav = pd.Series([nav_rec[m] for m in sorted(nav_rec)], index=idx, dtype=float)
    res.exposure = pd.Series([expo_rec[m] for m in sorted(expo_rec)], index=idx, dtype=float)
    days = pd.Index(idx)
    res.invested_days = pd.Series([invested.get(d, False) for d in days], index=days, dtype=bool)
    return res


# ── metrics ───────────────────────────────────────────────────────────────────────────────────
def daily_returns(nav: pd.Series) -> pd.Series:
    return nav.pct_change().dropna()


def max_drawdown(nav: Sequence[float]) -> float:
    v = np.asarray(nav, float)
    if v.size == 0:
        return float("nan")
    peak = np.maximum.accumulate(v)
    return float(np.min(v / peak - 1.0))


def benchmark_series(open_arr: MarketSeries, days: Sequence[str]) -> pd.Series:
    """Buy-and-hold of a market: Open at each listed UTC midnight (NaN if unavailable)."""
    vals = []
    for d in days:
        t = int(pd.Timestamp(d, tz="UTC").timestamp() * 1000)
        vals.append(open_arr.px(t) if t < open_arr.end_ms else float("nan"))
    return pd.Series(vals, index=list(days), dtype=float)


def summarize_result(res: PortfolioResult, btc: Optional[MarketSeries] = None) -> Dict[str, Any]:
    nav = res.nav
    out: Dict[str, Any] = {"counters": res.counters, "n_trades": res.n_trades}
    if nav.size < 3:
        return {**out, "days": int(nav.size), "note": "fewer than 3 daily NAV points"}
    r = daily_returns(nav)
    h = st.mean_hac(r.to_numpy())
    bt = None
    if btc is not None:
        bn = benchmark_series(btc, list(nav.index))
        br = bn.pct_change().dropna()
        diff = (r - br.reindex(r.index)).dropna()
        bt = {
            "mean_daily": float(br.mean()) if len(br) else None,
            "total_return": float(bn.iloc[-1] / bn.iloc[0] - 1.0) if bn.notna().all() and len(bn) > 1 else None,
            "max_drawdown": max_drawdown(bn.dropna().to_numpy()),
            "excess_mean_daily_hac": st.mean_hac(diff.to_numpy()),
        }
    inv = res.invested_days.reindex(nav.index[:-1]).fillna(False)  # day d-1 <-> the return that ends at midnight d
    lag = st.nw_lag(len(r))
    out.update(
        {
            "start": str(nav.index[0]),
            "end": str(nav.index[-1]),
            "days": int(len(r)),
            "final_nav": float(nav.iloc[-1]),
            "total_return": float(nav.iloc[-1] / nav.iloc[0] - 1.0),
            "mean_daily_net": h,  # arithmetic mean of the daily simple returns, Newey–West SE, MDE
            "hac_lag": int(lag),
            "std_daily": float(r.std(ddof=1)),
            "daily_sharpe": float(r.mean() / r.std(ddof=1)) if r.std(ddof=1) > 0 else None,
            "max_drawdown": max_drawdown(nav.to_numpy()),
            "share_days_invested": float(inv.mean()) if len(inv) else None,
            "mean_exposure_midnight": float(np.nanmean(res.exposure.to_numpy())) if len(res.exposure) else None,
            "share_days_up": float((r > 0).mean()),
            "turnover_over_capital": float(res.turnover),
            "costs_paid": float(res.costs_paid),
            "funding_net_received": float(res.funding_net),
            "borrow_paid": float(res.borrow_paid),
            "vs_cash": {"cash_mean_daily": 0.0, **{k: h[k] for k in ("mean", "se", "lo", "hi", "p", "mde")}},
            "vs_btc_buy_and_hold": bt,
        }
    )
    return out
