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
    # peak 100, entry 96 (drop 4 %): TP = 100 * 0.995 = 99.5 (+3.65 %), SL = 96 * 0.99 = 95.04
    d = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "sector": "broad", "name": "World",
         "currency": "EUR", "session": "2026-03-02", "now_utc": "2026-03-02T16:10:00+00:00", "k": 3,
         "price": 96.0, "entry_price": 96.0, "peak_price": 100.0, "take_profit_price": 99.5,
         "stop_loss_price": 95.04, "expected_gain_pct": 100 * (99.5 / 96 - 1), "tp_gap": 0.005, "sl_pct": 0.01,
         "stop_mode": "intrabar", "drawdown": 0.04, "range_pos": 0.1, "minutes_to_close": 20.0,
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


def _sig(conn, day="2026-03-02"):
    return ST.get_signal(conn, "IE00B4L5Y983", day)


def test_record_trigger_is_idempotent_per_isin_and_day_and_stores_the_levels(conn):
    assert ST.record_trigger(conn, _ev()) is True
    assert ST.record_trigger(conn, _ev(entry_price=95.9, ticker="SWDA.MI")) is False   # same ISIN/day
    s = _sig(conn)
    assert s["state"] == ST.TRIGGERED and s["ticker"] == "EUNL.DE"
    assert (s["peak_price"], s["entry_price"], s["take_profit_price"]) == (100.0, 96.0, 99.5)
    assert s["stop_loss_price"] == pytest.approx(95.04) and s["expected_gain_pct"] == pytest.approx(3.6458, abs=1e-4)
    assert (s["tp_gap"], s["sl_pct"], s["stop_mode"]) == (0.005, 0.01, "intrabar")
    assert json.loads(s["payload"])["drawdown"] == 0.04
    assert ST.record_trigger(conn, _ev(session="2026-03-03", expected_gain_pct=None)) is True
    assert _sig(conn, "2026-03-03")["expected_gain_pct"] == pytest.approx(100 * (99.5 / 96 - 1))
    assert len(ST.list_signals(conn)) == 2 and len(ST.events(conn)) == 2
    assert [r["trigger_date"] for r in ST.list_signals(conn, newest_first=True, limit=1)] == ["2026-03-03"]
    assert set(ST.SIGNAL_COLUMNS) == set(s)


def test_record_trigger_refuses_a_non_signal_or_incoherent_levels(conn):
    with pytest.raises(ValueError):
        ST.record_trigger(conn, _ev(reasons=["drop_below_threshold"], triggered=False))
    with pytest.raises(ValueError):
        ST.record_trigger(conn, _ev(entry_price=None, price=None))
    with pytest.raises(ValueError):
        ST.record_trigger(conn, _ev(stop_loss_price=96.5))                # stop above the entry
    with pytest.raises(ValueError):
        ST.record_trigger(conn, _ev(take_profit_price=95.5))              # target below the entry
    with pytest.raises(ValueError):
        ST.record_trigger(conn, _ev(stop_mode="trailing"))
    assert ST.list_signals(conn) == []
    ST.record_trigger(conn, _ev())
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE scanner_signals SET stop_mode = 'trailing'")


def test_state_machine_triggered_to_tp_filled(conn):
    ST.record_trigger(conn, _ev())
    b = _bars([[96.2, 97.5, 95.5, 97.0], [97.0, 98.4, 96.1, 98.0]])
    assert ST.advance(conn, _sig(conn), b, now="2026-03-04T18:00:00Z") == ST.TRIGGERED   # no exit yet
    s = _sig(conn)
    assert s["bars_seen"] == 2 and s["mae"] == pytest.approx(95.5 / 96 - 1) and s["exit_date"] is None
    b = _bars([[96.2, 97.5, 95.5, 97.0], [97.0, 98.4, 96.1, 98.0], [98.0, 99.8, 97.9, 99.6]])
    assert ST.advance(conn, s, b, now="2026-03-05T18:00:00Z") == ST.TP_FILLED
    s = _sig(conn)
    assert (s["exit_date"], s["days_to_exit"], s["gap_exit"], s["exit_price"]) == ("2026-03-05", 3, 0, 99.5)
    assert s["ret"] == pytest.approx(99.5 / 96 - 1) and s["outcome_optimistic"] == ST.TP_FILLED
    assert s["both_touched_same_bar"] == 0 and s["mae"] == pytest.approx(95.5 / 96 - 1)
    ev = ST.events(conn)
    assert [(e["from_state"], e["to_state"]) for e in ev] == [(None, ST.TRIGGERED), (ST.TRIGGERED, ST.TP_FILLED)]
    with pytest.raises(ST.TransitionError):                       # final
        ST.transition(conn, "IE00B4L5Y983", "2026-03-02", ST.SL_HIT, {})


def test_stop_loss_intrabar_and_gap_down(conn):
    ST.record_trigger(conn, _ev())
    assert ST.advance(conn, _sig(conn), _bars([[96.3, 96.9, 95.8, 96.5], [96.0, 96.4, 94.8, 95.2]])) == ST.SL_HIT
    s = _sig(conn)
    assert (s["exit_date"], s["days_to_exit"], s["gap_exit"]) == ("2026-03-04", 2, 0)
    assert s["exit_price"] == pytest.approx(95.04) and s["ret"] == pytest.approx(-0.01)
    assert s["outcome_optimistic"] == ST.SL_HIT and s["mae"] == pytest.approx(-0.01)
    ST.record_trigger(conn, _ev(session="2026-03-03"))
    assert ST.advance(conn, _sig(conn, "2026-03-03"), _bars([[94.0, 95.6, 93.5, 95.4]], start="2026-03-04")) \
        == ST.SL_HIT
    s = _sig(conn, "2026-03-03")
    assert s["gap_exit"] == 1 and s["exit_price"] == 94.0 and s["ret"] == pytest.approx(94 / 96 - 1)


def test_both_levels_in_one_bar_is_a_conservative_sl_with_the_optimistic_column(conn):
    ST.record_trigger(conn, _ev())
    assert ST.advance(conn, _sig(conn), _bars([[96.5, 99.9, 94.9, 98.0]])) == ST.SL_HIT
    s = _sig(conn)
    assert s["both_touched_same_bar"] == 1 and s["outcome_optimistic"] == ST.TP_FILLED
    assert s["ret"] == pytest.approx(-0.01) and s["ret_optimistic"] == pytest.approx(99.5 / 96 - 1)


def test_stop_on_close_ignores_an_intraday_low(conn):
    ST.record_trigger(conn, _ev(stop_mode="close"))
    b = _bars([[96.5, 99.9, 94.9, 98.0]])                        # low under the stop, close above it, TP touched
    assert ST.advance(conn, _sig(conn), b) == ST.TP_FILLED
    s = _sig(conn)
    assert s["both_touched_same_bar"] == 0 and s["mae"] == pytest.approx(94.9 / 96 - 1)
    ST.record_trigger(conn, _ev(session="2026-03-03", stop_mode="close"))
    b = _bars([[95.5, 96.0, 94.0, 95.6], [95.5, 95.8, 94.2, 94.5]], start="2026-03-04")
    assert ST.advance(conn, _sig(conn, "2026-03-03"), b) == ST.SL_HIT
    s = _sig(conn, "2026-03-03")
    assert s["days_to_exit"] == 2 and s["exit_price"] == 94.5 and s["ret"] == pytest.approx(94.5 / 96 - 1)


def test_gap_fill_and_bars_before_the_trigger_are_ignored(conn):
    ST.record_trigger(conn, _ev())
    b = _bars([[90, 120, 80, 100.0], [100.0, 100.4, 99.8, 100.2]], start="2026-03-02")   # first row = t0 itself
    assert ST.advance(conn, _sig(conn), b) == ST.TP_FILLED
    s = _sig(conn)
    assert s["gap_exit"] == 1 and s["exit_price"] == 100.0 and s["days_to_exit"] == 1 and s["mae"] == 0.0


def test_state_machine_expired_after_h_max(conn):
    ST.record_trigger(conn, _ev(), h_max=5)
    rows = [[96.0, 96.8, 95.3, 96.0 + 0.1 * j] for j in range(6)]
    assert ST.advance(conn, _sig(conn), _bars(rows)) == ST.EXPIRED
    s = _sig(conn)
    assert s["exit_date"] == str(_bars(rows).index[4].date()) and s["days_to_exit"] == 5
    assert s["exit_price"] == pytest.approx(96.4) and s["ret"] == pytest.approx(96.4 / 96 - 1)
    assert s["mae"] == pytest.approx(95.3 / 96 - 1) and s["outcome_optimistic"] == ST.EXPIRED


def test_degenerate_bar_keeps_the_signal_open_then_censors(conn):
    ST.record_trigger(conn, _ev(), h_max=3)
    rows = [[96.0, 96.8, 95.3, 96.0], [np.nan] * 4, [97, 99.9, 96.9, 99.6]]
    assert ST.advance(conn, _sig(conn), _bars(rows)) == ST.TRIGGERED
    s = _sig(conn)
    assert "2026-03-04" in s["data_issue"]
    # Yahoo fills the hole later: the path is read again from t0 + 1
    fixed = [[96.0, 96.8, 95.3, 96.0], [96.0, 97.2, 95.9, 97.0], [97, 99.9, 96.9, 99.6]]
    assert ST.advance(conn, s, _bars(fixed)) == ST.TP_FILLED
    assert _sig(conn)["data_issue"] is None
    ST.record_trigger(conn, _ev(session="2026-03-03"), h_max=3)
    hole = [[96.0, 96.8, 95.3, 96.0], [np.nan] * 4] + [[96.0, 96.8, 95.3, 96.0]] * 6     # h_max + grace sessions
    assert ST.advance(conn, _sig(conn, "2026-03-03"), _bars(hole, start="2026-03-04")) == ST.CENSORED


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


V1_SIGNALS = """CREATE TABLE scanner_signals (
    isin TEXT NOT NULL, trigger_date TEXT NOT NULL, ticker TEXT NOT NULL, venue TEXT NOT NULL, sector TEXT,
    name TEXT, currency TEXT, k INTEGER, delta REAL NOT NULL, h_max INTEGER NOT NULL, triggered_utc TEXT NOT NULL,
    minutes_to_close REAL, drawdown REAL, range_pos REAL, entry_price REAL NOT NULL,
    target_price_05pct REAL NOT NULL, state TEXT NOT NULL, fill_date TEXT, updated_utc TEXT NOT NULL,
    payload TEXT, PRIMARY KEY (isin, trigger_date));"""


def test_a_schema_0_database_is_migrated_and_the_old_rows_kept(tmp_path):
    p = tmp_path / "old.db"
    raw = sqlite3.connect(p)
    raw.executescript(V1_SIGNALS)
    raw.execute("INSERT INTO scanner_signals VALUES ('IE00B4L5Y983', '2026-02-02', 'EUNL.DE', 'XETRA', NULL, NULL, "
                "'EUR', 3, 0.005, 20, 't', 20, 0.045, 0.1, 100, 100.5, 'TP_FILLED', '2026-02-03', 't', '{}')")
    raw.commit()
    raw.close()
    c = ST.connect(p)
    assert c.execute("PRAGMA user_version").fetchone()[0] == ST.SCHEMA_VERSION
    assert c.execute("SELECT COUNT(*) FROM scanner_signals_v1").fetchone()[0] == 1
    assert ST.list_signals(c) == [] and ST.record_trigger(c, _ev()) is True
    c.commit()
    c.close()
    c = ST.connect(p)                                             # idempotent
    assert ST.migrate(c) == {"from": ST.SCHEMA_VERSION, "to": ST.SCHEMA_VERSION, "legacy_rows": None}
    assert len(ST.list_signals(c)) == 1
    c.execute(f"PRAGMA user_version = {ST.SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError):
        ST.migrate(c)
    c.close()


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
