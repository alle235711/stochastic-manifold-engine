"""Universe of the study (design B.3): S&P 500 u Nasdaq-100 u S&P 400 u S&P 600, monthly.

POINT-IN-TIME STATUS. No free point-in-time membership source is reachable from the
development environment (and none is known to be free and complete), so the default source
is ``CurrentListsSource``: today's constituents applied to EVERY month. Every snapshot and
every output derived from it carries ``survivorship_bias = true``. What that means:
  * names that left an index during the window (merger, delisting, demotion) are missing;
  * names that JOINED an index after the month are included (look-ahead on membership: they
    were typically added because they had grown);
  * the size bucket is today's, not the one of the month.
The hook for a real point-in-time source is the ``MembershipSource`` protocol: implement
``members(asof) -> List[Member]`` and ``pit = True``. ``PitIntervalsSource`` reads a CSV
``index,ticker,company,from_date,to_date`` (the shape a historical-constituents export has);
nothing in the rest of the study changes when it replaces the current lists.

Buckets (index membership as an ordinal label, not a capitalisation threshold):
    large = S&P 500 or Nasdaq-100;  mid = S&P 400;  small = S&P 600   (priority large > mid > small)

Tickers are stored in the Alpaca/news form (``BRK.B``) with the Yahoo form (``BRK-B``) next to it.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple

import pandas as pd

from ..config import UniverseFilterConfig
from .costs import abdi_ranaldo_half_spread, median_half_spread

INDEXES = ("sp500", "ndx", "sp400", "sp600")
WIKIPEDIA_URLS = {
    "sp500": "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
    "ndx": "https://en.wikipedia.org/wiki/Nasdaq-100",
    "sp400": "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
    "sp600": "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies",
}
EXPECTED_MIN = {"sp500": 450, "ndx": 90, "sp400": 350, "sp600": 500}   # sanity floor of a parsed list
BUCKET_OF = {"sp500": "large", "ndx": "large", "sp400": "mid", "sp600": "small"}
BUCKET_RANK = {"large": 0, "mid": 1, "small": 2}


class UniverseError(RuntimeError):
    pass


def canonical_symbol(raw: str) -> str:
    """News/Alpaca form: upper case, class separator ``.`` (``BRK-B`` -> ``BRK.B``)."""
    s = re.sub(r"\[[^\]]*\]", "", raw or "").strip().upper().replace(" ", "")
    return s.replace("-", ".").replace("/", ".")


def yahoo_symbol(canonical: str) -> str:
    return canonical.replace(".", "-")


@dataclass(frozen=True)
class Member:
    ticker: str
    company: str
    indexes: Tuple[str, ...]
    bucket: str

    @property
    def yahoo(self) -> str:
        return yahoo_symbol(self.ticker)


# ----------------------------------------------------------------------------- html tables
class _TableParser(HTMLParser):
    """Minimal ``<table>`` -> rows of cell texts (no rowspan/colspan handling: the constituent
    tables are plain). Stdlib only, so the study needs no lxml/html5lib."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: List[List[List[str]]] = []
        self._stack: List[List[List[str]]] = []
        self._row: Optional[List[str]] = None
        self._cell: Optional[List[str]] = None
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "table":
            self._stack.append([])
        elif tag == "tr" and self._stack:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag in ("sup", "style", "script") and self._cell is not None:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("sup", "style", "script") and self._skip:
            self._skip -= 1
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None and self._stack:
            if self._row:
                self._stack[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._stack:
            self.tables.append(self._stack.pop())

    def handle_data(self, data: str) -> None:
        if self._cell is not None and not self._skip:
            self._cell.append(data)


def extract_tables(html: str) -> List[List[List[str]]]:
    p = _TableParser()
    p.feed(html)
    return p.tables


_TICKER_HEADS = ("symbol", "ticker", "ticker symbol")
_NAME_HEADS = ("security", "company", "name")


def parse_constituents(html: str) -> List[Tuple[str, str]]:
    """First table with a ticker column -> ``[(canonical_ticker, company)]`` (order kept, deduped)."""
    for rows in extract_tables(html):
        if not rows:
            continue
        head = [h.lower().strip() for h in rows[0]]
        ti = next((i for i, h in enumerate(head) if h in _TICKER_HEADS), None)
        if ti is None:
            continue
        ni = next((i for i, h in enumerate(head) if h in _NAME_HEADS), None)
        out, seen = [], set()
        for r in rows[1:]:
            if ti >= len(r):
                continue
            t = canonical_symbol(r[ti])
            if not t or not re.fullmatch(r"[A-Z0-9.]{1,8}", t) or t in seen:
                continue
            seen.add(t)
            out.append((t, r[ni].strip() if ni is not None and ni < len(r) else ""))
        if out:
            return out
    raise UniverseError("no table with a Symbol/Ticker column found in the page")


# ----------------------------------------------------------------------------- sources
class MembershipSource(Protocol):
    name: str
    pit: bool

    def members(self, asof: date) -> List[Member]: ...


def _assemble(lists: Dict[str, Sequence[Tuple[str, str]]]) -> List[Member]:
    """index -> [(ticker, company)] -> deduped members with the bucket of highest priority."""
    by: Dict[str, Dict[str, Any]] = {}
    for idx in INDEXES:
        for t, name in lists.get(idx, []):
            d = by.setdefault(t, {"company": name, "indexes": []})
            if not d["company"] and name:
                d["company"] = name
            d["indexes"].append(idx)
    out = []
    for t, d in sorted(by.items()):
        bucket = min((BUCKET_OF[i] for i in d["indexes"]), key=BUCKET_RANK.__getitem__)
        out.append(Member(ticker=t, company=d["company"], indexes=tuple(d["indexes"]), bucket=bucket))
    return out


class CurrentListsSource:
    """Today's lists for any date (``pit = False``): survivorship bias, flagged everywhere."""
    pit = False

    def __init__(self, lists: Dict[str, Sequence[Tuple[str, str]]], name: str):
        self._members = _assemble(lists)
        self.name = name

    def members(self, asof: date) -> List[Member]:
        return list(self._members)


def fetch_current_lists(http_get: Callable[[str], str], *, allow_small: bool = False
                        ) -> Dict[str, List[Tuple[str, str]]]:
    """Download and parse the four pages. ``http_get(url) -> html`` is injected."""
    lists = {}
    for idx, url in WIKIPEDIA_URLS.items():
        rows = parse_constituents(http_get(url))
        if len(rows) < EXPECTED_MIN[idx] and not allow_small:
            raise UniverseError(f"{idx}: parsed only {len(rows)} tickers (expected >= {EXPECTED_MIN[idx]}); "
                                f"the page layout probably changed. Use --lists-dir with CSV files instead.")
        lists[idx] = rows
    return lists


def read_lists_dir(directory: Path) -> Dict[str, List[Tuple[str, str]]]:
    """``<dir>/{sp500,ndx,sp400,sp600}.csv`` with a ``ticker`` column and an optional ``company``."""
    lists = {}
    for idx in INDEXES:
        p = Path(directory) / f"{idx}.csv"
        if not p.exists():
            raise UniverseError(f"missing {p}")
        with open(p, newline="", encoding="utf-8") as fh:
            rd = csv.DictReader(fh)
            cols = {c.lower(): c for c in (rd.fieldnames or [])}
            if "ticker" not in cols:
                raise UniverseError(f"{p}: no 'ticker' column")
            rows, seen = [], set()
            for r in rd:
                t = canonical_symbol(r[cols["ticker"]])
                if t and t not in seen:
                    seen.add(t)
                    rows.append((t, (r.get(cols.get("company", ""), "") or "").strip()))
            lists[idx] = rows
    return lists


class PitIntervalsSource:
    """Point-in-time source from a CSV ``index,ticker,company,from_date,to_date`` (to_date empty =
    still a member). ``pit = True``. This is the documented hook for a real historical source."""
    pit = True

    def __init__(self, path: Path, name: Optional[str] = None):
        self.name = name or f"pit_csv:{Path(path).name}"
        self._rows: List[Tuple[str, str, str, date, Optional[date]]] = []
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                idx = r["index"].strip().lower()
                if idx not in INDEXES:
                    raise UniverseError(f"unknown index {idx!r} in {path}")
                to = r.get("to_date", "").strip()
                self._rows.append((idx, canonical_symbol(r["ticker"]), r.get("company", "").strip(),
                                   date.fromisoformat(r["from_date"].strip()),
                                   date.fromisoformat(to) if to else None))

    def members(self, asof: date) -> List[Member]:
        lists: Dict[str, List[Tuple[str, str]]] = {i: [] for i in INDEXES}
        for idx, t, name, a, b in self._rows:
            if a <= asof and (b is None or asof < b):
                lists[idx].append((t, name))
        return _assemble(lists)


# ----------------------------------------------------------------------------- snapshots
def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def build_snapshot(source: MembershipSource, month: str, asof: date) -> Dict[str, Any]:
    """Snapshot dict with its own sha256 (over everything but ``sha256``)."""
    mem = source.members(asof)
    snap: Dict[str, Any] = {
        "month": month, "asof": asof.isoformat(), "source": source.name, "pit": bool(source.pit),
        "survivorship_bias": not source.pit,
        "survivorship_note": None if source.pit else (
            "survivorship bias: current constituents applied to a past month: exits during the window "
            "are missing, later joiners are included, buckets are today's "
            "(module docstring of reader.history.universe)"),
        "members": [{"ticker": m.ticker, "yahoo": m.yahoo, "company": m.company,
                     "indexes": list(m.indexes), "bucket": m.bucket} for m in mem],
        "counts": {b: sum(1 for m in mem if m.bucket == b) for b in ("large", "mid", "small")},
        "n": len(mem)}
    snap["sha256"] = hashlib.sha256(_canon(snap).encode()).hexdigest()
    return snap


def verify_snapshot(snap: Dict[str, Any]) -> bool:
    body = {k: v for k, v in snap.items() if k != "sha256"}
    return hashlib.sha256(_canon(body).encode()).hexdigest() == snap.get("sha256")


def snapshot_path(directory: Path, month: str, filtered: bool = False) -> Path:
    return Path(directory) / f"{month}{'.filtered' if filtered else ''}.json"


def save_snapshot(directory: Path, snap: Dict[str, Any], *, filtered: bool = False, force: bool = False) -> Path:
    p = snapshot_path(directory, snap["month"], filtered)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists() and not force:
        old = json.loads(p.read_text(encoding="utf-8"))
        if old.get("sha256") == snap["sha256"]:
            return p
        raise UniverseError(f"{p} exists with a different content (sha256 differs): snapshots are immutable; "
                            f"use --force only if you accept replacing it")
    p.write_text(json.dumps(snap, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return p


def load_snapshot(directory: Path, month: str, filtered: bool = False) -> Dict[str, Any]:
    p = snapshot_path(directory, month, filtered)
    if not p.exists():
        raise UniverseError(f"no {'filtered ' if filtered else ''}snapshot for {month} at {p}")
    snap = json.loads(p.read_text(encoding="utf-8"))
    if not verify_snapshot(snap):
        raise UniverseError(f"{p}: sha256 does not match the content (file edited?)")
    return snap


def month_of(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


# ----------------------------------------------------------------------------- filters (B.3)
def filter_metrics(panel, symbols: Sequence[str], d: pd.Timestamp) -> Dict[str, Dict[str, Any]]:
    """Per symbol, from sessions STRICTLY BEFORE ``d`` only:
    prev raw close, 20-session median dollar volume, median AR half-spread (bps), history length."""
    hist = panel.close.index < d
    out: Dict[str, Dict[str, Any]] = {}
    for s in symbols:
        if s not in panel.close.columns:
            out[s] = {"history": 0, "prev_close": None, "dv20": None, "half_spread_bps": None}
            continue
        c = panel.close[s][hist].dropna()
        n = int(len(c))
        if n == 0:
            out[s] = {"history": 0, "prev_close": None, "dv20": None, "half_spread_bps": None}
            continue
        idx = c.index
        rawc = panel.raw_close[s].reindex(idx)
        vol = panel.volume[s].reindex(idx)
        dv = (panel.close[s].reindex(idx) * vol).tail(20)
        hs = abdi_ranaldo_half_spread(panel.high[s].reindex(idx), panel.low[s].reindex(idx), c)
        med = median_half_spread(hs)
        out[s] = {"history": n, "prev_close": float(rawc.iloc[-1]) if pd.notna(rawc.iloc[-1]) else None,
                  "dv20": float(dv.median()) if len(dv) >= 20 and dv.notna().all() else None,
                  "half_spread_bps": None if med is None else float(med * 1e4)}
    return out


def apply_filters(snap: Dict[str, Any], panel, first_session: pd.Timestamp,
                  cfg: UniverseFilterConfig) -> Dict[str, Any]:
    """Filtered snapshot for the month starting at ``first_session`` (filters on earlier sessions)."""
    syms = [m["ticker"] for m in snap["members"]]
    met = filter_metrics(panel, syms, first_session)
    kept, reasons = [], {"no_prices": 0, "history": 0, "price": 0, "dollar_volume": 0, "spread": 0}
    for m in snap["members"]:
        x = met[m["ticker"]]
        why = None
        if x["history"] == 0:
            why = "no_prices"
        elif x["history"] < cfg.min_history_sessions:
            why = "history"
        elif x["prev_close"] is None or x["prev_close"] < cfg.prev_close_usd_min:
            why = "price"
        elif x["dv20"] is None or x["dv20"] < cfg.median_dollar_volume_20d_usd_min:
            why = "dollar_volume"
        elif x["half_spread_bps"] is None or x["half_spread_bps"] > cfg.median_half_spread_ar_20d_bps_max:
            why = "spread"
        if why:
            reasons[why] += 1
        else:
            kept.append({**m, **{k: x[k] for k in ("prev_close", "dv20", "half_spread_bps")}})
    out = {k: v for k, v in snap.items() if k not in ("members", "counts", "n", "sha256")}
    out.update({"filtered_from_snapshot_sha256": snap["sha256"], "first_session": first_session.strftime("%Y-%m-%d"),
                "filter_config": cfg.model_dump(), "members": kept, "n": len(kept),
                "n_before_filters": len(snap["members"]), "excluded_by_reason": reasons,
                "counts": {b: sum(1 for m in kept if m["bucket"] == b) for b in ("large", "mid", "small")}})
    out["sha256"] = hashlib.sha256(_canon(out).encode()).hexdigest()
    return out
