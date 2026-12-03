"""CLI of the ETF pre-close scanner: scan -> store -> notify, track, record, monthly, loop, notifiers and the
`python -m backend.etf_scanner.runner` entry point. Fake sources, tmp_path databases; no network, no e-mail."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from etf_scanner import bars as B
from etf_scanner import runner as RN
from etf_scanner import storage as ST
from etf_scanner import venues as V

NOW = pd.Timestamp("2026-03-02 16:10", tz="UTC")
LISTING = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "currency": "EUR", "sector": "broad",
           "name": "World", "role": "tradable"}


def _daily(last_session="2026-02-27", last=(100.0, 100.4, 100.2)):
    sess = V.sessions(V.VENUES["XETRA"], "2024-11-01", last_session)
    n = len(sess)
    c = 100.0 * np.exp(0.10 * (np.arange(n) - n + 1) / 252 + np.random.default_rng(0).normal(0, 0.002, n))
    c[-3:] = last
    raw = pd.DataFrame({"open": c, "high": c * 1.004, "low": c * 0.996, "close": c, "volume": 1e4,
                        "dividend": 0.0, "adj_close": c, "stale": False, "open_ok": True}, index=sess)
    return raw, raw.drop(columns=["dividend", "adj_close"])


def _intraday(prices, session="2026-03-02"):
    starts = pd.date_range(f"{session} 08:00", periods=len(prices), freq="5min", tz="UTC")
    p = np.asarray(prices, dtype=float)
    o = np.r_[p[0], p[:-1]]
    df = pd.DataFrame({"open": o, "high": np.maximum(o, p), "low": np.minimum(o, p), "close": p, "volume": 1.0},
                      index=pd.DatetimeIndex(starts, name="bar_start"))
    df["bar_end"] = df.index + pd.Timedelta(minutes=5)
    df["source"], df["fetched_utc"], df["session"], df["minutes_to_close"] = "t", NOW, pd.Timestamp(session), 0.0
    return df


class FakeSource:
    def __init__(self, daily=None, intraday=None, after=None):
        self._daily = daily or {}
        self._intraday = intraday or {}
        self.after = after                    # daily raw bars after the trigger (for track)
        self.calls = []

    def daily(self, tickers, start, end, adjusted):
        self.calls.append(("daily", tuple(tickers), str(pd.Timestamp(start).date()), str(pd.Timestamp(end).date())))
        frames = {}
        for t in tickers:
            if self.after is not None and not adjusted:
                frames[t] = self.after
            elif t in self._daily:
                frames[t] = self._daily[t][1 if adjusted else 0]
        return B.DailyResult(frames, {}, [t for t in tickers if t not in frames])

    def bars(self, ticker, interval, lookback_days, now=None):
        self.calls.append(("bars", ticker, interval))
        return self._intraday[ticker]


class ListNotifier:
    name = "list"

    def __init__(self):
        self.items = []

    def send(self, items):
        self.items.extend(items)


class BrokenNotifier:
    name = "broken"

    def send(self, items):
        raise OSError("smtp down")


def _scan(conn, notifiers, dry_run=False):
    src = FakeSource({"EUNL.DE": _daily()}, {"EUNL.DE": _intraday(np.linspace(100, 95.5, 97))})
    cat = pd.DataFrame([LISTING])
    return RN.cmd_scan(cat, cat, src, conn, notifiers, now=NOW, dry_run=dry_run, log=lambda s: None)


def test_scan_stores_and_notifies_once(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    n = ListNotifier()
    out = _scan(conn, [n, BrokenNotifier()])
    assert len(out["new"]) == 1 and out["notify"] == {"list": "ok", "broken": "OSError"}
    item = n.items[0]
    assert set(item) >= {"ticker", "isin", "venue", "sector", "drawdown_pct", "price", "peak_price", "entry_price",
                         "take_profit_price", "stop_loss_price", "expected_gain_pct", "minutes_to_close"}
    assert item["take_profit_price"] == pytest.approx(100.4 * 0.995) and item["minutes_to_close"] == 20.0
    assert item["stop_loss_price"] == pytest.approx(95.5 * 0.97) and item["peak_price"] == pytest.approx(100.4)
    s = ST.list_signals(conn)
    assert len(s) == 1 and s[0]["state"] == ST.TRIGGERED and s[0]["trigger_date"] == "2026-03-02"
    assert s[0]["take_profit_price"] == pytest.approx(99.898) and s[0]["stop_loss_price"] == pytest.approx(95.5 * 0.97)
    again = _scan(conn, [n])                           # next scan of the same window
    assert again["new"] == [] and len(n.items) == 1 and len(ST.list_signals(conn)) == 1


def test_scan_dry_run_writes_nothing(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    n = ListNotifier()
    out = _scan(conn, [n], dry_run=True)
    assert len(out["new"]) == 1 and ST.list_signals(conn) == []


def test_track_moves_the_signal_on_closed_bars(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    _scan(conn, [])
    sess = V.sessions(V.VENUES["XETRA"], "2026-03-02", "2026-03-06")
    after = pd.DataFrame({"open": [95.5, 95.4, 97.0, 99.0, 99.5], "high": [95.9, 96.8, 99.95, 99.6, 99.9],
                          "low": [95.0, 94.9, 96.9, 98.9, 99.1], "close": [95.5, 96.7, 99.5, 99.4, 99.6],
                          "dividend": 0.0}, index=sess)
    src = FakeSource(after=after)
    out = RN.cmd_track(conn, src, now="2026-03-05T18:00:00Z", log=lambda s: None)   # 03-03 .. 03-05 closed
    assert out["states"] == {ST.TP_FILLED: 1}                     # TP = 100.4 * 0.995 = 99.898
    s = ST.list_signals(conn)[0]
    assert s["exit_date"] == "2026-03-04" and s["days_to_exit"] == 2 and s["mae"] == pytest.approx(94.9 / 95.5 - 1)
    assert s["exit_price"] == pytest.approx(99.898) and s["ret"] == pytest.approx(99.898 / 95.5 - 1)
    assert src.calls[0][2:] == ("2026-03-02", "2026-03-06")                  # end exclusive = last closed + 1 day
    assert RN.cmd_track(conn, src, now="2026-03-06T18:00:00Z", log=lambda s: None)["open"] == 0


def test_track_before_the_next_session_does_nothing(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    _scan(conn, [])
    src = FakeSource()
    out = RN.cmd_track(conn, src, now="2026-03-02T18:00:00Z", log=lambda s: None)
    assert out == {"open": 1, "states": {}, "errors": {}} and src.calls == []


def test_record_and_monthly_and_export(tmp_path):
    conn = ST.connect(tmp_path / "e.db")
    src = FakeSource({"EUNL.DE": _daily()}, {"EUNL.DE": _intraday(np.linspace(100, 99, 10))})
    rec = RN.cmd_record(conn, src, ["EUNL.DE"], ("5m",), now=NOW, log=lambda s: None)
    assert rec[0]["inserted"] == 10
    assert RN.cmd_record(conn, src, ["EUNL.DE"], ("5m",), now=NOW, log=lambda s: None)[0]["inserted"] == 0
    m = RN.cmd_monthly(conn, src, pd.DataFrame([LISTING]), now="2026-03-02T18:00:00Z", log=lambda s: None)
    assert m["rows"] > 10 and m["errors"] == {}
    assert RN.main(["--db", str(tmp_path / "e.db"), "export-monthly", "--format", "json", "--out",
                    str(tmp_path / "m.json")]) == 0
    rows = json.loads((tmp_path / "m.json").read_text())
    assert rows[-1]["month"] == "2026-02" and rows[-1]["complete"] == 1 and rows[0]["ticker"] == "EUNL.DE"


def test_loop_scans_in_the_window_tracks_and_records():
    times = iter(pd.to_datetime(["2026-03-02 12:00", "2026-03-02 16:05", "2026-03-02 16:10", "2026-03-02 16:40",
                                 "2026-03-02 20:40", "2026-03-02 21:30"], utc=True))
    calls, sleeps = [], []
    RN.cmd_loop(lambda t: calls.append(("scan", t)), lambda t: calls.append(("track", t)),
                lambda t: calls.append(("record", t)), clock=lambda: next(times), sleep=sleeps.append,
                max_iterations=6, log=lambda s: None)
    kinds = [c[0] for c in calls]
    # 12:00 track; 16:05/16:10 Europe in window; 16:40 track (next window New York today: no record);
    # 20:40 New York in window; 21:30 track + record (the next window is tomorrow)
    assert kinds == ["track", "scan", "scan", "track", "scan", "track", "record"]
    assert sleeps[0] == pytest.approx(3600.0)               # capped by track_every_min
    assert sleeps[1] == 300.0                               # every 5 minutes in the window


def test_email_notifier_needs_the_variables_and_never_shows_the_password():
    with pytest.raises(RN.NotifierConfigError) as e:
        RN.EmailNotifier(env={"EMAIL_SENDER": "a@example.org"})
    assert "EMAIL_PASSWORD" in str(e.value) and "a@example.org" not in str(e.value)
    sent = {}

    class FakeSMTP:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, u, p):
            sent["login"] = (u, p)

        def send_message(self, m):
            sent["msg"] = m

    env = {"EMAIL_SENDER": "a@example.org", "EMAIL_PASSWORD": "s3cret", "EMAIL_RECIPIENT": "b@example.org"}
    em = RN.EmailNotifier(env=env, smtp_factory=FakeSMTP)
    item = {"ticker": "EUNL.DE", "isin": "IE00B4L5Y983", "venue": "XETRA", "sector": "broad", "drawdown_pct": 4.88,
            "price": 95.5, "currency": "EUR", "peak_price": 100.4, "entry_price": 95.5, "take_profit_price": 99.898,
            "stop_loss_price": 94.545, "expected_gain_pct": 4.605, "tp_gap_pct": 0.5, "sl_pct": 1.0,
            "stop_mode": "intrabar", "minutes_to_close": 20.0, "price_age_min": 5.0, "k": 3}
    em.send([item])
    body = sent["msg"].get_content()
    assert "EUNL.DE" in body and "99.8980" in body and "94.5450" in body and "nessun ordine" in body
    assert "s3cret" not in body
    assert sent["login"] == ("a@example.org", "s3cret") and sent["msg"]["To"] == "b@example.org"
    em.send([])                                              # nothing to send: no connection


def test_jsonl_notifier_appends(tmp_path):
    j = RN.JsonlNotifier(tmp_path / "n" / "x.jsonl")
    j.send([{"ticker": "A"}])
    j.send([{"ticker": "B"}])
    lines = (tmp_path / "n" / "x.jsonl").read_text().splitlines()
    assert [json.loads(x)["ticker"] for x in lines] == ["A", "B"]
    with pytest.raises(ValueError):
        RN.build_notifiers(["telegram"])


def test_scanner_modules_never_import_the_screener_or_the_alerts():
    import ast
    pkg = Path(RN.__file__).parent
    for f in ("runner.py", "storage.py", "preclose_scanner.py", "hitting.py"):
        tree = ast.parse((pkg / f).read_text())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not any(m.split(".")[0] in ("automation", "alerts", "execution") or "ib_insync" in m for m in mods), f


def test_module_entry_point_from_the_repo_root(tmp_path):
    repo = Path(__file__).resolve().parents[2]
    r = subprocess.run([sys.executable, "-m", "backend.etf_scanner.runner", "--db", str(tmp_path / "e.db"), "status"],
                       cwd=repo, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    st = json.loads(r.stdout)
    assert st["signals"] == {} and st["monthly_rows"] == 0
