"""Pure G2: a 1000 USDT book that shorts the coins of each announcement day (no I/O).

On an announcement day the notional f x NAV is split equally over at most 3 coins (alphabetical among the events with
an outcome; events without an outcome are skipped and counted). Per position: notional N = f NAV / k, margin share
NAV / k; P&L = N [(1 - fee) - (buy / sell)(1 + fee)] - N funding hold_h; if the worst price of the hold reaches
sell (1 + 0.5 / f) the position is liquidated and loses its whole margin share. Cash earns 0. Positions last minutes,
so the book is flat at every day end and the daily return is the sum of the day's P&L over the previous NAV.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from crypto.delistreact import rules
from crypto.forcedflow.stats import newey_west_se, nw_lag


def position_return(sell: float, buy: float, worst: float, hold_s: float, f: float, k: int,
                    fee: float = rules.KRAKEN_FEE_TAKER, funding_per_h: float = rules.FUNDING_PESSIMISTIC_PER_H,
                    mm_share: float = rules.G2["maintenance_share_of_margin"]) -> tuple:
    """(return on NAV, liquidated?) of one position of the day."""
    n = f / k
    if worst >= sell * (1 + mm_share / f):
        return -1.0 / k, True
    pnl = n * ((1 - fee) - (buy / sell) * (1 + fee)) - n * funding_per_h * max(hold_s, 0.0) / 3600.0
    return float(pnl), False


def simulate(ev: pd.DataFrame, start_day: str, end_day_inclusive: str, f: float,
             max_coins: int = rules.G2["max_coins_per_day"], capital: float = rules.G2["capital_usdt"]) -> dict:
    """`ev` columns: date (YYYY-MM-DD), ticker, sell, buy, worst, hold_s (rows with an outcome only)."""
    if f > rules.G2["max_leverage"]:
        raise ValueError("leverage above the pre-registered cap")
    days = pd.date_range(start_day, end_day_inclusive, freq="D")
    r = pd.Series(0.0, index=days)
    liq, used, skipped = 0, 0, 0
    for d, g in ev.groupby("date"):
        g = g.sort_values("ticker")
        skipped += max(0, len(g) - max_coins)
        g = g.iloc[:max_coins]
        k = len(g)
        tot = 0.0
        for row in g.itertuples():
            x, lq = position_return(row.sell, row.buy, row.worst, row.hold_s, f, k)
            tot += x
            liq += int(lq)
            used += 1
        ts = pd.Timestamp(d)
        if ts not in r.index:
            raise ValueError(f"event day {d} outside the book window")
        r[ts] = tot
    nav = capital * (1 + r).cumprod()
    x = r.to_numpy()
    T = len(x)
    growth = (nav.iloc[-1] / capital) ** (1.0 / T) - 1 if nav.iloc[-1] > 0 else -1.0
    se = newey_west_se(x)
    peak = np.maximum.accumulate(np.r_[capital, nav.to_numpy()])
    dd = float(np.max(1 - np.r_[capital, nav.to_numpy()] / peak))
    act = x[x != 0]
    srt = np.sort(act)[::-1]
    return {"f": f, "calendar_days": T, "active_days": int((x != 0).sum()), "positions": used, "liquidations": liq,
            "skipped_over_cap": skipped, "nav_end": float(nav.iloc[-1]),
            "growth_per_day": float(growth), "mean_daily_return": float(x.mean()), "se_nw": float(se),
            "nw_lag": nw_lag(T), "t_nw": float(x.mean() / se) if se > 0 else float("nan"),
            "mean_active_day_return": float(act.mean()) if act.size else float("nan"),
            "growth_without_best_2_days": float((np.prod(1 + np.r_[srt[2:], np.zeros(T - act.size)]) ** (1 / T)) - 1)
            if act.size > 2 else float("nan"),
            "max_drawdown": dd, "target_growth_per_day": rules.G2["target_growth_per_day"],
            "excess_over_cash_per_day": float(growth),
            "best_days": [(str(i.date()), float(v)) for i, v in r.sort_values(ascending=False).iloc[:3].items()],
            "worst_days": [(str(i.date()), float(v)) for i, v in r.sort_values().iloc[:3].items()]}


def gate_g2(primary: dict) -> dict:
    g = rules.G2["gate"]
    ok = primary["f"] <= g["f_max"] and primary["growth_per_day"] >= g["growth_min_per_day"] and \
        (primary["t_nw"] if math.isfinite(primary["t_nw"]) else -1) >= g["t_min"]
    return {"passed": bool(ok), "growth_per_day": primary["growth_per_day"], "t_nw": primary["t_nw"],
            "rule": "growth >= +0.10 %/calendar day at f <= 1 and NW t >= 1.645"}
