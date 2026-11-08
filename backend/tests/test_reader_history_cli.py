"""python -m reader.history: argument handling, plans and the offline paths (no network)."""
# flake8: noqa: E501
import json

import pandas as pd
import pytest

from reader.archiver.store import NewsStore
from reader.history import __main__ as cli
from reader.history import prices as P
from reader_e0_helpers import TICKERS, build_news, build_prices
from reader_helpers import KEY, SECRET


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("READER_NEWS_DB", str(tmp_path / "news.db"))
    monkeypatch.setenv("READER_PRICES_DB", str(tmp_path / "prices.db"))
    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET_KEY", raising=False)
    return tmp_path


def run(env, *argv):
    return cli.main(["--history-dir", str(env / "hist"), *argv])


def lists_dir(tmp_path):
    d = tmp_path / "lists"
    d.mkdir()
    for idx, rows in {"sp500": TICKERS[:12], "ndx": TICKERS[10:14], "sp400": TICKERS[14:19], "sp600": TICKERS[19:]}.items():
        (d / f"{idx}.csv").write_text("ticker,company\n" + "".join(f"{t},Company {t}\n" for t in rows))
    return d


def test_news_dry_run_reports_the_plan_without_network_or_keys(env, capsys):
    NewsStore(env / "news.db").close()
    assert run(env, "news", "--from", "2025-07-01", "--to", "2025-07-31", "--dry-run") == 0
    err = capsys.readouterr().err
    assert "31 chunk(s)" in err and "0 already done" in err and "31 to load" in err


def test_news_without_keys_stops_with_a_clear_message(env, capsys):
    assert run(env, "news", "--from", "2025-07-01", "--to", "2025-07-02") == 2
    assert "ALPACA_API_KEY_ID" in capsys.readouterr().err


def test_news_rejects_an_inverted_range(env, capsys):
    assert run(env, "news", "--from", "2025-07-05", "--to", "2025-07-01", "--dry-run") == 2


def test_universe_build_from_csv_lists_writes_immutable_flagged_snapshots(env, capsys):
    d = lists_dir(env)
    assert run(env, "universe", "build", "--months", "2025-06..2025-07", "--lists-dir", str(d)) == 0
    snaps = sorted(p.name for p in (env / "hist" / "universe").glob("*.json"))
    assert snaps == ["2025-06.json", "2025-07.json"]
    js = json.loads((env / "hist" / "universe" / "2025-07.json").read_text())
    assert js["survivorship_bias"] is True and js["n"] == len(TICKERS) and js["source"].startswith("current_lists_csv")
    assert "WARNING" in capsys.readouterr().err
    assert run(env, "universe", "build", "--month", "2025-07", "--lists-dir", str(d)) == 0       # same content: fine
    (d / "sp600.csv").write_text("ticker,company\nNEW,New Co\n")
    with pytest.raises(Exception, match="immutable"):
        run(env, "universe", "build", "--month", "2025-07", "--lists-dir", str(d))


def test_prices_loads_into_a_database_bound_to_one_source(env, monkeypatch, capsys):
    d = lists_dir(env)
    run(env, "universe", "build", "--month", "2025-07", "--lists-dir", str(d))
    calls = []

    def fake_fetch(symbols, start, end):
        calls.append((list(symbols), start, end))
        idx = pd.bdate_range(start, end)
        df = pd.DataFrame({"open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 1e6}, index=idx)
        return {s: P.SymbolData(bars=df) for s in symbols if s != "T05"}
    monkeypatch.setattr(P, "fetch_yfinance", fake_fetch)
    assert run(env, "prices", "--from", "2025-07-01", "--to", "2025-07-31") == 0
    assert calls[0][1] == "2025-02-01" and calls[0][2] == "2025-08-14"                    # 150 days back, 14 forward
    assert sum(len(c[0]) for c in calls) == len(TICKERS)
    assert "T05" in capsys.readouterr().err
    n = len(calls)
    assert run(env, "prices", "--from", "2025-07-01", "--to", "2025-07-31") == 0
    assert len(calls) == n                                                                   # resumable: nothing refetched
    monkeypatch.setenv("ALPACA_API_KEY_ID", KEY)
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", SECRET)
    assert run(env, "prices", "--source", "alpaca", "--from", "2025-07-01", "--to", "2025-07-31") == 2     # mixing refused


def test_prices_without_a_universe_or_symbols_explains_what_to_do(env, capsys):
    assert run(env, "prices", "--from", "2025-07-01", "--to", "2025-07-31") == 2
    assert "universe build" in capsys.readouterr().err


def test_prices_probe_writes_nothing(env, monkeypatch, capsys):
    monkeypatch.setattr(P, "fetch_yfinance", lambda s, a, b: {"AAPL": P.SymbolData(
        bars=pd.DataFrame({"open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}, index=pd.bdate_range(a, b)))})
    assert run(env, "prices", "--probe", "--symbols", "AAPL,GONE", "--from", "2025-07-01", "--to", "2025-07-10") == 0
    err = capsys.readouterr().err
    assert "AAPL: 8 bars" in err and "GONE: 0 bars" in err and "ABSENT" in err
    assert not (env / "prices.db").exists()


def test_universe_filter_and_coverage_and_status_end_to_end(env, capsys):
    build_news(env / "news.db")
    build_prices(env / "prices.db")
    d = lists_dir(env)
    run(env, "universe", "build", "--month", "2025-07", "--lists-dir", str(d))
    assert run(env, "universe", "filter", "--month", "2025-07") == 0
    filt = json.loads((env / "hist" / "universe" / "2025-07.filtered.json").read_text())
    assert filt["n_before_filters"] == len(TICKERS) and filt["n"] > 0 and filt["first_session"] == "2025-07-01"
    assert run(env, "coverage", "--from-month", "2025-07", "--through-month", "2025-07", "--universe-month", "2025-07",
               "--out", str(env / "cov")) == 0
    assert (env / "cov" / "coverage_2025-07_2025-07.csv").exists()
    out = capsys.readouterr().out
    assert "News coverage" in out and "Z1-Z3" in out
    assert run(env, "status") == 0
    err = capsys.readouterr().err
    assert "historical_rest" in err and "source=yfinance" in err and "2025-07" in err
