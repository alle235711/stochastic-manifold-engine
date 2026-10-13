"""Zero-network stand-ins for ib_insync.IB used by the IBKR data-layer tests
(probe, archive, router). Nothing here opens a socket."""

from __future__ import annotations

import socket
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional


def block_network(monkeypatch) -> None:
    def refuse(*_a, **_k):
        raise AssertionError("network access in a unit test")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class FakeEvent:
    def __init__(self):
        self.handlers: List[Callable] = []

    def __iadd__(self, h):
        self.handlers.append(h)
        return self

    def __isub__(self, h):
        self.handlers.remove(h)
        return self

    def emit(self, *a):
        for h in list(self.handlers):
            h(*a)


def bar(ts, price=100.0, volume=1000.0, average=None, count=10):
    return SimpleNamespace(date=ts, open=price, high=price + 0.5,
                           low=price - 0.5, close=price + 0.1,
                           volume=volume,
                           average=price if average is None else average,
                           barCount=count)


class FakeIB:
    """Synchronous ib_insync.IB look-alike: connect, quotes, historical
    data, head timestamp. `history` is a callable (kw) -> list of bars or a
    dict-free list; `errors_for` lets a test emit IBKR errors per call."""

    def __init__(self, *, accounts=("U12348370",), server_version=176,
                 rt_error: Optional[int] = None, rt_price=None,
                 delayed_price=101.0,
                 history: Optional[Callable[[Dict[str, Any]], List]] = None,
                 head=None, errors_for: Optional[Callable] = None,
                 on_request: Optional[Callable] = None):
        self.errorEvent = FakeEvent()
        self.accounts = list(accounts)
        self.client = SimpleNamespace(serverVersion=lambda: server_version)
        self.rt_error, self.rt_price = rt_error, rt_price
        self.delayed_price = delayed_price
        self.history = history or (lambda kw: [])
        self.head = head
        self.errors_for = errors_for
        self.on_request = on_request
        self.md_type = None
        self.md_types: List[int] = []
        self.hist_requests: List[Dict[str, Any]] = []
        self.head_requests: List[Dict[str, Any]] = []
        self.connected = False
        self.connect_kw: Dict[str, Any] = {}

    # connection
    def connect(self, host, port, clientId, timeout=4, readonly=False):
        self.connected = True
        self.connect_kw = dict(host=host, port=port, clientId=clientId,
                               timeout=timeout, readonly=readonly)

    async def connectAsync(self, host, port, clientId, timeout=4,
                           readonly=False):
        self.connect(host, port, clientId, timeout, readonly)

    def isConnected(self):
        return self.connected

    def disconnect(self):
        self.connected = False

    def managedAccounts(self):
        return list(self.accounts)

    def qualifyContracts(self, *contracts):
        return list(contracts)

    async def qualifyContractsAsync(self, *contracts):
        return list(contracts)

    # quotes
    def reqMarketDataType(self, t):
        self.md_type = t
        self.md_types.append(t)

    def reqMktData(self, contract, generic="", snapshot=False,
                   regulatory=False):
        t = SimpleNamespace(last=float("nan"), bid=float("nan"),
                            ask=float("nan"), close=float("nan"))
        if self.md_type in (1, 2):
            if self.rt_error is not None:
                self.errorEvent.emit(1, self.rt_error, "Requested market "
                                     "data requires additional "
                                     "subscription for API", contract)
            elif self.rt_price is not None:
                t.last = self.rt_price
        else:
            self.errorEvent.emit(1, 10167, "Displaying delayed market data",
                                 contract)
            if self.delayed_price is not None:
                t.last = self.delayed_price
        return t

    def cancelMktData(self, contract):
        pass

    def sleep(self, _s=0):
        pass

    # historical data
    def reqHistoricalData(self, contract, endDateTime="", durationStr="",
                          barSizeSetting="", whatToShow="", useRTH=True,
                          formatDate=1, **_kw):
        kw = dict(contract=contract, endDateTime=endDateTime,
                  durationStr=durationStr, barSizeSetting=barSizeSetting,
                  whatToShow=whatToShow, useRTH=useRTH,
                  formatDate=formatDate)
        self.hist_requests.append(kw)
        if self.on_request is not None:
            self.on_request(kw)
        if self.errors_for is not None:
            for code, msg in self.errors_for(kw) or []:
                self.errorEvent.emit(9, code, msg, contract)
        return self.history(kw)

    def reqHeadTimeStamp(self, contract, whatToShow, useRTH, formatDate=1):
        self.head_requests.append(dict(contract=contract,
                                       whatToShow=whatToShow, useRTH=useRTH,
                                       formatDate=formatDate))
        return self.head


def utc(*a) -> datetime:
    return datetime(*a, tzinfo=timezone.utc)


def minute_bars(end: datetime, n: int, minutes: int = 1, price=100.0):
    """n bars of `minutes` length, the last one starting at end - minutes."""
    start = end - timedelta(minutes=minutes * n)
    return [bar(start + timedelta(minutes=minutes * i), price + 0.01 * i)
            for i in range(n)]
