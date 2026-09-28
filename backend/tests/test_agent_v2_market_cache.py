"""
Elfo DSS v2, Phase 1.3 — market cache: batched incremental fetch with retry
and backoff, data_missing flag, re-adjustment detection, closed-bar rule
(daily and 60m, the bar in progress is excluded), anti look-ahead of the
providers. yfinance is replaced by a fake fetcher (offline).
"""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from agent.data.market_cache import (
    CacheProvider, HistoricalCacheProvider, MarketCache, closed_h60,
    fetch_with_retry, frozen_copy, h60_bar_end, read_daily, refresh_daily,
    refresh_h60,
)
from agent.nyse import NY

GRACE = timedelta(minutes=3)


def _daily(dates, base=100.0, scale=1.0):
    n = len(dates)
    c = (base + np.arange(n, dtype=float)) * scale
    return pd.DataFrame({"Open": c, "High": c + 1, "Low": c - 1, "Close": c,
                         "Volume": np.full(n, 1e6)},
                        index=pd.DatetimeIndex(dates))


class FakeYahoo:
    """yf.download stand-in: group_by='ticker' MultiIndex frames."""

    def __init__(self, frames, fail_first=0, never=()):
        self.frames = frames          # {yahoo symbol: frame}
        self.calls = []
        self.fail_first = fail_first
        self.never = set(never)

    def __call__(self, symbols, **kw):
        self.calls.append((list(symbols), kw))
        if self.fail_first > 0:
            self.fail_first -= 1
            raise ConnectionError("transient")
        parts = {}
        for s in symbols:
            if s in self.never or s not in self.frames:
                continue
            f = self.frames[s]
            if "start" in kw:
                f = f.loc[f.index >= pd.Timestamp(kw["start"])]
            if "end" in kw:
                f = f.loc[f.index < pd.Timestamp(kw["end"])]
            parts[s] = f
        if not parts:
            return pd.DataFrame()
        return pd.concat(parts, axis=1)


def _now(day, hh=17, mm=30):
    d = pd.Timestamp(day)
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY).astimezone(
        timezone.utc)


def test_batches_of_50_and_data_missing_flag(tmp_path):
    days = pd.bdate_range("2026-09-01", "2026-09-25")
    syms = [f"S{i:03d}" for i in range(120)]
    fake = FakeYahoo({s: _daily(days) for s in syms}, never={"S007"})
    cache = MarketCache(tmp_path / "mc.db")
    rep = refresh_daily(cache, syms, now=_now("2026-09-25"), fetcher=fake,
                        sleep=lambda s: None)
    first_pass = [c for c in fake.calls if c[1]["start"] == "2019-01-02"]
    # 50 + two retries of the one missing symbol only, then 50 and 20
    assert [len(c[0]) for c in first_pass] == [50, 1, 1, 50, 20]
    assert first_pass[1][0] == ["S007"]
    assert rep["missing"] == ["S007"]
    st = {s["ticker"]: s for s in cache.status()}
    assert st["S007"]["data_missing"] == 1 and st["S008"]["data_missing"] == 0
    assert len(cache.daily("S008")) == len(days)
    assert cache.daily("S007").empty


def test_retry_with_exponential_backoff():
    days = pd.bdate_range("2026-09-01", periods=5)
    fake = FakeYahoo({"AAA": _daily(days)}, fail_first=2)
    waits = []
    got, lost = fetch_with_retry(fake, ["AAA"], sleep=waits.append,
                                 start="2026-09-01")
    assert "AAA" in got and not lost and waits == [1.0, 2.0]
    fake = FakeYahoo({}, fail_first=5)
    waits = []
    got, lost = fetch_with_retry(fake, ["AAA"], sleep=waits.append)
    assert lost == ["AAA"] and waits == [1.0, 2.0] and len(fake.calls) == 3


def test_incremental_refresh_and_readjustment(tmp_path):
    days = pd.bdate_range("2026-08-03", "2026-09-25")
    frames = {"AAA": _daily(days), "BBB": _daily(days)}
    cache = MarketCache(tmp_path / "mc.db")
    refresh_daily(cache, ["AAA", "BBB"], now=_now("2026-09-18"),
                  fetcher=FakeYahoo(frames), sleep=lambda s: None)
    assert cache.last_daily("AAA") == "2026-09-18"
    # AAA pays a dividend: Yahoo re-adjusts the whole history
    frames2 = {"AAA": _daily(days, scale=0.98), "BBB": _daily(days)}
    fake = FakeYahoo(frames2)
    rep = refresh_daily(cache, ["AAA", "BBB"], now=_now("2026-09-25"),
                        fetcher=fake, sleep=lambda s: None)
    assert rep["drifted"] == ["AAA"]
    inc = [c for c in fake.calls if c[1]["start"] != "2019-01-02"]
    assert inc and inc[0][1]["start"] == "2026-09-08"     # 10-day overlap
    a = cache.daily("AAA")
    assert len(a) == len(days)
    assert np.allclose(a["Close"].to_numpy(),
                       frames2["AAA"]["Close"].to_numpy())
    assert cache.last_daily("BBB") == "2026-09-25"


def test_daily_bar_of_today_waits_for_the_close(tmp_path):
    days = pd.bdate_range("2026-09-21", "2026-09-25")
    cache = MarketCache(tmp_path / "mc.db")
    refresh_daily(cache, ["AAA"], now=_now("2026-09-25", 15, 0),
                  fetcher=FakeYahoo({"AAA": _daily(days)}),
                  sleep=lambda s: None)
    assert cache.last_daily("AAA") == "2026-09-24"
    refresh_daily(cache, ["AAA"], now=_now("2026-09-25", 16, 4),
                  fetcher=FakeYahoo({"AAA": _daily(days)}),
                  sleep=lambda s: None)
    assert cache.last_daily("AAA") == "2026-09-25"


def _h60(day, n=7):
    start = pd.Timestamp(f"{day} 09:30", tz=NY).tz_convert("UTC")
    idx = pd.DatetimeIndex([start + pd.Timedelta(hours=k) for k in range(n)])
    c = 100.0 + np.arange(n)
    return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c,
                         "Volume": np.ones(n)}, index=idx)


def test_bar_in_progress_is_excluded_and_bar_end_rules(tmp_path):
    cache = MarketCache(tmp_path / "mc.db")
    fake = FakeYahoo({"AAA": _h60("2026-09-25")})
    # 12:35 New York: the 11:30 bar ended at 12:30 (closed + grace), the
    # 12:30 bar is in progress
    rep = refresh_h60(cache, ["AAA"], now=_now("2026-09-25", 12, 35),
                      fetcher=fake, sleep=lambda s: None)
    got = cache.h60("AAA")
    ends = [e.tz_convert(NY).strftime("%H:%M") for e in got["bar_end"]]
    assert ends == ["10:30", "11:30", "12:30"]
    assert rep["delay_s"] == pytest.approx(300.0)
    # 12:32: the 12:30 end is inside the grace period
    df = _h60("2026-09-25")
    df.index = pd.DatetimeIndex(df.index)
    kept = closed_h60(df, _now("2026-09-25", 12, 32), GRACE)
    assert len(kept) == 2
    # last bar of a regular day ends at 16:00; half days close at 13:00
    s = pd.Timestamp("2026-09-25 15:30", tz=NY)
    assert h60_bar_end(s).tz_convert(NY).strftime("%H:%M") == "16:00"
    s = pd.Timestamp("2026-11-27 12:30", tz=NY)
    assert h60_bar_end(s).tz_convert(NY).strftime("%H:%M") == "13:00"


def test_providers_never_serve_future_bars(tmp_path):
    days = pd.bdate_range("2026-09-01", "2026-09-25")
    cache = MarketCache(tmp_path / "mc.db")
    cache.put_daily("AAA", _daily(days))
    cache.put_daily("EURUSD=X", _daily(days, base=1.1))
    df = _h60("2026-09-24")
    df["bar_end"] = [h60_bar_end(x) for x in df.index]
    cache.put_h60("AAA", df)
    live = CacheProvider(cache, ["AAA"])
    bars = live.bars(["AAA"], "2026-09-10")
    assert bars["AAA"].index.max() == pd.Timestamp("2026-09-10")
    intra = live.intraday(["AAA"], _now("2026-09-24", 11, 0))
    assert len(intra["AAA"]) == 1                     # only 09:30-10:30
    hist = HistoricalCacheProvider(cache, ["AAA"], horizon="2026-09-20")
    assert hist.bars(["AAA"], "2026-09-18")["AAA"].index.max() == \
        pd.Timestamp("2026-09-18")
    with pytest.raises(AssertionError, match="horizon"):
        hist.bars(["AAA"], "2026-09-21")
    with pytest.raises(AssertionError, match="horizon"):
        hist.intraday(["AAA"], _now("2026-09-24", 11, 0))
    # the worker read path is cut at as_of as well
    w = read_daily(cache.path, "AAA", "2026-09-15")
    assert w.index.max() == pd.Timestamp("2026-09-15")


def test_frozen_copy_is_content_addressed(tmp_path):
    days = pd.bdate_range("2026-09-01", "2026-09-25")
    cache = MarketCache(tmp_path / "mc.db")
    cache.put_daily("AAA", _daily(days))
    sha, path = frozen_copy(cache, tmp_path / "frozen")
    assert path.name == f"{sha}.db"
    copy = MarketCache(path, readonly=True)
    assert copy.content_hash() == cache.content_hash()
    assert frozen_copy(cache, tmp_path / "frozen") == (sha, path)
