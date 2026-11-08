"""Binance adapter: one parser per message type, stream names, REST client pacing / error policy."""

import json

import httpx
import pytest

from crypto.adapters import BinanceAdapter, ParseError
from crypto.adapters import binance as bn
from crypto.http import IpBannedError, RateLimitError, RestClient, WeightLimiter
import crypto_helpers as H

A = BinanceAdapter()
RX = 1_700_000_000_000_000_000


def test_spot_trade_aggressor_is_the_taker_side():
    t = bn.parse_spot_trade(H.SPOT_TRADE, RX)
    assert (t.symbol, t.trade_id, t.price, t.qty, t.exch_ts_ms, t.event_ts_ms, t.recv_ts_ns) == (
        "BNBBTC",
        12345,
        0.001,
        100.0,
        1672515782136,
        1672515782136,
        RX,
    )
    assert t.aggressor == "sell"  # m=True: buyer is maker -> taker sold
    assert bn.parse_spot_trade({**H.SPOT_TRADE, "m": False}).aggressor == "buy"


def test_usdm_agg_trade():
    t = bn.parse_usdm_agg_trade(H.USDM_AGG, RX)
    assert (t.market, t.kind, t.trade_id, t.aggressor, t.exch_ts_ms, t.event_ts_ms) == (
        "usdm",
        "aggTrade",
        5933014,
        "buy",
        123456785,
        123456789,
    )


def test_spot_book_ticker_has_no_exchange_timestamp():
    b = bn.parse_spot_book_ticker(H.SPOT_BOOK, RX)
    assert (b.symbol, b.bid, b.bid_qty, b.ask, b.ask_qty, b.update_id) == (
        "BNBUSDT",
        25.3519,
        31.21,
        25.3652,
        40.66,
        400900217,
    )
    assert b.exch_ts_ms is None and b.event_ts_ms is None and b.recv_ts_ns == RX


def test_usdm_book_ticker_ignores_unknown_fields():
    b = bn.parse_usdm_book_ticker(H.USDM_BOOK, RX)  # payload carries the new st/ps fields
    assert (b.exch_ts_ms, b.event_ts_ms, b.bid, b.ask) == (1568014460891, 1568014460893, 25.3519, 25.3652)


def test_spot_partial_depth_takes_symbol_from_the_stream():
    d = bn.parse_spot_partial_depth(H.SPOT_DEPTH, "BTCUSDT", RX)
    assert d.symbol == "BTCUSDT" and d.last_update_id == 160
    assert d.bids == [(0.0024, 10.0), (0.0023, 5.0)] and d.asks == [(0.0026, 100.0)] and d.exch_ts_ms is None


def test_usdm_partial_depth():
    d = bn.parse_usdm_partial_depth(H.USDM_DEPTH, RX)
    assert (d.symbol, d.last_update_id, d.exch_ts_ms) == ("BTCUSDT", 390497878, 1571889248276)
    assert d.bids == [(7403.89, 0.002)] and d.asks == [(7405.96, 3.34)]


def test_mark_price_and_funding():
    m = bn.parse_mark_price(H.USDM_MARK, RX)
    assert (m.symbol, m.mark_price, m.index_price, m.funding_rate, m.next_funding_ms, m.event_ts_ms) == (
        "BTCUSDT",
        11794.15,
        11784.62659091,
        0.00038167,
        1562306400000,
        1562305380000,
    )


def test_force_order():
    f = bn.parse_force_order(H.USDM_FORCE, RX)
    assert (f.symbol, f.side, f.qty, f.price, f.avg_price, f.status, f.exch_ts_ms, f.event_ts_ms) == (
        "BTCUSDT",
        "SELL",
        0.014,
        9910.0,
        9910.0,
        "FILLED",
        1568014460893,
        1568014460893,
    )


@pytest.mark.parametrize(
    "fn,payload",
    [
        (bn.parse_spot_trade, {"s": "X", "p": "1"}),
        (bn.parse_spot_book_ticker, {"s": "X", "b": "oops", "B": "1", "a": "2", "A": "3"}),
        (bn.parse_usdm_agg_trade, {"e": "aggTrade"}),
        (bn.parse_mark_price, {"s": "X", "E": 1}),
        (bn.parse_force_order, {"e": "forceOrder", "E": 1}),
        (bn.parse_usdm_partial_depth, {"s": "X", "b": "notalist", "a": []}),
    ],
)
def test_malformed_payloads_raise_parse_error(fn, payload):
    with pytest.raises(ParseError):
        fn(payload)


def test_dispatch_combined_stream_and_acks():
    env = lambda stream, data: json.dumps({"stream": stream, "data": data})  # noqa: E731
    ev = A.parse_ws_message("spot", env("bnbbtc@trade", H.SPOT_TRADE), RX)
    assert len(ev) == 1 and ev[0].symbol == "BNBBTC"
    assert A.parse_ws_message("spot", env("btcusdt@depth10", H.SPOT_DEPTH), RX)[0].symbol == "BTCUSDT"
    assert A.parse_ws_message("spot", env("bnbusdt@bookTicker", H.SPOT_BOOK), RX)[0].bid == 25.3519
    assert A.parse_ws_message("usdm", env("btcusdt@aggTrade", H.USDM_AGG), RX)[0].kind == "aggTrade"
    assert A.parse_ws_message("usdm", env("btcusdt@markPrice@1s", H.USDM_MARK), RX)[0].funding_rate == 0.00038167
    assert A.parse_ws_message("usdm", env("btcusdt@forceOrder", H.USDM_FORCE), RX)[0].side == "SELL"
    assert A.parse_ws_message("spot", {"result": None, "id": 1}, RX) == []  # subscribe ack
    assert A.parse_ws_message("spot", env("x@unknownStream", {"e": "somethingNew"}), RX) == []  # forward compatible
    with pytest.raises(ParseError):
        A.parse_ws_message("spot", "not json", RX)
    with pytest.raises(ParseError):
        A.parse_ws_message("spot", "[1,2]", RX)


def test_stream_names_and_url():
    assert A.stream_names("spot", "BTCUSDT", ["trades", "book", "depth"], 10) == [
        "btcusdt@trade",
        "btcusdt@bookTicker",
        "btcusdt@depth10",
    ]
    assert A.stream_names("usdm", "ETHUSDT", ["trades", "depth", "mark", "liq"], 10) == [
        "ethusdt@aggTrade",
        "ethusdt@depth10@500ms",
        "ethusdt@markPrice@1s",
        "ethusdt@forceOrder",
    ]
    with pytest.raises(ValueError):
        A.stream_names("spot", "BTCUSDT", ["mark"])
    with pytest.raises(ValueError):
        A.stream_names("spot", "BTCUSDT", ["bogus"])
    assert A.ws_url("spot", ["a@trade", "b@trade"]) == "wss://stream.binance.com:9443/stream?streams=a@trade/b@trade"
    assert A.ws_url("usdm", ["a@aggTrade"]).startswith("wss://fstream.binance.com/stream?streams=")
    with pytest.raises(ValueError):
        A.ws_url("spot", ["s"] * 1025)
    assert A.bulk_prefix("spot", "klines", "monthly") == "data/spot/monthly/klines/"
    assert A.bulk_prefix("usdm", "fundingRate", "monthly") == "data/futures/um/monthly/fundingRate/"


# ── REST ──
def _adapter(handler):
    return BinanceAdapter(transport=httpx.MockTransport(handler), sleep=lambda s: None)


def test_exchange_info_ticker_and_book_parsing_and_weights():
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.url.path, dict(req.url.params)))
        if req.url.path == "/api/v3/exchangeInfo":
            return httpx.Response(
                200,
                json={
                    "symbols": [
                        {
                            "symbol": "ETHBTC",
                            "status": "TRADING",
                            "baseAsset": "ETH",
                            "quoteAsset": "BTC",
                            "isSpotTradingAllowed": True,
                            "filters": [
                                {"filterType": "PRICE_FILTER", "tickSize": "0.00001000"},
                                {"filterType": "LOT_SIZE", "stepSize": "0.00100000"},
                            ],
                        },
                        {
                            "symbol": "OLDUSDT",
                            "status": "BREAK",
                            "baseAsset": "OLD",
                            "quoteAsset": "USDT",
                            "isSpotTradingAllowed": False,
                            "filters": [],
                        },
                    ]
                },
            )
        if req.url.path == "/api/v3/ticker/24hr":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "ETHBTC",
                        "lastPrice": "0.07",
                        "volume": "10",
                        "quoteVolume": "0.7",
                        "count": 5,
                        "openTime": 1,
                        "closeTime": 2,
                    }
                ],
            )
        if req.url.path == "/api/v3/ticker/ bookTicker".replace(" ", ""):
            return httpx.Response(
                200,
                json=[{"symbol": "ETHBTC", "bidPrice": "0.0699", "bidQty": "1", "askPrice": "0.0700", "askQty": "2"}],
            )
        return httpx.Response(404)

    a = _adapter(handler)
    info = a.exchange_info("spot")
    assert [i.symbol for i in info] == ["ETHBTC", "OLDUSDT"] and info[0].tick_size == 1e-5 and info[0].step_size == 1e-3
    assert info[1].spot_trading_allowed is False
    t = a.ticker_24h("spot")[0]
    assert (t.quote_volume, t.trade_count) == (0.7, 5)
    assert a.book_tickers("spot")[0].ask == 0.07
    assert seen[0][1] == {"symbolStatus": "TRADING"} and seen[1][1] == {"type": "MINI"}
    assert a.weight_stats("spot")["requests"] == 3


def test_limiter_blocks_until_the_window_frees_and_rejects_oversized():
    t = {"now": 0.0}
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        t["now"] += s

    lim = WeightLimiter(1000, 0.1, clock=lambda: t["now"], sleep=sleep)  # budget 100 / min
    for _ in range(5):
        lim.acquire(20)
    assert sleeps == []
    lim.acquire(20)  # 120 > 100 -> must wait ~60 s
    assert sleeps and 59 <= sum(sleeps) <= 61
    with pytest.raises(ValueError):
        lim.acquire(101)


def test_limiter_honours_server_reported_weight():
    lim = WeightLimiter(1000, 0.5, clock=lambda: 0.0, sleep=lambda s: (_ for _ in ()).throw(AssertionError("slept")))
    lim.observe({"x-mbx-used-weight-1m": "400"})
    lim.acquire(50)  # 400 + 50 <= 500
    lim.observe({"x-mbx-used-weight-1m": "480"})
    with pytest.raises(AssertionError):
        lim.acquire(50)


def test_429_retries_after_retry_after_then_418_aborts():
    calls = {"n": 0}
    slept = []

    def h429(req):
        calls["n"] += 1
        return httpx.Response(429, headers={"Retry-After": "7"}) if calls["n"] < 3 else httpx.Response(200, json=[])

    c = RestClient("https://x", WeightLimiter(6000, 1.0), transport=httpx.MockTransport(h429), sleep=slept.append)
    assert c.get("/p", weight=1) == [] and slept == [7.0, 7.0]

    c2 = RestClient(
        "https://x",
        WeightLimiter(6000, 1.0),
        transport=httpx.MockTransport(lambda r: httpx.Response(429)),
        sleep=lambda s: None,
        max_429_retries=2,
    )
    with pytest.raises(RateLimitError):
        c2.get("/p", weight=1)

    c3 = RestClient(
        "https://x",
        WeightLimiter(6000, 1.0),
        transport=httpx.MockTransport(lambda r: httpx.Response(418, headers={"Retry-After": "120"})),
    )
    with pytest.raises(IpBannedError):
        c3.get("/p", weight=1)
    assert c3.requests == 1  # never retried after a ban
