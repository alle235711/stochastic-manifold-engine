"""agent.sniper.replay --data-source: the default stays yahoo through exactly
the code path of before (no fetcher passed, yf_fetcher default, signal bars
tagged "yahoo"); --data-source ibkr passes the IBKR archive fetcher reaching
back to --from minus 30 days. Zero network. Test 9 of the IBKR data
layer."""

import inspect
from datetime import datetime, timezone

import pytest

from agent.data import ibkr_archive
from agent.data.market_cache import yf_fetcher
from agent.sniper import replay
from ibkr_fakes import block_network

ARGS = ["--ticker", "aapl", "--from", "2026-07-01", "--to", "2026-10-09"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    block_network(monkeypatch)


@pytest.fixture
def captured(monkeypatch):
    calls = []

    def fake_run_replay(*args, **kw):
        calls.append((args, kw))
        return {"db": "/tmp/x.db", "sessions": 0}
    monkeypatch.setattr(replay, "run_replay", fake_run_replay)
    return calls


def test_default_is_yahoo_and_passes_no_fetcher(captured, capsys):
    assert replay.main(ARGS) == 0
    (args, kw), = captured
    assert args[:4][1:] == ("AAPL", "2026-07-01", "2026-10-09")
    assert "fetcher" not in kw and "data_source" not in kw
    assert '"data_source"' not in capsys.readouterr().out


def test_defaults_of_the_replay_functions_are_unchanged():
    sig = inspect.signature(replay.run_replay)
    assert sig.parameters["fetcher"].default is yf_fetcher
    assert sig.parameters["data_source"].default == "yahoo"
    assert inspect.signature(replay.load_history).parameters["fetcher"] \
        .default is yf_fetcher
    assert inspect.signature(replay.copy_signal_bars) \
        .parameters["source"].default == "yahoo"


def test_explicit_yahoo_is_the_same_call(captured):
    replay.main(ARGS)
    replay.main(ARGS + ["--data-source", "yahoo"])
    assert captured[0] == captured[1]


def test_ibkr_passes_the_archive_fetcher(captured, monkeypatch, capsys):
    seen = {}

    def fake_make(**kw):
        seen.update(kw)
        return "ibkr-fetcher"
    monkeypatch.setattr(ibkr_archive, "make_ibkr_fetcher", fake_make)
    assert replay.main(ARGS + ["--data-source", "ibkr"]) == 0
    (_, kw), = captured
    assert kw["fetcher"] == "ibkr-fetcher" and kw["data_source"] == "ibkr"
    assert seen["min_start"] == datetime(2026, 6, 1, tzinfo=timezone.utc)
    assert '"data_source": "ibkr"' in capsys.readouterr().out


def test_unknown_source_is_refused(captured):
    with pytest.raises(SystemExit):
        replay.main(ARGS + ["--data-source", "polygon"])
    assert captured == []


def test_copy_signal_bars_tags_the_source():
    import pandas as pd

    class Store:
        def bars(self, ticker, interval):
            idx = pd.DatetimeIndex([pd.Timestamp("2026-07-01 13:30",
                                                 tz="UTC")])
            return pd.DataFrame({"Open": [1.0], "High": [1.0],
                                 "Low": [1.0], "Close": [1.0],
                                 "Volume": [1.0],
                                 "bar_end": [idx[0] + pd.Timedelta("5min")]},
                                index=idx)

    class Sig:
        def put_bars(self, ticker, interval, df):
            self.df = df
            return len(df)
    s = Sig()
    replay.copy_signal_bars(Store(), s, "AAPL", "5m")
    assert set(s.df["source"]) == {"yahoo"}
    replay.copy_signal_bars(Store(), s, "AAPL", "5m", source="ibkr")
    assert set(s.df["source"]) == {"ibkr"}
