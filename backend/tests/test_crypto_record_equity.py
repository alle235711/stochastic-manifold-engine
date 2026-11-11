"""
C2 Phase 1 — equity recorder (crypto/record_equity): the one parser, exact ns timestamps, credentials, and the
recorder against a LOCAL websocket server speaking the Alpaca market-data protocol (handshake, data, reconnect
with a logged gap, fatal errors, secret never logged). proxy=None: websockets >= 15 would otherwise route even
ws://127.0.0.1 through HTTPS_PROXY (the C1 fix).
"""

import asyncio
import json

import pytest

from crypto.record import status as st
from crypto.record.writer import iter_records
from crypto.record_equity import alpaca, credentials
from crypto.record_equity.runner import EquityRecorder, EquityRecorderConfig

KEY, SEC = "PKTESTKEYID0001", "s3cr3t-value-never-logged"
TRADE = {"T": "t", "S": "SONY", "i": 52983525029461, "x": "V", "p": 23.41, "s": 100, "c": ["@"],
         "t": "2026-11-12T15:30:01.123456789Z", "z": "A"}
QUOTE = {"T": "q", "S": "SONY", "bx": "V", "bp": 23.40, "bs": 3, "ax": "V", "ap": 23.43, "as": 2, "c": ["R"],
         "t": "2026-11-12T15:30:01.5Z", "z": "A"}


# ── protocol and parser ──
def test_rfc3339_ns_is_exact():
    assert alpaca.rfc3339_ns("2026-11-12T15:30:01.123456789Z") == 1794497401123456789
    assert alpaca.rfc3339_ns("2026-11-12T15:30:01Z") == 1794497401000000000
    assert alpaca.rfc3339_ns("2026-11-12T15:30:01.5Z") == 1794497401500000000
    assert alpaca.rfc3339_ns("2026-11-12T10:30:01.5-05:00") == 1794497401500000000
    for bad in ("2026-11-12 15:30:01Z", "2026-11-12T15:30:01", "2026-11-12T15:30:01.x1Z", None, 5):
        with pytest.raises(alpaca.ParseError):
            alpaca.rfc3339_ns(bad)


def test_classify_and_the_one_parser():
    frame = [TRADE, QUOTE, {"T": "x", "S": "SONY", "t": "2026-11-12T15:30:02Z"}, {"T": "success", "msg": "connected"},
             {"T": "success", "msg": "authenticated"}, {"T": "subscription", "trades": ["SONY"]},
             {"T": "error", "code": 402, "msg": "auth failed"}, {"T": "b"}, 7]
    kinds = [k for k, _ in alpaca.classify(frame)]
    assert kinds == ["trade", "quote", "corr", "connected", "authenticated", "subscription", "error", "other", "other"]
    t = alpaca.to_record("trade", {**TRADE, "unknown_new_field": 1}, 99)
    assert t == {"rx": 99, "exn": 1794497401123456789, "s": "SONY", "p": 23.41, "q": 100.0, "x": "V",
                 "i": 52983525029461, "c": ["@"], "z": "A"}
    q = alpaca.to_record("quote", QUOTE, 100)
    assert (q["b"], q["bq"], q["a"], q["aq"], q["exn"]) == (23.40, 3.0, 23.43, 2.0, 1794497401500000000)
    with pytest.raises(alpaca.ParseError):
        alpaca.to_record("quote", {**QUOTE, "bp": "23.4"}, 1)
    with pytest.raises(alpaca.ParseError):
        alpaca.to_record("trade", {k: v for k, v in TRADE.items() if k != "S"}, 1)


def test_auth_and_subscribe_frames():
    assert json.loads(alpaca.auth_message("k", "s")) == {"action": "auth", "key": "k", "secret": "s"}
    assert json.loads(alpaca.subscribe_message(["sony", "SONY", "gdx"])) == {
        "action": "subscribe", "trades": ["GDX", "SONY"], "quotes": ["GDX", "SONY"]}
    assert alpaca.stream_url("iex") == "wss://stream.data.alpaca.markets/v2/iex"
    with pytest.raises(ValueError):
        alpaca.stream_url("crypto")


# ── credentials ──
def test_credentials_env_first_then_dotenv_and_redaction(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("ALPACA_API_KEY_ID=fromfile\nALPACA_API_SECRET_KEY=filesecret\nOTHER=x\n")
    assert credentials.load({}, env_file) == ("fromfile", "filesecret")
    assert credentials.load({"ALPACA_API_KEY_ID": "e", "ALPACA_API_SECRET_KEY": "f"}, env_file) == ("e", "f")
    with pytest.raises(credentials.MissingCredentials):
        credentials.load({}, tmp_path / "missing.env")
    assert credentials.redact(f"bad {SEC} and {KEY}", KEY, SEC) == "bad *** and ***"


# ── recorder against a local server ──
def _serve_and_record(tmp_path, handler, *, run_until, cfg_kw=None, active=lambda t: True):
    import websockets.asyncio.client as wsc
    import websockets.asyncio.server as wss

    async def main():
        async with wss.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            cfg = EquityRecorderConfig(out_dir=tmp_path / "eq", symbols=["sony", "GDX"],
                                       base_url=f"ws://127.0.0.1:{port}", backoff_base_s=0.05, heartbeat_s=3600,
                                       min_free_gb=0.0, **(cfg_kw or {}))
            rec = EquityRecorder(cfg, (KEY, SEC), connect=lambda url: wsc.connect(url, open_timeout=5, proxy=None),
                                 active=active)
            stop = asyncio.Event()
            task = asyncio.create_task(rec.run(stop))
            for _ in range(200):
                await asyncio.sleep(0.05)
                if run_until(rec) or task.done():
                    break
            stop.set()
            code = await task
            return rec, code

    return asyncio.run(main())


def _handshake_server(state, on_ready):
    async def handler(ws):
        state["conns"] += 1
        state["paths"].append(ws.request.path)
        await ws.send(json.dumps([{"T": "success", "msg": "connected"}]))
        auth = json.loads(await ws.recv())
        state["auth"].append(auth)
        if auth.get("secret") != SEC:
            await ws.send(json.dumps([{"T": "error", "code": 402, "msg": "auth failed"}]))
            return
        await ws.send(json.dumps([{"T": "success", "msg": "authenticated"}]))
        sub = json.loads(await ws.recv())
        state["subs"].append(sub)
        await ws.send(json.dumps([{"T": "subscription", "trades": sub["trades"], "quotes": sub["quotes"]}]))
        await on_ready(ws, state["conns"])

    return handler


def _events(root):
    return [json.loads(x) for x in (root / "_meta" / "events.jsonl").read_text().splitlines()]


def _recs(root, kind):
    out = []
    for f in sorted((root / "alpaca" / "iex" / kind).rglob("*.ndjson.gz")):
        out += list(iter_records(f))
    return out


def test_handshake_data_reconnect_gap_and_secret_never_logged(tmp_path):
    state = {"conns": 0, "auth": [], "subs": [], "paths": []}

    async def on_ready(ws, n):
        if n == 1:
            await ws.send(json.dumps([TRADE, QUOTE]))
            await asyncio.sleep(0.05)
            await ws.close(code=1011)
        else:
            await ws.send(json.dumps([{**QUOTE, "bp": 23.39}]))
            await ws.wait_closed()

    rec, code = _serve_and_record(tmp_path, _handshake_server(state, on_ready),
                                  run_until=lambda r: r.counts["quotes"] >= 2)
    root = tmp_path / "eq"
    assert code == 0 and state["conns"] == 2 and state["paths"][0] == "/v2/iex"
    assert state["auth"][0] == {"action": "auth", "key": KEY, "secret": SEC}
    assert state["subs"][0] == {"action": "subscribe", "trades": ["GDX", "SONY"], "quotes": ["GDX", "SONY"]}
    assert [r["b"] for r in _recs(root, "quotes")] == [23.40, 23.39]
    t = _recs(root, "trades")
    assert len(t) == 1 and t[0]["exn"] == 1794497401123456789 and t[0]["rx"] > 1.6e18
    ev = _events(root)
    types = [e["type"] for e in ev]
    assert types.count("connect") == 2 and types.count("gap") == 1 and types.count("subscribed") == 2
    gap = next(e for e in ev if e["type"] == "gap")
    assert gap["market"] == "iex" and gap["end_ns"] > gap["start_ns"]
    text = (root / "_meta" / "events.jsonl").read_text() + (root / "_meta" / "state.json").read_text()
    assert SEC not in text and KEY not in text
    s = st.collect(root)
    assert s["gaps_total"] == 1 and "iex/quotes" in s["bytes_by_stream"]


def test_fatal_auth_error_stops_the_recorder_with_a_reason(tmp_path):
    state = {"conns": 0}

    async def bad_handler(ws):
        state["conns"] += 1
        await ws.send(json.dumps([{"T": "success", "msg": "connected"}]))
        await ws.recv()
        await ws.send(json.dumps([{"T": "error", "code": 402, "msg": f"auth failed for {SEC}"}]))
        await ws.wait_closed()

    rec, code = _serve_and_record(tmp_path, bad_handler, run_until=lambda r: r.fatal is not None)
    assert code == 3 and rec.fatal.startswith("402") and state["conns"] == 1
    ev = _events(tmp_path / "eq")
    assert any(e["type"] == "fatal" for e in ev)
    assert SEC not in (tmp_path / "eq" / "_meta" / "events.jsonl").read_text()


def test_connection_limit_waits_the_long_backoff(tmp_path):
    sleeps = []

    async def handler(ws):
        await ws.send(json.dumps([{"T": "error", "code": 406, "msg": "connection limit exceeded"}]))
        await ws.wait_closed()

    import websockets.asyncio.client as wsc
    import websockets.asyncio.server as wss

    async def main():
        async with wss.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            cfg = EquityRecorderConfig(out_dir=tmp_path / "eq", symbols=["SONY"], base_url=f"ws://127.0.0.1:{port}",
                                       heartbeat_s=3600, min_free_gb=0.0, conn_limit_backoff_s=123.0)
            stop = asyncio.Event()

            async def sleep(d):
                if d == 3600:
                    await asyncio.Event().wait()
                sleeps.append(d)
                stop.set()

            rec = EquityRecorder(cfg, (KEY, SEC), connect=lambda url: wsc.connect(url, open_timeout=5, proxy=None),
                                 active=lambda t: True, sleep=sleep)
            await asyncio.wait_for(rec.run(stop), 10)

    asyncio.run(main())
    assert sleeps == [123.0]


def test_stale_only_inside_a_session_and_symbol_limit(tmp_path):
    state = {"conns": 0, "auth": [], "subs": [], "paths": []}

    async def on_ready(ws, n):
        await ws.wait_closed()  # silent stream

    rec, _ = _serve_and_record(tmp_path / "a", _handshake_server(state, on_ready), cfg_kw={"stale_s": 0.2},
                               run_until=lambda r: state["conns"] >= 2, active=lambda t: True)
    assert state["conns"] >= 2  # in session: silence => reconnect
    state2 = {"conns": 0, "auth": [], "subs": [], "paths": []}
    rec, _ = _serve_and_record(tmp_path / "b", _handshake_server(state2, on_ready), cfg_kw={"stale_s": 0.2},
                               run_until=lambda r: False, active=lambda t: False)
    assert state2["conns"] == 1  # closed market: silence is normal
    with pytest.raises(ValueError):
        EquityRecorder(EquityRecorderConfig(out_dir=tmp_path / "c", symbols=[f"S{i}" for i in range(31)]),
                       (KEY, SEC), connect=lambda u: None, active=lambda t: True)


def test_cli_status_and_missing_credentials(tmp_path, monkeypatch, capsys):
    from crypto.record_equity import __main__ as cli

    monkeypatch.delenv("ALPACA_API_KEY_ID", raising=False)
    monkeypatch.delenv("ALPACA_API_SECRET_KEY", raising=False)
    real = credentials.load
    monkeypatch.setattr(cli.credentials, "load", lambda *a, **k: real({}, tmp_path / "none.env"))
    assert cli.main(["run", "--symbols", "SONY", "--out", str(tmp_path / "eq")]) == 2
    assert "ALPACA_API_KEY_ID" in capsys.readouterr().err
    (tmp_path / "eq" / "_meta").mkdir(parents=True)
    (tmp_path / "eq" / "_meta" / "state.json").write_text(json.dumps({"fatal": "402 x", "symbols": ["SONY"]}))
    assert cli.main(["status", "--dir", str(tmp_path / "eq"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["fatal"] == "402 x"
