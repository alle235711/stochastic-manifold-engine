"""
crypto/adapters/base.py — exchange-neutral data model and adapter interface.

All adapters are PUBLIC-DATA ONLY. The interface has no order, account or
signing method on purpose (tests/test_crypto_no_orders.py enforces it by AST).

Parsing contract: one pure function per message type, taking an already
JSON-decoded payload and returning a dataclass; a malformed payload raises
`ParseError` (the recorder counts and samples those, never crashes). Extra
unknown fields are ignored (exchanges add fields without notice).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

Level = Tuple[float, float]  # (price, qty)


class ParseError(ValueError):
    # set by `parse_ws` when the offending message could be attributed (per-channel accounting in the recorder)
    stream: str = ""
    channel: Optional[str] = None


@dataclass(frozen=True)
class SymbolInfo:
    symbol: str
    base: str
    quote: str
    status: str
    tick_size: Optional[float] = None
    step_size: Optional[float] = None
    spot_trading_allowed: bool = True
    contract_type: Optional[str] = None  # usdm: PERPETUAL / CURRENT_QUARTER / ...


@dataclass(frozen=True)
class Ticker24h:
    symbol: str
    last_price: float
    base_volume: float
    quote_volume: float
    trade_count: int
    open_time_ms: int
    close_time_ms: int


@dataclass(frozen=True)
class BookTop:
    """REST bookTicker row (no exchange timestamp is published on this endpoint)."""

    symbol: str
    bid: float
    bid_qty: float
    ask: float
    ask_qty: float


# ── streaming events (every one carries exchange + receive timestamps) ──────────
@dataclass(frozen=True)
class Trade:
    exchange: str
    market: str  # "spot" | "usdm"
    symbol: str
    trade_id: Optional[int]  # spot: trade id; usdm: aggregate trade id
    price: float
    qty: float
    aggressor: str  # "buy" | "sell"  (side of the TAKER)
    exch_ts_ms: int  # trade time (T)
    event_ts_ms: Optional[int]  # event time (E)
    recv_ts_ns: int = 0
    kind: str = "trade"  # "trade" (spot raw) | "aggTrade" (usdm aggregate)


@dataclass(frozen=True)
class BookTicker:
    exchange: str
    market: str
    symbol: str
    update_id: Optional[int]
    bid: float
    bid_qty: float
    ask: float
    ask_qty: float
    exch_ts_ms: Optional[int]  # usdm: transaction time T; spot: None (not published)
    event_ts_ms: Optional[int]
    recv_ts_ns: int = 0


@dataclass(frozen=True)
class DepthSnapshot:
    exchange: str
    market: str
    symbol: str
    last_update_id: Optional[int]
    bids: List[Level]
    asks: List[Level]
    exch_ts_ms: Optional[int]  # usdm: T; spot: None
    event_ts_ms: Optional[int]
    recv_ts_ns: int = 0


@dataclass(frozen=True)
class MarkPrice:
    exchange: str
    market: str
    symbol: str
    mark_price: float
    index_price: Optional[float]
    est_settle_price: Optional[float]
    funding_rate: Optional[float]
    next_funding_ms: Optional[int]
    event_ts_ms: int
    recv_ts_ns: int = 0


@dataclass(frozen=True)
class Liquidation:
    exchange: str
    market: str
    symbol: str
    side: str  # order side: "SELL" liquidates a long, "BUY" a short
    order_type: str
    time_in_force: str
    qty: float
    price: float
    avg_price: float
    status: str
    last_filled_qty: float
    filled_qty: float
    exch_ts_ms: int  # order trade time (o.T)
    event_ts_ms: int
    recv_ts_ns: int = 0


@dataclass(frozen=True)
class WsParsed:
    """One decoded websocket message, with what is needed to account for it per channel."""

    stream: str  # stream name from the envelope ("" if none)
    channel: Optional[str]  # trades | book | depth | mark | liq (None if it cannot be attributed)
    kind: str  # data | unknown (not recognised) | ack | error | shutdown
    events: List[Any]
    detail: Any = None  # ack `result` / error object


class ExchangeAdapter(ABC):
    name: str

    # REST (public)
    @abstractmethod
    def exchange_info(self, market: str) -> List[SymbolInfo]: ...

    @abstractmethod
    def ticker_24h(self, market: str) -> List[Ticker24h]: ...

    @abstractmethod
    def book_tickers(self, market: str) -> List[BookTop]: ...

    # WebSocket (public)
    @abstractmethod
    def ws_url(self, market: str, streams: Sequence[str], route: Optional[str] = None, subscribe: str = "url") -> str:
        """`route`: venue-specific URL path (None = the default one); `subscribe`: "url" puts the streams in the URL,
        "message" connects bare and the caller sends `subscribe_messages`."""

    @abstractmethod
    def stream_names(self, market: str, symbol: str, channels: Sequence[str], depth_levels: int = 10) -> List[str]: ...

    @abstractmethod
    def parse_ws_message(self, market: str, message: Any, recv_ts_ns: int) -> List[Any]:
        """Decode one (combined-stream) message into zero or more events; ignored/ack messages -> []."""

    # Optional capabilities (defaults: one URL, subscription in the URL, no routing, no accounting).
    def stream_route(self, market: str, stream: str) -> Optional[str]:
        return None

    def subscribe_messages(self, streams: Sequence[str], first_id: int = 1) -> List[str]:
        return []

    def channel_of_stream(self, market: str, stream: str) -> Optional[str]:
        return None

    def parse_ws(self, market: str, message: Any, recv_ts_ns: int) -> "WsParsed":
        ev = self.parse_ws_message(market, message, recv_ts_ns)
        return WsParsed("", None, "data" if ev else "unknown", ev)

    # bulk history
    @abstractmethod
    def bulk_prefix(self, market: str, dataset: str, period: str) -> str: ...
