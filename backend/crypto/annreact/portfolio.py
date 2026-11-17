"""Pure G2 portfolio of DIRECTION_3 section 6: 1000 USDT, fraction f per event, ONE position at a time, round-trip cost c.

An event is traded only if no position is open at its t0 (a position opened at t0 is closed by s0 + X + 5 s); among
events with the same t0 the first in the file order is traded. NAV <- NAV * (1 + f * (exp(G) - 1 - c)); cash earns 0.
"""
from __future__ import annotations

import math

import numpy as np

DAY_MS = 86_400_000


def simulate(t0, g, f: float, cost: float, start_ms: int, end_ms: int, hold_s: int = 305, nav0: float = 1000.0) -> dict:
    t0 = np.asarray(t0, dtype=np.int64)
    g = np.asarray(g, dtype=float)
    n_days = int(math.ceil((end_ms - start_ms) / DAY_MS))
    daily = np.zeros(n_days)                       # daily log growth of the NAV
    nav, busy_until, traded, skipped, ruined = nav0, -1, 0, 0, False
    order = np.argsort(t0, kind="stable")          # stable: file order among equal t0
    for i in order:
        if not np.isfinite(g[i]) or ruined:
            continue
        if t0[i] < busy_until:
            skipped += 1
            continue
        mult = 1.0 + f * (math.exp(g[i]) - 1.0 - cost)
        if mult <= 0:
            ruined, mult = True, 1e-12
        nav *= mult
        daily[min(max(int((t0[i] - start_ms) // DAY_MS), 0), n_days - 1)] += math.log(mult)
        busy_until = int(t0[i]) // 1000 * 1000 + hold_s * 1000
        traded += 1
    cum = np.cumsum(daily)
    dd = float(np.max(np.maximum.accumulate(np.r_[0.0, cum]) - np.r_[0.0, cum]))
    return {"f": f, "cost": cost, "traded": traded, "skipped_position_open": skipped, "ruined": ruined, "days": n_days,
            "nav_end": float(nav), "log_growth_per_day": float(cum[-1] / n_days), "daily_log": daily,
            "max_drawdown_log": dd, "max_drawdown_pct": float(1 - math.exp(-dd))}


def newey_west_se(x, lag: int | None = None) -> float:
    x = np.asarray(x, dtype=float)
    n = x.size
    lag = int(math.floor(4 * (n / 100.0) ** (2.0 / 9.0))) if lag is None else lag
    u = x - x.mean()
    s = float(u @ u) / n
    for k in range(1, min(lag, n - 1) + 1):
        s += 2.0 * (1.0 - k / (lag + 1.0)) * float(u[k:] @ u[:-k]) / n
    return math.sqrt(max(s, 0.0) / n)


def day_bootstrap_ci(daily, seed: int, draws: int = 2000):
    daily = np.asarray(daily, dtype=float)
    rng = np.random.default_rng(seed)
    m = daily[rng.integers(0, daily.size, size=(draws, daily.size))].mean(1)
    return [float(np.quantile(m, 0.05)), float(np.quantile(m, 0.95))]
