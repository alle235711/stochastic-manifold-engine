"""
USDⓈ-M recorder fix (2026-11-11): routed futures websocket (/public + /market), per-channel accounting, the
"requested channel delivers nothing" warning, `probe-ws`, and disconnect diagnostics.

Real wire tests use a local websockets 16 server (proxy=None: websockets >= 15 would otherwise route even
ws://127.0.0.1 through HTTPS_PROXY) that speaks the shapes read in the official SDK: connect to
`/<route>/stream`, `SUBSCRIBE` message, ack `{"result":null,"id":n}`, combined-stream envelopes — and, as a control,
the OLD un-routed `/stream` endpoint that delivers only bookTicker/depth and nothing else (the bug as measured).
"""

import asyncio
import json
from urllib.parse import parse_qs, urlparse

import pytest

import crypto_helpers as H
from crypto.adapters import BinanceAdapter
from crypto.adapters.base import ParseError
from crypto.record import probe as pr
from crypto.record import status as st
from crypto.record.runner import Recorder, RecorderConfig, build_plan
from test_crypto_record import Env, _env_msg, _events, _make, _records

A = BinanceAdapter()
ALL = ("trades", "book", "depth", "mark", "liq")
NS = 10**9


# ── adapter ──────────────────────────────────────────────────────────────────────────────────────────
def test_usdm_streams_are_routed_by_category_not_by_symbol():
    names = A.stream_names("usdm", "BTCUSDT", ALL, 10)
    assert {n: A.stream_route("usdm", n) for n in names} == {
        "btcusdt@aggTrade": "market",
        "btcusdt@bookTicker": "public",
        "btcusdt@depth10@500ms": "public",
        "btcusdt@markPrice@1s": "market",
        "btcusdt@forceOrder": "market",
    }
    assert A.stream_route("spot", "btcusdt@trade") is None
    assert A.stream_route("usdm", "!bookTicker") == "public" and A.stream_route("usdm", "!forceOrder@arr") == "market"


def test_ws_url_routes_and_subscription_modes():
    assert A.ws_url("usdm", ["a@aggTrade"], "market", "message") == "wss://fstream.binance.com/market/stream"
    assert A.ws_url("usdm", ["a@bookTicker", "b@bookTicker"], "public", "url") == (
        "wss://fstream.binance.com/public/stream?streams=a@bookTicker/b@bookTicker"
    )
    # unchanged defaults: spot, and usdm without a route (the legacy URL)
    assert A.ws_url("spot", ["a@trade"]) == "wss://stream.binance.com:9443/stream?streams=a@trade"
    assert A.ws_url("usdm", ["a@aggTrade"]) == "wss://fstream.binance.com/stream?streams=a@aggTrade"
    for bad in (("usdm", "private"), ("spot", "market")):
        with pytest.raises(ValueError):
            A.ws_url(bad[0], ["x@y"], bad[1])
    with pytest.raises(ValueError):
        A.ws_url("usdm", ["x@y"], "market", "carrier-pigeon")


def test_subscribe_messages_are_chunked_with_increasing_ids():
    streams = [f"s{i}usdt@aggTrade" for i in range(250)]
    msgs = [json.loads(m) for m in A.subscribe_messages(streams, first_id=7)]
    assert [m["id"] for m in msgs] == [7, 8, 9] and all(m["method"] == "SUBSCRIBE" for m in msgs)
    assert [len(m["params"]) for m in msgs] == [100, 100, 50]
    assert sum((m["params"] for m in msgs), []) == streams


def test_parse_ws_classifies_every_usdm_message_with_real_shapes():
    env = lambda stream, data: {"stream": stream, "data": data}  # noqa: E731
    cases = {
        "trades": env("btcusdt@aggTrade", H.USDM_AGG),
        "book": env("btcusdt@bookTicker", H.USDM_BOOK),
        "depth": env("btcusdt@depth10@500ms", H.USDM_DEPTH),
        "mark": env("btcusdt@markPrice@1s", H.USDM_MARK),
        "liq": env("btcusdt@forceOrder", H.USDM_FORCE),
    }
    for channel, msg in cases.items():
        p = A.parse_ws("usdm", json.dumps(msg), 5)
        assert (p.kind, p.channel, len(p.events), p.stream) == ("data", channel, 1, msg["stream"])
    # a bare payload (no envelope) is attributed through its event type
    assert A.parse_ws("usdm", H.USDM_MARK, 5).channel == "mark"
    assert A.parse_ws("usdm", {"result": None, "id": 3}, 5).kind == "ack"
    e1 = A.parse_ws("usdm", {"error": {"code": 2, "msg": "Invalid request"}, "id": 3}, 5)
    e2 = A.parse_ws("usdm", {"code": 3, "msg": "Invalid JSON"}, 5)
    assert (e1.kind, e1.detail["code"], e2.kind, e2.detail["msg"]) == ("error", 2, "error", "Invalid JSON")
    unk = A.parse_ws("usdm", env("btcusdt@markPrice@1s", {"e": "somethingNew"}), 5)
    assert (unk.kind, unk.channel, unk.events) == ("unknown", "mark", [])  # attributed, but not an event
    assert A.parse_ws("usdm", {"stream": "!serverShutdown", "data": {"e": "serverShutdown"}}, 5).kind == "shutdown"


def test_malformed_payload_error_carries_stream_and_channel():
    with pytest.raises(ParseError) as ei:
        A.parse_ws("usdm", {"stream": "btcusdt@aggTrade", "data": {"e": "aggTrade", "s": "BTCUSDT"}}, 5)
    assert (ei.value.stream, ei.value.channel) == ("btcusdt@aggTrade", "trades")


# ── plan ─────────────────────────────────────────────────────────────────────────────────────────────
def test_plan_splits_usdm_into_public_and_market_connections(tmp_path):
    rec, _ = _make(tmp_path, [], spot=(), usdm=("AAAUSDT", "BBBUSDT"))
    plan = rec.plan()
    assert {c: (r, len(s)) for c, _, s, r in plan} == {"usdm-market-0": ("market", 6), "usdm-public-0": ("public", 4)}
    flat = [x for _, _, s, _ in plan for x in s]
    assert sorted(flat) == sorted(A.stream_names("usdm", "AAAUSDT", ALL) + A.stream_names("usdm", "BBBUSDT", ALL))
    market = next(s for c, _, s, _ in plan if c == "usdm-market-0")
    assert all(x.split("@", 1)[1].startswith(("aggTrade", "markPrice", "forceOrder")) for x in market)


def test_plan_legacy_routing_is_the_old_single_connection(tmp_path):
    rec, _ = _make(tmp_path, [], spot=(), usdm=("AAAUSDT",), usdm_routing="legacy")
    assert [(c, r, len(s)) for c, _, s, r in rec.plan()] == [("usdm-0", None, 5)]


def test_build_plan_is_pure_and_shared():
    a = build_plan(A, {"usdm": ["X"]}, {"usdm": ALL}, 10, 200)
    b = build_plan(A, {"usdm": ["X"]}, {"usdm": ALL}, 10, 200, routed_usdm=True)
    assert a == b and len(a) == 2


def test_recorder_rejects_unknown_modes(tmp_path):
    with pytest.raises(ValueError):
        _make(tmp_path, [], usdm=("X",), usdm_subscribe="smoke-signal")


# ── recorder with a scripted socket ──────────────────────────────────────────────────────────────────
def _scripts():
    return {
        "/public/": [_env_msg("btcusdt@bookTicker", H.USDM_BOOK), {"result": None, "id": 1}, "DONE"],
        "/market/": [
            {"result": None, "id": 1},
            _env_msg("btcusdt@aggTrade", H.USDM_AGG),
            _env_msg("btcusdt@markPrice@1s", H.USDM_MARK),
            _env_msg("btcusdt@forceOrder", H.USDM_FORCE),
            "DONE",
        ],
    }


def test_message_mode_connects_bare_and_subscribes_exactly_the_streams_of_each_route(tmp_path):
    env = Env()
    env.expected = 2
    rec, env = _make(tmp_path, _scripts(), spot=(), usdm=("BTCUSDT",), env=env)
    asyncio.run(rec.run(env.stop))
    assert sorted(env.urls) == ["wss://fstream.binance.com/market/stream", "wss://fstream.binance.com/public/stream"]
    sent = [json.loads(m) for m in env.sent]
    by_first = {m["params"][0].split("@", 1)[1].split("@")[0][:4]: m["params"] for m in sent}
    assert sorted(len(m["params"]) for m in sent) == [2, 3]
    assert set(by_first["aggT"]) == {"btcusdt@aggTrade", "btcusdt@markPrice@1s", "btcusdt@forceOrder"}
    assert set(by_first["book"]) == {"btcusdt@bookTicker", "btcusdt@depth10@500ms"}
    assert sum(e["type"] == "subscribe_ack" for e in _events(rec)) == 2


def test_url_mode_puts_streams_in_the_url_and_sends_nothing(tmp_path):
    env = Env()
    env.expected = 2
    rec, env = _make(tmp_path, _scripts(), spot=(), usdm=("BTCUSDT",), env=env, usdm_subscribe="url")
    asyncio.run(rec.run(env.stop))
    assert env.sent == [] and all("/stream?streams=" in u for u in env.urls)
    assert sorted(u.split("/stream")[0].rsplit("/", 1)[1] for u in env.urls) == ["market", "public"]


def test_every_requested_channel_is_accounted_even_with_zero_messages(tmp_path):
    scripts = {  # the bug as measured: book arrives, trades/mark/liq never do
        "/public/": [_env_msg("btcusdt@bookTicker", H.USDM_BOOK), _env_msg("btcusdt@bookTicker", H.USDM_BOOK), "DONE"],
        "/market/": ["DONE"],
    }
    env = Env()
    env.expected = 2
    rec, env = _make(tmp_path, scripts, spot=(), usdm=("BTCUSDT",), env=env)
    asyncio.run(rec.run(env.stop))
    rep = rec.channel_report()
    assert set(rep) == {f"usdm/{c}" for c in ALL}
    assert rep["usdm/book"]["received"] == 2 and rep["usdm/book"]["records"] == 2
    for ch in ("trades", "mark", "liq", "depth"):
        assert rep[f"usdm/{ch}"]["received"] == 0 and rep[f"usdm/{ch}"]["streams"] == 1
    state = json.loads(rec.state_path.read_text())
    assert state["channels"]["usdm/trades"]["received"] == 0 and state["received"] == {"usdm/book": 2}


def test_unrecognised_and_subscription_errors_are_counted_and_sampled(tmp_path):
    scripts = {
        "/market/": [
            {"error": {"code": 2, "msg": "Invalid request"}, "id": 1},
            _env_msg("btcusdt@markPrice@1s", {"e": "somethingNew", "s": "BTCUSDT"}),
            _env_msg("btcusdt@aggTrade", {"e": "aggTrade", "s": "BTCUSDT"}),  # malformed: no price
            _env_msg("btcusdt@aggTrade", H.USDM_AGG),
            "DONE",
        ]
    }
    rec, env = _make(tmp_path, scripts, spot=(), usdm=("BTCUSDT",), channels={"usdm": ("trades", "mark")})
    asyncio.run(rec.run(env.stop))
    rep = rec.channel_report()
    assert (
        rep["usdm/mark"]["received"] == 1 and rep["usdm/mark"]["unrecognised"] == 1 and rep["usdm/mark"]["records"] == 0
    )
    assert rep["usdm/trades"]["received"] == 2 and rep["usdm/trades"]["unrecognised"] == 1
    assert rec.subscribe_errors == 1 and rec.parse_errors == 1
    ev = {e["type"]: e for e in _events(rec)}
    assert ev["subscribe_error"]["error"]["code"] == 2 and ev["unrecognised"]["stream"] == "btcusdt@markPrice@1s"
    assert ev["parse_error"]["stream"] == "btcusdt@aggTrade"


# ── silent channel warning ───────────────────────────────────────────────────────────────────────────
def _close(rec):
    for w in rec._writers.values():
        w.close()


def test_silent_channel_raises_one_warning_then_resumes(tmp_path):
    warnings = []
    rec, _ = _make(tmp_path, [], spot=(), usdm=("BTCUSDT",), silent_warn_s=300.0)
    rec._warn = warnings.append
    clock = {"t": 1000.0}
    rec._mono = lambda: clock["t"]
    rec._run_mono = 1000.0

    rec.check_channels()
    assert warnings == []  # nothing is silent yet

    clock["t"] += 301.0
    rec.check_channels()
    rec.check_channels()  # a second check must not repeat the warning
    ev = [e for e in _events(rec) if e["type"] == "channel_silent"]
    assert sorted(e["channel"] for e in ev) == sorted(f"usdm/{c}" for c in ALL)
    assert len(warnings) == 5
    liq = next(e for e in ev if e["channel"] == "usdm/liq")
    trades = next(e for e in ev if e["channel"] == "usdm/trades")
    assert liq["expected_quiet"] is True and trades["expected_quiet"] is False and trades["received"] == 0
    assert any("usdm/trades" in w and "probe-ws" in w for w in warnings)
    assert any("usdm/liq" in w and "normal" in w for w in warnings)

    # data arrives on trades -> resumed (only that channel)
    rec.handle_message("usdm", json.dumps(_env_msg("btcusdt@aggTrade", H.USDM_AGG)), 1, "c")
    rec.check_channels()
    assert [e["channel"] for e in _events(rec) if e["type"] == "channel_resumed"] == ["usdm/trades"]
    clock["t"] += 301.0  # silent again after another 5 minutes: warns again
    rec.check_channels()
    assert sum(e["type"] == "channel_silent" and e["channel"] == "usdm/trades" for e in _events(rec)) == 2
    _close(rec)


def test_status_lists_requested_channels_with_zero_and_warns(tmp_path):
    rec, _ = _make(tmp_path, [], spot=(), usdm=("BTCUSDT",), silent_warn_s=300.0)
    rec._warn = lambda m: None
    clock = {"t": 0.0}
    rec._mono = lambda: clock["t"]
    rec._run_mono = 0.0
    rec.handle_message("usdm", json.dumps(_env_msg("btcusdt@bookTicker", H.USDM_BOOK)), 5, "c")
    clock["t"] = 900.0
    rec.handle_message("usdm", json.dumps(_env_msg("btcusdt@bookTicker", H.USDM_BOOK)), 6, "c")
    rec.log("start", channels=rec.requested(), exchange="binance")
    rec.write_state()
    s = st.collect(rec.root, window_min=10, now_ns=rec._clock_ns() + NS)
    assert s["channels"]["usdm/trades"]["received"] == 0 and s["channels"]["usdm/book"]["received"] == 2
    assert s["channels"]["usdm/trades"]["silent"] is True and s["channels"]["usdm/book"]["silent"] is False
    out = st.render(s)
    assert "0 messaggi" in out and "usdm/trades" in out
    assert any("usdm/trades" in w and "0 MESSAGES" in w and "probe-ws" in w for w in s["warnings"])
    assert any("usdm/liq" in w and "can be normal" in w for w in s["warnings"])
    assert not any("usdm/book" in w for w in s["warnings"])
    _close(rec)


def test_status_flags_a_dead_recorder_and_falls_back_to_the_start_event(tmp_path):
    rec, _ = _make(tmp_path, [], spot=(), usdm=("BTCUSDT",))
    rec.log("start", channels=rec.requested(), exchange="binance")
    s = st.collect(rec.root, now_ns=rec._clock_ns() + NS)
    assert {c["received"] for c in s["channels"].values()} == {None} and "no state.json" in s["warnings"][0]
    assert "n/d" in st.render(s)
    rec.log("heartbeat", window_s=60, counts={}, dropped={}, parse_errors=0, free_bytes=1, disk_tripped=False)
    rec.write_state()
    s = st.collect(rec.root, now_ns=rec._clock_ns() + 1000 * NS)  # state is 1000 s old, heartbeat is 60 s
    assert any("not running" in w for w in s["warnings"])


def test_gb_per_day_by_channel_and_disconnects_by_connection(tmp_path):
    from crypto.record.writer import HourlyGzWriter

    root = tmp_path / "rec"
    w = HourlyGzWriter(root, "binance", "usdm", "trades")
    t0 = 1_700_000_000 * NS
    for i in range(2000):
        w.write({"rx": t0 + i * NS, "ex": None, "ev": None, "s": "BTCUSDT", "id": i, "p": 1.0, "q": 1.0, "side": "b"})
    w.close()
    import os

    for f in root.rglob("*.ndjson.gz"):
        os.utime(f, (t0 / NS + 86400, t0 / NS + 86400))  # the file covers exactly one day
    rates = st.stream_gb_per_day(root)
    size = sum(f.stat().st_size for f in root.rglob("*.ndjson.gz"))
    assert rates["usdm/trades"] == pytest.approx(round(size / 1e9 / (86400 / 86400 + 0.0), 3), abs=1e-3)

    (root / "_meta").mkdir(exist_ok=True)
    now = t0 + 10 * NS
    ev = [
        {"type": "disconnect", "ts_ns": now - NS, "conn": "usdm-public-0", "reason": "X", "planned": False},
        {"type": "disconnect", "ts_ns": now - 2 * NS, "conn": "usdm-public-0", "reason": "Y", "planned": True},
        {"type": "disconnect", "ts_ns": now - NS, "conn": "usdm-market-0", "reason": "Z", "planned": False},
    ]
    (root / "_meta" / "events.jsonl").write_text("\n".join(json.dumps(e) for e in ev))
    s = st.collect(root, now_ns=now)
    assert s["disconnects_by_conn_24h"]["usdm-public-0"] == {"n": 2, "planned": 1, "last_reason": "Y"}
    assert s["disconnects_by_conn_24h"]["usdm-market-0"]["n"] == 1
    assert "disconnects 24 h usdm-public-0: 2" in st.render(s)


# ── disconnect diagnostics ───────────────────────────────────────────────────────────────────────────
def test_disconnect_event_records_what_distinguishes_a_server_drop_from_a_client_stall(tmp_path):
    from websockets.exceptions import ConnectionClosedError

    ok = _env_msg("btcusdt@bookTicker", H.USDM_BOOK)
    scripts = [
        [("t", 5 * NS), ok, ok, ConnectionClosedError(None, None)],  # "no close frame received or sent"
        [("t", 9 * NS), ok, "DONE"],
    ]
    rec, env = _make(tmp_path, scripts, spot=(), usdm=("BTCUSDT",), channels={"usdm": ("book",)})
    asyncio.run(rec.run(env.stop))
    d = next(e for e in _events(rec) if e["type"] == "disconnect")
    assert d["exc_type"] == "ConnectionClosedError" and "no close frame received or sent" in d["reason"]
    assert d["close_rcvd"] is None and d["close_sent"] is None  # nothing was exchanged: the TCP stream just ended
    assert d["msgs_on_conn"] == 2 and d["handle_ms_max"] >= 0 and d["conn_age_s"] is not None
    assert d["since_last_rx_s"] == 0.0 and d["route"] == "public" and d["conn"] == "usdm-public-0"


# ── real websocket server ────────────────────────────────────────────────────────────────────────────
PAYLOAD = {"aggTrade": H.USDM_AGG, "bookTicker": H.USDM_BOOK, "markPrice": H.USDM_MARK, "forceOrder": H.USDM_FORCE}


def _payload(stream):
    name = stream.split("@", 1)[1]
    return H.USDM_DEPTH if name.startswith("depth") else PAYLOAD[name.split("@")[0]]


def _is_public(stream):
    name = stream.split("@", 1)[1]
    return name == "bookTicker" or name.startswith("depth")


def _serve(*, url_streams_ok=True, repeat=3, forever=False):
    """
    Fake Binance USDⓈ-M: `/public/stream` serves bookTicker/depth, `/market/stream` the rest (SUBSCRIBE: ack, or an
    error for a stream of the other category; streams in the URL: served only if `url_streams_ok`). The legacy
    `/stream` serves ONLY the public category and silently nothing else, whatever the way of subscribing.
    """
    seen = {"paths": [], "subscribes": []}

    async def push(ws, streams):
        from websockets.exceptions import ConnectionClosed

        n = 0
        try:
            while forever or n < repeat:  # `forever`: a live market, messages keep coming until the client leaves
                for s in streams:
                    await ws.send(json.dumps({"stream": s, "data": _payload(s)}))
                await asyncio.sleep(0.02)
                n += 1
        except ConnectionClosed:
            pass

    async def handler(ws):
        u = urlparse(ws.request.path)
        route = u.path.strip("/").split("/")[0] if u.path.strip("/") != "stream" else None
        seen["paths"].append(ws.request.path)
        allowed = lambda s: (_is_public(s) if route in ("public", None) else not _is_public(s))  # noqa: E731
        qs = parse_qs(u.query).get("streams")
        if qs:
            streams = qs[0].split("/")
            if route is None or url_streams_ok:
                await push(ws, [s for s in streams if allowed(s)])
            await ws.wait_closed()
            return
        async for raw in ws:
            m = json.loads(raw)
            if m.get("method") != "SUBSCRIBE":
                continue
            seen["subscribes"].append((route, m["params"]))
            if route is not None and not all(allowed(s) for s in m["params"]):
                await ws.send(json.dumps({"error": {"code": 2, "msg": "Invalid request"}, "id": m["id"]}))
                continue
            await ws.send(json.dumps({"result": None, "id": m["id"]}))
            await push(ws, [s for s in m["params"] if allowed(s)])

    return handler, seen


def _run_with_server(handler, coro_factory):
    import websockets.asyncio.server as wss

    async def main():
        async with wss.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            return await coro_factory(BinanceAdapter(futures_ws=f"ws://127.0.0.1:{port}"))

    return asyncio.run(main())


def _connect(url):
    import websockets.asyncio.client as wsc

    return wsc.connect(url, open_timeout=5, proxy=None)


async def _record(adapter, tmp_path, *, until, timeout=10.0, **cfg_kw):
    cfg = RecorderConfig(
        out_dir=tmp_path / "rec",
        symbols={"usdm": ["BTCUSDT"]},
        channels={"usdm": ALL},
        heartbeat_s=0.1,
        min_free_gb=0.0,
        backoff_base_s=0.05,
        **cfg_kw,
    )
    warns = []
    rec = Recorder(cfg, adapter, connect=_connect, warn=warns.append)
    stop = asyncio.Event()
    task = asyncio.create_task(rec.run(stop))
    for _ in range(int(timeout / 0.05)):
        await asyncio.sleep(0.05)
        if until(rec):
            break
    stop.set()
    await task
    return rec, warns


def test_real_socket_routed_message_mode_records_all_five_usdm_channels(tmp_path):
    handler, seen = _serve()
    rec, warns = _run_with_server(
        handler, lambda a: _record(a, tmp_path, until=lambda r: all(r.counts[f"usdm/{c}"] >= 1 for c in ALL))
    )
    for kind in ("trades", "book", "depth", "mark", "liq"):
        assert _records(rec, kind, "usdm"), kind
    assert sorted(seen["paths"]) == ["/market/stream", "/public/stream"]
    assert sorted(r for r, _ in seen["subscribes"]) == ["market", "public"]
    ev = _events(rec)
    assert sum(e["type"] == "subscribe_ack" for e in ev) == 2 and not [e for e in ev if e["type"] == "subscribe_error"]
    assert {e["conn"] for e in ev if e["type"] == "connect"} == {"usdm-public-0", "usdm-market-0"}
    assert warns == [] and rec.channel_report()["usdm/trades"]["received"] >= 1


def test_real_socket_routed_url_mode_also_works_when_the_server_allows_it(tmp_path):
    handler, seen = _serve()
    rec, warns = _run_with_server(
        handler,
        lambda a: _record(
            a, tmp_path, usdm_subscribe="url", until=lambda r: all(r.counts[f"usdm/{c}"] >= 1 for c in ALL)
        ),
    )
    assert all(_records(rec, k, "usdm") for k in ("trades", "mark", "liq")) and seen["subscribes"] == []


def test_real_socket_legacy_endpoint_reproduces_the_bug_and_the_warning_fires(tmp_path):
    """Old single un-routed URL: bookTicker/depth flow, aggTrade/markPrice/forceOrder never do — now visible."""
    handler, _ = _serve(forever=True)
    rec, warns = _run_with_server(
        handler,
        lambda a: _record(
            a,
            tmp_path,
            usdm_routing="legacy",
            usdm_subscribe="url",
            silent_warn_s=0.4,
            until=lambda r: len([e for e in _events(r) if e["type"] == "channel_silent"]) >= 3,
        ),
    )
    assert _records(rec, "book", "usdm") and _records(rec, "depth", "usdm")
    assert (
        not _records(rec, "trades", "usdm") and not _records(rec, "mark", "usdm") and not _records(rec, "liq", "usdm")
    )
    silent = {e["channel"]: e for e in _events(rec) if e["type"] == "channel_silent"}
    assert set(silent) == {"usdm/trades", "usdm/mark", "usdm/liq"}  # book / depth are NOT flagged
    assert silent["usdm/trades"]["received"] == 0 and silent["usdm/liq"]["expected_quiet"] is True
    assert len([w for w in warns if "probe-ws" in w]) == 2  # trades, mark (liq gets the softer text)
    s = st.collect(rec.root, window_min=10, now_ns=rec._clock_ns() + NS)
    assert s["channels"]["usdm/trades"]["received"] == 0 and s["channels"]["usdm/book"]["received"] > 0
    assert "0 messaggi" in st.render(s)


# ── probe-ws ─────────────────────────────────────────────────────────────────────────────────────────
def _probe(handler, *, seconds=0.6, **kw):
    async def go(adapter):
        units = pr.build_units(adapter, usdm=["BTCUSDT", "ETHUSDT"], legacy=True, **kw)
        return await pr.probe(adapter, units, _connect, seconds, raw_chars=80)

    return _run_with_server(handler, go)


def test_probe_reports_per_stream_counts_first_raw_and_a_verdict(tmp_path):
    handler, _ = _serve()
    rep = _probe(handler)
    by = {u["label"]: u for u in rep["units"]}
    assert set(by) == {
        "usdm-market-0 [message]",
        "usdm-public-0 [message]",
        "usdm-market-0 [url]",
        "usdm-public-0 [url]",
        "usdm-0 [legacy]",
    }
    m = by["usdm-market-0 [message]"]
    assert m["streams"]["btcusdt@aggTrade"]["n"] == 3 and m["streams"]["ethusdt@forceOrder"]["n"] == 3
    assert m["streams"]["btcusdt@aggTrade"]["first"].startswith('{"stream": "btcusdt@aggTrade"')
    assert len(m["streams"]["btcusdt@aggTrade"]["first"]) <= 80  # truncated
    assert m["control"] and json.loads(m["control"][0]["raw"]) == {"result": None, "id": 1}
    assert m["channels"]["trades"] == {"streams": 2, "streams_with_data": 2, "messages": 6, "unrecognised": 0}
    assert rep["verdict"]["message"]["ok"] and rep["verdict"]["url"]["ok"] and "legacy" not in rep["verdict"]
    assert rep["ok"] and "message" in rep["conclusion"]
    # the control: the legacy endpoint shows the bug, loudly
    leg = by["usdm-0 [legacy]"]
    assert leg["streams"]["btcusdt@aggTrade"]["n"] == 0 and leg["streams"]["btcusdt@bookTicker"]["n"] == 3
    out = pr.render(rep)
    assert "0 messaggi" in out and "!! nessun messaggio" in out and "VERDETTO" in out
    assert json.loads(pr.to_json(rep))["ok"] is True


def test_probe_tells_which_subscription_mode_works(tmp_path):
    handler, _ = _serve(url_streams_ok=False)  # the routed URL accepts the connection but ignores ?streams=
    rep = _probe(handler)
    assert rep["verdict"]["message"]["ok"] and not rep["verdict"]["url"]["ok"]
    assert any("usdm/trades" in x for x in rep["verdict"]["url"]["missing"])
    assert "message" in rep["conclusion"] and rep["ok"]


def test_probe_fails_loudly_when_no_mode_delivers_or_the_connection_drops(tmp_path):
    async def handler(ws):  # accepts, replies with an error to every SUBSCRIBE, then drops the connection
        async for raw in ws:
            await ws.send(json.dumps({"error": {"code": 2, "msg": "Invalid request"}, "id": json.loads(raw)["id"]}))
            await ws.close(code=1008, reason="policy")

    async def go(adapter):
        units = pr.build_units(adapter, usdm=["BTCUSDT"], modes=("message",))
        return await pr.probe(adapter, units, _connect, 0.8)

    rep = _run_with_server(handler, go)
    assert rep["ok"] is False and not rep["verdict"]["message"]["ok"]
    u = rep["units"][0]
    assert u["control"][0]["kind"] == "error" and "Invalid request" in u["control"][0]["raw"]
    assert u["ended"] and "1008" in (u["ended"]["close_rcvd"] or "")
    assert "CONNESSIONE CHIUSA" in pr.render(rep)


def test_probe_cli_wiring_and_exit_code(monkeypatch, capsys):
    from crypto.record import __main__ as cli

    monkeypatch.setattr(cli, "make_connect", lambda: _connect)  # proxy=None for loopback
    handler, _ = _serve()

    async def go(adapter):
        args = ["probe-ws", "--usdm", "BTCUSDT", "--seconds", "0.6", "--mode", "message", "--json"]
        args += ["--usdm-ws-base", adapter.futures_ws]
        # cli.main() runs its own event loop: do it in a worker thread while the fake server keeps serving here
        return await asyncio.get_running_loop().run_in_executor(None, lambda: cli.main(args))

    rc = _run_with_server(handler, go)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] is True and out["verdict"]["message"]["ok"]
    assert cli.main(["probe-ws"]) == 2  # nothing to probe
