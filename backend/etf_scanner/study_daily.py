"""
etf_scanner/study_daily.py — the daily ETF rebound calibration (pre-registered in study_rules.py).
================================================================================
Commands (from backend/):
  ../venv/bin/python -m etf_scanner.study_daily prereg        line 1 of the study registry (once; no data read)
  ../venv/bin/python -m etf_scanner.study_daily amend --note "..."   logs new file hashes (before the data they touch)
  ../venv/bin/python -m etf_scanner.study_daily freeze        downloads the panels (network), builds the universe,
                                                              counts events (no return), writes the freeze line
  ../venv/bin/python -m etf_scanner.study_daily run           frozen panels only: outcomes, statistics, tables,
                                                              calibration + decision lines
Registry: docs/research/etf_rebound/registry.jsonl (research.registry, hash-chained, append-only).
Results:  docs/research/etf_rebound/results/ (calibration.json, events.csv, frequency.csv, tables.md).
Panels:   $ETF_REBOUND_DATA or backend/data/etf_scanner/etf_rebound_v1/ (git-ignored; delivered to quantdesk-data).

Every command refuses to run when a hashed file (study_rules, the code, the catalogue) differs from the hashes of
line 1 or of the latest amendment. Every Yahoo request window and the last exit date go through
research.holdout_guard.assert_development_only (explicit windows: dev up to 2026-07-31, holdout from 2026-08-01);
any row dated on/after the cutoff raises crypto.holdout.HoldoutViolation (never caught here).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

from crypto.holdout import HoldoutViolation, holdout_start
from research import holdout_guard, registry

from . import signals as S
from . import study_rules as R
from . import universe as U
from . import venues as V

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DOCS = REPO / "docs" / "research" / "etf_rebound"
REGISTRY = DOCS / "registry.jsonl"
RESULTS = DOCS / "results"
HASHED = ("etf_scanner/study_rules.py", "etf_scanner/signals.py", "etf_scanner/bars.py", "etf_scanner/venues.py",
          "etf_scanner/universe.py", "etf_scanner/study_daily.py", "etf_scanner/data/etf_catalogue.csv")
RAW_FILE, ADJ_FILE = "daily_raw.csv.gz", "daily_adjusted.csv.gz"
GZ = {"method": "gzip", "compresslevel": 9, "mtime": 0}
BIG_SIGNIFICANCE = 0.10
_OUT_COLS = [f"{p}{e}_{h}" for h in R.OUTCOMES["horizons"] for e, p in (("oc", ""), ("lc", ""), ("oc", "touch_"))]
EVENT_COLUMNS = ["population", "definition", "ticker", "isin", "venue", "asset_group", "session", "dd", "z",
                 "confirmed", *_OUT_COLS, "trend_regular"]
BASE_COLUMNS = [*_OUT_COLS, "session", "population", "definition", "ticker"]


def data_dir() -> Path:
    return Path(os.environ.get("ETF_REBOUND_DATA") or (BACKEND / "data" / "etf_scanner" / "etf_rebound_v1"))


# ── guards ────────────────────────────────────────────────────────────────
def cutoff_date() -> date:
    return min(R.CUTOFF, holdout_start())


def guard_windows() -> holdout_guard.Windows:
    start = date.fromisoformat(R.WINDOWS["price_request"][0])
    cut = cutoff_date()
    return holdout_guard.Windows(safe_start=start, dev_from=start, dev_to=cut - timedelta(days=1),
                                 holdout_from=cut, holdout_to=date(2099, 12, 31), source="etf_scanner.study_rules")


def window_guard(start: date, end_inclusive: date) -> None:
    holdout_guard.assert_development_only(start, end_inclusive, what="etf_rebound window", windows=guard_windows())


def assert_rows_clean(days: Iterable, what: str) -> None:
    limit = pd.Timestamp(cutoff_date())
    for d in days:
        if pd.Timestamp(d) >= limit:
            raise HoldoutViolation(f"{what}: row dated {pd.Timestamp(d).date()} is on/after the cutoff {limit.date()}")


# ── hashes and registry lines ─────────────────────────────────────────────
def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def code_hashes() -> Dict[str, str]:
    return {f: sha256_file(BACKEND / f) for f in HASHED}


def _lines(path: Path, study_suffix: str) -> List[Dict]:
    return [e for e in registry.read_trials(path) if e["study"] == f"{R.STUDY}.{study_suffix}"]


def expected_hashes(path: Path = REGISTRY) -> Dict[str, str]:
    pre = _lines(path, "prereg")
    if not pre:
        raise SystemExit(f"{path}: no pre-registration line; run `prereg` first")
    exp = dict(pre[0]["config"]["sha256"])
    for a in _lines(path, "amendment"):
        exp.update(a["config"]["sha256"])
    return exp


def check_hashes(path: Path = REGISTRY) -> None:
    registry.verify(path)
    exp, cur = expected_hashes(path), code_hashes()
    bad = [f for f in HASHED if exp.get(f) != cur[f]]
    if bad:
        raise SystemExit(f"hashed files differ from the registry (log an amendment first): {bad}")


def write_prereg(path: Path = REGISTRY) -> Dict:
    if path.exists() and path.read_text(encoding="utf-8").strip():
        raise SystemExit(f"{path} already has lines: the pre-registration is written once")
    e = registry.append_trial(
        f"{R.STUDY}.prereg", label="confirmatory",
        config={"prereg": R.PREREG, "sha256": code_hashes()},
        dataset_window={"price_request": R.WINDOWS["price_request"], "cutoff": R.CUTOFF.isoformat(),
                        "effective_cutoff": cutoff_date().isoformat()},
        metrics={"prices_read": False, "returns_computed": False},
        note="Line 1: pre-registration (rules, code and catalogue hashed) written before any price of the study "
             "is downloaded; copy pushed to quantdesk-data etf_rebound_v1/PREREG.json.",
        path=path)
    (path.parent / "PREREG.json").write_text(json.dumps(e, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return e


def write_amendment(note: str, path: Path = REGISTRY) -> Dict:
    expected_hashes(path)
    cur = code_hashes()
    return registry.append_trial(f"{R.STUDY}.amendment", label="exploratory", config={"sha256": cur},
                                 metrics={"changed": [f for f in HASHED if expected_hashes(path).get(f) != cur[f]]},
                                 note=note, path=path)


# ── panels ────────────────────────────────────────────────────────────────
def frames_to_long(frames: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    parts = []
    for t, df in frames.items():
        d = df.copy()
        d.insert(0, "ticker", t)
        d.index = d.index.strftime("%Y-%m-%d")
        d.index.name = "session"
        parts.append(d.reset_index())
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def long_to_frames(df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    out = {}
    for t, g in df.groupby("ticker", sort=False):
        f = g.drop(columns=["ticker"]).copy()
        f.index = pd.DatetimeIndex(pd.to_datetime(f.pop("session")), name="session").as_unit("ns")
        for c in ("stale", "open_ok"):
            if c in f.columns:
                f[c] = f[c].astype(str).str.lower().eq("true")
        out[t] = f
    return out


def liquidity(frames: Mapping[str, pd.DataFrame], sessions: int = 250) -> Dict[str, float]:
    out = {}
    for t, f in frames.items():
        tv = (f["close"] * f["volume"]).dropna().iloc[-sessions:]
        out[t] = float(tv.median()) if len(tv) else float("nan")
    return out


def first_valid(frames: Mapping[str, pd.DataFrame]) -> Dict[str, str]:
    return {t: f["close"].first_valid_index().date().isoformat() for t, f in frames.items()
            if f["close"].first_valid_index() is not None}


# ── events and outcomes (pure given the panels) ───────────────────────────
def signal_bounds(venue: V.Venue) -> Tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp]:
    """(first signal session, last signal session, last exit session) of a venue: the last signal t is
    the session whose t + H_MAX is the venue's last session before the cutoff."""
    first = pd.Timestamp(R.WINDOWS["signal_first"])
    cut = pd.Timestamp(cutoff_date())
    sess = V.sessions(venue, "2026-01-01", cut - pd.Timedelta(days=1))
    return first, sess[-1 - R.H_MAX], sess[-1]


def definition_frame(raw: pd.DataFrame, d: Mapping) -> pd.DataFrame:
    f = S.flex_frame(raw["close"], d["k"], raw["dividend"], pct=d.get("threshold", S.FLEX_PCT),
                     z_star=d.get("z_star"))
    f["trigger"] = f["fire_pct"] if d["rule"] == "pct" else f["fire_sig"]
    f["evaluable"] = f["dd"].notna() & (f["z"].notna() if d["rule"] == "sig" else True)
    return f


def outcomes(raw: pd.DataFrame, horizons=(1, 2, 3), thr: float = 0.005) -> pd.DataFrame:
    """Per session t: R_h for the oc / lc entries, the exceed and touch flags (NaN when not evaluable)."""
    o1, l1 = raw["open"].shift(-1), raw["low"].shift(-1)
    ok1 = pd.Series(raw["open_ok"].to_numpy(dtype=bool), index=raw.index).shift(-1, fill_value=False)
    ok1 &= o1 > 0
    dcum = raw["dividend"].fillna(0.0).cumsum()
    out = {}
    for h in horizons:
        ch = raw["close"].shift(-h)
        dsum = dcum.shift(-h) - dcum.shift(-1)
        hmax = pd.concat([raw["high"].shift(-j) for j in range(1, h + 1)], axis=1).max(axis=1, skipna=False)
        oc = (ch + dsum) / o1 - 1.0
        oc[~ok1] = np.nan
        lc = (ch + dsum) / l1 - 1.0
        lc[~(l1 > 0)] = np.nan
        out[f"oc_{h}"] = oc
        out[f"lc_{h}"] = lc
        touch = (hmax >= (1.0 + thr) * o1).astype(float)
        touch[oc.isna() | hmax.isna()] = np.nan
        out[f"touch_oc_{h}"] = touch
    return pd.DataFrame(out, index=raw.index)


def asset_group(row: Mapping) -> str:
    if row["asset_class"] != "equity":
        return "other"
    return "broad" if row["sector"] == "broad" else "sector"


def siblings_map(catalogue: pd.DataFrame, available: Iterable[str]) -> Dict[str, List[str]]:
    """ticker -> the other listings of the same ISIN and ISO currency present in the panel (data-quality check)."""
    c = catalogue[catalogue["ticker"].isin(set(available))]
    c = c.assign(iso=c["currency"].map(V.iso_currency))
    out: Dict[str, List[str]] = {}
    for _, g in c.groupby(["isin", "iso"]):
        tick = list(g["ticker"])
        for t in tick:
            out[t] = [x for x in tick if x != t]
    return out


def confirmed_by_siblings(ts: pd.Timestamp, own_dd: float, sibling_dd: Iterable[pd.Series]) -> Optional[bool]:
    """study_rules.DATA_QUALITY: True / False, None without an evaluable sibling at the same date."""
    vals = [float(s.at[ts]) for s in sibling_dd if ts in s.index and pd.notna(s.at[ts])]
    if not vals:
        return None
    return any(v >= R.DATA_QUALITY["min_ratio"] * own_dd for v in vals)


def scan(raw_frames: Mapping[str, pd.DataFrame], adj_frames: Mapping[str, pd.DataFrame], listings: pd.DataFrame,
         with_outcomes: bool = True, siblings: Optional[Mapping[str, List[str]]] = None
         ) -> Tuple[pd.DataFrame, pd.DataFrame, Dict]:
    """(events, baseline, exposure). events: one row per declustered event with its outcomes;
    baseline: per (population, definition) the outcomes of evaluable non-trigger sessions."""
    from agent.sniper.levels import ewma_forecast
    ev_rows, base_parts = [], []
    exposure: Dict = {}
    siblings = siblings or {}
    sib_dd: Dict[Tuple[str, int], pd.Series] = {}

    def sibling_dd(s: str, k: int) -> pd.Series:
        if (s, k) not in sib_dd:
            assert_rows_clean(raw_frames[s].index, s)
            sib_dd[(s, k)] = S.drawdown_k(raw_frames[s]["close"], k, raw_frames[s]["dividend"])
        return sib_dd[(s, k)]

    for _, row in listings.iterrows():
        t = row["ticker"]
        raw = raw_frames[t]
        pop = population(row)
        venue = V.venue_for(t, row["venue"])
        first, last, _ = signal_bounds(venue)
        in_win = (raw.index >= first) & (raw.index <= last)
        assert_rows_clean(raw.index, t)
        outc = outcomes(raw, R.OUTCOMES["horizons"], R.OUTCOMES["threshold"]) if with_outcomes else None
        r2 = S.daily_log_returns(raw["close"], raw["dividend"]) ** 2
        for name, d in R.DEFINITIONS.items():
            f = definition_frame(raw, d)
            ok = f["evaluable"] & in_win
            trig = f["trigger"] & ok
            ev = S.decluster(trig, R.DECLUSTER_SESSIONS) & trig
            exposure[(pop, name)] = exposure.get((pop, name), 0) + int(ok.sum())
            if with_outcomes:
                b = outc.loc[ok & ~f["trigger"]].copy()
                b["session"] = b.index
                b["population"], b["definition"], b["ticker"] = pop, name, t
                base_parts.append(b.reset_index(drop=True))
            for ts in f.index[ev]:
                pos = raw.index.get_loc(ts)
                z = float(f.at[ts, "z"])
                rec = {"population": pop, "definition": name, "ticker": t, "isin": row["isin"],
                       "venue": venue.code, "asset_group": asset_group(row), "session": ts,
                       "dd": float(f.at[ts, "dd"]), "z": z if math.isfinite(z) else None,
                       "confirmed": confirmed_by_siblings(ts, float(f.at[ts, "dd"]),
                                                          [sibling_dd(s, d["k"]) for s in siblings.get(t, [])])}
                if d["rule"] == "sig":      # the sigma of the rule is the Sniper's EWMA forecast, re-derived here
                    hist = r2.iloc[:pos - d["k"] + 1].dropna().tolist()
                    ref_var = ewma_forecast(hist, S.EWMA_LAMBDA, S.EWMA_N_INIT)
                    if not math.isclose(ref_var, float(f.at[ts, "sigma2"]), rel_tol=1e-9):
                        raise AssertionError(f"{t} {ts.date()}: sigma2 differs from levels.ewma_forecast")
                if with_outcomes:
                    rec.update({c: (float(v) if pd.notna(v) else None) for c, v in outc.loc[ts].items()})
                    if name == R.PRIMARY["definition"] and pop == "UCITS":
                        rec["trend_regular"] = trend_regular_at(adj_frames.get(t), raw.index[pos - d["k"]])
                ev_rows.append(rec)
    events = pd.DataFrame(ev_rows, columns=EVENT_COLUMNS if not ev_rows else None)
    base = pd.concat(base_parts, ignore_index=True) if base_parts else pd.DataFrame(columns=BASE_COLUMNS)
    return events, base, exposure


def population(row: Mapping) -> str:
    return "UCITS" if row["role"] == "tradable" else "US"


def trend_regular_at(adj: Optional[pd.DataFrame], day: pd.Timestamp) -> Optional[bool]:
    """Regular 12-month uptrend on adjusted closes up to `day` (slope_ann > 0 and R^2 >= 0.6); None if unknown."""
    if adj is None:
        return None
    tm = S.trend_metrics(adj["close"].loc[:day], S.TREND_WINDOWS["12m"])
    return None if tm is None else bool(tm.slope_ann > R.TREND_SPLIT["min_slope"] and tm.r2 >= R.TREND_SPLIT["min_r2"])


# ── statistics ────────────────────────────────────────────────────────────
def _q(x: np.ndarray, p: float) -> Optional[float]:
    return float(np.quantile(x, p)) if len(x) else None


def cell_stats(ev: pd.DataFrame, base: pd.DataFrame, col: str, exposure_sessions: int, costs: Mapping[str, float],
               B: int, seed: int, span_years: Optional[float] = None) -> Dict:
    from research.bad_news import stats as BS
    e = ev[["session", col]].dropna() if len(ev) else pd.DataFrame(columns=["session", col])
    x, te = e[col].to_numpy(float), pd.to_datetime(e["session"])
    out: Dict = {"n_events": int(len(ev)), "n": int(len(x)), "not_evaluable": int(len(ev) - len(x))}
    out["events_per_listing_year"] = (len(ev) / (exposure_sessions / 252.0)) if exposure_sessions else None
    out["events_per_year"] = (len(ev) / span_years) if span_years else None
    if len(x) == 0:
        return out
    d = BS.describe(x, te.reset_index(drop=True), B, seed)
    keys = ("mean", "lo", "hi", "se", "clusters", "median", "sd", "share_pos", "top5_share_of_total", "p05")
    out.update({k: d.get(k) for k in keys})
    out["per_year_mean"] = d.get("per_year")
    out.update({"p25": _q(x, .25), "p75": _q(x, .75), "p95": _q(x, .95), "min": float(x.min()),
                "max": float(x.max())})
    wk = BS.week_key(te.reset_index(drop=True))
    exc = (x >= R.OUTCOMES["threshold"]).astype(float)
    ce = BS.cluster_boot_mean(exc, wk, B, seed)
    out["exceed"] = {"share": ce["mean"], "lo": ce.get("lo"), "hi": ce.get("hi")}
    if col.startswith("oc_"):
        tcol = "touch_" + col
        tv = ev[tcol].dropna().to_numpy(float) if tcol in ev.columns else np.array([])
        out["touch"] = float(tv.mean()) if len(tv) else None
        out["net"] = {name: {"mean": out["mean"] - c, "lo": (out["lo"] - c) if out["lo"] is not None else None,
                             "hi": (out["hi"] - c) if out["hi"] is not None else None} for name, c in costs.items()}
    if len(base):
        b = base[["session", col]].dropna()
        xb, tb = b[col].to_numpy(float), pd.to_datetime(b["session"]).reset_index(drop=True)
        out["baseline"] = {"n": int(len(xb)), "mean": float(xb.mean()),
                           "exceed": float((xb >= R.OUTCOMES["threshold"]).mean())}
        if col.startswith("oc_") and ("touch_" + col) in base.columns:
            out["baseline"]["touch"] = float(base["touch_" + col].dropna().mean())
        out["contrast"] = BS.cluster_boot_diff(x, wk, xb, BS.week_key(tb), B, seed)
        out["contrast_exceed"] = BS.cluster_boot_diff(exc, wk, (xb >= R.OUTCOMES["threshold"]).astype(float),
                                                      BS.week_key(tb), B, seed)
    return out


def _sel(df: pd.DataFrame, **eq) -> pd.DataFrame:
    if df.empty:
        return df
    m = pd.Series(True, index=df.index)
    for k, v in eq.items():
        m &= df[k] == v
    return df[m]


def all_cells(events: pd.DataFrame, base: pd.DataFrame, exposure: Mapping,
              span_years: Optional[Mapping[str, float]] = None) -> Dict:
    """The 72 pre-registered cells and the 15 secondary split cells (study_rules.STATS)."""
    bs = R.STATS["bootstrap"]
    costs = R.OUTCOMES["costs_round_trip"]
    span_years = span_years or {}
    cells: Dict = {}
    for pop in ("UCITS", "US"):
        for name in R.DEFINITIONS:
            ev, bb = _sel(events, population=pop, definition=name), _sel(base, population=pop, definition=name)
            for entry in ("oc", "lc"):
                for h in R.OUTCOMES["horizons"]:
                    col = f"{entry}_{h}"
                    cells[f"{pop}|{name}|{col}"] = cell_stats(ev, bb, col, exposure.get((pop, name), 0), costs,
                                                              bs["B"], bs["seed"], span_years.get(pop))
    ev = _sel(events, population="UCITS", definition=R.PRIMARY["definition"])
    bb = _sel(base, population="UCITS", definition=R.PRIMARY["definition"])
    tr = ev["trend_regular"] if "trend_regular" in ev.columns else pd.Series(None, index=ev.index, dtype=object)
    splits: Dict = {}
    for h in R.OUTCOMES["horizons"]:
        col = f"oc_{h}"
        for lab, mask in (("trend_regular", tr.eq(True)), ("trend_not_regular", tr.eq(False))):
            splits[f"{lab}|{col}"] = cell_stats(ev[mask.to_numpy(dtype=bool)], bb, col, 0, costs, bs["B"], bs["seed"])
        for g in ("broad", "sector", "other"):
            sub = _sel(ev, asset_group=g)
            tick = set(sub["ticker"]) if len(sub) else set()
            splits[f"asset_{g}|{col}"] = cell_stats(sub, bb[bb["ticker"].isin(tick)] if len(bb) else bb, col, 0,
                                                    costs, bs["B"], bs["seed"])
    sens: Dict = {}
    for name in R.DEFINITIONS:
        ev = _sel(events, population="UCITS", definition=name)
        bb = _sel(base, population="UCITS", definition=name)
        conf = ev["confirmed"] if "confirmed" in ev.columns else pd.Series(None, index=ev.index, dtype=object)
        keep = ev[~conf.eq(False).to_numpy(dtype=bool)]
        sens[f"UCITS|{name}|unconfirmed"] = {"events": int(len(ev)), "unconfirmed": int(conf.eq(False).sum()),
                                             "confirmed": int(conf.eq(True).sum()), "unknown": int(conf.isna().sum())}
        for h in R.OUTCOMES["horizons"]:
            sens[f"UCITS|{name}|oc_{h}"] = cell_stats(keep, bb, f"oc_{h}", 0, costs, bs["B"], bs["seed"])
    return {"cells": cells, "splits": splits, "sensitivity": sens}


def span_years_by_population(listings: pd.DataFrame) -> Dict[str, float]:
    """Calendar length (years) of the signal window of each population (first signal .. latest last signal)."""
    out = {}
    for pop, g in listings.groupby(listings.apply(population, axis=1)):
        bounds = [signal_bounds(V.venue_for(t, v)) for t, v in zip(g["ticker"], g["venue"])]
        first = min(b[0] for b in bounds)
        last = max(b[1] for b in bounds)
        out[pop] = (last - first).days / 365.25
    return out


def frequency(events: pd.DataFrame) -> pd.DataFrame:
    if events.empty:
        return pd.DataFrame()
    e = events.assign(year=pd.to_datetime(events["session"]).dt.year)
    return e.groupby(["population", "definition", "year"]).size().unstack("year", fill_value=0)


def selection(cells: Mapping[str, Dict]) -> Dict:
    cand = []
    for name in R.DEFINITIONS:
        for h in R.OUTCOMES["horizons"]:
            c = cells[f"UCITS|{name}|oc_{h}"]
            con = c.get("contrast") or {}
            if c.get("n", 0) >= 30 and con.get("lo") is not None and con["lo"] > 0:
                cand.append((c["lo"] - R.OUTCOMES["costs_round_trip"]["base"], name, h))
    if not cand:
        return {"proposed": None, "reason": "no executable UCITS cell with n >= 30 and a contrast lower bound > 0"}
    best = max(cand)
    return {"proposed": {"definition": best[1], "entry": "oc", "h": best[2], "lo_net_base": best[0]},
            "candidates": [{"definition": n, "h": h, "lo_net_base": v} for v, n, h in sorted(cand, reverse=True)]}


# ── commands ──────────────────────────────────────────────────────────────
def freeze(path: Path = REGISTRY, out: Optional[Path] = None) -> Dict:
    from .bars import MultiVenueYahooSource
    check_hashes(path)
    if _lines(path, "freeze"):
        raise SystemExit("the freeze line exists: the panels are frozen (a new version is a new study folder)")
    out = Path(out or data_dir())
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty: frozen panels are never overwritten")
    cut = cutoff_date()
    start, end = R.WINDOWS["price_request"]
    window_guard(date.fromisoformat(start), date.fromisoformat(end) - timedelta(days=1))
    cat = U.load_catalogue()
    cat, dropped = U.apply_hard_filter(cat)
    cat, d_qt, checks = U.validate_quote_types(cat)
    dropped += d_qt
    src = MultiVenueYahooSource(venues=dict(zip(cat["ticker"], cat["venue"])),
                                currencies=dict(zip(cat["ticker"], cat["currency"])), cutoff=cut,
                                window_guard=window_guard)
    raw = src.daily(cat["ticker"].tolist(), start, end, adjusted=False)
    adj = src.daily(cat["ticker"].tolist(), start, end, adjusted=True)
    for t, f in {**raw.frames, **adj.frames}.items():
        assert_rows_clean(f.index, t)
    have = [t for t in cat["ticker"] if t in raw.frames and t in adj.frames and raw.frames[t]["close"].notna().any()]
    for t in cat["ticker"]:
        if t not in have:
            dropped.append(U.Dropped(t, cat.loc[cat["ticker"] == t, "isin"].iloc[0], "no Yahoo daily data"))
    cat = cat[cat["ticker"].isin(have)].reset_index(drop=True)
    rawf = {t: raw.frames[t] for t in have}
    adjf = {t: adj.frames[t] for t in have}
    liq = liquidity(rawf)
    funds, d_isin = U.dedupe_isin(cat, liquidity=liq)
    funds, d_exp = U.dedupe_exposure(funds, first_dates=first_valid(rawf))
    dropped += d_isin + d_exp
    out.mkdir(parents=True, exist_ok=True)
    frames_to_long(rawf).to_csv(out / RAW_FILE, index=False, compression=GZ)
    frames_to_long(adjf).to_csv(out / ADJ_FILE, index=False, compression=GZ)
    funds.to_csv(out / "universe.csv", index=False)
    reports = {"raw": raw.reports, "adjusted": adj.reports, "missing": {"raw": raw.missing, "adjusted": adj.missing},
               "errors": {"raw": raw.errors, "adjusted": adj.errors}}
    (out / "normalisation.json").write_text(json.dumps(reports, indent=1, default=str), encoding="utf-8")
    manifest = {"study": R.STUDY, "cutoff": cut.isoformat(), "request": [start, end], "files": {}}
    for fn in (RAW_FILE, ADJ_FILE, "universe.csv", "normalisation.json"):
        manifest["files"][fn] = {"sha256": sha256_file(out / fn), "bytes": (out / fn).stat().st_size}
    manifest["tickers"] = {t: {"rows": int(len(rawf[t])), "valid_closes": int(rawf[t]["close"].notna().sum()),
                               "first": rawf[t].index.min().date().isoformat(),
                               "last": rawf[t].index.max().date().isoformat(),
                               "dividends": int((rawf[t]["dividend"] > 0).sum()),
                               "liquidity_median_turnover": liq[t]} for t in have}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    events, _, exposure = scan(rawf, adjf, funds, with_outcomes=False, siblings=siblings_map(cat, have))
    freq = frequency(events)
    counts = {f"{p}|{d}": int(((events["population"] == p) & (events["definition"] == d)).sum())
              for p in ("UCITS", "US") for d in R.DEFINITIONS} if len(events) else {}
    e = registry.append_trial(
        f"{R.STUDY}.freeze", label="exploratory",
        config={"manifest_sha256": sha256_file(out / "MANIFEST.json"),
                "files": manifest["files"], "universe": funds[["ticker", "isin", "venue", "currency", "role",
                                                               "index_key"]].to_dict("records")},
        dataset_window={"request": [start, end], "cutoff": cut.isoformat()},
        metrics={"returns_computed": False, "event_counts": counts,
                 "events_by_year": {f"{i[0]}|{i[1]}": {str(k): int(v) for k, v in r.items()}
                                    for i, r in freq.iterrows()} if len(freq) else {},
                 "listing_sessions": {f"{k[0]}|{k[1]}": v for k, v in exposure.items()},
                 "unconfirmed_events": {f"{p}|{d}": int(((events["population"] == p) & (events["definition"] == d)
                                                         & events["confirmed"].eq(False)).sum())
                                        for p in ("UCITS", "US") for d in R.DEFINITIONS} if len(events) else {},
                 "dropped": [{"ticker": d.ticker, "isin": d.isin, "reason": d.reason} for d in dropped],
                 "quote_type_sources": {t: (c or {}).get("source") for t, c in checks.items()},
                 "normalisation_totals": {
                     k: int(sum(r.get(k, 0) for r in raw.reports.values()))
                     for k in ("non_session_dropped", "missing_sessions", "stale", "glitch_repairs",
                               "dividend_unit_fixes", "after_cutoff_dropped")}},
        note="Panels frozen (sha256 in MANIFEST.json); universe built (hard filter, quote type, ISIN and exposure "
             "de-dup); events counted. No outcome (return after an event) has been computed.",
        path=path)
    return e


def load_frozen(path: Path = REGISTRY, root: Optional[Path] = None
                ) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.DataFrame], pd.DataFrame]:
    fz = _lines(path, "freeze")
    if not fz:
        raise SystemExit("no freeze line: run `freeze` first")
    root = Path(root or data_dir())
    for fn, meta in fz[-1]["config"]["files"].items():
        if sha256_file(root / fn) != meta["sha256"]:
            raise SystemExit(f"{root / fn}: sha256 differs from the freeze line")
    raw = long_to_frames(pd.read_csv(root / RAW_FILE))
    adj = long_to_frames(pd.read_csv(root / ADJ_FILE))
    funds = U.validate_catalogue(pd.read_csv(root / "universe.csv", dtype=str, keep_default_na=False))
    return raw, adj, funds


def run(path: Path = REGISTRY, root: Optional[Path] = None, results: Path = RESULTS) -> Dict:
    check_hashes(path)
    if _lines(path, "calibration"):
        raise SystemExit("the calibration line exists: the study was run once")
    raw, adj, funds = load_frozen(path, root)
    bounds = [signal_bounds(V.venue_for(t, v)) for t, v in zip(funds["ticker"], funds["venue"])]
    last_signal, last_exit = max(b[1] for b in bounds), max(b[2] for b in bounds)
    window_guard(date.fromisoformat(R.WINDOWS["signal_first"]), last_exit.date())
    events, base, exposure = scan(raw, adj, funds, with_outcomes=True,
                                  siblings=siblings_map(U.load_catalogue(), raw.keys()))
    res = all_cells(events, base, exposure, span_years_by_population(funds))
    sel = selection(res["cells"])
    K = len(res["cells"]) + len(res["splits"])
    results.mkdir(parents=True, exist_ok=True)
    payload = {"study": R.STUDY, "K_trials": K, "bonferroni_level": BIG_SIGNIFICANCE / K, "selection": sel,
               "exposure_listing_sessions": {f"{k[0]}|{k[1]}": v for k, v in exposure.items()}, **res}
    (results / "calibration.json").write_text(json.dumps(registry._clean(payload), indent=1), encoding="utf-8")
    ev = events.copy()
    ev["session"] = pd.to_datetime(ev["session"]).dt.strftime("%Y-%m-%d")
    ev.to_csv(results / "events.csv", index=False, float_format="%.6g")
    frequency(events).to_csv(results / "frequency.csv")
    (results / "tables.md").write_text(render_tables(payload, events), encoding="utf-8")
    compact = {k: {"n": c.get("n"), "mean": c.get("mean"), "lo": c.get("lo"), "hi": c.get("hi"),
                   "exceed": (c.get("exceed") or {}).get("share"),
                   "contrast": (c.get("contrast") or {}).get("diff"),
                   "contrast_lo": (c.get("contrast") or {}).get("lo"),
                   "contrast_hi": (c.get("contrast") or {}).get("hi")} for k, c in res["cells"].items()}
    files = {fn: sha256_file(results / fn) for fn in ("calibration.json", "events.csv", "frequency.csv", "tables.md")}
    registry.append_trial(f"{R.STUDY}.calibration", label="exploratory", config={"results_sha256": files},
                          dataset_window={"signals": [R.WINDOWS["signal_first"], str(last_signal.date())],
                                          "last_exit": str(last_exit.date())},
                          metrics={"K": K, "cells": compact}, path=path,
                          note="All pre-registered cells and splits computed once on the frozen panels.")
    registry.append_trial(f"{R.STUDY}.decision", label="exploratory", config={"rule": R.SELECTION_RULE},
                          metrics=sel, path=path,
                          note="Mechanical selection rule applied (study_rules.SELECTION_RULE).")
    return payload


# ── tables ────────────────────────────────────────────────────────────────
def _pct(x, nd=2) -> str:
    return "—" if x is None or (isinstance(x, float) and not math.isfinite(x)) else f"{100 * x:+.{nd}f}"


def _num(x, nd=2) -> str:
    return "—" if x is None or (isinstance(x, float) and not math.isfinite(x)) else f"{x:.{nd}f}"


def _ci(c: Mapping, nd=2) -> str:
    if not c or c.get("lo") is None:
        return "—"
    return f"[{_pct(c['lo'], nd)}; {_pct(c['hi'], nd)}]"


def render_tables(payload: Mapping, events: pd.DataFrame) -> str:
    L = [f"# Tables — {R.STUDY} (generated by etf_scanner.study_daily run; values in %)", "",
         f"K = {payload['K_trials']} trials; Bonferroni level 0.10/K = {payload['bonferroni_level']:.5f}.", ""]
    for pop in ("UCITS", "US"):
        L += [f"## {pop}", "",
              "| definition | entry | h | events | /yr | /listing-yr | n | mean | CI90 | median | p05..p95 "
              "| min..max | ≥+0.5 % [CI90] | baseline ≥+0.5 % | touch +0.5 % (base) | contrast | CI90 contrast "
              "| net 10 bp | net 50 bp |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name in R.DEFINITIONS:
            for entry in ("oc", "lc"):
                for h in R.OUTCOMES["horizons"]:
                    c = payload["cells"][f"{pop}|{name}|{entry}_{h}"]
                    if not c.get("n"):
                        L.append(f"| {name} | {entry} | {h} | {c.get('n_events', 0)} | — | — | 0 | — | — | — | — | — "
                                 f"| — | — | — | — | — | — | — |")
                        continue
                    b = c.get("baseline") or {}
                    con = c.get("contrast") or {}
                    net = c.get("net") or {}
                    touch = (f"{100 * c['touch']:.1f} ({100 * b['touch']:.1f})"
                             if c.get("touch") is not None and b.get("touch") is not None else "—")
                    L.append(
                        f"| {name} | {entry} | {h} | {c['n_events']} | {_num(c.get('events_per_year'), 1)} "
                        f"| {_num(c.get('events_per_listing_year'), 2)} | {c['n']} "
                        f"| {_pct(c['mean'])} | {_ci(c)} | {_pct(c['median'])} | {_pct(c['p05'])}..{_pct(c['p95'])} "
                        f"| {_pct(c['min'], 1)}..{_pct(c['max'], 1)} "
                        f"| {100 * c['exceed']['share']:.1f} {_ci(c['exceed'], 1).replace('+', '')} "
                        f"| {100 * b.get('exceed', float('nan')):.1f} | {touch} "
                        f"| {_pct(con.get('diff'))} | {_ci(con)} "
                        f"| {_pct((net.get('base') or {}).get('mean'))} "
                        f"| {_pct((net.get('retail_1000_eur') or {}).get('mean'))} |")
        L.append("")
    L += ["## Secondary splits (pct_3, UCITS, oc)", "", "| split | h | n | mean | CI90 | ≥+0.5 % | contrast | CI90 |",
          "|---|---|---|---|---|---|---|---|"]
    for k, c in payload["splits"].items():
        lab, col = k.split("|")
        if not c.get("n"):
            L.append(f"| {lab} | {col[-1]} | 0 | — | — | — | — | — |")
            continue
        con = c.get("contrast") or {}
        L.append(f"| {lab} | {col[-1]} | {c['n']} | {_pct(c['mean'])} | {_ci(c)} | {100 * c['exceed']['share']:.1f} "
                 f"| {_pct(con.get('diff'))} | {_ci(con)} |")
    sens = payload.get("sensitivity") or {}
    if sens:
        L += ["", "## Data-quality sensitivity (UCITS, oc; not a trial)", "",
              "| definition | events | confirmed | unconfirmed | unknown | h | n kept | mean kept | CI90 "
              "| contrast kept | CI90 |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for name in R.DEFINITIONS:
            u = sens.get(f"UCITS|{name}|unconfirmed") or {}
            for h in R.OUTCOMES["horizons"]:
                c = sens.get(f"UCITS|{name}|oc_{h}") or {}
                con = c.get("contrast") or {}
                L.append(f"| {name} | {u.get('events', 0)} | {u.get('confirmed', 0)} | {u.get('unconfirmed', 0)} "
                         f"| {u.get('unknown', 0)} | {h} | {c.get('n', 0)} | {_pct(c.get('mean'))} | {_ci(c)} "
                         f"| {_pct(con.get('diff'))} | {_ci(con)} |")
    L += ["", "## Selection rule", "", "```", json.dumps(registry._clean(payload["selection"]), indent=1), "```", ""]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m etf_scanner.study_daily")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg")
    a = sub.add_parser("amend")
    a.add_argument("--note", required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--out")
    r = sub.add_parser("run")
    r.add_argument("--root")
    args = ap.parse_args(argv)
    if args.cmd == "prereg":
        e = write_prereg()
        print(e["entry_hash"])
    elif args.cmd == "amend":
        print(write_amendment(args.note)["entry_hash"])
    elif args.cmd == "freeze":
        e = freeze(out=Path(args.out) if args.out else None)
        print(e["entry_hash"], json.dumps(e["metrics"]["event_counts"]))
    else:
        p = run(root=Path(args.root) if args.root else None)
        print(json.dumps(registry._clean(p["selection"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
