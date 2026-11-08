"""Fixtures for the crypto C0 tests: in-memory data.binance.vision archive + payload samples."""

import io
import zipfile
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence

MIN = 60_000
HOUR = 3_600_000


def ms(y, mo, d, h=0, mi=0, s=0) -> int:
    return int(datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc).timestamp() * 1000)


def zip_csv(name: str, csv_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, csv_text)
    return buf.getvalue()


def kline_zip(rows: Sequence[Sequence], *, header: bool = False, micro: bool = False, name: str = "k.csv") -> bytes:
    """rows: (open_time_ms, o, h, l, c, volume, quote_volume, count) -> 12-column Binance kline CSV."""
    lines = []
    if header:
        lines.append(
            "open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,"
            "taker_buy_quote_volume,ignore"
        )
    f = 1000 if micro else 1
    for t, o, h, l, c, v, qv, n in rows:
        lines.append(f"{t * f},{o},{h},{l},{c},{v},{(t + MIN - 1) * f},{qv},{n},0,0,0")
    return zip_csv(name, "\n".join(lines) + "\n")


def funding_zip(rows: Sequence[Sequence], *, header: bool = True) -> bytes:
    lines = ["calc_time,funding_interval_hours,last_funding_rate"] if header else []
    lines += [f"{t},{h},{r}" for t, h, r in rows]
    return zip_csv("f.csv", "\n".join(lines) + "\n")


def linear_minutes(t0: int, n: int, base: float = 100.0, step: float = 0.01) -> List[tuple]:
    """close_i = base + i*step, open_i = close_{i-1} (open_0 = base)."""
    rows = []
    prev = base
    for i in range(n):
        c = base + i * step
        o = prev
        rows.append((t0 + i * MIN, o, max(o, c) + 0.5, min(o, c) - 0.5, c, 1.0, 100.0, 5))
        prev = c
    return rows


class FakeBulk:
    """Quacks like BulkClient (list_prefixes / list_keys / fetch) over a dict of key -> bytes."""

    def __init__(self, files: Dict[str, bytes]):
        self.files = dict(files)
        self.fetched: List[str] = []

    def list_prefixes(self, prefix: str) -> List[str]:
        out = set()
        for k in self.files:
            if k.startswith(prefix):
                rest = k[len(prefix) :]
                if "/" in rest:
                    out.add(prefix + rest.split("/", 1)[0] + "/")
        return sorted(out)

    def list_keys(self, prefix: str) -> List[str]:
        return sorted(k for k in self.files if k.startswith(prefix))

    def fetch(self, key: str, **_kw) -> Optional[bytes]:
        self.fetched.append(key)
        return self.files.get(key)


# ── websocket payload samples (shapes from the official docs; values illustrative) ─────────────
SPOT_TRADE = {
    "e": "trade",
    "E": 1672515782136,
    "s": "BNBBTC",
    "t": 12345,
    "p": "0.001",
    "q": "100",
    "T": 1672515782136,
    "m": True,
    "M": True,
}
SPOT_BOOK = {
    "u": 400900217,
    "s": "BNBUSDT",
    "b": "25.35190000",
    "B": "31.21000000",
    "a": "25.36520000",
    "A": "40.66000000",
}
SPOT_DEPTH = {"lastUpdateId": 160, "bids": [["0.0024", "10"], ["0.0023", "5"]], "asks": [["0.0026", "100"]]}
USDM_AGG = {
    "e": "aggTrade",
    "E": 123456789,
    "s": "BTCUSDT",
    "a": 5933014,
    "p": "0.001",
    "q": "100",
    "f": 100,
    "l": 105,
    "T": 123456785,
    "m": False,
}
USDM_BOOK = {
    "e": "bookTicker",
    "u": 400900217,
    "E": 1568014460893,
    "T": 1568014460891,
    "s": "BNBUSDT",
    "b": "25.35190000",
    "B": "31.21000000",
    "a": "25.36520000",
    "A": "40.66000000",
    "st": "TRADING",
    "ps": "BNBUSDT",
}
USDM_DEPTH = {
    "e": "depthUpdate",
    "E": 1571889248277,
    "T": 1571889248276,
    "s": "BTCUSDT",
    "U": 390497796,
    "u": 390497878,
    "pu": 390497794,
    "b": [["7403.89", "0.002"]],
    "a": [["7405.96", "3.340"]],
}
USDM_MARK = {
    "e": "markPriceUpdate",
    "E": 1562305380000,
    "s": "BTCUSDT",
    "p": "11794.15000000",
    "i": "11784.62659091",
    "P": "11784.25641265",
    "r": "0.00038167",
    "T": 1562306400000,
}
USDM_FORCE = {
    "e": "forceOrder",
    "E": 1568014460893,
    "o": {
        "s": "BTCUSDT",
        "S": "SELL",
        "o": "LIMIT",
        "f": "IOC",
        "q": "0.014",
        "p": "9910",
        "ap": "9910",
        "X": "FILLED",
        "l": "0.014",
        "z": "0.014",
        "T": 1568014460893,
    },
}
