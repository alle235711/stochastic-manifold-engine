"""
crypto/adapters/binance.py — Binance spot + USDⓈ-M futures, PUBLIC endpoints only.

Provenance of every endpoint / stream / payload (be explicit about what was
actually read, per the C0 brief; "NOT VERIFIED" items are isolated below and
covered by fixtures so a mismatch shows up as a ParseError, not as silent data):

  VERIFIED against the official docs read on 2026-11-08 (github.com/binance/
  binance-spot-api-docs, master: rest-api.md, web-socket-streams.md, filters.md,
  CHANGELOG.md "Last Updated 2026-10-30"; github.com/binance/binance-public-data
  README + python/utility.py; binance-connector-python usds-futures client README/CHANGELOG):
    * spot  GET /api/v3/exchangeInfo (weight 20), /api/v3/ticker/24hr?type=MINI
      (weight 80 for all symbols; MINI carries `count` and `quoteVolume`),
      /api/v3/ticker/bookTicker (weight 4 for all symbols), request-weight limit
      6000/min per IP (exchangeInfo `rateLimits`), 429 -> back off, 418 -> IP ban.
    * spot  WS base wss://stream.binance.com:9443 (also wss://data-stream.binance.vision
      for market data only), combined stream /stream?streams=a/b, lowercase symbols,
      <=1024 streams per connection, 300 connection attempts / 5 min / IP, server
      ping every 20 s (the websockets library answers pings), 24 h connection lifetime,
      `serverShutdown` event, 5 incoming messages / s.
    * spot  payloads: trade (E,T,t,p,q,m), bookTicker (u,s,b,B,a,A — NO timestamps),
      partial depth <sym>@depth<N> (lastUpdateId,bids,asks — NO symbol, NO timestamps).
    * futures: SDK default WS base is wss://fstream.binance.com (README), payloads
      gained extra fields `st`/`ps` in 2026 (parsers ignore unknown fields).
    * bulk: data.binance.vision paths (data/spot|futures/um/{daily|monthly}/<dataset>/...),
      spot timestamps are MICROSECONDS from 2025-01-01 (README note).

  NOT VERIFIED (developers.binance.com is unreachable from the build sandbox; written
  from the documented schemas as known before 2026 — re-check on the laptop with
  `python -m crypto.events probe` and the recorder's first minutes of output):
    * usdm REST: GET /fapi/v1/exchangeInfo, /fapi/v1/ticker/bookTicker, weights.
    * usdm WS payloads: aggTrade, bookTicker (e,u,E,T,s,b,B,a,A), partial depth
      (<sym>@depth<N>@500ms, e=depthUpdate,E,T,s,U,u,pu,b,a), markPrice@1s
      (e,E,s,p,i,P,r,T), forceOrder (e,E,o{s,S,o,f,q,p,ap,X,l,z,T}).
    * forceOrder throttling: the futures docs state at most ONE liquidation snapshot
      per symbol per 1000 ms (the latest) is pushed — recorded liquidations are a
      LOWER BOUND on real liquidations.
    * the futures WS routing: Binance has announced separate public/market/private
      URL paths for fstream; if the plain base stops delivering, change
      `FUTURES_WS_BASE` (config) — nothing else depends on it.
    * data.binance.vision fundingRate (monthly, futures/um) column names and the
      existence of any liquidation history (`liquidationSnapshot`) — see crypto.bulk.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

from ..http import RestClient, WeightLimiter
from .base import (
    BookTicker,
    BookTop,
    DepthSnapshot,
    ExchangeAdapter,
    Level,
    Liquidation,
    MarkPrice,
    ParseError,
    SymbolInfo,
    Ticker24h,
    Trade,
)

SPOT_REST = "https://api.binance.com"
SPOT_REST_DATA_ONLY = "https://data-api.binance.vision"  # market-data-only mirror (docs: general info)
FUTURES_REST = "https://fapi.binance.com"
SPOT_WS_BASE = "wss://stream.binance.com:9443"
FUTURES_WS_BASE = "wss://fstream.binance.com"
SPOT_WEIGHT_LIMIT_PER_MIN = 6000  # exchangeInfo.rateLimits REQUEST_WEIGHT (verified)
FUTURES_WEIGHT_LIMIT_PER_MIN = 2400  # NOT VERIFIED (documented value at time of writing; header observed anyway)
MAX_STREAMS_PER_CONNECTION = 1024  # verified (spot); same order of magnitude for futures

CHANNELS = ("trades", "book", "depth", "mark", "liq")


# ── primitive helpers ───────────────────────────────────────────────────────────────
def _f(d: Dict[str, Any], key: str) -> float:
    try:
        return float(d[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ParseError(f"missing/invalid numeric field {key!r} in {list(d)[:12]}") from exc


def _f_opt(d: Dict[str, Any], key: str) -> Optional[float]:
    v = d.get(key)
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError) as exc:
        raise ParseError(f"invalid numeric field {key!r}: {v!r}") from exc


def _i(d: Dict[str, Any], key: str) -> int:
    try:
        return int(d[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ParseError(f"missing/invalid integer field {key!r} in {list(d)[:12]}") from exc


def _i_opt(d: Dict[str, Any], key: str) -> Optional[int]:
    v = d.get(key)
    if v in (None, ""):
        return None
    try:
        return int(v)
    except (TypeError, ValueError) as exc:
        raise ParseError(f"invalid integer field {key!r}: {v!r}") from exc


def _levels(raw: Any, what: str) -> List[Level]:
    if not isinstance(raw, list):
        raise ParseError(f"{what}: expected a list of [price, qty]")
    try:
        return [(float(p), float(q)) for p, q, *_ in raw]
    except (TypeError, ValueError) as exc:
        raise ParseError(f"{what}: malformed level") from exc


def _filter(filters: Sequence[Dict[str, Any]], ftype: str, key: str) -> Optional[float]:
    for f in filters or []:
        if f.get("filterType") == ftype:
            try:
                v = float(f[key])
            except (KeyError, TypeError, ValueError):
                return None
            return v if v > 0 else None
    return None


# ── REST row parsers (one function per message type) ────────────────────────────────────
def parse_symbol_info(row: Dict[str, Any], market: str) -> SymbolInfo:
    try:
        filters = row.get("filters") or []
        return SymbolInfo(
            symbol=row["symbol"],
            base=row["baseAsset"],
            quote=row["quoteAsset"],
            status=row["status"],
            tick_size=_filter(filters, "PRICE_FILTER", "tickSize"),
            step_size=_filter(filters, "LOT_SIZE", "stepSize"),
            spot_trading_allowed=bool(row.get("isSpotTradingAllowed", True)) if market == "spot" else True,
            contract_type=row.get("contractType"),
        )
    except KeyError as exc:
        raise ParseError(f"exchangeInfo row missing {exc}") from exc


def parse_ticker_24h(row: Dict[str, Any]) -> Ticker24h:
    return Ticker24h(
        symbol=str(row.get("symbol") or _raise("ticker24hr: symbol")),
        last_price=_f(row, "lastPrice"),
        base_volume=_f(row, "volume"),
        quote_volume=_f(row, "quoteVolume"),
        trade_count=_i(row, "count"),
        open_time_ms=_i(row, "openTime"),
        close_time_ms=_i(row, "closeTime"),
    )


def parse_book_top(row: Dict[str, Any]) -> BookTop:
    return BookTop(
        symbol=str(row.get("symbol") or _raise("bookTicker: symbol")),
        bid=_f(row, "bidPrice"),
        bid_qty=_f(row, "bidQty"),
        ask=_f(row, "askPrice"),
        ask_qty=_f(row, "askQty"),
    )


def _raise(msg: str):
    raise ParseError(f"missing {msg}")


# ── WebSocket payload parsers (one function per message type) ───────────────────────────
def parse_spot_trade(d: Dict[str, Any], recv_ts_ns: int = 0) -> Trade:
    """{"e":"trade","E","s","t","p","q","T","m"}  m = buyer is the market maker -> taker SOLD."""
    return Trade(
        "binance",
        "spot",
        d.get("s") or _raise("trade.s"),
        _i_opt(d, "t"),
        _f(d, "p"),
        _f(d, "q"),
        "sell" if bool(d.get("m")) else "buy",
        _i(d, "T"),
        _i_opt(d, "E"),
        recv_ts_ns,
        "trade",
    )


def parse_usdm_agg_trade(d: Dict[str, Any], recv_ts_ns: int = 0) -> Trade:
    """{"e":"aggTrade","E","s","a","p","q","f","l","T","m"} (aggregate of one taker order)."""
    return Trade(
        "binance",
        "usdm",
        d.get("s") or _raise("aggTrade.s"),
        _i_opt(d, "a"),
        _f(d, "p"),
        _f(d, "q"),
        "sell" if bool(d.get("m")) else "buy",
        _i(d, "T"),
        _i_opt(d, "E"),
        recv_ts_ns,
        "aggTrade",
    )


def parse_spot_book_ticker(d: Dict[str, Any], recv_ts_ns: int = 0) -> BookTicker:
    """{"u","s","b","B","a","A"} — the spot stream publishes no exchange timestamp."""
    return BookTicker(
        "binance",
        "spot",
        d.get("s") or _raise("bookTicker.s"),
        _i_opt(d, "u"),
        _f(d, "b"),
        _f(d, "B"),
        _f(d, "a"),
        _f(d, "A"),
        None,
        None,
        recv_ts_ns,
    )


def parse_usdm_book_ticker(d: Dict[str, Any], recv_ts_ns: int = 0) -> BookTicker:
    """{"e":"bookTicker","u","E","T","s","b","B","a","A"}"""
    return BookTicker(
        "binance",
        "usdm",
        d.get("s") or _raise("bookTicker.s"),
        _i_opt(d, "u"),
        _f(d, "b"),
        _f(d, "B"),
        _f(d, "a"),
        _f(d, "A"),
        _i_opt(d, "T"),
        _i_opt(d, "E"),
        recv_ts_ns,
    )


def parse_spot_partial_depth(d: Dict[str, Any], symbol: str, recv_ts_ns: int = 0) -> DepthSnapshot:
    """{"lastUpdateId","bids":[[p,q]],"asks":[[p,q]]} — symbol comes from the stream name."""
    return DepthSnapshot(
        "binance",
        "spot",
        symbol,
        _i_opt(d, "lastUpdateId"),
        _levels(d.get("bids"), "bids"),
        _levels(d.get("asks"), "asks"),
        None,
        None,
        recv_ts_ns,
    )


def parse_usdm_partial_depth(d: Dict[str, Any], recv_ts_ns: int = 0) -> DepthSnapshot:
    """{"e":"depthUpdate","E","T","s","U","u","pu","b":[[p,q]],"a":[[p,q]]} (top-N snapshot)."""
    return DepthSnapshot(
        "binance",
        "usdm",
        d.get("s") or _raise("depth.s"),
        _i_opt(d, "u"),
        _levels(d.get("b"), "b"),
        _levels(d.get("a"), "a"),
        _i_opt(d, "T"),
        _i_opt(d, "E"),
        recv_ts_ns,
    )


def parse_mark_price(d: Dict[str, Any], recv_ts_ns: int = 0) -> MarkPrice:
    """{"e":"markPriceUpdate","E","s","p","i","P","r","T"}  r = funding rate, T = next funding time."""
    return MarkPrice(
        "binance",
        "usdm",
        d.get("s") or _raise("markPrice.s"),
        _f(d, "p"),
        _f_opt(d, "i"),
        _f_opt(d, "P"),
        _f_opt(d, "r"),
        _i_opt(d, "T"),
        _i(d, "E"),
        recv_ts_ns,
    )


def parse_force_order(d: Dict[str, Any], recv_ts_ns: int = 0) -> Liquidation:
    """{"e":"forceOrder","E","o":{"s","S","o","f","q","p","ap","X","l","z","T"}}"""
    o = d.get("o")
    if not isinstance(o, dict):
        raise ParseError("forceOrder: missing order object 'o'")
    return Liquidation(
        "binance",
        "usdm",
        o.get("s") or _raise("forceOrder.o.s"),
        str(o.get("S") or _raise("o.S")),
        str(o.get("o", "")),
        str(o.get("f", "")),
        _f(o, "q"),
        _f(o, "p"),
        _f(o, "ap"),
        str(o.get("X", "")),
        _f(o, "l"),
        _f(o, "z"),
        _i(o, "T"),
        _i(d, "E"),
        recv_ts_ns,
    )


class BinanceAdapter(ExchangeAdapter):
    name = "binance"

    def __init__(
        self,
        *,
        spot_rest: str = SPOT_REST,
        futures_rest: str = FUTURES_REST,
        spot_ws: str = SPOT_WS_BASE,
        futures_ws: str = FUTURES_WS_BASE,
        weight_budget_fraction: float = 0.25,
        transport=None,
        sleep=None,
    ):
        self.spot_ws, self.futures_ws = spot_ws.rstrip("/"), futures_ws.rstrip("/")
        self._rest_cfg = {
            "spot": (spot_rest, SPOT_WEIGHT_LIMIT_PER_MIN),
            "usdm": (futures_rest, FUTURES_WEIGHT_LIMIT_PER_MIN),
        }
        self._fraction = weight_budget_fraction
        self._transport, self._sleep = transport, sleep
        self._clients: Dict[str, RestClient] = {}

    # ── REST ──
    def _client(self, market: str) -> RestClient:
        if market not in self._rest_cfg:
            raise KeyError(f"unknown market {market!r} (spot | usdm)")
        if market not in self._clients:
            base, limit = self._rest_cfg[market]
            kw: Dict[str, Any] = {"transport": self._transport}
            if self._sleep is not None:
                kw["sleep"] = self._sleep
            lim_kw = {"sleep": self._sleep} if self._sleep is not None else {}
            self._clients[market] = RestClient(base, WeightLimiter(limit, self._fraction, **lim_kw), **kw)
        return self._clients[market]

    def exchange_info(self, market: str) -> List[SymbolInfo]:
        if market == "spot":
            data = self._client(market).get("/api/v3/exchangeInfo", {"symbolStatus": "TRADING"}, weight=20)
        else:
            data = self._client(market).get("/fapi/v1/exchangeInfo", weight=1)
        rows = data.get("symbols") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ParseError("exchangeInfo: no 'symbols' list")
        return [parse_symbol_info(r, market) for r in rows]

    def ticker_24h(self, market: str) -> List[Ticker24h]:
        if market == "spot":
            data = self._client(market).get("/api/v3/ticker/24hr", {"type": "MINI"}, weight=80)
        else:
            data = self._client(market).get("/fapi/v1/ticker/24hr", weight=40)  # NOT VERIFIED weight
        if not isinstance(data, list):
            raise ParseError("ticker/24hr: expected a list")
        return [parse_ticker_24h(r) for r in data]

    def book_tickers(self, market: str) -> List[BookTop]:
        if market == "spot":
            data = self._client(market).get("/api/v3/ticker/bookTicker", weight=4)
        else:
            data = self._client(market).get("/fapi/v1/ticker/bookTicker", weight=2)  # NOT VERIFIED weight
        if not isinstance(data, list):
            raise ParseError("ticker/bookTicker: expected a list")
        return [parse_book_top(r) for r in data]

    def weight_stats(self, market: str) -> Dict[str, Any]:
        c = self._clients.get(market)
        return {
            "requests": c.requests if c else 0,
            "waited_s": round(c.limiter.waited_s, 2) if c else 0.0,
            "budget_per_min": c.limiter.budget if c else None,
        }

    def close(self) -> None:
        for c in self._clients.values():
            c.close()

    # ── WebSocket ──
    def ws_url(self, market: str, streams: Sequence[str]) -> str:
        if not streams:
            raise ValueError("no streams")
        if len(streams) > MAX_STREAMS_PER_CONNECTION:
            raise ValueError(f"{len(streams)} streams > {MAX_STREAMS_PER_CONNECTION} per connection")
        base = self.spot_ws if market == "spot" else self.futures_ws
        return f"{base}/stream?streams={'/'.join(streams)}"

    def stream_names(self, market: str, symbol: str, channels: Sequence[str], depth_levels: int = 10) -> List[str]:
        s = symbol.lower()
        out: List[str] = []
        for ch in channels:
            if ch not in CHANNELS:
                raise ValueError(f"unknown channel {ch!r}; known: {CHANNELS}")
            if ch == "trades":
                out.append(f"{s}@trade" if market == "spot" else f"{s}@aggTrade")
            elif ch == "book":
                out.append(f"{s}@bookTicker")
            elif ch == "depth":
                out.append(f"{s}@depth{depth_levels}" if market == "spot" else f"{s}@depth{depth_levels}@500ms")
            elif ch == "mark":
                if market != "usdm":
                    raise ValueError("channel 'mark' exists only on usdm")
                out.append(f"{s}@markPrice@1s")
            elif ch == "liq":
                if market != "usdm":
                    raise ValueError("channel 'liq' exists only on usdm")
                out.append(f"{s}@forceOrder")
        return out

    def parse_ws_message(self, market: str, message: Any, recv_ts_ns: int) -> List[Any]:
        """Combined-stream envelope {"stream","data"} (or a bare payload); acks/unknown -> []."""
        if isinstance(message, (str, bytes)):
            try:
                message = json.loads(message)
            except ValueError as exc:
                raise ParseError("not valid JSON") from exc
        if not isinstance(message, dict):
            raise ParseError(f"unexpected message type {type(message).__name__}")
        if "result" in message and "id" in message:  # subscribe/unsubscribe ack
            return []
        stream = message.get("stream", "")
        data = message.get("data", message)
        if not isinstance(data, dict):
            raise ParseError("payload is not an object")
        ev = data.get("e")
        if ev == "serverShutdown" or stream == "!serverShutdown":
            return []  # connection will drop; the runner reconnects (documented behaviour)
        name = stream.split("@", 1)[1] if "@" in stream else ""
        sym_from_stream = stream.split("@", 1)[0].upper()
        if market == "spot":
            if ev == "trade":
                return [parse_spot_trade(data, recv_ts_ns)]
            if name == "bookTicker":
                return [parse_spot_book_ticker(data, recv_ts_ns)]
            if name.startswith("depth") and "lastUpdateId" in data:
                return [parse_spot_partial_depth(data, sym_from_stream, recv_ts_ns)]
            return []
        if ev == "aggTrade":
            return [parse_usdm_agg_trade(data, recv_ts_ns)]
        if ev == "bookTicker":
            return [parse_usdm_book_ticker(data, recv_ts_ns)]
        if ev == "depthUpdate":
            return [parse_usdm_partial_depth(data, recv_ts_ns)]
        if ev == "markPriceUpdate":
            return [parse_mark_price(data, recv_ts_ns)]
        if ev == "forceOrder":
            return [parse_force_order(data, recv_ts_ns)]
        return []

    # ── bulk ──
    def bulk_prefix(self, market: str, dataset: str, period: str) -> str:
        if period not in ("daily", "monthly"):
            raise ValueError("period must be daily|monthly")
        root = "data/spot" if market == "spot" else "data/futures/um"
        return f"{root}/{period}/{dataset}/"
