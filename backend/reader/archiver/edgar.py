"""SEC EDGAR 8-K poller (acceptance timestamps as an independent clock).

NOT VERIFIED AGAINST SEC DOCUMENTATION from the development environment (sec.gov
was unreachable); implemented against the "current filings" Atom feed as known:

  GET https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K
        &count=100&start=0&output=atom
  <feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>8-K - ACME CORP (0001234567) (Filer)</title>
      <link href="https://www.sec.gov/Archives/edgar/data/1234567/..-index.htm"/>
      <summary>&lt;b&gt;Filed:&lt;/b&gt; 2026-11-05 &lt;b&gt;AccNo:&lt;/b&gt; 0001234567-26-000123 ...</summary>
      <category term="8-K"/>
      <updated>2026-11-05T16:05:33-05:00</updated>   <- acceptance time, with offset
      <id>urn:tag:sec.gov,2008:accession-number=0001234567-26-000123</id>
  </entry></feed>

The only schema-aware function is ``parse_edgar_feed``. The ticker of a filer
comes from ``company_tickers.json`` (CIK -> ticker), refreshed daily; if it is
unavailable the item is stored with empty ``symbols`` and the CIK in ``raw_json``.

SEC fair access: a descriptive ``User-Agent`` with contact data is mandatory
and at most 10 requests/second are allowed. This module never exceeds
``1 / min_request_interval_s`` (default 4/s, floor 0.1 s) through one shared
limiter, and polls once a minute. 403/429 answers back off up to
``backoff_max_s``. While no user agent is configured the source is DISABLED:
no request is ever made.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import random
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from ..config import EdgarConfig
from ..timeutil import Clock, iso_utc, parse_utc, utc_now
from .common import MinIntervalLimiter, SleepFn, backoff_delay, make_stop_aware_sleep
from .store import NewsRecord, NewsStore, canonical_json, sha256_hex

log = logging.getLogger("reader.archiver.edgar")

SOURCE = "sec_edgar_8k"
ATOM = "{http://www.w3.org/2005/Atom}"
_CIK_RE = re.compile(r"\((\d{10})\)")
_ACC_RE = re.compile(r"accession-number=(\d{10}-\d{2}-\d{6})")


class FeedParseError(ValueError):
    pass


def parse_edgar_feed(xml_text: str, *, receive_ts: str, cik_to_ticker: Optional[Dict[str, str]] = None,
                     origin: str = "edgar_poll") -> List[NewsRecord]:
    """Atom feed text -> records (one per entry/CIK). Entries that cannot be
    keyed (no accession number) are skipped and counted in the exception-free
    return only if parseable; a malformed document raises ``FeedParseError``."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise FeedParseError(f"invalid XML: {exc}") from exc
    cik_to_ticker = cik_to_ticker or {}
    out: List[NewsRecord] = []
    for entry in root.iter(f"{ATOM}entry"):
        def txt(tag: str) -> Optional[str]:
            el = entry.find(f"{ATOM}{tag}")
            return el.text.strip() if el is not None and el.text else None
        eid, title, updated = txt("id"), txt("title"), txt("updated")
        m = _ACC_RE.search(eid or "")
        if not m:
            continue
        accession = m.group(1)
        cik_m = _CIK_RE.search(title or "")
        cik = cik_m.group(1) if cik_m else None
        link_el = entry.find(f"{ATOM}link")
        url = link_el.get("href") if link_el is not None else None
        cat_el = entry.find(f"{ATOM}category")
        form = cat_el.get("term") if cat_el is not None else None
        plain = re.sub(r"<[^>]+>", " ", html.unescape(txt("summary") or ""))
        summary = re.sub(r"\s+", " ", html.unescape(plain)).strip() or None
        try:
            src_ts, status = iso_utc(parse_utc(updated)), "ok"
        except ValueError as exc:
            src_ts, status = None, ("missing" if not updated else "naive" if "naive" in str(exc) else "invalid")
        ticker = cik_to_ticker.get(cik.lstrip("0")) if cik else None
        symbols = [ticker] if ticker else []
        raw = {"accession": accession, "cik": cik, "title": title, "link": url, "form": form,
               "updated": updated, "summary": summary, "id": eid,
               "entry_xml": ET.tostring(entry, encoding="unicode")}
        core = {"accession": accession, "cik": cik, "title": title, "form": form, "updated": src_ts or updated}
        out.append(NewsRecord(source=SOURCE, source_id=f"{accession}:{cik or 'na'}", source_timestamp=src_ts,
                              source_updated_timestamp=None, ts_status=status, receive_timestamp=receive_ts,
                              origin=origin, symbols=symbols, headline=title, summary=summary, url=url,
                              raw_json=canonical_json(raw), content_hash=sha256_hex(canonical_json(core))))
    return out


def rehash_raw(raw_json: str) -> str:
    raw = json.loads(raw_json)
    try:
        src_ts = iso_utc(parse_utc(raw["updated"]))
    except (ValueError, KeyError, TypeError):
        src_ts = None
    core = {"accession": raw.get("accession"), "cik": raw.get("cik"), "title": raw.get("title"),
            "form": raw.get("form"), "updated": src_ts or raw.get("updated")}
    return sha256_hex(canonical_json(core))


def parse_company_tickers(body: Any) -> Dict[str, str]:
    """``company_tickers.json`` -> ``{cik without leading zeros: ticker}``."""
    out: Dict[str, str] = {}
    rows = body.values() if isinstance(body, dict) else body if isinstance(body, list) else []
    for row in rows:
        if isinstance(row, dict) and row.get("cik_str") is not None and row.get("ticker"):
            out[str(int(row["cik_str"]))] = str(row["ticker"])
    return out


class EdgarSource:
    def __init__(self, cfg: EdgarConfig, user_agent: str, store: NewsStore, *, clock: Clock = utc_now,
                 http_client_factory: Optional[Callable[[], Any]] = None, sleep: Optional[SleepFn] = None,
                 limiter: Optional[MinIntervalLimiter] = None, rng: Callable[[], float] = random.random):
        self.cfg = cfg
        self._ua = user_agent
        self.store = store
        self.clock = clock
        self._http_factory = http_client_factory or self._default_http_client
        self._sleep_override = sleep
        self._limiter = limiter
        self._rng = rng
        self.stop: Optional[asyncio.Event] = None
        self._cik: Dict[str, str] = {}
        self._cik_loaded_at: Optional[datetime] = None

    def _default_http_client(self):
        import httpx
        return httpx.AsyncClient(timeout=self.cfg.request_timeout_s)

    def _headers(self) -> Dict[str, str]:
        return {"User-Agent": self._ua, "Accept-Encoding": "gzip, deflate"}

    def _event(self, event: str, **detail: Any) -> None:
        self.store.record_event(iso_utc(self.clock()), SOURCE, event, detail)

    async def _sleep(self, seconds: float) -> None:
        await (self._sleep_override or make_stop_aware_sleep(self.stop))(seconds)

    async def _get(self, client: Any, url: str, params: Optional[Dict[str, Any]] = None) -> Any:
        await self._limiter.wait()
        return await client.get(url, params=params, headers=self._headers())

    async def _refresh_tickers(self, client: Any) -> None:
        now = self.clock()
        if self._cik_loaded_at and (now - self._cik_loaded_at).total_seconds() < self.cfg.tickers_refresh_hours * 3600:
            return
        try:
            resp = await self._get(client, self.cfg.tickers_url)
            if resp.status_code == 200:
                self._cik = parse_company_tickers(resp.json())
                self._cik_loaded_at = now
                self._event("tickers_loaded", n=len(self._cik))
            else:
                self._event("tickers_failed", status=resp.status_code)
        except Exception as exc:
            self._event("tickers_failed", error=f"{type(exc).__name__}: {str(exc)[:200]}")

    async def poll_once(self, client: Any) -> Dict[str, int]:
        """One poll: pages newest-first until a page contains only known items.
        Returns counts; raises ``RuntimeError("rate limited"|"http NNN")`` on refusal."""
        await self._refresh_tickers(client)
        stats = {"fetched": 0, "new": 0, "pages": 0}
        for page in range(self.cfg.max_pages):
            resp = await self._get(client, self.cfg.feed_url, {
                "action": "getcurrent", "type": self.cfg.form_type, "company": "", "dateb": "", "owner": "include",
                "start": page * self.cfg.page_size, "count": self.cfg.page_size, "output": "atom"})
            if resp.status_code in (403, 429):
                raise RuntimeError("rate limited" if resp.status_code == 429 else "http 403")
            if resp.status_code != 200:
                raise RuntimeError(f"http {resp.status_code}")
            rx = iso_utc(self.clock())
            records = parse_edgar_feed(resp.text, receive_ts=rx, cik_to_ticker=self._cik)
            counts = self.store.insert_many(records)
            stats["fetched"] += len(records)
            stats["new"] += counts.inserted
            stats["pages"] += 1
            if not records or counts.inserted == 0:
                break  # nothing new on this page: older pages are known already
        return stats

    async def run(self, stop: asyncio.Event) -> None:
        self.stop = stop
        if self._limiter is None:
            self._limiter = MinIntervalLimiter(self.cfg.min_request_interval_s)
        self._event("start", feed=self.cfg.feed_url, form=self.cfg.form_type)
        failures = 0
        try:
            async with self._http_factory() as client:
                while not stop.is_set():
                    try:
                        stats = await self.poll_once(client)
                        failures = 0
                        self._event("poll_ok", covered_until=iso_utc(self.clock()), **stats)
                        wait = self.cfg.poll_interval_s
                    except asyncio.CancelledError:
                        raise
                    except FeedParseError as exc:
                        failures += 1
                        self._event("poll_failed", error=str(exc)[:300])
                        wait = backoff_delay(failures, self.cfg.poll_interval_s, self.cfg.backoff_max_s, self._rng)
                    except Exception as exc:
                        failures += 1
                        self._event("poll_failed", error=f"{type(exc).__name__}: {str(exc)[:300]}", failures=failures)
                        log.warning("EDGAR poll failed (%s); backing off", str(exc)[:100])
                        wait = backoff_delay(failures, self.cfg.poll_interval_s, self.cfg.backoff_max_s, self._rng)
                    await self._sleep(wait)
        finally:
            self._event("stop")
