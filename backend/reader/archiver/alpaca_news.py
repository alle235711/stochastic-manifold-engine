"""Alpaca News (Benzinga) archiver: real-time WebSocket + REST backfill.

ENDPOINTS AND SCHEMA ARE FROM THE DOCUMENTED API AS KNOWN WHEN THIS WAS WRITTEN;
the official pages were NOT reachable from the development environment, so
nothing here was re-read against docs.alpaca.markets (see the PR). All of it is
isolated in a few places so a schema surprise is a one-function fix:

* ``parse_alpaca_item``  the ONLY place that knows the message schema;
* ``STREAM_AUTH`` / ``STREAM_SUBSCRIBE`` / ``classify_frame``  the WS protocol;
* ``AlpacaNewsSource._rest_page``  the REST request/response shape.

Documented shape used here
  stream  wss://stream.data.alpaca.markets/v1beta1/news
          <- [{"T":"success","msg":"connected"}]
          -> {"action":"auth","key":...,"secret":...}
          <- [{"T":"success","msg":"authenticated"}]
          -> {"action":"subscribe","news":["*"]}
          <- [{"T":"subscription","news":["*"]}]
          <- [{"T":"n","id":123,"headline":...,"summary":...,"author":...,
               "created_at":"2022-01-05T22:00:37Z","updated_at":...,"url":...,
               "content":"<p>...","symbols":["AAPL"],"source":"benzinga"}]
          <- [{"T":"error","code":406,"msg":"connection limit exceeded"}]
  REST    GET https://data.alpaca.markets/v1beta1/news
          headers APCA-API-KEY-ID / APCA-API-SECRET-KEY
          params  start, end (RFC 3339), limit (<= 50), sort=asc|desc,
                  include_content, exclude_contentless, page_token
          -> {"news":[{...same item without "T"...}],"next_page_token":str|null}
Read only: no endpoint other than market-data news is ever called.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from ..config import AlpacaConfig
from ..timeutil import Clock, iso_utc, parse_utc, utc_now
from .common import SleepFn, backoff_delay, make_stop_aware_sleep
from .store import NewsRecord, NewsStore, canonical_json, sha256_hex

log = logging.getLogger("reader.archiver.alpaca")

SOURCE = "alpaca_news"

# ---- protocol ---------------------------------------------------------------------------------


def STREAM_AUTH(key_id: str, secret: str) -> str:
    return json.dumps({"action": "auth", "key": key_id, "secret": secret})


STREAM_SUBSCRIBE = json.dumps({"action": "subscribe", "news": ["*"]})

# error codes of the market-data stream (documented)
AUTH_FATAL_CODES = {401, 402, 403}   # not authenticated / auth failed / already authenticated
NO_ACCESS_CODES = {409}              # insufficient subscription


class ParseError(ValueError):
    pass


class StreamAuthFailed(Exception):
    pass


class StreamNoAccess(Exception):
    pass


class StreamError(Exception):
    pass


def classify_frame(frame: Any) -> List[Tuple[str, Dict[str, Any]]]:
    """Frame (already JSON-decoded) -> list of ``(kind, message)``.

    kind in: ``news`` | ``connected`` | ``authenticated`` | ``subscription`` |
    ``error`` | ``other``."""
    msgs = frame if isinstance(frame, list) else [frame]
    out: List[Tuple[str, Dict[str, Any]]] = []
    for m in msgs:
        if not isinstance(m, dict):
            out.append(("other", {"value": m}))
            continue
        t = m.get("T")
        if t == "n":
            out.append(("news", m))
        elif t == "success" and m.get("msg") == "connected":
            out.append(("connected", m))
        elif t == "success" and m.get("msg") == "authenticated":
            out.append(("authenticated", m))
        elif t == "subscription":
            out.append(("subscription", m))
        elif t == "error":
            out.append(("error", m))
        else:
            out.append(("other", m))
    return out


# ---- the one parser ---------------------------------------------------------------------------


def _norm_ts(value: Any) -> Tuple[Optional[str], str]:
    """-> (UTC iso or None, status)."""
    if value is None or value == "":
        return None, "missing"
    if not isinstance(value, str):
        return None, "invalid"
    try:
        return iso_utc(parse_utc(value)), "ok"
    except ValueError as exc:
        return None, "naive" if "naive" in str(exc) else "invalid"


def parse_alpaca_item(item: Dict[str, Any], *, receive_ts: str, origin: str) -> NewsRecord:
    """One Alpaca news item (stream message or REST element) -> ``NewsRecord``.

    ``receive_ts`` is the UTC instant at which the message reached us (stream)
    or the REST page was fetched. ``raw_json`` keeps the item exactly as
    received (including the stream's ``"T"`` marker). ``content_hash`` covers
    the semantically stable fields only (headline, summary, url, symbols as a
    sorted set, normalised created/updated, author, source) and ignores
    ``content``/``images``/``T``, so the same item arriving by stream and by
    REST hashes identically and an edit (new ``updated_at``/headline) is a
    revision."""
    if not isinstance(item, dict):
        raise ParseError("item is not an object")
    raw_id = item.get("id")
    if isinstance(raw_id, bool) or not isinstance(raw_id, (int, str)) or str(raw_id).strip() == "":
        raise ParseError("missing id")
    source_id = str(raw_id).strip()
    created, status = _norm_ts(item.get("created_at"))
    updated, _ = _norm_ts(item.get("updated_at"))
    symbols = item.get("symbols")
    symbols = [s for s in symbols if isinstance(s, str)] if isinstance(symbols, list) else []
    headline = item.get("headline") if isinstance(item.get("headline"), str) else None
    summary = item.get("summary") if isinstance(item.get("summary"), str) else None
    url = item.get("url") if isinstance(item.get("url"), str) else None
    core = {"headline": headline, "summary": summary, "url": url, "symbols": sorted(set(symbols)),
            "created_at": created if status == "ok" else item.get("created_at"),
            "updated_at": updated if updated else item.get("updated_at"),
            "author": item.get("author"), "source": item.get("source")}
    return NewsRecord(source=SOURCE, source_id=source_id, source_timestamp=created,
                      source_updated_timestamp=updated, ts_status=status, receive_timestamp=receive_ts,
                      origin=origin, symbols=symbols, headline=headline, summary=summary, url=url,
                      raw_json=canonical_json(item), content_hash=sha256_hex(canonical_json(core)))


def rehash_raw(raw_json: str) -> str:
    """Recompute the content hash from a stored ``raw_json`` (integrity check)."""
    return parse_alpaca_item(json.loads(raw_json), receive_ts="1970-01-01T00:00:00.000000Z",
                             origin="stream").content_hash


# ---- backfill ---------------------------------------------------------------------------------


@dataclass
class BackfillResult:
    fetched: int = 0
    new_items: int = 0
    revisions: int = 0
    pages: int = 0
    unparseable: int = 0
    complete: bool = True
    error: Optional[str] = None

    @property
    def status(self) -> str:
        if self.complete:
            return "filled"
        return "partial" if self.fetched else "failed"


class RestError(Exception):
    pass


def _rfc3339(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AlpacaNewsSource:
    def __init__(self, cfg: AlpacaConfig, key_id: str, secret: str, store: NewsStore, *,
                 clock: Clock = utc_now, connect: Optional[Callable[[str], Any]] = None,
                 http_client_factory: Optional[Callable[[], Any]] = None,
                 sleep: Optional[SleepFn] = None, rng: Callable[[], float] = random.random):
        self.cfg = cfg
        self._key_id = key_id
        self._secret = secret
        self.store = store
        self.clock = clock
        self._connect = connect or self._default_connect
        self._http_factory = http_client_factory or self._default_http_client
        self._sleep_override = sleep
        self._rng = rng
        self.stop: Optional[asyncio.Event] = None
        self.stream_ok = False  # True while subscribed
        self._subscribed_mono: Optional[float] = None
        self._backfills: set = set()

    # ---- plumbing -----------------------------------------------------------------------------
    @staticmethod
    def _default_connect(url: str):
        from websockets.asyncio.client import connect
        return connect(url, ping_interval=20, ping_timeout=20, max_size=8 * 1024 * 1024, open_timeout=15)

    def _default_http_client(self):
        import httpx
        return httpx.AsyncClient(timeout=self.cfg.rest_timeout_s)

    def _event(self, event: str, **detail: Any) -> None:
        self.store.record_event(iso_utc(self.clock()), SOURCE, event, detail)

    async def _sleep(self, seconds: float) -> None:
        await (self._sleep_override or make_stop_aware_sleep(self.stop))(seconds)

    def _rest_headers(self) -> Dict[str, str]:
        return {"APCA-API-KEY-ID": self._key_id, "APCA-API-SECRET-KEY": self._secret, "Accept": "application/json"}

    # ---- REST ---------------------------------------------------------------------------------
    async def _rest_page(self, client: Any, params: Dict[str, Any]) -> Dict[str, Any]:
        """One REST request with retries. Returns the decoded body."""
        last = "no attempt"
        for attempt in range(self.cfg.rest_max_attempts):
            try:
                resp = await client.get(self.cfg.rest_url, params=params, headers=self._rest_headers())
            except Exception as exc:  # network error
                last = f"{type(exc).__name__}: {exc}"
            else:
                code = resp.status_code
                if code == 200:
                    try:
                        body = resp.json()
                    except ValueError as exc:
                        raise RestError(f"invalid JSON from REST: {exc}") from exc
                    if not isinstance(body, dict):
                        raise RestError("REST body is not an object")
                    return body
                if code in (401, 403):
                    raise StreamAuthFailed(f"REST {code}")
                if code == 429 or code >= 500:
                    last = f"HTTP {code}"
                    retry_after = resp.headers.get("Retry-After")
                    try:
                        wait = float(retry_after) if retry_after else None
                    except ValueError:
                        wait = None
                    default = backoff_delay(attempt, self.cfg.backoff_base_s, self.cfg.backoff_max_s, self._rng)
                    await self._sleep(wait if wait is not None else default)
                    continue
                raise RestError(f"HTTP {code}")
            await self._sleep(backoff_delay(attempt, self.cfg.backoff_base_s, self.cfg.backoff_max_s, self._rng))
        raise RestError(f"REST failed after {self.cfg.rest_max_attempts} attempts: {last}")

    async def backfill_range(self, start: datetime, end: datetime, *, origin: str = "rest_backfill",
                             include_content: bool = True) -> BackfillResult:
        """Fetch every item with created_at in [start, end] (REST, ascending) and store it.
        Never raises: a failure is returned in the result (items already stored stay).
        ``include_content=False`` (historical loader, slice R2) asks for the items without the
        article body: ``content_hash`` ignores the body, so a row stored this way is the same
        row as the one the stream would have stored (idempotent on (source, source_id))."""
        res = BackfillResult()
        params: Dict[str, Any] = {"start": _rfc3339(start), "end": _rfc3339(end + timedelta(seconds=1)),
                                  "limit": self.cfg.rest_page_limit, "sort": "asc",
                                  "include_content": "true" if include_content else "false",
                                  "exclude_contentless": "false"}
        try:
            async with self._http_factory() as client:
                token = None
                for _ in range(self.cfg.rest_max_pages):
                    page_params = dict(params)
                    if token:
                        page_params["page_token"] = token
                    body = await self._rest_page(client, page_params)
                    rx = iso_utc(self.clock())
                    items = body.get("news") or []
                    records = []
                    for item in items if isinstance(items, list) else []:
                        try:
                            records.append(parse_alpaca_item(item, receive_ts=rx, origin=origin))
                        except ParseError as exc:
                            res.unparseable += 1
                            self._event("unparseable_item", error=str(exc), item=canonical_json(item)[:2000])
                    counts = self.store.insert_many(records)
                    res.pages += 1
                    res.fetched += len(records)
                    res.new_items += counts.inserted
                    res.revisions += counts.revision
                    token = body.get("next_page_token")
                    if not token:
                        return res
                res.complete = False
                res.error = f"stopped after rest_max_pages={self.cfg.rest_max_pages}"
        except StreamAuthFailed as exc:
            res.complete, res.error = False, f"auth: {exc}"
        except Exception as exc:
            res.complete, res.error = False, f"{type(exc).__name__}: {exc}"
        return res

    def _record_gap(self, start: datetime, end: datetime, reason: str, res: BackfillResult, **detail: Any) -> None:
        status = detail.pop("status", None) or res.status
        self.store.record_gap(source=SOURCE, gap_start_utc=iso_utc(start), gap_end_utc=iso_utc(end),
                              detected_utc=iso_utc(self.clock()), reason=reason, status=status,
                              fetched=res.fetched, new_items=res.new_items,
                              detail={"pages": res.pages, "revisions": res.revisions, "unparseable": res.unparseable,
                                      "error": res.error, **detail})

    def gap_window(self, now: datetime) -> Tuple[Optional[datetime], str, bool]:
        """Where the next gap-backfill starts: ``(start, reason, truncated)``;
        ``start`` is None when there is nothing to recover (first run with lookback 0)."""
        last = self.store.last_activity(SOURCE)
        if last is None:
            if self.cfg.first_run_lookback_minutes <= 0:
                return None, "first_run", False
            return now - timedelta(minutes=self.cfg.first_run_lookback_minutes), "first_run", False
        start = parse_utc(last) - timedelta(seconds=self.cfg.backfill_overlap_s)
        floor = now - timedelta(hours=self.cfg.max_backfill_lookback_hours)
        return (floor, "reconnect", True) if start < floor else (start, "reconnect", False)

    async def backfill_gap(self, end: datetime, window: Tuple[Optional[datetime], str, bool]) -> None:
        start, reason, truncated = window
        if start is None:
            return
        self._event("backfill_start", start=iso_utc(start), end=iso_utc(end), reason=reason)
        res = await self.backfill_range(start, end, origin="rest_backfill")
        self._record_gap(start, end, reason, res, status="truncated" if (truncated and res.complete) else res.status)
        self._event("backfill_done", fetched=res.fetched, new=res.new_items, complete=res.complete, error=res.error)

    # ---- stream -------------------------------------------------------------------------------
    async def _recv_or_stop(self, ws: Any, timeout: float):
        recv = asyncio.ensure_future(ws.recv())
        stopper = asyncio.ensure_future(self.stop.wait())
        try:
            done, _ = await asyncio.wait({recv, stopper}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
            if recv in done:
                return "msg", recv.result()
            if stopper in done:
                return "stop", None
            return "timeout", None
        finally:
            for t in (recv, stopper):
                if not t.done():
                    t.cancel()

    async def _session(self) -> float:
        """One WebSocket connection. Returns the seconds it stayed subscribed. Raises on failure."""
        from websockets.exceptions import ConnectionClosed
        self._subscribed_mono = None
        # the gap is measured BEFORE this session writes any event of its own
        window = self.gap_window(self.clock())
        async with self._connect(self.cfg.stream_url) as ws:
            self._event("connect", url=self.cfg.stream_url)
            await ws.send(STREAM_AUTH(self._key_id, self._secret))
            while not self.stop.is_set():
                try:
                    kind, data = await self._recv_or_stop(ws, self.cfg.alive_event_interval_s)
                except ConnectionClosed as exc:
                    self.stream_ok = False
                    raise StreamError(f"closed: {exc}") from exc
                if kind == "stop":
                    break
                if kind == "timeout":
                    self._event("alive")
                    continue
                rx = self.clock()
                try:
                    frame = json.loads(data)
                except (TypeError, ValueError):
                    self._event("bad_frame", frame=(data if isinstance(data, str) else repr(data))[:2000])
                    continue
                for msg_kind, msg in classify_frame(frame):
                    if msg_kind == "news":
                        self._store_news(msg, rx)
                    elif msg_kind == "connected":
                        self._event("connected")
                    elif msg_kind == "authenticated":
                        self._event("authenticated")
                        await ws.send(STREAM_SUBSCRIBE)
                    elif msg_kind == "subscription":
                        self._event("subscribed", news=msg.get("news"))
                        self.stream_ok = True
                        self._subscribed_mono = time.monotonic()
                        self._spawn(self.backfill_gap(rx, window))
                    elif msg_kind == "error":
                        self._raise_stream_error(msg)
                    else:
                        self._event("other_frame", frame=canonical_json(msg)[:500])
            self._event("stop_requested")
            return self._stayed()

    def _stayed(self) -> float:
        return (time.monotonic() - self._subscribed_mono) if self._subscribed_mono is not None else 0.0

    def _was_stable(self) -> bool:
        return self._subscribed_mono is not None and self._stayed() >= self.cfg.stable_after_s

    def _raise_stream_error(self, msg: Dict[str, Any]) -> None:
        code = msg.get("code")
        text = str(msg.get("msg"))
        self._event("stream_error", code=code, msg=text)
        self.stream_ok = False
        if code in AUTH_FATAL_CODES:
            raise StreamAuthFailed(f"{code} {text}")
        if code in NO_ACCESS_CODES:
            raise StreamNoAccess(f"{code} {text}")
        raise StreamError(f"{code} {text}")

    def _store_news(self, msg: Dict[str, Any], rx: datetime) -> None:
        try:
            rec = parse_alpaca_item(msg, receive_ts=iso_utc(rx), origin="stream")
        except ParseError as exc:
            self._event("unparseable_item", error=str(exc), item=canonical_json(msg)[:2000])
            return
        self.store.insert_news(rec)

    def _spawn(self, coro: Awaitable[None]) -> None:
        task = asyncio.ensure_future(coro)
        self._backfills.add(task)
        task.add_done_callback(self._backfills.discard)

    async def _poll_loop(self) -> None:
        """REST safety net, independent of the stream: re-reads a rolling window
        every ``safety_poll_interval_s`` (every ``degraded_poll_interval_s`` while the
        stream is down). Items found only here are the stream's measured loss."""
        while not self.stop.is_set():
            if self.stream_ok:
                interval = self.cfg.safety_poll_interval_s
                if interval <= 0:  # polling disabled while the stream is healthy
                    await self._sleep(self.cfg.degraded_poll_interval_s)
                    continue
            else:
                interval = self.cfg.degraded_poll_interval_s
            await self._sleep(interval)
            if self.stop.is_set():
                break
            now = self.clock()
            start = now - timedelta(minutes=self.cfg.safety_poll_window_minutes)
            res = await self.backfill_range(start, now, origin="rest_poll")
            if res.complete:
                self._event("poll_ok", covered_until=iso_utc(now), fetched=res.fetched, new=res.new_items)
            else:
                self._event("poll_failed", error=res.error)
            if res.new_items or not res.complete:
                self._record_gap(start, now, "safety_poll_found_missing" if res.complete else "safety_poll_failed", res)

    async def run(self, stop: asyncio.Event) -> None:
        """Run until ``stop`` is set. Never raises (except cancellation)."""
        self.stop = stop
        self._event("start", stream_url=self.cfg.stream_url)
        poller = asyncio.ensure_future(self._poll_loop())
        attempt = 0
        try:
            while not stop.is_set():
                delay = None
                try:
                    stayed = await self._session()
                    if stop.is_set():
                        break
                    attempt = 0 if self._was_stable() else attempt + 1
                    self._event("disconnect", reason="stream ended", stayed_s=round(stayed, 1))
                except StreamAuthFailed as exc:
                    self._event("auth_failed", error=str(exc))
                    log.error("Alpaca stream authentication failed (%s); retrying in %.0fs",
                              str(exc)[:80], self.cfg.auth_retry_s)
                    delay = self.cfg.auth_retry_s
                except StreamNoAccess as exc:
                    self._event("no_access", error=str(exc))
                    log.error("Alpaca stream: insufficient subscription (%s); REST polling only", str(exc)[:80])
                    delay = self.cfg.auth_retry_s
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.stream_ok = False
                    attempt = 0 if self._was_stable() else attempt + 1
                    self._event("disconnect", reason=f"{type(exc).__name__}: {str(exc)[:300]}")
                    log.warning("Alpaca stream dropped: %s: %s", type(exc).__name__, str(exc)[:200])
                self.stream_ok = False
                if stop.is_set():
                    break
                if delay is None:
                    delay = backoff_delay(attempt, self.cfg.backoff_base_s, self.cfg.backoff_max_s, self._rng)
                self._event("backoff", seconds=round(delay, 2), attempt=attempt)
                await self._sleep(delay)
        finally:
            poller.cancel()
            for t in list(self._backfills):
                t.cancel()
            await asyncio.gather(poller, *self._backfills, return_exceptions=True)
            self._event("stop")
