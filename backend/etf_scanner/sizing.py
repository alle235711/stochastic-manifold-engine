"""
etf_scanner/sizing.py — position size and levels NET of costs (pure functions, no I/O; simulation only, no orders).
================================================================================
Given a raw entry price, a currency and an FX rate, how many whole shares does the capital buy, and what does a
take-profit / stop-loss mean after the costs of a round trip?

Notation (docs/etf_scanner/NOTES_live_bar_sizing.md §2.2). K capital, c commission per ORDER (two orders: entry and
exit), s round-trip spread in basis points of the invested amount.

    scale     0.01 if the price currency is a pence code (GBX / GBp), else 1.0       (never inferred from a price)
    P_major   P_raw * scale                    price in the main unit of the currency (GBP for GBX)
    P_c       P_major * fx                     price in the capital currency (fx = capital-currency units per 1
                                               unit of the price's main currency)
    N         floor(K / P_c * (1 + 1e-12))     whole shares; 0 if P_raw is not finite / <= 0 or P_c > K
    I         N * P_c                          amount invested
    C         2c + I * s / 1e4                 round-trip cost (commissions + spread)
    b         C / I                            break-even move: the gross return that pays the costs
    price_net_x   P_raw * (1 + x + b)          in the SAME unit as P_raw (so as P_entry / P_tp): the price at which the
                                               net return after C is exactly x     (x = 0.5 %, 1.0 %)
    net_tp    N * (P_tp - P_raw) * scale * fx - C        (amount; % of I)
    net_sl    N * (P_sl - P_raw) * scale * fx - C        (negative: the net loss at the stop)

The identity N * (price_net_x - P_raw) * scale * fx - C == x * I holds by construction (tests, 1e-9).

What is NOT in these numbers: the variation of the FX rate while the position is held (exposed as a note when
fx != 1), slippage beyond the declared spread, taxes, the dividend, the intraday gap on the stop. The spread is a
declared constant, not a measurement.

Missing information is never replaced by a guess: no currency -> `sizing_note = "currency_unknown"`, no rate ->
`"fx_unavailable"`, and every sizing field is None (`is_affordable` is None, not False). A rate of 1 between two
different currencies is never assumed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional

from etf_scanner import params as PRM

REL_TOL = 1e-12
NOTE_OK = "ok"
NOTE_PRICE_GT_CAPITAL = "price_gt_capital"
NOTE_INVALID_PRICE = "invalid_price"
NOTE_CURRENCY_UNKNOWN = "currency_unknown"
NOTE_FX_UNAVAILABLE = "fx_unavailable"
NOTE_FX_CACHED = "fx_cached_fallback"
FX_EXPOSURE_NOTE = ("price and levels are converted at today's rate: the FX variation while the position is held "
                    "is not included")

SIZING_FIELDS = ("affordable_shares", "invested_amount", "capital_utilization_pct", "is_affordable", "cost_total",
                 "breakeven_pct", "price_net_05pct", "price_net_10pct", "net_tp_amount", "net_tp_pct",
                 "net_sl_amount", "net_sl_pct", "fx_rate", "fx_rate_ts", "price_currency", "capital_currency",
                 "sizing_note", "fx_exposure_note")


@dataclass(frozen=True)
class SizingParams:
    capital: float = PRM.CAPITAL
    capital_currency: str = PRM.CAPITAL_CURRENCY
    commission_per_order: float = PRM.COMMISSION_PER_ORDER
    spread_bps: float = PRM.SPREAD_BPS

    def __post_init__(self):
        if not (isinstance(self.capital, (int, float)) and math.isfinite(self.capital) and self.capital > 0):
            raise ValueError("capital must be a finite number > 0")
        if not (math.isfinite(self.commission_per_order) and self.commission_per_order >= 0):
            raise ValueError("commission_per_order must be a finite number >= 0")
        if not (math.isfinite(self.spread_bps) and self.spread_bps >= 0):
            raise ValueError("spread_bps must be a finite number >= 0")
        if not self.capital_currency:
            raise ValueError("capital_currency is required")


def scale_factor(price_currency: Optional[str]) -> float:
    """0.01 for the pence codes, 1.0 otherwise. Only the currency code decides, never the size of a price."""
    return 0.01 if price_currency in PRM.GBX_CODES else 1.0


def major_currency(price_currency: Optional[str]) -> Optional[str]:
    """The main (ISO) unit of the price currency: GBX / GBp -> GBP."""
    if price_currency is None:
        return None
    return "GBP" if price_currency in PRM.GBX_CODES else str(price_currency).upper()


def _finite_pos(x) -> bool:
    try:
        return x is not None and math.isfinite(float(x)) and float(x) > 0
    except (TypeError, ValueError):
        return False


def _blank(price_currency, capital_currency, note, fx_rate=None, fx_rate_ts=None) -> Dict:
    d = {k: None for k in SIZING_FIELDS}
    d.update(price_currency=price_currency, capital_currency=capital_currency, sizing_note=note, fx_rate=fx_rate,
             fx_rate_ts=fx_rate_ts)
    return d


def size_position(p_raw, price_currency: Optional[str], fx_rate: Optional[float], params: SizingParams = SizingParams(),
                  p_tp_raw=None, p_sl_raw=None, fx_rate_ts: Optional[str] = None,
                  fx_note: Optional[str] = None) -> Dict:
    """Sizing fields of one listing (see the module docstring). `fx_rate` None means "not available" and is only
    legitimate when the price currency differs from the capital currency (the caller resolves the identity rate 1.0
    for the same currency). `fx_note` is passed through as `sizing_note` when the rate came from the fallback cache
    ("fx_cached_fallback")."""
    cap_ccy = params.capital_currency
    if not price_currency:
        return _blank(None, cap_ccy, NOTE_CURRENCY_UNKNOWN)
    if not _finite_pos(fx_rate):
        return _blank(price_currency, cap_ccy, NOTE_FX_UNAVAILABLE)
    fx = float(fx_rate)
    scale = scale_factor(price_currency)
    out = _blank(price_currency, cap_ccy, fx_note or NOTE_OK, fx_rate=fx, fx_rate_ts=fx_rate_ts)
    out["fx_exposure_note"] = FX_EXPOSURE_NOTE if fx != 1.0 else None
    K = float(params.capital)
    if not _finite_pos(p_raw):
        out.update(affordable_shares=0, is_affordable=False, sizing_note=NOTE_INVALID_PRICE)
        return out
    p_raw = float(p_raw)
    p_c = p_raw * scale * fx
    n = int(math.floor(K / p_c * (1.0 + REL_TOL))) if math.isfinite(p_c) and p_c > 0 else 0
    if n < 1:
        out.update(affordable_shares=0, is_affordable=False, sizing_note=NOTE_PRICE_GT_CAPITAL)
        return out
    invested = n * p_c
    cost = 2.0 * params.commission_per_order + invested * params.spread_bps / 1e4
    b = cost / invested
    out.update(affordable_shares=n, invested_amount=invested, capital_utilization_pct=100.0 * invested / K,
               is_affordable=True, cost_total=cost, breakeven_pct=100.0 * b,
               price_net_05pct=p_raw * (1.0 + PRM.NET_TARGETS[0] + b),
               price_net_10pct=p_raw * (1.0 + PRM.NET_TARGETS[1] + b))
    if _finite_pos(p_tp_raw):
        amt = n * (float(p_tp_raw) - p_raw) * scale * fx - cost
        out.update(net_tp_amount=amt, net_tp_pct=100.0 * amt / invested)
    if _finite_pos(p_sl_raw):
        amt = n * (float(p_sl_raw) - p_raw) * scale * fx - cost
        out.update(net_sl_amount=amt, net_sl_pct=100.0 * amt / invested)
    return out
