"""services/intraday_bars.py: IBKR -> Yahoo fallback, closed-bar rule,
source tags, pacing; no network (sockets are blocked, IB and yfinance are
fakes). Test group 6 of the Intraday Sniper signals."""

import asyncio
import socket
from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from services import intraday_bars as ib_mod
from services.intraday_bars import (
    BarSourceError, FallbackBarSource, IbkrBarSource, YahooBarSource,
)

NOW = datetime(2026, 3, 2, 15, 33, tzinfo=timezone.utc)   # 10:33 New York


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_a, **_k):
        raise AssertionError("network access in a unit test")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def raw_5m(n=14, start="2026-03-02 14:30", price=100.0):
    idx = pd.date_range(start, periods=n, freq="5min", tz="UTC")
    p = [price + 0.1 * i for i in range(n)]
    return pd.DataFrame({"Open": p, "High": [x + 0.2 for x in p],
                         "Low": [x - 0.2 for x in p],
                         "Close": [x + 0.05 for x in p],
                         "Volume": [1000.0] * n}, index=idx)


def fetcher_of(frame, calls=None):
    def fetch(symbols, **kw):
        if calls is not None:
            calls.append({"symbols": list(symbols), **kw})
        return frame
    return fetch


class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, h):
        self.handlers.append(h)
        return self

    def __isub__(self, h):
        self.handlers.remove(h)
        return self

    def emit(self, *a):
        for h in list(self.handlers):
            h(*a)


class FakeIB:
    """ib_insync.IB look-alike (connect + historical data only)."""

    def __init__(self, mode="ok", frame=None):
        self.mode, self.frame = mode, frame
        self.errorEvent = FakeEvent()
        self.connected = False
        self.requests = []

    async def connectAsync(self, host, port, clientId, timeout,
                           readonly=False):
        if self.mode == "unreachable":
            raise ConnectionRefusedError("TWS not running")
        self.connected = True
        self.client_id = clientId
        self.readonly = readonly

    async def reqHistoricalDataAsync(self, contract, **kw):
        self.requests.append(kw)
        if self.mode == "raise":
            raise RuntimeError("pacing violation")
        if self.mode == "no_permissions":
            self.errorEvent.emit(7, 162, "Historical Market Data Service "
                                 "error message:No market data permissions",
                                 contract)
            return []
        f = self.frame
        return [SimpleNamespace(date=t.to_pydatetime(), open=r.Open,
                                high=r.High, low=r.Low, close=r.Close,
                                volume=r.Volume) for t, r in f.iterrows()]

    def disconnect(self):
        self.connected = False


def ibkr(mode="ok", frame=None, enabled=True, made=None,
         capability="realtime"):
    def factory():
        ib = FakeIB(mode, frame if frame is not None else raw_5m())
        if made is not None:
            made.append(ib)
        return ib
    return IbkrBarSource(enabled=enabled, ib_factory=factory,
                         contract_factory=lambda t: SimpleNamespace(symbol=t),
                         client_id=None, clock=lambda: NOW,
                         capability=lambda: capability)


def test_closed_bar_rule_schema_and_source_tag():
    y = YahooBarSource(fetcher=fetcher_of(raw_5m()), clock=lambda: NOW)
    df = y.bars("AAPL", "5m", 5, now=NOW)
    assert list(df.columns) == ib_mod.COLUMNS
    assert str(df.index.tz) == "UTC" and df.index.name == "bar_start"
    # 14 bars from 14:30; with grace 3 min at 15:33 the last closed bar
    # ends at 15:30 (bar 15:30-15:35 is in progress)
    assert df["bar_end"].max() == pd.Timestamp("2026-03-02 15:30", tz="UTC")
    assert (df["bar_end"] <= pd.Timestamp(NOW) - pd.Timedelta(minutes=3)) \
        .all()
    assert len(df) == 12 and set(df["source"]) == {"yahoo"}
    assert (df["bar_end"] - df.index == pd.Timedelta(minutes=5)).all()


def test_pre_market_bars_are_dropped():
    raw = raw_5m(20, start="2026-03-02 13:50")          # 08:50 New York
    df = YahooBarSource(fetcher=fetcher_of(raw), clock=lambda: NOW) \
        .bars("AAPL", "5m", 5, now=NOW)
    assert df.index.min() == pd.Timestamp("2026-03-02 14:30", tz="UTC")


def test_ibkr_disabled_falls_back_to_yahoo(monkeypatch):
    monkeypatch.setenv("IBKR_ENABLED", "false")
    calls = []
    src = FallbackBarSource(
        primary=IbkrBarSource(clock=lambda: NOW),
        fallback=YahooBarSource(fetcher=fetcher_of(raw_5m(), calls),
                                clock=lambda: NOW), clock=lambda: NOW)
    df = src.bars("AAPL", "5m", 60, now=NOW)
    assert set(df["source"]) == {"yahoo"} and len(df) == 12
    assert src.last["source"] == "yahoo"
    assert src.last["fallback_reason"] == "disabled"
    assert calls[0]["period"] == "60d" and calls[0]["interval"] == "5m"


@pytest.mark.parametrize("mode,reason", [("unreachable", "unreachable"),
                                         ("raise", "error"),
                                         ("no_permissions",
                                          "no_permissions")])
def test_ibkr_failure_falls_back_with_the_reason(mode, reason):
    src = FallbackBarSource(primary=ibkr(mode),
                            fallback=YahooBarSource(
                                fetcher=fetcher_of(raw_5m()),
                                clock=lambda: NOW), clock=lambda: NOW)
    df = src.bars("AAPL", "5m", 5, now=NOW)
    assert set(df["source"]) == {"yahoo"}
    assert src.last["fallback_reason"] == reason
    assert src.last["detail"]


def test_ibkr_serves_tagged_closed_bars_with_its_own_client_id(monkeypatch):
    monkeypatch.delenv("IBKR_SNIPER_CLIENT_ID", raising=False)
    made = []
    src = FallbackBarSource(primary=ibkr("ok", made=made),
                            fallback=YahooBarSource(
                                fetcher=fetcher_of(pd.DataFrame()),
                                clock=lambda: NOW), clock=lambda: NOW)
    df = src.bars("AAPL", "5m", 90, now=NOW)
    assert set(df["source"]) == {"ibkr"} and len(df) == 12
    assert src.last == {**src.last, "source": "ibkr",
                        "fallback_reason": None}
    ib = made[0]
    assert ib.client_id == 53 and not ib.connected and ib.readonly is True
    kw = ib.requests[0]
    assert kw["useRTH"] is True and kw["whatToShow"] == "TRADES"
    assert kw["formatDate"] == 2 and kw["barSizeSetting"] == "5 mins"
    assert kw["durationStr"] == "30 D"                 # capped depth


def test_ibkr_pacing_one_request_per_bar():
    made = []
    src = ibkr("ok", made=made)
    src.bars("AAPL", "5m", 5, now=NOW)
    src.bars("AAPL", "5m", 5, now=NOW + pd.Timedelta(minutes=1))
    assert src.requests == 1                      # same 5m bar: cached
    src.bars("AAPL", "5m", 5, now=NOW + pd.Timedelta(minutes=5))
    assert src.requests == 2
    bad = ibkr("unreachable")
    for k in range(3):
        with pytest.raises(BarSourceError):
            bad.bars("AAPL", "5m", 5, now=NOW + pd.Timedelta(seconds=k))
    assert bad.requests == 1                      # no retry inside the bar


def test_both_sources_down_never_raise():
    def boom(symbols, **kw):
        raise OSError("proxy 403")
    src = FallbackBarSource(primary=ibkr("unreachable"),
                            fallback=YahooBarSource(fetcher=boom,
                                                    sleep=lambda s: None,
                                                    clock=lambda: NOW),
                            clock=lambda: NOW)
    df = src.bars("AAPL", "5m", 5, now=NOW)
    assert df.empty and list(df.columns) == ib_mod.COLUMNS
    assert src.last["source"] is None
    assert src.last["fallback_reason"] == "unreachable"
    assert "proxy 403" in src.last["detail"]


def test_one_minute_depth_is_seven_days():
    calls = []
    raw = raw_5m()
    raw1 = raw.copy()
    raw1.index = pd.date_range("2026-03-02 14:30", periods=len(raw),
                               freq="1min", tz="UTC")
    y = YahooBarSource(fetcher=fetcher_of(raw1, calls), clock=lambda: NOW)
    df = y.bars("AAPL", "1m", 30, now=NOW)
    assert calls[0]["period"] == "7d" and len(df) == 14
    assert (df["bar_end"] - df.index == pd.Timedelta(minutes=1)).all()


def test_market_data_router_delegates_in_a_thread():
    from services.market_data import MarketDataRouter
    router = MarketDataRouter()
    seen = []

    class Src:
        def bars(self, ticker, interval, lookback_days):
            import threading
            seen.append((ticker, interval, lookback_days,
                         threading.current_thread().name))
            return ib_mod.empty_frame()
    router._intraday_source = Src()
    out = asyncio.run(router.intraday_bars(" aapl ", "15m", 10))
    assert out.empty
    assert seen[0][:3] == ("AAPL", "15m", 10)
    assert seen[0][3] != "MainThread"
