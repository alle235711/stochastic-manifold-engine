"""SQLite store of the ETF scanner: the signal state machine, the append-only event log, the intraday archive
and the monthly history with its CSV / JSON export. tmp_path only; no network."""

import json
import sqlite3

import numpy as np
import pandas as pd
import pytest

from etf_scanner import storage as ST
from etf_scanner import venues as V


def _ev(**kw):
    d = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "sector": "broad", "name": "World",
         "currency": "EUR", "session": "2026-03-02", "now_utc": "2026-03-02T16:10:00+00:00", "k": 3, "delta": 0.005,
         "price": 100.0, "target_price": 100.5, "drawdown": 0.045, "range_pos": 0.1, "minutes_to_close": 20.0,
         "reasons": [], "triggered": True}
    d.update(kw)
    return d


def _bars(rows, start="2026-03-03"):
    idx = V.sessions(V.VENUES["XETRA"], start, "2026-12-31")[: len(rows)]
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx, dtype=float)
    df["dividend"] = 0.0
    return df


@pytest.fixture()
def conn(tmp_path):
    c = ST.connect(tmp_path / "etf.db")
    yield c
    c.close()


def test_record_trigger_is_idempotent_per_isin_and_day(conn):
    assert ST.record_trigger(conn, _ev()) is True
    assert ST.record_trigger(conn, _ev(price=99.0, target_price=99.495, ticker="SWDA.MI")) is False   # same ISIN/day
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert s["state"] == ST.TRIGGERED and s["entry_price"] == 100.0 and s["target_price_05pct"] == 100.5
    assert s["ticker"] == "EUNL.DE" and json.loads(s["payload"])["drawdown"] == 0.045
    assert ST.record_trigger(conn, _ev(session="2026-03-03")) is True
    assert len(ST.list_signals(conn)) == 2 and len(ST.events(conn)) == 2


def test_record_trigger_refuses_a_non_signal(conn):
    with pytest.raises(ValueError):
        ST.record_trigger(conn, _ev(reasons=["drop_below_threshold"], triggered=False))
    with pytest.raises(ValueError):
        ST.record_trigger(conn, _ev(price=None))


def test_state_machine_triggered_to_tp_filled(conn):
    ST.record_trigger(conn, _ev())
    sig = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    b = _bars([[99.8, 100.2, 98.5, 99.0], [99.0, 100.1, 97.9, 100.0]])
    assert ST.advance(conn, sig, b, now="2026-03-04T18:00:00Z") == ST.TRIGGERED       # 2 sessions, no fill yet
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert s["bars_seen"] == 2 and s["mae"] == pytest.approx(-0.021) and s["state"] == ST.TRIGGERED
    b = _bars([[99.8, 100.2, 98.5, 99.0], [99.0, 100.1, 97.9, 100.0], [100.0, 100.7, 99.5, 100.6]])
    assert ST.advance(conn, s, b, now="2026-03-05T18:00:00Z") == ST.TP_FILLED
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert (s["fill_date"], s["days_to_fill"], s["gap_fill"]) == ("2026-03-05", 3, 0)
    assert s["fill_price"] == pytest.approx(100.5)
    assert s["mae"] == pytest.approx(-0.021) and s["ret_fill"] == pytest.approx(0.005)
    ev = ST.events(conn)
    assert [(e["from_state"], e["to_state"]) for e in ev] == [(None, ST.TRIGGERED), (ST.TRIGGERED, ST.TP_FILLED)]
    with pytest.raises(ST.TransitionError):                       # final
        ST.transition(conn, "IE00B4L5Y983", "2026-03-02", ST.EXPIRED, {})


def test_gap_fill_and_bars_before_the_trigger_are_ignored(conn):
    ST.record_trigger(conn, _ev())
    sig = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    b = _bars([[90, 120, 80, 100.0], [101.0, 101.4, 100.8, 101.2]], start="2026-03-02")   # first row = t0 itself
    assert ST.advance(conn, sig, b) == ST.TP_FILLED
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert s["gap_fill"] == 1 and s["fill_price"] == 101.0 and s["days_to_fill"] == 1 and s["mae"] == 0.0


def test_state_machine_expired_after_h_max(conn):
    ST.record_trigger(conn, _ev(), h_max=5)
    sig = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    rows = [[99.5, 100.3, 98.8, 99.0 + 0.1 * j] for j in range(6)]
    assert ST.advance(conn, sig, _bars(rows)) == ST.EXPIRED
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert s["expired_date"] == str(_bars(rows).index[4].date()) and s["mtm_return"] == pytest.approx(-0.006)
    assert s["mae"] == pytest.approx(-0.012) and s["fill_date"] is None


def test_degenerate_bar_keeps_the_signal_open_then_censors(conn):
    ST.record_trigger(conn, _ev(), h_max=3)
    sig = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    rows = [[99.5, 100.3, 98.8, 99.0], [np.nan] * 4, [100, 101, 99.9, 100.8]]
    assert ST.advance(conn, sig, _bars(rows)) == ST.TRIGGERED
    s = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")
    assert "2026-03-04" in s["data_issue"]
    # Yahoo fills the hole later: the path is read again from t0 + 1
    fixed = [[99.5, 100.3, 98.8, 99.0], [99.0, 100.2, 98.9, 99.6], [100, 101, 99.9, 100.8]]
    assert ST.advance(conn, s, _bars(fixed)) == ST.TP_FILLED
    assert ST.get_signal(conn, "IE00B4L5Y983", "2026-03-02")["data_issue"] is None
    ST.record_trigger(conn, _ev(session="2026-03-03"), h_max=3)
    s2 = ST.get_signal(conn, "IE00B4L5Y983", "2026-03-03")
    hole = [[99.5, 100.3, 98.8, 99.0], [np.nan] * 4] + [[99.5, 100.3, 98.8, 99.0]] * 6     # h_max + grace sessions
    assert ST.advance(conn, s2, _bars(hole, start="2026-03-04")) == ST.CENSORED


def test_event_log_is_append_only(conn):
    ST.record_trigger(conn, _ev())
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE signal_events SET to_state = 'X'")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM signal_events")


def test_state_check_constraint(conn):
    ST.record_trigger(conn, _ev())
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE scanner_signals SET state = 'BOUGHT'")


def test_database_path_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv(ST.DB_ENV, str(tmp_path / "x" / "e.db"))
    c = ST.connect()
    c.close()
    assert (tmp_path / "x" / "e.db").exists()
    assert ST.db_path("/a/b.db").name == "b.db"


# ── intraday archive ──────────────────────────────────────────────────────
def _intraday(n=4, session="2026-03-02", first="08:00"):
    idx = pd.DatetimeIndex(pd.date_range(f"{session} {first}", periods=n, freq="5min", tz="UTC"), name="bar_start")
    df = pd.DataFrame({"open": 10.0, "high": 10.2, "low": 9.9, "close": 10.1, "volume": 5.0}, index=idx)
    df["bar_end"] = idx + pd.Timedelta(minutes=5)
    df["source"] = "yahoo_multivenue"
    df["fetched_utc"] = pd.Timestamp("2026-03-02 12:00", tz="UTC")
    df["session"] = pd.Timestamp(session)
    df["minutes_to_close"] = 0.0
    return df


def test_intraday_archive_first_record_wins(conn):
    r = ST.archive_intraday(conn, "EUNL.DE", "5m", _intraday(4))
    assert r == {"ticker": "EUNL.DE", "interval": "5m", "offered": 4, "inserted": 4}
    again = _intraday(6)
    again["close"] = 11.0                                        # a later download of the same bars
    assert ST.archive_intraday(conn, "EUNL.DE", "5m", again)["inserted"] == 2
    df = ST.read_intraday(conn, "EUNL.DE", "5m")
    assert len(df) == 6 and df["close"].iloc[0] == 10.1 and df["close"].iloc[-1] == 11.0
    assert str(df.index.tz) == "UTC" and df["session"].iloc[0] == pd.Timestamp("2026-03-02")
    ST.archive_intraday(conn, "EUNL.DE", "5m", _intraday(2, session="2026-03-03"))
    assert len(ST.read_intraday(conn, "EUNL.DE", "5m", start="2026-03-03")) == 2
    st = ST.archive_status(conn)
    assert st == [{"ticker": "EUNL.DE", "interval": "5m", "bars": 8, "first_session": "2026-03-02",
                   "last_session": "2026-03-03", "sessions": 2}]
    assert ST.archive_intraday(conn, "EUNL.DE", "5m", _intraday(0))["inserted"] == 0


# ── monthly history ───────────────────────────────────────────────────────
def _adj(start="2024-01-02", end="2026-02-27"):
    sess = V.sessions(V.VENUES["XETRA"], start, end)
    n = len(sess)
    c = 100.0 * np.exp(0.08 * np.arange(n) / 252)
    return pd.Series(c, index=sess)


def test_monthly_rows_values():
    s = _adj()
    jan = s.index[(s.index >= "2026-01-01") & (s.index < "2026-02-01")]
    s.loc[jan[5]] = s.loc[jan[4]] * 0.95                         # one 5 % dip inside January 2026
    rows = ST.monthly_rows("EUNL.DE", s, isin="IE00B4L5Y983", venue="XETRA",
                           last_closed=pd.Timestamp("2026-02-27"))
    by = {r["month"]: r for r in rows}
    assert by["2024-01"]["ret_pct"] is None and by["2024-01"]["trend_r2"] is None      # < 252 sessions
    dec, jan_r = by["2025-12"], by["2026-01"]
    assert jan_r["close"] == pytest.approx(s[jan].iloc[-1])
    assert jan_r["ret_pct"] == pytest.approx(100 * (s[jan].iloc[-1] / dec["close"] - 1))
    assert jan_r["max_dd_pct"] == pytest.approx(5.0, abs=0.05)
    assert dec["max_dd_pct"] == pytest.approx(0.0, abs=1e-9)
    assert dec["trend_slope_ann"] == pytest.approx(0.08, rel=0.05)      # 0.08 per 252 sessions ~ per year
    assert dec["trend_r2"] > 0.99 and jan_r["n_sessions"] == len(jan)
    assert by["2026-02"]["complete"] == 1 and all(r["complete"] == 1 for r in rows)
    part = ST.monthly_rows("EUNL.DE", s.loc[: "2026-02-20"], last_closed=pd.Timestamp("2026-02-20"))
    assert part[-1]["month"] == "2026-02" and part[-1]["complete"] == 0


def test_monthly_upsert_and_export_csv_json(conn, tmp_path):
    rows = ST.monthly_rows("EUNL.DE", _adj(), isin="IE00B4L5Y983", venue="XETRA",
                           last_closed=pd.Timestamp("2026-02-27"), now="2026-03-01T00:00:00Z")
    assert ST.upsert_monthly(conn, rows) == len(rows)
    assert ST.upsert_monthly(conn, rows[-1:]) == 1                       # replace, not duplicate
    assert conn.execute("SELECT COUNT(*) FROM monthly_history").fetchone()[0] == len(rows)
    csv_text = ST.export_monthly(conn, "csv", tmp_path / "out" / "m.csv")
    back = pd.read_csv(tmp_path / "out" / "m.csv")
    assert csv_text.splitlines()[0] == ",".join(ST.MONTHLY_COLUMNS) and len(back) == len(rows)
    assert back["month"].iloc[-1] == "2026-02" and back["ticker"].unique().tolist() == ["EUNL.DE"]
    js = json.loads(ST.export_monthly(conn, "json", tmp_path / "m.json", tickers=["EUNL.DE"]))
    assert len(js) == len(rows) and set(js[0]) == set(ST.MONTHLY_COLUMNS)
    assert ST.export_monthly(conn, "json", tickers=["NOPE"]) == "[]\n"
    with pytest.raises(ValueError):
        ST.export_monthly(conn, "xml")
