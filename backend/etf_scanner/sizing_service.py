"""
etf_scanner/sizing_service.py — attach the sizing fields (sizing.py) to signal / candidate rows. Read only.
================================================================================
`SizingService(params, fx, resolver)` is what the API and the runner use. It adds fields, never renames or removes
one: a row keeps every key it had and gains `sizing.SIZING_FIELDS` (+ `live_*` stay as the row has them).

Which prices:
  signal / outcome rows   entry = `entry_price`, TP = `take_profit_price`, SL = `stop_loss_price` (stored in the ISO
                          main unit: the scanner scaled GBX already, so the price currency is the row's ISO `currency`)
  Stage-1 candidate rows  entry = the live price when the live bar was used, else the last close; TP = P_peak *
                          (1 - TP_GAP), SL = entry * (1 - STOP_PCT) (`hitting.barrier_levels`, the live defaults of
                          `params.py`): indicative, the actual levels are fixed at the pre-close trigger.

FX: `fx.rate(price_ccy, capital_ccy, allow_fetch=False)` — the API never waits on Yahoo for a rate it has cached; a
value from the fallback cache is used with `sizing_note = "fx_cached_fallback"` and its timestamp in `fx_rate_ts`.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Sequence

from etf_scanner import fx as FXM
from etf_scanner import hitting as H
from etf_scanner import params as PRM
from etf_scanner import sizing as SZ


def _num(x) -> Optional[float]:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and abs(v) != float("inf") else None


class SizingService:
    def __init__(self, params: SZ.SizingParams = SZ.SizingParams(), fx: Optional[FXM.FxRates] = None,
                 resolver: Optional[FXM.CurrencyResolver] = None, allow_fx_fetch: bool = False):
        self.params = params
        self.fx = fx or FXM.FxRates()
        self.resolver = resolver or FXM.CurrencyResolver()
        self.allow_fx_fetch = allow_fx_fetch                     # True for the runner, False for API requests

    def price_currency(self, row: Mapping, budget: List[int]) -> Optional[str]:
        cur, _ = self.resolver.resolve(str(row.get("ticker", "")), row.get("venue"), row.get("currency"), budget)
        return FXM.iso_for_scanner_prices(cur)                  # the scanner's prices are in the ISO main unit

    def levels_for(self, row: Mapping) -> Dict[str, Optional[float]]:
        """(entry, tp, sl) of a row, in the row's own price unit."""
        if row.get("entry_price") is not None:                  # a stored signal / outcome
            return {"entry": _num(row.get("entry_price")), "tp": _num(row.get("take_profit_price")),
                    "sl": _num(row.get("stop_loss_price"))}
        live = _num(row.get("live_price")) if row.get("live_bar_status") == "used" else None
        entry = live if live is not None else _num(row.get("last_close"))
        peak = _num(row.get("peak_price"))
        if entry is None or peak is None or entry <= 0:
            return {"entry": entry, "tp": None, "sl": None}
        lv = H.barrier_levels(peak, entry, PRM.TP_GAP, PRM.STOP_PCT)
        return {"entry": entry, "tp": float(lv["tp"]), "sl": float(lv["sl"])}

    def size_row(self, row: Mapping, budget: Optional[List[int]] = None) -> Dict:
        budget = budget if budget is not None else [self.resolver.max_fetch]
        lv = self.levels_for(row)
        ccy = self.price_currency(row, budget)
        if not ccy:
            return SZ.size_position(lv["entry"], None, None, self.params)
        quote = self.fx.rate(ccy, self.params.capital_currency, allow_fetch=self.allow_fx_fetch)
        if quote is None:
            return SZ.size_position(lv["entry"], ccy, None, self.params)
        return SZ.size_position(lv["entry"], ccy, quote.rate, self.params, p_tp_raw=lv["tp"], p_sl_raw=lv["sl"],
                                fx_rate_ts=quote.ts, fx_note=SZ.NOTE_FX_CACHED if quote.is_fallback else None)

    def enrich(self, rows: Iterable[Mapping], affordable_only: bool = False) -> List[Dict]:
        """Rows + sizing fields (additive). `affordable_only` keeps only `is_affordable is True`."""
        rows = list(rows)
        budget = [self.resolver.max_fetch]
        ccys = {FXM.iso_for_scanner_prices(r.get("currency")) for r in rows}
        self.fx.warm([c for c in ccys if c], self.params.capital_currency)
        out = []
        for r in rows:
            d = dict(r)
            d.update(self.size_row(r, budget))
            if affordable_only and d["is_affordable"] is not True:
                continue
            out.append(d)
        return out

    @staticmethod
    def summarize(rows: Sequence[Mapping]) -> Dict[str, int]:
        """Counts over sized rows (before any affordable-only filter): what the UI shows next to the toggle."""
        c = {"total": len(rows), "affordable": 0, "price_gt_capital": 0, "currency_or_fx_missing": 0}
        for r in rows:
            a = r.get("is_affordable")
            if a is True:
                c["affordable"] += 1
            elif a is False:
                c["price_gt_capital"] += 1
            else:
                c["currency_or_fx_missing"] += 1
        return c

    def describe(self) -> Dict:
        p = self.params
        return {"capital": p.capital, "capital_currency": p.capital_currency,
                "commission_per_order": p.commission_per_order, "spread_bps": p.spread_bps,
                "net_targets": list(PRM.NET_TARGETS)}
