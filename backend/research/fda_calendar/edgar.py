"""
research/fda_calendar/edgar.py — rate-limited public EDGAR client (I/O). GET only, no key.

Endpoints: EDGAR full-text search (efts.sec.gov), filing documents and SGML headers (www.sec.gov/Archives),
submissions JSON and XBRL frames (data.sec.gov). The SEC asks automated clients to declare themselves in the
User-Agent and to stay under 10 requests per second; this client sends `FDA_CAL_EDGAR_USER_AGENT` (a generic default
without personal data when unset) and spaces requests by `MIN_INTERVAL_S`.

Every response is cached on disk (raw bytes, gzip) under data_root()/http, keyed by URL, so a rerun reads the cache.
Nothing here parses dates: the cut-off is applied by the parsers (`cutoff.keep`).
"""

from __future__ import annotations

import gzip
import hashlib
import os
import threading
import time
from pathlib import Path
from typing import Dict, Optional
from urllib.parse import urlencode

import httpx

from . import paths

DEFAULT_UA = "QuantDesk-research fda-calendar/0.1 research-bot@quantdesk-research.invalid"
MIN_INTERVAL_S = float(os.environ.get("FDA_CAL_MIN_INTERVAL_S") or 0.125)  # 8 req/s per process, SEC cap 10/s
RETRY_STATUS = {429, 500, 502, 503, 504}


class EdgarError(RuntimeError):
    pass


def user_agent() -> str:
    return os.environ.get("FDA_CAL_EDGAR_USER_AGENT") or DEFAULT_UA


class Client:
    def __init__(self, cache_dir: Optional[Path] = None, min_interval_s: float = MIN_INTERVAL_S, offline: bool = False):
        self.cache_dir = Path(cache_dir) if cache_dir else paths.data_root() / "http"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval_s = min_interval_s
        self.offline = offline
        self._lock = threading.Lock()
        self._last = 0.0
        self._http: Optional[httpx.Client] = None
        self.stats: Dict[str, int] = {"net": 0, "cache": 0, "errors": 0}

    # ------------------------------------------------------------------ plumbing
    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(
                headers={"User-Agent": user_agent(), "Accept-Encoding": "gzip, deflate"},
                timeout=httpx.Timeout(60.0, connect=20.0),
                follow_redirects=True,
            )
        return self._http

    def _path(self, url: str) -> Path:
        h = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return self.cache_dir / h[:2] / f"{h}.gz"

    def _throttle(self) -> None:
        with self._lock:
            wait = self._last + self.min_interval_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()

    def get(self, url: str, params: Optional[Dict[str, str]] = None, *, cache: bool = True) -> bytes:
        full = url + ("?" + urlencode(params) if params else "")
        p = self._path(full)
        if cache and p.exists():
            self.stats["cache"] += 1
            return gzip.decompress(p.read_bytes())
        if self.offline:
            raise EdgarError(f"offline and not cached: {full}")
        delay = 2.0
        for attempt in range(6):
            self._throttle()
            try:
                r = self._client().get(full)
            except httpx.HTTPError as exc:
                if attempt == 5:
                    self.stats["errors"] += 1
                    raise EdgarError(f"{full}: {exc}") from exc
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code == 200:
                self.stats["net"] += 1
                if cache:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    tmp = p.with_suffix(".tmp")
                    tmp.write_bytes(gzip.compress(r.content, 6))
                    tmp.replace(p)
                return r.content
            if r.status_code == 404:
                self.stats["errors"] += 1
                raise EdgarError(f"{full}: 404")
            if r.status_code in RETRY_STATUS or r.status_code == 403:
                # 403 from www.sec.gov is the rate / undeclared-UA page: back off and retry
                time.sleep(delay if r.status_code != 403 else max(delay, 10.0))
                delay *= 2
                continue
            self.stats["errors"] += 1
            raise EdgarError(f"{full}: HTTP {r.status_code}")
        self.stats["errors"] += 1
        raise EdgarError(f"{full}: gave up after retries")

    # ------------------------------------------------------------------ endpoints
    def efts(self, q: str, form: str, startdt: str, enddt: str, start: int = 0) -> bytes:
        return self.get(
            "https://efts.sec.gov/LATEST/search-index",
            {"q": q, "forms": form, "dateRange": "custom", "startdt": startdt, "enddt": enddt, "from": str(start)},
        )

    def efts_ciks(self, q: str, form: str, ciks: str, startdt: str, enddt: str, start: int = 0) -> bytes:
        return self.get(
            "https://efts.sec.gov/LATEST/search-index",
            {"q": q, "forms": form, "ciks": ciks, "dateRange": "custom", "startdt": startdt, "enddt": enddt,
             "from": str(start)},
        )

    def document(self, cik: str, adsh: str, filename: str) -> bytes:
        return self.get(f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{filename}")

    def header(self, cik: str, adsh: str) -> bytes:
        return self.get(
            f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{adsh}-index-headers.html"
        )

    def submissions(self, cik: str) -> bytes:
        return self.get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json")

    def submissions_file(self, name: str) -> bytes:
        return self.get(f"https://data.sec.gov/submissions/{name}")

    def frame(self, period: str) -> bytes:
        return self.get(f"https://data.sec.gov/api/xbrl/frames/dei/EntityPublicFloat/USD/{period}.json")

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            self._http = None
