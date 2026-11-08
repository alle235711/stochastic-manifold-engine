from .base import (  # noqa: F401
    BookTicker,
    BookTop,
    DepthSnapshot,
    ExchangeAdapter,
    Liquidation,
    MarkPrice,
    ParseError,
    SymbolInfo,
    Ticker24h,
    Trade,
)
from .binance import BinanceAdapter  # noqa: F401


def get_adapter(name: str) -> "ExchangeAdapter":
    if name == "binance":
        return BinanceAdapter()
    raise KeyError(
        f"no adapter for exchange {name!r} (implemented: binance; Bybit/OKX = future work behind ExchangeAdapter)"
    )
