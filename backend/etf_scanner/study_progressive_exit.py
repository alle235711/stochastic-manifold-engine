"""
etf_scanner/study_progressive_exit.py — exploratory study of multiday exit policies for ETF Peak-Recovery signals,
net of costs (simulation / measurement only; no orders; no pass / fail, no go / no-go).
================================================================================
Question (descriptive): after a Peak-Recovery signal (k = 3, drop >= 4 % from P_peak, regular trend, near the low;
the definition of `explore_rebound_drivers.candidates`, reused), how reachable are the NET thresholds +0.5 % / +1.0 %
(Part 1) and what do the exit policies P0, P_scalp, P1, P2, P3 deliver per trade (L1) and as a one-slot portfolio
(L2) after commission and spread (Part 2)? The engine is `progressive_exit.py`; sizing and net levels come from
`sizing.py`.

Commands (from backend/):
  python -m etf_scanner.study_progressive_exit plan                    registry line `plan` (grid, hashes), BEFORE any
                                                                       price is read
  python -m etf_scanner.study_progressive_exit amend --note TEXT       registry line with the new code hashes
  python -m etf_scanner.study_progressive_exit fetch                   download once (Yahoo), cut at <= 2026-07-31,
                                                                       freeze in backend/data/etf_scanner/progressive_exit
  python -m etf_scanner.study_progressive_exit run [--fetch-missing]   the study; default reads ONLY the cache
                                                                       (--fetch-missing: fetch first if the cache or
                                                                       the FX history is missing)
  python -m etf_scanner.study_progressive_exit status

Registry: docs/research/etf_peak_recovery/registry.jsonl (research.registry hash chain, study names
`etf_peak_recovery.progressive_exit.*`; the lines of the earlier map are not touched).
Holdout: nothing dated on/after 2026-08-01 is requested or kept (`study_daily.window_guard`, `holdout_guard`,
`HoldoutViolation` never caught); the guard is asserted explicitly on every loaded series, FX included.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from research import registry

from . import bars as B
from . import batch_fetch as BF
from . import explore_rebound_drivers as ER
from . import fx as FXM
from . import hitting as HT
from . import params as PRM
from . import progressive_exit as PE
from . import signals as S
from . import study_daily as SD
from . import study_hitting_time as SH
from . import universe as U
from . import venues as V

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
STUDY = "etf_peak_recovery.progressive_exit"
DOCS = REPO / "docs" / "research" / "etf_peak_recovery"
REGISTRY = DOCS / "registry.jsonl"
OUT = DOCS / "progressive_exit"
REPORT = REPO / "docs" / "research" / "ETF_PROGRESSIVE_EXIT_EXPLORATION.md"
UNIVERSE_FILE = BACKEND / "etf_scanner" / "data" / "universe_1000.csv"
CACHE_ENV = "ETF_PROGRESSIVE_EXIT_CACHE"
REQUEST = ("2007-01-01", "2026-08-01")          # [start, end) of every Yahoo daily request
SIGNAL_FIRST = "2008-01-02"
K = 3
BENCHMARKS = {"SWDA.MI": ("MIL", "EUR"), "SPY": ("NYSE", "USD")}
FX_SYMBOLS = {"USD": "EURUSD=X", "GBP": "EURGBP=X"}
FX_MAX_STALE_DAYS = 7
SMALL_N = 30
HASHED = ("etf_scanner/progressive_exit.py", "etf_scanner/study_progressive_exit.py", "etf_scanner/sizing.py",
          "etf_scanner/params.py", "etf_scanner/bars.py", "etf_scanner/hitting.py", "etf_scanner/signals.py",
          "etf_scanner/venues.py", "etf_scanner/explore_rebound_drivers.py", "etf_scanner/study_hitting_time.py",
          "etf_scanner/study_daily.py", "etf_scanner/study_rules.py", "etf_scanner/data/universe_1000.csv",
          "research/holdout_guard.py")
FILTERS = ("tutti", "idiosincratici")
BASES = ("high", "close")


def cache_dir() -> Path:
    return Path(os.environ.get(CACHE_ENV) or (BACKEND / "data" / "etf_scanner" / "progressive_exit"))


def code_hashes() -> Dict[str, str]:
    return {f: SD.sha256_file(BACKEND / f) for f in HASHED}


def grid_declaration() -> Dict:
    pols = PE.policy_grid()
    return {
        "label": "esplorazione in-sample, nessun verdetto",
        "signal": {"definition": "explore_rebound_drivers.candidates (k=3, dd_k >= 4 %, filter 'scanner': regular "
                                 "12m trend at t0-k and daily range position <= 0.25), entry = raw close of t0",
                   "idiosyncratic": "benchmark dd_k < 2 % on the same date (SWDA.MI for EU venues, SPY for US), "
                                    "causal forward fill <= 3 days; unknown counts as not idiosyncratic",
                   "first": SIGNAL_FIRST, "cutoff": SD.cutoff_date().isoformat()},
        "capital": PE.CAPITAL, "cost_scenarios": [list(c) for c in PE.COST_SCENARIOS],
        "part1": {"x": list(PE.X_TARGETS), "h": list(PE.REACH_HORIZONS), "basis": list(BASES),
                  "filters": list(FILTERS), "segments": "overall, currency, drop width, idiosyncratic, R2 and "
                  "slope quartiles (full-sample and expanding), sector, asset class; plus the declustered overall "
                  "cells (no earlier signal of the same ticker in the previous 10 sessions)"},
        "part2": {"policies": [p.label for p in pols], "n_policies": len(pols), "filters": list(FILTERS),
                  "levels": ["L1", "L2"], "configs": len(pols) * len(FILTERS) * len(PE.COST_SCENARIOS),
                  "rules": "R1..R10 of progressive_exit.py; common signal set (t0 + 20 sessions <= 2026-07-31)"},
        "stats": {"wilson": 0.95, "bootstrap": {"B": 2000, "seed": 20261208, "ci": 0.95,
                                                "blocks": "calendar month of the signal date"}},
        "no_pass_fail": True}


# ── registry ──────────────────────────────────────────────────────────────
def _lines(path: Path, suffix: str) -> List[Dict]:
    if not Path(path).exists():
        return []
    return [e for e in registry.read_trials(path) if e["study"] == f"{STUDY}.{suffix}"]


def expected_hashes(path: Path = REGISTRY) -> Dict[str, str]:
    plan = _lines(path, "plan")
    if not plan:
        raise SystemExit(f"{path}: no `{STUDY}.plan` line; run `plan` first (and push it) before `fetch` / `run`")
    exp = dict(plan[0]["config"]["sha256"])
    for a in _lines(path, "amend"):
        exp.update(a["config"]["sha256"])
    return exp


def check_hashes(path: Path = REGISTRY) -> None:
    registry.verify(path)
    exp, cur = expected_hashes(path), code_hashes()
    bad = [f for f in HASHED if exp.get(f) != cur[f]]
    if bad:
        raise SystemExit(f"hashed files differ from the registry (log an `amend` line first): {bad}")


def write_plan(path: Path = REGISTRY) -> Dict:
    if _lines(path, "plan"):
        raise SystemExit(f"{path}: the plan line exists")
    g = grid_declaration()
    return registry.append_trial(
        f"{STUDY}.plan", label="exploratory",
        config={"grid": g, "sha256": code_hashes(), "universe": UNIVERSE_FILE.name},
        dataset_window={"request": list(REQUEST), "signal_first": SIGNAL_FIRST,
                        "cutoff": SD.cutoff_date().isoformat(), "last_t0": "t0 + 20 sessions <= 2026-07-31"},
        metrics={"prices_read": False, "n_policies": g["part2"]["n_policies"], "n_configs_part2": g["part2"]["configs"],
                 "prior_trials_same_panels": "etf_peak_recovery map K=1835 cumulative (different panel: 63 listings)"},
        note=("Plan written before any price of this study is downloaded or read. Exploratory, descriptive: no "
              "pass / fail, no go / no-go. Every Part-1 cell with N > 0 and every Part-2 configuration "
              "(policy x filter x cost scenario, evaluated at level L1 and L2) is a trial; the counts are "
              "recorded in the `run` line."), path=path)


def write_amend(note: str, path: Path = REGISTRY) -> Dict:
    check = expected_hashes(path)
    cur = code_hashes()
    changed = {f: h for f, h in cur.items() if check.get(f) != h}
    if not changed:
        raise SystemExit("no hashed file changed: nothing to amend")
    return registry.append_trial(f"{STUDY}.amend", label="exploratory", config={"sha256": changed},
                                 dataset_window={}, metrics={"changed": sorted(changed)}, note=note, path=path)


# ── data: fetch once, freeze, load ────────────────────────────────────────
def _universe() -> pd.DataFrame:
    u = pd.read_csv(UNIVERSE_FILE, dtype=str, keep_default_na=False)
    extra = []
    for t, (v, c) in BENCHMARKS.items():
        if t not in set(u["ticker"]):
            extra.append({"ticker": t, "isin": "BENCHMARK-" + t, "venue": v, "currency": c, "region": "EU" if v != "NYSE"
                          else "US", "sector": "benchmark", "asset_class": "equity", "role": "benchmark"})
    if extra:
        u = pd.concat([u, pd.DataFrame(extra)], ignore_index=True)
    return u


def download_fx(start: str, end: str, download: Optional[Callable] = None) -> pd.DataFrame:
    """EURUSD=X / EURGBP=X daily closes in [start, end) as columns USD / GBP (units of ccy per 1 EUR)."""
    SD.window_guard(date.fromisoformat(start), date.fromisoformat(end) - pd.Timedelta(days=1))
    if download is None:
        import yfinance as yf
        download = yf.download
    raw = download(list(FX_SYMBOLS.values()), start=start, end=end, interval="1d", auto_adjust=False,
                   progress=False, group_by="ticker", threads=True)
    cols = {}
    for ccy, sym in FX_SYMBOLS.items():
        s = raw[sym]["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw["Close"]
        s = pd.Series(s.dropna().astype(float))
        s.index = pd.DatetimeIndex(pd.to_datetime(s.index)).tz_localize(None).normalize()
        cols[ccy] = s[~s.index.duplicated(keep="last")].sort_index()
    fx = pd.DataFrame(cols)
    fx = fx[fx.index < pd.Timestamp(SD.cutoff_date())]
    fx.index.name = "date"
    return fx


def fetch(cache: Optional[Path] = None, source=None, fx_download: Optional[Callable] = None,
          log: Callable[[str], None] = print) -> Dict:
    """Downloads once and freezes the study cache (never overwritten). Everything is cut at < 2026-08-01 by the source
    (cutoff + window guard) and re-asserted before it is written."""
    cache = Path(cache or cache_dir())
    if (cache / "MANIFEST.json").exists():
        raise SystemExit(f"{cache}/MANIFEST.json exists: the cache is frozen (delete the folder to refetch)")
    uni = _universe()
    cache.mkdir(parents=True, exist_ok=True)
    start, end = REQUEST
    SD.window_guard(date.fromisoformat(start), date.fromisoformat(end) - pd.Timedelta(days=1))
    src = source or B.MultiVenueYahooSource(
        venues=dict(zip(uni["ticker"], uni["venue"])), currencies=dict(zip(uni["ticker"], uni["currency"])),
        fetcher_factory=BF.backoff_factory(), batch=PRM.STAGE1_CHUNK, cutoff=SD.cutoff_date(),
        window_guard=SD.window_guard, quality_guard=False)
    tickers = uni["ticker"].tolist()
    t_start = time.time()
    log(f"fetching raw daily bars of {len(tickers)} listings ...")
    raw = src.daily(tickers, start, end, adjusted=False)
    log(f"raw: {len(raw.frames)} frames, {len(raw.missing)} missing ({time.time() - t_start:.0f}s); adjusted ...")
    adj = src.daily(tickers, start, end, adjusted=True)
    log(f"adjusted: {len(adj.frames)} frames, {len(adj.missing)} missing ({time.time() - t_start:.0f}s); FX ...")
    have = [t for t in tickers if t in raw.frames and t in adj.frames and raw.frames[t]["close"].notna().any()]
    rawf, adjf = {t: raw.frames[t] for t in have}, {t: adj.frames[t] for t in have}
    PE.assert_frames_before_cutoff({**{f"raw {t}": f for t, f in rawf.items()},
                                    **{f"adj {t}": f for t, f in adjf.items()}}, "panel")
    fx = download_fx(start, end, fx_download)
    PE.assert_frames_before_cutoff({"fx": fx}, "fx")
    SD.frames_to_long(rawf).to_csv(cache / "daily_raw.csv.gz", index=False, compression="gzip")
    SD.frames_to_long(adjf).to_csv(cache / "daily_adjusted.csv.gz", index=False, compression="gzip")
    fx.to_csv(cache / "fx_history.csv")
    uni[uni["ticker"].isin(have)].to_csv(cache / "universe_used.csv", index=False)
    man = {"study": STUDY, "request": [start, end], "cutoff": SD.cutoff_date().isoformat(),
           "fetched_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": {},
           "requested": len(tickers), "have": len(have),
           "missing": sorted(set(tickers) - set(have)), "errors": {"raw": raw.errors[:50], "adjusted": adj.errors[:50]},
           "fx": {c: {"rows": int(fx[c].notna().sum()), "first": str(fx[c].first_valid_index().date()),
                      "last": str(fx[c].last_valid_index().date())} for c in fx.columns},
           "normalisation_totals": {k: int(sum(r.get(k, 0) for r in raw.reports.values()))
                                    for k in ("non_session_dropped", "missing_sessions", "stale", "glitch_repairs",
                                              "dividend_unit_fixes", "after_cutoff_dropped")},
           "tickers": {t: {"rows": int(len(rawf[t])), "valid_closes": int(rawf[t]["close"].notna().sum()),
                           "first": rawf[t].index.min().date().isoformat(),
                           "last": rawf[t].index.max().date().isoformat()} for t in have}}
    for fn in ("daily_raw.csv.gz", "daily_adjusted.csv.gz", "fx_history.csv", "universe_used.csv"):
        man["files"][fn] = {"sha256": SD.sha256_file(cache / fn), "bytes": (cache / fn).stat().st_size}
    (cache / "MANIFEST.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    return man


def load_cache(cache: Optional[Path] = None) -> Tuple[Dict, Dict, pd.DataFrame, pd.DataFrame, Dict]:
    """(raw frames, adjusted frames, fx history, universe, manifest); sha256 checked BEFORE parsing; the holdout guard
    is asserted on every series."""
    cache = Path(cache or cache_dir())
    mf = cache / "MANIFEST.json"
    if not mf.exists():
        raise SystemExit(f"no cache at {cache}. Build it once with:\n  cd backend && python -m "
                         f"etf_scanner.study_progressive_exit fetch\n(or `run --fetch-missing`)")
    man = json.loads(mf.read_text(encoding="utf-8"))
    for fn, d in man["files"].items():
        got = SD.sha256_file(cache / fn)
        if got != d["sha256"]:
            raise SystemExit(f"{cache / fn}: sha256 {got} differs from the manifest")
    raw = SD.long_to_frames(pd.read_csv(cache / "daily_raw.csv.gz"))
    adj = SD.long_to_frames(pd.read_csv(cache / "daily_adjusted.csv.gz"))
    fx = pd.read_csv(cache / "fx_history.csv", index_col=0, parse_dates=True)
    uni = pd.read_csv(cache / "universe_used.csv", dtype=str, keep_default_na=False)
    PE.assert_frames_before_cutoff({**{f"raw {t}": f for t, f in raw.items()},
                                    **{f"adj {t}": f for t, f in adj.items()}, "fx": fx}, "cache")
    return raw, adj, fx, uni, man


# ── signals ───────────────────────────────────────────────────────────────
def fx_asof(fx: Optional[pd.DataFrame], ccy: Sequence[Optional[str]], day: np.ndarray,
            constant: Optional[Mapping[str, float]] = None) -> np.ndarray:
    """Capital-currency (EUR) units per 1 unit of the price currency, as of the last FX close <= `day` (at most
    FX_MAX_STALE_DAYS old; NaN otherwise: the sizing then reports fx_unavailable). EUR is the identity 1.0; with
    `constant` (fallback) a fixed rate per currency (EUR per ccy) is used instead of the history."""
    ccy = np.asarray([c if c else "" for c in ccy], dtype=object)
    day = np.asarray(day).astype("datetime64[D]")
    out = np.full(len(ccy), np.nan)
    out[ccy == "EUR"] = 1.0
    for c in ("USD", "GBP"):
        m = ccy == c
        if not m.any():
            continue
        if constant is not None:
            if c in constant:
                out[m] = constant[c]
            continue
        if fx is None or c not in fx.columns:
            continue
        s = fx[c].dropna()
        idx = s.index.values.astype("datetime64[D]")
        pos = np.searchsorted(idx, day[m], side="right") - 1
        ok = pos >= 0
        age = np.where(ok, (day[m] - idx[np.clip(pos, 0, None)]).astype(int), 10 ** 6)
        val = np.where(ok & (age <= FX_MAX_STALE_DAYS), 1.0 / s.values[np.clip(pos, 0, None)], np.nan)
        out[m] = val
    return out


def benchmark_dd(raw: Mapping[str, pd.DataFrame], k: int = K) -> Dict[str, pd.Series]:
    """dd_k of each benchmark on a business-day grid (causal forward fill <= 3 days: a holiday of one venue)."""
    out = {}
    for t in BENCHMARKS:
        f = raw.get(t)
        if f is None:
            continue
        dd = S.drawdown_k(f["close"], k, f["dividend"])
        grid = pd.bdate_range(dd.index.min(), dd.index.max())
        out[t] = dd.reindex(grid).ffill(limit=3)
    return out


class SignalSet:
    """All admitted signals: a frame of scalars and (n, H) matrices of the forward bars."""

    def __init__(self, df: pd.DataFrame, mats: Dict[str, np.ndarray], fwd_dates: np.ndarray, excluded: Dict):
        self.df, self.mats, self.fwd_dates, self.excluded = df, mats, fwd_dates, excluded

    def __len__(self) -> int:
        return len(self.df)


def build_signals(raw: Mapping[str, pd.DataFrame], adj: Mapping[str, pd.DataFrame], uni: pd.DataFrame,
                  k: int = K, h_max: int = PE.H_DEFAULT) -> SignalSet:
    """Signals of the 'scanner' definition on every listing, admitted when t0 + h_max sessions <= 2026-07-31 (R8);
    the others are counted in `excluded`. Nothing of `explore_rebound_drivers.candidates` is rewritten."""
    mk = benchmark_dd(raw, k)
    meta = uni.set_index("ticker")
    rows, mat_parts, fwd_parts = [], {c: [] for c in ("open", "high", "low", "close", "dividend")}, []
    ex = {"cutoff": 0, "not_scanner": 0, "idio_unknown": 0, "listings": 0, "listings_with_signals": 0}
    for t in uni["ticker"]:
        if t not in raw or meta.loc[t].get("role") == "benchmark":
            continue
        ex["listings"] += 1
        m = meta.loc[t]
        venue = V.venue_for(t, m["venue"])
        bench = "SWDA.MI" if m["venue"] in PRM.EU_VENUES else "SPY"
        f, a = raw[t], adj.get(t)
        cand = ER.candidates(f, a, venue, k, 0, mk.get(bench))
        if cand.empty:
            continue
        ex["not_scanner"] += int((~cand["f_scanner"]).sum())
        cand = cand[cand["f_scanner"]]
        last = ER.last_t0(venue, h_max)
        ex["cutoff"] += int((cand["session"] > last).sum())
        cand = cand[cand["session"] <= last]
        if cand.empty:
            continue
        ex["listings_with_signals"] += 1
        sess = V.sessions(venue, "2007-01-01", pd.Timestamp(SD.cutoff_date()) - pd.Timedelta(days=1))
        sp = sess.get_indexer(cand["session"])
        fw = sess.values.astype("datetime64[D]")[sp[:, None] + np.arange(1, h_max + 1)[None, :]]
        pos = cand["pos"].to_numpy()
        adj_close = (a["close"].reindex(f.index) if a is not None else pd.Series(np.nan, index=f.index)).astype(float)
        r2 = np.full(len(cand), np.nan)
        sl = np.full(len(cand), np.nan)
        for i, p in enumerate(pos):
            q = p - k
            if q + 1 >= S.TREND_WINDOWS["12m"]:
                tm = S.trend_metrics(adj_close.iloc[: q + 1], S.TREND_WINDOWS["12m"])
                if tm is not None:
                    r2[i], sl[i] = tm.r2, tm.slope_ann
        idio_known = np.isfinite(cand["mkt_dd"].to_numpy(dtype=float))
        ex["idio_unknown"] += int((~idio_known).sum())
        rows.append(pd.DataFrame({
            "ticker": t, "venue": m["venue"], "currency": m["currency"], "sector": m.get("sector", ""),
            "asset_class": m.get("asset_class", ""), "date": cand["session"].values.astype("datetime64[D]"),
            "t0_pos": pos, "dd": cand["dd"].to_numpy(dtype=float), "entry": cand["entry"].to_numpy(dtype=float),
            "peak": cand["peak"].to_numpy(dtype=float), "r2": r2, "slope": sl,
            "idio": cand["f_idiosyncratic"].to_numpy(dtype=bool), "idio_known": idio_known}))
        for c in mat_parts:
            mat_parts[c].append(HT.forward_matrix(f[c].to_numpy(dtype=float), pos, h_max))
        fwd_parts.append(fw)
    if not rows:
        raise SystemExit("no signal found in the cache")
    df = pd.concat(rows, ignore_index=True)
    df["ccy_iso"] = [FXM.iso_for_scanner_prices(c) for c in df["currency"]]
    df["date_ord"] = df["date"].values.astype("datetime64[D]").astype(int)
    mats = {c: np.concatenate(v, axis=0) for c, v in mat_parts.items()}
    return SignalSet(df, mats, np.concatenate(fwd_parts, axis=0).astype("datetime64[D]"), ex)


def positions_for(sig: SignalSet, fx_entry: np.ndarray, c: float, s: float) -> Tuple[PE.Positions, List[str]]:
    d = sig.df
    return PE.build_positions(d["entry"].to_numpy(), list(d["ccy_iso"]), list(fx_entry), c, s)


def declustered_mask(df: pd.DataFrame, gap: int = 10) -> np.ndarray:
    """True for the first signal of a ticker and for those with more than `gap` sessions since the previous signal
    of the same ticker (any earlier signal, kept or not): causal."""
    tid = pd.factorize(df["ticker"])[0]
    order = np.lexsort((df["t0_pos"].to_numpy(), tid))
    keep = np.ones(len(df), dtype=bool)
    pos = df["t0_pos"].to_numpy()
    for a, b in zip(order[:-1], order[1:]):
        if tid[a] == tid[b] and pos[b] - pos[a] <= gap:
            keep[b] = False
    return keep


# ── Part 1 ────────────────────────────────────────────────────────────────
def build_segments(df: pd.DataFrame) -> List[Tuple[str, str, np.ndarray]]:
    n = len(df)
    seg: List[Tuple[str, str, np.ndarray]] = [("overall", "all", np.ones(n, dtype=bool))]
    ccy = df["currency"].to_numpy()
    for lab, m in (("EUR", ccy == "EUR"), ("USD", ccy == "USD"), ("GBP/GBX", np.isin(ccy, ["GBP", "GBX"]))):
        seg.append(("currency", lab, m))
    dd = df["dd"].to_numpy()
    for lab, m in (("[4,5)%", (dd >= 0.04) & (dd < 0.05)), ("[5,7)%", (dd >= 0.05) & (dd < 0.07)), (">=7%", dd >= 0.07)):
        seg.append(("drop", lab, m))
    idio, known = df["idio"].to_numpy(), df["idio_known"].to_numpy()
    seg += [("idiosyncratic", "yes", idio), ("idiosyncratic", "no", known & ~idio), ("idiosyncratic", "unknown", ~known)]
    d_ord = df["date_ord"].to_numpy()
    for name in ("r2", "slope"):
        v = df[name].to_numpy(dtype=float)
        for scope, lab in (("full", PE.quartile_full(v)), ("expanding", PE.quartile_expanding(v, d_ord))):
            for q in range(0, 5):
                m = lab == q
                if q == 0 and scope == "full":
                    continue
                seg.append((f"{name}_{scope}", "n/a" if q == 0 else f"Q{q}", m))
    for lab in sorted(df["sector"].unique()):
        seg.append(("sector", lab, (df["sector"] == lab).to_numpy()))
    for lab in sorted(df["asset_class"].unique()):
        seg.append(("asset_class", lab, (df["asset_class"] == lab).to_numpy()))
    return seg


def part1(sig: SignalSet, pos_by_cost: Sequence[PE.Positions]) -> pd.DataFrame:
    df = sig.df
    segs = build_segments(df)
    tradable = pos_by_cost[0].ok
    declu = declustered_mask(df)
    idio = df["idio"].to_numpy()
    filt = {"tutti": np.ones(len(df), dtype=bool), "idiosincratici": idio}
    rows = []
    hi, cl = sig.mats["high"], sig.mats["close"]
    for ci, ((c, s), pos) in enumerate(zip(PE.COST_SCENARIOS, pos_by_cost)):
        for x in PE.X_TARGETS:
            for basis in BASES:
                reach = PE.reachability(hi, cl, pos, x, PE.REACH_HORIZONS, basis)
                for h in PE.REACH_HORIZONS:
                    v = reach[h]
                    for fname, fm in filt.items():
                        base = tradable & fm
                        for dim, lab, sm in segs + [("declustered", "overall", declu)]:
                            m = base & sm
                            nn = int(m.sum())
                            if nn == 0:
                                continue
                            kk = int((v & m).sum())
                            lo, up = PE.wilson(kk, nn)
                            rows.append((fname, dim, lab, c, s, x, basis, h, nn, kk, kk / nn, lo, up))
    cols = ["filter", "segment_dim", "segment", "c_eur", "s_bps", "x", "basis", "h", "n", "k", "p", "ci_lo", "ci_hi"]
    out = pd.DataFrame(rows, columns=cols)
    out["small_n"] = out["n"] < SMALL_N
    return out


# ── Part 2 ────────────────────────────────────────────────────────────────
def _monthly(pnl: np.ndarray, taken: np.ndarray, exit_ord: np.ndarray, month0: int, nmonths: int) -> np.ndarray:
    mo = exit_ord[taken].astype("datetime64[D]").astype("datetime64[M]").astype(int) - month0
    return np.bincount(mo, weights=pnl[taken], minlength=nmonths)[:nmonths]


def part2(sig: SignalSet, pos_by_cost: Sequence[PE.Positions], fx_entry: np.ndarray, fx_hist: Optional[pd.DataFrame],
          log: Callable[[str], None] = print) -> Tuple[pd.DataFrame, pd.DataFrame, Dict]:
    df = sig.df
    n = len(df)
    tradable = pos_by_cost[0].ok
    tid = pd.factorize(df["ticker"])[0]
    tk = df["ticker"].to_numpy().astype("U32")
    d_ord, dd, t0_pos = df["date_ord"].to_numpy(), df["dd"].to_numpy(), df["t0_pos"].to_numpy()
    blocks = PE.month_blocks(df["date"].to_numpy())
    boundary = float(np.median(d_ord[tradable]))
    half = np.where(d_ord < boundary, 1, 2)
    mo = df["date"].to_numpy().astype("datetime64[M]").astype(int)
    month0 = int(mo.min())
    nmonths = int(mo.max() - month0 + 1) + 2
    span_months = (df["date"].max() - df["date"].min()).days / 30.4375
    peak = df["peak"].to_numpy()
    o, hi, lo, cl, dv = (sig.mats[c] for c in ("open", "high", "low", "close", "dividend"))
    filt = {"tutti": np.ones(n, dtype=bool), "idiosincratici": df["idio"].to_numpy()}
    fwd = sig.fwd_dates.astype("datetime64[D]").astype(int)
    ccy = list(df["ccy_iso"])

    def run_policy(pol: PE.Policy, ci: int) -> Dict:
        pos = pos_by_cost[ci]
        res = PE.simulate(pol, o, hi, lo, cl, pos, peak)
        valid = tradable & (res.reason != PE.R_INVALID)
        xd = np.clip(res.exit_day, 1, fwd.shape[1])
        exit_ord = fwd[np.arange(n), xd - 1]
        with np.errstate(invalid="ignore"):
            r = pos.net_return(res.exit_px)
            pnl = pos.pnl_eur(res.exit_px)
        return dict(res=res, valid=valid, exit_ord=exit_ord, r=r, pnl=pnl)

    scalp: Dict[Tuple, Dict] = {}
    metrics_rows, paired_rows = [], []
    counts = {"r9_ignored": {}, "slot_busy": {}, "invalid": {}, "stale": {}}
    grid = PE.policy_grid()
    order = [p for p in grid if p.kind == "P_scalp"] + [p for p in grid if p.kind != "P_scalp"]
    for pi, pol in enumerate(order):
        for ci, (c, s) in enumerate(PE.COST_SCENARIOS):
            sim = run_policy(pol, ci)
            res, valid, exit_ord, r, pnl = sim["res"], sim["valid"], sim["exit_ord"], sim["r"], sim["pnl"]
            pos = pos_by_cost[ci]
            # sensitivities: dividends credited, FX at the exit date
            with np.errstate(invalid="ignore"):
                r_div = pos.net_return(res.exit_px + PE.cum_dividends(dv, res.exit_day))
                fx_exit = fx_asof(fx_hist, ccy, exit_ord.astype("datetime64[D]"),
                                  None if fx_hist is not None else {})
                pnl_fx = pos.pnl_eur(res.exit_px, fx_exit)
            for fname, fm in filt.items():
                cand = valid & fm
                keep = PE.one_position_per_ticker(tid, t0_pos, res.exit_day, cand)       # R9 (L1)
                taken, busy = PE.one_slot_portfolio(d_ord, dd, tk, exit_ord, cand)       # L2
                key = (pol.label, fname, ci)
                counts["r9_ignored"][key] = int(cand.sum() - keep.sum())
                counts["slot_busy"][key] = int(busy)
                counts["stale"][key] = int((res.stale & keep).sum())
                for level, sel in (("L1", keep), ("L2", taken)):
                    for scope, sm in (("full", np.ones(n, bool)), ("H1", half == 1), ("H2", half == 2)):
                        m = sel & sm
                        row = {"policy": pol.label, "kind": pol.kind, "h": pol.h, "x": pol.x, "a": pol.a, "f": pol.f,
                               "step": pol.step, "variant": pol.variant, "trail": pol.trail,
                               "stop_trigger": pol.stop_trigger, "filter": fname, "c_eur": c, "s_bps": s,
                               "level": level, "scope": scope}
                        met = PE.trade_metrics(r[m], pnl[m], res.exit_day[m], res.reason[m], pol.h)
                        row.update({k_: v for k_, v in met.items() if k_ not in ("hold_dist", "exit_reasons")})
                        row["hold_dist"] = json.dumps(met.get("hold_dist", {}))
                        for k_, v in met.get("exit_reasons", {}).items():
                            row[f"exit_{k_}"] = v
                        if level == "L2" and met["n"]:
                            span = span_months if scope == "full" else span_months / 2.0
                            row["trades_per_month"] = met["n"] / span
                            ordx = np.lexsort((d_ord[m], exit_ord[m]))
                            row["max_dd_eur"], row["max_dd_pct"] = PE.max_drawdown_sequential(pnl[m], ordx)
                        if scope == "full" and met["n"]:
                            row["mean_r_div"] = float(np.nanmean(r_div[m]))
                            row["ev_eur_fx_exit"] = float(np.nanmean(pnl_fx[m]))
                            row["n_stale_timeout"] = int(res.stale[m].sum())
                        metrics_rows.append(row)
                if pol.kind == "P_scalp":
                    scalp[(pol.x, fname, ci)] = {"keep": keep, "taken": taken, "r": r, "pnl": pnl,
                                                 "exit_ord": exit_ord}
                else:
                    for x in PE.X_TARGETS:
                        sc = scalp[(x, fname, ci)]
                        for level in ("L1", "L2"):
                            if level == "L1":
                                both = keep & sc["keep"]
                                d_pnl = pnl[both] - sc["pnl"][both]
                                d_hit = (r[both] >= x - PE.EPS).astype(float) - (sc["r"][both] >= x - PE.EPS)
                                bs = PE.block_bootstrap_mean(d_pnl, blocks[both])
                                bh = PE.block_bootstrap_mean(d_hit, blocks[both])
                                paired_rows.append({"policy": pol.label, "kind": pol.kind, "filter": fname,
                                                    "c_eur": c, "s_bps": s, "vs_scalp_x": x, "level": level,
                                                    "n_common": bs["n"], "n_blocks": bs["n_blocks"],
                                                    "d_ev_eur": bs["mean"], "d_ev_lo": bs["lo"], "d_ev_hi": bs["hi"],
                                                    "d_hit": bh["mean"], "d_hit_lo": bh["lo"], "d_hit_hi": bh["hi"]})
                            else:
                                mp = _monthly(pnl, taken, exit_ord, month0, nmonths)
                                ms = _monthly(sc["pnl"], sc["taken"], sc["exit_ord"], month0, nmonths)
                                bm = PE.block_bootstrap_mean(mp - ms, np.arange(nmonths))
                                nt, ns = int(taken.sum()), int(sc["taken"].sum())
                                paired_rows.append({"policy": pol.label, "kind": pol.kind, "filter": fname,
                                                    "c_eur": c, "s_bps": s, "vs_scalp_x": x, "level": level,
                                                    "n_common": nt, "n_scalp": ns,
                                                    "d_total_eur": float(pnl[taken].sum() - sc["pnl"][sc["taken"]].sum()),
                                                    "d_ev_per_trade": (float(pnl[taken].mean()) if nt else float("nan"))
                                                    - (float(sc["pnl"][sc["taken"]].mean()) if ns else float("nan")),
                                                    "d_monthly_eur": bm["mean"], "d_monthly_lo": bm["lo"],
                                                    "d_monthly_hi": bm["hi"], "n_blocks": bm["n_blocks"]})
        log(f"  policy {pi + 1}/{len(order)} {pol.label}")
    info = {"half_boundary": str(np.datetime64(int(boundary), "D")), "span_months": span_months,
            "counts": {k: {f"{a}|{b}|{c_}": v for (a, b, c_), v in d.items()} for k, d in counts.items()},
            "n_signals": n, "n_tradable": int(tradable.sum())}
    return pd.DataFrame(metrics_rows), pd.DataFrame(paired_rows), info


# ── sensitivity: constant FX ──────────────────────────────────────────────
def fx_constant_from(fx: Optional[pd.DataFrame]) -> Dict[str, float]:
    """EUR per 1 unit of ccy from the LAST value of the FX history (declared fallback, not point-in-time)."""
    out: Dict[str, float] = {}
    if fx is None:
        return out
    for c in ("USD", "GBP"):
        if c in fx.columns and fx[c].notna().any():
            out[c] = float(1.0 / fx[c].dropna().iloc[-1])
    return out


def fx_constant_sensitivity(sig: SignalSet, fx: Optional[pd.DataFrame], cost_index: int = 1) -> pd.DataFrame:
    """P0, P_scalp, and the first P1 / P2 / P3 policy re-run with ONE constant FX rate per currency (the last
    cached rate): shows how much the point-in-time conversion matters. L1, filter tutti, one cost scenario."""
    df = sig.df
    const = fx_constant_from(fx)
    c, s = PE.COST_SCENARIOS[cost_index]
    fx_c = fx_asof(None, list(df["ccy_iso"]), df["date"].values, const)
    pos_c, _ = positions_for(sig, fx_c, c, s)
    fx_h = fx_asof(fx, list(df["ccy_iso"]), df["date"].values)
    pos_h, _ = positions_for(sig, fx_h, c, s)
    o, hi, lo, cl = (sig.mats[k] for k in ("open", "high", "low", "close"))
    peak = df["peak"].to_numpy()
    grid = PE.policy_grid()
    pick = [p for p in grid if p.kind in ("P0", "P_scalp")]
    for kind in ("P1", "P2", "P3"):
        pick.append(next(p for p in grid if p.kind == kind))
    rows = []
    for pol in pick:
        for tag, pos in (("history", pos_h), ("constant", pos_c)):
            res = PE.simulate(pol, o, hi, lo, cl, pos, peak)
            valid = pos.ok & (res.reason != PE.R_INVALID)
            r, pnl = pos.net_return(res.exit_px), pos.pnl_eur(res.exit_px)
            m = PE.trade_metrics(r[valid], pnl[valid], res.exit_day[valid], res.reason[valid], pol.h)
            rows.append({"policy": pol.label, "fx": tag, "n": m.get("n", 0), "mean_r": m.get("mean_r"),
                         "ev_eur": m.get("ev_eur"), "pct_r_ge_05": m.get("pct_r_ge_05")})
    return pd.DataFrame(rows)


# ── report ────────────────────────────────────────────────────────────────
def _f(v, nd=3, pct=False):
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return "n/d"
    if pct:
        return f"{100.0 * v:.{max(nd - 1, 1)}f}%"
    return f"{v:.{nd}f}"


def md_table(df: pd.DataFrame, cols: Sequence[str], heads: Optional[Sequence[str]] = None,
             fmt: Optional[Mapping[str, Callable]] = None) -> str:
    fmt = fmt or {}
    heads = heads or cols
    out = ["| " + " | ".join(heads) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r.get(c)
            cells.append(fmt[c](v) if c in fmt else ("" if v is None or (isinstance(v, float) and not np.isfinite(v))
                                                      else str(v)))
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def _top(m: pd.DataFrame, level: str, ci: int, key: str, n: int = 5) -> pd.DataFrame:
    c, s = PE.COST_SCENARIOS[ci]
    d = m[(m["level"] == level) & (m["scope"] == "full") & (m["c_eur"] == c) & (m["s_bps"] == s) &
          (m["n"] >= SMALL_N)]
    return d.sort_values([key, "n"], ascending=[False, False]).head(n)


def render_report(info: Dict, p1: pd.DataFrame, m2: pd.DataFrame, pr: pd.DataFrame, sens: pd.DataFrame,
                  counts: Dict) -> str:
    L: List[str] = []
    A = L.append
    p0_label = next(p.label for p in PE.policy_grid() if p.kind == "P0")
    n_p1 = int(len(p1))
    n_p2_cfg = int(((m2["level"] == "L1") & (m2["scope"] == "full")).sum())
    n_p2_rows = int(len(m2))
    A("# ETF Peak-Recovery — uscite progressive e raggiungibilità delle soglie nette (esplorazione)")
    A("")
    A(f"**Numero totale di configurazioni esaminate: {n_p1 + n_p2_cfg}** — Parte 1: {n_p1} celle (filtro × segmento × "
      f"costo × soglia × base × orizzonte, N > 0); Parte 2: {n_p2_cfg} configurazioni (policy × filtro × costo) "
      f"valutate a due livelli (L1, L2) e su tre ambiti (intero, metà 1, metà 2), cioè {n_p2_rows} righe di metriche; "
      f"confronti appaiati con `P_scalp`: {len(pr)} righe. Tutte esplorative, in-sample, **nessun verdetto**. "
      f"K cumulativo del filone Peak-Recovery prima di questa prova: 1.835 (mappa precedente, altro pannello); "
      f"questa prova ne aggiunge {n_p1 + n_p2_cfg}.")
    A("")
    A("Ramo `claude/gracious-mccarthy-luybfy`. Motore `etf_scanner/progressive_exit.py`, driver "
      "`etf_scanner/study_progressive_exit.py`, registro `docs/research/etf_peak_recovery/registry.jsonl` (righe "
      "`etf_peak_recovery.progressive_exit.*`). Artefatti in `docs/research/etf_peak_recovery/progressive_exit/`.")
    A("")
    A("## 0. Dati, segnali e convenzioni")
    A("")
    ex = info["excluded"]
    A(f"- Finestra: segnali dal {SIGNAL_FIRST}, ultimo `t0` tale che `t0 + 20 sedute ≤ 2026-07-31` (R8); nessuna barra "
      f"dal 2026-08-01 è richiesta o conservata (guardia `study_daily.window_guard` + `holdout_guard`, asserzione "
      f"esplicita su ogni serie caricata, FX incluso: {info['assertions']} serie verificate).")
    A(f"- Universo: {info['n_listings']} listino con barre su {info['n_requested']} richiesti "
      f"(`universe_1000.csv`, composizione = quella di oggi: **survivorship bias**, i fondi chiusi non ci sono).")
    A(f"- Segnali ammessi (definizione «scanner»: k=3, dd ≥ 4 %, trend regolare a t0−3, vicino al minimo): "
      f"**{info['n_signals']}**; scartati per taglio R8 `t0 + 20 > 2026-07-31`: {ex['cutoff']}; scartati dal filtro "
      f"scanner (trend/range): {ex['not_scanner']}.")
    A(f"- Non operabili (esclusi, per scenario di costo identici): N = 0 (prezzo > 700 €): {info['n_zero_shares']}; "
      f"valuta/FX non disponibile: {info['n_fx_unavailable']}; operabili: **{info['n_tradable']}**.")
    A(f"- Idiosincratico (benchmark SWDA.MI / SPY, calo k-sedute < 2 %): sì {info['n_idio_yes']}, no "
      f"{info['n_idio_no']}, non valutabile {info['n_idio_unknown']} (contato come non idiosincratico).")
    A(f"- Per valuta: {info['by_ccy']}. FX: storico {', '.join(f'{k} {v}' for k, v in info['fx'].items()) or 'assente'} "
      f"(ultima chiusura FX ≤ t0, mai più vecchia di {FX_MAX_STALE_DAYS} giorni).")
    A(f"- R9 (una posizione per ticker, L1) ignora, nel caso `P0`, `tutti`, c = 1 €: "
      f"{counts.get('r9_p0', 'n/d')} segnali; L2 salta per slot occupato: {counts.get('busy_p0', 'n/d')}.")
    A("- Convenzioni: ingresso = chiusura grezza di `t0`; prezzi scanner già in unità principale ISO (GBX → GBP, "
      "`scale_factor` verificato sui test con prezzi nativi in pence); costi via `sizing.py` (c = commissione per "
      "ordine, s = spread andata/ritorno in bps); R1–R10 della richiesta; stop iniziale −3 % sulla chiusura; "
      "orizzonte `H = 20` (P0, P_scalp, P1); `H_max ∈ {15, 20}` (P2, P3).")
    A("")
    A("**Limitazioni dichiarate.** (i) Survivorship bias. (ii) Convenzione `auto_adjust`: il prezzo grezzo è corretto "
      "per gli split ma non per i dividendi; le uscite usano il prezzo grezzo, i dividendi sono riportati come "
      "sensibilità (`mean_r_div`). (iii) FX durante la detenzione: i rendimenti netti usano il tasso a `t0` per "
      "ingresso e uscita; la sensibilità `ev_eur_fx_exit` converte l'uscita al tasso della data di uscita. "
      "(iv) L'ordine intrabarra è ignoto: se una barra tocca stop intraday e target, vince lo stop (R5), conservativo. "
      "(v) Il prezzo pre-close live ≠ chiusura di `t0`. (vi) Le policy P1/P2/P3 sono scelte in-sample sullo stesso "
      "campione su cui sono confrontate: nessuna ha un'ipotesi pre-registrata di direzione. (vii) I segnali dello "
      "stesso giorno sono correlati (crolli di mercato): gli intervalli Wilson della Parte 1 trattano i segnali come "
      "indipendenti e sono quindi **troppo stretti**; la riga `declustered` (nessun segnale precedente dello stesso "
      "ticker nelle 10 sedute) mitiga solo la dipendenza seriale, non quella di mercato; gli intervalli bootstrap "
      "della Parte 2 ricampionano per mese di calendario. (viii) Qualità dei dati Yahoo (`bars.normalize_daily` sul download "
      f"grezzo): {info.get('norm', {})}; le barre piatte / a volume 0 e le discrepanze fra listino della stessa ISIN "
      "sono azzerate al caricamento (`study_hitting_time.guard_panels`); una barra mancante dentro la detenzione "
      "non attiva stop né target (timeout sull'ultima chiusura valida, colonna `n_stale_timeout`). (ix) I rendimenti "
      "peggiori (−29 % su `VRP` il 2020-03-16 con stop −3 %) sono gap reali di marzo 2020 su ETF di preferred, non "
      "errori di dato: lo stop sulla chiusura non limita la perdita.")
    A("")
    # Part 1
    A("## 1. Parte 1 — raggiungibilità delle soglie nette")
    A("")
    A("Probabilità che il prezzo-livello `L(x) = P_raw (1 + x + C/I)` (rendimento netto ≥ x) sia raggiunto entro `h` "
      "sedute **prima** dello stop −3 % sulla chiusura; base `high` (High ≥ L) e `close` (Close ≥ L). Intervalli Wilson "
      "95 %. `*` = N < 30.")
    A("")
    for x, thr in ((0.005, 0.90), (0.010, 0.75)):
        d = p1[(p1["x"] == x) & (p1["p"] >= thr)].sort_values(["p", "n"], ascending=[False, False])
        n_all, n_ok = len(d), int((~d["small_n"]).sum())
        tot = int(((p1["x"] == x)).sum())
        A(f"### x = +{100 * x:.1f} % netto: celle con p ≥ {thr:.2f}")
        A("")
        A(f"Celle esaminate per questa soglia: {tot}; con p ≥ {thr:.2f}: **{n_all}** (di cui N ≥ 30: {n_ok}, "
          f"N < 30: {n_all - n_ok}). Elenco completo in `part1_cells.csv`; qui le prime 40 per p.")
        A("")
        if n_all:
            t = d.head(40).copy()
            t["N"] = [f"{n}{'*' if sm else ''}" for n, sm in zip(t["n"], t["small_n"])]
            t["costo"] = [f"{c:g}€/{s:g}bp" for c, s in zip(t["c_eur"], t["s_bps"])]
            A(md_table(t, ["filter", "segment_dim", "segment", "costo", "basis", "h", "N", "k", "p", "ci_lo", "ci_hi"],
                       ["filtro", "dim", "segmento", "costo", "base", "h", "N", "k", "p", "IC lo", "IC hi"],
                       {"p": _f, "ci_lo": _f, "ci_hi": _f}))
        A("")
        d30 = p1[(p1["x"] == x) & (p1["n"] >= SMALL_N)].sort_values(["p", "n"], ascending=[False, False]).head(10)
        A(f"Top-10 per p con N ≥ 30 (x = +{100 * x:.1f} %), su {int(((p1['x'] == x) & (p1['n'] >= SMALL_N)).sum())} celle "
          f"con N ≥ 30:")
        A("")
        d30 = d30.assign(costo=[f"{c:g}€/{s:g}bp" for c, s in zip(d30["c_eur"], d30["s_bps"])])
        A(md_table(d30, ["filter", "segment_dim", "segment", "costo", "basis", "h", "n", "k", "p", "ci_lo", "ci_hi"],
                   ["filtro", "dim", "segmento", "costo", "base", "h", "N", "k", "p", "IC lo", "IC hi"],
                   {"p": _f, "ci_lo": _f, "ci_hi": _f}))
        A("")
    ov = p1[(p1["segment_dim"] == "overall") & (p1["filter"] == "tutti") & (p1["c_eur"] == 1.0)]
    A("### Quadro d'insieme (tutti i segnali operabili, c = 1 €, s = 10 bp)")
    A("")
    piv = ov.assign(cell=lambda d: d["basis"] + " h=" + d["h"].astype(str)).pivot_table(
        index="cell", columns="x", values="p", aggfunc="first")
    piv.columns = [f"x=+{100 * c:.1f}%" for c in piv.columns]
    piv = piv.reset_index()
    A(md_table(piv, list(piv.columns), list(piv.columns), {c: _f for c in piv.columns if c != "cell"}))
    A("")
    # Part 2
    A("## 2. Parte 2 — policy di uscita, al netto dei costi")
    A("")
    A("Policy: `P0` (TP a `P_peak (1−0,5 %)`, stop −3 % close, timeout H), `P_scalp(x)` (TP a `L(x)`), `P1` (pavimento "
      "a lock `a`, `f`), `P2` (cricchetto a gradini, varianti A/B, stop su close o minimo intraday), `P3` (trailing sulla "
      "chiusura). L1 = per trade (R9), L2 = portafoglio a una posizione, 700 € fissi. Metriche complete per ogni "
      "configurazione in `part2_metrics.csv`.")
    A("")
    cols = ["policy", "filter", "n", "pct_r_ge_05", "mean_r", "median_r", "p10", "p90", "ev_eur", "profit_factor",
            "hold_mean", "worst_r"]
    heads = ["policy", "filtro", "N", "%r≥0,5%", "r medio", "r mediano", "P10", "P90", "EV €", "PF", "giorni", "peggiore"]
    fmt = {"pct_r_ge_05": lambda v: _f(v, 3, True), "mean_r": lambda v: _f(v, 4, True),
           "median_r": lambda v: _f(v, 4, True), "p10": lambda v: _f(v, 4, True), "p90": lambda v: _f(v, 4, True),
           "ev_eur": lambda v: _f(v, 3), "profit_factor": lambda v: _f(v, 2), "hold_mean": lambda v: _f(v, 1),
           "worst_r": lambda v: _f(v, 4, True)}
    for level in ("L1", "L2"):
        for ci, (c, s) in enumerate(PE.COST_SCENARIOS):
            A(f"### {level} — costi c = {c:g} €, s = {s:g} bp")
            A("")
            base = m2[(m2["level"] == level) & (m2["scope"] == "full") & (m2["c_eur"] == c) & (m2["s_bps"] == s)]
            A("Riferimenti (`P_scalp`, `P0`), filtro `tutti`:")
            A("")
            ref = base[(base["kind"].isin(["P_scalp", "P0"])) & (base["filter"] == "tutti")]
            A(md_table(ref, cols, heads, fmt))
            A("")
            for key, lab in (("pct_r_ge_05", "tasso netto r ≥ +0,5 %"), ("ev_eur", "EV netto € su 700 €")):
                t = _top(m2, level, ci, key)
                A(f"Prime 5 per {lab} (N ≥ 30; configurazioni con N ≥ 30 su {int((base['n'] >= SMALL_N).sum())}):")
                A("")
                A(md_table(t, cols, heads, fmt))
                A("")
        A("")
    A("### Confronti appaiati con `P_scalp(x)` (stessi segnali, bootstrap a blocchi per mese)")
    A("")
    A("Per ciascun filtro, le prime 5 policy per EV € a L1 (costo 1 €, 10 bp) contro `P_scalp(x)` di pari x. L1: "
      "differenza media di EV per trade € e della frequenza r ≥ x sui segnali comuni (IC 95 % bootstrap, blocchi = "
      "mese del segnale). L2: differenza del totale € e dell'EV per trade del portafoglio a un posto, e media mensile "
      "della differenza con IC bootstrap sui mesi di calendario. Tabella completa: `part2_paired.csv`.")
    A("")
    scalp_lab = next(p.label for p in PE.policy_grid() if p.kind == "P_scalp")
    for fname in FILTERS:
        top_f = (m2[(m2["level"] == "L1") & (m2["scope"] == "full") & (m2["c_eur"] == 1.0) & (m2["filter"] == fname) &
                    (m2["n"] >= SMALL_N) & (m2["kind"] != "P_scalp")]
                 .sort_values("ev_eur", ascending=False).head(5)["policy"].tolist())
        A(f"**Filtro `{fname}` — L1**")
        A("")
        sub = pr[(pr["policy"].isin(top_f)) & (pr["level"] == "L1") & (pr["c_eur"] == 1.0) & (pr["filter"] == fname)]
        sub = sub.assign(x=[f"+{100 * v:.1f}%" for v in sub["vs_scalp_x"]])
        A(md_table(sub, ["policy", "x", "n_common", "n_blocks", "d_ev_eur", "d_ev_lo", "d_ev_hi", "d_hit", "d_hit_lo",
                         "d_hit_hi"],
                   ["policy", "vs P_scalp(x)", "N", "blocchi", "ΔEV €", "lo", "hi", "Δ%≥x", "lo", "hi"],
                   {"d_ev_eur": _f, "d_ev_lo": _f, "d_ev_hi": _f, "d_hit": lambda v: _f(v, 3),
                    "d_hit_lo": lambda v: _f(v, 3), "d_hit_hi": lambda v: _f(v, 3)}))
        A("")
        A(f"**Filtro `{fname}` — L2**")
        A("")
        sub = pr[(pr["policy"].isin(top_f)) & (pr["level"] == "L2") & (pr["c_eur"] == 1.0) & (pr["filter"] == fname)]
        sub = sub.assign(x=[f"+{100 * v:.1f}%" for v in sub["vs_scalp_x"]])
        A(md_table(sub, ["policy", "x", "n_common", "n_scalp", "d_total_eur", "d_ev_per_trade", "d_monthly_eur",
                         "d_monthly_lo", "d_monthly_hi"],
                   ["policy", "vs P_scalp(x)", "N policy", "N scalp", "Δ totale €", "Δ EV/trade €", "Δ €/mese", "lo",
                    "hi"], {"n_common": lambda v: str(int(v)), "n_scalp": lambda v: str(int(v)),
                            **{k: _f for k in ("d_total_eur", "d_ev_per_trade", "d_monthly_eur", "d_monthly_lo",
                                               "d_monthly_hi")}}))
        A("")
    A("### Stabilità: due metà cronologiche (confine = mediana delle date dei segnali operabili: "
      f"{info['half_boundary']})")
    A("")
    A("L1, costo 1 €, 10 bp; per filtro le prime 5 policy per EV € più `P0` e `P_scalp(0,5 %)`. EV € per trade e % r ≥ "
      "+0,5 % in ciascuna metà.")
    A("")
    for fname in FILTERS:
        top_f = (m2[(m2["level"] == "L1") & (m2["scope"] == "full") & (m2["c_eur"] == 1.0) & (m2["filter"] == fname) &
                    (m2["n"] >= SMALL_N) & (m2["kind"] != "P_scalp")]
                 .sort_values("ev_eur", ascending=False).head(5)["policy"].tolist())
        h = m2[(m2["level"] == "L1") & (m2["c_eur"] == 1.0) & (m2["filter"] == fname) &
               (m2["policy"].isin(top_f + [p0_label, scalp_lab]))]
        piv = h.pivot_table(index="policy", columns="scope", values=["n", "ev_eur", "pct_r_ge_05", "mean_r"],
                            aggfunc="first")
        piv.columns = [f"{a_}_{b_}" for a_, b_ in piv.columns]
        piv = piv.reset_index()
        cc = ["policy", "n_H1", "n_H2", "ev_eur_H1", "ev_eur_H2", "ev_eur_full", "mean_r_H1", "mean_r_H2",
              "pct_r_ge_05_H1", "pct_r_ge_05_H2"]
        cc = [c for c in cc if c in piv.columns]
        A(f"Filtro `{fname}`:")
        A("")
        A(md_table(piv, cc, cc, {c: (lambda v: _f(v, 3)) for c in cc if c != "policy" and not c.startswith("n_")}))
        A("")
    A("### Segmenti (Parte 1; tutti i segnali operabili, c = 1 €, 10 bp, base High, h = 5)")
    A("")
    sg = p1[(p1["filter"] == "tutti") & (p1["c_eur"] == 1.0) & (p1["basis"] == "high") & (p1["h"] == 5)]
    for x in (0.005, 0.010):
        t = sg[sg["x"] == x].copy()
        A(f"x = +{100 * x:.1f} % netto (`*` = N < 30):")
        A("")
        t["N"] = [f"{n}{'*' if sm else ''}" for n, sm in zip(t["n"], t["small_n"])]
        A(md_table(t, ["segment_dim", "segment", "N", "k", "p", "ci_lo", "ci_hi"],
                   ["dim", "segmento", "N", "k", "p", "IC lo", "IC hi"], {"p": _f, "ci_lo": _f, "ci_hi": _f}))
        A("")
    A("### Sensibilità")
    A("")
    A("FX costante (ultimo tasso, c = 1 €, filtro `tutti`, L1) contro FX point-in-time:")
    A("")
    if len(sens):
        A(md_table(sens, ["policy", "fx", "n", "mean_r", "ev_eur", "pct_r_ge_05"], None,
                   {"mean_r": lambda v: _f(v, 4, True), "ev_eur": _f, "pct_r_ge_05": lambda v: _f(v, 3, True)}))
    else:
        A("non calcolata")
    A("")
    A("Dividendi accreditati all'uscita (`r div`) e conversione FX alla data di uscita (`EV € FX uscita`) per le "
      "prime 5 policy per EV € di ciascun filtro (L1, 1 €, 10 bp):")
    A("")
    for fname in FILTERS:
        t = (m2[(m2["level"] == "L1") & (m2["scope"] == "full") & (m2["c_eur"] == 1.0) & (m2["filter"] == fname) &
                (m2["n"] >= SMALL_N)].sort_values("ev_eur", ascending=False).head(5))
        A(f"Filtro `{fname}`:")
        A("")
        A(md_table(t, ["policy", "n", "mean_r", "mean_r_div", "ev_eur", "ev_eur_fx_exit", "n_stale_timeout"],
                   ["policy", "N", "r medio", "r div", "EV €", "EV € FX uscita", "timeout su barra mancante"],
                   {"mean_r": lambda v: _f(v, 4, True), "mean_r_div": lambda v: _f(v, 4, True), "ev_eur": _f,
                    "ev_eur_fx_exit": _f, "n_stale_timeout": lambda v: str(int(v))}))
        A("")
    A("## 3. Lettura descrittiva")
    A("")
    A(info.get("reading", "(da compilare dopo la lettura delle tabelle)"))
    A("")
    return "\n".join(L)


# ── run ───────────────────────────────────────────────────────────────────
def _coverage(raw: Mapping[str, pd.DataFrame], sig: SignalSet, uni: pd.DataFrame) -> pd.DataFrame:
    cnt = sig.df.groupby("ticker").size()
    rows = []
    for t in uni["ticker"]:
        f = raw.get(t)
        if f is None:
            rows.append({"ticker": t, "rows": 0, "valid_closes": 0, "first": "", "last": "", "signals": 0})
            continue
        vc = f["close"].dropna()
        rows.append({"ticker": t, "rows": len(f), "valid_closes": int(len(vc)),
                     "first": str(vc.index.min().date()) if len(vc) else "",
                     "last": str(vc.index.max().date()) if len(vc) else "", "signals": int(cnt.get(t, 0))})
    return pd.DataFrame(rows)


def run(fetch_missing: bool = False, cache: Optional[Path] = None, out: Path = OUT, report: Path = REPORT,
        registry_path: Path = REGISTRY, log: Callable[[str], None] = print, write_registry: bool = True) -> Dict:
    check_hashes(registry_path)
    cache = Path(cache or cache_dir())
    if not (cache / "MANIFEST.json").exists():
        if not fetch_missing:
            raise SystemExit(f"no cache at {cache}: run with --fetch-missing (network) or build it with `fetch`")
        fetch(cache, log=log)
    raw, adj, fx, uni, man = load_cache(cache)
    n_assert = len(raw) + len(adj) + 1
    uni_g = uni.drop_duplicates("ticker")
    raw, adj, _ = SH.guard_panels(raw, adj, uni_g)
    PE.assert_frames_before_cutoff({**{f"guarded {t}": f for t, f in raw.items()}}, "guarded")
    log("building signals ...")
    sig = build_signals(raw, adj, uni_g)
    df = sig.df
    fx_entry = fx_asof(fx, list(df["ccy_iso"]), df["date"].values)
    pos_by_cost, notes0 = [], None
    for c, s in PE.COST_SCENARIOS:
        pos, notes = positions_for(sig, fx_entry, c, s)
        pos_by_cost.append(pos)
        notes0 = notes0 or notes
    nts = pd.Series(notes0)
    info = {"excluded": sig.excluded, "assertions": n_assert, "n_listings": sig.excluded["listings"],
            "n_requested": man["requested"], "n_signals": len(df), "n_tradable": int(pos_by_cost[0].ok.sum()),
            "n_zero_shares": int((nts == "price_gt_capital").sum()),
            "n_fx_unavailable": int(nts.isin(["fx_unavailable", "currency_unknown"]).sum()),
            "n_idio_yes": int(df["idio"].sum()), "n_idio_no": int((df["idio_known"] & ~df["idio"]).sum()),
            "n_idio_unknown": int((~df["idio_known"]).sum()),
            "by_ccy": ", ".join(f"{k} {v}" for k, v in df["currency"].value_counts().items()),
            "fx": {c: f"{man['fx'][c]['first']}→{man['fx'][c]['last']}" for c in man["fx"]}}
    log(f"signals {len(df)}, tradable {info['n_tradable']}; part 1 ...")
    p1 = part1(sig, pos_by_cost)
    log(f"part 1: {len(p1)} cells; part 2 ...")
    m2, pr, i2 = part2(sig, pos_by_cost, fx_entry, fx, log)
    info["half_boundary"] = i2["half_boundary"]
    sens = fx_constant_sensitivity(sig, fx)
    c0 = i2["counts"]
    p0 = next(p.label for p in PE.policy_grid() if p.kind == "P0")
    counts = {"r9_p0": c0["r9_ignored"].get(f"{p0}|tutti|1"), "busy_p0": c0["slot_busy"].get(f"{p0}|tutti|1")}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rf = out / "READING.md"
    info["reading"] = rf.read_text(encoding="utf-8").strip() if rf.exists() else "(non compilata)"
    info["norm"] = man.get("normalisation_totals", {})
    df.drop(columns=["date_ord"]).to_csv(out / "signals.csv", index=False)
    p1.to_csv(out / "part1_cells.csv", index=False)
    m2.to_csv(out / "part2_metrics.csv", index=False)
    pr.to_csv(out / "part2_paired.csv", index=False)
    sens.to_csv(out / "sensitivity_fx_constant.csv", index=False)
    _coverage(raw, sig, uni_g).to_csv(out / "coverage.csv", index=False)
    summary = {"study": STUDY, "info": {k: v for k, v in info.items() if k != "reading"}, "part2_info": i2,
               "n_cells_part1": int(len(p1)), "n_configs_part2": int(((m2["level"] == "L1") & (m2["scope"] == "full")).sum()),
               "n_rows_part2": int(len(m2)), "n_rows_paired": int(len(pr)), "cache_manifest_sha256":
               SD.sha256_file(cache / "MANIFEST.json")}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render_report(info, p1, m2, pr, sens, counts), encoding="utf-8")
    if write_registry:
        registry.append_trial(
            f"{STUDY}.run", label="exploratory", config={"sha256": code_hashes(), "grid": grid_declaration()},
            dataset_window={"request": list(REQUEST), "cutoff": SD.cutoff_date().isoformat()},
            metrics={"n_signals": len(df), "n_tradable": info["n_tradable"], "cells_part1": summary["n_cells_part1"],
                     "configs_part2": summary["n_configs_part2"], "rows_part2": summary["n_rows_part2"],
                     "paired_rows": summary["n_rows_paired"],
                     "artifacts": {f.name: SD.sha256_file(f) for f in sorted(out.glob("*")) if f.is_file()},
                     "cache_manifest_sha256": summary["cache_manifest_sha256"]},
            note="Run of the exploratory study; descriptive, no pass / fail.", path=registry_path)
    return {"info": info, "p1": p1, "m2": m2, "pr": pr, "sens": sens, "summary": summary}


def status(registry_path: Path = REGISTRY) -> None:
    for suf in ("plan", "amend", "fetch", "run"):
        ls = _lines(registry_path, suf)
        print(f"{STUDY}.{suf}: {len(ls)} line(s)")
    print("cache:", cache_dir(), "exists" if (cache_dir() / "MANIFEST.json").exists() else "missing")


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="etf_scanner.study_progressive_exit", description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    a = sub.add_parser("amend")
    a.add_argument("--note", required=True)
    sub.add_parser("fetch")
    r = sub.add_parser("run")
    r.add_argument("--fetch-missing", action="store_true",
                   help="download the cache (Yahoo, cut at <= 2026-07-31) when it does not exist")
    sub.add_parser("status")
    ns = ap.parse_args(argv)
    if ns.cmd == "plan":
        print(json.dumps(write_plan()["entry_hash"]))
    elif ns.cmd == "amend":
        print(json.dumps(write_amend(ns.note)["entry_hash"]))
    elif ns.cmd == "fetch":
        check_hashes()
        man = fetch()
        registry.append_trial(f"{STUDY}.fetch", label="exploratory", config={"sha256": code_hashes()},
                              dataset_window={"request": list(REQUEST), "cutoff": SD.cutoff_date().isoformat()},
                              metrics={"requested": man["requested"], "have": man["have"], "fx": man["fx"],
                                       "files": man["files"]}, note="Cache frozen; every row < 2026-08-01.",
                              path=REGISTRY)
        print(f"fetched {man['have']}/{man['requested']} listings")
    elif ns.cmd == "run":
        run(fetch_missing=ns.fetch_missing)
    else:
        status()
    return 0


if __name__ == "__main__":
    sys.exit(main())
