"""reader.history.prices: one source per database, append-only bars, resume, splits/dividends, parsers."""
# flake8: noqa: E501
import sqlite3

import httpx
import numpy as np
import pandas as pd
import pytest

from reader.config import ReaderConfig
from reader.history import prices as P


def bars(dates, o=10.0, step=1.0):
    idx = pd.DatetimeIndex(pd.to_datetime(dates))
    n = len(idx)
    base = o + step * np.arange(n)
    return pd.DataFrame({"open": base, "high": base + 1, "low": base - 1, "close": base + 0.5, "volume": 1000.0 + np.arange(n)},
                        index=idx)


DATES = ["2025-07-01", "2025-07-02", "2025-07-03", "2025-07-07"]


def sd(**kw):
    return P.SymbolData(bars=bars(DATES), **kw)


# ------------------------------------------------------------------------------ store
def test_the_database_is_bound_to_one_source_and_refuses_the_other(tmp_path):
    s = P.PriceStore(tmp_path / "p.db")
    s.bind_source("yfinance")
    s.bind_source("yfinance")
    with pytest.raises(P.SourceMismatch, match="one source"):
        s.bind_source("alpaca")
    assert s.meta("price_source") == "yfinance" and s.meta("basis") == "split_adjusted"
    with pytest.raises(ValueError):
        s.bind_source("bloomberg")


def test_a_reload_never_replaces_archived_bars(tmp_path):
    s = P.PriceStore(tmp_path / "p.db")
    s.bind_source("yfinance")
    assert s.write_symbol("AAA", sd(dividends={"2025-07-02": 0.1}), "2025-07-01", "2025-07-07") == 4
    changed = P.SymbolData(bars=bars(DATES, o=999.0))                  # the source "re-adjusted" retroactively
    assert s.write_symbol("AAA", changed, "2025-07-01", "2025-07-07") == 0
    panel = s.panel(["AAA"], "2025-07-01", "2025-07-07")
    assert panel.open["AAA"].iloc[0] == 10.0
    for sql in ("UPDATE bars SET open=1", "DELETE FROM bars", "UPDATE actions SET value=1", "DELETE FROM loads"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            s._con.execute(sql)


def test_load_prices_is_resumable_and_records_symbols_without_data(tmp_path):
    s = P.PriceStore(tmp_path / "p.db")
    calls = []

    def fetch(symbols, start, end):
        calls.append(list(symbols))
        return {x: sd() for x in symbols if x != "GHOST"}
    rep = P.load_prices(s, "yfinance", fetch, ["AAA", "BBB", "GHOST"], "2025-07-01", "2025-07-07", chunk_symbols=2)
    assert rep.loaded == 2 and rep.no_data == ["GHOST"] and calls == [["AAA", "BBB"], ["GHOST"]]
    rep = P.load_prices(s, "yfinance", fetch, ["AAA", "BBB", "GHOST", "CCC"], "2025-07-01", "2025-07-07", chunk_symbols=2)
    assert rep.skipped_done == 3 and calls[2:] == [["CCC"]]            # only the new one is fetched; GHOST not retried
    with pytest.raises(P.SourceMismatch):
        P.load_prices(s, "alpaca", fetch, ["AAA"], "2025-07-01", "2025-07-07")


def test_a_failing_chunk_is_recorded_and_the_rest_continues(tmp_path):
    s = P.PriceStore(tmp_path / "p.db")

    def fetch(symbols, start, end):
        if "BAD" in symbols:
            raise RuntimeError("HTTP 500")
        return {x: sd() for x in symbols}
    rep = P.load_prices(s, "yfinance", fetch, ["BAD", "X", "AAA", "BBB"], "2025-07-01", "2025-07-07", chunk_symbols=2)
    assert rep.loaded == 2 and len(rep.errors) == 1
    rep2 = P.load_prices(s, "yfinance", lambda sy, a, b: {x: sd() for x in sy}, ["BAD", "X", "AAA", "BBB"],
                         "2025-07-01", "2025-07-07", chunk_symbols=2)
    assert rep2.loaded == 2 and rep2.skipped_done == 2                 # the errored chunk is retried


# ------------------------------------------------------------------------------ bases
def test_split_adjusted_basis_gives_raw_close_from_later_splits(tmp_path):
    s = P.PriceStore(tmp_path / "p.db")
    s.bind_source("yfinance")
    # 2-for-1 split with ex-date 2025-07-03: Yahoo has already divided the earlier prices by 2
    s.write_symbol("AAA", sd(splits={"2025-07-03": 2.0}, dividends={"2025-07-07": 0.1}), "2025-07-01", "2025-07-07")
    p = s.panel(["AAA"], "2025-07-01", "2025-07-07")
    assert p.basis == "split_adjusted" and p.source == "yfinance"
    assert p.close["AAA"].tolist() == [10.5, 11.5, 12.5, 13.5]                       # untouched
    assert p.raw_close["AAA"].tolist() == [21.0, 23.0, 12.5, 13.5]                    # earlier closes x2: as traded
    assert p.dividend_by_session()["AAA"].tolist() == [0.0, 0.0, 0.0, 0.1]


def test_raw_basis_is_converted_to_split_adjusted_with_volume_and_dividends(tmp_path):
    s = P.PriceStore(tmp_path / "p.db")
    s.bind_source("alpaca")
    s.write_symbol("AAA", sd(splits={"2025-07-03": 2.0}, dividends={"2025-07-02": 0.4, "2025-07-07": 0.1}),
                   "2025-07-01", "2025-07-07")
    p = s.panel(["AAA"], "2025-07-01", "2025-07-07")
    assert p.basis == "raw"
    assert p.close["AAA"].tolist() == [5.25, 5.75, 12.5, 13.5]                        # bars before the split / 2
    assert p.raw_close["AAA"].tolist() == [10.5, 11.5, 12.5, 13.5]
    assert p.volume["AAA"].iloc[0] == 2000.0 and p.volume["AAA"].iloc[2] == 1002.0
    assert p.dividend_by_session()["AAA"].tolist() == [0.0, 0.2, 0.0, 0.1]            # the pre-split dividend / 2


def test_missing_symbols_give_nan_columns(tmp_path):
    s = P.PriceStore(tmp_path / "p.db")
    s.bind_source("yfinance")
    s.write_symbol("AAA", sd(), "2025-07-01", "2025-07-07")
    p = s.panel(["AAA", "ZZZ"], "2025-07-01", "2025-07-07")
    assert p.close["ZZZ"].isna().all() and list(p.close.columns) == ["AAA", "ZZZ"]


# ------------------------------------------------------------------------------ yfinance frames
def yf_frame(layout):
    idx = pd.to_datetime(["2025-07-01", "2025-07-02", "2025-07-03"]).tz_localize("America/New_York")
    fields = ["Open", "High", "Low", "Close", "Adj Close", "Volume", "Dividends", "Stock Splits"]
    data = {}
    for sym, off in (("AAA", 0.0), ("BBB-B", 100.0)):
        for f in fields:
            v = {"Open": 10, "High": 11, "Low": 9, "Close": 10.5, "Adj Close": 10.4, "Volume": 1000,
                 "Dividends": 0.0, "Stock Splits": 0.0}[f]
            col = np.array([v + off if f in ("Open", "High", "Low", "Close", "Adj Close") else v] * 3, dtype=float)
            if f == "Dividends" and sym == "AAA":
                col[1] = 0.25
            if f == "Stock Splits" and sym == "AAA":
                col[2] = 3.0
            data[(sym, f) if layout == "ticker_first" else (f, sym)] = col
    df = pd.DataFrame(data, index=idx)
    df.columns = pd.MultiIndex.from_tuples(df.columns)
    df.loc[idx[2], ("BBB-B" if layout == "ticker_first" else "Close", "Close" if layout == "ticker_first" else "BBB-B")] = np.nan
    return df


@pytest.mark.parametrize("layout", ["ticker_first", "field_first"])
def test_yfinance_frames_in_both_column_layouts(layout):
    out = P.split_yf_download(yf_frame(layout), ["AAA", "BBB-B"])
    a, b = out["AAA"], out["BBB-B"]
    assert list(a.bars.columns) == ["open", "high", "low", "close", "volume"] and len(a.bars) == 3
    assert a.dividends == {"2025-07-02": 0.25} and a.splits == {"2025-07-03": 3.0}
    assert len(b.bars) == 2                                     # the row without a close is dropped
    assert a.bars.index.tz is None                              # dates, not timestamps with a zone


def test_empty_yfinance_result_is_empty():
    assert P.split_yf_download(pd.DataFrame(), ["AAA"]) == {}


def test_a_symbol_missing_from_the_frame_has_no_entry():
    out = P.split_yf_download(yf_frame("ticker_first"), ["AAA", "BBB-B", "ZZZ"])
    assert "ZZZ" not in out


# ------------------------------------------------------------------------------ alpaca parsers + client
BARS_BODY = {"bars": {"AAPL": [{"t": "2025-07-01T04:00:00Z", "o": 210.0, "h": 212.0, "l": 209.0, "c": 211.0, "v": 5e7, "n": 9, "vw": 210.5},
                               {"t": "2025-07-02T04:00:00Z", "o": 211.0, "h": 213.0, "l": 210.0, "c": 212.0, "v": 4e7, "n": 9, "vw": 211.5},
                               {"t": "bad"}]},
             "next_page_token": None}
ACTIONS_BODY = {"corporate_actions": {
    "forward_splits": [{"symbol": "AAPL", "ex_date": "2025-07-02", "new_rate": 4, "old_rate": 1}],
    "reverse_splits": [{"symbol": "XYZ", "ex_date": "2025-07-02", "new_rate": 1, "old_rate": 10}],
    "cash_dividends": [{"symbol": "AAPL", "ex_date": "2025-07-01", "rate": 0.25}]}}


def test_alpaca_parsers():
    got = P.parse_alpaca_bars(BARS_BODY)
    assert [r["date"] for r in got["AAPL"]] == ["2025-07-01", "2025-07-02"]        # NY date of 04:00Z, bad row skipped
    acts = P.parse_alpaca_actions(ACTIONS_BODY)
    assert acts["AAPL"]["splits"] == {"2025-07-02": 4.0} and acts["AAPL"]["dividends"] == {"2025-07-01": 0.25}
    assert acts["XYZ"]["splits"] == {"2025-07-02": 0.1}


def test_alpaca_source_paginates_and_sends_raw_adjustment():
    seen = []

    def handler(request: httpx.Request):
        seen.append((request.url.path, dict(request.url.params), request.headers.get("APCA-API-KEY-ID")))
        if request.url.path.endswith("/bars"):
            if not request.url.params.get("page_token"):
                return httpx.Response(200, json={"bars": {"AAPL": BARS_BODY["bars"]["AAPL"][:1]}, "next_page_token": "p2"})
            return httpx.Response(200, json={"bars": {"AAPL": BARS_BODY["bars"]["AAPL"][1:2]}, "next_page_token": None})
        return httpx.Response(200, json=ACTIONS_BODY)
    src = P.AlpacaBarsSource(ReaderConfig(), "KEYID", "SECRET", httpx.Client(transport=httpx.MockTransport(handler)))
    out = src.fetch(["AAPL", "NODATA"], "2025-07-01", "2025-07-02")
    assert len(out["AAPL"].bars) == 2 and out["AAPL"].splits == {"2025-07-02": 4.0}
    assert len(out["NODATA"].bars) == 0
    bars_calls = [c for c in seen if c[0].endswith("/bars")]
    assert len(bars_calls) == 2 and bars_calls[0][1]["adjustment"] == "raw" and bars_calls[0][1]["timeframe"] == "1Day"
    assert bars_calls[0][1]["feed"] == "sip" and bars_calls[1][1]["page_token"] == "p2"
    assert all(c[2] == "KEYID" for c in seen)


def test_alpaca_http_error_is_an_error_not_empty_data():
    src = P.AlpacaBarsSource(ReaderConfig(), "K", "S", httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(403, json={}))))
    with pytest.raises(RuntimeError, match="403"):
        src.fetch(["AAPL"], "2025-07-01", "2025-07-02")
