"""
Event -> compact JSON-able record (one dict per line in the NDJSON files).

Keys (short on purpose; every file is gzip'd, but fewer bytes are fewer bytes):
  rx  receive timestamp, ns since epoch (local clock)      ex  exchange trade/transaction time, ms (may be null)
  ev  exchange event time, ms (may be null)                s   symbol
Per kind
  trades : id, p, q, side ("b"/"s" = aggressor/TAKER side), k ("trade" spot raw | "agg" usdm aggregate)
  book   : u, b, bq, a, aq
  depth  : u, bids [[p,q],...], asks [[p,q],...]
  mark   : mp, ip, esp, fr (funding rate), nft (next funding time ms)
  liq    : side (order side), type, tif, q, p, ap, st (status), lq (last filled qty), fq (filled qty)
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

from ..adapters.base import BookTicker, DepthSnapshot, Liquidation, MarkPrice, Trade


def kind_of(ev: Any) -> str:
    if isinstance(ev, Trade):
        return "trades"
    if isinstance(ev, BookTicker):
        return "book"
    if isinstance(ev, DepthSnapshot):
        return "depth"
    if isinstance(ev, MarkPrice):
        return "mark"
    if isinstance(ev, Liquidation):
        return "liq"
    raise TypeError(f"unknown event type {type(ev).__name__}")


def to_record(ev: Any) -> Dict[str, Any]:
    base: Dict[str, Any] = {
        "rx": ev.recv_ts_ns,
        "ex": getattr(ev, "exch_ts_ms", None),
        "ev": getattr(ev, "event_ts_ms", None),
        "s": ev.symbol,
    }
    if isinstance(ev, Trade):
        base.update(
            id=ev.trade_id,
            p=ev.price,
            q=ev.qty,
            side="b" if ev.aggressor == "buy" else "s",
            k="agg" if ev.kind == "aggTrade" else "trade",
        )
    elif isinstance(ev, BookTicker):
        base.update(u=ev.update_id, b=ev.bid, bq=ev.bid_qty, a=ev.ask, aq=ev.ask_qty)
    elif isinstance(ev, DepthSnapshot):
        base.update(u=ev.last_update_id, bids=[list(x) for x in ev.bids], asks=[list(x) for x in ev.asks])
    elif isinstance(ev, MarkPrice):
        base.update(
            ex=None,
            mp=ev.mark_price,
            ip=ev.index_price,
            esp=ev.est_settle_price,
            fr=ev.funding_rate,
            nft=ev.next_funding_ms,
        )
    elif isinstance(ev, Liquidation):
        base.update(
            side=ev.side,
            type=ev.order_type,
            tif=ev.time_in_force,
            q=ev.qty,
            p=ev.price,
            ap=ev.avg_price,
            st=ev.status,
            lq=ev.last_filled_qty,
            fq=ev.filled_qty,
        )
    else:
        raise TypeError(f"unknown event type {type(ev).__name__}")
    return base


def route(ev: Any) -> Tuple[str, str, str]:
    """(market, kind, symbol)"""
    return ev.market, kind_of(ev), ev.symbol
