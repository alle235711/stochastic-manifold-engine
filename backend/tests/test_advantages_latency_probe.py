"""Tests of docs/research/advantages/latency_probe.py (no network: 127.0.0.1 fake servers only)."""
import ast
import base64
import hashlib
import importlib.util
import json
import socket
import struct
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "docs" / "research" / "advantages" / "latency_probe.py"
spec = importlib.util.spec_from_file_location("latency_probe", SCRIPT)
lp = importlib.util.module_from_spec(spec)
sys.modules["latency_probe"] = lp
spec.loader.exec_module(lp)

SENT_PRICE = "98765.4321"
SENT_SIZE = "1.23456"


@pytest.fixture(autouse=True)
def _reset():
    lp.STOP.clear()
    lp.PROXY = None
    yield
    lp.STOP.clear()


# ---------------------------------------------------------------- quantiles / parsers
def test_quantile_known_arrays():
    xs = [5, 1, 3, 2, 4]
    assert lp.quantile(xs, 0.5) == 3
    assert lp.quantile(xs, 0.0) == 1
    assert lp.quantile(xs, 1.0) == 5
    assert lp.quantile(xs, 0.25) == 2
    assert lp.quantile([10, 20], 0.5) == 15
    assert lp.quantile(list(range(101)), 0.9) == pytest.approx(90)
    assert lp.quantile([7], 0.99) == 7
    assert lp.quantile([], 0.5) is None


def test_timestamp_parsers():
    assert lp.parse_ms(1700000000123) == 1700000000123.0
    assert lp.parse_ms("1700000000123") == 1700000000123.0
    # 2023-11-14T22:13:20Z == 1700000000 s
    assert lp.parse_rfc3339_ms("2023-11-14T22:13:20Z") == 1700000000000.0
    assert lp.parse_rfc3339_ms("2023-11-14T22:13:20.123456Z") == pytest.approx(1700000000123.456)
    assert lp.parse_rfc3339_ms("2023-11-14T22:13:20.5+01:00") == pytest.approx(1700000000500.0 - 3600000)
    assert lp.parse_rfc3339_ms("2023-11-14T22:13:20.123456789Z") == pytest.approx(1700000000123.456789)
    with pytest.raises(ValueError):
        lp.parse_rfc3339_ms("nonsense")


def test_venue_extractors_formats():
    k, t = lp.EXTRACTORS["binance_spot"]({"e": "trade", "E": 1700000000123, "p": SENT_PRICE})
    assert (k, t) == ("trade", [1700000000123.0])
    k, t = lp.EXTRACTORS["hyperliquid"]({"channel": "trades", "data": [{"time": 5, "px": "1"}, {"time": 6}]})
    assert (k, t) == ("trade", [5.0, 6.0])
    assert lp.EXTRACTORS["hyperliquid"]({"channel": "trades", "isSnapshot": True, "data": [{"time": 5}]})[0] == "skip"
    k, t = lp.EXTRACTORS["kraken_spot"]({"channel": "trade", "type": "update",
                                         "data": [{"timestamp": "2023-11-14T22:13:20.123456Z"}]})
    assert k == "trade" and t[0] == pytest.approx(1700000000123.456)
    assert lp.EXTRACTORS["kraken_spot"]({"channel": "trade", "type": "snapshot", "data": []})[0] == "skip"
    assert lp.EXTRACTORS["kraken_futures"]({"feed": "trade", "time": 7})[0] == "trade"
    assert lp.EXTRACTORS["kraken_futures"]({"feed": "trade_snapshot", "time": 7})[0] == "skip"
    assert lp.EXTRACTORS["okx_eea"]({"arg": {"channel": "trades"}, "data": [{"ts": "1700000000123"}]}) == \
        ("trade", [1700000000123.0])
    assert lp.EXTRACTORS["coinbase_exchange"]({"type": "match", "time": "2023-11-14T22:13:20.000001Z"})[0] == "trade"
    assert lp.EXTRACTORS["coinbase_exchange"]({"type": "last_match", "time": "2023-11-14T22:13:20Z"})[0] == "skip"


# ---------------------------------------------------------------- SNTP
def _ntp_ts(t):
    t += lp.NTP_EPOCH_DELTA
    return struct.pack("!II", int(t), int((t - int(t)) * 2 ** 32))


def test_parse_sntp_response_exact():
    pkt = bytearray(48)
    pkt[0] = 0x24  # mode 4
    pkt[1] = 2
    pkt[32:40] = _ntp_ts(1000.6)
    pkt[40:48] = _ntp_ts(1000.6)
    off, dly = lp.parse_sntp_response(bytes(pkt), 1000.0, 1000.2)
    assert off == pytest.approx(0.5, abs=1e-6)
    assert dly == pytest.approx(0.2, abs=1e-6)
    pkt[1] = 0  # kiss of death
    with pytest.raises(ValueError):
        lp.parse_sntp_response(bytes(pkt), 1000.0, 1000.2)
    with pytest.raises(ValueError):
        lp.parse_sntp_response(b"\x24" * 10, 0, 0)


def test_sntp_fake_server_offset():
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", 0))
    port = srv.getsockname()[1]

    def serve():
        data, addr = srv.recvfrom(512)
        now = time.time() + 0.5
        pkt = bytearray(48)
        pkt[0], pkt[1] = 0x24, 2
        pkt[32:40] = _ntp_ts(now)
        pkt[40:48] = _ntp_ts(now)
        srv.sendto(bytes(pkt), addr)

    th = threading.Thread(target=serve, daemon=True)
    th.start()
    res = lp.stage_clock(servers=("127.0.0.1",), port=port, timeout=2.0)
    th.join(2)
    srv.close()
    assert res["offset_ms_median"] == pytest.approx(500, abs=50)
    assert res["delay_ms_median"] < 100
    assert not res["errors"]


def test_sntp_blocked_udp_records_error():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens there
    res = lp.stage_clock(servers=("127.0.0.1",), port=port, timeout=0.5)
    assert res["offset_ms_median"] is None
    assert res["errors"] and "error" in res


# ---------------------------------------------------------------- HTTP timing
class FakeHttp:
    def __init__(self, status=200, date=True):
        self.status = status
        self.date = date
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.requests = []
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            buf = b""
            while b"\r\n\r\n" not in buf:
                d = c.recv(4096)
                if not d:
                    break
                buf += d
            self.requests.append(buf.split(b"\r\n", 1)[0].decode())
            hdr = "HTTP/1.1 %d X\r\nContent-Length: 2\r\n" % self.status
            if self.date:
                hdr += "Date: " + datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT") + "\r\n"
            c.sendall((hdr + "\r\n{}").encode())
            c.close()

    def close(self):
        self.sock.close()


def test_http_probe_status_and_ttfb():
    srv = FakeHttp(200)
    r = lp.http_probe("127.0.0.1", "GET", "/time", samples=3, interval=0, port=srv.port, tls=False,
                      connect_ip="127.0.0.1")
    srv.close()
    assert r["samples_ok"] == 3
    assert r["status_codes"] == {"200": 3}
    assert r["ttfb_ms"]["median"] is not None and r["tcp_connect_ms"]["p90"] is not None
    assert r["tls_ms"] is None
    assert abs(r["server_date_offset_s_median"]) < 2.5
    assert srv.requests[0].startswith("GET /time HTTP/1.1")


def test_http_probe_451_reported():
    srv = FakeHttp(451)
    r = lp.http_probe("127.0.0.1", "HEAD", "/", samples=2, interval=0, port=srv.port, tls=False,
                      connect_ip="127.0.0.1")
    srv.close()
    assert r["status_codes"] == {"451": 2}
    assert r["geo_block_suspected"] == ["451"]


def test_http_probe_closed_port_is_error():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    r = lp.http_probe("127.0.0.1", "GET", "/", samples=2, interval=0, port=port, tls=False, timeout=1.0,
                      connect_ip="127.0.0.1")
    assert r["samples_ok"] == 0
    assert sum(r["errors"].values()) == 2


# ---------------------------------------------------------------- WebSocket
def _frame(op, payload, fin=True, force_len=None):
    n = len(payload)
    b0 = (0x80 if fin else 0) | op
    if n < 126:
        h = bytes([b0, n])
    elif n < 65536:
        h = bytes([b0, 126]) + struct.pack("!H", n)
    else:
        h = bytes([b0, 127]) + struct.pack("!Q", n)
    return h + payload  # server frames are never masked


def _iso(ms):
    dt = datetime.fromtimestamp(ms / 1000.0, timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


class FakeWs:
    def __init__(self, event_age_ms=100.0):
        self.age = event_age_ms
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.got_pong = None
        self.got_subscribe = None
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _read_client_frame(self, c):
        buf = b""
        while len(buf) < 2:
            buf += c.recv(2 - len(buf))
        op, ln = buf[0] & 0xF, buf[1] & 0x7F
        assert buf[1] & 0x80, "client frames must be masked"
        mask = b""
        while len(mask) < 4:
            mask += c.recv(4 - len(mask))
        body = b""
        while len(body) < ln:
            body += c.recv(ln - len(body))
        return op, bytes(b ^ mask[i % 4] for i, b in enumerate(body))

    def _match(self, pad=0):
        now = time.time() * 1000
        m = {"type": "match", "time": _iso(now - self.age), "price": SENT_PRICE, "size": SENT_SIZE}
        if pad:
            m["pad"] = "x" * pad
        return json.dumps(m).encode()

    def _serve(self):
        c, _ = self.sock.accept()
        c.settimeout(5)
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += c.recv(4096)
        key = [ln.split(":", 1)[1].strip() for ln in buf.decode().split("\r\n")
               if ln.lower().startswith("sec-websocket-key")][0]
        acc = base64.b64encode(hashlib.sha1((key + lp.WS_GUID).encode()).digest()).decode()
        c.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Accept: %s\r\n\r\n" % acc).encode())
        op, body = self._read_client_frame(c)
        self.got_subscribe = body
        c.sendall(_frame(1, json.dumps({"type": "subscriptions"}).encode()))
        old = {"type": "last_match", "time": _iso(time.time() * 1000 - 5000), "price": SENT_PRICE}
        c.sendall(_frame(1, json.dumps(old).encode()))
        c.sendall(_frame(1, self._match()))                         # plain
        c.sendall(_frame(9, b"hi"))                                 # ping: client must pong
        op, body = self._read_client_frame(c)
        self.got_pong = (op, body)
        c.sendall(_frame(1, self._match(pad=300)))                  # 16-bit length
        c.sendall(_frame(2, self._match(pad=70000)))                # 64-bit length, binary frame
        raw = self._match()                                         # fragmented with an interleaved ping
        a, b, d = raw[:20], raw[20:50], raw[50:]
        c.sendall(_frame(1, a, fin=False) + _frame(0, b, fin=False) + _frame(9, b"p2") + _frame(0, d))
        self._read_client_frame(c)
        stale = json.loads(self._match())
        stale["time"] = _iso(time.time() * 1000 - 60000)           # older than subscription: dropped
        c.sendall(_frame(1, json.dumps(stale).encode()))
        c.sendall(_frame(8, struct.pack("!H", 1000)))
        time.sleep(0.2)
        c.close()

    def close(self):
        self.sock.close()


def test_ws_client_lags_and_no_prices(capsys):
    srv = FakeWs(event_age_ms=100.0)
    cfg = {"host": "127.0.0.1", "port": srv.port, "path": "/", "tls": False, "ack_required": True,
           "subscribe": ['{"type":"subscribe","product_ids":["BTC-USD"],"channels":["matches"]}']}
    res = lp.ws_probe("coinbase_exchange", cfg, seconds=5, offset_ms=-20.0)
    srv.thread.join(3)
    srv.close()
    assert res["errors"] == []
    assert res.get("closed_by_server") is True
    assert res["n_messages"] == 4
    assert res["lag_ms_raw"]["p50"] == pytest.approx(100, abs=250)
    assert 90 <= res["lag_ms_raw"]["p10"] <= res["lag_ms_raw"]["p50"] <= res["lag_ms_raw"]["p99"]
    # corrected = raw + offset
    assert res["lag_ms_corrected"]["p50"] == pytest.approx(res["lag_ms_raw"]["p50"] - 20, abs=1e-2)
    assert res["connect_ms"] is not None
    assert srv.got_pong == (0xA, b"hi")
    assert json.loads(srv.got_subscribe)["type"] == "subscribe"

    result = lp.new_result("test")
    result["ws"]["coinbase_exchange"] = res
    lp.write_output(result, "/dev/null")
    dumped = json.dumps(result)
    table = lp.render_table(result)
    print(table)
    out = capsys.readouterr().out
    for text in (dumped, table, out):
        assert "98765" not in text and SENT_SIZE not in text


def test_ws_handshake_rejects_bad_accept():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]

    def serve():
        c, _ = s.accept()
        c.recv(4096)
        c.sendall(b"HTTP/1.1 101 X\r\nSec-WebSocket-Accept: bogus\r\n\r\n")
        time.sleep(0.2)
        c.close()

    threading.Thread(target=serve, daemon=True).start()
    cfg = {"host": "127.0.0.1", "port": port, "path": "/", "tls": False, "subscribe": [], "ack_required": False}
    res = lp.ws_probe("binance_spot", cfg, seconds=1)
    s.close()
    assert res["n_messages"] == 0
    assert any("Accept" in e for e in res["errors"])


def test_ws_unreachable_is_recorded():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    cfg = {"host": "127.0.0.1", "port": port, "path": "/", "tls": False, "subscribe": [], "ack_required": False}
    res = lp.ws_probe("binance_spot", cfg, seconds=1)
    assert res["errors"] and res["n_messages"] == 0


# ---------------------------------------------------------------- safety / static
def test_targets_pass_forbidden_substring_check():
    assert lp.safety_check() is True
    assert "private" in lp.FORBIDDEN_SUBSTRINGS and "withdraw" in lp.FORBIDDEN_SUBSTRINGS


def test_forbidden_substring_is_detected(monkeypatch):
    bad = dict(lp.HTTPS_TARGETS)
    bad["x"] = {"host": "h", "method": "GET", "path": "/v1/Account/info", "body": None}
    monkeypatch.setattr(lp, "HTTPS_TARGETS", bad)
    with pytest.raises(AssertionError):
        lp.safety_check()


def test_no_market_price_endpoints():
    text = json.dumps([lp.HTTPS_TARGETS, lp.WS_VENUES]).lower()
    for bad in ("allmids", "l2book", "candle", "ticker", "orderbook", "depth"):
        assert bad not in text


def test_script_imports_stdlib_only():
    tree = ast.parse(SCRIPT.read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            mods.add(node.module.split(".")[0])
    assert mods
    assert mods <= set(sys.stdlib_module_names), mods - set(sys.stdlib_module_names)


# ---------------------------------------------------------------- output / interrupt
def test_ctrl_c_writes_valid_partial_json(tmp_path, monkeypatch):
    out = tmp_path / "partial.json"
    monkeypatch.setattr(lp, "stage_clock", lambda *a, **k: {
        "offset_ms_median": 1.0, "delay_ms_median": 2.0, "per_server": {}, "errors": []})

    def boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(lp, "stage_https", boom)
    rc = lp.main(["run", "--quick", "--label", "t", "--out", str(out)])
    assert rc == 0
    data = json.loads(out.read_text())
    assert data["schema"] == 1 and data["label"] == "t"
    assert data["clock"]["offset_ms_median"] == 1.0
    assert any("interrupted" in n for n in data["notes"])
    assert data["script_sha256"] == hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    assert set(data) >= {"schema", "script_sha256", "label", "started_utc", "python", "platform", "clock",
                         "https", "ws", "notes"}


def test_full_run_with_stubbed_stages_schema(tmp_path, monkeypatch, capsys):
    out = tmp_path / "full.json"
    monkeypatch.setattr(lp, "stage_clock", lambda *a, **k: {
        "offset_ms_median": None, "error": "udp blocked", "errors": ["x"], "per_server": {}})
    monkeypatch.setattr(lp, "stage_https", lambda samples, *a, **k: {"k": {"errors": {"boom": 1}}})
    monkeypatch.setattr(lp, "stage_ws", lambda s, off, res, dl=None: res.update({"v": {"errors": ["e"]}}))
    assert lp.main(["run", "--quick", "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["ws"] == {"v": {"errors": ["e"]}}
    assert "Clock" in capsys.readouterr().out
    # platform = system + release only (no hostname)
    import platform
    assert data["platform"] == platform.system() + platform.release()
    assert platform.node() not in out.read_text() or platform.node() in ("", "localhost")
