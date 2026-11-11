"""
The recorder engine: N websocket connections -> parse -> (throttle depth) -> disk guard -> hourly gz writers.

Reconnect / gap semantics
  * any connection error, close, or a stream that goes silent for `stale_s` triggers a reconnect with exponential
    backoff (base..max, reset once a message arrives). Binance closes every connection after 24 h and sends a
    `serverShutdown` event before maintenance: both are PLANNED reconnects (we also rotate at `max_conn_age_s`).
  * a GAP is the interval between the last message received on that connection and the first one after the
    reconnect; it is logged to `<out>/_meta/events.jsonl` ({"type":"gap","start_ns","end_ns","duration_s","reason"}).
    Nothing is interpolated or back-filled: downstream readers must treat gaps as missing data.
  * the data of different connections are independent; the event log carries the connection id.
  * parse errors are counted and the first few raw payloads are logged; they never stop the recorder.

Routing (USDⓈ-M futures, fixed 2026-11-11)
  Binance serves the futures websocket in categories: `public` (bookTicker, depth) and `market` (aggTrade, markPrice,
  forceOrder, ...). The old un-routed endpoint only delivered the public one, silently. `plan()` therefore opens one
  connection per (market, route) — ids `usdm-public-0`, `usdm-market-0`, `spot-0` — and `usdm_subscribe="message"`
  (default, as the official SDK) connects bare and sends SUBSCRIBE; "url" puts the streams in the URL; `usdm_routing=
  "legacy"` reproduces the old single un-routed URL (control experiment, used by `probe-ws --legacy`).
  Details and provenance: crypto/adapters/binance.py docstring.

Accounting per channel (a stream that never delivers must not be invisible)
  `received[market/channel]` = messages the server delivered for that channel (parsed or not),
  `unrecognised[...]` = delivered but not turned into an event (unknown event / malformed), `counts` = records written
  (after depth throttling and the disk guard). Every requested channel appears in state.json / `status` with its
  count even when it is 0, and a channel that delivers nothing for `silent_warn_s` raises a `channel_silent` event and
  a stderr warning (`liq` is flagged `expected_quiet`: forceOrder is pushed only when a liquidation happens).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from ..adapters.base import DepthSnapshot, ExchangeAdapter, ParseError
from .serialize import kind_of, to_record
from .writer import DiskGuard, HourlyGzWriter

DEFAULT_SPOT = ("BTCUSDT", "ETHUSDT", "SOLUSDT")
DEFAULT_USDM = ("BTCUSDT", "ETHUSDT")
DEFAULT_CHANNELS = {"spot": ("trades", "book", "depth"), "usdm": ("trades", "book", "depth", "mark", "liq")}


@dataclass
class RecorderConfig:
    out_dir: Path
    exchange: str = "binance"
    symbols: Dict[str, Sequence[str]] = field(default_factory=lambda: {"spot": DEFAULT_SPOT, "usdm": DEFAULT_USDM})
    channels: Dict[str, Sequence[str]] = field(default_factory=lambda: dict(DEFAULT_CHANNELS))
    depth_levels: int = 10
    depth_interval_s: float = 1.0
    min_free_gb: float = 5.0
    disk_check_s: float = 30.0
    flush_s: float = 5.0
    heartbeat_s: float = 60.0
    stale_s: float = 300.0
    max_conn_age_s: float = 23.5 * 3600
    backoff_base_s: float = 1.0
    backoff_max_s: float = 60.0
    max_streams_per_conn: int = 200
    parse_error_samples: int = 10
    usdm_routing: str = "split"  # split | legacy
    usdm_subscribe: str = "message"  # message | url   (spot always uses the URL)
    subscribe_gap_s: float = 0.25  # pause between SUBSCRIBE chunks (Binance: <= 10 incoming messages / s)
    silent_warn_s: float = 300.0  # a requested channel with no message for this long raises `channel_silent`


# Channels whose silence can be normal: forceOrder is pushed only when a liquidation happens.
QUIET_OK_CHANNELS = ("liq",)


def _stderr_warn(msg: str) -> None:
    print(f"[record] WARNING {msg}", file=sys.stderr, flush=True)


def build_plan(
    adapter: ExchangeAdapter,
    symbols: Dict[str, Sequence[str]],
    channels: Dict[str, Sequence[str]],
    depth_levels: int,
    max_streams: int,
    *,
    routed_usdm: bool = True,
) -> List[Tuple[str, str, List[str], Optional[str]]]:
    """Pure: [(conn_id, market, streams, route)]. Shared by the recorder and `probe-ws` so both open the same URLs."""
    out: List[Tuple[str, str, List[str], Optional[str]]] = []
    for market, syms in symbols.items():
        streams: List[str] = []
        for sym in syms:
            streams += adapter.stream_names(market, sym, channels[market], depth_levels)
        groups: Dict[Optional[str], List[str]] = {}
        for st in streams:
            route = adapter.stream_route(market, st) if (market != "spot" and routed_usdm) else None
            groups.setdefault(route, []).append(st)
        for route, sts in groups.items():
            for i in range(0, len(sts), max_streams):
                cid = f"{market}-{route}-{i // max_streams}" if route else f"{market}-{i // max_streams}"
                out.append((cid, market, sts[i : i + max_streams], route))
    return out


class _Planned(Exception):
    pass


class _Stale(Exception):
    pass


class Recorder:
    def __init__(
        self,
        cfg: RecorderConfig,
        adapter: ExchangeAdapter,
        *,
        connect: Callable[[str], Any],
        clock_ns: Callable[[], int] = time.time_ns,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        mono: Callable[[], float] = time.monotonic,
        disk_usage: Callable[[str], Any] = shutil.disk_usage,
        warn: Callable[[str], None] = _stderr_warn,
    ):
        if cfg.usdm_routing not in ("split", "legacy") or cfg.usdm_subscribe not in ("message", "url"):
            raise ValueError("usdm_routing: split|legacy; usdm_subscribe: message|url")
        self.cfg, self.adapter, self._connect, self._warn = cfg, adapter, connect, warn
        self._clock_ns, self._sleep, self._mono = clock_ns, sleep, mono
        self.root = Path(cfg.out_dir)
        self.meta_dir = self.root / "_meta"
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.meta_dir / "events.jsonl"
        self.state_path = self.meta_dir / "state.json"
        self.guard = DiskGuard(
            self.root,
            int(cfg.min_free_gb * 1e9),
            check_interval_s=cfg.disk_check_s,
            usage=disk_usage,
            clock=mono,
            on_change=self._on_disk_change,
        )
        self._writers: Dict[Tuple[str, str], HourlyGzWriter] = {}
        self.counts: Counter = Counter()  # "market/kind" -> records written
        self.dropped: Counter = Counter()  # records dropped by the disk guard
        self.depth_skipped = 0
        self.parse_errors = 0
        self._last_depth: Dict[Tuple[str, str], int] = {}
        self._connected: Dict[str, bool] = {}
        self.gaps = 0
        self.gap_seconds = 0.0
        self.started_ns = clock_ns()
        self._hb_prev: Counter = Counter()
        self._hb_prev_rx: Counter = Counter()
        self.received: Counter = Counter()  # "market/channel" -> messages delivered by the server
        self.unrecognised: Counter = Counter()  # "market/channel|?" -> delivered but not turned into an event
        self.subscribe_errors = 0
        self._last_rx_mono: Dict[str, float] = {}
        self._run_mono: Optional[float] = None
        self._silent: Dict[str, float] = {}

    # ── event log ──
    def log(self, type_: str, **fields: Any) -> None:
        ns = self._clock_ns()
        rec = {"type": type_, "ts_ns": ns, **fields}
        with open(self.events_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, separators=(",", ":"), default=str) + "\n")

    def _on_disk_change(self, tripped: bool, free: int) -> None:
        if tripped:
            for w in self._writers.values():
                w.close()
        self.log("disk_guard", tripped=tripped, free_bytes=free, min_free_bytes=self.guard.min_free)

    # ── plan ──
    def requested(self) -> Dict[str, int]:
        """{"market/channel": number of streams} for every channel asked for (also those that never deliver)."""
        return {f"{m}/{ch}": len(syms) for m, syms in self.cfg.symbols.items() for ch in self.cfg.channels[m]}

    def plan(self) -> List[Tuple[str, str, List[str], Optional[str]]]:
        """[(conn_id, market, streams, route)]; usdm streams are split by category (see the module docstring)."""
        return build_plan(
            self.adapter,
            self.cfg.symbols,
            self.cfg.channels,
            self.cfg.depth_levels,
            self.cfg.max_streams_per_conn,
            routed_usdm=self.cfg.usdm_routing == "split",
        )

    def _subscribe_mode(self, market: str) -> str:
        return "url" if market == "spot" else self.cfg.usdm_subscribe

    # ── dispatch ──
    def _writer(self, market: str, kind: str) -> HourlyGzWriter:
        key = (market, kind)
        if key not in self._writers:
            self._writers[key] = HourlyGzWriter(
                self.root, self.cfg.exchange, market, kind, flush_s=self.cfg.flush_s, clock=self._mono
            )
        return self._writers[key]

    def _dispatch(self, ev: Any) -> None:
        kind = kind_of(ev)
        if isinstance(ev, DepthSnapshot):
            key = (ev.market, ev.symbol)
            last = self._last_depth.get(key)
            if last is not None and ev.recv_ts_ns - last < int(self.cfg.depth_interval_s * 1e9):
                self.depth_skipped += 1
                return
            self._last_depth[key] = ev.recv_ts_ns
        if not self.guard.ok():
            self.dropped[f"{ev.market}/{kind}"] += 1
            return
        self._writer(ev.market, kind).write(to_record(ev))
        self.counts[f"{ev.market}/{kind}"] += 1

    def handle_message(self, market: str, raw: Any, rx_ns: int, conn: str = "") -> str:
        """Decode, account and dispatch one message. Returns its kind: data | unknown | ack | error | parse_error."""
        if (isinstance(raw, str) and "serverShutdown" in raw) or (isinstance(raw, bytes) and b"serverShutdown" in raw):
            raise _Planned("serverShutdown")
        try:
            p = self.adapter.parse_ws(market, raw, rx_ns)
        except ParseError as exc:
            self.parse_errors += 1
            key = f"{market}/{exc.channel or '?'}"
            self.unrecognised[key] += 1
            if exc.channel:
                self.received[key] += 1
                self._last_rx_mono[key] = self._mono()
            if self.parse_errors <= self.cfg.parse_error_samples:
                self.log("parse_error", market=market, stream=exc.stream, error=str(exc), raw=str(raw)[:300])
            return "parse_error"
        if p.kind == "shutdown":
            raise _Planned("serverShutdown")
        if p.kind == "ack":
            self.log("subscribe_ack", conn=conn, market=market, result=p.detail)
            return "ack"
        if p.kind == "error":
            self.subscribe_errors += 1
            if self.subscribe_errors <= 50:
                self.log("subscribe_error", conn=conn, market=market, error=p.detail, raw=str(raw)[:300])
            return "error"
        key = f"{market}/{p.channel or '?'}"
        if p.channel:
            self.received[key] += 1
            self._last_rx_mono[key] = self._mono()
        if p.kind == "unknown":
            self.unrecognised[key] += 1
            if self.unrecognised[key] <= self.cfg.parse_error_samples:
                self.log("unrecognised", conn=conn, market=market, stream=p.stream, raw=str(raw)[:300])
        for ev in p.events:
            self._dispatch(ev)
        return p.kind

    # ── connection loop ──
    def _disconnect_diag(
        self, exc: BaseException, ws: Any, opened: Optional[float], n_msgs: int, handle_max: float, last_rx
    ):
        """What a later reader needs to tell a server/network drop from a client-side stall."""

        def frame(f: Any) -> Optional[str]:
            return None if f is None else f"{getattr(f, 'code', '?')} {getattr(f, 'reason', '')}".strip()

        lat = getattr(ws, "latency", None)
        return {
            "exc_type": type(exc).__name__,
            "close_rcvd": frame(getattr(exc, "rcvd", None)),  # close frame received from the server (None = none)
            "close_sent": frame(getattr(exc, "sent", None)),  # close frame we sent (keepalive timeout -> 1011)
            "conn_age_s": None if opened is None else round(self._mono() - opened, 1),
            "msgs_on_conn": n_msgs,
            "handle_ms_max": round(handle_max * 1e3, 2),  # slowest single message handling on this connection
            "since_last_rx_s": None if last_rx is None else round((self._clock_ns() - last_rx) / 1e9, 3),
            "ping_rtt_s": round(lat, 4) if isinstance(lat, (int, float)) and lat else None,
            "cause": None if exc.__cause__ is None else repr(exc.__cause__)[:200],
        }

    async def _conn_loop(
        self, cid: str, market: str, streams: List[str], stop: asyncio.Event, route: Optional[str] = None
    ) -> None:
        attempt = 0
        last_rx: Optional[int] = None
        gap_start: Optional[int] = None
        gap_reason = ""
        subscribe = self._subscribe_mode(market)
        url = self.adapter.ws_url(market, streams, route, subscribe)
        sub_msgs = self.adapter.subscribe_messages(streams) if subscribe == "message" else []
        while not stop.is_set():
            reason = "closed"
            planned = False
            diag: Dict[str, Any] = {}
            ws = None
            opened: Optional[float] = None
            n_msgs, handle_max = 0, 0.0
            try:
                async with self._connect(url) as ws:
                    self.log(
                        "connect",
                        conn=cid,
                        market=market,
                        route=route,
                        n_streams=len(streams),
                        subscribe=subscribe,
                        attempt=attempt,
                    )
                    self._connected[cid] = True
                    opened = self._mono()
                    first = True
                    for i, msg in enumerate(sub_msgs):
                        if i:
                            await self._sleep(self.cfg.subscribe_gap_s)
                        await ws.send(msg)
                    while True:
                        remaining = self.cfg.max_conn_age_s - (self._mono() - opened)
                        if remaining <= 0:
                            raise _Planned("max_conn_age")
                        try:
                            raw = await asyncio.wait_for(ws.recv(), min(self.cfg.stale_s, remaining))
                        except asyncio.TimeoutError:
                            if self.cfg.max_conn_age_s - (self._mono() - opened) <= 0:
                                raise _Planned("max_conn_age") from None
                            raise _Stale(f"no message for {self.cfg.stale_s:.0f}s") from None
                        rx = self._clock_ns()
                        t0 = time.perf_counter()
                        kind = self.handle_message(market, raw, rx, cid)
                        handle_max = max(handle_max, time.perf_counter() - t0)
                        n_msgs += 1
                        if kind in ("ack", "error"):
                            continue  # control replies are neither data nor a gap-closing message
                        if first:
                            first = False
                            attempt = 0
                            if gap_start is not None:
                                dur = (rx - gap_start) / 1e9
                                self.gaps += 1
                                self.gap_seconds += dur
                                self.log(
                                    "gap",
                                    conn=cid,
                                    market=market,
                                    start_ns=gap_start,
                                    end_ns=rx,
                                    duration_s=round(dur, 3),
                                    reason=gap_reason,
                                )
                                gap_start = None
                        last_rx = rx
            except asyncio.CancelledError:
                self._connected[cid] = False
                raise
            except _Planned as exc:
                reason, planned = f"planned:{exc}", True
            except Exception as exc:  # noqa: BLE001 — any transport/protocol failure means: reconnect
                reason = f"{type(exc).__name__}: {exc}"
                diag = self._disconnect_diag(exc, ws, opened, n_msgs, handle_max, last_rx)
            self._connected[cid] = False
            if stop.is_set():
                break
            if gap_start is None:
                gap_start = last_rx if last_rx is not None else self._clock_ns()
            gap_reason = reason
            self.log("disconnect", conn=cid, market=market, route=route, reason=reason, planned=planned, **diag)
            attempt += 1
            delay = 0.0 if planned else min(self.cfg.backoff_max_s, self.cfg.backoff_base_s * 2 ** (attempt - 1))
            if delay:
                await self._sleep(delay)
            else:
                await self._sleep(0)

    # ── channel accounting ──
    def channel_report(self) -> Dict[str, Dict[str, Any]]:
        """Per requested channel: streams, messages delivered (0 is shown), unrecognised, records written, silence."""
        now = self._mono()
        out: Dict[str, Dict[str, Any]] = {}
        for key, n in self.requested().items():
            last = self._last_rx_mono.get(key)
            ref = last if last is not None else self._run_mono
            quiet = None if ref is None else round(now - ref, 1)
            out[key] = {
                "streams": n,
                "received": self.received[key],
                "unrecognised": self.unrecognised[key],
                "records": self.counts[key],
                "quiet_s": quiet,
                "silent": quiet is not None and quiet >= self.cfg.silent_warn_s,
                "expected_quiet": key.split("/", 1)[1] in QUIET_OK_CHANNELS,
            }
        return out

    def check_channels(self) -> None:
        """Raise `channel_silent` (event + warning) once per silence, `channel_resumed` when it ends."""
        for key, c in self.channel_report().items():
            if c["silent"] and key not in self._silent:
                self._silent[key] = self._mono()
                self.log(
                    "channel_silent",
                    channel=key,
                    streams=c["streams"],
                    received=c["received"],
                    unrecognised=c["unrecognised"],
                    quiet_s=c["quiet_s"],
                    expected_quiet=c["expected_quiet"],
                )
                note = (
                    " (normal if no liquidation happened: forceOrder is pushed only on liquidations)"
                    if c["expected_quiet"]
                    else " — the subscription is accepted but the server delivers nothing: check "
                    "`python -m crypto.record probe-ws`"
                )
                self._warn(
                    f"channel {key} ({c['streams']} streams): {c['received']} messages in "
                    f"{c['quiet_s']:.0f} s{note}"
                )
            elif not c["silent"] and key in self._silent:
                del self._silent[key]
                self.log("channel_resumed", channel=key, received=c["received"])

    # ── heartbeat ──
    def write_state(self) -> Dict[str, Any]:
        state = {
            "started_ns": self.started_ns,
            "now_ns": self._clock_ns(),
            "counts": dict(self.counts),
            "received": dict(self.received),
            "unrecognised": dict(self.unrecognised),
            "channels": self.channel_report(),
            "silent_warn_s": self.cfg.silent_warn_s,
            "subscribe_errors": self.subscribe_errors,
            "dropped_disk_guard": dict(self.dropped),
            "depth_skipped": self.depth_skipped,
            "parse_errors": self.parse_errors,
            "gaps": self.gaps,
            "gap_seconds": round(self.gap_seconds, 3),
            "connected": dict(self._connected),
            "disk_tripped": self.guard.tripped,
            "free_bytes": self.guard.free_bytes,
            "lines_by_writer": {f"{m}/{k}": w.lines for (m, k), w in self._writers.items()},
            "raw_bytes_by_writer": {f"{m}/{k}": w.raw_bytes for (m, k), w in self._writers.items()},
        }
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, self.state_path)
        return state

    async def _heartbeat(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self._sleep(self.cfg.heartbeat_s)
            self.guard.ok()
            self.check_channels()
            delta = {k: v - self._hb_prev.get(k, 0) for k, v in self.counts.items()}
            self._hb_prev = Counter(self.counts)
            rx_delta = {k: self.received[k] - self._hb_prev_rx.get(k, 0) for k in self.requested()}
            self._hb_prev_rx = Counter(self.received)
            for w in self._writers.values():
                w.flush()
            self.log(
                "heartbeat",
                window_s=self.cfg.heartbeat_s,
                counts=delta,
                received=rx_delta,
                dropped=dict(self.dropped),
                parse_errors=self.parse_errors,
                free_bytes=self.guard.free_bytes,
                disk_tripped=self.guard.tripped,
                connected=sum(self._connected.values()),
                gaps=self.gaps,
                silent=sorted(self._silent),
            )
            self.write_state()

    # ── main ──
    async def run(self, stop: asyncio.Event) -> None:
        plan = self.plan()
        self._run_mono = self._mono()
        self.log(
            "start",
            exchange=self.cfg.exchange,
            connections=[(c, m, len(s)) for c, m, s, _r in plan],
            routes={c: r for c, _m, _s, r in plan},
            channels=self.requested(),
            usdm_routing=self.cfg.usdm_routing,
            usdm_subscribe=self.cfg.usdm_subscribe,
            silent_warn_s=self.cfg.silent_warn_s,
            symbols={k: list(v) for k, v in self.cfg.symbols.items()},
            min_free_gb=self.cfg.min_free_gb,
        )
        tasks = [asyncio.create_task(self._conn_loop(c, m, s, stop, r)) for c, m, s, r in plan]
        tasks.append(asyncio.create_task(self._heartbeat(stop)))
        try:
            await stop.wait()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for w in self._writers.values():
                w.close()
            self.write_state()
            self.log("stop")
