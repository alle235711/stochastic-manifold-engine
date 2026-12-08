"""Live bar in Stage 1 (etf_scanner/live_bar.py, prefilter.refresh_live, twostage, storage). Synthetic frames, no network.

The regression test compares Stage 1 with `include_live_bar` off against the oracle written from the unmodified BASE
commit (tests/fixtures/etf_scanner/stage1_base_oracle.json, see tests/etf_scanner_stage1_fixture.py)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from etf_scanner import live_bar as LB
from etf_scanner import params as PRM
from etf_scanner import prefilter as PF
from etf_scanner import storage as ST
from etf_scanner import twostage as TS
from etf_scanner import venues as V

import etf_scanner_stage1_fixture as FX

ORACLE = Path(__file__).parent / "fixtures" / "etf_scanner" / "stage1_base_oracle.json"
XE = V.VENUES["XETRA"]
LIVE = PF.Stage1Config(include_live_bar=True)
TREND_KEYS = ("last_session", "last_close", "peak_price", "slope_ann", "r2", "pct_pos_months", "trend_max_dd",
              "trend_regular", "trend_basis")


class FakeLive:
    """A live source with canned quotes; counts the requests."""

    def __init__(self, quotes=None):
        self.quotes_by_ticker = dict(quotes or {})
        self.calls = []
        self.notes = {}

    def quotes(self, tickers, session, now=None):
        self.calls.append(list(tickers))
        return {t: q for t, q in self.quotes_by_ticker.items() if t in tickers}


def q(price, volume=1000.0, ts=None):
    return LB.LiveQuote(session=FX.TARGET, price=price, volume=volume, price_ts=ts)


def case(ticker):
    return next(c for c in FX.cases() if c["listing"]["ticker"] == ticker)


def closed_row(ticker="FLAT.DE"):
    c = case(ticker)
    return PF.evaluate_stage1(c["listing"], c["raw"], FX.TARGET, c["venue"], PF.Stage1Config())


def refresh(rows, source, now=FX.NOW, cfg=LIVE, venue=XE):
    return PF.refresh_live(rows, source, venue, FX.TARGET, now, cfg)


# ── regression: live off == BASE ───────────────────────────────────────────
def test_live_off_stage1_equals_the_base_oracle():
    oracle = json.loads(ORACLE.read_text())
    got = json.loads(FX.to_json(FX.snapshot()))
    for key in ("run_summary", "sessions", "daily_calls"):
        assert got[key] == oracle[key], key
    for part in ("rows", "run_rows"):
        assert len(got[part]) == len(oracle[part])
        for g, o in zip(got[part], oracle[part]):
            for k, v in o.items():                     # every pre-existing key is identical
                assert g[k] == v, (part, o["ticker"], k)
            assert g["live_bar_status"] == "disabled" and g["live_price"] is None


def test_live_off_never_touches_the_live_source():
    src = FakeLive({"FLAT.DE": q(90.0)})
    listings = pd.DataFrame([c["listing"] for c in FX.cases()])
    daily = FX.FakeDaily({c["listing"]["ticker"]: c["raw"] for c in FX.cases()})
    res = PF.run_stage1(listings, daily, FX.NOW, PF.Stage1Config(), log=lambda *_: None, live_source=src)
    assert src.calls == [] and res.closed_rows == {}
    assert "live_bar" not in res.summary()


# ── the convention ─────────────────────────────────────────────────────────
def test_crash_inside_todays_session_passes_only_with_the_live_bar():
    base = closed_row("FLAT.DE")
    assert not base.candidate and base.reasons == ["drawdown_below_stage1"]
    p_live = base.peak_price * 0.97
    on = refresh([base], FakeLive({"FLAT.DE": q(p_live)}))[0]
    off = refresh([base], FakeLive({"FLAT.DE": q(p_live)}), cfg=PF.Stage1Config(include_live_bar=False))[0]
    assert on.candidate and on.live_bar_status == "used" and on.candidate_basis == "live"
    assert on.drawdown == pytest.approx((base.peak_price - p_live) / base.peak_price, abs=1e-12)
    assert on.drawdown_closed == pytest.approx(base.drawdown) and on.live_price == pytest.approx(p_live)
    assert not off.candidate and off.live_bar_status == "disabled" and off.drawdown == base.drawdown


def test_live_price_never_enters_trend_or_peak():
    base = closed_row("DEEP.DE")
    for p in (base.peak_price * 0.90, base.peak_price * 1.20, base.peak_price * 0.97):
        row = refresh([base], FakeLive({"DEEP.DE": q(p)}))[0]
        for k in TREND_KEYS:
            assert getattr(row, k) == getattr(base, k), k
    assert base.reasons == []                          # candidate already by the closed bars: kept, basis "both"
    assert refresh([base], FakeLive({"DEEP.DE": q(base.peak_price * 0.95)}))[0].candidate_basis == "both"


def test_live_never_removes_a_closed_bar_candidate():
    base = closed_row("DEEP.DE")
    assert base.candidate
    rebound = refresh([base], FakeLive({"DEEP.DE": q(base.peak_price * 1.001)}))[0]    # fully recovered intraday
    assert rebound.candidate and rebound.candidate_basis == "closed" and rebound.drawdown < PF.Stage1Config().min_drawdown


def test_date_only_feed_with_zero_volume_is_accepted():
    base = closed_row("FLAT.DE")
    for vol in (0.0, float("nan"), None):
        row = refresh([base], FakeLive({"FLAT.DE": q(base.peak_price * 0.96, volume=vol)}))[0]
        assert row.live_bar_status == "used" and row.live_volume_missing is True and row.live_price_ts is None
    row = refresh([base], FakeLive({"FLAT.DE": q(base.peak_price * 0.96, volume=5.0)}))[0]
    assert row.live_bar_status == "used" and row.live_volume_missing is False


def test_date_only_row_is_not_aged_against_midnight():
    base = closed_row("FLAT.DE")
    late = pd.Timestamp("2026-03-02 16:25", tz="UTC")                 # 16 h after midnight of the session date
    row = refresh([base], FakeLive({"FLAT.DE": q(base.peak_price * 0.96)}), now=late)[0]
    assert row.live_bar_status == "used"


@pytest.mark.parametrize("price", [float("nan"), float("inf"), 0.0, -3.0, None])
def test_invalid_live_price_falls_back_to_closed_bars(price):
    base = closed_row("FLAT.DE")
    row = refresh([base], FakeLive({"FLAT.DE": q(price)}))[0]
    assert row.live_bar_status == "absent" and row.live_price is None and not row.candidate
    assert row.drawdown == base.drawdown and row.reasons == base.reasons


def test_real_intraday_timestamp_older_than_the_limit_is_stale():
    base = closed_row("FLAT.DE")
    p = base.peak_price * 0.96
    old = refresh([base], FakeLive({"FLAT.DE": q(p, ts=FX.NOW - pd.Timedelta(minutes=PRM.LIVE_STALE_MINUTES + 5))}))[0]
    assert old.live_bar_status == "stale" and not old.candidate and old.live_price is None
    assert old.live_price_ts is not None
    fresh = refresh([base], FakeLive({"FLAT.DE": q(p, ts=FX.NOW - pd.Timedelta(minutes=10))}))[0]
    assert fresh.live_bar_status == "used" and fresh.candidate
    before_open = refresh([base], FakeLive({"FLAT.DE": q(p, ts=pd.Timestamp("2026-03-02 06:00", tz="UTC"))}),
                          cfg=PF.Stage1Config(include_live_bar=True, live_stale_minutes=24 * 60))[0]
    assert before_open.live_bar_status == "stale"
    short = refresh([base], FakeLive({"FLAT.DE": q(p, ts=FX.NOW - pd.Timedelta(minutes=10))}),
                    cfg=PF.Stage1Config(include_live_bar=True, live_stale_minutes=5))[0]
    assert short.live_bar_status == "stale"


def test_row_of_another_day_is_absent():
    base = closed_row("FLAT.DE")
    old = LB.LiveQuote(session=pd.Timestamp("2026-02-27"), price=base.peak_price * 0.9, volume=1.0)
    row = refresh([base], FakeLive({"FLAT.DE": old}))[0]
    assert row.live_bar_status == "absent" and row.live_bar_note == "row_date_mismatch" and not row.candidate


def test_unit_glitch_is_rejected_not_repaired():
    base = closed_row("FLAT.DE")
    row = refresh([base], FakeLive({"FLAT.DE": q(base.last_close * 100.0)}))[0]
    assert row.live_bar_status == "absent" and row.live_bar_note == "unit_glitch_vs_last_close"


def test_closed_session_is_reported_and_the_source_is_not_called():
    base = closed_row("FLAT.DE")
    src = FakeLive({"FLAT.DE": q(base.peak_price * 0.9)})
    after_close = pd.Timestamp("2026-03-02 20:00", tz="UTC")            # a US scan: XETRA is over
    rows = refresh([base], src, now=after_close)
    assert rows[0].live_bar_status == "session_closed" and not rows[0].candidate and src.calls == []
    before_open = pd.Timestamp("2026-03-02 05:00", tz="UTC")
    assert refresh([base], src, now=before_open)[0].live_bar_status == "session_closed"


def test_only_eligible_rows_are_asked_and_the_inputs_are_not_mutated():
    flat, noisy, nodata = closed_row("FLAT.DE"), closed_row("NOISY.DE"), closed_row("NODATA.DE")
    deep = closed_row("DEEP.DE")
    src = FakeLive({t: q(100.0 * 0.5) for t in ("FLAT.DE", "NOISY.DE", "NODATA.DE", "DEEP.DE")})
    snapshot = [r.as_dict() for r in (flat, noisy, nodata, deep)]
    out = refresh([flat, noisy, nodata, deep], src)
    assert sorted(src.calls[0]) == ["DEEP.DE", "FLAT.DE"]                # no trend / no data: not requested
    assert [r.as_dict() for r in (flat, noisy, nodata, deep)] == snapshot
    by = {r.ticker: r for r in out}
    assert by["NOISY.DE"].live_bar_status == "absent" and by["NOISY.DE"].live_bar_note == "not_requested"
    assert not by["NOISY.DE"].candidate and not by["NODATA.DE"].candidate


def test_missing_live_source_is_absent_never_invented():
    row = refresh([closed_row("FLAT.DE")], None)[0]
    assert row.live_bar_status == "absent" and row.live_bar_note == "no_live_source" and not row.candidate


def test_live_source_failure_never_stops_stage1():
    class Boom:
        def quotes(self, *a, **k):
            raise RuntimeError("yahoo down")
    row = refresh([closed_row("FLAT.DE")], Boom())[0]
    assert row.live_bar_status == "absent" and not row.candidate


# ── one observation per date ───────────────────────────────────────────────
def test_feed_with_todays_row_gives_no_duplicate():
    c = case("FLAT.DE")
    today = pd.DataFrame({k: [v] for k, v in c["raw"].iloc[-1].items()}, index=[FX.TARGET])
    with_today = pd.concat([c["raw"], today])
    a = PF.evaluate_stage1(c["listing"], c["raw"], FX.TARGET, c["venue"])
    b = PF.evaluate_stage1(c["listing"], with_today, FX.TARGET, c["venue"])
    assert a.as_dict() == b.as_dict()                  # today's row is outside closed_bars
    df = pd.DataFrame({"Open": [1.0, 2.0], "High": [1.0, 2.0], "Low": [1.0, 2.0], "Close": [100.0, 96.0],
                       "Volume": [0.0, 0.0]}, index=pd.to_datetime(["2026-03-02", "2026-03-02"]))
    quote = LB.quote_from_daily_frame(df, FX.TARGET, XE)
    assert quote.price == 96.0 and quote.price_ts is None and quote.volume == 0.0


# ── the Yahoo source ───────────────────────────────────────────────────────
def _multi(frames):
    return pd.concat(frames, axis=1)


def test_yahoo_live_source_requests_one_batch_with_an_exclusive_end_and_scales_pence():
    idx = pd.to_datetime(["2026-02-27", "2026-03-02"])
    seen = []

    def fetcher_factory():
        def fetch(symbols, **kw):
            seen.append((list(symbols), kw))
            f = {s: pd.DataFrame({"Open": [100.0, 100.0], "High": [100.0, 100.0], "Low": [100.0, 100.0],
                                  "Close": [100.0, 5000.0 if s.endswith(".L") else 96.0],
                                  "Volume": [10.0, 0.0]}, index=idx) for s in symbols}
            return _multi(f)
        return fetch

    src = LB.YahooLiveBarSource({"DEEP.DE": "XETRA", "GBX.L": "LSE", "NOCUR.L": "LSE"},
                                {"DEEP.DE": "EUR", "GBX.L": "GBX"}, fetcher_factory=fetcher_factory)
    out = src.quotes(["DEEP.DE", "GBX.L", "NOCUR.L"], FX.TARGET, FX.NOW)
    assert len(seen) == 1 and sorted(seen[0][0]) == ["DEEP.DE", "GBX.L"]
    assert seen[0][1]["end"] == "2026-03-03" and seen[0][1]["interval"] == "1d"
    assert out["DEEP.DE"].price == 96.0 and out["DEEP.DE"].volume == 0.0 and out["DEEP.DE"].price_ts is None
    assert out["GBX.L"].price == pytest.approx(50.0)                     # 5000 GBX -> 50 GBP
    assert "NOCUR.L" not in out and src.notes["NOCUR.L"] == "unit_unknown"


def test_yahoo_live_source_failure_and_missing_row_are_notes():
    def boom():
        def f(*a, **k):
            raise RuntimeError("429")
        return f
    src = LB.YahooLiveBarSource({"A.DE": "XETRA"}, {"A.DE": "EUR"}, fetcher_factory=boom)
    assert src.quotes(["A.DE"], FX.TARGET, FX.NOW) == {} and src.notes["A.DE"] == "download_failed" and src.errors

    def stale():
        return lambda syms, **kw: _multi({s: pd.DataFrame({"Close": [100.0]}, index=pd.to_datetime(["2026-02-27"]))
                                          for s in syms})
    src2 = LB.YahooLiveBarSource({"A.DE": "XETRA"}, {"A.DE": "EUR"}, fetcher_factory=stale)
    assert src2.quotes(["A.DE"], FX.TARGET, FX.NOW) == {} and src2.notes["A.DE"] == "no_row_for_session"


# ── run_stage1, summary, config ────────────────────────────────────────────
def _stage1(live_quotes, cfg=LIVE):
    listings = pd.DataFrame([c["listing"] for c in FX.cases()])
    daily = FX.FakeDaily({c["listing"]["ticker"]: c["raw"] for c in FX.cases()})
    src = FakeLive(live_quotes)
    return PF.run_stage1(listings, daily, FX.NOW, cfg, log=lambda *_: None, live_source=src), src, daily


def test_run_stage1_with_live_widens_candidacy_and_keeps_closed_rows():
    base_peak = closed_row("FLAT.DE").peak_price
    res, src, daily = _stage1({"FLAT.DE": q(base_peak * 0.96)})
    by = {r.ticker: r for r in res.rows}
    assert by["FLAT.DE"].candidate and by["FLAT.DE"].candidate_basis == "live"
    closed = {r.ticker: r for r in res.closed_rows["XETRA"]}
    assert not closed["FLAT.DE"].candidate and closed["FLAT.DE"].live_bar_status == "disabled"
    assert res.summary()["live_bar"]["used"] == 1
    # the daily request is the closed-bar one (end = target, exclusive): the live bar is a separate request
    assert all(e == FX.TARGET for _, _, e, _ in daily.calls[:1])
    off, *_ = _stage1({"FLAT.DE": q(base_peak * 0.96)}, cfg=PF.Stage1Config())
    assert not {r.ticker: r for r in off.rows}["FLAT.DE"].candidate


def test_stage1config_validates_the_stale_limit():
    with pytest.raises(ValueError):
        PF.Stage1Config(live_stale_minutes=0)
    assert PF.Stage1Config().include_live_bar is False and PRM.INCLUDE_LIVE_BAR is False


# ── two-stage scanner + storage ────────────────────────────────────────────
def _scanner(tmp_path, live_quotes):
    listings = pd.DataFrame([c["listing"] for c in FX.cases() if c["listing"]["venue"] == "XETRA"])
    daily = FX.FakeDaily({c["listing"]["ticker"]: c["raw"] for c in FX.cases()})
    conn = ST.connect(tmp_path / "etf.db")
    live = FakeLive(live_quotes)
    sc = TS.TwoStageScanner(listings, daily, stage1_cfg=LIVE, conn=conn, live_source=live, log=lambda *_: None)
    return sc, conn, live, daily


def test_refresh_follows_the_live_price_between_scans_without_redownloading(tmp_path):
    peak = closed_row("FLAT.DE").peak_price
    sc, conn, live, daily = _scanner(tmp_path, {"FLAT.DE": q(peak * 0.99)})
    sc.run_stage1(FX.NOW, venues=["XETRA"])
    n_daily = len(daily.calls)
    assert "FLAT.DE" not in sc.stage1_tickers("XETRA", "2026-03-02")
    live.quotes_by_ticker["FLAT.DE"] = q(peak * 0.96)
    rows = sc.refresh_live_candidates("XETRA", "2026-03-02", FX.NOW + pd.Timedelta(minutes=5))
    assert {r.ticker for r in rows if r.candidate} >= {"FLAT.DE", "DEEP.DE"}
    assert len(daily.calls) == n_daily                                   # closed rows reused
    stored = ST.stage1_for(conn, "XETRA", "2026-03-02")
    flat = next(c for c in stored["candidates"] if c["ticker"] == "FLAT.DE")
    assert flat["live_bar_status"] == "used" and flat["candidate_basis"] == "live"
    assert flat["live_volume_missing"] == 0 and flat["drawdown_closed"] == pytest.approx(0.002, abs=2e-3)
    assert json.loads(stored["run"]["detail"])["live_refresh"] is True
    conn.close()


def test_scan_without_a_cache_recomputes_stage1_with_the_live_bar(tmp_path):
    peak = closed_row("FLAT.DE").peak_price
    sc, conn, live, daily = _scanner(tmp_path, {"FLAT.DE": q(peak * 0.96)})
    # a stored closed-bar run exists, but it cannot be refreshed: the scan must not use it
    sc2 = TS.TwoStageScanner(sc.universe, daily, stage1_cfg=PF.Stage1Config(), conn=conn, log=lambda *_: None)
    sc2.run_stage1(FX.NOW, venues=["XETRA"])
    assert sc._base == {} and "FLAT.DE" not in sc2.stage1_tickers("XETRA", "2026-03-02")
    rows = sc.refresh_live_candidates("XETRA", "2026-03-02", FX.NOW)
    assert rows is None                                                  # no cache -> scan() falls back to on-demand
    sc.run_stage1(FX.NOW, venues=["XETRA"])
    assert "FLAT.DE" in sc.stage1_tickers("XETRA", "2026-03-02")
    conn.close()


def test_stage1_candidates_gain_the_live_columns_on_an_old_database(tmp_path):
    path = tmp_path / "old.db"
    c = sqlite3.connect(path)
    c.executescript("""CREATE TABLE stage1_candidates (run_id INTEGER NOT NULL, ticker TEXT NOT NULL, isin TEXT,
        venue TEXT NOT NULL, sector TEXT, name TEXT, currency TEXT, target_session TEXT NOT NULL, last_session TEXT,
        last_close REAL, peak_price REAL, drawdown REAL, slope_ann REAL, r2 REAL, pct_pos_months REAL,
        trend_max_dd REAL, trend_basis TEXT, PRIMARY KEY (run_id, ticker));
        INSERT INTO stage1_candidates (run_id, ticker, venue, target_session) VALUES (1, 'OLD.DE', 'XETRA', 'x');""")
    c.commit()
    c.close()
    conn = ST.connect(path)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(stage1_candidates)")]
    assert set(ST.STAGE1_LIVE_COLUMNS) <= set(cols)
    assert conn.execute("SELECT live_bar_status FROM stage1_candidates").fetchone()[0] is None
    assert conn.execute("PRAGMA user_version").fetchone()[0] == ST.SCHEMA_VERSION == 3
    conn.close()
