"""
etf_scanner/universe.py — the ETF catalogue, its hard filters and the ISIN de-duplication.
================================================================================
Catalogue: `etf_scanner/data/etf_catalogue.csv`, one row per LISTING.
Required columns
    ticker                Yahoo symbol with the venue suffix (none for US)
    isin                  12 characters, ISO 6166 check digit verified here
    venue                 a key of venues.VENUES, consistent with the suffix
    currency              listing currency: EUR, USD, GBP, CHF or GBX (= GBP pence)
    ucits                 true/false
    distribution          ACC or DIST
    asset_class           equity, bond, commodity, ...
    sector                broad, technology, semiconductors, healthcare, ...
    leveraged_or_inverse  true/false
Optional columns: role (tradable | benchmark), primary_listing (true/false),
index_key (the index tracked: two funds with the same key are the same
exposure), name.

Provenance of the shipped rows (2026-12-02): every ISIN was checked against
the OpenFIGI public mapping API (fund name of the ISIN) and every ticker
against Yahoo's chart metadata (instrumentType "ETF", currency, exchange and
long name of the fund), on request windows before 2026-08-01. US benchmarks
are kept only when their `index_key` differs from every UCITS row's
("non-overlapping"): SPY, QQQ, XLK, XLV, XLF, XLE and EEM were left out for
that reason.

Expansion of 2026-12-03 (same two checks; ISIN fund name on OpenFIGI, ticker
type / currency / exchange / long name / first monthly bar on Yahoo's chart
metadata; unlike 2026-12-02 these requests used Yahoo's recent default
window: only the metadata fields and the first timestamp were read, no price
was printed or stored): defense (DFEN.DE + DFNS.MI, EUDF.DE, ASWC.DE; ITA), small caps
(IUSN.DE, SXRG.DE, SXRJ.DE; IJR), emerging markets (XMME.DE + XMME.MI,
QDV5.DE, ICGA.DE; VWO, FXI), technology (USPY.DE, 2B76.DE; IGV), health care
(2B70.DE, 2B78.DE; XBI), energy (IQQH.DE, IS0D.DE; XOP), financials (EXX1.DE,
XUFN.DE; KRE), industrials (2B7C.DE), XETRA siblings of two semiconductor
funds (VVSM.DE, SEC0.DE), and two rows that the hard filter must drop
(XSPS.L inverse, TQQQ 3x). ITA and IGV trade on Cboe BZX: they carry venue
NYSE, which has the same XNYS session calendar. ZPRR.DE (Russell 2000) was
left out because IWM already holds that `index_key`; SXRG.DE (MSCI USA Small
Cap ESG Enhanced CTB, a different index) is the UCITS US small-cap row.
Short histories are kept as they are: EUDF.DE starts in 2025-02, DFEN.DE in
2023-02, ASWC.DE in 2023-06.

Pipeline (`build_universe`)
  1. hard filter: leveraged_or_inverse rows are dropped;
  2. quote type: `services.ticker_lookup.validate_ticker` must answer type
     "ETF" (quoteType == "ETF"); when it cannot answer (Yahoo's quoteSummary
     rate-limits anonymous clients), the chart metadata `instrumentType` is
     the fallback. The Yahoo currency must match the catalogue (GBX == "GBp").
     Answers are cached in a local JSON file (TTL 30 days). A row that
     neither source confirms is dropped (fail closed);
  3. ISIN de-duplication: one listing per fund, so the same fund never
     signals twice from two venues. Among the listings of an ISIN: the EUR
     ones if any; the most liquid by median EUR turnover (close x volume) when
     a liquidity map is given; then `primary_listing`; then the venue order
     XETRA, MIL, EPA, EAM, LSE, NYSE, NASDAQ; then the ticker.
The live scanner reads `universe_1000.csv` (build_universe.py: ~1,000-1,200 listings from
financedatabase, verified on Yahoo) through `load_active_catalogue`; the closed studies keep reading the
hand catalogue. Derived rows may carry distribution "UNK" (the name does not say ACC / DIST).
`dedupe_exposure` (optional, used by the study, not by the scanner) keeps
one fund per `index_key`: UCITS first, then the longest history, then ACC.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from . import venues as V

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_CATALOGUE = PACKAGE_DIR / "data" / "etf_catalogue.csv"
UNIVERSE_1000 = PACKAGE_DIR / "data" / "universe_1000.csv"          # built by build_universe.py (live scanner)
UNIVERSE_ENV = "ETF_SCANNER_UNIVERSE"
BACKEND_DIR = PACKAGE_DIR.parent
DEFAULT_CACHE = BACKEND_DIR / "data" / "etf_scanner" / "quote_type_cache.json"
CACHE_ENV = "ETF_SCANNER_QUOTE_CACHE"
CACHE_TTL_DAYS = 30

REQUIRED = ("ticker", "isin", "venue", "currency", "ucits", "distribution", "asset_class", "sector",
            "leveraged_or_inverse")
BOOL_COLS = ("ucits", "leveraged_or_inverse", "primary_listing")
DISTRIBUTIONS = ("ACC", "DIST", "UNK")                # UNK: the fund name does not say (derived rows)
ROLES = ("tradable", "benchmark")
VENUE_PRIORITY = ("XETRA", "MIL", "EPA", "EAM", "LSE", "NYSE", "NASDAQ")


class CatalogueError(ValueError):
    pass


# ── ISIN ──────────────────────────────────────────────────────────────────
def isin_check_digit(body: str) -> str:
    """ISO 6166 check digit of the first 11 characters (letters -> 10..35, Luhn)."""
    digits = "".join(str(int(c, 36)) for c in body.upper())
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def isin_is_valid(isin: str) -> bool:
    s = (isin or "").strip().upper()
    if len(s) != 12 or not s[:2].isalpha() or not s[2:11].isalnum() or not s[11].isdigit():
        return False
    return isin_check_digit(s[:11]) == s[11]


# ── loading ───────────────────────────────────────────────────────────────
def _as_bool(x) -> bool:
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    s = str(x).strip().lower()
    if s in ("true", "1", "yes", "y"):
        return True
    if s in ("false", "0", "no", "n", ""):
        return False
    raise CatalogueError(f"not a boolean: {x!r}")


def validate_catalogue(df: pd.DataFrame) -> pd.DataFrame:
    """Typed, validated copy; raises CatalogueError listing every bad row."""
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise CatalogueError(f"missing columns: {missing}")
    out = df.copy()
    out["ticker"] = out["ticker"].astype(str).str.strip().str.upper()
    out["isin"] = out["isin"].astype(str).str.strip().str.upper()
    out["venue"] = out["venue"].astype(str).str.strip().str.upper()
    out["currency"] = out["currency"].astype(str).str.strip().str.upper()
    out["distribution"] = out["distribution"].astype(str).str.strip().str.upper()
    if "role" not in out.columns:
        out["role"] = "tradable"
    if "primary_listing" not in out.columns:
        out["primary_listing"] = False
    if "index_key" not in out.columns:
        out["index_key"] = out["isin"]
    errors: List[str] = []
    for col in BOOL_COLS:
        try:
            out[col] = [_as_bool(x) for x in out[col]]
        except CatalogueError as exc:
            errors.append(f"{col}: {exc}")
    for i, r in out.iterrows():
        tag = f"row {i} ({r['ticker']})"
        if not isin_is_valid(r["isin"]):
            errors.append(f"{tag}: invalid ISIN {r['isin']}")
        if r["venue"] not in V.VENUES:
            errors.append(f"{tag}: unknown venue {r['venue']}")
        else:
            try:
                V.venue_for(r["ticker"], r["venue"])
            except V.VenueError as exc:
                errors.append(f"{tag}: {exc}")
        if r["currency"] not in V.CURRENCIES:
            errors.append(f"{tag}: currency {r['currency']} not in {V.CURRENCIES}")
        if r["distribution"] not in DISTRIBUTIONS:
            errors.append(f"{tag}: distribution {r['distribution']} not in {DISTRIBUTIONS}")
        if str(r["role"]) not in ROLES:
            errors.append(f"{tag}: role {r['role']} not in {ROLES}")
    dup = out["ticker"][out["ticker"].duplicated()].tolist()
    if dup:
        errors.append(f"duplicated tickers: {dup}")
    if errors:
        raise CatalogueError("; ".join(errors))
    return out.reset_index(drop=True)


def load_catalogue(path: Optional[os.PathLike] = None) -> pd.DataFrame:
    return validate_catalogue(pd.read_csv(path or DEFAULT_CATALOGUE, dtype=str, keep_default_na=False))


def active_catalogue_path(path: Optional[os.PathLike] = None) -> Path:
    """The catalogue the LIVE scanner reads: an explicit path, else env ETF_SCANNER_UNIVERSE, else the built
    `universe_1000.csv` when it exists, else the hand catalogue (the studies always read DEFAULT_CATALOGUE)."""
    if path:
        return Path(path)
    if os.environ.get(UNIVERSE_ENV):
        return Path(os.environ[UNIVERSE_ENV])
    return UNIVERSE_1000 if UNIVERSE_1000.exists() else DEFAULT_CATALOGUE


def load_active_catalogue(path: Optional[os.PathLike] = None) -> pd.DataFrame:
    return load_catalogue(active_catalogue_path(path))


# ── filters ───────────────────────────────────────────────────────────────
@dataclass
class Dropped:
    ticker: str
    isin: str
    reason: str


def apply_hard_filter(df: pd.DataFrame) -> Tuple[pd.DataFrame, List[Dropped]]:
    bad = df["leveraged_or_inverse"].astype(bool)
    dropped = [Dropped(r.ticker, r.isin, "leveraged_or_inverse") for r in df.loc[bad].itertuples()]
    return df.loc[~bad].reset_index(drop=True), dropped


def _venue_rank(code: str) -> int:
    return VENUE_PRIORITY.index(code) if code in VENUE_PRIORITY else len(VENUE_PRIORITY)


def dedupe_isin(df: pd.DataFrame, liquidity: Optional[Mapping[str, float]] = None,
                base_currency: str = "EUR") -> Tuple[pd.DataFrame, List[Dropped]]:
    """One listing per ISIN (see the module docstring for the order of the rules).
    `liquidity`: ticker -> median turnover in the listing currency (comparable within EUR)."""
    liq = {k.upper(): float(v) for k, v in (liquidity or {}).items() if v is not None and np.isfinite(v)}
    keep_idx: List[int] = []
    dropped: List[Dropped] = []
    for isin, g in df.groupby("isin", sort=False):
        cands = g[g["currency"] == base_currency]
        pool = cands if len(cands) else g

        def key(i):
            r = pool.loc[i]
            lq = liq.get(r["ticker"])
            return (0 if lq is not None else 1, -(lq or 0.0), 0 if r["primary_listing"] else 1,
                    _venue_rank(r["venue"]), r["ticker"])
        best = min(pool.index, key=key)
        keep_idx.append(best)
        winner = df.loc[best, "ticker"]
        why = ("liquidity" if liq.get(winner) is not None else "primary_listing/venue order")
        for i in g.index:
            if i != best:
                dropped.append(Dropped(df.loc[i, "ticker"], isin,
                                       f"duplicate ISIN: kept {winner} ({base_currency if len(cands) else 'any'} "
                                       f"listing, by {why})"))
    return df.loc[sorted(keep_idx)].reset_index(drop=True), dropped


def dedupe_exposure(df: pd.DataFrame, first_dates: Optional[Mapping[str, object]] = None
                    ) -> Tuple[pd.DataFrame, List[Dropped]]:
    """One fund per index_key: UCITS first, then the earliest first date, then ACC, then the ticker."""
    fd = {k.upper(): pd.Timestamp(v) for k, v in (first_dates or {}).items() if v is not None}
    keep_idx: List[int] = []
    dropped: List[Dropped] = []
    for k, g in df.groupby("index_key", sort=False):
        def key(i):
            r = g.loc[i]
            return (0 if r["ucits"] else 1, fd.get(r["ticker"], pd.Timestamp.max),
                    0 if r["distribution"] == "ACC" else 1, r["ticker"])
        best = min(g.index, key=key)
        keep_idx.append(best)
        for i in g.index:
            if i != best:
                dropped.append(Dropped(df.loc[i, "ticker"], df.loc[i, "isin"],
                                       f"same exposure ({k}) as {df.loc[best, 'ticker']}"))
    return df.loc[sorted(keep_idx)].reset_index(drop=True), dropped


# ── quote type validation (ticker_lookup + chart metadata), cached ────────
def resolve_cache_path(path: Optional[os.PathLike] = None) -> Path:
    return Path(path or os.environ.get(CACHE_ENV) or DEFAULT_CACHE)


def _load_cache(path: Path) -> Dict[str, Dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache(path: Path, cache: Mapping[str, Dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def lookup_ticker_lookup(ticker: str) -> Optional[Dict]:
    """services.ticker_lookup.validate_ticker -> {"type", "currency", "exchange", "name"} or None."""
    from services.ticker_lookup import validate_ticker
    r = validate_ticker(ticker)
    if not r.get("valid"):
        return None
    return {"type": str(r.get("type") or "").upper(), "currency": r.get("currency"),
            "exchange": r.get("exchange"), "name": r.get("name")}


def lookup_chart_meta(ticker: str) -> Optional[Dict]:
    """Yahoo chart metadata (instrumentType) of a fixed past window (2020-01-02..2020-01-09):
    the endpoint answers when quoteSummary is rate-limited; no price of the window is kept."""
    import yfinance as yf
    try:
        t = yf.Ticker(V.yahoo_ticker(ticker))
        t.history(start="2020-01-02", end="2020-01-09", auto_adjust=False)
        m = t.history_metadata or {}
    except Exception:
        return None
    if not m.get("instrumentType"):
        return None
    return {"type": str(m.get("instrumentType")).upper(), "currency": m.get("currency"),
            "exchange": m.get("exchangeName"), "name": m.get("longName")}


Lookup = Callable[[str], Optional[Dict]]


def validate_quote_types(df: pd.DataFrame, cache_path: Optional[os.PathLike] = None,
                         lookups: Optional[List[Tuple[str, Lookup]]] = None, ttl_days: int = CACHE_TTL_DAYS,
                         now: Optional[datetime] = None, on_unverified: str = "drop"
                         ) -> Tuple[pd.DataFrame, List[Dropped], Dict[str, Dict]]:
    """Keep rows whose quote type is ETF and whose Yahoo currency matches the catalogue."""
    if on_unverified not in ("drop", "keep"):
        raise ValueError("on_unverified: drop | keep")
    lookups = lookups if lookups is not None else [("ticker_lookup", lookup_ticker_lookup),
                                                   ("chart_meta", lookup_chart_meta)]
    path = resolve_cache_path(cache_path)
    cache = _load_cache(path)
    now = now or datetime.now(timezone.utc)
    fresh_after = now - timedelta(days=ttl_days)
    keep: List[int] = []
    dropped: List[Dropped] = []
    checked: Dict[str, Dict] = {}
    dirty = False
    for i, r in df.iterrows():
        t = r["ticker"]
        hit = cache.get(t)
        if hit and datetime.fromisoformat(hit["checked_utc"]) >= fresh_after:
            info = hit
        else:
            info = None
            for src, fn in lookups:
                try:
                    res = fn(t)
                except Exception:
                    res = None
                if res:
                    info = {**res, "source": src, "checked_utc": now.isoformat(timespec="seconds")}
                    break
            if info is not None:
                cache[t] = info
                dirty = True
        checked[t] = info or {"type": None, "source": None}
        if info is None:
            if on_unverified == "keep":
                keep.append(i)
            else:
                dropped.append(Dropped(t, r["isin"], "quote type unverified (no source answered)"))
            continue
        if info.get("type") != "ETF":
            dropped.append(Dropped(t, r["isin"], f"quoteType {info.get('type')} != ETF"))
            continue
        if not V.yahoo_currency_matches(r["currency"], info.get("currency")):
            dropped.append(Dropped(t, r["isin"], f"currency: catalogue {r['currency']} vs Yahoo "
                                                 f"{info.get('currency')}"))
            continue
        keep.append(i)
    if dirty:
        _save_cache(path, cache)
    return df.loc[keep].reset_index(drop=True), dropped, checked


# ── pipeline ──────────────────────────────────────────────────────────────
@dataclass
class Universe:
    listings: pd.DataFrame                    # one row per kept listing (one per ISIN)
    dropped: List[Dropped] = field(default_factory=list)
    quote_checks: Dict[str, Dict] = field(default_factory=dict)

    def tickers(self, role: Optional[str] = None) -> List[str]:
        df = self.listings if role is None else self.listings[self.listings["role"] == role]
        return df["ticker"].tolist()

    def audit(self) -> List[Dict[str, str]]:
        return [{"ticker": d.ticker, "isin": d.isin, "reason": d.reason} for d in self.dropped]


def build_universe(catalogue: Optional[pd.DataFrame] = None, *, validate_quotes: bool = True,
                   liquidity: Optional[Mapping[str, float]] = None, cache_path: Optional[os.PathLike] = None,
                   lookups: Optional[List[Tuple[str, Lookup]]] = None, on_unverified: str = "drop") -> Universe:
    df = load_catalogue() if catalogue is None else validate_catalogue(catalogue)
    df, dropped = apply_hard_filter(df)
    checks: Dict[str, Dict] = {}
    if validate_quotes:
        df, d2, checks = validate_quote_types(df, cache_path=cache_path, lookups=lookups,
                                              on_unverified=on_unverified)
        dropped += d2
    df, d3 = dedupe_isin(df, liquidity=liquidity)
    dropped += d3
    return Universe(df, dropped, checks)
