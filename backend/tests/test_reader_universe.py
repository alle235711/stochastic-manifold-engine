"""reader.history.universe: list parsing, buckets, snapshots, point-in-time hook, B.3 filters."""
# flake8: noqa: E501
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from reader.config import UniverseFilterConfig
from reader.history import universe as U
from reader.history.prices import PricePanel


def page(rows, head=("Symbol", "Security", "GICS Sector")):
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (f"<html><body><table><tr><th>Unrelated</th></tr><tr><td>x</td></tr></table>"
            f"<table class='wikitable'><tr>{''.join(f'<th>{h}</th>' for h in head)}</tr>{trs}</table></body></html>")


def test_canonical_symbols():
    assert U.canonical_symbol(" brk-b ") == "BRK.B"
    assert U.canonical_symbol("BF.B[1]") == "BF.B"
    assert U.yahoo_symbol("BRK.B") == "BRK-B"


def test_parse_constituents_finds_the_ticker_table_and_cleans_cells():
    html = page([("AAPL", "Apple Inc.", "IT"), ("<a href='x'>BRK.B</a><sup>[3]</sup>", "Berkshire Hathaway", "Fin"),
                 ("AAPL", "duplicate", "IT"), ("", "empty ticker", "x")])
    assert U.parse_constituents(html) == [("AAPL", "Apple Inc."), ("BRK.B", "Berkshire Hathaway")]
    # the Nasdaq-100 page names its columns differently
    assert U.parse_constituents(page([("MSFT", "Microsoft")], head=("Ticker", "Company"))) == [("MSFT", "Microsoft")]
    with pytest.raises(U.UniverseError):
        U.parse_constituents("<html><table><tr><th>Name</th></tr><tr><td>x</td></tr></table></html>")


def test_fetch_checks_the_size_of_every_list():
    def get(url):
        n = 600 if "600" in url else 400 if "400" in url else 101 if "Nasdaq" in url else 503
        return page([(f"T{i}", f"Co {i}", "x") for i in range(n)], head=("Symbol", "Security", "S"))
    lists = U.fetch_current_lists(get)
    assert {k: len(v) for k, v in lists.items()} == {"sp500": 503, "ndx": 101, "sp400": 400, "sp600": 600}
    with pytest.raises(U.UniverseError, match="parsed only"):
        U.fetch_current_lists(lambda url: page([("AAPL", "Apple", "x")]))


LISTS = {"sp500": [("AAPL", "Apple"), ("MSFT", "Microsoft")], "ndx": [("AAPL", "Apple"), ("ZM", "Zoom")],
         "sp400": [("MID1", "Mid One"), ("ZM", "Zoom dup")], "sp600": [("SML1", "Small One"), ("MID1", "x")]}


def test_bucket_priority_is_large_then_mid_then_small():
    src = U.CurrentListsSource(LISTS, "test")
    m = {x.ticker: x for x in src.members(date(2025, 7, 1))}
    assert m["AAPL"].bucket == "large" and m["AAPL"].indexes == ("sp500", "ndx")
    assert m["ZM"].bucket == "large"            # in ndx and sp400: large wins
    assert m["MID1"].bucket == "mid"            # in sp400 and sp600: mid wins
    assert m["SML1"].bucket == "small"
    assert m["ZM"].company == "Zoom"


def test_current_lists_are_flagged_as_survivorship_biased_in_the_snapshot():
    snap = U.build_snapshot(U.CurrentListsSource(LISTS, "current_lists_test"), "2025-07", date(2025, 7, 1))
    assert snap["pit"] is False and snap["survivorship_bias"] is True and "survivorship" in snap["survivorship_note"]
    assert snap["n"] == 5 and snap["counts"] == {"large": 3, "mid": 1, "small": 1}
    assert U.verify_snapshot(snap)
    snap["members"][0]["bucket"] = "small"
    assert not U.verify_snapshot(snap)


def test_snapshot_building_is_deterministic():
    a = U.build_snapshot(U.CurrentListsSource(LISTS, "t"), "2025-07", date(2025, 7, 1))
    b = U.build_snapshot(U.CurrentListsSource({k: list(reversed(v)) for k, v in LISTS.items()}, "t"),
                         "2025-07", date(2025, 7, 1))
    assert a["sha256"] == b["sha256"]


def test_snapshots_are_immutable_on_disk(tmp_path):
    snap = U.build_snapshot(U.CurrentListsSource(LISTS, "t"), "2025-07", date(2025, 7, 1))
    p = U.save_snapshot(tmp_path, snap)
    assert U.save_snapshot(tmp_path, snap) == p                     # same content: no-op
    other = U.build_snapshot(U.CurrentListsSource({**LISTS, "sp600": [("NEW", "n")]}, "t"), "2025-07", date(2025, 7, 1))
    with pytest.raises(U.UniverseError, match="immutable"):
        U.save_snapshot(tmp_path, other)
    U.save_snapshot(tmp_path, other, force=True)
    assert U.load_snapshot(tmp_path, "2025-07")["sha256"] == other["sha256"]
    p.write_text(p.read_text().replace('"AAPL"', '"HACK"'))
    with pytest.raises(U.UniverseError, match="sha256"):
        U.load_snapshot(tmp_path, "2025-07")
    with pytest.raises(U.UniverseError, match="no "):
        U.load_snapshot(tmp_path, "2030-01")


def test_lists_dir_loader(tmp_path):
    for idx in U.INDEXES:
        (tmp_path / f"{idx}.csv").write_text("ticker,company\n" + "".join(f"{t},{n}\n" for t, n in LISTS[idx]))
    assert U.read_lists_dir(tmp_path)["sp500"] == LISTS["sp500"]
    (tmp_path / "ndx.csv").unlink()
    with pytest.raises(U.UniverseError):
        U.read_lists_dir(tmp_path)


def test_point_in_time_hook_returns_the_members_of_the_date(tmp_path):
    p = tmp_path / "pit.csv"
    p.write_text("index,ticker,company,from_date,to_date\n"
                 "sp500,AAA,Alpha,2000-01-01,2025-08-15\n"      # left in August
                 "sp500,BBB,Beta,2025-08-20,\n"                  # joined in August, still a member
                 "sp600,CCC,Gamma,2010-01-01,\n")
    src = U.PitIntervalsSource(p)
    assert src.pit is True
    assert [m.ticker for m in src.members(date(2025, 7, 1))] == ["AAA", "CCC"]
    assert [m.ticker for m in src.members(date(2025, 9, 1))] == ["BBB", "CCC"]
    snap = U.build_snapshot(src, "2025-07", date(2025, 7, 1))
    assert snap["pit"] is True and snap["survivorship_bias"] is False and snap["survivorship_note"] is None
    bad = tmp_path / "bad.csv"
    bad.write_text("index,ticker,company,from_date,to_date\nnasdaq,A,a,2000-01-01,\n")
    with pytest.raises(U.UniverseError):
        U.PitIntervalsSource(bad)


# ------------------------------------------------------------------------------ B.3 filters
def make_panel(tickers, n=120, seed=0, price=50.0, vol_shares=1_000_000.0, spread=0.001, last_session_boost=None):
    idx = pd.bdate_range("2025-01-02", periods=n)
    rng = np.random.default_rng(seed)
    cols = {}
    for k, t in enumerate(tickers):
        mid = price * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
        q = rng.choice([-1.0, 1.0], n)
        cols[t] = dict(close=mid * (1 + q * spread), high=mid * (1 + spread), low=mid * (1 - spread), open=mid,
                       volume=np.full(n, vol_shares))
    def frame(f):
        return pd.DataFrame({t: cols[t][f] for t in tickers}, index=idx)
    return PricePanel(open=frame("open"), high=frame("high"), low=frame("low"), close=frame("close"),
                      volume=frame("volume"), raw_close=frame("close"), dividends=pd.DataFrame(
                          columns=["symbol", "ex_date", "value"]), basis="split_adjusted", source="test")


def test_filter_metrics_use_only_sessions_before_d():
    panel = make_panel(["AAA"])
    d = panel.close.index[100]
    base = U.filter_metrics(panel, ["AAA"], d)["AAA"]
    # perturb everything from d onwards: the metrics must not move
    for df in (panel.open, panel.high, panel.low, panel.close, panel.raw_close, panel.volume):
        df.loc[df.index >= d, "AAA"] = df.loc[df.index >= d, "AAA"] * 7.0
    assert U.filter_metrics(panel, ["AAA"], d)["AAA"] == base
    assert base["history"] == 100


def test_apply_filters_applies_each_threshold_and_counts_the_reasons():
    tickers = ["OK", "PENNY", "THIN", "WIDE", "NEW"]
    panel = make_panel(tickers)
    panel.close["PENNY"] *= 0.05; panel.raw_close["PENNY"] *= 0.05; panel.open["PENNY"] *= 0.05      # noqa: E702
    panel.high["PENNY"] *= 0.05; panel.low["PENNY"] *= 0.05                                          # noqa: E702
    panel.volume["THIN"] = 1_000.0
    wide = make_panel(["WIDE"], spread=0.02, seed=5)
    for f in ("open", "high", "low", "close", "raw_close"):
        getattr(panel, f)["WIDE"] = getattr(wide, f)["WIDE"]
    for f in ("open", "high", "low", "close", "raw_close", "volume"):
        getattr(panel, f).loc[getattr(panel, f).index < panel.close.index[70], "NEW"] = np.nan        # 50 sessions only
    snap = {"month": "2025-06", "asof": "2025-06-02", "source": "t", "pit": False, "survivorship_bias": True,
            "survivorship_note": "n", "sha256": "x", "n": 6, "counts": {},
            "members": [{"ticker": t, "yahoo": t, "company": t, "indexes": ["sp500"], "bucket": "large"}
                        for t in tickers + ["GHOST"]]}
    out = U.apply_filters(snap, panel, panel.close.index[120 - 1], UniverseFilterConfig())
    kept = {m["ticker"] for m in out["members"]}
    assert kept == {"OK"}
    assert out["excluded_by_reason"] == {"no_prices": 1, "history": 1, "price": 1, "dollar_volume": 1, "spread": 1}
    assert out["n"] == 1 and out["n_before_filters"] == 6 and out["survivorship_bias"] is True
    assert out["filtered_from_snapshot_sha256"] == "x" and U.verify_snapshot(out)
    m = out["members"][0]
    assert m["prev_close"] > 5 and m["dv20"] > 5e6 and m["half_spread_bps"] is not None and m["half_spread_bps"] < 25
