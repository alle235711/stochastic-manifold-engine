"""Orchestration of the sources: one failing source never stops the others."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timedelta
from typing import Any, Awaitable, Callable, Optional

from ..config import ReaderConfig, RedactingFilter, Secrets, source_status
from ..timeutil import Clock, iso_utc, utc_now
from .alpaca_news import AlpacaNewsSource, BackfillResult
from .common import backoff_delay, make_stop_aware_sleep
from .edgar import EdgarSource
from .store import NewsStore

log = logging.getLogger("reader.archiver.service")


class Archiver:
    def __init__(self, cfg: ReaderConfig, secrets: Secrets, store: NewsStore, *, clock: Clock = utc_now,
                 ws_connect: Optional[Callable[[str], Any]] = None,
                 alpaca_http: Optional[Callable[[], Any]] = None, edgar_http: Optional[Callable[[], Any]] = None,
                 sleep: Optional[Callable[[float], Awaitable[None]]] = None,
                 rng: Callable[[], float] = random.random):
        self.cfg, self.secrets, self.store, self.clock = cfg, secrets, store, clock
        self.status = source_status(cfg, secrets)
        store.redact = RedactingFilter(secrets.redactable()).scrub
        self._ws_connect, self._alpaca_http, self._edgar_http = ws_connect, alpaca_http, edgar_http
        self._sleep, self._rng = sleep, rng
        self.alpaca: Optional[AlpacaNewsSource] = None
        self.edgar: Optional[EdgarSource] = None
        if self.status["alpaca_news"][0]:
            self.alpaca = AlpacaNewsSource(cfg.alpaca, secrets.alpaca_key_id, secrets.alpaca_secret, store,
                                           clock=clock, connect=ws_connect, http_client_factory=alpaca_http,
                                           sleep=sleep, rng=rng)
        if self.status["sec_edgar_8k"][0]:
            self.edgar = EdgarSource(cfg.edgar, secrets.edgar_user_agent, store, clock=clock,
                                     http_client_factory=edgar_http, sleep=sleep, rng=rng)

    def enabled_sources(self):
        return [name for name, (ok, _) in self.status.items() if ok]

    def record_disabled(self) -> None:
        for name, (ok, reason) in self.status.items():
            if not ok:
                self.store.record_event(iso_utc(self.clock()), name, "disabled", {"reason": reason})
                log.warning("source %s is disabled: %s", name, reason)

    async def _guard(self, name: str, run: Callable[[asyncio.Event], Awaitable[None]], stop: asyncio.Event) -> None:
        """Restart a source that raised unexpectedly (a bug must not end the process)."""
        attempt = 0
        sleep = self._sleep or make_stop_aware_sleep(stop)
        while not stop.is_set():
            try:
                await run(stop)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                attempt += 1
                log.exception("source %s crashed: %s", name, type(exc).__name__)
                self.store.record_event(iso_utc(self.clock()), name, "crashed",
                                        {"error": f"{type(exc).__name__}: {str(exc)[:300]}", "attempt": attempt})
                await sleep(backoff_delay(attempt, 5.0, 300.0, self._rng))

    async def run(self, stop: Optional[asyncio.Event] = None) -> None:
        stop = stop or asyncio.Event()
        self.record_disabled()
        tasks = []
        if self.alpaca:
            tasks.append(asyncio.ensure_future(self._guard("alpaca_news", self.alpaca.run, stop)))
        if self.edgar:
            tasks.append(asyncio.ensure_future(self._guard("sec_edgar_8k", self.edgar.run, stop)))
        if not tasks:
            log.warning("no source enabled: idling (set the credentials in the environment and restart)")
            await stop.wait()
            return
        try:
            await asyncio.gather(*tasks)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def backfill(self, start: datetime, end: datetime, *, chunk_hours: float = 24.0) -> BackfillResult:
        """Manual backfill of Alpaca news over [start, end], one gap row per chunk."""
        if self.alpaca is None:
            raise RuntimeError("alpaca_news is disabled: " + self.status["alpaca_news"][1])
        self.alpaca.stop = asyncio.Event()
        total = BackfillResult()
        cur = start
        while cur < end:
            nxt = min(end, cur + timedelta(hours=chunk_hours))
            res = await self.alpaca.backfill_range(cur, nxt, origin="rest_backfill")
            self.alpaca._record_gap(cur, nxt, "manual_backfill", res)
            total.fetched += res.fetched
            total.new_items += res.new_items
            total.revisions += res.revisions
            total.pages += res.pages
            total.unparseable += res.unparseable
            if not res.complete:
                total.complete, total.error = False, res.error
            cur = nxt
        return total
