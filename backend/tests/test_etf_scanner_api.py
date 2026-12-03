"""routes/etf_scanner.py + etf_scanner/query.py: read-only views of the scanner database (SQLite mode=ro), the
fixed disclaimer in every JSON response (errors included), JSON without NaN, the levels of the active signals,
the outcome history and its summary, the monthly export as JSON and CSV, the offline universe, and a missing or
old database. tmp_path databases only; no network."""

import json
import sqlite3

import numpy as np
import pandas as pd
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from etf_scanner import query as Q
from etf_scanner import storage as ST
from etf_scanner import venues as V
from routes import etf_scanner as route


def no_nan(text):
    def bad(c):
        raise AssertionError(f"{c} in the JSON")
    return json.loads(text, parse_constant=bad)


def _ev(**kw):
    d = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "sector": "broad", "name": "World",
         "currency": "EUR", "session": "2026-09-01", "now_utc": "2026-09-01T15:10:00+00:00", "k": 3,
         "price": 96.0, "entry_price": 96.0, "peak_price": 100.0, "take_profit_price": 99.5,
         "stop_loss_price": 95.04, "tp_gap": 0.005, "sl_pct": 0.01, "stop_mode": "intrabar",
         "drawdown": 0.04, "range_pos": 0.1, "minutes_to_close": 20.0, "reasons": [], "triggered": True}
    d.update(kw)
    return d


def _bars(rows, start):
    idx = V.sessions(V.VENUES["XETRA"], start, "2026-12-31")[: len(rows)]
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx, dtype=float)
    df["dividend"] = 0.0
    return df


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = tmp_path / "etf.db"
    monkeypatch.setenv(ST.DB_ENV, str(p))
    c = ST.connect(p)
    ST.record_trigger(c, _ev())                                                     # stays open
    ST.record_trigger(c, _ev(session="2026-08-25", isin="IE00B5BMR087", ticker="SXR8.DE"))
    s = ST.get_signal(c, "IE00B5BMR087", "2026-08-25")
    ST.advance(c, s, _bars([[96.5, 97.0, 96.0, 96.8], [97.0, 99.7, 96.6, 99.4]], "2026-08-26"))   # TP day 2
    ST.record_trigger(c, _ev(session="2026-08-24", isin="IE00BK5BQT80", ticker="VWCE.DE"))
    s = ST.get_signal(c, "IE00BK5BQT80", "2026-08-24")
    ST.advance(c, s, _bars([[96.5, 99.9, 94.9, 98.0]], "2026-08-25"))             # both levels: SL (conservative)
    idx = V.sessions(V.VENUES["XETRA"], "2025-01-02", "2026-10-30")
    adj = pd.Series(np.linspace(80, 100, len(idx)), index=idx)
    ST.upsert_monthly(c, ST.monthly_rows("EUNL.DE", adj, isin="IE00B4L5Y983", venue="XETRA",
                                         last_closed=pd.Timestamp("2026-10-30")))
    c.commit()
    c.close()
    return p


@pytest.fixture
def client():
    api = APIRouter(prefix="/api")
    api.include_router(route.router)
    a = FastAPI()
    a.include_router(api)
    return TestClient(a)


def get(client, path, status=200, **params):
    r = client.get(path, params=params)
    assert r.status_code == status, r.text
    body = no_nan(r.text)
    assert body["disclaimer"] == Q.DISCLAIMER
    return body


def test_status_counts_and_defaults(db, client):
    b = get(client, "/api/etf-scanner/status")
    assert b["db"]["state"] == "ok" and b["db"]["schema_version"] == ST.SCHEMA_VERSION
    assert b["counts"][ST.TRIGGERED] == 1 and b["counts"][ST.TP_FILLED] == 1 and b["counts"][ST.SL_HIT] == 1
    assert b["last_trigger_date"] == "2026-09-01" and b["monthly"]["tickers"] == 1
    sc = b["scanner"]
    assert (sc["tp_gap"], sc["sl_pct"], sc["threshold"], sc["k"]) == (0.005, 0.01, 0.04, 3)
    assert "db" in b and str(db) not in json.dumps(b)                              # no absolute path served


def test_active_signals_carry_the_levels_and_the_expiry(db, client):
    b = get(client, "/api/etf-scanner/signals")
    assert b["n"] == 1
    s = b["signals"][0]
    assert (s["ticker"], s["state"]) == ("EUNL.DE", ST.TRIGGERED)
    assert (s["peak_price"], s["entry_price"], s["take_profit_price"], s["stop_loss_price"]) == \
        (100.0, 96.0, 99.5, 95.04)
    assert s["expected_gain_pct"] == pytest.approx(100 * (99.5 / 96 - 1))
    assert s["risk_pct"] == pytest.approx(1.0) and s["reward_risk"] == pytest.approx(s["expected_gain_pct"])
    assert s["expires_on"] == V.offset_session(V.VENUES["XETRA"], "2026-09-01", 20).date().isoformat()
    assert "payload" not in s
    assert get(client, "/api/etf-scanner/signals", ticker="SXR8.DE")["n"] == 0


def test_outcomes_history_and_summary(db, client):
    b = get(client, "/api/etf-scanner/outcomes")
    assert [o["state"] for o in b["outcomes"]] == [ST.TP_FILLED, ST.SL_HIT]          # newest trigger first
    tp, sl = b["outcomes"]
    assert (tp["exit_date"], tp["days_to_exit"], tp["exit_price"]) == ("2026-08-27", 2, 99.5)
    assert sl["both_touched_same_bar"] == 1 and sl["outcome_optimistic"] == ST.TP_FILLED
    sm = b["summary"]
    assert sm["n_closed"] == 2 and sm["pct_tp"] == 0.5 and sm["ambiguous"] == 1
    assert sm["mean_ret"] == pytest.approx(((99.5 / 96 - 1) - 0.01) / 2)
    assert sm["mean_ret_optimistic"] == pytest.approx(99.5 / 96 - 1)
    assert sm["median_days_to_tp"] == 2 and sm["profit_factor"] == pytest.approx((99.5 / 96 - 1) / 0.01)
    only = get(client, "/api/etf-scanner/outcomes", state="SL_HIT")
    assert [o["ticker"] for o in only["outcomes"]] == ["VWCE.DE"] and only["summary"]["n_closed"] == 2
    assert get(client, "/api/etf-scanner/outcomes", limit="1")["n"] == 1


def test_monthly_json_and_csv(db, client):
    b = get(client, "/api/etf-scanner/monthly")
    assert b["columns"] == ST.MONTHLY_COLUMNS and b["tickers"] == ["EUNL.DE"] and b["n"] == len(b["rows"]) > 12
    full = get(client, "/api/etf-scanner/monthly", complete_only="true")
    assert all(r["complete"] == 1 for r in full["rows"])
    assert get(client, "/api/etf-scanner/monthly", tickers="NOPE")["n"] == 0
    r = client.get("/api/etf-scanner/monthly", params={"format": "csv"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    lines = r.text.splitlines()
    assert lines[0] == ",".join(ST.MONTHLY_COLUMNS) and len(lines) == b["n"] + 1


def test_bad_parameters_are_422_with_the_disclaimer(db, client):
    for path, params in [("/api/etf-scanner/signals", {"limit": "x"}), ("/api/etf-scanner/signals", {"limit": "0"}),
                         ("/api/etf-scanner/signals", {"ticker": "bad ticker!"}),
                         ("/api/etf-scanner/outcomes", {"state": "PRE_CLOSE_TRIGGERED"}),
                         ("/api/etf-scanner/monthly", {"format": "xml"}),
                         ("/api/etf-scanner/monthly", {"tickers": "A,$$"})]:
        get(client, path, status=422, **params)


def test_the_api_never_writes(db, client):
    before = db.read_bytes()
    for path in ("status", "signals", "outcomes", "monthly"):
        get(client, f"/api/etf-scanner/{path}")
    assert db.read_bytes() == before
    conn, info = Q.open_ro(db)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM monthly_history")
    conn.close()


def test_missing_and_old_databases_give_empty_payloads(tmp_path, monkeypatch, client):
    monkeypatch.setenv(ST.DB_ENV, str(tmp_path / "none.db"))
    b = get(client, "/api/etf-scanner/status")
    assert b["db"]["state"] == "missing" and b["counts"][ST.TRIGGERED] == 0
    assert get(client, "/api/etf-scanner/signals")["signals"] == []
    assert get(client, "/api/etf-scanner/outcomes")["summary"]["n_closed"] == 0
    assert get(client, "/api/etf-scanner/monthly")["rows"] == []
    get(client, "/api/etf-scanner/monthly", status=404, format="csv")
    assert not (tmp_path / "none.db").exists()                                     # never created
    old = tmp_path / "old.db"
    raw = sqlite3.connect(old)
    raw.execute("CREATE TABLE scanner_signals (isin TEXT, trigger_date TEXT, state TEXT)")
    raw.commit()
    raw.close()
    monkeypatch.setenv(ST.DB_ENV, str(old))
    assert get(client, "/api/etf-scanner/status")["db"]["state"] == "schema_old"
    assert get(client, "/api/etf-scanner/signals")["n"] == 0


def test_universe_is_offline_and_drops_leveraged_and_duplicates(client):
    b = get(client, "/api/etf-scanner/universe")
    tickers = {f["ticker"] for f in b["funds"]}
    dropped = {d["ticker"]: d["reason"] for d in b["dropped"]}
    assert b["n_funds"] == len(b["funds"]) and b["n_listings"] > b["n_funds"]
    assert {"LQQ.PA", "TQQQ", "XSPS.L"} <= set(dropped) and dropped["TQQQ"] == "leveraged_or_inverse"
    assert "DFNS.MI" in dropped and "DFEN.DE" in tickers
    assert {"defense", "small_cap", "emerging_markets"} <= set(b["by_sector"])


def test_expiry_is_null_without_the_calendar_extra(db, client, monkeypatch):
    def no_calendar(*a, **k):
        raise ImportError("exchange_calendars")
    monkeypatch.setattr(V, "offset_session", no_calendar)
    s = get(client, "/api/etf-scanner/signals")["signals"][0]
    assert s["expires_on"] is None and s["take_profit_price"] == 99.5
