"""
costs.py — transaction-cost model of the execution agent (pure).
================================================================================
Fill at the next session's Open, in USD:

    p_f = Open_{t+1} * (1 + side * (sp/2 + Y * sigma_d * sqrt(Q / ADV)))

    side   +1 buy, -1 sell
    sp     effective spread = max(floor, CS), CS = mean of the daily
           Corwin-Schultz estimates over the last 21 sessions (negative
           estimates are already 0 by the metric-graph convention)
    Y      impact coefficient (1); sigma_d = sigma_hat_1 (daily vol)
    Q      order notional in USD (|shares| * Open); ADV = mean(Close*Volume)

Commission: 2.95 EUR per order converted at the EURUSD close of the fill
date; when that date has no rate, the last rate NOT after the fill is used;
if none exists the fill fails (no estimate) -> None.

Minimum trade: an order executes only if |dw| * NAV >= commission / 100 bps
(GATE-4 decision; ~335 USD, 0.7% of the 50,000 USD NAV); a full exit
(target weight 0) is always allowed.
"""

from __future__ import annotations

import bisect
import math
from datetime import date
from typing import Optional, Sequence

BPS = 1e-4
SPREAD_FLOOR_BPS = 5.0
COMMISSION_EUR = 2.95
MIN_TRADE_BPS = 100.0
IMPACT_Y = 1.0


def effective_spread(cs_mean: Optional[float],
                     floor_bps: float = SPREAD_FLOOR_BPS) -> float:
    """sp = max(floor, CS) as a fraction (CS missing -> the floor)."""
    floor = floor_bps * BPS
    if cs_mean is None or not math.isfinite(cs_mean):
        return floor
    return max(floor, float(cs_mean))


def impact(sigma_d: float, notional_usd: float, adv_usd: float,
           impact_y: float = IMPACT_Y) -> float:
    """Y * sigma_d * sqrt(Q / ADV) (fraction of the price)."""
    if notional_usd < 0 or sigma_d < 0 or impact_y < 0:
        raise ValueError("notional, sigma_d and Y must be >= 0")
    if notional_usd == 0 or impact_y == 0 or sigma_d == 0:
        return 0.0
    if not adv_usd > 0:
        raise ValueError("ADV must be > 0 for a non-zero impact")
    return impact_y * sigma_d * math.sqrt(notional_usd / adv_usd)


def fill_price(open_next: float, side: int, spread: float, sigma_d: float,
               notional_usd: float, adv_usd: float,
               impact_y: float = IMPACT_Y) -> float:
    """p_f = Open * (1 + side * (spread/2 + impact))."""
    if side not in (1, -1):
        raise ValueError("side must be +1 (buy) or -1 (sell)")
    if not open_next > 0:
        raise ValueError("open price must be > 0")
    if spread < 0:
        raise ValueError("spread must be >= 0")
    cost = 0.5 * spread + impact(sigma_d, notional_usd, adv_usd, impact_y)
    return open_next * (1.0 + side * cost)


def fx_rate_on(fill_date: date, fx_dates: Sequence[date],
               fx_rates: Sequence[float]) -> Optional[float]:
    """Rate of fill_date, else the last one NOT after it; None if none.

    fx_dates must be sorted ascending (one rate per date).
    """
    i = bisect.bisect_right(list(fx_dates), fill_date)
    while i > 0:
        rate = fx_rates[i - 1]
        if rate is not None and math.isfinite(rate) and rate > 0:
            return float(rate)
        i -= 1
    return None


def commission_usd(eurusd: Optional[float],
                   commission_eur: float = COMMISSION_EUR) -> Optional[float]:
    """Commission in USD at the given EURUSD rate (None -> fill fails)."""
    if eurusd is None or not math.isfinite(eurusd) or eurusd <= 0:
        return None
    return commission_eur * float(eurusd)


def min_trade_value(commission: float,
                    min_trade_bps: float = MIN_TRADE_BPS) -> float:
    """Smallest tradable notional: commission / (min_trade_bps)."""
    return commission / (min_trade_bps * BPS)


def trade_allowed(delta_w: float, nav: float, target_w: float,
                  commission: float,
                  min_trade_bps: float = MIN_TRADE_BPS) -> bool:
    """Minimum-trade rule; a full exit (target 0) is always allowed."""
    if delta_w == 0:
        return False
    if target_w == 0 and delta_w < 0:
        return True
    return abs(delta_w) * nav >= min_trade_value(commission, min_trade_bps)


def round_trip_cost_bps(notional_usd: float, spread: float, sigma_d: float,
                        adv_usd: float, commission: float,
                        impact_y: float = IMPACT_Y) -> float:
    """Buy-then-sell cost of a trade of notional Q, in bps of Q.

    2 * (commission / Q + spread/2 + impact); feeds {{COST_BPS}}.
    """
    if not notional_usd > 0:
        raise ValueError("notional must be > 0")
    one_way = (commission / notional_usd + 0.5 * spread
               + impact(sigma_d, notional_usd, adv_usd, impact_y))
    return 2.0 * one_way / BPS
