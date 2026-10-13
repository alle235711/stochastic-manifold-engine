"""services/intraday_bars.py with delayed IBKR data (no subscription: even
recent historical bars lag ~15 minutes). During the session a stale newest
IBKR bar falls back to Yahoo with reason "delayed"; outside the session the
IBKR history is accepted as is; with a "delayed" capability IBKR is skipped
in session without a request. Zero network. Test 5 of the IBKR data layer."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from ibkr_fakes import block_network
from services import intraday_bars as ib_mod
from services.intraday_bars import (
    FALLBACK_REASONS, FallbackBarSource, IbkrBarSource, YahooBarSource,
    expected_last_bar_end,
)
from test_intraday_bars import FakeIB, fetcher_of, raw_5m

IN_SESSION = datetime(2026, 3, 2, 15, 33, tzinfo=timezone.utc)   # 10:33 NY
NEAR_CLOSE = datetime(2026, 3, 2, 21, 20, tzinfo=timezone.utc)   # 16:20 NY
EVENING = datetime(2026, 3, 2, 22, 0, tzinfo=timezone.utc)       # 17:00 NY
SATURDAY = datetime(2026, 3, 7, 15, 33, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    block_network(monkeypatch)


def sources(ibkr_frame, now, capability="realtime", made=None):
    def factory():
        ib = FakeIB("ok", ibkr_frame)
        if made is not None:
            made.append(ib)
        return ib
    primary = IbkrBarSource(enabled=True, ib_factory=factory,
                            contract_factory=lambda t: SimpleNamespace(
                                symbol=t),
                            clock=lambda: now,
                            capability=lambda: capability)
    yahoo_frame = raw_5m(n=80)
    fallback = YahooBarSource(fetcher=fetcher_of(yahoo_frame),
                              clock=lambda: now)
    return FallbackBarSource(primary=primary, fallback=fallback,
                             clock=lambda: now), primary


def test_delayed_is_a_fallback_reason():
    assert "delayed" in FALLBACK_REASONS
    assert set(FALLBACK_REASONS) >= {"disabled", "unreachable",
                                     "no_permissions", "error"}


def test_expected_last_bar_end_window():
    ts = pd.Timestamp
    assert expected_last_bar_end("5m", IN_SESSION, ib_mod.DEFAULT_GRACE) == \
        ts("2026-03-02 15:30", tz="UTC")
    assert expected_last_bar_end("15m", IN_SESSION,
                                 ib_mod.DEFAULT_GRACE) == \
        ts("2026-03-02 15:30", tz="UTC")
    # 16:20 NY: inside close + 30 min, capped at the 16:00 close
    assert expected_last_bar_end("5m", NEAR_CLOSE, ib_mod.DEFAULT_GRACE) \
        == ts("2026-03-02 21:00", tz="UTC")
    assert expected_last_bar_end("5m", EVENING, ib_mod.DEFAULT_GRACE) is None
    assert expected_last_bar_end("5m", SATURDAY,
                                 ib_mod.DEFAULT_GRACE) is None
    early = datetime(2026, 3, 2, 14, 34, tzinfo=timezone.utc)   # 09:34 NY
    assert expected_last_bar_end("5m", early, ib_mod.DEFAULT_GRACE) is None


def test_in_session_ibkr_fifteen_minutes_behind_uses_yahoo():
    src, primary = sources(raw_5m(n=9), IN_SESSION)   # newest ends 15:15
    df = src.bars("AAPL", "5m", 5, now=IN_SESSION)
    assert set(df["source"]) == {"yahoo"}
    assert src.last["fallback_reason"] == "delayed"
    assert "15:15" in src.last["detail"] and "15:30" in src.last["detail"]
    assert df["bar_end"].max() == pd.Timestamp("2026-03-02 15:30", tz="UTC")
    # same bar: the delayed verdict is cached, no second request
    src.bars("AAPL", "5m", 5, now=IN_SESSION)
    assert primary.requests == 1


def test_in_session_fresh_ibkr_is_kept():
    src, _ = sources(raw_5m(n=14), IN_SESSION)        # newest ends 15:35
    df = src.bars("AAPL", "5m", 5, now=IN_SESSION)
    assert set(df["source"]) == {"ibkr"} and src.last["fallback_reason"] \
        is None


def test_after_the_close_window_ibkr_is_accepted():
    frame = raw_5m(n=75)                     # 14:30 .. 20:40 starts
    src, _ = sources(frame, EVENING)
    df = src.bars("AAPL", "5m", 5, now=EVENING)
    assert set(df["source"]) == {"ibkr"}
    assert src.last["fallback_reason"] is None


def test_shortly_after_the_close_a_missing_tail_is_delayed():
    src, _ = sources(raw_5m(n=75), NEAR_CLOSE)  # misses the 20:45..21:00 bars
    src.bars("AAPL", "5m", 5, now=NEAR_CLOSE)
    assert src.last["fallback_reason"] == "delayed"


def test_weekend_accepts_ibkr():
    src, _ = sources(raw_5m(n=9), SATURDAY)
    df = src.bars("AAPL", "5m", 5, now=SATURDAY)
    assert set(df["source"]) == {"ibkr"}


def test_delayed_capability_skips_ibkr_in_session_without_a_request():
    made = []
    src, primary = sources(raw_5m(n=14), IN_SESSION, capability="delayed",
                           made=made)
    df = src.bars("AAPL", "5m", 5, now=IN_SESSION)
    assert set(df["source"]) == {"yahoo"}
    assert src.last["fallback_reason"] == "delayed"
    assert made == [] and primary.requests == 0


def test_delayed_capability_still_uses_ibkr_out_of_session():
    made = []
    src, _ = sources(raw_5m(n=75), EVENING, capability="delayed", made=made)
    df = src.bars("AAPL", "5m", 5, now=EVENING)
    assert set(df["source"]) == {"ibkr"} and len(made) == 1
