"""
etf_scanner/build_universe.py — builds the ~1,000-1,200 ETF universe of the live scanner (read only; no orders).
================================================================================
CLI (from the repo root):   python -m backend.etf_scanner.runner build-universe [options]
                (from backend/): python -m etf_scanner.runner build-universe [options]
Output: `backend/etf_scanner/data/universe_1000.csv` (+ `universe_1000.meta.json`, `universe_1000.audit.csv`).

Pipeline (every drop is recorded with its reason in the audit file; nothing is dropped silently)
  1. SOURCE   `financedatabase` (ETF table, ~30k rows): listings on the venues the scanner reads
              .MI .DE .L .PA .AS (symbol suffix) and the US exchanges NYSE Arca / NYSE / Cboe BZX /
              NASDAQ (FD exchange codes PCX, NYQ, ASE, BTS, NGM, NMS, NCM). The hand catalogue
              (`etf_catalogue.csv`) is merged in as a curated seed: its sector / distribution / UCITS /
              GBX currency win over the derived values (its ISINs were checked on OpenFIGI).
  2. EXCLUDE  rows without a valid ISIN; leveraged (2x / 3x / Ultra / geared), inverse (Short / Inverse /
              Bear, but not "Short-Term" bonds), derivatives / "Trading" funds; ETN / ETC / ETP and single-
              contract crypto or commodity products (every commodity, currency, cash, alternative
              fund: the scanner covers equity, sector, thematic and long-term bond ETFs); money-market and
              ultra-short / short-maturity bond funds. FD has no bond duration: the maturity filter reads
              the NAME (documented heuristic).
  3. VERIFY   one Yahoo batch download of the last year of RAW daily bars per candidate (chunks of
              ~175, 429-aware: `batch_fetch.BackoffFetcher`; resumable per-ticker cache): no rows or a last
              bar older than MAX_STALE_DAYS = delisted / halted; fewer than 252 sessions; > 20 % flat
              O=H=L=C bars; zero / trivial volume: median 60-session turnover (close x volume, in EUR)
              under MIN_MEDIAN_TURNOVER_EUR.
  4. DEDUPE   one listing per ISIN (the same fund never signals twice from two venues). UCITS / European
              ISINs: EUR listings on .MI / .DE first, then any other EUR listing, then the rest; inside
              the tier the most liquid (median EUR turnover), then the venue order. A US ISIN (a US ETF) keeps its
              most liquid US listing. LSE winners get their quote unit (GBp vs GBP vs USD) from Yahoo's chart
              metadata (cached) and are dropped when it cannot be resolved (fail closed: a GBP / GBp
              confusion would put every price 100x off).
  5. TRIM     if more than `max_size` survive, the least liquid are dropped PROPORTIONALLY per region (EU /
              US), so neither region disappears; fewer than `min_size` survivors is reported, never padded.

The builder never fabricates a row: when Yahoo cannot be reached (or answers 429 for good) the affected
tickers are recorded as `unverified` in the audit and left out of the universe. Rerunning resumes from
the verification cache (`backend/data/etf_scanner/universe_cache/verify.jsonl`, TTL 7 days).

Declared limits: FD classification (category groups, names) is community data and approximate; sector /
UCITS / distribution of non-seed rows are derived from names and ISIN prefixes (distribution "UNK" when
the name does not say); FX to EUR for the liquidity floor is approximate (`params.FX_TO_EUR`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from etf_scanner import params as PRM
from etf_scanner import universe as U
from etf_scanner import venues as V

DATA_DIR = U.PACKAGE_DIR / "data"
UNIVERSE_PATH = DATA_DIR / PRM.UNIVERSE_FILE
CACHE_DIR = U.BACKEND_DIR / "data" / "etf_scanner" / "universe_cache"
VERIFY_CACHE_TTL_DAYS = 7
SOURCE_NAME = "financedatabase"

# FD exchange code -> scanner venue (US only; the EU venue comes from the symbol suffix)
US_EXCHANGES = {"PCX": "NYSE", "NYQ": "NYSE", "ASE": "NYSE", "BTS": "NYSE", "NGM": "NASDAQ", "NMS": "NASDAQ",
                "NCM": "NASDAQ"}
PRIMARY_EXCHANGES = ("MIL", "GER", "PCX", "NYQ", "NGM", "NMS")           # FD exchange codes of a primary line
US_TICKER_RE = re.compile(r"^[A-Z]{1,5}$")
EU_SUFFIXES = tuple(s for v in V.VENUES.values() for s in v.suffixes)           # .DE .MI .L .PA .AS

# ── exclusion rules (names are lower-cased before matching) ───────────────
LEVERAGE_RE = re.compile(
    r"(?<![\w.])(?:[2-9]|10)\s?x\b|\bx\s?[2-9]\b|\bultra(?:pro)?\b(?![\s-]*short)|\bleverag(?:e|ed)\b|\blevered\b|"
    r"\bgeared\b|"
    r"\bdaily\s+(?:2|3|5|-1|-2|-3)\b|\b(?:2|3|5)\s?times\b|\bdouble\s+(?:long|short)\b|\btriple\s+(?:long|short)\b")
INVERSE_RE = re.compile(
    r"\binverse\b|\bbear(?:ish)?\b|\bultrashort\b|(?<![\w.])-\s?[1-9]\s?x\b|"
    r"(?<!ultra )(?<!ultra-)\bshort\b"
    r"(?!\s*[-–]?\s*(?:term|duration|maturity|dated|treasur|date|covered|and|&|/|tenor))")
ETP_RE = re.compile(r"\b(?:etn|etc|etp|etns|etcs)\b|\bexchange traded (?:note|commodity|product)s?\b")
CRYPTO_RE = re.compile(r"\b(?:bitcoin|btc|ethereum|ether|crypto\w*|solana|ripple|xrp|cardano|polkadot|litecoin|"
                       r"dogecoin|blockchain currency|digital asset)\b")
COMMODITY_RE = re.compile(r"\b(?:wti|brent|crude oil|natural gas|futures|contango|vix|volatility index|"
                          r"physical (?:gold|silver|platinum|palladium)|bullion)\b")
SHORT_BOND_RE = re.compile(
    r"\bultra[- ]?short\b|\bmoney[- ]market\b|\bovernight\b|\bliquidity\b|\bcash\b|\bt-?bills?\b|\bfloating\b|"
    r"\b(?:0|1)\s?[-–]\s?(?:1|2|3)\s?(?:y|yr|yrs|year|years|m|mth|month|months)\b|\b[0-9]+\s?[-–]?\s?month\b|"
    r"\bshort[- ]?(?:term|duration|maturity|dated)\b|\bfloat(?:ing)? rate\b|\bsonia\b|\b[€e]str\b|\bsofr\b")

EXCLUDED_GROUPS = {"Derivatives": "derivatives", "Commodities": "commodity", "Currencies": "currency",
                   "Cash": "money_market", "Alternatives": "alternative", "Miscellaneous": "miscellaneous"}
EXCLUDED_CATEGORIES = {"Trading": "leveraged_or_inverse", "Money Market Instruments": "money_market",
                       "Cash": "money_market", "Alternative": "alternative", "Allocation": "multi_asset",
                       "Commodities Broad Basket": "commodity", "Miscellaneous": "miscellaneous"}

SECTOR_BY_GROUP = {"Information Technology": "technology", "Financials": "financials", "Health Care": "healthcare",
                   "Energy": "energy", "Industrials": "industrials", "Materials": "materials",
                   "Utilities": "utilities", "Real Estate": "real_estate",
                   "Consumer Discretionary": "consumer_discretionary", "Consumer Staples": "consumer_staples",
                   "Communication Services": "communication_services"}
THEME_KEYWORDS = (                                   # (regex on the lower-cased name, sector)
    (r"semiconductor|chips?\b", "semiconductors"),
    (r"defen[cs]e|aerospace|space\b", "defense"),
    (r"gold min|silver min|miners?\b|mining", "materials"),
    (r"cyber|robot|artificial intelligence|\bai\b|cloud|software|digital|big data|internet|e-?commerce|fintech|"
     r"blockchain|metaverse|gaming|esports|5g|automation|innovation|genomic|biotech|clean energy|renewable|solar|"
     r"water\b|battery|lithium|hydrogen|electric vehicle|ev\b|climate|ageing|aging|longevity|"
     r"infrastructure|agri|food|luxury|sports|cannabis", "thematic"),
)
GOV_RE = re.compile(r"\bgovern|treasur|gilt|bund|btp|oat\b|sovereign|t-?bond|agency|\bgovt\b")
HY_RE = re.compile(r"high[- ]yield|junk|sub-?investment")
INFL_RE = re.compile(r"inflation|tips\b|linker")
CORP_RE = re.compile(r"corporate|credit|investment grade|\bigrade\b")
ACC_RE = re.compile(r"\(acc\)|\bacc\b|accumulat|capitali[sz]ation|\(c\)|\bcap\b|\bthesaurierend")
DIST_RE = re.compile(r"\(dist\)|\bdist\b|distribut|\bincome\b|\bdividend\b|\(d\)|\bausschuettend|\binc\b")
EU_ISIN_PREFIXES = ("IE", "LU", "FR", "DE", "NL", "SE", "DK", "FI", "AT", "BE", "ES", "IT", "GB", "CH")
UCITS_RE = re.compile(r"\bucits\b")


# ── classification (pure) ─────────────────────────────────────────────────
def _clean(x) -> str:
    return "" if x is None or (isinstance(x, float) and np.isnan(x)) else str(x).strip()


def exclusion_reason(name: str, category_group: str, category: str) -> Optional[str]:
    """Why a fund is not scanned (None = in scope). Order: derivative / leverage / inverse first."""
    n, g, c = _clean(name).lower(), _clean(category_group), _clean(category)
    if c in EXCLUDED_CATEGORIES and EXCLUDED_CATEGORIES[c] == "leveraged_or_inverse":
        return "leveraged_or_inverse (FD category Trading)"
    if LEVERAGE_RE.search(n):
        return "leveraged (name)"
    if INVERSE_RE.search(n) or (g != "Fixed Income" and re.search(r"\bultra[- ]short\b", n)):
        return "inverse (name)"          # "Ultra Short" outside the bond group is the inverse-leveraged family
    if g in EXCLUDED_GROUPS:
        return f"asset class not scanned ({EXCLUDED_GROUPS[g]})"
    if c in EXCLUDED_CATEGORIES:
        return f"asset class not scanned ({EXCLUDED_CATEGORIES[c]})"
    if ETP_RE.search(n):
        return "ETN / ETC / ETP"
    if CRYPTO_RE.search(n):
        return "crypto product"
    if COMMODITY_RE.search(n):
        return "single-contract / physical commodity product"
    if g == "Fixed Income" and SHORT_BOND_RE.search(n):
        return "money market / ultra-short / short-maturity bond"
    return None


def asset_class_of(category_group: str) -> str:
    return "bond" if _clean(category_group) == "Fixed Income" else "equity"


def sector_of(name: str, category_group: str, category: str) -> str:
    n, g, c = _clean(name).lower(), _clean(category_group), _clean(category)
    if g == "Fixed Income":
        if INFL_RE.search(n) or c == "Inflation-Protected Securities":
            return "inflation_linked"
        if HY_RE.search(n) or c == "High Yield Bonds":
            return "high_yield"
        if GOV_RE.search(n) or c in ("Government Bonds", "Treasury Bonds"):
            return "government"
        if CORP_RE.search(n) or c in ("Corporate Bonds", "Investment Grade Bonds"):
            return "corporate_bond"
        return "bond"
    if g in SECTOR_BY_GROUP:
        base = SECTOR_BY_GROUP[g]
    elif c == "REITs" or c == "Commercial Real Estate":
        base = "real_estate"
    elif c == "Emerging Markets" or c == "Frontier Markets":
        base = "emerging_markets"
    elif c in ("Small Cap", "Micro Cap"):
        base = "small_cap"
    else:
        base = "broad"
    if base in ("broad", "emerging_markets", "small_cap", "technology", "industrials", "materials"):
        for pat, sec in THEME_KEYWORDS:                 # a named theme refines a generic class
            if re.search(pat, n):
                return sec if base in ("broad", "small_cap") or sec in ("semiconductors", "defense") else base
    return base


def distribution_of(name: str) -> str:
    n = _clean(name).lower()
    if ACC_RE.search(n):
        return "ACC"
    if DIST_RE.search(n):
        return "DIST"
    return "UNK"


def ucits_of(name: str, isin: str, venue: str) -> bool:
    if UCITS_RE.search(_clean(name).lower()):
        return True
    return venue != "NYSE" and venue != "NASDAQ" and _clean(isin)[:2] in EU_ISIN_PREFIXES and \
        not _clean(isin).startswith("US")


def venue_of_fd(symbol: str, exchange: str) -> Optional[str]:
    """Scanner venue code of an FD row, None when out of scope."""
    s = _clean(symbol).upper()
    if not s:
        return None
    if "." in s:
        root, suf = s.rsplit(".", 1)
        code = V.SUFFIX_TO_VENUE.get("." + suf)
        return code if code and root else None
    if _clean(exchange).upper() in US_EXCHANGES and US_TICKER_RE.match(s):
        return US_EXCHANGES[_clean(exchange).upper()]
    return None


def region_of(venue: str) -> str:
    return "EU" if venue in PRM.EU_VENUES else "US"


@dataclass
class Candidates:
    frame: pd.DataFrame                                    # catalogue-schema rows (+ metadata columns)
    dropped: List[U.Dropped] = field(default_factory=list)
    out_of_scope: int = 0


def candidates_from_fd(fd_df: pd.DataFrame, seeds: Optional[pd.DataFrame] = None) -> Candidates:
    """FD ETF table (one row per symbol, `symbol` a column) -> in-scope, non-excluded candidate listings.
    `seeds`: validated hand catalogue; its curated fields override the derived ones for the same ticker."""
    seed = {} if seeds is None else {r["ticker"]: r for _, r in seeds.iterrows()}
    rows: List[Dict] = []
    dropped: List[U.Dropped] = []
    out_of_scope = 0
    for r in fd_df.itertuples(index=False):
        sym = _clean(getattr(r, "symbol")).upper()
        venue = venue_of_fd(sym, getattr(r, "exchange", ""))
        if venue is None:
            out_of_scope += 1
            continue
        isin = _clean(getattr(r, "isin", "")).upper()
        name = _clean(getattr(r, "name", ""))
        if not U.isin_is_valid(isin):
            dropped.append(U.Dropped(sym, isin, "no valid ISIN"))
            continue
        group, cat = _clean(getattr(r, "category_group", "")), _clean(getattr(r, "category", ""))
        why = exclusion_reason(name, group, cat)
        if why:
            dropped.append(U.Dropped(sym, isin, why))
            continue
        ccy = _clean(getattr(r, "currency", "")).upper()
        if ccy not in V.CURRENCIES:
            dropped.append(U.Dropped(sym, isin, f"currency {ccy or '?'} not scanned"))
            continue
        if venue == "LSE" and ccy == "GBP":
            ccy = "GBP"                                     # pence vs pounds is resolved later, from Yahoo
        row = {"ticker": sym, "isin": isin, "venue": venue, "currency": ccy, "ucits": ucits_of(name, isin, venue),
               "distribution": distribution_of(name), "asset_class": asset_class_of(group),
               "sector": sector_of(name, group, cat), "leveraged_or_inverse": False, "role": "tradable",
               "primary_listing": _clean(getattr(r, "exchange", "")).upper() in PRIMARY_EXCHANGES,
               "index_key": isin, "name": name, "category_group": group, "category": cat,
               "family": _clean(getattr(r, "family", "")), "source": SOURCE_NAME}
        s = seed.get(sym)
        if s is not None and s["isin"] == isin:
            for k in ("sector", "distribution", "ucits", "asset_class", "index_key", "currency"):
                row[k] = s[k]
            row["source"] = f"{SOURCE_NAME}+catalogue"
        rows.append(row)
    frame = pd.DataFrame(rows)
    if frame.empty:
        frame = pd.DataFrame(columns=list(U.REQUIRED) + ["role", "primary_listing", "index_key", "name"])
    frame = frame.drop_duplicates("ticker", keep="first").reset_index(drop=True)
    return Candidates(frame, dropped, out_of_scope)


# ── verification (Yahoo batch) ────────────────────────────────────────────
@dataclass
class Stats:
    ticker: str
    status: str                       # ok | no_data | stale | history_short | degenerate_bars | illiquid | unverified
    n_sessions: int = 0
    last_bar: Optional[str] = None
    flat_share: Optional[float] = None
    median_turnover_native: Optional[float] = None
    median_volume: Optional[float] = None
    detail: str = ""
    checked_utc: str = ""

    def as_dict(self) -> Dict:
        return {k: getattr(self, k) for k in ("ticker", "status", "n_sessions", "last_bar", "flat_share",
                                              "median_turnover_native", "median_volume", "detail", "checked_utc")}


def bar_stats(ticker: str, df: Optional[pd.DataFrame], now: pd.Timestamp, now_iso: str) -> Stats:
    """Quality / liquidity statistics of one ticker's RAW daily bars (columns Open High Low Close Volume),
    in the quote unit of the listing. The EUR conversion happens in `select_universe`."""
    if df is None or df.empty or "Close" not in df.columns:
        return Stats(ticker, "no_data", detail="Yahoo returned no rows", checked_utc=now_iso)
    d = df.dropna(subset=["Close"])
    d = d[d["Close"] > 0]
    if d.empty:
        return Stats(ticker, "no_data", detail="no valid close", checked_utc=now_iso)
    last = pd.Timestamp(d.index[-1])
    last = last.tz_localize(None) if last.tzinfo else last
    age = ((now.tz_localize(None) if now.tzinfo else now) - last.normalize()).days
    out = Stats(ticker, "ok", n_sessions=int(len(d)), last_bar=str(last.date()), checked_utc=now_iso)
    flat = ((d["Open"] == d["High"]) & (d["High"] == d["Low"]) & (d["Low"] == d["Close"]))
    flat = flat.tail(PRM.MIN_HISTORY_SESSIONS)
    out.flat_share = float(flat.mean()) if len(flat) else None
    tail = d.tail(60)
    vol = tail["Volume"].fillna(0.0).astype(float)
    out.median_volume = float(vol.median())
    out.median_turnover_native = float((tail["Close"].astype(float) * vol).median())
    if age > PRM.MAX_STALE_DAYS:
        out.status, out.detail = "stale", f"last bar {last.date()} is {age} days old (delisted / halted)"
    elif out.n_sessions < PRM.MIN_HISTORY_SESSIONS:
        out.status, out.detail = "history_short", f"{out.n_sessions} sessions < {PRM.MIN_HISTORY_SESSIONS}"
    elif out.flat_share is not None and out.flat_share > PRM.DEGENERATE_BAR_SHARE:
        out.status, out.detail = "degenerate_bars", f"{100 * out.flat_share:.0f}% flat O=H=L=C bars"
    elif not out.median_volume or out.median_volume <= 0:
        out.status, out.detail = "illiquid", "zero median volume"
    return out


def _load_verify_cache(path: Path, now: datetime) -> Dict[str, Stats]:
    out: Dict[str, Stats] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
            chk = datetime.fromisoformat(d["checked_utc"])
        except (ValueError, KeyError):
            continue
        if (now - chk).days < VERIFY_CACHE_TTL_DAYS and d.get("status") != "unverified":
            out[d["ticker"]] = Stats(**d)
    return out


def _append_verify_cache(path: Path, items: Iterable[Stats]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for s in items:
            fh.write(json.dumps(s.as_dict(), sort_keys=True) + "\n")


def verify_listings(tickers: Sequence[str], fetch_chunk: Callable[[Sequence[str]], Dict[str, pd.DataFrame]],
                    chunk: int = PRM.STAGE1_CHUNK, cache_path: Optional[Path] = None, now: Optional[datetime] = None,
                    log: Callable[[str], None] = print, refresh: bool = False) -> Dict[str, Stats]:
    """Stats for every ticker. `fetch_chunk(tickers) -> {ticker: raw daily frame}` (missing = no answer).
    Resumable: cached answers (TTL 7 days, never `unverified`) are reused, new ones are appended per chunk."""
    now = now or datetime.now(timezone.utc)
    ts = pd.Timestamp(now)
    iso = now.isoformat(timespec="seconds")
    cache = {} if (refresh or cache_path is None) else _load_verify_cache(cache_path, now)
    result: Dict[str, Stats] = {t: cache[t] for t in tickers if t in cache}
    todo = [t for t in tickers if t not in result]
    log(f"verify: {len(result)} cached, {len(todo)} to download in chunks of {chunk}")
    for i in range(0, len(todo), chunk):
        part = todo[i:i + chunk]
        try:
            frames = fetch_chunk(part)
        except Exception as exc:                          # noqa: BLE001 — a failed chunk is recorded, not fatal
            frames = {}
            log(f"verify: chunk {i // chunk + 1} failed: {type(exc).__name__}: {exc}")
            new = [Stats(t, "unverified", detail=f"{type(exc).__name__}: {exc}"[:200], checked_utc=iso) for t in part]
            result.update({s.ticker: s for s in new})
            continue
        new = [bar_stats(t, frames.get(t), ts, iso) for t in part]
        result.update({s.ticker: s for s in new})
        if cache_path is not None:
            _append_verify_cache(cache_path, new)
        n_ok = sum(1 for s in new if s.status == "ok")
        log(f"verify: chunk {i // chunk + 1}/{(len(todo) + chunk - 1) // chunk}: {n_ok}/{len(part)} ok")
    return result


def to_eur(value: Optional[float], currency: str) -> Optional[float]:
    if value is None or not np.isfinite(value):
        return None
    return float(value) * PRM.FX_TO_EUR.get(currency.upper(), np.nan)


# ── selection ─────────────────────────────────────────────────────────────
def _tier(venue: str, currency: str, isin: str) -> int:
    """Lower is better: EUR on .MI/.DE, other EUR, anything else (a US ISIN is always tier 0 on its US venue)."""
    if venue in ("NYSE", "NASDAQ"):
        return 0
    if currency == "EUR" and venue in ("MIL", "XETRA"):
        return 0
    if currency == "EUR":
        return 1
    return 2


def dedupe_isin_priority(df: pd.DataFrame, liquidity_eur: Mapping[str, float]) -> Tuple[pd.DataFrame, List[U.Dropped]]:
    """One listing per ISIN: tier (EUR .MI/.DE, other EUR, rest), then the highest median EUR turnover, then
    the venue order, then the ticker."""
    keep: List[int] = []
    dropped: List[U.Dropped] = []
    for isin, g in df.groupby("isin", sort=False):
        def key(i):
            r = df.loc[i]
            lq = liquidity_eur.get(r["ticker"])
            return (_tier(r["venue"], r["currency"], isin), -(lq if lq is not None else -1.0),
                    U._venue_rank(r["venue"]), r["ticker"])
        best = min(g.index, key=key)
        keep.append(best)
        for i in g.index:
            if i != best:
                dropped.append(U.Dropped(df.loc[i, "ticker"], isin,
                                         f"duplicate ISIN: kept {df.loc[best, 'ticker']} "
                                         f"(tier {_tier(df.loc[best, 'venue'], df.loc[best, 'currency'], isin)}, "
                                         "most liquid)"))
    return df.loc[sorted(keep)].reset_index(drop=True), dropped


def trim_proportional(df: pd.DataFrame, max_size: int, score_col: str = "median_turnover_eur"
                      ) -> Tuple[pd.DataFrame, List[U.Dropped]]:
    """Keep at most `max_size` rows, dropping the least liquid ones in proportion to each region's size."""
    if len(df) <= max_size:
        return df, []
    quota: Dict[str, int] = {}
    regions = df["region"].value_counts()
    for reg, n in regions.items():
        quota[reg] = int(np.floor(max_size * n / len(df)))
    spare = max_size - sum(quota.values())
    for reg in regions.index[:spare]:                      # largest remainders first (ties: bigger region)
        quota[reg] += 1
    keep_idx: List[int] = []
    dropped: List[U.Dropped] = []
    for reg, g in df.groupby("region"):
        ordered = g.sort_values([score_col, "ticker"], ascending=[False, True])
        keep_idx += list(ordered.index[:quota.get(reg, 0)])
        for i in ordered.index[quota.get(reg, 0):]:
            dropped.append(U.Dropped(df.loc[i, "ticker"], df.loc[i, "isin"],
                                     f"trimmed to {max_size} (least liquid in region {reg})"))
    return df.loc[sorted(keep_idx)].reset_index(drop=True), dropped


@dataclass
class Selection:
    universe: pd.DataFrame
    dropped: List[U.Dropped]
    meta: Dict


def select_universe(cands: pd.DataFrame, stats: Mapping[str, Stats],
                    resolve_lse: Optional[Callable[[str], Optional[Dict]]] = None,
                    min_turnover_eur: float = PRM.MIN_MEDIAN_TURNOVER_EUR, max_size: int = PRM.UNIVERSE_TARGET_MAX,
                    min_size: int = PRM.UNIVERSE_TARGET_MIN) -> Selection:
    """Steps 3-5 on the verified candidates (pure given `stats` and `resolve_lse`)."""
    dropped: List[U.Dropped] = []
    keep_rows: List[Dict] = []
    for r in cands.to_dict("records"):
        s = stats.get(r["ticker"]) or Stats(r["ticker"], "unverified", detail="no answer")
        if s.status != "ok":
            dropped.append(U.Dropped(r["ticker"], r["isin"], f"verification: {s.status} ({s.detail})"))
            continue
        eur = to_eur(s.median_turnover_native, r["currency"])
        if eur is None or eur < min_turnover_eur:
            dropped.append(U.Dropped(r["ticker"], r["isin"], f"illiquid: median turnover "
                                     f"{'n/d' if eur is None else f'{eur:,.0f}'} EUR < {min_turnover_eur:,.0f}"))
            continue
        keep_rows.append({**r, "median_turnover_eur": round(eur, 0), "median_volume": s.median_volume,
                          "n_sessions": s.n_sessions, "last_bar": s.last_bar, "verified_utc": s.checked_utc})
    df = pd.DataFrame(keep_rows)
    if df.empty:
        return Selection(df, dropped, {"counts": {"candidates": len(cands), "universe": 0}})
    liq = dict(zip(df["ticker"], df["median_turnover_eur"]))
    df, d_dup = dedupe_isin_priority(df, liq)
    dropped += d_dup
    if resolve_lse is not None:                            # the unit of an LSE listing is a property of the listing
        keep: List[int] = []
        for i, r in df.iterrows():
            if r["venue"] != "LSE":
                keep.append(i)
                continue
            m = resolve_lse(r["ticker"])
            cur = (m or {}).get("currency")
            if cur in ("GBp", "GBX"):
                df.loc[i, "currency"] = "GBX"
                df.loc[i, "median_turnover_eur"] = round(float(r["median_turnover_eur"]) * 0.01 / 1.0, 0)
            elif cur in ("GBP", "USD", "EUR", "CHF"):
                df.loc[i, "currency"] = cur
            else:
                dropped.append(U.Dropped(r["ticker"], r["isin"], "LSE quote unit unresolved (Yahoo chart metadata)"))
                continue
            keep.append(i)
        df = df.loc[keep].reset_index(drop=True)
    df["region"] = df["venue"].map(region_of)
    before = len(df)
    df, d_trim = trim_proportional(df, max_size)
    dropped += d_trim
    df = df.sort_values(["region", "venue", "ticker"]).reset_index(drop=True)
    meta = {"counts": {"candidates": int(len(cands)), "after_liquidity_and_dedupe": int(before),
                       "universe": int(len(df)),
                       "by_region": {k: int(v) for k, v in df["region"].value_counts().items()},
                       "by_venue": {k: int(v) for k, v in df["venue"].value_counts().items()}},
            "target": {"min": min_size, "max": max_size, "within_target": bool(min_size <= len(df) <= max_size)}}
    return Selection(df, dropped, meta)


# ── output ────────────────────────────────────────────────────────────────
OUTPUT_COLUMNS = ["ticker", "isin", "venue", "region", "currency", "ucits", "distribution", "asset_class", "sector",
                  "leveraged_or_inverse", "role", "primary_listing", "index_key", "name", "category_group", "category",
                  "family", "median_turnover_eur", "median_volume", "n_sessions", "last_bar", "verified_utc", "source"]


def write_outputs(sel: Selection, path: Path, extra_meta: Optional[Mapping] = None) -> Dict[str, Path]:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = sel.universe.reindex(columns=OUTPUT_COLUMNS)
    out.to_csv(path, index=False)
    audit = path.with_suffix(".audit.csv")
    pd.DataFrame([{"ticker": d.ticker, "isin": d.isin, "reason": d.reason} for d in sel.dropped],
                 columns=["ticker", "isin", "reason"]).to_csv(audit, index=False)
    meta_path = path.with_suffix(".meta.json")
    reasons: Dict[str, int] = {}
    for d in sel.dropped:
        key = re.sub(r"[:(].*$", "", d.reason).strip()
        reasons[key] = reasons.get(key, 0) + 1
    meta = {**sel.meta, "drops_by_reason": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
            "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **(extra_meta or {})}
    meta_path.write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
    return {"universe": path, "audit": audit, "meta": meta_path}


# ── orchestration ─────────────────────────────────────────────────────────
def load_financedatabase() -> pd.DataFrame:
    """The FD ETF table with `symbol` as a column (network on first use: the library caches the download)."""
    import financedatabase as fd
    return fd.ETFs().select().reset_index()


def default_fetch_chunk(now: Optional[datetime] = None, **opts) -> Callable[[Sequence[str]], Dict[str, pd.DataFrame]]:
    """`fetch_chunk` of `verify_listings`: one 429-aware Yahoo download of ~400 calendar days of RAW daily bars
    (> 252 sessions) for the chunk; {ticker: frame} for the tickers Yahoo answered."""
    from etf_scanner.batch_fetch import BackoffFetcher, _per_symbol
    fetcher = BackoffFetcher(auto_adjust=False, **opts)
    t = pd.Timestamp(now or datetime.now(timezone.utc))
    start = (t - pd.Timedelta(days=400)).date().isoformat()
    end = (t + pd.Timedelta(days=1)).date().isoformat()

    def fetch(tickers: Sequence[str]) -> Dict[str, pd.DataFrame]:
        ymap = {V.yahoo_ticker(x): x for x in tickers}
        raw = fetcher(list(ymap), start=start, end=end, interval="1d")
        return {ymap[y]: df for y, df in _per_symbol(raw, list(ymap)).items()}

    fetch.fetcher = fetcher                                # type: ignore[attr-defined]
    return fetch


def make_lse_resolver(cache_path: Optional[Path] = None, lookup: Callable[[str], Optional[Dict]] = U.lookup_chart_meta,
                      log: Callable[[str], None] = print) -> Callable[[str], Optional[Dict]]:
    """Quote unit of an LSE listing from Yahoo's chart metadata, cached in a JSON file (resumable)."""
    cache: Dict[str, Dict] = {}
    if cache_path is not None and Path(cache_path).exists():
        try:
            cache = json.loads(Path(cache_path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}

    def resolve(ticker: str) -> Optional[Dict]:
        if ticker in cache and cache[ticker].get("currency"):
            return cache[ticker]
        m = lookup(ticker)
        if m and m.get("currency"):
            cache[ticker] = m
            if cache_path is not None:
                Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
                Path(cache_path).write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")
        else:
            log(f"lse unit: {ticker} unresolved")
        return m

    return resolve


def build(out: Path = UNIVERSE_PATH, *, fd_df: Optional[pd.DataFrame] = None, seeds: Optional[pd.DataFrame] = None,
          fetch_chunk: Optional[Callable] = None, resolve_lse: Optional[Callable] = None,
          now: Optional[datetime] = None, limit: Optional[int] = None,
          min_turnover_eur: float = PRM.MIN_MEDIAN_TURNOVER_EUR, max_size: int = PRM.UNIVERSE_TARGET_MAX,
          min_size: int = PRM.UNIVERSE_TARGET_MIN, refresh: bool = False, cache_dir: Path = CACHE_DIR,
          chunk: int = PRM.STAGE1_CHUNK, log: Callable[[str], None] = print) -> Selection:
    now = now or datetime.now(timezone.utc)
    fd_df = load_financedatabase() if fd_df is None else fd_df
    if seeds is None:
        seeds = U.load_catalogue()
    cands = candidates_from_fd(fd_df, seeds)
    log(f"source: {len(fd_df)} FD rows, {cands.out_of_scope} out of scope, {len(cands.dropped)} excluded, "
        f"{len(cands.frame)} candidates")
    frame = cands.frame
    if limit is not None:
        frame = frame.sort_values("ticker").head(int(limit)).reset_index(drop=True)
        log(f"SMOKE RUN: first {len(frame)} candidates only (not a universe)")
    fetch_chunk = fetch_chunk or default_fetch_chunk(now)
    stats = verify_listings(list(frame["ticker"]), fetch_chunk, chunk=chunk,
                            cache_path=Path(cache_dir) / "verify.jsonl", now=now, log=log, refresh=refresh)
    resolve_lse = resolve_lse or make_lse_resolver(Path(cache_dir) / "lse_units.json", log=log)
    sel = select_universe(frame, stats, resolve_lse, min_turnover_eur, max_size, min_size)
    sel.dropped = cands.dropped + sel.dropped
    sel.meta["source"] = {"name": SOURCE_NAME, "fd_rows": int(len(fd_df)), "out_of_scope": cands.out_of_scope,
                          "excluded_by_rules": len(cands.dropped), "smoke_limit": limit}
    write_outputs(sel, out)
    log(f"universe: {len(sel.universe)} listings -> {out}  (target {min_size}-{max_size}: "
        f"{'OK' if sel.meta['target']['within_target'] else 'OUTSIDE'})")
    return sel
