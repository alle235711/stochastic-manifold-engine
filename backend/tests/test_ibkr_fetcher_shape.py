"""ibkr_fetcher / make_ibkr_fetcher have the shape of yf.download(
group_by="ticker", auto_adjust=True): MultiIndex (ticker, field) columns
with Open/High/Low/Close/Volume, tz-aware UTC intraday index, naive daily
dates, and they feed agent.data.market_cache.fetch_with_retry and the
Sniper's bar normalisation unchanged. Missing ranges are pulled first.
Zero network. Test 8 of the IBKR data layer."""

import contextlib
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from agent.data.ibkr_archive import IbkrArchive, Pacer, make_ibkr_fetcher
from agent.data.market_cache import _split, fetch_with_retry
from ibkr_fakes import FakeIB, block_network
from sniper_helpers import fake_fetcher
from test_ibkr_archive import FakeTime, grid_history

UTC = timezone.utc
NOW = datetime(2026, 2, 10, 12, 0, tzinfo=UTC)
FIELDS = ["Open", "High", "Low", "Close", "Volume"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    block_network(monkeypatch)


@pytest.fixture
def setup(tmp_path):
    archive = IbkrArchive(tmp_path / "bars.db")
    ib = FakeIB(history=grid_history(datetime(2025, 1, 1, tzinfo=UTC)))
    opened = []

    @contextlib.contextmanager
    def connect(cid):
        opened.append(cid)
        yield ib
    ft = FakeTime()
    fetch = make_ibkr_fetcher(archive=archive, connect=connect,
                              pacer=Pacer(clock=ft.clock, sleep=ft.sleep),
                              clock=lambda: NOW,
                              puller_kw={"sleep": ft.sleep,
                                         "contract_factory": lambda s: s})
    yield fetch, archive, ib, opened
    archive.close()


def test_multi_ticker_frame_has_the_yf_shape(setup):
    fetch, _, ib, opened = setup
    df = fetch(["AAPL", "MSFT"], period="20d", interval="5m",
               auto_adjust=True, progress=False, threads=True,
               group_by="ticker")
    assert opened == [55] and ib.hist_requests
    assert isinstance(df.columns, pd.MultiIndex)
    assert list(df.columns.get_level_values(0).unique()) == ["AAPL", "MSFT"]
    for t in ("AAPL", "MSFT"):
        assert list(df[t].columns) == FIELDS
    assert str(df.index.tz) == "UTC" and df.index.is_monotonic_increasing
    assert df.attrs["source"] == "ibkr" and df.attrs["adjustment"] == \
        "splits"
    # same structure as the yf.download stand-in of the test suite
    ref = fake_fetcher({t: df[t] for t in ("AAPL", "MSFT")})(
        ["AAPL", "MSFT"])
    assert ref.columns.nlevels == df.columns.nlevels == 2
    assert list(ref.columns) == list(df.columns)


def test_fetch_with_retry_and_sniper_normalisation_accept_it(setup):
    fetch, *_ = setup
    got, missing = fetch_with_retry(fetch, ["AAPL", "MSFT"], period="20d",
                                    interval="5m", sleep=lambda s: None)
    assert missing == [] and set(got) == {"AAPL", "MSFT"}
    assert list(got["AAPL"].columns) == FIELDS
    from agent.sniper.data import to_bars
    bars = to_bars(got["AAPL"], 5)
    assert not bars.empty and "bar_end" in bars.columns
    assert (bars["bar_end"] - bars.index == pd.Timedelta(minutes=5)).all()


def test_single_ticker_and_split(setup):
    fetch, *_ = setup
    df = fetch(["AAPL"], period="5d", interval="5m")
    assert set(_split(df, ["AAPL"])) == {"AAPL"}


def test_daily_index_is_naive_dates(tmp_path):
    archive = IbkrArchive(tmp_path / "d.db")
    from ibkr_fakes import bar
    days = [datetime(2026, 1, d).date() for d in (5, 6, 7, 8, 9)]
    ib = FakeIB(history=lambda kw: [bar(d, 100 + i)
                                    for i, d in enumerate(days)])

    @contextlib.contextmanager
    def connect(cid):
        yield ib
    ft = FakeTime()
    fetch = make_ibkr_fetcher(archive=archive, connect=connect,
                              pacer=Pacer(clock=ft.clock, sleep=ft.sleep),
                              clock=lambda: NOW,
                              puller_kw={"sleep": ft.sleep,
                                         "contract_factory": lambda s: s})
    df = fetch(["EURUSD=X"], start="2026-01-05", end="2026-01-10",
               interval="1d")
    sub = df["EURUSD=X"]
    assert sub.index.tz is None and list(sub.index) == \
        [pd.Timestamp(d) for d in days]
    assert ib.hist_requests[0]["whatToShow"] == "MIDPOINT"
    assert (sub["Volume"] >= 0).all()
    archive.close()


def test_offline_reads_the_archive_only(setup):
    fetch, archive, ib, opened = setup
    fetch(["AAPL"], period="10d", interval="5m")
    n_req = len(ib.hist_requests)

    def no_connect(cid):
        raise AssertionError("offline must not connect")
    offline = make_ibkr_fetcher(archive=archive, connect=no_connect,
                                clock=lambda: NOW, offline=True)
    df = offline(["AAPL", "NOPE"], period="10d", interval="5m")
    assert list(df.columns.get_level_values(0).unique()) == ["AAPL"]
    assert len(ib.hist_requests) == n_req
    assert offline(["NOPE"], period="10d", interval="5m").empty


def test_unsupported_interval_and_symbol(setup):
    fetch, *_ = setup
    with pytest.raises(ValueError):
        fetch(["AAPL"], period="5d", interval="2m")
    df = fetch(["SWDA.MI", "AAPL"], period="5d", interval="5m")
    assert list(df.columns.get_level_values(0).unique()) == ["AAPL"]


def test_min_start_extends_the_request(setup, tmp_path):
    _, archive, ib, _ = setup

    @contextlib.contextmanager
    def connect(cid):
        yield ib
    ft = FakeTime()
    start = NOW - timedelta(days=45)
    fetch = make_ibkr_fetcher(archive=archive, connect=connect,
                              pacer=Pacer(clock=ft.clock, sleep=ft.sleep),
                              clock=lambda: NOW, min_start=start,
                              puller_kw={"sleep": ft.sleep,
                                         "contract_factory": lambda s: s})
    df = fetch(["AAPL"], period="5d", interval="5m")
    assert df.index.min() < NOW - timedelta(days=40)
