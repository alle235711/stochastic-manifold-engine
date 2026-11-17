#!/usr/bin/env python3
"""Latency probe: how fast can THIS machine see public market events and reach venues.

Public endpoints only. No API keys, no account endpoints, no orders, no writes.
It never stores or prints prices, sizes or order-book levels (the project forbids using market data dated
on/after 2026-08-01): only timing metadata is kept (quantiles of lags, counts, status codes, error strings).
The local IP / hostname are never recorded.

Standard library only (Python >= 3.10).

    python latency_probe.py targets
    python latency_probe.py run [--quick] [--label TEXT] [--out FILE] [--ws-seconds N] [--samples N]

Not verified against official docs (could not be read from the authoring sandbox): Hyperliquid has no
documented "exchangeStatus" info type, so HEAD / is used; the Lighter mainnet API host; the OKX EEA public
WebSocket host/port. Parsers follow the documented message formats from memory; see the notes in the output.
"""
from __future__ import annotations

import argparse
import base64
import calendar
import email.utils
import hashlib
import json
import os
import platform
import re
import socket
import ssl
import statistics
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

SCHEMA = 1
USER_AGENT = "latency-probe/1 (public timing only)"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

FORBIDDEN_SUBSTRINGS = (
    "private", "order", "apikey", "api-key", "x-mbx-apikey", "signature", "withdraw", "account", "balance",
)

SNTP_SERVERS = ("pool.ntp.org", "time.google.com", "time.cloudflare.com")
NTP_EPOCH_DELTA = 2208988800

# method, path, body (None). "HEAD /" wherever no price-free time/status endpoint is documented.
HTTPS_TARGETS = {
    "kraken_spot": {"host": "api.kraken.com", "method": "GET", "path": "/0/public/SystemStatus", "body": None},
    "kraken_futures": {"host": "futures.kraken.com", "method": "HEAD", "path": "/", "body": None},
    "hyperliquid": {"host": "api.hyperliquid.xyz", "method": "HEAD", "path": "/", "body": None},
    "binance_spot": {"host": "api.binance.com", "method": "GET", "path": "/api/v3/time", "body": None},
    "binance_futures": {"host": "fapi.binance.com", "method": "GET", "path": "/fapi/v1/time", "body": None},
    "binance_web": {"host": "www.binance.com", "method": "HEAD", "path": "/", "body": None},
    "okx_eea": {"host": "eea.okx.com", "method": "GET", "path": "/api/v5/public/time", "body": None},
    "coinbase_exchange": {"host": "api.exchange.coinbase.com", "method": "GET", "path": "/time", "body": None},
    "upbit_api": {"host": "api.upbit.com", "method": "HEAD", "path": "/", "body": None},
    "upbit_web": {"host": "upbit.com", "method": "HEAD", "path": "/", "body": None},
    # host NOT verified in docs.lighter.xyz from the authoring sandbox
    "lighter": {"host": "mainnet.zklighter.elliot.ai", "method": "HEAD", "path": "/", "body": None},
    "bybit_eu": {"host": "api.bybit.eu", "method": "GET", "path": "/v5/market/time", "body": None},
}

WS_VENUES = {
    "binance_spot": {
        "host": "stream.binance.com", "port": 443, "path": "/ws/btcusdt@trade", "tls": True,
        "subscribe": [], "ack_required": False,
    },
    "hyperliquid": {
        "host": "api.hyperliquid.xyz", "port": 443, "path": "/ws", "tls": True,
        "subscribe": ['{"method":"subscribe","subscription":{"type":"trades","coin":"BTC"}}'],
        "ack_required": True,
    },
    "kraken_spot": {
        "host": "ws.kraken.com", "port": 443, "path": "/v2", "tls": True,
        "subscribe": ['{"method":"subscribe","params":{"channel":"trade","symbol":["BTC/USD"]}}'],
        "ack_required": True,
    },
    "kraken_futures": {
        "host": "futures.kraken.com", "port": 443, "path": "/ws/v1", "tls": True,
        "subscribe": ['{"event":"subscribe","feed":"trade","product_ids":["PF_XBTUSD"]}'],
        "ack_required": True,
    },
    # EEA public WS host/port NOT verified in the docs from the authoring sandbox
    "okx_eea": {
        "host": "wseea.okx.com", "port": 8443, "path": "/ws/v5/public", "tls": True,
        "subscribe": ['{"op":"subscribe","args":[{"channel":"trades","instId":"BTC-USDT"}]}'],
        "ack_required": True,
    },
    "coinbase_exchange": {
        "host": "ws-feed.exchange.coinbase.com", "port": 443, "path": "/", "tls": True,
        "subscribe": ['{"type":"subscribe","product_ids":["BTC-USD"],"channels":["matches"]}'],
        "ack_required": True,
    },
}

STOP = threading.Event()


# ---------------------------------------------------------------- helpers
def quantile(values, q):
    """Linear-interpolation quantile (numpy default), q in [0, 1]. None for an empty input."""
    xs = sorted(float(v) for v in values)
    if not xs:
        return None
    if len(xs) == 1:
        return xs[0]
    pos = q * (len(xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _r(x, nd=3):
    return None if x is None else round(x, nd)


def med_p90(values):
    return {"median": _r(quantile(values, 0.5)), "p90": _r(quantile(values, 0.9)), "n": len(values)}


def lag_quantiles(values):
    return {"p10": _r(quantile(values, 0.1)), "p50": _r(quantile(values, 0.5)),
            "p90": _r(quantile(values, 0.9)), "p99": _r(quantile(values, 0.99))}


def err_str(e):
    return ("%s: %s" % (type(e).__name__, e))[:140]


def script_sha256():
    try:
        with open(os.path.abspath(__file__), "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None


_RFC3339 = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?([Zz]|[+-]\d{2}:?\d{2})?$")


def parse_rfc3339_ms(s):
    """RFC 3339 (any fractional digits, 'Z' or +hh:mm) -> epoch milliseconds (float). ValueError if bad."""
    m = _RFC3339.match(str(s).strip())
    if not m:
        raise ValueError("bad RFC 3339 timestamp")
    y, mo, d, h, mi, sec, frac, tz = m.groups()
    secs = calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(sec), 0, 0, 0))
    if tz and tz not in ("Z", "z"):
        sign = 1 if tz[0] == "+" else -1
        digits = tz[1:].replace(":", "")
        secs -= sign * (int(digits[:2]) * 3600 + int(digits[2:4]) * 60)
    ms = secs * 1000.0
    if frac:
        ms += float("0." + frac) * 1000.0
    return ms


def parse_ms(v):
    """Epoch milliseconds given as int/float/numeric string."""
    if isinstance(v, bool):
        raise ValueError("bool")
    return float(v)


def safety_check():
    """Raise AssertionError if any request path/body/subscribe message contains a forbidden substring."""
    items = []
    for name, t in HTTPS_TARGETS.items():
        items += [(name, t["path"]), (name, t["body"] or "")]
    for name, v in WS_VENUES.items():
        items += [(name, v["path"])] + [(name, s) for s in v["subscribe"]]
    for name, text in items:
        low = text.lower()
        for bad in FORBIDDEN_SUBSTRINGS:
            if bad in low:
                raise AssertionError("forbidden substring %r in target %s: %r" % (bad, name, text))
    return True


# ---------------------------------------------------------------- A. SNTP
def parse_sntp_response(data, t0, t3):
    """Return (offset_s, delay_s) from a 48-byte SNTP reply. t0 / t3 = client send / receive (unix s)."""
    if len(data) < 48:
        raise ValueError("short SNTP reply (%d bytes)" % len(data))
    mode = data[0] & 7
    stratum = data[1]
    if mode != 4 or stratum == 0:
        raise ValueError("unusable SNTP reply (mode %d, stratum %d)" % (mode, stratum))
    r_s, r_f, x_s, x_f = struct.unpack("!II", data[32:40]) + struct.unpack("!II", data[40:48])
    t1 = r_s - NTP_EPOCH_DELTA + r_f / 2 ** 32
    t2 = x_s - NTP_EPOCH_DELTA + x_f / 2 ** 32
    return ((t1 - t0) + (t2 - t3)) / 2.0, (t3 - t0) - (t2 - t1)


def sntp_query(host, port=123, timeout=2.0):
    pkt = bytearray(48)
    pkt[0] = 0x23  # LI 0, VN 4, mode 3
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
    fam, typ, proto, _, addr = infos[0]
    with socket.socket(fam, typ, proto) as s:
        s.settimeout(timeout)
        t0 = time.time()
        s.sendto(bytes(pkt), addr)
        data, _ = s.recvfrom(512)
        t3 = time.time()
    return parse_sntp_response(data, t0, t3)


def stage_clock(servers=SNTP_SERVERS, port=123, timeout=2.0):
    per, offs, dels, errors = {}, [], [], []
    for host in servers:
        if STOP.is_set():
            break
        try:
            off, dly = sntp_query(host, port, timeout)
            per[host] = {"offset_ms": _r(off * 1000), "delay_ms": _r(dly * 1000)}
            offs.append(off)
            dels.append(dly)
        except Exception as e:  # noqa: BLE001 - per target
            per[host] = {"error": err_str(e)}
            errors.append("%s: %s" % (host, err_str(e)))
    out = {"per_server": per, "errors": errors}
    if offs:
        out["offset_ms_median"] = _r(statistics.median(offs) * 1000)
        out["delay_ms_median"] = _r(statistics.median(dels) * 1000)
    else:
        out["offset_ms_median"] = None
        out["delay_ms_median"] = None
        out["error"] = "no SNTP server answered (UDP 123 blocked?)"
    return out


# ---------------------------------------------------------------- B. HTTPS
PROXY = None  # (host, port) set by --proxy (optional; for sandboxes without direct egress)


def _open_tcp(addr_host, port, timeout, connect_host=None):
    """TCP connect (directly, or via an HTTP CONNECT proxy when PROXY is set)."""
    if PROXY is None:
        return socket.create_connection((addr_host, port), timeout=timeout)
    s = socket.create_connection(PROXY, timeout=timeout)
    host = connect_host or addr_host
    s.sendall(("CONNECT %s:%d HTTP/1.1\r\nHost: %s:%d\r\n\r\n" % (host, port, host, port)).encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = s.recv(4096)
        if not chunk:
            raise ConnectionError("proxy closed during CONNECT")
        buf += chunk
    if b" 200" not in buf.split(b"\r\n", 1)[0]:
        raise ConnectionError("proxy CONNECT refused: " + buf.split(b"\r\n", 1)[0].decode("latin1")[:60])
    return s


def resolve(host, port):
    t = time.perf_counter()
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return infos[0][4][0], (time.perf_counter() - t) * 1000


def http_sample(host, ip, port, method, path, body, tls, timeout=10.0):
    """One fresh connection: tcp, tls, request, TTFB and headers only (the body is never read or kept)."""
    out = {}
    sock = None
    try:
        t = time.perf_counter()
        sock = _open_tcp(ip, port, timeout, connect_host=host)
        out["tcp_connect_ms"] = (time.perf_counter() - t) * 1000
        if tls:
            ctx = ssl.create_default_context()
            t = time.perf_counter()
            sock = ctx.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
            sock.settimeout(timeout)
            sock.do_handshake()
            out["tls_ms"] = (time.perf_counter() - t) * 1000
        data = body.encode() if body else b""
        req = "%s %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: %s\r\nAccept: */*\r\nConnection: close\r\n" % (
            method, path, host, USER_AGENT)
        if body:
            req += "Content-Type: application/json\r\nContent-Length: %d\r\n" % len(data)
        sock.settimeout(timeout)
        t = time.perf_counter()
        sock.sendall(req.encode() + b"\r\n" + data)
        first = sock.recv(4096)
        out["ttfb_ms"] = (time.perf_counter() - t) * 1000
        recv_epoch = time.time()
        buf = first
        while b"\r\n\r\n" not in buf and len(buf) < 65536 and first:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        head = buf.split(b"\r\n\r\n", 1)[0].decode("latin1")
        lines = head.split("\r\n")
        parts = lines[0].split(" ", 2)
        if len(parts) < 2 or not parts[0].startswith("HTTP/") or not parts[1].isdigit():
            raise ValueError("no HTTP status line")
        out["status"] = int(parts[1])
        for ln in lines[1:]:
            if ln.lower().startswith("date:"):
                try:
                    dt = email.utils.parsedate_to_datetime(ln.split(":", 1)[1].strip())
                    out["server_date_offset_s"] = dt.timestamp() + 0.5 - recv_epoch  # Date has 1 s resolution
                except (TypeError, ValueError):
                    pass
        return out
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def http_probe(host, method, path, body=None, samples=20, interval=0.5, port=443, tls=True, timeout=10.0,
               connect_ip=None):
    """Probe one target. Never raises; every failure is recorded as a string."""
    res = {"host": host, "method": method, "path": path, "samples": samples}
    errors, rows = {}, []
    try:
        if connect_ip:
            ip, dns_ms = connect_ip, None
        elif PROXY is not None:
            ip, dns_ms = host, None
        else:
            ip, dns_ms = resolve(host, port)
    except Exception as e:  # noqa: BLE001
        res.update({"samples_ok": 0, "errors": {err_str(e): samples}, "status_codes": {}, "dns_ms": None})
        return res
    res["dns_ms"] = _r(dns_ms)
    for i in range(samples):
        if STOP.is_set():
            break
        try:
            rows.append(http_sample(host, ip, port, method, path, body, tls, timeout))
        except Exception as e:  # noqa: BLE001
            errors[err_str(e)] = errors.get(err_str(e), 0) + 1
        if i + 1 < samples:
            time.sleep(interval)
    codes = {}
    for r in rows:
        k = str(r.get("status"))
        codes[k] = codes.get(k, 0) + 1
    res["samples_ok"] = len(rows)
    res["status_codes"] = codes
    res["errors"] = errors
    for key in ("tcp_connect_ms", "tls_ms", "ttfb_ms"):
        vals = [r[key] for r in rows if key in r]
        res[key] = med_p90(vals) if vals else None
    offs = [r["server_date_offset_s"] for r in rows if "server_date_offset_s" in r]
    res["server_date_offset_s_median"] = _r(statistics.median(offs)) if offs else None
    geo = [c for c in codes if c in ("403", "451")]
    if geo:
        res["geo_block_suspected"] = geo
    return res


def stage_https(samples, interval=0.5, workers=4):
    out = {}
    pool = ThreadPoolExecutor(max_workers=workers)
    futs = {}
    try:
        for name, t in HTTPS_TARGETS.items():
            futs[name] = pool.submit(http_probe, t["host"], t["method"], t["path"], t["body"], samples, interval)
        for name, f in futs.items():
            try:
                out[name] = f.result()
            except Exception as e:  # noqa: BLE001
                out[name] = {"error": err_str(e)}
    except BaseException:
        STOP.set()
        for name, f in futs.items():  # keep what has finished
            if f.done() and not f.cancelled() and f.exception() is None and name not in out:
                out[name] = f.result()
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    return out


# ---------------------------------------------------------------- C. WebSocket (RFC 6455, stdlib)
class WsError(Exception):
    pass


class WsClient:
    MAX_PAYLOAD = 16 * 1024 * 1024

    def __init__(self, host, port, path, tls=True, timeout=10.0):
        self.host, self.port, self.path, self.tls, self.timeout = host, port, path, tls, timeout
        self.sock = None
        self._buf = b""
        self.closed = False

    # -- connection
    def connect(self):
        s = _open_tcp(self.host, self.port, self.timeout)
        if self.tls:
            s = ssl.create_default_context().wrap_socket(s, server_hostname=self.host, do_handshake_on_connect=False)
            s.settimeout(self.timeout)
            s.do_handshake()
        s.settimeout(self.timeout)
        self.sock = s
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nUser-Agent: %s\r\n\r\n") % (
            self.path, self.host, key, USER_AGENT)
        s.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                raise WsError("connection closed during handshake")
            buf += chunk
            if len(buf) > 65536:
                raise WsError("handshake response too large")
        head, self._buf = buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin1").split("\r\n")
        if " 101" not in lines[0]:
            raise WsError("upgrade refused: " + lines[0][:60])
        hdrs = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()
        want = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        if hdrs.get("sec-websocket-accept") != want:
            raise WsError("bad Sec-WebSocket-Accept")

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass

    # -- frames
    def _send_frame(self, opcode, payload=b""):
        mask = os.urandom(4)
        n = len(payload)
        hdr = bytes([0x80 | opcode])
        if n < 126:
            hdr += bytes([0x80 | n])
        elif n < 65536:
            hdr += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            hdr += bytes([0x80 | 127]) + struct.pack("!Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(hdr + mask + masked)

    def send_text(self, text):
        self._send_frame(0x1, text.encode())

    def _fill(self, n, deadline, boundary):
        """Make self._buf hold n bytes. At a frame boundary a timeout after the deadline returns False."""
        while len(self._buf) < n:
            if STOP.is_set():
                raise KeyboardInterrupt
            self.sock.settimeout(1.0)
            try:
                chunk = self.sock.recv(65536)
            except (socket.timeout, ssl.SSLWantReadError):
                if boundary and not self._buf and time.time() >= deadline:
                    return False
                if time.time() >= deadline + 10:
                    raise WsError("timeout in the middle of a frame")
                continue
            if not chunk:
                raise WsError("connection closed by peer")
            self._buf += chunk
        return True

    def _take(self, n):
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _read_frame(self, deadline):
        if not self._fill(2, deadline, True):
            return None
        t_recv = time.time()
        b0, b1 = self._take(2)
        fin, opcode = bool(b0 & 0x80), b0 & 0x0F
        masked, ln = bool(b1 & 0x80), b1 & 0x7F
        if ln == 126:
            self._fill(2, deadline, False)
            ln = struct.unpack("!H", self._take(2))[0]
        elif ln == 127:
            self._fill(8, deadline, False)
            ln = struct.unpack("!Q", self._take(8))[0]
        if ln > self.MAX_PAYLOAD:
            raise WsError("frame too large")
        mask = b""
        if masked:
            self._fill(4, deadline, False)
            mask = self._take(4)
        self._fill(ln, deadline, False)
        payload = self._take(ln)
        if masked:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return fin, opcode, payload, t_recv

    def recv_message(self, deadline):
        """Next complete data message as (opcode, payload, receive_epoch_s) or None at the deadline.
        Pings are answered, pongs ignored, a close frame sets self.closed and returns None."""
        frags, first_op, t_first = [], None, None
        while True:
            fr = self._read_frame(deadline)
            if fr is None:
                return None
            fin, op, payload, t_recv = fr
            if op == 0x9:
                self._send_frame(0xA, payload)
                continue
            if op == 0xA:
                continue
            if op == 0x8:
                self.closed = True
                try:
                    self._send_frame(0x8, payload[:2])
                except OSError:
                    pass
                return None
            if op in (0x1, 0x2):
                first_op, t_first, frags = op, t_recv, [payload]
            elif op == 0x0:
                if first_op is None:
                    raise WsError("unexpected continuation frame")
                frags.append(payload)
            else:
                raise WsError("unknown opcode %d" % op)
            if fin:
                return first_op, b"".join(frags), t_first


# -- per-venue extraction: only timestamps leave these functions
def _x_binance(o):
    if isinstance(o, dict) and o.get("e") == "trade":
        return "trade", [parse_ms(o["E"])]
    return "skip", []


def _x_hyperliquid(o):
    if not isinstance(o, dict):
        return "skip", []
    ch = o.get("channel")
    if ch == "subscriptionResponse":
        return "ack", []
    if ch == "trades" and not o.get("isSnapshot") and isinstance(o.get("data"), list):
        return "trade", [parse_ms(t["time"]) for t in o["data"] if isinstance(t, dict) and "time" in t]
    return "skip", []


def _x_kraken_spot(o):
    if not isinstance(o, dict):
        return "skip", []
    if o.get("method") == "subscribe" and o.get("success") is True:
        return "ack", []
    if o.get("channel") == "trade" and o.get("type") == "update" and isinstance(o.get("data"), list):
        return "trade", [parse_rfc3339_ms(t["timestamp"]) for t in o["data"]
                         if isinstance(t, dict) and "timestamp" in t]
    return "skip", []


def _x_kraken_futures(o):
    if not isinstance(o, dict):
        return "skip", []
    if o.get("event") == "subscribed":
        return "ack", []
    if o.get("feed") == "trade" and "time" in o:  # "trade_snapshot" is a different feed name: skipped
        return "trade", [parse_ms(o["time"])]
    return "skip", []


def _x_okx(o):
    if not isinstance(o, dict):
        return "skip", []
    if o.get("event") == "subscribe":
        return "ack", []
    arg = o.get("arg") or {}
    if arg.get("channel") == "trades" and isinstance(o.get("data"), list):
        return "trade", [parse_ms(t["ts"]) for t in o["data"] if isinstance(t, dict) and "ts" in t]
    return "skip", []


def _x_coinbase(o):
    if not isinstance(o, dict):
        return "skip", []
    if o.get("type") == "subscriptions":
        return "ack", []
    if o.get("type") == "match" and "time" in o:  # "last_match" (initial) is skipped
        return "trade", [parse_rfc3339_ms(o["time"])]
    return "skip", []


EXTRACTORS = {
    "binance_spot": _x_binance, "hyperliquid": _x_hyperliquid, "kraken_spot": _x_kraken_spot,
    "kraken_futures": _x_kraken_futures, "okx_eea": _x_okx, "coinbase_exchange": _x_coinbase,
}


def ws_probe(name, cfg, seconds, offset_ms=None, extractor=None):
    """Listen to one venue's public trade stream for `seconds`. Returns timing metadata only."""
    extractor = extractor or EXTRACTORS[name]
    res = {"url": "%s://%s:%d%s" % ("wss" if cfg["tls"] else "ws", cfg["host"], cfg["port"], cfg["path"]),
           "seconds": seconds, "n_messages": 0, "n_skipped": 0, "errors": []}
    lags = []
    cli = WsClient(cfg["host"], cfg["port"], cfg["path"], cfg["tls"])
    try:
        t = time.perf_counter()
        cli.connect()
        res["connect_ms"] = _r((time.perf_counter() - t) * 1000)
        sub_ms = time.time() * 1000
        for msg in cfg["subscribe"]:
            cli.send_text(msg)
        ack = not cfg.get("ack_required", True)
        off = offset_ms or 0.0
        deadline = time.time() + seconds
        while time.time() < deadline:
            m = cli.recv_message(deadline)
            if m is None:
                if cli.closed:
                    res["closed_by_server"] = True
                    break
                continue
            _, payload, t_recv = m
            try:
                obj = json.loads(payload)
                kind, times = extractor(obj)
            except (ValueError, KeyError, TypeError):
                res["n_skipped"] += 1
                continue
            finally:
                obj = None  # drop everything but timestamps
            if kind == "ack":
                ack = True
                continue
            if kind != "trade" or not ack:
                res["n_skipped"] += 1
                continue
            for ev in times:
                if ev < sub_ms + off - 1000:
                    res["n_skipped"] += 1
                    continue
                lags.append(t_recv * 1000 - ev)
                res["n_messages"] += 1
    except KeyboardInterrupt:
        res["errors"].append("interrupted")
        raise
    except Exception as e:  # noqa: BLE001
        res["errors"].append(err_str(e))
    finally:
        cli.close()
        res["lag_ms_raw"] = lag_quantiles(lags) if lags else None
        res["lag_ms_corrected"] = lag_quantiles([x + offset_ms for x in lags]) if lags and offset_ms is not None \
            else None
    return res


def stage_ws(seconds, offset_ms, results, deadline_epoch=None):
    for name, cfg in WS_VENUES.items():
        if STOP.is_set():
            break
        if deadline_epoch is not None and time.time() + seconds + 12 > deadline_epoch:
            results[name] = {"skipped": "time budget exhausted"}
            continue
        try:
            results[name] = ws_probe(name, cfg, seconds, offset_ms)
        except KeyboardInterrupt:
            results[name] = results.get(name) or {"errors": ["interrupted"]}
            raise
        except Exception as e:  # noqa: BLE001
            results[name] = {"errors": [err_str(e)]}


# ---------------------------------------------------------------- D. output
def new_result(label):
    return {
        "schema": SCHEMA, "script_sha256": script_sha256(), "label": label,
        "started_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(), "platform": platform.system() + platform.release(),
        "clock": {}, "https": {}, "ws": {},
        "notes": ["timing metadata only: no prices, sizes or book levels are read or stored",
                  "check the system clock: `timedatectl` (Linux) / date & time settings; SNTP offset below",
                  "unverified in official docs: hyperliquid exchangeStatus (HEAD / used), lighter host, "
                  "okx EEA WS host/port"],
    }


def write_output(result, path):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


def _f(x, w=8):
    return ("%*.1f" % (w, x)) if isinstance(x, (int, float)) else "%*s" % (w, "-")


def render_table(result):
    L = []
    c = result.get("clock") or {}
    L.append("== Clock (SNTP): offset_median=%s ms  delay_median=%s ms  %s" % (
        c.get("offset_ms_median"), c.get("delay_ms_median"), c.get("error", "")))
    L.append("   Reminder: also check `timedatectl` (Linux) / system date & time settings.")
    L.append("== HTTPS (ms)  host                          tcp_med tcp_p90 tls_med tls_p90 "
             "ttfb_med ttfb_p90  status / errors")
    for name, r in (result.get("https") or {}).items():
        def g(k, f):
            return ((r.get(k) or {}).get(f)) if isinstance(r, dict) else None
        tail = json.dumps(r.get("status_codes", {})) if "status_codes" in r else ""
        if r.get("errors"):
            tail += " err=" + "; ".join("%s x%d" % (k[:50], v) for k, v in r["errors"].items()) \
                if isinstance(r["errors"], dict) else ""
        if r.get("geo_block_suspected"):
            tail += " GEO-BLOCK?"
        L.append("   %-30s %s %s %s %s %s %s  %s" % (
            name, _f(g("tcp_connect_ms", "median")), _f(g("tcp_connect_ms", "p90")),
            _f(g("tls_ms", "median")), _f(g("tls_ms", "p90")), _f(g("ttfb_ms", "median"), 9),
            _f(g("ttfb_ms", "p90"), 9), tail))
    L.append("== WebSocket trade streams (lag ms = local receive - exchange event time)")
    L.append("   %-20s %6s %9s %9s %9s %9s  %9s  errors" % ("venue", "n", "p10", "p50", "p90", "p99", "p50corr"))
    for name, r in (result.get("ws") or {}).items():
        raw = r.get("lag_ms_raw") or {}
        cor = r.get("lag_ms_corrected") or {}
        L.append("   %-20s %6s %s %s %s %s  %s  %s" % (
            name, r.get("n_messages", "-"), _f(raw.get("p10"), 9), _f(raw.get("p50"), 9),
            _f(raw.get("p90"), 9), _f(raw.get("p99"), 9), _f(cor.get("p50"), 9),
            "; ".join(r.get("errors", [])) or r.get("skipped", "")))
    return "\n".join(L)


def run(args):
    global PROXY
    safety_check()
    if args.proxy:
        u = args.proxy.split("://", 1)[-1].rstrip("/").rsplit("@", 1)[-1]
        PROXY = (u.rsplit(":", 1)[0], int(u.rsplit(":", 1)[1]))
    quick = args.quick
    samples = args.samples if args.samples is not None else (5 if quick else 20)
    ws_seconds = args.ws_seconds if args.ws_seconds is not None else (15 if quick else 60)
    budget = 180 if quick else 600
    out = args.out or "latency_probe_%s.json" % datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    result = new_result(args.label)
    started = time.time()
    try:
        print("[1/3] SNTP clock ...", flush=True)
        result["clock"] = stage_clock()
        off = result["clock"].get("offset_ms_median")
        print("[2/3] HTTPS timing (%d samples per host) ..." % samples, flush=True)
        result["https"] = stage_https(samples)
        print("[3/3] WebSocket trade streams (%d s per venue) ..." % ws_seconds, flush=True)
        stage_ws(ws_seconds, off, result["ws"], started + budget)
    except KeyboardInterrupt:
        result["notes"].append("interrupted (Ctrl-C): partial results")
    finally:
        result["notes"].append("runtime_s=%.0f" % (time.time() - started))
        write_output(result, out)
    print(render_table(result))
    print("\nwritten: " + out)
    return 0


def cmd_targets():
    print("HTTPS targets (timing only, no prices):")
    for name, t in HTTPS_TARGETS.items():
        print("  %-18s %-5s https://%s%s %s" % (name, t["method"], t["host"], t["path"], t["body"] or ""))
    print("WebSocket trade streams (only the timestamp field of each trade is used):")
    for name, v in WS_VENUES.items():
        print("  %-18s %s://%s:%d%s" % (name, "wss" if v["tls"] else "ws", v["host"], v["port"], v["path"]))
        for s in v["subscribe"]:
            print("      subscribe: " + s)
    print("SNTP servers: " + ", ".join(SNTP_SERVERS))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("targets")
    r = sub.add_parser("run")
    r.add_argument("--quick", action="store_true")
    r.add_argument("--label", default="")
    r.add_argument("--out")
    r.add_argument("--ws-seconds", type=int)
    r.add_argument("--samples", type=int)
    r.add_argument("--proxy", help="optional HTTP CONNECT proxy host:port (only for sandboxes)")
    args = ap.parse_args(argv)
    if args.cmd == "targets":
        return cmd_targets()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
