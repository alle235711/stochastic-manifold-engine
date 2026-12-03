"""Two-stage scan: the Stage-1 daily prefilter (regular trend, drawdown from P_peak >= 2.5 %, dividend-corrected peak,
target session), its storage, and TwoStageScanner (Stage 2 only on the candidates, stored vs on-demand Stage 1, the
idiosyncratic flag against SWDA.MI / SPY, `idiosyncratic_only`, scan_runs and universe_size). Fake sources and
tmp_path databases; no network."""

import numpy as np
import pandas as pd
import pytest

from etf_scanner import bars as B
from etf_scanner import params as PRM
from etf_scanner import preclose_scanner as P
from etf_scanner import prefilter as PF
from etf_scanner import signals as S
from etf_scanner import storage as ST
from etf_scanner import twostage as TS
from etf_scanner import venues as V

NOW = pd.Timestamp("2026-03-02 16:10", tz="UTC")                       # XETRA / MIL: 20 minutes to the close
XETRA, MIL = V.VENUES["XETRA"], V.VENUES["MIL"]


def listing(ticker, isin, venue="XETRA", sector="broad"):
    return {"ticker": ticker, "isin": isin, "venue": venue, "currency": "EUR", "sector": sector, "name": ticker,
            "role": "tradable"}


def raw_daily(venue, last=(100.0, 100.4, 100.2), last_session="2026-02-27", slope=0.10, div=None, seed=0):
    sess = V.sessions(venue, "2024-11-01", last_session)
    n = len(sess)
    c = 100.0 * np.exp(slope * (np.arange(n) - n + 1) / 252 + np.random.default_rng(seed).normal(0, 0.002, n))
    c[-3:] = last
    df = pd.DataFrame({"open": c, "high": c * 1.004, "low": c * 0.996, "close": c, "volume": 1e4, "dividend": 0.0,
                       "adj_close": c, "stale": False, "open_ok": True}, index=sess)
    for day, amount in (div or {}).items():
        df.loc[pd.Timestamp(day), "dividend"] = amount
    return df


def intraday(prices, session="2026-03-02"):
    starts = pd.date_range(f"{session} 08:00", periods=len(prices), freq="5min", tz="UTC")
    p = np.asarray(prices, dtype=float)
    o = np.r_[p[0], p[:-1]]
    df = pd.DataFrame({"open": o, "high": np.maximum(o, p), "low": np.minimum(o, p), "close": p, "volume": 1.0},
                      index=pd.DatetimeIndex(starts, name="bar_start"))
    df["bar_end"] = df.index + pd.Timedelta(minutes=5)
    df["source"], df["fetched_utc"], df["session"], df["minutes_to_close"] = "t", NOW, pd.Timestamp(session), 0.0
    return df


class FakeSource:
    """daily() serves the raw frames (and an adjusted view); bars() the intraday ones; every call is recorded."""
    venue_hints = {}

    def __init__(self, daily, bars):
        self._daily, self._bars, self.calls = daily, bars, []

    def daily(self, tickers, start, end, adjusted):
        self.calls.append(("daily", tuple(tickers), adjusted))
        frames = {}
        for t in tickers:
            if t in self._daily:
                df = self._daily[t]
                frames[t] = df.drop(columns=["dividend", "adj_close"]) if adjusted else df
        return B.DailyResult(frames, {}, [t for t in tickers if t not in frames])

    def bars(self, ticker, interval, lookback_days, now=None):
        self.calls.append(("bars", ticker, interval))
        if ticker not in self._bars:
            raise B.BarSourceError("yahoo_failed", "no rows")
        return self._bars[ticker]

    def n(self, kind):
        return [c for c in self.calls if c[0] == kind]


def universe():
    return pd.DataFrame([listing("DROP.DE", "IE00B4L5Y983"), listing("FLAT.DE", "IE00B5BMR087"),
                         listing("NOTR.DE", "IE00BK5BQT80"), listing("NEAR.DE", "IE00B3RBWM25")])


def market(bench_last=100.1, bench_price=100.0):
    return {"SWDA.MI": raw_daily(MIL, (100.0, 100.2, bench_last), seed=9)}, {"SWDA.MI": intraday([bench_price] * 97)}


def source(bench_price=100.0, extra_daily=None):
    d = {"DROP.DE": raw_daily(XETRA, (100.0, 100.4, 97.5)),                        # 2.9 % below the peak: candidate
         "FLAT.DE": raw_daily(XETRA, (100.0, 100.4, 100.2), seed=1),               # 0.2 %: not a candidate
         "NOTR.DE": raw_daily(XETRA, (100.0, 100.4, 97.0), slope=-0.20, seed=2),   # falling trend: not regular
         "NEAR.DE": raw_daily(XETRA, (100.0, 100.4, 98.0), seed=3)}                # 2.4 %: just under 2.5 %
    mk_d, mk_b = market(bench_price=bench_price)
    d.update(mk_d)
    d.update(extra_daily or {})
    b = {"DROP.DE": intraday(np.linspace(100, 95.5, 97)), "FLAT.DE": intraday(np.linspace(100, 95.5, 97)),
         "NOTR.DE": intraday(np.linspace(100, 95.5, 97)), "NEAR.DE": intraday(np.linspace(100, 95.5, 97))}
    b.update(mk_b)
    return FakeSource(d, b)


# ── Stage 1 rows ──────────────────────────────────────────────────────────
def row(raw, lst=None, cfg=PF.Stage1Config(), target="2026-03-02"):
    return PF.evaluate_stage1(lst or listing("DROP.DE", "IE00B4L5Y983"), raw, pd.Timestamp(target), XETRA, cfg)


def test_a_regular_trend_with_a_2_9_percent_drop_is_a_candidate():
    r = row(raw_daily(XETRA, (100.0, 100.4, 97.5)))
    assert r.candidate and r.reasons == []
    assert r.peak_price == pytest.approx(100.4) and r.drawdown == pytest.approx(1 - 97.5 / 100.4)
    assert r.trend_regular is True and r.r2 > 0.6 and r.slope_ann > 0 and r.trend_basis == "adj_close"
    assert r.last_session == "2026-02-27" and r.target_session == "2026-03-02"


def test_the_stage1_drawdown_threshold_is_2_5_percent_and_configurable():
    r = row(raw_daily(XETRA, (100.0, 100.4, 98.0)))
    assert r.reasons == ["drawdown_below_stage1"] and r.drawdown == pytest.approx(1 - 98 / 100.4)   # 2.39 %
    assert row(raw_daily(XETRA, (100.0, 100.4, 98.0)), cfg=PF.Stage1Config(min_drawdown=0.02)).candidate


def test_an_irregular_or_falling_trend_is_not_a_candidate():
    r = row(raw_daily(XETRA, (100.0, 100.4, 97.0), slope=-0.20, seed=2))
    assert r.reasons == ["trend_not_regular"] and r.trend_regular is False and r.slope_ann < 0
    off = PF.Stage1Config(require_trend=False)
    assert row(raw_daily(XETRA, (100.0, 100.4, 97.0), slope=-0.20, seed=2), cfg=off).candidate


def test_peak_is_dividend_corrected_like_stage_two():
    # a 1.5 cash dividend goes ex on the last session: the raw drop of 2.5 % is partly the dividend
    raw = raw_daily(XETRA, (100.0, 100.4, 97.9), div={"2026-02-27": 1.5})
    r = row(raw)
    ref = max(100.0 - 1.5, 100.4 - 1.5)
    assert r.peak_price == pytest.approx(ref) and r.drawdown == pytest.approx(1 - 97.9 / ref)
    assert r.drawdown == pytest.approx(0.0102, abs=1e-3) and "drawdown_below_stage1" in r.reasons


def test_stage1_peak_and_drawdown_equal_the_stage_two_formula_at_an_unchanged_price():
    raw = raw_daily(XETRA, (100.0, 100.4, 97.5), div={"2026-02-26": 0.4})
    r = row(raw)
    closes = raw["close"]
    dd = S.provisional_drawdown(float(closes.iloc[-1]), closes, 3, 0.0, raw["dividend"])
    assert r.drawdown == pytest.approx(dd)


def test_missing_stale_or_short_history_is_recorded_with_a_reason():
    assert row(None).reasons == ["no_daily_data"] and row(pd.DataFrame()).reasons == ["no_daily_data"]
    stale = raw_daily(XETRA, last_session="2026-02-26")                                # no bar for 2026-02-27
    assert row(stale).reasons == ["daily_history_stale"]
    nan_last = raw_daily(XETRA, (100.0, 100.4, 97.5))
    nan_last.iloc[-1, nan_last.columns.get_loc("close")] = np.nan
    assert row(nan_last).reasons == ["last_close_missing"]
    short = raw_daily(XETRA, (100.0, 100.4, 97.5)).iloc[-60:]
    assert "trend_not_evaluable" in row(short).reasons


def test_adjusted_basis_falls_back_to_the_raw_close_when_adj_close_is_missing():
    raw = raw_daily(XETRA, (100.0, 100.4, 97.5))
    raw["adj_close"] = np.nan
    r = row(raw)
    assert r.trend_basis == "close" and r.candidate


def test_config_validation_and_the_trend_defaults_match_stage_two():
    with pytest.raises(ValueError):
        PF.Stage1Config(k=0)
    with pytest.raises(ValueError):
        PF.Stage1Config(lookback_days=100)
    import inspect
    sig = inspect.signature(S.is_regular_trend).parameters
    assert (sig["min_slope"].default, sig["min_r2"].default, sig["min_pos_months"].default,
            sig["max_dd"].default) == (PRM.TREND_MIN_SLOPE, PRM.TREND_MIN_R2, PRM.TREND_MIN_POS_MONTHS,
                                       PRM.TREND_MAX_DD)
    assert PF.Stage1Config().min_drawdown == 0.025 and PRM.STAGE1_CHUNK in range(150, 201)
    assert P.PreCloseConfig().sl_pct == PRM.STOP_PCT == 0.03 and P.PreCloseConfig().stop_mode == "close"


# ── target session ────────────────────────────────────────────────────────
@pytest.mark.parametrize("now, expected", [
    ("2026-03-02 16:10", "2026-03-02"),          # in session
    ("2026-03-01 12:00", "2026-03-02"),          # Sunday: the next session
    ("2026-03-02 05:00", "2026-03-02"),          # before the open
    ("2026-03-02 17:00", "2026-03-03"),          # after the close: the next one
    ("2026-03-06 17:00", "2026-03-09"),          # Friday evening: Monday
    ("2026-12-23 17:00", "2026-12-28"),          # XETRA is closed on 24, 25 and 31 December
])
def test_target_session(now, expected):
    assert str(PF.target_session(XETRA, pd.Timestamp(now, tz="UTC")).date()) == expected


# ── run_stage1 / storage ──────────────────────────────────────────────────
def test_run_stage1_keeps_every_row_and_reports_counts_and_reasons():
    src = source()
    res = PF.run_stage1(universe(), src, NOW, log=lambda s: None)
    assert res.sessions == {"XETRA": "2026-03-02"} and res.universe_size == 4
    assert [r.ticker for r in res.candidates] == ["DROP.DE"]
    assert res.by_venue() == {"XETRA": {"universe": 4, "loaded": 4, "candidates": 1}}
    assert res.reason_counts() == {"drawdown_below_stage1": 2, "trend_not_regular": 1}
    assert res.summary()["n_candidates"] == 1
    assert len(src.n("daily")) == 1 and src.n("daily")[0][2] is False             # ONE raw batch per venue, no bars


def test_run_stage1_survives_a_failing_venue_and_a_missing_ticker():
    class Boom(FakeSource):
        def daily(self, tickers, start, end, adjusted):
            raise RuntimeError("429")
    res = PF.run_stage1(universe(), Boom({}, {}), NOW, log=lambda s: None)
    assert res.candidates == [] and len(res.errors) == 4 and all("429" in v for v in res.errors.values())
    assert {r.ticker: r.reasons for r in res.rows}["DROP.DE"] == ["no_daily_data"]
    lst = pd.concat([universe(), pd.DataFrame([listing("GONE.DE", "IE00B0M62Q58")])], ignore_index=True)
    res = PF.run_stage1(lst, source(), NOW, venues=["XETRA"], log=lambda s: None)
    assert res.errors == {"GONE.DE": "daily: no rows"}


def test_stage1_storage_round_trip_and_runs(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    res = PF.run_stage1(universe(), source(), NOW, log=lambda s: None)
    ids = ST.record_stage1(conn, res, params=PF.Stage1Config().as_dict(), now=NOW)
    conn.commit()
    got = ST.stage1_for(conn, "XETRA", "2026-03-02")
    assert got["run"]["id"] == ids["XETRA"] and got["run"]["n_candidates"] == 1 and got["run"]["universe_size"] == 4
    assert [c["ticker"] for c in got["candidates"]] == ["DROP.DE"]
    assert got["candidates"][0]["peak_price"] == pytest.approx(100.4)
    assert ST.stage1_for(conn, "XETRA", "2026-03-03") is None and ST.stage1_for(conn, "MIL", "2026-03-02") is None
    empty = PF.run_stage1(universe().iloc[[1]], source(), NOW, log=lambda s: None)       # a run with zero candidates
    ST.record_stage1(conn, empty, now=NOW)
    again = ST.stage1_for(conn, "XETRA", "2026-03-02")
    assert again["run"]["id"] > ids["XETRA"] and again["candidates"] == []                  # the newest run wins
    assert ST.latest_runs(conn, 5)[0]["stage"] == "stage1"


# ── the two-stage scanner ─────────────────────────────────────────────────
def scanner(src, conn=None, **kw):
    return TS.TwoStageScanner(universe(), src, P.PreCloseConfig(), conn=conn, log=lambda s: None, **kw)


def test_stage2_downloads_intraday_bars_only_for_the_candidates():
    src = source()
    res = scanner(src).scan(NOW)
    assert [e.ticker for e in res.evaluations] == ["DROP.DE"] and [e.ticker for e in res.signals] == ["DROP.DE"]
    bars_asked = {c[1] for c in src.n("bars")}
    assert bars_asked == {"DROP.DE", "SWDA.MI"}                       # the three non-candidates were never asked
    assert res.stage["stage1"]["XETRA"] == {"session": "2026-03-02", "candidates": 1, "source": "on_demand"}
    assert res.stage["universe_size"] == 4 and res.stage["stage2"]["candidates"] == 1
    ev = res.evaluations[0]
    assert ev.universe_size == 4 and ev.stop_loss_price == pytest.approx(ev.entry_price * 0.97)
    assert ev.stop_mode == "close" and ev.take_profit_price == pytest.approx(100.4 * 0.995)


def test_stored_stage1_is_reused_without_another_daily_download(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    src = source()
    sc = scanner(src, conn)
    sc.run_stage1(NOW - pd.Timedelta(hours=6))                         # the morning run
    assert len(src.n("daily")) == 1
    fresh = scanner(source(), conn)                                    # a new process: reads the table
    res = fresh.scan(NOW)
    assert res.stage["stage1"]["XETRA"]["source"] == "stored" and len(res.signals) == 1
    asked = {t for c in fresh.source.n("daily") for t in c[1]}
    assert asked <= {"DROP.DE", "SWDA.MI"}               # Stage 2 reads the candidate's history, never the universe


def test_a_scan_records_its_run_and_the_signal_carries_the_new_columns(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    res = scanner(source(), conn).scan(NOW)
    runs = ST.latest_runs(conn, 5)
    s2 = [r for r in runs if r["stage"] == "stage2"][0]
    assert (s2["n_candidates"], s2["n_evaluated"], s2["n_signals"], s2["universe_size"]) == (1, 1, 1, 4)
    assert s2["venue"] == "XETRA" and any(r["stage"] == "stage1" for r in runs)
    ST.record_trigger(conn, res.signals[0], now=NOW)
    sig = ST.list_signals(conn)[0]
    assert (sig["stop_pct"], sig["sl_pct"], sig["stop_mode"], sig["universe_size"]) == (0.03, 0.03, "close", 4)
    assert sig["idiosyncratic_flag"] == 1 and sig["benchmark"] == "SWDA.MI"
    assert sig["market_drawdown"] == pytest.approx(1 - 100.0 / 100.2, abs=1e-6)


def test_an_isolated_drop_is_flagged_idiosyncratic_and_a_systemic_one_is_not():
    iso = scanner(source(bench_price=100.0)).scan(NOW).signals[0]
    assert iso.idiosyncratic_flag is True and iso.benchmark == "SWDA.MI"
    assert iso.market_drawdown == pytest.approx(1 - 100.0 / 100.2)
    sysm = scanner(source(bench_price=97.0)).scan(NOW).signals[0]                  # SWDA.MI -3.2 % over the window
    assert sysm.idiosyncratic_flag is False and sysm.market_drawdown == pytest.approx(1 - 97.0 / 100.2)
    n = sysm.notification()
    assert n["idiosyncratic_flag"] is False and n["benchmark"] == "SWDA.MI" and n["market_drawdown_pct"] == 3.19
    assert n["universe_size"] == 4 and n["stop_pct"] == 3.0


def test_a_systemic_drop_is_reported_by_default_and_withheld_with_idiosyncratic_only():
    systemic = source(bench_price=97.0)
    assert len(scanner(systemic).scan(NOW).signals) == 1
    res = scanner(source(bench_price=97.0), idiosyncratic_only=True).scan(NOW)
    assert res.signals == [] and "systemic_drop" in res.evaluations[0].reasons
    assert len(scanner(source(bench_price=100.0), idiosyncratic_only=True).scan(NOW).signals) == 1


def test_an_unavailable_benchmark_leaves_the_flag_unknown_and_never_blocks_the_signal():
    src = source()
    del src._bars["SWDA.MI"]
    res = scanner(src, idiosyncratic_only=True).scan(NOW)
    ev = res.signals[0]
    assert ev.idiosyncratic_flag is None and ev.market_drawdown is None and ev.benchmark == "SWDA.MI"


def test_the_us_benchmark_is_spy_and_the_european_one_covers_every_european_venue():
    assert TS.benchmark_for("NYSE") == "SPY" and TS.benchmark_for("NASDAQ") == "SPY"
    for v in ("XETRA", "MIL", "LSE", "EPA", "EAM"):
        assert TS.benchmark_for(v) == "SWDA.MI"
    assert TS.benchmark_for("NYSE", us="VOO") == "VOO"


def test_a_scan_outside_every_window_does_nothing_and_asks_for_no_data():
    src = source()
    res = scanner(src).scan(pd.Timestamp("2026-03-02 05:00", tz="UTC"))
    assert res.evaluations == [] and res.venues == [] and src.calls == []


def test_a_failing_stage1_leaves_no_candidates_and_reports_the_error():
    class Boom(FakeSource):
        def daily(self, tickers, start, end, adjusted):
            raise RuntimeError("rate limited")
    res = scanner(Boom({}, {})).scan(NOW)
    assert res.evaluations == [] and res.errors and res.stage["stage1"]["XETRA"]["candidates"] == 0
