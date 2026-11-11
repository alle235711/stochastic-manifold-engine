"""Recorder: serialization, hourly gz writer, disk guard, reconnect + gap logging, depth throttle, status."""

import asyncio
import gzip
import json
from types import SimpleNamespace


from crypto.adapters import BinanceAdapter
from crypto.adapters import binance as bn
from crypto.record import status as st
from crypto.record.runner import Recorder, RecorderConfig
from crypto.record.serialize import kind_of, to_record
from crypto.record.writer import DiskGuard, HourlyGzWriter, hour_path, iter_records
import crypto_helpers as H

NS = 1_000_000_000
A = BinanceAdapter()


# ── serialization ──
def test_every_event_type_serialises_to_json_with_timestamps():
    evs = [
        bn.parse_spot_trade(H.SPOT_TRADE, 5),
        bn.parse_usdm_agg_trade(H.USDM_AGG, 5),
        bn.parse_spot_book_ticker(H.SPOT_BOOK, 5),
        bn.parse_usdm_book_ticker(H.USDM_BOOK, 5),
        bn.parse_spot_partial_depth(H.SPOT_DEPTH, "X", 5),
        bn.parse_usdm_partial_depth(H.USDM_DEPTH, 5),
        bn.parse_mark_price(H.USDM_MARK, 5),
        bn.parse_force_order(H.USDM_FORCE, 5),
    ]
    assert [kind_of(e) for e in evs] == ["trades", "trades", "book", "book", "depth", "depth", "mark", "liq"]
    for e in evs:
        rec = json.loads(json.dumps(to_record(e)))
        assert rec["rx"] == 5 and rec["s"] and "ex" in rec and "ev" in rec  # both clocks always present
    t = to_record(evs[0])
    assert (t["side"], t["k"], t["ex"], t["ev"]) == ("s", "trade", 1672515782136, 1672515782136)
    assert to_record(evs[2])["ex"] is None  # spot bookTicker: honestly null
    assert to_record(evs[6])["fr"] == 0.00038167 and to_record(evs[7])["side"] == "SELL"


# ── writer ──
def test_hourly_rotation_files_and_roundtrip(tmp_path):
    w = HourlyGzWriter(tmp_path, "binance", "spot", "trades")
    h0, h1 = 1_700_000_000 * NS, (1_700_000_000 + 3600) * NS
    w.write({"rx": h0, "s": "A", "n": 1})
    w.write({"rx": h0 + NS, "s": "B", "n": 2})
    w.write({"rx": h1, "s": "A", "n": 3})
    w.close()
    p0, p1 = hour_path(tmp_path, "binance", "spot", "trades", h0), hour_path(tmp_path, "binance", "spot", "trades", h1)
    assert p0 != p1 and p0.name.endswith("_22.ndjson.gz") and p0.parent.name == "2023-11-14"
    assert [r["n"] for r in iter_records(p0)] == [1, 2] and [r["n"] for r in iter_records(p1)] == [3]


def test_restart_in_same_hour_appends_a_gzip_member(tmp_path):
    h = 1_700_000_000 * NS
    for n in (1, 2):
        w = HourlyGzWriter(tmp_path, "binance", "spot", "book")
        w.write({"rx": h + n, "n": n})
        w.close()
    p = hour_path(tmp_path, "binance", "spot", "book", h)
    assert [r["n"] for r in iter_records(p)] == [1, 2]
    assert gzip.decompress(p.read_bytes()).count(b"\n") == 2  # valid multi-member gzip


def test_sync_flush_makes_a_live_file_readable_and_truncation_is_tolerated(tmp_path):
    clock = {"t": 0.0}
    w = HourlyGzWriter(tmp_path, "binance", "spot", "book", flush_s=5.0, clock=lambda: clock["t"])
    h = 1_700_000_000 * NS
    w.write({"rx": h, "n": 1})
    clock["t"] = 6.0
    w.write({"rx": h + 1, "n": 2})  # triggers the periodic sync flush
    p = hour_path(tmp_path, "binance", "spot", "book", h)
    snap = tmp_path / "snap.ndjson.gz"
    snap.write_bytes(p.read_bytes())  # copy of a still-open file
    assert [r["n"] for r in iter_records(snap)][:2] == [1, 2]
    data = p.read_bytes()
    snap.write_bytes(data[:-6])  # chop a few bytes of the tail
    list(iter_records(snap))  # must not raise
    w.close()


# ── disk guard ──
def test_disk_guard_trips_below_threshold_and_resumes_with_hysteresis(tmp_path):
    free = {"v": 10_000}
    changes = []
    t = {"now": 0.0}

    def usage(_p):
        return SimpleNamespace(free=free["v"])

    g = DiskGuard(
        tmp_path,
        1000,
        check_interval_s=10,
        usage=usage,
        clock=lambda: t["now"],
        on_change=lambda a, b: changes.append((a, b)),
    )
    assert g.ok()
    free["v"] = 900
    assert g.ok()  # cached: interval not elapsed
    t["now"] = 11
    assert not g.ok() and changes == [(True, 900)]
    free["v"] = 1050
    t["now"] = 22
    assert not g.ok()  # above min but inside the hysteresis band
    free["v"] = 1200
    t["now"] = 33
    assert g.ok() and changes[-1] == (False, 1200)


# ── runner ──
class FakeWS:
    def __init__(self, script, env):
        self.script, self.env = list(script), env

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def send(self, msg):
        self.env.sent.append(msg)

    async def recv(self):
        while self.script:
            item = self.script.pop(0)
            if isinstance(item, tuple) and item[0] == "t":
                self.env.t = item[1]
                continue
            if item == "STOP":
                self.env.stop.set()
                await asyncio.Event().wait()
            if item == "DONE":  # stop once every connection of the plan has played its script
                self.env.done += 1
                if self.env.done >= self.env.expected:
                    self.env.stop.set()
                await asyncio.Event().wait()
            if isinstance(item, BaseException):
                raise item
            return item if isinstance(item, str) else json.dumps(item)
        await asyncio.Event().wait()


class Env:
    def __init__(self):
        self.t = 0
        self.stop = asyncio.Event()
        self.sleeps = []
        self.attempts = 0
        self.sent = []  # SUBSCRIBE messages sent by the recorder
        self.urls = []
        self.done = 0
        self.expected = 1


def _make(tmp_path, scripts, *, spot=("BTCUSDT",), usdm=(), channels=None, env=None, **cfg_kw):
    env = env or Env()
    it = iter(scripts) if not isinstance(scripts, dict) else None

    def connect(url):
        env.attempts += 1
        env.urls.append(url)
        if it is None:  # {url substring: script}: deterministic whatever the order the connections open in
            s = next(v for k, v in scripts.items() if k in url)
        else:
            s = next(it)
        if isinstance(s, BaseException):

            class Boom:
                async def __aenter__(self_):
                    raise s

                async def __aexit__(self_, *a):
                    return False

            return Boom()
        return FakeWS(s, env)

    async def sleep(d):
        if d == 3600:  # the heartbeat timer: never fires inside a test
            await asyncio.Event().wait()
        env.sleeps.append(d)
        await asyncio.sleep(0)

    cfg = RecorderConfig(
        out_dir=tmp_path / "rec",
        symbols={k: v for k, v in (("spot", spot), ("usdm", usdm)) if v},
        channels=channels or {"spot": ("trades", "book", "depth"), "usdm": ("trades", "book", "depth", "mark", "liq")},
        heartbeat_s=3600,
        **cfg_kw,
    )
    rec = Recorder(
        cfg, A, connect=connect, clock_ns=lambda: env.t, sleep=sleep, disk_usage=lambda p: SimpleNamespace(free=10**12)
    )
    return rec, env


def _env_msg(stream, data):
    return {"stream": stream, "data": data}


def _events(rec):
    return [json.loads(x) for x in rec.events_path.read_text().splitlines()]


def _records(rec, kind, market="spot"):
    out = []
    for f in sorted((rec.root / "binance" / market / kind).rglob("*.ndjson.gz")):
        out += list(iter_records(f))
    return out


def test_reconnect_logs_disconnect_and_gap_with_exact_duration(tmp_path):
    trade = lambda p: _env_msg("btcusdt@trade", {**H.SPOT_TRADE, "s": "BTCUSDT", "p": str(p)})  # noqa: E731
    s1 = [("t", 10 * NS), trade(1), ("t", 20 * NS), trade(2), ConnectionResetError("boom")]
    s2 = [("t", 50 * NS), trade(3), "STOP"]
    rec, env = _make(tmp_path, [s1, s2])
    asyncio.run(rec.run(env.stop))
    ev = _events(rec)
    types = [e["type"] for e in ev]
    assert types[0] == "start" and types.count("connect") == 2 and types[-1] == "stop"
    dis = next(e for e in ev if e["type"] == "disconnect")
    assert "boom" in dis["reason"] and dis["planned"] is False
    gap = next(e for e in ev if e["type"] == "gap")
    assert (
        gap["start_ns"] == 20 * NS
        and gap["end_ns"] == 50 * NS
        and gap["duration_s"] == 30.0
        and "boom" in gap["reason"]
    )
    assert [r["p"] for r in _records(rec, "trades")] == [1.0, 2.0, 3.0]
    assert env.sleeps == [1.0] and rec.gaps == 1 and rec.gap_seconds == 30.0


def test_backoff_grows_then_caps_and_resets_after_a_message(tmp_path):
    trade = _env_msg("btcusdt@trade", {**H.SPOT_TRADE, "s": "BTCUSDT"})
    fails = [OSError("down")] * 8
    rec, env = _make(
        tmp_path, [*fails, [trade, ConnectionResetError("x")], OSError("down"), [trade, "STOP"]], backoff_max_s=60.0
    )
    asyncio.run(rec.run(env.stop))
    assert env.sleeps[:8] == [1, 2, 4, 8, 16, 32, 60, 60]
    assert env.sleeps[8] == 1 and env.sleeps[9] == 2  # restarted from the base after a message, then grows again
    gaps = [e for e in _events(rec) if e["type"] == "gap"]
    assert len(gaps) == 2  # one gap per RECOVERY (2), not per failed attempt (10)


def test_server_shutdown_is_a_planned_reconnect_without_backoff(tmp_path):
    trade = _env_msg("btcusdt@trade", {**H.SPOT_TRADE, "s": "BTCUSDT"})
    shutdown = json.dumps({"stream": "!serverShutdown", "data": {"e": "serverShutdown", "E": 1}})
    rec, env = _make(tmp_path, [[trade, shutdown], [trade, "STOP"]])
    asyncio.run(rec.run(env.stop))
    dis = next(e for e in _events(rec) if e["type"] == "disconnect")
    assert dis["planned"] is True and dis["reason"] == "planned:serverShutdown" and env.sleeps == [0]


def test_stale_stream_triggers_reconnect(tmp_path):
    trade = _env_msg("btcusdt@trade", {**H.SPOT_TRADE, "s": "BTCUSDT"})

    class Silent(FakeWS):
        async def recv(self):
            if self.script:
                return await super().recv()
            await asyncio.sleep(1)  # longer than stale_s below

    rec, env = _make(tmp_path, [[trade], [trade, "STOP"]], stale_s=0.05)
    orig = rec._connect
    calls = {"n": 0}

    def connect(url):
        calls["n"] += 1
        return Silent([trade], env) if calls["n"] == 1 else orig(url)

    rec._connect = connect
    asyncio.run(rec.run(env.stop))
    assert any("no message for" in e.get("reason", "") for e in _events(rec) if e["type"] == "disconnect")


def test_parse_errors_are_counted_and_sampled_but_never_fatal(tmp_path):
    good = _env_msg("btcusdt@trade", {**H.SPOT_TRADE, "s": "BTCUSDT"})
    bad = _env_msg("btcusdt@trade", {"e": "trade", "s": "BTCUSDT"})
    rec, env = _make(tmp_path, [[bad, "{not json", good, "STOP"]], parse_error_samples=1)
    asyncio.run(rec.run(env.stop))
    assert rec.parse_errors == 2 and len(_records(rec, "trades")) == 1
    assert sum(1 for e in _events(rec) if e["type"] == "parse_error") == 1


def test_depth_snapshots_are_throttled_per_symbol(tmp_path):
    d = lambda: _env_msg("btcusdt@depth10", H.SPOT_DEPTH)  # noqa: E731
    script = [("t", 1 * NS), d(), ("t", int(1.3 * NS)), d(), ("t", int(2.1 * NS)), d(), "STOP"]
    rec, env = _make(tmp_path, [script], depth_interval_s=1.0)
    asyncio.run(rec.run(env.stop))
    got = _records(rec, "depth")
    assert [r["rx"] for r in got] == [1 * NS, int(2.1 * NS)] and rec.depth_skipped == 1
    assert got[0]["bids"][0] == [0.0024, 10.0]


def test_usdm_streams_land_in_their_own_market_and_kind_files(tmp_path):
    scripts = {
        "/public/": [_env_msg("btcusdt@bookTicker", H.USDM_BOOK), "DONE"],
        "/market/": [
            _env_msg("btcusdt@aggTrade", H.USDM_AGG),
            _env_msg("btcusdt@markPrice@1s", H.USDM_MARK),
            _env_msg("btcusdt@forceOrder", H.USDM_FORCE),
            "DONE",
        ],
    }
    env = Env()
    env.expected = 2
    rec, env = _make(tmp_path, scripts, spot=(), usdm=("BTCUSDT",), env=env)
    asyncio.run(rec.run(env.stop))
    for kind in ("trades", "book", "mark", "liq"):
        assert len(_records(rec, kind, "usdm")) == 1
    assert _records(rec, "mark", "usdm")[0]["fr"] == 0.00038167


def test_disk_guard_stops_writing_and_logs_then_resumes(tmp_path):
    trade = lambda n: _env_msg("btcusdt@trade", {**H.SPOT_TRADE, "s": "BTCUSDT", "t": n})  # noqa: E731
    free = {"v": 10**12}
    rec, env = _make(tmp_path, [[trade(1), trade(2), trade(3), trade(4), "STOP"]], min_free_gb=1.0, disk_check_s=0.0)
    rec.guard._usage = lambda p: SimpleNamespace(free=free["v"])

    seen = []
    orig = rec.handle_message

    def handle(market, raw, rx, conn=""):
        n = len(seen)
        seen.append(n)
        free["v"] = {0: 10**12, 1: 5 * 10**8, 2: 5 * 10**8, 3: 3 * 10**12}[n]  # ok, low, low, recovered
        return orig(market, raw, rx, conn)

    rec.handle_message = handle
    asyncio.run(rec.run(env.stop))
    assert [r["id"] for r in _records(rec, "trades")] == [1, 4]
    assert rec.dropped["spot/trades"] == 2
    dg = [e for e in _events(rec) if e["type"] == "disk_guard"]
    assert [e["tripped"] for e in dg] == [True, False] and dg[0]["min_free_bytes"] == 10**9


def test_connection_plan_chunks_streams(tmp_path):
    rec, _ = _make(tmp_path, [], spot=("AAAUSDT", "BBBUSDT", "CCCUSDT"), max_streams_per_conn=4)
    plan = rec.plan()
    assert [(c, len(s), r) for c, _, s, r in plan] == [("spot-0", 4, None), ("spot-1", 4, None), ("spot-2", 1, None)]


def test_heartbeat_state_and_status(tmp_path):
    trade = _env_msg("btcusdt@trade", {**H.SPOT_TRADE, "s": "BTCUSDT"})
    rec, env = _make(tmp_path, [[("t", 5 * NS), trade, ConnectionResetError("x")], [("t", 9 * NS), trade, "STOP"]])
    asyncio.run(rec.run(env.stop))
    rec.counts.update({})
    rec.log(
        "heartbeat",
        window_s=60,
        counts={"spot/trades": 120, "spot/book": 600},
        dropped={},
        parse_errors=0,
        free_bytes=10**9,
        disk_tripped=False,
        connected=1,
        gaps=1,
    )
    s = st.collect(rec.root, window_min=10, now_ns=rec._clock_ns() + NS)
    assert s["rates_per_s_last_window"] == {"spot/book": 10.0, "spot/trades": 2.0}
    assert s["gaps_total"] == 1 and s["gap_seconds_total"] == 4.0 and s["bytes_on_disk"] > 0
    assert "spot/trades" in st.render(s) and "gaps" in st.render(s)
    state = json.loads(rec.state_path.read_text())
    assert state["counts"]["spot/trades"] == 2 and state["gaps"] == 1


def test_real_websocket_roundtrip_with_reconnect_against_a_local_server(tmp_path):
    """
    No fakes on the wire: websockets 16 client <-> local server speaking the combined-stream format.

    Host independence: the disk guard is disabled (min_free_gb=0.0) because this test writes to the real
    filesystem through shutil.disk_usage — with the default 5 GB threshold it failed on a machine with 4.41 GB
    free (every record dropped: [] == [1, 2, 3]). proxy=None because websockets >= 15 routes even ws://127.0.0.1
    through HTTPS_PROXY / system proxies unless NO_PROXY excludes loopback.
    """
    import websockets.asyncio.client as wsc
    import websockets.asyncio.server as wss

    def trade(i):
        return json.dumps({"stream": "btcusdt@trade", "data": {**H.SPOT_TRADE, "s": "BTCUSDT", "t": i}})

    state = {"conns": 0}

    async def handler(ws):
        state["conns"] += 1
        if state["conns"] == 1:
            await ws.send(trade(1))
            await ws.send(trade(2))
            await asyncio.sleep(0.05)
            await ws.close(code=1011)  # server drops the first connection
        else:
            await ws.send(trade(3))
            await ws.wait_closed()

    async def main():
        async with wss.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            adapter = BinanceAdapter(spot_ws=f"ws://127.0.0.1:{port}")
            cfg = RecorderConfig(
                out_dir=tmp_path / "rec",
                symbols={"spot": ["BTCUSDT"]},
                channels={"spot": ("trades",)},
                backoff_base_s=0.05,
                heartbeat_s=3600,
                min_free_gb=0.0,
            )
            rec = Recorder(cfg, adapter, connect=lambda url: wsc.connect(url, open_timeout=5, proxy=None))
            stop = asyncio.Event()
            task = asyncio.create_task(rec.run(stop))
            for _ in range(100):
                await asyncio.sleep(0.05)
                if rec.counts["spot/trades"] >= 3:
                    break
            stop.set()
            await task
            return rec

    rec = asyncio.run(main())
    assert [r["id"] for r in _records(rec, "trades")] == [1, 2, 3]
    ev = _events(rec)
    assert sum(e["type"] == "connect" for e in ev) == 2 and sum(e["type"] == "gap" for e in ev) == 1
    assert all(r["rx"] > 1.6e18 and r["ex"] == 1672515782136 for r in _records(rec, "trades"))
