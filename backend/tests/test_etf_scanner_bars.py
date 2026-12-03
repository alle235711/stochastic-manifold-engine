"""etf_scanner.bars: multi-venue Yahoo adapter (synthetic frames, no network)."""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("exchange_calendars")

from etf_scanner import bars as B  # noqa: E402
from etf_scanner import venues as V  # noqa: E402


def _yahoo_daily(days, closes, *, volume=1000.0, tz=None, divs=None, adj=None):
    idx = pd.DatetimeIndex(pd.to_datetime(days))
    if tz:
        idx = idx.tz_localize(tz)
    c = np.asarray(closes, dtype=float)
    df = pd.DataFrame({"Open": c * 0.999, "High": c * 1.01, "Low": c * 0.99, "Close": c,
                       "Volume": volume}, index=idx)
    if divs is not None or adj is not None:
        df["Dividends"] = divs if divs is not None else 0.0
        df["Adj Close"] = adj if adj is not None else c
        df["Stock Splits"] = 0.0
    return df


class FakeDownload:
    """Stands in for yf.download; returns group_by='ticker' frames and records the call."""

    def __init__(self, frames):
        self.frames = frames
        self.calls = []

    def __call__(self, symbols, **kw):
        self.calls.append((list(symbols), kw))
        parts = {s: self.frames[s] for s in symbols if s in self.frames}
        if not parts:
            return pd.DataFrame()
        return pd.concat(parts, axis=1)


# ── daily normalisation ───────────────────────────────────────────────────
def test_non_session_rows_dropped_and_missing_sessions_kept_as_nan():
    days = ["2025-12-22", "2025-12-23", "2025-12-24", "2025-12-29", "2025-12-30"]   # 24 is a Xetra holiday
    raw = _yahoo_daily(days, [100, 101, 101, 99, 98])
    df, rep = B.normalize_daily(raw, V.VENUES["XETRA"], "EUR", adjusted=True)
    assert pd.Timestamp("2025-12-24") not in df.index
    assert rep["non_session_dropped"] == 1 and rep["non_session_examples"] == ["2025-12-24"]
    assert list(df.index.strftime("%Y-%m-%d")) == ["2025-12-22", "2025-12-23", "2025-12-29", "2025-12-30"]
    lse, rep2 = B.normalize_daily(_yahoo_daily(["2025-12-23", "2025-12-29"], [10, 11]), V.VENUES["LSE"], "GBP",
                                  adjusted=True)
    # LSE trades on 24 and 31 Dec (half days): those sessions exist and are NaN (missing, not filled)
    assert pd.Timestamp("2025-12-24") in lse.index and np.isnan(lse.loc["2025-12-24", "close"])
    assert rep2["missing_sessions"] == 1


def test_tz_aware_yahoo_index_maps_to_the_local_session_date():
    raw = _yahoo_daily(["2025-07-14", "2025-07-15"], [50, 51], tz="Europe/Rome")
    df, _ = B.normalize_daily(raw, V.VENUES["MIL"], "EUR", adjusted=True)
    assert list(df.index.strftime("%Y-%m-%d")) == ["2025-07-14", "2025-07-15"]


def test_gbx_prices_are_converted_to_gbp_and_glitches_repaired():
    days = pd.bdate_range("2025-03-03", periods=6)
    closes = [750.0, 752.0, 7.53, 754.0, 75500.0, 756.0]     # one pound-glitch, one 100x the other way
    df, rep = B.normalize_daily(_yahoo_daily(days, closes), V.VENUES["LSE"], "GBX", adjusted=True)
    assert rep["currency"] == "GBP"
    np.testing.assert_allclose(df["close"].to_numpy(), [7.50, 7.52, 7.53, 7.54, 7.55, 7.56])
    assert rep["glitch_repairs"] >= 2
    usd, _ = B.normalize_daily(_yahoo_daily(days[:2], [80.0, 81.0]), V.VENUES["LSE"], "USD", adjusted=True)
    np.testing.assert_allclose(usd["close"].to_numpy(), [80.0, 81.0])


def test_stale_rows_become_missing():
    days = pd.bdate_range("2025-03-03", periods=4)
    raw = _yahoo_daily(days, [20.0, 20.5, 20.5, 21.0])
    raw.iloc[2, raw.columns.get_loc("Volume")] = 0
    raw.iloc[2, [0, 1, 2]] = 20.5                              # O = H = L = C = previous close
    df, rep = B.normalize_daily(raw, V.VENUES["MIL"], "EUR", adjusted=True)
    assert rep["stale"] == 1 and bool(df["stale"].iloc[2]) and np.isnan(df["close"].iloc[2])
    assert df["close"].notna().sum() == 3


def test_raw_mode_keeps_dividends_and_adj_close():
    days = pd.bdate_range("2025-03-03", periods=4)
    raw = _yahoo_daily(days, [100.0, 100.0, 98.0, 98.5], divs=[0, 0, 2.0, 0], adj=[98, 98, 98, 98.5])
    df, rep = B.normalize_daily(raw[["Open", "High", "Low", "Close", "Volume"]], V.VENUES["XETRA"], "EUR",
                                extras=raw[["Adj Close", "Dividends"]], adjusted=False)
    assert list(df["dividend"]) == [0, 0, 2.0, 0]
    assert df["adj_close"].iloc[0] == 98
    assert rep["dividend_unit_fixes"] == 0


def test_dividend_units_on_a_pence_listing():
    days = pd.bdate_range("2025-03-03", periods=3)
    # price in pence (750p), dividend reported in pounds (0.15 GBP = 15p): fixed to pence, then scaled
    raw = _yahoo_daily(days, [750.0, 750.0, 735.0], divs=[0, 0, 0.15], adj=[735, 735, 735])
    df, rep = B.normalize_daily(raw[["Open", "High", "Low", "Close", "Volume"]], V.VENUES["LSE"], "GBX",
                                extras=raw[["Adj Close", "Dividends"]], adjusted=False)
    assert rep["dividend_unit_fixes"] == 1
    assert df["dividend"].iloc[2] == pytest.approx(0.15)       # GBP, like the converted prices
    assert df["close"].iloc[2] == pytest.approx(7.35)
    # an EUR listing reporting a dividend 100x too large (cents) is fixed the other way
    raw2 = _yahoo_daily(days, [10.0, 10.0, 9.9], divs=[0, 0, 10.0], adj=[9.9, 9.9, 9.9])
    df2, rep2 = B.normalize_daily(raw2[["Open", "High", "Low", "Close", "Volume"]], V.VENUES["XETRA"], "EUR",
                                  extras=raw2[["Adj Close", "Dividends"]], adjusted=False)
    assert rep2["dividend_unit_fixes"] == 1 and df2["dividend"].iloc[2] == pytest.approx(0.10)


def test_cutoff_drops_rows_and_the_source_clips_the_request():
    days = pd.bdate_range("2026-07-28", periods=5)               # 28, 29, 30, 31 Jul, 3 Aug
    df, rep = B.normalize_daily(_yahoo_daily(days, [1, 2, 3, 4, 5]), V.VENUES["XETRA"], "EUR", adjusted=True,
                                cutoff=date(2026, 8, 1))
    assert df.index.max() == pd.Timestamp("2026-07-31") and rep["after_cutoff_dropped"] == 1
    dl = FakeDownload({"SXR8.DE": _yahoo_daily(days[:4], [1, 2, 3, 4])})
    seen = []
    src = B.MultiVenueYahooSource(fetcher_factory=lambda adj: B.RecordingFetcher(adj, download=dl),
                                  sleep=lambda s: None, cutoff=date(2026, 8, 1),
                                  window_guard=lambda s, e: seen.append((s, e)))
    src.daily(["SXR8.DE"], "2026-07-01", "2026-12-01", adjusted=False)
    assert dl.calls[0][1]["end"] == "2026-08-01"                  # exclusive end clipped at the cutoff
    assert seen == [(date(2026, 7, 1), date(2026, 7, 31))]
    with pytest.raises(B.CutoffError):
        src.daily(["SXR8.DE"], "2026-08-01", "2026-12-01", adjusted=False)


# ── the source ────────────────────────────────────────────────────────────
def test_source_requests_suffixed_symbols_unchanged_and_records_extras():
    days = pd.bdate_range("2025-03-03", periods=5)
    frames = {"SWDA.MI": _yahoo_daily(days, [90, 91, 92, 93, 94], divs=0.0, adj=[90, 91, 92, 93, 94]),
              "ISF.L": _yahoo_daily(days, [800, 801, 802, 803, 804], divs=0.0, adj=[800, 801, 802, 803, 804]),
              "IWM": _yahoo_daily(days, [200, 201, 202, 203, 204], divs=0.0, adj=[200, 201, 202, 203, 204])}
    dl = FakeDownload(frames)
    src = B.MultiVenueYahooSource(currencies={"ISF.L": "GBX"},
                                  fetcher_factory=lambda adj: B.RecordingFetcher(adj, download=dl),
                                  sleep=lambda s: None)
    res = src.daily(["SWDA.MI", "ISF.L", "IWM"], "2025-03-01", "2025-03-10", adjusted=False)
    syms, kw = dl.calls[0]
    assert syms == ["SWDA.MI", "ISF.L", "IWM"]                      # never SWDA-MI
    assert kw["auto_adjust"] is False and kw["actions"] is True and kw["interval"] == "1d"
    assert set(res.frames) == {"SWDA.MI", "ISF.L", "IWM"} and not res.missing
    assert res.frames["ISF.L"]["close"].iloc[0] == pytest.approx(8.00)
    assert "dividend" in res.frames["SWDA.MI"].columns
    assert res.reports["SWDA.MI"]["venue"] == "MIL"


def test_adjusted_mode_uses_auto_adjust_and_missing_symbols_are_reported():
    days = pd.bdate_range("2025-03-03", periods=3)
    dl = FakeDownload({"SXR8.DE": _yahoo_daily(days, [1.0, 1.1, 1.2])})
    src = B.MultiVenueYahooSource(fetcher_factory=lambda adj: B.RecordingFetcher(adj, download=dl),
                                  sleep=lambda s: None)
    res = src.daily(["SXR8.DE", "NOPE.MI"], "2025-03-01", "2025-03-10", adjusted=True)
    assert dl.calls[0][1]["auto_adjust"] is True
    assert res.missing == ["NOPE.MI"] and "dividend" not in res.frames["SXR8.DE"].columns
    assert len(dl.calls) == 3                                     # NOPE.MI retried by fetch_with_retry


def test_lse_listing_needs_its_currency():
    src = B.MultiVenueYahooSource(fetcher_factory=lambda adj: pytest.fail("no request expected"),
                                  sleep=lambda s: None)
    with pytest.raises(B.UnitUnknownError):
        src.daily(["ISF.L"], "2025-03-01", "2025-03-10", adjusted=True)


# ── intraday ──────────────────────────────────────────────────────────────
def _intraday(start_local, n, step_min, tz, base=100.0):
    idx = pd.date_range(pd.Timestamp(start_local, tz=tz), periods=n, freq=f"{step_min}min")
    c = base + np.arange(n) * 0.1
    return pd.DataFrame({"Open": c, "High": c + 0.05, "Low": c - 0.05, "Close": c, "Volume": 10.0}, index=idx)


def test_intraday_grid_of_a_european_venue_with_minutes_to_close():
    raw = _intraday("2025-07-15 08:45", 40, 15, "Europe/Berlin")   # 08:45 .. 18:30 local
    now = pd.Timestamp("2025-07-15 23:00", tz="UTC")
    out = B.normalize_intraday(raw, V.VENUES["XETRA"], "EUR", "15m", now, timedelta(minutes=3), "test", now)
    starts = out.index.tz_convert("Europe/Berlin")
    assert starts[0].strftime("%H:%M") == "09:00" and starts[-1].strftime("%H:%M") == "17:15"
    assert len(out) == 34                                          # 09:00..17:15 on a 15m grid
    assert out["minutes_to_close"].iloc[0] == 495.0 and out["minutes_to_close"].iloc[-1] == 0.0
    assert set(out["session"].astype(str)) == {"2025-07-15"}
    assert list(out.columns[:8]) == ["open", "high", "low", "close", "volume", "bar_end", "source", "fetched_utc"]


def test_intraday_half_day_caps_bar_end_and_closed_bar_rule():
    raw = _intraday("2025-12-24 08:00", 24, 15, "Europe/London")   # LSE half day, close 12:30
    now = pd.Timestamp("2025-12-24 12:10", tz="Europe/London")
    out = B.normalize_intraday(raw, V.VENUES["LSE"], "GBX", "15m", now, timedelta(minutes=3), "test", now)
    ends = out["bar_end"].dt.tz_convert("Europe/London").dt.strftime("%H:%M").tolist()
    assert ends[-1] == "12:00"                                    # the 12:00-12:15 bar is not closed yet
    later = pd.Timestamp("2025-12-24 13:00", tz="Europe/London")
    full = B.normalize_intraday(raw, V.VENUES["LSE"], "GBX", "15m", later, timedelta(minutes=3), "t", later)
    assert full["bar_end"].dt.tz_convert("Europe/London").dt.strftime("%H:%M").iloc[-1] == "12:30"
    assert full["minutes_to_close"].iloc[-1] == 0.0
    assert full["close"].iloc[0] == pytest.approx(1.0)              # 100 pence -> 1.00 GBP


def test_intraday_drops_holidays_and_is_refused_with_a_cutoff():
    raw = _intraday("2025-12-24 09:00", 8, 15, "Europe/Rome")       # Borsa Italiana closed
    now = pd.Timestamp("2025-12-24 20:00", tz="UTC")
    assert B.normalize_intraday(raw, V.VENUES["MIL"], "EUR", "15m", now, timedelta(minutes=3), "t", now).empty
    src = B.MultiVenueYahooSource(cutoff=date(2026, 8, 1), sleep=lambda s: None)
    with pytest.raises(B.CutoffError):
        src.bars("SXR8.DE", "5m", 5)


def test_source_bars_with_fake_download():
    raw = _intraday("2025-07-15 09:00", 12, 5, "Europe/Rome")
    dl = FakeDownload({"CSSPX.MI": raw})
    now = pd.Timestamp("2025-07-15 10:30", tz="Europe/Rome")
    src = B.MultiVenueYahooSource(fetcher_factory=lambda adj: B.RecordingFetcher(adj, download=dl),
                                  sleep=lambda s: None, clock=lambda: now)
    out = src.bars("CSSPX.MI", "5m", 2)
    assert dl.calls[0][0] == ["CSSPX.MI"] and dl.calls[0][1]["interval"] == "5m"
    assert dl.calls[0][1]["auto_adjust"] is False                  # raw, executable levels
    assert len(out) == 12 and (out["source"] == "yahoo_multivenue").all()
    assert src.minutes_to_close("CSSPX.MI") == 420.0
