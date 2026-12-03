"""
etf_scanner/study_hitting_time.py — Step 2: first-passage calibration of the +0.5 % take-profit (pre-registered in
study_rules.HT_PREREG).
================================================================================
Commands (from backend/):
  ../venv/bin/python -m etf_scanner.study_hitting_time prereg            line 1 of the study registry (once; no data)
  ../venv/bin/python -m etf_scanner.study_hitting_time amend --note "..."  logs new code hashes (before any run)
  ../venv/bin/python -m etf_scanner.study_hitting_time run [--root DIR]  frozen panels only, once: results + line 2
Registry: docs/research/etf_hitting_time/registry.jsonl (research.registry, hash-chained, append-only).
Results:  docs/research/etf_hitting_time/results/ (hitting_time.json, events.csv, quality.json, tables.md).
Panels:   --root, $ETF_REBOUND_DATA or backend/data/etf_scanner/etf_rebound_v1/ (= quantdesk-data etf_rebound_v1/).

`run` refuses when a hashed file differs from line 1 (or the latest amendment), when a panel's sha256 differs from
study_rules.HT_DATASET, or when the calibration line exists. The signal window and the last exit session go through
research.holdout_guard.assert_development_only; any row dated on/after 2026-08-01 raises HoldoutViolation (never
caught). Pure parts (first passage: etf_scanner.hitting; signals: etf_scanner.signals) carry no I/O.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from crypto.holdout import HoldoutViolation
from research import registry
from research.bad_news.stats import cluster_boot_diff, cluster_boot_mean

from . import bars as B
from . import hitting as HT
from . import signals as S
from . import study_daily as SD
from . import study_rules as R
from . import universe as U
from . import venues as V

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DOCS = REPO / "docs" / "research" / "etf_hitting_time"
REGISTRY = DOCS / "registry.jsonl"
RESULTS = DOCS / "results"
HASHED = ("etf_scanner/study_rules.py", "etf_scanner/hitting.py", "etf_scanner/study_hitting_time.py",
          "etf_scanner/bars.py", "etf_scanner/signals.py", "etf_scanner/venues.py", "etf_scanner/universe.py",
          "etf_scanner/study_daily.py", "etf_scanner/data/etf_catalogue.csv")
POPULATIONS = ("UCITS", "US")


# ── hashes and registry lines ─────────────────────────────────────────────
def code_hashes() -> Dict[str, str]:
    return {f: SD.sha256_file(BACKEND / f) for f in HASHED}


def _lines(path: Path, suffix: str) -> List[Dict]:
    return [e for e in registry.read_trials(path) if e["study"] == f"{R.HT_STUDY}.{suffix}"]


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
        f"{R.HT_STUDY}.prereg", label="exploratory",
        config={"prereg": R.HT_PREREG, "sha256": code_hashes()},
        dataset_window={"panels": R.HT_DATASET["name"], "cutoff": R.CUTOFF.isoformat(),
                        "signal_first": R.HT_WINDOWS["signal_first"]},
        metrics={"panels_read": False, "passages_computed": False},
        note="Line 1: pre-registration of the first-passage calibration (rules, code and catalogue hashed), written "
             "before the frozen panels are read for this question; copy pushed to quantdesk-data "
             "etf_hitting_time_v1/PREREG.json.",
        path=path)
    (path.parent / "PREREG.json").write_text(json.dumps(e, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return e


def write_amendment(note: str, path: Path = REGISTRY) -> Dict:
    exp = expected_hashes(path)
    if _lines(path, "calibration"):
        raise SystemExit("the calibration line exists: amendments after the run are not allowed")
    cur = code_hashes()
    changed = [f for f in HASHED if exp.get(f) != cur[f]]
    return registry.append_trial(f"{R.HT_STUDY}.amendment", label="exploratory",
                                 config={"sha256": cur}, metrics={"changed": changed},
                                 note=note, path=path)


# ── panels ────────────────────────────────────────────────────────────────
def data_root(root: Optional[os.PathLike] = None) -> Path:
    return Path(root) if root else SD.data_dir()


def load_panels(root: Optional[os.PathLike] = None
                ) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.DataFrame], pd.DataFrame]:
    """(raw frames, adjusted frames, universe listings) of the frozen panels, sha256 checked BEFORE parsing."""
    root = data_root(root)
    for fn, h in R.HT_DATASET["files"].items():
        got = hashlib.sha256((root / fn).read_bytes()).hexdigest()
        if got != h:
            raise SystemExit(f"{root / fn}: sha256 {got} differs from study_rules.HT_DATASET ({h})")
    raw = SD.long_to_frames(pd.read_csv(root / "daily_raw.csv.gz"))
    adj = SD.long_to_frames(pd.read_csv(root / "daily_adjusted.csv.gz"))
    for t, f in {**raw, **adj}.items():
        SD.assert_rows_clean(f.index, t)
    funds = U.validate_catalogue(pd.read_csv(root / "universe.csv", dtype=str, keep_default_na=False))
    return raw, adj, funds


def guard_panels(raw: Mapping[str, pd.DataFrame], adj: Mapping[str, pd.DataFrame], catalogue: pd.DataFrame
                 ) -> Tuple[Dict[str, pd.DataFrame], Dict[str, pd.DataFrame], Dict]:
    """HT_DATA_QUALITY: flat / zero-volume rows blanked, then the cross-listing check on the same-ISIN siblings;
    the adjusted closes blanked on the same sessions."""
    g1: Dict[str, pd.DataFrame] = {}
    rep_q: Dict[str, Dict] = {}
    for t, f in raw.items():
        g1[t], rep_q[t] = B.apply_quality_guard(f)
    sib = B.isin_siblings(catalogue, list(raw))
    g2, rep_x = B.cross_listing_guard(g1, sib)
    adj_out: Dict[str, pd.DataFrame] = {}
    for t, a in adj.items():
        a2 = a.copy()
        if t in g2:
            bad = g2[t]["quality"].reindex(a2.index).isin(B.Q_BAD).to_numpy()
            a2.loc[bad, B.PRICE_COLS] = np.nan
        adj_out[t] = a2
    return g2, adj_out, {"guard": rep_q, "cross_listing": rep_x}


def quality_summary(guarded: Mapping[str, pd.DataFrame], catalogue: pd.DataFrame) -> Dict:
    """Flagged rows per label x venue x year (all listings of the panel)."""
    venue = dict(zip(catalogue["ticker"], catalogue["venue"]))
    rows = []
    for t, f in guarded.items():
        q = f["quality"]
        for lab in (B.Q_FLAT, B.Q_ZERO_VOLUME, B.Q_XL):
            m = q == lab
            if m.any():
                yrs = pd.Series(1, index=pd.DatetimeIndex(f.index[m.to_numpy()]).year).groupby(level=0).sum()
                for y, n in yrs.items():
                    rows.append((lab, venue.get(t, "?"), int(y), int(n)))
        valid = q == B.Q_OK
        yrs = pd.Series(1, index=pd.DatetimeIndex(f.index[valid.to_numpy()]).year).groupby(level=0).sum()
        for y, n in yrs.items():
            rows.append(("ok", venue.get(t, "?"), int(y), int(n)))
    df = pd.DataFrame(rows, columns=["label", "venue", "year", "n"])
    out: Dict = {}
    for (lab, ven), g in df.groupby(["label", "venue"]):
        out.setdefault(lab, {})[ven] = {int(y): int(n) for y, n in g.groupby("year")["n"].sum().items()}
    return out


# ── signals on one listing (pure given the frames) ────────────────────────
def regular_trend_series(adj_close: pd.Series, positions: Sequence[int]) -> np.ndarray:
    """regular[i] = signals.is_regular_trend(trend_metrics(adj closes up to position i, 252)) for i in positions
    (NaN elsewhere: 1.0 / 0.0 / NaN when the metrics are not available)."""
    out = np.full(len(adj_close), np.nan)
    w = S.TREND_WINDOWS["12m"]
    for i in positions:
        if i + 1 < w:
            continue
        m = S.trend_metrics(adj_close.iloc[: i + 1], w)
        out[i] = np.nan if m is None else float(S.is_regular_trend(m))
    return out


def last_t0(venue: V.Venue) -> pd.Timestamp:
    cut = pd.Timestamp(SD.cutoff_date())
    sess = V.sessions(venue, "2026-01-01", cut - pd.Timedelta(days=1))
    return sess[-1 - R.HT_H_MAX]


def bar_valid(raw: pd.DataFrame) -> np.ndarray:
    o, h, lo, c = (raw[k].to_numpy(dtype=float) for k in B.PRICE_COLS)
    return np.isfinite(o) & np.isfinite(h) & np.isfinite(lo) & np.isfinite(c) & (h > lo)


def range_position(raw: pd.DataFrame) -> np.ndarray:
    h, lo, c = (raw[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(h > lo, (c - lo) / (h - lo), np.nan)


def listing_scan(raw: pd.DataFrame, adj: Optional[pd.DataFrame], venue: V.Venue, ks: Sequence[int] = R.HT_KS
                 ) -> Dict[str, Dict[str, np.ndarray]]:
    """Per definition name: boolean arrays over the listing's sessions — `event` (declustered), `base` (baseline
    sessions) — and the shared `in_window`. Definitions: k{K} (drop + trend + near-low) for K in ks, plus the two
    sensitivity rows k3_no_near_low and k3_no_trend."""
    n = len(raw)
    idx = raw.index
    first, last = pd.Timestamp(R.HT_WINDOWS["signal_first"]), last_t0(venue)
    in_win = np.asarray((idx >= first) & (idx <= last))
    valid = bar_valid(raw)
    near = np.nan_to_num(range_position(raw), nan=np.inf) <= R.HT_RANGE_POS_MAX
    need = np.flatnonzero(in_win & valid)
    adj_close = (adj["close"].reindex(idx) if adj is not None else pd.Series(np.nan, index=idx)).astype(float)
    pos_needed = sorted({int(i - k) for i in need for k in ks if i - k >= 0})
    reg = regular_trend_series(adj_close, pos_needed)
    out: Dict[str, Dict[str, np.ndarray]] = {}
    for k in ks:
        dd = S.drawdown_k(raw["close"], k, raw["dividend"]).to_numpy(dtype=float)
        reg_k = np.full(n, np.nan)
        reg_k[k:] = reg[: n - k]
        trend = reg_k == 1.0
        drop = np.nan_to_num(dd, nan=-np.inf) >= R.HT_THRESHOLD
        evaluable = in_win & valid & np.isfinite(dd)
        defs = {f"k{k}": (drop & trend & near, trend)}
        if k == R.HT_PRIMARY["k"]:
            defs[f"k{k}_no_near_low"] = (drop & trend, trend)
            defs[f"k{k}_no_trend"] = (drop & near, np.ones(n, dtype=bool))
        for name, (fire, cond) in defs.items():
            trig = pd.Series(fire & evaluable, index=idx)
            ev = (S.decluster(trig, R.HT_DECLUSTER) & trig).to_numpy()
            base = evaluable & cond & ~drop
            out[name] = {"event": ev, "base": base, "dd": dd}
    return out


def passages(raw: pd.DataFrame, positions: np.ndarray, delta: float) -> Dict[str, np.ndarray]:
    """First passage from C[t0] for every t0 position (forward bars t0+1..t0+H_MAX)."""
    h = R.HT_H_MAX
    fm = {c: HT.forward_matrix(raw[c].to_numpy(dtype=float), positions, h)
          for c in ("open", "high", "low", "close", "dividend")}
    entry = raw["close"].to_numpy(dtype=float)[positions]
    return HT.first_passage(entry, delta, fm["open"], fm["high"], fm["low"], fm["close"], fm["dividend"])


# ── statistics ────────────────────────────────────────────────────────────
def _q(x: np.ndarray, p: float) -> Optional[float]:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return float(np.quantile(x, p)) if len(x) else None


def _mean(x: np.ndarray) -> Optional[float]:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return float(x.mean()) if len(x) else None


def month_key(sessions: pd.Series) -> np.ndarray:
    s = pd.to_datetime(sessions)
    return (s.dt.year * 100 + s.dt.month).to_numpy()


def cell_stats(ev: pd.DataFrame, base: pd.DataFrame, bs: Mapping, costs: Mapping[str, float]) -> Dict:
    """ev / base: one row per path with columns session, status, days, gap, mae, mae_prior, pol_{h} for h = 1..H."""
    B_, seed, ci = bs["B"], bs["seed"], bs["ci"]
    out: Dict = {"n_events": int(len(ev)), "censored": int((ev["status"] == HT.STATUS_CENSORED).sum()),
                 "invalid_entry": int((ev["status"] == "invalid_entry").sum())}
    e = ev[ev["status"].isin([HT.STATUS_FILLED, HT.STATUS_OPEN])]
    b = base[base["status"].isin([HT.STATUS_FILLED, HT.STATUS_OPEN])]
    out["n_eval"], out["baseline_n_eval"] = int(len(e)), int(len(b))
    out["baseline_censored"] = int((base["status"] == HT.STATUS_CENSORED).sum())
    if len(e) == 0:
        return out
    ce, cb = month_key(e["session"]), month_key(b["session"])
    filled_e = (e["status"] == HT.STATUS_FILLED).to_numpy()
    days_e = e["days"].to_numpy(dtype=float)
    days_b = b["days"].to_numpy(dtype=float)
    hit = {}
    for h in R.HT_HIT_HORIZONS:
        xe = (filled_e & (days_e <= h)).astype(float)
        xb = ((b["status"] == HT.STATUS_FILLED).to_numpy() & (days_b <= h)).astype(float)
        m = cluster_boot_mean(xe, ce, B_, seed, ci)
        d = cluster_boot_diff(xe, ce, xb, cb, B_, seed, ci) if len(xb) else {"diff": None, "lo": None, "hi": None}
        hit[str(h)] = {"share": m["mean"], "lo": m.get("lo"), "hi": m.get("hi"),
                       "baseline": float(xb.mean()) if len(xb) else None,
                       "contrast": d["diff"], "contrast_lo": d["lo"], "contrast_hi": d["hi"]}
    out["hit"] = hit
    fd = days_e[filled_e]
    out["days_to_fill"] = {"median": _q(fd, 0.5), "p90": _q(fd, 0.9), "mean": _mean(fd),
                           "baseline_median": _q(days_b[np.isfinite(days_b)], 0.5),
                           "baseline_p90": _q(days_b[np.isfinite(days_b)], 0.9)}
    cal = (pd.to_datetime(e["fill_session"]) - pd.to_datetime(e["session"])).dt.days.to_numpy(dtype=float)
    out["calendar_days_to_fill"] = {"median": _q(cal[filled_e], 0.5), "p90": _q(cal[filled_e], 0.9)}
    out["gap_fill_share"] = float(e.loc[filled_e, "gap"].astype(bool).mean()) if filled_e.any() else None
    mae = e["mae"].to_numpy(dtype=float)
    out["mae"] = {"median": _q(mae, 0.5), "p10": _q(mae, 0.1), "p01": _q(mae, 0.01), "min": _q(mae, 0.0),
                  "median_filled": _q(mae[filled_e], 0.5), "p10_filled": _q(mae[filled_e], 0.1),
                  "median_unfilled": _q(mae[~filled_e], 0.5), "p10_unfilled": _q(mae[~filled_e], 0.1),
                  "prior_median_filled": _q(e["mae_prior"].to_numpy(dtype=float)[filled_e], 0.5),
                  "baseline_median": _q(b["mae"].to_numpy(dtype=float), 0.5),
                  "baseline_p10": _q(b["mae"].to_numpy(dtype=float), 0.1)}
    still, pol = {}, {}
    for h in R.HT_POLICY_HORIZONS:
        open_h = ~(filled_e & (days_e <= h))
        xe = e[f"pol_{h}"].to_numpy(dtype=float)
        xb = b[f"pol_{h}"].to_numpy(dtype=float)
        still[str(h)] = {"n": int(open_h.sum()), "share": float(open_h.mean()), "mtm_mean": _mean(xe[open_h]),
                         "mtm_median": _q(xe[open_h], 0.5), "mtm_p10": _q(xe[open_h], 0.1)}
        m = cluster_boot_mean(xe, ce, B_, seed, ci)
        d = cluster_boot_diff(xe, ce, xb, cb, B_, seed, ci) if len(xb) else {"diff": None, "lo": None, "hi": None}
        pol[str(h)] = {"mean": m["mean"], "lo": m.get("lo"), "hi": m.get("hi"), "median": _q(xe, 0.5),
                       "p05": _q(xe, 0.05), "p95": _q(xe, 0.95),
                       **{f"net_{k}": (m["mean"] - c if m["mean"] is not None else None) for k, c in costs.items()},
                       **{f"net_{k}_lo": (m["lo"] - c if m.get("lo") is not None else None) for k, c in costs.items()},
                       "baseline_mean": _mean(xb), "contrast": d["diff"], "contrast_lo": d["lo"],
                       "contrast_hi": d["hi"]}
    out["still_open"], out["policy"] = still, pol
    yrs = pd.to_datetime(e["session"]).dt.year.to_numpy()
    h = R.HT_H_MAX
    out["per_year"] = {int(y): {"n": int((yrs == y).sum()),
                                "hit_20": float((filled_e & (days_e <= h))[yrs == y].mean()),
                                "policy_20": _mean(e[f"pol_{h}"].to_numpy(dtype=float)[yrs == y])}
                       for y in sorted(set(yrs))}
    return out


BASE_COLS = ["session", "status", "days", "mae", *[f"pol_{h}" for h in R.HT_POLICY_HORIZONS]]


def _paths_frame(raw: pd.DataFrame, positions: np.ndarray, delta: float) -> pd.DataFrame:
    """One row per t0 position: the first passage from C[t0] (all columns), indexed by position."""
    r = passages(raw, positions, delta)
    fill_pos = np.where(np.isfinite(r["days"]), positions + np.nan_to_num(r["days"]).astype(int), -1)
    fill_sess = [raw.index[p] if 0 <= p < len(raw) else pd.NaT for p in fill_pos]
    df = pd.DataFrame({"session": raw.index[positions], "status": r["status"], "days": r["days"], "gap": r["gap"],
                       "fill_session": fill_sess, "entry": raw["close"].to_numpy(dtype=float)[positions],
                       "target": r["target"], "fill_price": r["fill_price"], "ret_fill": r["ret_fill"],
                       "mae": r["mae"], "mae_prior": r["mae_prior"], "mtm_h": r["mtm_h"], "censor_at": r["censor_at"]},
                      index=positions)
    for h in R.HT_POLICY_HORIZONS:
        df[f"pol_{h}"] = r["policy"][:, h - 1]
    return df


def compute(raw: Mapping[str, pd.DataFrame], adj: Mapping[str, pd.DataFrame], funds: pd.DataFrame,
            deltas: Sequence[float] = R.HT_DELTAS, ks: Sequence[int] = R.HT_KS,
            bs: Optional[Mapping] = None, costs: Optional[Mapping[str, float]] = None) -> Dict:
    """Every cell of the pre-registration on guarded frames; returns {"cells", "events" (DataFrame)}.
    The first passage from C[t] does not depend on the definition: it is computed once per (listing, delta) on
    every candidate session; events and baselines are subsets of it."""
    bs = bs or R.HT_STATS["bootstrap"]
    costs = costs or R.HT_STATS["costs_round_trip"]
    ev_parts: List[pd.DataFrame] = []
    base_parts: Dict[Tuple[str, str, float], List[pd.DataFrame]] = {}
    keys: List[Tuple[str, str, float]] = []
    for _, row in funds.iterrows():
        t = row["ticker"]
        f = raw[t]
        venue = V.venue_for(t, row["venue"])
        pop = SD.population(row)
        defs = listing_scan(f, adj.get(t), venue, ks)
        names = [n for n in defs if not (n.endswith(("no_near_low", "no_trend")) and pop != R.HT_PRIMARY["population"])]
        union = np.zeros(len(f), dtype=bool)
        for n in names:
            union |= defs[n]["event"] | defs[n]["base"]
        allpos = np.flatnonzero(union)
        for delta in deltas:
            paths = _paths_frame(f, allpos, delta) if len(allpos) else None
            for name in names:
                if "_no_" in name and delta != R.HT_PRIMARY["delta"]:
                    continue
                key = (pop, name, delta)
                if key not in keys:
                    keys.append(key)
                if paths is None:
                    continue
                d = defs[name]
                pe = np.flatnonzero(d["event"])
                if len(pe):
                    p = paths.loc[pe].copy()
                    p["dd"] = d["dd"][pe]
                    for k, v in {"population": pop, "definition": name, "delta": delta, "ticker": t,
                                 "isin": row["isin"], "venue": venue.code, "sector": row["sector"]}.items():
                        p[k] = v
                    ev_parts.append(p.reset_index(drop=True))
                pb = np.flatnonzero(d["base"])
                if len(pb):
                    base_parts.setdefault(key, []).append(paths.loc[pb, BASE_COLS].reset_index(drop=True))
    events = pd.concat(ev_parts, ignore_index=True) if ev_parts else pd.DataFrame()
    cells: Dict[str, Dict] = {}
    for pop, name, delta in sorted(keys, key=lambda x: (POPULATIONS.index(x[0]), x[1], x[2])):
        parts = base_parts.get((pop, name, delta), [])
        base = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=BASE_COLS)
        ev = events[(events["population"] == pop) & (events["definition"] == name) & (events["delta"] == delta)] \
            if len(events) else pd.DataFrame()
        stats = cell_stats(ev, base, bs, costs) if len(ev) else {"n_events": 0}
        cells[f"{pop}|{name}|{delta}"] = {"population": pop, "definition": name, "delta": delta, **stats}
    return {"cells": cells, "events": events}


def selection(cells: Mapping[str, Dict]) -> Dict:
    p = R.HT_PRIMARY
    key = f"{p['population']}|k{p['k']}|{p['delta']}"
    c = cells.get(key, {})
    pol = (c.get("policy") or {}).get(str(p["h"]), {})
    lo_net = pol.get("net_base_lo")
    lo_con = pol.get("contrast_lo")
    ok = lo_net is not None and lo_con is not None and lo_net > 0 and lo_con > 0
    return {"primary": key, "policy_net_base_lo": lo_net, "contrast_lo": lo_con, "proposed": key if ok else None,
            "reason": ("both lower bounds > 0" if ok else
                       "null: the lower 90 % bound of the net policy return or of its contrast is not > 0")}


# ── run ───────────────────────────────────────────────────────────────────
def run(path: Path = REGISTRY, root: Optional[os.PathLike] = None, results: Path = RESULTS) -> Dict:
    check_hashes(path)
    if _lines(path, "calibration"):
        raise SystemExit("the calibration line exists: the study was run once")
    raw, adj, funds = load_panels(root)
    catalogue = U.load_catalogue()
    last = max(last_t0(V.venue_for(t, v)) for t, v in zip(funds["ticker"], funds["venue"]))
    last_exit = max(V.offset_session(V.venue_for(t, v), last_t0(V.venue_for(t, v)), R.HT_H_MAX)
                    for t, v in zip(funds["ticker"], funds["venue"]))
    SD.window_guard(date.fromisoformat(R.HT_WINDOWS["signal_first"]), last_exit.date())
    if last_exit >= pd.Timestamp(SD.cutoff_date()):
        raise HoldoutViolation(f"last exit {last_exit.date()} reaches the cutoff")
    graw, gadj, qrep = guard_panels(raw, adj, catalogue)
    res = compute(graw, gadj, funds)
    cells = res["cells"]
    sel = selection(cells)
    results.mkdir(parents=True, exist_ok=True)
    quality = {"summary": quality_summary(graw, catalogue), **qrep}
    payload = {"study": R.HT_STUDY, "K_trials": len(cells), "selection": sel, "last_signal": str(last.date()),
               "last_exit": str(last_exit.date()), "cells": cells}
    (results / "hitting_time.json").write_text(json.dumps(registry._clean(payload), indent=1), encoding="utf-8")
    (results / "quality.json").write_text(json.dumps(registry._clean(quality), indent=1, default=str),
                                          encoding="utf-8")
    ev = res["events"].copy()
    for c in ("session", "fill_session"):
        ev[c] = pd.to_datetime(ev[c]).dt.strftime("%Y-%m-%d")
    ev.to_csv(results / "events.csv", index=False, float_format="%.6g")
    (results / "tables.md").write_text(render_tables(payload, quality), encoding="utf-8")
    out_files = ("hitting_time.json", "quality.json", "events.csv", "tables.md")
    files = {fn: SD.sha256_file(results / fn) for fn in out_files}
    prim = cells.get(sel["primary"], {})
    registry.append_trial(
        f"{R.HT_STUDY}.calibration", label="exploratory",
        config={"results_sha256": files, "K_trials": len(cells)},
        dataset_window={"signal_first": R.HT_WINDOWS["signal_first"], "last_signal": str(last.date()),
                        "last_exit": str(last_exit.date())},
        metrics={"selection": sel,
                 "primary": {"n_events": prim.get("n_events"), "n_eval": prim.get("n_eval"), "hit": prim.get("hit"),
                             "policy_20": (prim.get("policy") or {}).get("20"),
                             "days_to_fill": prim.get("days_to_fill"), "mae": prim.get("mae")}},
        note="Line 2: the one-shot calibration on the frozen panels (results/ sha256 above).", path=path)
    return payload


# ── tables ────────────────────────────────────────────────────────────────
def _p(x, nd=2) -> str:
    return "—" if x is None or (isinstance(x, float) and not math.isfinite(x)) else f"{100 * x:+.{nd}f}"


def _s(x, nd=1) -> str:
    return "—" if x is None else f"{100 * x:.{nd}f}"


def _n(x, nd=1) -> str:
    return "—" if x is None else f"{x:.{nd}f}"


def render_tables(payload: Mapping, quality: Mapping) -> str:
    L = [f"# Tables — {R.HT_STUDY} (generated by etf_scanner.study_hitting_time run; values in %)", "",
         f"K = {payload['K_trials']} rows; last signal {payload['last_signal']}, last exit {payload['last_exit']}.", "",
         "## Hit share of the take-profit (first passage), event vs baseline", "",
         "| population | definition | δ | events | eval | censored | ≤1 | ≤3 | ≤5 | ≤10 | ≤20 [CI90] | baseline ≤20 "
         "| contrast ≤20 [CI90] | days med / p90 | gap fills |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in payload["cells"].values():
        if not c.get("hit"):
            L.append(f"| {c['population']} | {c['definition']} | {_s(c['delta'], 2)} | {c.get('n_events', 0)} | — | — "
                     "| — | — | — | — | — | — | — | — | — |")
            continue
        h = c["hit"]
        h20 = h["20"]
        L.append(f"| {c['population']} | {c['definition']} | {_s(c['delta'], 2)} | {c['n_events']} | {c['n_eval']} "
                 f"| {c['censored']} | {_s(h['1']['share'])} | {_s(h['3']['share'])} | {_s(h['5']['share'])} "
                 f"| {_s(h['10']['share'])} | {_s(h20['share'])} [{_s(h20['lo'])}; {_s(h20['hi'])}] "
                 f"| {_s(h20['baseline'])} | {_p(h20['contrast'], 1)} [{_p(h20['contrast_lo'], 1)}; "
                 f"{_p(h20['contrast_hi'], 1)}] | {_n(c['days_to_fill']['median'], 0)} / "
                 f"{_n(c['days_to_fill']['p90'], 0)} | {_s(c['gap_fill_share'])} |")
    L += ["", "## Adverse excursion and positions still open", "",
          "| population | definition | δ | MAE med | MAE p10 | MAE min | MAE med filled | MAE med unfilled "
          "| baseline MAE med / p10 | open @5 | open @10 | open @20 | MTM @20 mean / p10 (open) |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in payload["cells"].values():
        if not c.get("hit"):
            continue
        m, so = c["mae"], c["still_open"]
        L.append(f"| {c['population']} | {c['definition']} | {_s(c['delta'], 2)} | {_p(m['median'])} | {_p(m['p10'])} "
                 f"| {_p(m['min'])} | {_p(m['median_filled'])} | {_p(m['median_unfilled'])} "
                 f"| {_p(m['baseline_median'])} / {_p(m['baseline_p10'])} | {_s(so['5']['share'])} "
                 f"| {_s(so['10']['share'])} | {_s(so['20']['share'])} | {_p(so['20']['mtm_mean'])} / "
                 f"{_p(so['20']['mtm_p10'])} |")
    L += ["", "## Policy return (take profit, else sell at Close[t0+H])", "",
          "| population | definition | δ | H | mean [CI90] | median | p05..p95 | net 10 bp | net 50 bp "
          "| baseline mean | contrast [CI90] |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for c in payload["cells"].values():
        if not c.get("policy"):
            continue
        for h, p in c["policy"].items():
            L.append(f"| {c['population']} | {c['definition']} | {_s(c['delta'], 2)} | {h} | {_p(p['mean'])} "
                     f"[{_p(p['lo'])}; {_p(p['hi'])}] | {_p(p['median'])} | {_p(p['p05'])}..{_p(p['p95'])} "
                     f"| {_p(p.get('net_base'))} | {_p(p.get('net_retail_1000_eur'))} | {_p(p['baseline_mean'])} "
                     f"| {_p(p['contrast'])} [{_p(p['contrast_lo'])}; {_p(p['contrast_hi'])}] |")
    L += ["", "## Selection rule", "", "```", json.dumps(registry._clean(payload["selection"]), indent=1), "```", "",
          "## Data-quality guard (rows flagged, all listings of the panel)", "",
          "| label | venue | rows | by year (first..last flagged) |", "|---|---|---|---|"]
    for lab in (B.Q_FLAT, B.Q_ZERO_VOLUME, B.Q_XL):
        for ven, yrs in sorted((quality.get("summary", {}).get(lab) or {}).items()):
            ys = sorted(yrs)
            L.append(f"| {lab} | {ven} | {sum(yrs.values())} | {ys[0]}..{ys[-1]}: "
                     + ", ".join(f"{y}: {yrs[y]}" for y in ys) + " |")
    return "\n".join(L) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m etf_scanner.study_hitting_time")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prereg")
    a = sub.add_parser("amend")
    a.add_argument("--note", required=True)
    r = sub.add_parser("run")
    r.add_argument("--root", default=None)
    args = ap.parse_args(argv)
    if args.cmd == "prereg":
        e = write_prereg()
        print(e["entry_hash"])
    elif args.cmd == "amend":
        print(write_amendment(args.note)["entry_hash"])
    else:
        p = run(root=args.root)
        print(json.dumps(registry._clean(p["selection"]), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
