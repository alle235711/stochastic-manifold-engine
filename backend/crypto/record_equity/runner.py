"""
Equity recorder engine: ONE Alpaca market-data websocket -> handshake -> parse -> disk guard -> hourly gz writers.

Same storage, clock and gap semantics as crypto/record (writer.py is reused as is):
  <out>/alpaca/<feed>/<kind>/<YYYY-MM-DD>/<kind>_<YYYYMMDD_HH>.ndjson.gz, kind in trades | quotes | corr,
  rx = local receive time (ns, the SAME host clock as the Binance recorder: run both on one machine),
  <out>/_meta/events.jsonl (start, connect, authenticated, subscribed, disconnect, gap, heartbeat, fatal, ...),
  <out>/_meta/state.json (heartbeat snapshot), read by `python -m crypto.record_equity status`.

Reconnect / gap semantics
  * any connection error, close, or silence longer than `stale_s` INSIDE a regular NYSE session (outside it the
    stream is legitimately quiet) triggers a reconnect with exponential back-off; 406 (connection limit: another
    client uses the same key) waits `conn_limit_backoff_s`; 401/402/405/409/410 are FATAL: the recorder stops and
    logs why (wrong key, plan without the feed, too many symbols) instead of hammering the server.
  * a GAP runs from the last data message (or the disconnect) to the subscription confirmation after the reconnect;
    downstream readers treat it as missing data (nothing is back-filled).
  * credentials are sent only in the auth frame to the market-data host and are scrubbed from every logged text.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from ..record.writer import DiskGuard, HourlyGzWriter
from . import alpaca
from .credentials import redact


@dataclass
class EquityRecorderConfig:
    out_dir: Path
    symbols: Sequence[str]
    feed: str = "iex"
    base_url: Optional[str] = None  # tests only (ws://127.0.0.1:port)
    min_free_gb: float = 5.0
    disk_check_s: float = 30.0
    flush_s: float = 5.0
    heartbeat_s: float = 60.0
    stale_s: float = 300.0
    handshake_timeout_s: float = 15.0
    backoff_base_s: float = 1.0
    backoff_max_s: float = 60.0
    conn_limit_backoff_s: float = 120.0
    max_symbols: int = 30
    parse_error_samples: int = 10


class _Stale(Exception):
    pass


class Fatal(Exception):
    pass


class _ConnLimit(Exception):
    pass


def nyse_active() -> Callable[[int], bool]:
    """t_ns -> True inside a regular NYSE session (crypto/mm/session_calendar), computed for +-400 days."""
    from ..mm import session_calendar as sc

    today = datetime.now(timezone.utc).date()
    ses = sc.sessions(today - timedelta(days=400), today + timedelta(days=400))
    opens = [o for o, _ in ses]

    def active(t: int) -> bool:
        i = bisect_right(opens, t) - 1
        return i >= 0 and t < ses[i][1]

    return active


class EquityRecorder:
    CONN = "alpaca-0"  # one connection (free plan); the id keeps the event log compatible with crypto.record status

    def __init__(
        self,
        cfg: EquityRecorderConfig,
        credentials: Tuple[str, str],
        *,
        connect: Callable[[str], Any],
        active: Optional[Callable[[int], bool]] = None,
        clock_ns: Callable[[], int] = time.time_ns,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        mono: Callable[[], float] = time.monotonic,
        disk_usage: Callable[[str], Any] = shutil.disk_usage,
    ):
        syms = sorted({s.upper() for s in cfg.symbols})
        if not syms:
            raise ValueError("no symbols to record")
        if len(syms) > cfg.max_symbols:
            raise ValueError(
                f"{len(syms)} symbols > max_symbols {cfg.max_symbols} (free plan limit, NOT VERIFIED: 30); "
                "raise --max-symbols only if your plan allows it"
            )
        self.cfg, self.symbols = cfg, syms
        self._key, self._sec = credentials
        self._connect, self._active = connect, active or nyse_active()
        self._clock_ns, self._sleep, self._mono = clock_ns, sleep, mono
        self.root = Path(cfg.out_dir)
        self.meta_dir = self.root / "_meta"
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.meta_dir / "events.jsonl"
        self.state_path = self.meta_dir / "state.json"
        self.guard = DiskGuard(
            self.root, int(cfg.min_free_gb * 1e9), check_interval_s=cfg.disk_check_s, usage=disk_usage, clock=mono,
            on_change=self._on_disk_change,
        )
        self._writers: Dict[str, HourlyGzWriter] = {}
        self.counts: Counter = Counter()
        self.dropped: Counter = Counter()
        self.parse_errors = 0
        self.gaps = 0
        self.gap_seconds = 0.0
        self.connected = False
        self.fatal: Optional[str] = None
        self.started_ns = clock_ns()
        self._hb_prev: Counter = Counter()

    # ── event log (secrets scrubbed) ──
    def log(self, type_: str, **fields: Any) -> None:
        rec = {"type": type_, "ts_ns": self._clock_ns(), "market": self.cfg.feed, **fields}
        line = redact(json.dumps(rec, separators=(",", ":"), default=str), self._key, self._sec)
        with open(self.events_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def _on_disk_change(self, tripped: bool, free: int) -> None:
        if tripped:
            for w in self._writers.values():
                w.close()
        self.log("disk_guard", tripped=tripped, free_bytes=free, min_free_bytes=self.guard.min_free)

    def _write(self, kind: str, rec: Dict[str, Any]) -> None:
        if not self.guard.ok():
            self.dropped[kind] += 1
            return
        w = self._writers.get(kind)
        if w is None:
            w = self._writers[kind] = HourlyGzWriter(
                self.root, "alpaca", self.cfg.feed, kind, flush_s=self.cfg.flush_s, clock=self._mono
            )
        w.write(rec)
        self.counts[kind] += 1

    # ── messages ──
    def _error(self, m: Dict[str, Any]) -> None:
        code = m.get("code")
        msg = redact(str(m.get("msg"))[:200], self._key, self._sec)
        if code in alpaca.FATAL_CODES:
            raise Fatal(f"{code} {msg} ({alpaca.FATAL_CODES[code]})")
        if code == alpaca.CONN_LIMIT_CODE:
            raise _ConnLimit(f"{code} {msg}")
        raise RuntimeError(f"stream error {code} {msg}")

    def handle_frame(self, raw: Any, rx_ns: int) -> List[str]:
        """Write data messages; return the control kinds seen (connected/authenticated/subscription)."""
        try:
            frame = json.loads(raw)
        except (TypeError, ValueError):
            self._parse_error("not JSON", raw)
            return []
        control = []
        for kind, m in alpaca.classify(frame):
            if kind in ("trade", "quote", "corr"):
                try:
                    rec = alpaca.to_record(kind, m, rx_ns)
                except alpaca.ParseError as exc:
                    self._parse_error(str(exc), m)
                    continue
                self._write({"trade": "trades", "quote": "quotes", "corr": "corr"}[kind], rec)
            elif kind == "error":
                self._error(m)
            elif kind in ("connected", "authenticated", "subscription"):
                control.append(kind)
                if kind == "subscription":
                    self.log("subscribed", trades=m.get("trades"), quotes=m.get("quotes"))
        return control

    def _parse_error(self, err: str, raw: Any) -> None:
        self.parse_errors += 1
        if self.parse_errors <= self.cfg.parse_error_samples:
            self.log("parse_error", error=err, raw=str(raw)[:300])

    async def _expect(self, ws, want: str) -> int:
        deadline = self._mono() + self.cfg.handshake_timeout_s
        while True:
            left = deadline - self._mono()
            if left <= 0:
                raise RuntimeError(f"handshake timeout waiting for {want}")
            raw = await asyncio.wait_for(ws.recv(), left)
            rx = self._clock_ns()
            if want in self.handle_frame(raw, rx):
                return rx

    # ── connection loop ──
    async def _session(self, gap_start: Optional[int]) -> None:
        """One connection: handshake, close the pending gap at the subscription, then read until failure."""
        url = alpaca.stream_url(self.cfg.feed, self.cfg.base_url)
        async with self._connect(url) as ws:
            self.log("connect", conn=self.CONN, url=url)
            await self._expect(ws, "connected")
            await ws.send(alpaca.auth_message(self._key, self._sec))
            await self._expect(ws, "authenticated")
            self.log("authenticated")
            await ws.send(alpaca.subscribe_message(self.symbols))
            rx = await self._expect(ws, "subscription")
            self.connected = True
            self._attempt = 0
            if gap_start is not None:
                dur = (rx - gap_start) / 1e9
                self.gaps += 1
                self.gap_seconds += dur
                self.log("gap", conn=self.CONN, start_ns=gap_start, end_ns=rx, duration_s=round(dur, 3),
                         reason=self._gap_reason)
            self._last_rx = rx
            while True:
                active = self._active(self._clock_ns())
                timeout = self.cfg.stale_s if active else min(self.cfg.stale_s, 60.0)
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout)
                except asyncio.TimeoutError:
                    if self._active(self._clock_ns()) and active:
                        raise _Stale(f"no message for {self.cfg.stale_s:.0f}s in session") from None
                    continue
                rx = self._clock_ns()
                self.handle_frame(raw, rx)
                self._last_rx = rx

    _gap_reason = ""
    _attempt = 0
    _last_rx: Optional[int] = None

    async def _conn_loop(self, stop: asyncio.Event) -> None:
        gap_start: Optional[int] = None
        while not stop.is_set():
            delay = None
            try:
                await self._session(gap_start)
                reason = "closed"
            except asyncio.CancelledError:
                self.connected = False
                raise
            except Fatal as exc:
                self.connected = False
                self.fatal = str(exc)
                self.log("fatal", reason=self.fatal)
                stop.set()
                return
            except _ConnLimit as exc:
                reason, delay = f"connection limit: {exc}", self.cfg.conn_limit_backoff_s
            except Exception as exc:  # noqa: BLE001 — transport/protocol failure: reconnect
                reason = redact(f"{type(exc).__name__}: {exc}", self._key, self._sec)[:300]
            self.connected = False
            if stop.is_set():
                break
            if gap_start is None or (self._last_rx is not None and self._last_rx > gap_start):
                gap_start = self._last_rx if self._last_rx is not None else self._clock_ns()
            self._gap_reason = reason
            self.log("disconnect", conn=self.CONN, reason=reason)
            self._attempt += 1
            if delay is None:
                delay = min(self.cfg.backoff_max_s, self.cfg.backoff_base_s * 2 ** (self._attempt - 1))
            await self._sleep(delay)

    # ── heartbeat ──
    def write_state(self) -> Dict[str, Any]:
        state = {
            "started_ns": self.started_ns,
            "now_ns": self._clock_ns(),
            "feed": self.cfg.feed,
            "symbols": self.symbols,
            "counts": dict(self.counts),
            "dropped_disk_guard": dict(self.dropped),
            "parse_errors": self.parse_errors,
            "gaps": self.gaps,
            "gap_seconds": round(self.gap_seconds, 3),
            "connected": self.connected,
            "fatal": self.fatal,
            "disk_tripped": self.guard.tripped,
            "free_bytes": self.guard.free_bytes,
        }
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        os.replace(tmp, self.state_path)
        return state

    async def _heartbeat(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self._sleep(self.cfg.heartbeat_s)
            self.guard.ok()
            delta = {f"{self.cfg.feed}/{k}": v - self._hb_prev.get(k, 0) for k, v in self.counts.items()}
            self._hb_prev = Counter(self.counts)
            for w in self._writers.values():
                w.flush()
            self.log(
                "heartbeat", window_s=self.cfg.heartbeat_s, counts=delta, dropped=dict(self.dropped),
                parse_errors=self.parse_errors, free_bytes=self.guard.free_bytes, disk_tripped=self.guard.tripped,
                connected=int(self.connected), gaps=self.gaps, in_session=self._active(self._clock_ns()),
            )
            self.write_state()

    async def run(self, stop: asyncio.Event) -> int:
        self.log("start", feed=self.cfg.feed, symbols=self.symbols, min_free_gb=self.cfg.min_free_gb)
        tasks = [asyncio.create_task(self._conn_loop(stop)), asyncio.create_task(self._heartbeat(stop))]
        try:
            await stop.wait()
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for w in self._writers.values():
                w.close()
            self.write_state()
            self.log("stop", fatal=self.fatal)
        return 3 if self.fatal else 0
