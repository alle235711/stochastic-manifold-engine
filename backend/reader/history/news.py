"""Historical Alpaca News loader (Benzinga), REST v1beta1, into the R1 store.

* Reuses ``AlpacaNewsSource.backfill_range`` (same request shape, same parser, same content
  hash as the live archiver): a row loaded here is the SAME row the stream would have stored,
  so the load is idempotent on ``(source, source_id)`` and can overlap the live archive.
* ``origin = "historical_rest"``: ``receive_timestamp`` is the fetch time and must never be
  read as a latency (``NewsStore.latency_samples`` excludes these rows).
* Paginated (``next_page_token``) inside ``backfill_range``; the range is cut into chunks
  (default one UTC day). A finished chunk is recorded in ``history_progress`` (append-only), so
  an interrupted load resumes at the first chunk not covered by a ``done`` row. A chunk that
  hits ``rest_max_pages`` is split in halves (down to ``min_chunk_minutes``) and retried.
* Rate limited by a minimum interval between requests (default 100 requests/minute; the quoted
  free-plan limit of 200/minute is NOT verified against the documentation).
* Secrets only from the environment; this module never logs a header.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, List, Optional, Tuple

from ..archiver.alpaca_news import SOURCE, AlpacaNewsSource, BackfillResult
from ..archiver.common import MinIntervalLimiter
from ..archiver.store import NewsStore
from ..config import ReaderConfig
from ..timeutil import Clock, iso_utc, parse_utc, utc_now

log = logging.getLogger("reader.history.news")

ORIGIN = "historical_rest"
Interval = Tuple[datetime, datetime]


def plan_chunks(start: datetime, end: datetime, chunk_hours: float) -> List[Interval]:
    """Half-open chunks ``[s, e)`` covering ``[start, end)``; aligned to UTC midnight when
    the chunk is a whole number of days so that day boundaries are stable across runs."""
    if end <= start:
        return []
    step = timedelta(hours=chunk_hours)
    out: List[Interval] = []
    cur = start
    while cur < end:
        nxt = min(end, cur + step)
        if step >= timedelta(days=1) and step % timedelta(days=1) == timedelta(0):
            midnight = (cur + step).replace(hour=0, minute=0, second=0, microsecond=0)
            nxt = min(end, midnight if midnight > cur else cur + step)
        out.append((cur, nxt))
        cur = nxt
    return out


def merge_intervals(ivs: List[Interval]) -> List[Interval]:
    out: List[Interval] = []
    for s, e in sorted(ivs):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def covered(chunk: Interval, done: List[Interval]) -> bool:
    return any(s <= chunk[0] and chunk[1] <= e for s, e in merge_intervals(done))


class RateLimitedClient:
    """Wraps an ``httpx.AsyncClient``-like object: one limiter wait per request, request counter."""

    def __init__(self, inner: Any, limiter: MinIntervalLimiter, counter: "Counter"):
        self._inner, self._limiter, self._counter = inner, limiter, counter

    async def __aenter__(self) -> "RateLimitedClient":
        if hasattr(self._inner, "__aenter__"):
            await self._inner.__aenter__()
        return self

    async def __aexit__(self, *exc) -> bool:
        if hasattr(self._inner, "__aexit__"):
            await self._inner.__aexit__(*exc)
        return False

    async def get(self, *args: Any, **kwargs: Any) -> Any:
        await self._limiter.wait()
        self._counter.requests += 1
        return await self._inner.get(*args, **kwargs)


@dataclass
class Counter:
    requests: int = 0


@dataclass
class NewsLoadReport:
    chunks_planned: int = 0
    chunks_skipped_done: int = 0
    chunks_loaded: int = 0
    chunks_split: int = 0
    chunks_truncated: int = 0
    chunks_failed: int = 0
    fetched: int = 0
    new_items: int = 0
    revisions: int = 0
    requests: int = 0
    aborted: Optional[str] = None
    errors: List[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.aborted is None and not self.chunks_failed and not self.chunks_truncated


class HistoryNewsLoader:
    def __init__(self, cfg: ReaderConfig, key_id: str, secret: str, store: NewsStore, *,
                 clock: Clock = utc_now, http_client_factory: Optional[Callable[[], Any]] = None,
                 sleep: Optional[Callable[[float], Any]] = None,
                 progress: Optional[Callable[[str], None]] = None,
                 limiter: Optional[MinIntervalLimiter] = None):
        self.cfg, self.store, self.clock = cfg, store, clock
        self.progress = progress or (lambda msg: None)
        self._counter = Counter()
        self._limiter = limiter or MinIntervalLimiter(60.0 / cfg.history.requests_per_minute)
        inner_factory = http_client_factory or self._default_client
        self.source = AlpacaNewsSource(
            cfg.alpaca, key_id, secret, store, clock=clock,
            http_client_factory=lambda: RateLimitedClient(inner_factory(), self._limiter, self._counter),
            sleep=sleep or asyncio.sleep)

    def _default_client(self):
        import httpx
        return httpx.AsyncClient(timeout=self.cfg.alpaca.rest_timeout_s)

    # ---------------------------------------------------------------------------------------
    def pending_chunks(self, start: datetime, end: datetime) -> Tuple[List[Interval], int]:
        planned = plan_chunks(start, end, self.cfg.history.chunk_hours)
        done = [(parse_utc(a), parse_utc(b)) for a, b in self.store.history_done_ranges(SOURCE)]
        todo = [c for c in planned if not covered(c, done)]
        return todo, len(planned)

    async def _load_chunk(self, chunk: Interval, rep: NewsLoadReport, depth: int = 0) -> None:
        s, e = chunk
        started = iso_utc(self.clock())
        before = self._counter.requests
        res: BackfillResult = await self.source.backfill_range(
            s, e - timedelta(seconds=1), origin=ORIGIN, include_content=self.cfg.history.news_include_content)
        used = self._counter.requests - before
        rep.fetched += res.fetched
        rep.new_items += res.new_items
        rep.revisions += res.revisions
        detail = {"pages": res.pages, "unparseable": res.unparseable, "error": res.error, "depth": depth}
        if res.complete:
            self.store.record_history_chunk(source=SOURCE, range_start=iso_utc(s), range_end=iso_utc(e),
                                            status="done", fetched=res.fetched, new_items=res.new_items,
                                            requests=used, started_utc=started, finished_utc=iso_utc(self.clock()),
                                            detail=detail)
            rep.chunks_loaded += 1
            self.progress(f"  {s:%Y-%m-%d %H:%M} -> {e:%Y-%m-%d %H:%M} UTC: fetched={res.fetched} "
                          f"new={res.new_items} pages={res.pages} requests={used}")
            return
        if res.error and res.error.startswith("auth:"):
            rep.aborted = f"authentication failed ({res.error}); nothing recorded for this chunk"
            return
        too_big = bool(res.error and "rest_max_pages" in res.error)
        if too_big and (e - s) > timedelta(minutes=self.cfg.history.min_chunk_minutes) * 2:
            rep.chunks_split += 1
            mid = s + (e - s) / 2
            mid = mid.replace(microsecond=0)
            self.progress(f"  chunk {s:%Y-%m-%d %H:%M} hit rest_max_pages: splitting at {mid:%H:%M}")
            for half in ((s, mid), (mid, e)):
                await self._load_chunk(half, rep, depth + 1)
                if rep.aborted:
                    return
            return
        status = "truncated" if too_big else "failed"
        self.store.record_history_chunk(source=SOURCE, range_start=iso_utc(s), range_end=iso_utc(e),
                                        status=status, fetched=res.fetched, new_items=res.new_items,
                                        requests=used, started_utc=started, finished_utc=iso_utc(self.clock()),
                                        detail=detail)
        if too_big:
            rep.chunks_truncated += 1
        else:
            rep.chunks_failed += 1
        rep.errors.append(f"{iso_utc(s)} -> {iso_utc(e)}: {res.error}")
        self.progress(f"  {s:%Y-%m-%d %H:%M} -> {e:%Y-%m-%d %H:%M} UTC: {status.upper()} ({res.error})")

    async def load(self, start: datetime, end: datetime, *, max_consecutive_failures: int = 3) -> NewsLoadReport:
        """Load ``[start, end)`` (aware UTC). Never raises for a network/HTTP problem."""
        rep = NewsLoadReport()
        todo, total = self.pending_chunks(start, end)
        rep.chunks_planned = total
        rep.chunks_skipped_done = total - len(todo)
        self.progress(f"{total} chunk(s) planned, {rep.chunks_skipped_done} already done, {len(todo)} to load")
        consecutive = 0
        for chunk in todo:
            failed_before = rep.chunks_failed
            await self._load_chunk(chunk, rep)
            if rep.aborted:
                break
            consecutive = consecutive + 1 if rep.chunks_failed > failed_before else 0
            if consecutive >= max_consecutive_failures:
                rep.aborted = f"{consecutive} consecutive failed chunks: stopping (rerun to resume)"
                break
        rep.requests = self._counter.requests
        return rep


def utc_range(from_day: str, to_day: str) -> Interval:
    """``YYYY-MM-DD`` .. ``YYYY-MM-DD`` (both UTC days, the end day inclusive) -> ``[start, end)``."""
    s = datetime.strptime(from_day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    e = datetime.strptime(to_day, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)
    return s, e
