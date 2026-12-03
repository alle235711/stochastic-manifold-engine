"""batch_fetch.BackoffFetcher: per-symbol 429 retry with an exponential pause, merge of the attempts, the short
intraday back-off, pacing, and the factory wiring into MultiVenueYahooSource. Fake downloads and sleeps; no
network."""

import random

import numpy as np
import pandas as pd
import pytest

from etf_scanner import bars as B
from etf_scanner import batch_fetch as BF
from etf_scanner import venues as V

IDX = pd.date_range("2026-02-02", periods=5, freq="B")
RATE = "YFRateLimitError('Too Many Requests. Rate limited. Try after a while.')"


def _frame(symbols, base=100.0):
    cols = {}
    for i, s in enumerate(symbols):
        v = base + i
        for c in ("Open", "High", "Low", "Close", "Volume", "Adj Close", "Dividends", "Stock Splits"):
            cols[(s, c)] = np.full(len(IDX), v if c != "Volume" else 1000.0)
    return pd.DataFrame(cols, index=IDX)


class FakeYahoo:
    """download(...) that rate-limits the symbols in `limited[attempt]` (the rest are served)."""

    def __init__(self, limited_per_call):
        self.limited = list(limited_per_call)
        self.calls = []
        self.errors = {}

    def download(self, symbols, **kw):
        self.calls.append((list(symbols), dict(kw)))
        lim = set(self.limited[len(self.calls) - 1]) if len(self.calls) <= len(self.limited) else set()
        self.errors = {s: RATE for s in symbols if s in lim}
        ok = [s for s in symbols if s not in lim]
        return _frame(ok) if ok else pd.DataFrame()


def _fetcher(yahoo, **kw):
    sleeps = []
    f = BF.BackoffFetcher(auto_adjust=False, download=yahoo.download, errors=lambda: yahoo.errors,
                          sleep=sleeps.append, rng=random.Random(1), **kw)
    return f, sleeps


def test_is_rate_limit_markers():
    assert BF.is_rate_limit(RATE) and BF.is_rate_limit("HTTP 429") and BF.is_rate_limit("Rate limited")
    assert not BF.is_rate_limit("possibly delisted; no timezone found")


def test_only_the_rate_limited_symbols_are_asked_again_and_the_frames_are_merged():
    y = FakeYahoo([["B", "C"], ["C"], []])
    f, sleeps = _fetcher(y, base_delay=10.0, jitter=0.0)
    raw = f(["A", "B", "C", "D"], start="2026-02-01", end="2026-02-08", interval="1d")
    assert [c[0] for c in y.calls] == [["A", "B", "C", "D"], ["B", "C"], ["C"]]
    assert sorted(raw.columns.get_level_values(0).unique()) == ["A", "B", "C", "D"]
    assert sleeps == [10.0, 20.0] and f.rate_limited == []                    # x2 each attempt
    assert y.calls[1][1]["interval"] == "1d" and y.calls[1][1]["actions"] is True


def test_a_symbol_still_limited_after_the_retries_is_missing_not_invented():
    y = FakeYahoo([["B"]] * 10)
    f, sleeps = _fetcher(y, max_retries=2, base_delay=1.0, jitter=0.0)
    raw = f(["A", "B"], interval="1d")
    assert list(raw.columns.get_level_values(0).unique()) == ["A"] and f.rate_limited == ["B"]
    assert len(y.calls) == 3 and sleeps == [1.0, 2.0]


def test_delisted_symbols_are_not_retried():
    y = FakeYahoo([[]])
    y.download = lambda symbols, **kw: (setattr(y, "errors", {"B": "possibly delisted; no timezone found"})
                                        or _frame(["A"]))
    f, sleeps = _fetcher(y)
    f.download = y.download
    f(["A", "B"], interval="1d")
    assert sleeps == [] and f.rate_limited == []


def test_intraday_requests_use_the_short_backoff():
    y = FakeYahoo([["A"]] * 10)
    f, sleeps = _fetcher(y, max_retries=5, base_delay=60.0, jitter=0.0, intraday_retries=2, intraday_base_delay=2.0)
    f(["A"], period="2d", interval="5m")
    assert len(y.calls) == 3 and sleeps == [2.0, 4.0]


def test_pacing_sleeps_before_a_chunk():
    y = FakeYahoo([[]])
    f, sleeps = _fetcher(y, pace_s=1.5)
    f(["A"], interval="1d")
    assert sleeps == [1.5]


def test_pause_is_capped():
    f = BF.BackoffFetcher(max_delay=50.0, base_delay=20.0, jitter=0.0)
    assert [f._pause(i) for i in range(4)] == [20.0, 40.0, 50.0, 50.0]


def test_extras_are_recorded_for_the_dividend_columns():
    y = FakeYahoo([[]])
    f, _ = _fetcher(y)
    f(["A", "B"], interval="1d")
    assert set(f.extras) == {"A", "B"} and "Adj Close" in f.extras["A"].columns


def test_factory_builds_a_backoff_fetcher_per_chunk_and_the_source_uses_it():
    fac = BF.backoff_factory(max_retries=1)
    a, b = fac(False), fac(True)
    assert isinstance(a, BF.BackoffFetcher) and a is not b and a.auto_adjust is False and b.auto_adjust is True
    src = BF.backoff_source({"EUNL.DE": "XETRA"}, {"EUNL.DE": "EUR"}, chunk=175)
    assert isinstance(src, B.MultiVenueYahooSource) and src.batch == 175
    assert src.venue("EUNL.DE") is V.VENUES["XETRA"]


def test_source_daily_survives_a_rate_limit_end_to_end():
    """MultiVenueYahooSource.daily through the BackoffFetcher: the limited symbol is served after the pause."""
    idx = V.sessions(V.VENUES["XETRA"], "2026-01-02", "2026-02-27")
    state = {"n": 0}

    def download(symbols, **kw):
        state["n"] += 1
        lim = {"VWCE.DE"} if state["n"] == 1 else set()
        state["errors"] = {s: RATE for s in symbols if s in lim}
        cols = {}
        for s in symbols:
            if s in lim:
                continue
            for c, v in (("Open", 10.0), ("High", 10.2), ("Low", 9.9), ("Close", 10.1), ("Volume", 500.0),
                         ("Adj Close", 10.1), ("Dividends", 0.0)):
                cols[(s, c)] = np.full(len(idx), v) + (np.arange(len(idx)) * 0.01 if c != "Volume" else 0.0)
        return pd.DataFrame(cols, index=idx)

    sleeps = []
    src = B.MultiVenueYahooSource(
        venues={"EUNL.DE": "XETRA", "VWCE.DE": "XETRA"}, currencies={"EUNL.DE": "EUR", "VWCE.DE": "EUR"},
        fetcher_factory=lambda adj: BF.BackoffFetcher(auto_adjust=bool(adj), download=download,
                                                      errors=lambda: state.get("errors", {}), sleep=sleeps.append,
                                                      base_delay=5.0, jitter=0.0),
        sleep=sleeps.append)
    r = src.daily(["EUNL.DE", "VWCE.DE"], "2026-01-02", "2026-02-28", adjusted=False)
    assert sorted(r.frames) == ["EUNL.DE", "VWCE.DE"] and r.missing == [] and 5.0 in sleeps


@pytest.mark.parametrize("raw", [None, pd.DataFrame()])
def test_per_symbol_handles_empty_downloads(raw):
    assert BF._per_symbol(raw, ["A"]) == {}
