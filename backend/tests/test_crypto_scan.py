"""crypto.scan: spread sampling, conversion, fee null-handling, ranking, filters, end-to-end with a mock exchange."""

import csv
import json

import httpx
import pytest

from crypto import scan
from crypto.adapters import BinanceAdapter, BookTop, SymbolInfo, Ticker24h
from crypto.fees import FeeBook
from research import registry as reg


def T(sym, last, qv, count=10_000):
    return Ticker24h(sym, last, 1.0, qv, count, 0, 1)


def test_usdt_rates_direct_inverse_and_unknown():
    rates = scan.usdt_rates([T("BTCUSDT", 50_000, 1), T("ETHUSDT", 2_500, 1), T("USDTTRY", 40.0, 1)])
    assert rates["USDT"] == 1.0 and rates["BTC"] == 50_000 and rates["TRY"] == pytest.approx(1 / 40)
    assert scan.to_usdt("BTC", 2.0, rates) == 100_000
    assert scan.to_usdt("XYZ", 2.0, rates) is None  # never assumed


def test_stable_pair_needs_both_legs():
    mk = lambda b, q: SymbolInfo(b + q, b, q, "TRADING")  # noqa: E731
    assert scan.is_stable_pair(mk("USDC", "USDT")) and scan.is_stable_pair(mk("FDUSD", "USDT"))
    assert not scan.is_stable_pair(mk("BTC", "USDT")) and not scan.is_stable_pair(mk("USDC", "BTC"))


def test_accumulate_sample_relative_spread_ticks_and_invalid():
    acc = {}
    scan.accumulate_sample(
        acc,
        [
            BookTop("AAA", 99.0, 2.0, 101.0, 5.0),
            BookTop("AAA", 0.0, 1.0, 101.0, 1.0),
            BookTop("AAA", 101.0, 1, 100.0, 1),
        ],
        {"AAA": 0.5},
    )
    s = acc["AAA"]
    assert s.rel_spread == [pytest.approx(2.0 / 100.0)] and s.spread_ticks == [4.0]
    assert s.top_notional == [pytest.approx(99.0 * 2.0)] and s.invalid == 2  # zero bid and crossed book


def test_capture_metrics_arithmetic_and_identity():
    # spread 20 bps, maker 2 bps => capture/RT = 16 bps, per unit of turnover 8 bps
    m = scan.capture_metrics(
        0.0020, 0.0002, capital=1000, target_pct_day=1.0, volume_usdt=10_000_000, participation_cap=0.05
    )
    assert m["capture_rt"] == pytest.approx(0.0016) and m["capture_per_turnover"] == pytest.approx(0.0008)
    assert m["turnover_mult"] == pytest.approx(0.01 / 0.0008)  # 12.5 x capital per day
    assert m["turnover_usd"] == pytest.approx(12_500)
    assert m["participation"] == pytest.approx(12_500 / 10_000_000) and m["feasible"] is True
    # identity: net %/day = turnover x capture per unit turnover
    assert m["turnover_usd"] / 1000 * m["capture_per_turnover"] == pytest.approx(0.01)


def test_capture_metrics_edge_cases():
    assert (
        scan.capture_metrics(0.002, None, capital=1000, target_pct_day=1, volume_usdt=1e6, participation_cap=0.05)[
            "capture_rt"
        ]
        is None
    )  # fee unknown -> no net figure
    assert (
        scan.capture_metrics(0.002, None, capital=1000, target_pct_day=1, volume_usdt=1e6, participation_cap=0.05)[
            "edge_flag"
        ]
        == "fee_unknown"
    )
    neg = scan.capture_metrics(0.0003, 0.0002, capital=1000, target_pct_day=1, volume_usdt=1e6, participation_cap=0.05)
    assert neg["edge_flag"] == "spread_below_2x_maker_fee" and neg["turnover_mult"] is None and neg["feasible"] is False
    thin = scan.capture_metrics(
        0.0020, 0.0002, capital=1000, target_pct_day=1, volume_usdt=100_000, participation_cap=0.05
    )
    assert thin["feasible"] is False  # 12.5k needed / 100k vol = 12.5 % > 5 %
    assert (
        scan.capture_metrics(None, 0.0002, capital=1, target_pct_day=1, volume_usdt=1, participation_cap=1)["edge_flag"]
        == "no_spread_data"
    )


def _fees(tmp_path, maker_default=None, overrides=None):
    p = tmp_path / "fees.json"
    p.write_text(
        json.dumps({"binance": {"spot": {"maker": maker_default, "taker": None, "symbol_overrides": overrides or {}}}})
    )
    return FeeBook.load(p)


def _universe():
    infos = [
        SymbolInfo("BTCUSDT", "BTC", "USDT", "TRADING", tick_size=0.01),
        SymbolInfo("ABCUSDT", "ABC", "USDT", "TRADING", tick_size=0.0001),
        SymbolInfo("USDCUSDT", "USDC", "USDT", "TRADING", tick_size=0.0001),
        SymbolInfo("XYZBTC", "XYZ", "BTC", "TRADING", tick_size=1e-8),
        SymbolInfo("DEADUSDT", "DEAD", "USDT", "TRADING", tick_size=0.01),
    ]
    tickers = [
        T("BTCUSDT", 50_000, 2e9, 2_000_000),
        T("ABCUSDT", 1.0, 5e6, 40_000),
        T("USDCUSDT", 1.0, 1e9, 10_000),
        T("XYZBTC", 0.001, 100.0, 5_000),
        T("DEADUSDT", 1.0, 1_000, 3),
    ]
    acc = {}
    for _ in range(5):
        scan.accumulate_sample(
            acc,
            [
                BookTop("BTCUSDT", 49_999.99, 1, 50_000.00, 1),
                BookTop("ABCUSDT", 0.9990, 1000, 1.0010, 1000),
                BookTop("USDCUSDT", 0.9999, 1e6, 1.0000, 1e6),
                BookTop("XYZBTC", 0.00099, 10, 0.00101, 10),
                BookTop("DEADUSDT", 0.9, 1, 1.1, 1),
            ],
            {i.symbol: i.tick_size for i in infos},
        )
    return infos, tickers, acc


def test_build_rows_fee_unknown_has_no_net_figures_and_known_fee_has(tmp_path):
    infos, tickers, acc = _universe()
    kw = dict(exchange="binance", market="spot", capital=1000, target_pct_day=1.0, participation_cap=0.05)
    rows = {r["symbol"]: r for r in scan.build_rows(infos, tickers, acc, fees=_fees(tmp_path), **kw)}
    assert all(r["maker_fee"] == "unknown" and r["capture_rt_bps_pre_adverse_selection"] is None for r in rows.values())
    rows = {
        r["symbol"]: r
        for r in scan.build_rows(
            infos, tickers, acc, fees=_fees(tmp_path, 0.0002, {"ABCUSDT": {"maker": 0.0001}}), **kw
        )
    }
    assert rows["ABCUSDT"]["maker_fee"] == 0.0001
    assert rows["ABCUSDT"]["spread_bps_median"] == pytest.approx(20.0, rel=1e-6)  # (1.0010-0.9990)/1.0 = 20 bps
    assert rows["ABCUSDT"]["capture_rt_bps_pre_adverse_selection"] == pytest.approx(18.0, rel=1e-6)
    assert rows["BTCUSDT"]["spread_ticks_median"] == pytest.approx(1.0)  # tick-bound pair
    assert rows["XYZBTC"]["volume_usdt_24h"] == pytest.approx(100.0 * 50_000)  # converted through BTCUSDT
    assert rows["USDCUSDT"]["stable_pair"] is True


def test_filters_and_ranking(tmp_path):
    infos, tickers, acc = _universe()
    rows = scan.build_rows(
        infos,
        tickers,
        acc,
        fees=_fees(tmp_path, 0.0002),
        exchange="binance",
        market="spot",
        capital=1000,
        target_pct_day=1.0,
        participation_cap=0.05,
    )
    kept, dropped = scan.apply_filters(rows, min_volume_usdt=100_000, min_trades_day=1000, keep_stable_pairs=False)
    assert {r["symbol"] for r in kept} == {"BTCUSDT", "ABCUSDT", "XYZBTC"}
    assert dropped["stable_pair"] == 1 and dropped["volume_below_min_or_unconverted"] == 1
    kept2, _ = scan.apply_filters(rows, min_volume_usdt=100_000, min_trades_day=1000, keep_stable_pairs=True)
    assert "USDCUSDT" in {r["symbol"] for r in kept2}
    ranked, unknown, noedge = scan.rank(kept)
    # BTCUSDT: 0.2 bps spread < 2*2 bps fee -> no edge; ABC and XYZ rank by participation needed (lowest first)
    assert [r["symbol"] for r in noedge] == ["BTCUSDT"] and unknown == []
    assert [r["symbol"] for r in ranked] == ["XYZBTC", "ABCUSDT"] or [r["symbol"] for r in ranked] == [
        "ABCUSDT",
        "XYZBTC",
    ]
    assert ranked[0]["participation_needed_pct"] <= ranked[1]["participation_needed_pct"]


def _handler(req: httpx.Request):
    p = req.url.path
    if p == "/api/v3/exchangeInfo":
        return httpx.Response(
            200,
            json={
                "symbols": [
                    {
                        "symbol": "ABCUSDT",
                        "status": "TRADING",
                        "baseAsset": "ABC",
                        "quoteAsset": "USDT",
                        "isSpotTradingAllowed": True,
                        "filters": [{"filterType": "PRICE_FILTER", "tickSize": "0.0001"}],
                    },
                    {
                        "symbol": "BTCUSDT",
                        "status": "TRADING",
                        "baseAsset": "BTC",
                        "quoteAsset": "USDT",
                        "isSpotTradingAllowed": True,
                        "filters": [{"filterType": "PRICE_FILTER", "tickSize": "0.01"}],
                    },
                    {
                        "symbol": "USDCUSDT",
                        "status": "TRADING",
                        "baseAsset": "USDC",
                        "quoteAsset": "USDT",
                        "isSpotTradingAllowed": True,
                        "filters": [],
                    },
                ]
            },
        )
    if p == "/api/v3/ticker/24hr":
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": s,
                    "lastPrice": lp,
                    "volume": "1",
                    "quoteVolume": qv,
                    "count": c,
                    "openTime": 0,
                    "closeTime": 1,
                }
                for s, lp, qv, c in (
                    ("ABCUSDT", "1.0", "5000000", 40000),
                    ("BTCUSDT", "50000", "2000000000", 2000000),
                    ("USDCUSDT", "1.0", "1000000000", 10000),
                )
            ],
        )
    if p == "/api/v3/ticker/bookTicker":
        return httpx.Response(
            200,
            json=[
                {"symbol": "ABCUSDT", "bidPrice": "0.9990", "bidQty": "1000", "askPrice": "1.0010", "askQty": "1000"},
                {"symbol": "BTCUSDT", "bidPrice": "49999.99", "bidQty": "1", "askPrice": "50000.00", "askQty": "1"},
                {"symbol": "USDCUSDT", "bidPrice": "0.9999", "bidQty": "1", "askPrice": "1.0000", "askQty": "1"},
            ],
        )
    return httpx.Response(404)


def test_end_to_end_writes_csv_md_meta_and_registry(tmp_path):
    out, regp = tmp_path / "out", tmp_path / "reg.jsonl"
    adapter = BinanceAdapter(transport=httpx.MockTransport(_handler), sleep=lambda s: None)
    rc = scan.main(
        [
            "--samples",
            "3",
            "--interval-s",
            "0",
            "--min-volume-usdt",
            "1000",
            "--min-trades-day",
            "10",
            "--out",
            str(out),
        ],
        adapter=adapter,
        fees=_fees(tmp_path, 0.0002),
        sleep=lambda s: None,
        registry_path=regp,
    )
    assert rc == 0
    rows = list(csv.DictReader(open(out / "scan.csv")))
    assert [r["symbol"] for r in rows if r["rank"]] == ["ABCUSDT"]  # only ABC has positive capture
    assert "USDCUSDT" not in {r["symbol"] for r in rows}  # stable pair excluded by default
    md = (out / "scan.md").read_text()
    assert "Adverse selection is NOT included" in md and "ABCUSDT" in md
    meta = json.loads((out / "meta.json").read_text())
    assert meta["n_ranked"] == 1 and meta["rest"]["requests"] == 1 + 1 + 3
    e = reg.read_trials(regp)
    assert len(e) == 1 and e[0]["study"] == scan.STUDY and e[0]["label"] == "exploratory" and reg.verify(regp) == 1


def test_end_to_end_with_all_fees_unknown_reports_no_net_figures(tmp_path):
    out = tmp_path / "out"
    adapter = BinanceAdapter(transport=httpx.MockTransport(_handler), sleep=lambda s: None)
    scan.main(
        [
            "--samples",
            "2",
            "--interval-s",
            "0",
            "--min-volume-usdt",
            "1000",
            "--min-trades-day",
            "10",
            "--out",
            str(out),
        ],
        adapter=adapter,
        fees=_fees(tmp_path),
        sleep=lambda s: None,
        registry_path=tmp_path / "r.jsonl",
    )
    rows = list(csv.DictReader(open(out / "scan.csv")))
    assert rows and all(
        r["rank"] == "" and r["maker_fee"] == "unknown" and r["capture_rt_bps_pre_adverse_selection"] == ""
        for r in rows
    )
    md = (out / "scan.md").read_text()
    assert "UNKNOWN" in md and "Fee unknown" in md
