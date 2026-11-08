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
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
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
    ):
        self.cfg, self.adapter, self._connect = cfg, adapter, connect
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
    def plan(self) -> List[Tuple[str, str, List[str]]]:
        """[(conn_id, market, streams)]"""
        out = []
        for market, syms in self.cfg.symbols.items():
            streams: List[str] = []
            for s in syms:
                streams += self.adapter.stream_names(market, s, self.cfg.channels[market], self.cfg.depth_levels)
            n = self.cfg.max_streams_per_conn
            for i in range(0, len(streams), n):
                out.append((f"{market}-{i // n}", market, streams[i : i + n]))
        return out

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

    def handle_message(self, market: str, raw: Any, rx_ns: int) -> int:
        if (isinstance(raw, str) and "serverShutdown" in raw) or (isinstance(raw, bytes) and b"serverShutdown" in raw):
            raise _Planned("serverShutdown")
        try:
            events = self.adapter.parse_ws_message(market, raw, rx_ns)
        except ParseError as exc:
            self.parse_errors += 1
            if self.parse_errors <= self.cfg.parse_error_samples:
                self.log("parse_error", market=market, error=str(exc), raw=str(raw)[:300])
            return 0
        for ev in events:
            self._dispatch(ev)
        return len(events)

    # ── connection loop ──
    async def _conn_loop(self, cid: str, market: str, streams: List[str], stop: asyncio.Event) -> None:
        attempt = 0
        last_rx: Optional[int] = None
        gap_start: Optional[int] = None
        url = self.adapter.ws_url(market, streams)
        while not stop.is_set():
            reason = "closed"
            planned = False
            try:
                async with self._connect(url) as ws:
                    self.log("connect", conn=cid, market=market, n_streams=len(streams), attempt=attempt)
                    self._connected[cid] = True
                    opened = self._mono()
                    first = True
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
                                    reason=self._gap_reason,
                                )
                                gap_start = None
                        last_rx = rx
                        self.handle_message(market, raw, rx)
            except asyncio.CancelledError:
                self._connected[cid] = False
                raise
            except _Planned as exc:
                reason, planned = f"planned:{exc}", True
            except Exception as exc:  # noqa: BLE001 — any transport/protocol failure means: reconnect
                reason = f"{type(exc).__name__}: {exc}"
            self._connected[cid] = False
            if stop.is_set():
                break
            if gap_start is None:
                gap_start = last_rx if last_rx is not None else self._clock_ns()
            self._gap_reason = reason
            self.log("disconnect", conn=cid, market=market, reason=reason, planned=planned)
            attempt += 1
            delay = 0.0 if planned else min(self.cfg.backoff_max_s, self.cfg.backoff_base_s * 2 ** (attempt - 1))
            if delay:
                await self._sleep(delay)
            else:
                await self._sleep(0)

    _gap_reason = ""

    # ── heartbeat ──
    def write_state(self) -> Dict[str, Any]:
        state = {
            "started_ns": self.started_ns,
            "now_ns": self._clock_ns(),
            "counts": dict(self.counts),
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
            delta = {k: v - self._hb_prev.get(k, 0) for k, v in self.counts.items()}
            self._hb_prev = Counter(self.counts)
            for w in self._writers.values():
                w.flush()
            self.log(
                "heartbeat",
                window_s=self.cfg.heartbeat_s,
                counts=delta,
                dropped=dict(self.dropped),
                parse_errors=self.parse_errors,
                free_bytes=self.guard.free_bytes,
                disk_tripped=self.guard.tripped,
                connected=sum(self._connected.values()),
                gaps=self.gaps,
            )
            self.write_state()

    # ── main ──
    async def run(self, stop: asyncio.Event) -> None:
        plan = self.plan()
        self.log(
            "start",
            exchange=self.cfg.exchange,
            connections=[(c, m, len(s)) for c, m, s in plan],
            symbols={k: list(v) for k, v in self.cfg.symbols.items()},
            min_free_gb=self.cfg.min_free_gb,
        )
        tasks = [asyncio.create_task(self._conn_loop(c, m, s, stop)) for c, m, s in plan]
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
