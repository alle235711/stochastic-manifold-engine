"""Pre-close window and trigger of etf_scanner.preclose_scanner: venues, time zones, DST, half days,
the trigger conditions and the scanner on a fake source. No network."""

import numpy as np
import pandas as pd
import pytest

from etf_scanner import bars as B
from etf_scanner import hitting as HT
from etf_scanner import preclose_scanner as P
from etf_scanner import venues as V

UTC = "UTC"


def _ts(s):
    return pd.Timestamp(s, tz=UTC)


# ── the window ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("now,inside,mtc", [
    ("2026-03-02 16:00", False, 30.0),       # XETRA closes 17:30 CET = 16:30 UTC: T-30
    ("2026-03-02 16:05", True, 25.0),        # T-25 (inclusive)
    ("2026-03-02 16:10", True, 20.0),
    ("2026-03-02 16:25", True, 5.0),         # T-5 (inclusive)
    ("2026-03-02 16:26", False, 4.0),
    ("2026-03-02 16:31", False, None),       # closed
])
def test_xetra_window_winter(now, inside, mtc):
    w = P.preclose_window(V.VENUES["XETRA"], _ts(now))
    assert (w is not None) == inside
    got = V.minutes_to_close(V.VENUES["XETRA"], _ts(now))
    assert (got is None and mtc is None) or got == pytest.approx(mtc)


def test_dst_moves_the_window_in_utc():
    x = V.VENUES["XETRA"]
    assert P.preclose_window(x, _ts("2026-03-30 15:10")) is not None      # CEST: close 15:30 UTC
    assert P.preclose_window(x, _ts("2026-03-30 16:10")) is None
    ny = V.VENUES["NYSE"]
    # 2026-03-10: New York already on EDT (close 20:00 UTC) while Europe is still on CET
    assert P.preclose_window(ny, _ts("2026-03-10 19:40")) is not None
    assert P.preclose_window(ny, _ts("2026-03-10 20:40")) is None
    assert P.preclose_window(ny, _ts("2026-01-12 20:40"))["minutes_to_close"] == pytest.approx(20.0)


def test_half_days_from_the_calendar():
    w = P.preclose_window(V.VENUES["LSE"], _ts("2026-12-24 12:10"))         # LSE closes 12:30
    assert w is not None and w["early_close"] and w["minutes_to_close"] == pytest.approx(20.0)
    w = P.preclose_window(V.VENUES["EPA"], _ts("2026-12-24 12:45"))         # Euronext 14:05 CET = 13:05 UTC
    assert w is not None and w["early_close"]
    assert P.preclose_window(V.VENUES["XETRA"], _ts("2026-12-24 12:10")) is None    # XETRA closed
    assert P.preclose_window(V.VENUES["MIL"], _ts("2026-12-31 12:10")) is None      # Borsa Italiana closed
    w = P.preclose_window(V.VENUES["NYSE"], _ts("2026-11-27 17:40"))        # day after Thanksgiving, 13:00 ET
    assert w is not None and w["early_close"]
    assert P.preclose_window(V.VENUES["NYSE"], _ts("2026-11-27 20:40")) is None


def test_venues_in_window_multi_venue():
    codes = {w["venue"] for w in P.venues_in_window(_ts("2026-03-02 16:10"))}
    assert codes == {"XETRA", "MIL", "LSE", "EPA", "EAM"}
    assert {w["venue"] for w in P.venues_in_window(_ts("2026-03-02 20:40"))} == {"NYSE", "NASDAQ"}
    assert P.venues_in_window(_ts("2026-03-07 16:10")) == []                # Saturday
    assert {w["venue"] for w in P.venues_in_window(_ts("2026-12-24 12:10"))} == {"LSE"}


def test_next_window_start():
    assert P.next_window_start(_ts("2026-03-02 12:00")) == _ts("2026-03-02 16:05")
    assert P.next_window_start(_ts("2026-03-02 16:10")) == _ts("2026-03-02 16:10")     # already inside
    assert P.next_window_start(_ts("2026-03-02 16:27")) == _ts("2026-03-02 20:35")     # next: New York
    assert P.next_window_start(_ts("2026-12-24 11:00")) == _ts("2026-12-24 12:05")     # LSE half day


def test_config_is_validated():
    with pytest.raises(ValueError):
        P.PreCloseConfig(window_start_min=5, window_end_min=25)
    with pytest.raises(ValueError):
        P.PreCloseConfig(interval="1m")


# ── evaluation ────────────────────────────────────────────────────────────
NOW = _ts("2026-03-02 16:10")
LISTING = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "currency": "EUR", "sector": "broad",
           "name": "World"}


def _daily(last_session="2026-02-27", last=(100.0, 100.4, 100.2), seed=0):
    sess = V.sessions(V.VENUES["XETRA"], "2024-11-01", last_session)
    n = len(sess)
    rng = np.random.default_rng(seed)
    c = 100.0 * np.exp(0.10 * (np.arange(n) - n + 1) / 252 + rng.normal(0, 0.002, n))
    c[-3:] = last
    raw = pd.DataFrame({"open": c, "high": c * 1.004, "low": c * 0.996, "close": c, "volume": 1e4,
                        "dividend": 0.0, "adj_close": c, "stale": False, "open_ok": True}, index=sess)
    adj = raw[["open", "high", "low", "close", "volume", "stale", "open_ok"]].copy()
    return raw, adj


def _intraday(prices, session="2026-03-02", first="08:00", last_end=None, step=5):
    starts = pd.date_range(f"{session} {first}", periods=len(prices), freq=f"{step}min", tz=UTC)
    p = np.asarray(prices, dtype=float)
    o = np.r_[p[0], p[:-1]]
    df = pd.DataFrame({"open": o, "high": np.maximum(o, p) * 1.0005, "low": np.minimum(o, p) * 0.9995,
                       "close": p, "volume": 100.0}, index=pd.DatetimeIndex(starts, name="bar_start"))
    df["bar_end"] = df.index + pd.Timedelta(minutes=step)
    if last_end is not None:
        df = df.loc[df["bar_end"] <= _ts(last_end)]
    df["source"] = "test"
    df["fetched_utc"] = NOW
    df["session"] = pd.Timestamp(session)
    df["minutes_to_close"] = 0.0
    return df


def _falling_day(start=100.0, end=95.5, n=97):
    return np.linspace(start, end, n)            # 08:00 .. 16:00 starts, last bar ends 16:05


def test_signal_fires_with_drop_trend_and_near_low():
    raw, adj = _daily()
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW)
    assert ev.triggered, ev.reasons
    assert ev.drawdown == pytest.approx(1 - 95.5 / 100.4) and ev.peak_price == pytest.approx(100.4)
    assert ev.entry_price == 95.5 and ev.take_profit_price == pytest.approx(100.4 * 0.995)
    assert ev.stop_loss_price == pytest.approx(95.5 * 0.97) and ev.stop_mode == "close"     # defaults: 3 %, close
    assert ev.expected_gain_pct == pytest.approx(100 * (100.4 * 0.995 / 95.5 - 1)) and ev.trend_regular is True
    assert ev.range_pos <= 0.25 and ev.minutes_to_close == pytest.approx(20.0)
    assert ev.price_age_min == pytest.approx(5.0)
    n = ev.notification()
    assert n["isin"] == "IE00B4L5Y983" and n["drawdown_pct"] == pytest.approx(4.88, abs=0.01)
    assert n["take_profit_price"] == pytest.approx(99.898) and n["stop_loss_price"] == pytest.approx(95.5 * 0.97)
    assert n["peak_price"] == pytest.approx(100.4) and n["expected_gain_pct"] == pytest.approx(4.605, abs=1e-3)
    assert (n["tp_gap_pct"], n["sl_pct"], n["minutes_to_close"]) == (0.5, 3.0, 20.0)
    assert n["stop_pct"] == 3.0 and n["stop_mode"] == "close"               # stop_pct mirrors the legacy sl_pct


def test_levels_of_the_brief_example_and_config_checks():
    lv = HT.barrier_levels(100.0, 96.0)
    assert lv["tp"] == pytest.approx(99.5) and lv["sl"] == pytest.approx(95.04)
    assert 100 * lv["expected_gain"] == pytest.approx(3.6458, abs=1e-4)
    ev = P.evaluate(LISTING, *_daily(), _intraday(_falling_day()), NOW,
                    P.PreCloseConfig(tp_gap=0.01, sl_pct=0.02, stop_mode="close"))
    assert ev.triggered and ev.take_profit_price == pytest.approx(100.4 * 0.99)
    assert ev.stop_loss_price == pytest.approx(95.5 * 0.98) and ev.stop_mode == "close"
    for bad in ({"tp_gap": 0.04}, {"sl_pct": 0.0}, {"stop_mode": "trailing"}):
        with pytest.raises(ValueError):
            P.PreCloseConfig(**bad)


def test_rebound_off_the_low_is_not_a_signal():
    raw, adj = _daily()
    path = np.r_[np.linspace(100, 94.0, 80), np.linspace(94.0, 95.9, 17)]   # low 94, back to 95.9
    ev = P.evaluate(LISTING, raw, adj, _intraday(path), NOW)
    assert ev.drawdown >= 0.04 and "not_near_session_low" in ev.reasons


def test_small_drop_is_not_a_signal():
    raw, adj = _daily()
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day(100.5, 98.0)), NOW)
    assert ev.reasons == ["drop_below_threshold"]


def test_dividend_corrected_reference():
    raw, adj = _daily()
    raw.loc[raw.index[-1], "dividend"] = 1.0       # ex on the last session: earlier closes are reduced by it
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW)
    assert ev.peak_price == pytest.approx(100.2)   # max(100 - 1, 100.4 - 1, 100.2)
    assert ev.take_profit_price == pytest.approx(100.2 * 0.995)


def test_stale_daily_history_and_outside_window():
    raw, adj = _daily(last_session="2026-02-26")
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW)
    assert "daily_history_stale" in ev.reasons
    raw, adj = _daily()
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), _ts("2026-03-02 15:00"))
    assert ev.reasons == ["outside_preclose_window"]


def test_stale_price_is_refused():
    raw, adj = _daily()
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day(), last_end="2026-03-02 15:30"), NOW)
    assert "price_stale" in ev.reasons and ev.price_age_min == pytest.approx(40.0)


def test_trend_condition():
    raw, adj = _daily()
    n = len(adj)
    adj["close"] = 100.0 * np.exp(-0.2 * (np.arange(n) - n + 1) / 252)    # a falling year
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW)
    assert ev.trend_regular is False and "trend_not_regular" in ev.reasons
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW, P.PreCloseConfig(require_trend=False))
    assert ev.triggered


def test_trend_is_measured_at_t_minus_k():
    raw, adj = _daily()
    adj.iloc[-2:, adj.columns.get_loc("close")] = 1e-3     # sessions t-2, t-1 are AFTER t-k = t-3
    ev = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW)
    assert ev.trend_regular is True and ev.trend["end"] == str(adj.index[-3].date())


def test_cross_listing_mismatch():
    raw, adj = _daily()
    ok = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW, sibling_prices={"SWDA.MI": 95.6})
    assert ok.triggered and ok.xl_dev == pytest.approx(95.5 / 95.6 - 1)
    bad = P.evaluate(LISTING, raw, adj, _intraday(_falling_day()), NOW, sibling_prices={"SWDA.MI": 99.9})
    assert "cross_listing_mismatch" in bad.reasons


# ── the scanner on a fake source ──────────────────────────────────────────
class FakeSource:
    def __init__(self, daily, intraday, fail=()):
        self._daily, self._intraday, self.fail = daily, intraday, set(fail)
        self.calls = []

    def daily(self, tickers, start, end, adjusted):
        self.calls.append(("daily", tuple(tickers), pd.Timestamp(end).date(), adjusted))
        frames = {t: self._daily[t][1 if adjusted else 0] for t in tickers if t in self._daily}
        return B.DailyResult(frames, {}, [t for t in tickers if t not in self._daily])

    def bars(self, ticker, interval, lookback_days, now=None):
        self.calls.append(("bars", ticker, interval))
        if ticker in self.fail:
            raise RuntimeError("boom")
        return self._intraday[ticker]


def test_scanner_runs_only_venues_in_window_and_checks_siblings():
    cat = pd.DataFrame([LISTING,
                        {**LISTING, "ticker": "SWDA.MI", "venue": "MIL"},
                        {"ticker": "SPY", "isin": "US78462F1030", "venue": "NYSE", "currency": "USD",
                         "sector": "broad", "name": "S&P"},
                        {"ticker": "EXS1.DE", "isin": "DE0005933931", "venue": "XETRA", "currency": "EUR",
                         "sector": "broad", "name": "DAX"}])
    listings = cat[cat["ticker"] != "SWDA.MI"]
    d = _daily()
    src = FakeSource({"EUNL.DE": d, "EXS1.DE": d, "SPY": d},
                     {"EUNL.DE": _intraday(_falling_day()), "SWDA.MI": _intraday(_falling_day(100, 95.45)),
                      "EXS1.DE": _intraday(_falling_day())}, fail={"EXS1.DE"})
    res = P.PreCloseScanner(listings, src, catalogue=cat).scan(NOW)
    assert {w["venue"] for w in res.venues} >= {"XETRA", "MIL"}
    assert all(c[1] != "SPY" for c in src.calls if c[0] == "bars")           # NYSE not in its window
    assert ("bars", "SWDA.MI", "5m") in src.calls                            # sibling fetched for the check
    assert [e.ticker for e in res.signals] == ["EUNL.DE"]
    assert res.signals[0].xl_siblings == ["SWDA.MI"]
    assert "EXS1.DE" in res.errors and "no_intraday_bars" in [e for e in res.evaluations
                                                              if e.ticker == "EXS1.DE"][0].reasons
    assert all(c[2] == pd.Timestamp("2026-03-02").date() for c in src.calls if c[0] == "daily")   # end exclusive
    d2 = res.as_dict()
    assert d2["n_signals"] == 1 and d2["venues"][0]["session"] == "2026-03-02"


def test_scanner_outside_every_window_does_nothing():
    src = FakeSource({}, {})
    res = P.PreCloseScanner(pd.DataFrame([LISTING]), src).scan(_ts("2026-03-02 12:00"))
    assert res.venues == [] and res.evaluations == [] and src.calls == []
