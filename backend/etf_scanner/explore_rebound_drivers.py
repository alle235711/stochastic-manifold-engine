"""
etf_scanner/explore_rebound_drivers.py — in-sample exploratory map of the peak-recovery exit levels
(esplorazione in-sample pre-registrazione; simulation / measurement only; no orders).
================================================================================
Question (descriptive, NO pass / fail): after a drop dd_k >= 4 % from the local peak of the k sessions
before t0, how do the levels P_tp = P_peak * (1 - tp_gap) and P_sl = P_entry * (1 - sl_pct) behave on
the frozen daily panels, by population, k, stop mode, stop size, peak gap, regime filter and horizon?

Commands (from backend/):
  ../venv/bin/python -m etf_scanner.explore_rebound_drivers plan      registry line 1: the grid and the code /
                                                                      panel hashes, BEFORE any panel is read
  ../venv/bin/python -m etf_scanner.explore_rebound_drivers run [--root DIR]
                                                                      once: results/ + registry line 2
Registry: docs/research/etf_peak_recovery/registry.jsonl (research.registry, hash-chained, append-only).
Results:  docs/research/etf_peak_recovery/results/ (grid.csv, per_year.csv, trades_base.csv, summary.json).
Report:   docs/research/ETF_PEAK_RECOVERY_EXPLORATION.md (written by hand from the results).
Panels:   quantdesk-data etf_rebound_v1 (--root, $ETF_REBOUND_DATA), sha256 checked before parsing
          (study_hitting_time.load_panels), data-quality guard (study_hitting_time.guard_panels).

What this is NOT: a test. The panels were already read by etf_rebound (K = 87) and etf_hitting_time
(K = 20), both null; every row of this map is one more configuration looked at (K = number of rows,
counted in the registry). A configuration chosen from this map needs its own pre-registration and the
one-shot test on data never read (from 2026-08-01, not read here: every t0 + 40 sessions <= 2026-07-31,
research.holdout_guard; rows on/after the cutoff raise HoldoutViolation, never caught).

Conventions (declared in GRID, hashed in line 1):
  entry      raw close of t0 (proxy of the pre-close price of the live scanner)
  peak       signals.reference_high(close, k, dividend) at t0 (dividend-corrected max of the k closes
             before t0); dd_k = 1 - C_t0 / peak >= 0.04
  exits      hitting.double_barrier on the bars t0 + 1 .. t0 + H (gaps at the open, conservative SL on a
             bar touching both levels with the optimistic column, stop on the close, censoring, dividends)
  trades     per listing and configuration, sequential and non-overlapping: a new entry only on a session
             after the previous exit (expired or censored: t0 + H)
  filters    all; scanner (regular 12-month trend at t0 - k and daily range position <= 0.25 at t0: the
             live scanner's definition); sma200_above / sma200_below (adjusted close vs its 200-session
             mean at t0 - k: the regime before the drop); systemic / idiosyncratic (median dd_k of the
             broad-equity listings of the universe on the same calendar date >= 0.02, or below)
  costs      10 and 50 bps per round trip, subtracted from every trade
  CI         90 % month-cluster bootstrap of the mean gross return (research.bad_news.stats, B = 2000)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from crypto.holdout import HoldoutViolation
from research import registry
from research.bad_news.stats import cluster_boot_mean

from . import hitting as HT
from . import signals as S
from . import study_daily as SD
from . import study_hitting_time as SH
from . import study_rules as R
from . import universe as U
from . import venues as V

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
STUDY = "etf_peak_recovery"
DOCS = REPO / "docs" / "research" / STUDY
REGISTRY = DOCS / "registry.jsonl"
RESULTS = DOCS / "results"
HASHED = ("etf_scanner/explore_rebound_drivers.py", "etf_scanner/hitting.py", "etf_scanner/signals.py",
          "etf_scanner/bars.py", "etf_scanner/venues.py", "etf_scanner/universe.py", "etf_scanner/study_daily.py",
          "etf_scanner/study_hitting_time.py", "etf_scanner/study_rules.py", "etf_scanner/data/etf_catalogue.csv")
LABEL_IT = "esplorazione in-sample pre-registrazione"

GRID: Dict = {
    "label": LABEL_IT,
    "populations": ["UCITS", "US"],
    "ks": [2, 3, 5],
    "threshold": 0.04,
    "stop_modes": list(HT.STOP_MODES),
    "sl_pcts": [0.01, 0.015, 0.02, 0.03],
    "tp_gaps": [0.005, 0.01],
    "filters": ["all", "scanner", "sma200_above", "sma200_below", "systemic", "idiosyncratic"],
    "horizons": [10, 20, 40],
    "costs_bps": [10, 50],
    "base": {"k": 3, "stop_mode": "intrabar", "sl_pct": 0.01, "tp_gap": 0.005, "filter": "all", "h": 20},
    "signal_first": "2008-01-02",
    "entry": "raw close of t0",
    "trades": "sequential, non-overlapping per listing and configuration; expired / censored block until t0 + H",
    "scanner": {"trend": "signals.is_regular_trend(trend_metrics(adj closes up to t0 - k, 252))",
                "range_pos_max": 0.25},
    "sma": {"window": 200, "at": "t0 - k", "prices": "adjusted closes", "min_valid": 200},
    "systemic": {"reference": "median dd_k (same k) of the broad-equity listings of universe.csv on the same "
                              "calendar date (listings with a valid dd_k that day, at least 5)",
                 "threshold": 0.02},
    "bootstrap": {"B": 2000, "seed": 20261203, "ci": 0.90, "cluster": "calendar month of t0"},
    "reference_rows": "hold: the same trades held to t0 + H without levels; drift: mean H-session return of "
                      "every valid session of the window (dividends included), per population",
    "no_pass_fail": True,
}
GRID_COLUMNS = ["population", "k", "stop_mode", "sl_pct", "tp_gap", "filter", "h"]
ROW_COLUMNS = GRID_COLUMNS + [
    "n_trades", "n_listings", "n_months", "n_censored", "pct_tp", "pct_sl", "pct_expired", "pct_tp_opt",
    "pct_ambiguous", "median_days_tp", "median_days_exit", "mean_expected_gain", "mean_gross", "ci_lo", "ci_hi",
    "mean_gross_opt", "mean_net_10", "mean_net_50", "median_gross", "win_rate", "avg_win", "avg_loss",
    "profit_factor", "profit_factor_net_10", "profit_factor_net_50", "expectancy_net_10", "expectancy_net_50",
    "mae_median", "worst", "mean_hold", "base"]


# ── registry ──────────────────────────────────────────────────────────────
def code_hashes() -> Dict[str, str]:
    return {f: SD.sha256_file(BACKEND / f) for f in HASHED}


def _lines(path: Path, suffix: str) -> List[Dict]:
    if not Path(path).exists():
        return []
    return [e for e in registry.read_trials(path) if e["study"] == f"{STUDY}.{suffix}"]


def n_rows(grid: Mapping = GRID) -> int:
    return (len(grid["populations"]) * len(grid["ks"]) * len(grid["stop_modes"]) * len(grid["sl_pcts"])
            * len(grid["tp_gaps"]) * len(grid["filters"]) * len(grid["horizons"]))


def write_plan(path: Path = REGISTRY) -> Dict:
    if _lines(path, "plan"):
        raise SystemExit(f"{path}: the plan line exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    return registry.append_trial(
        f"{STUDY}.plan", label="exploratory",
        config={"grid": GRID, "sha256": code_hashes(), "panels_sha256": dict(R.HT_DATASET["files"]),
                "K_rows": n_rows()},
        dataset_window={"panels": "quantdesk-data etf_rebound_v1", "signal_first": GRID["signal_first"],
                        "last_exit": "<= 2026-07-31 (t0 + max(H) sessions, per venue)", "cutoff": "2026-08-01"},
        metrics={"panels_read": False, "prior_K_same_panels": {"etf_rebound": 87, "etf_hitting_time": 20}},
        note=("Line 1 (" + LABEL_IT + "): grid and hashes written before any statistic of this map is computed "
              "(the panels were opened once before this line, only to list their columns and frames). "
              "No pass/fail: every row is a configuration looked at (K_rows); a configuration chosen from it needs "
              "its own pre-registration and the one-shot test on data from 2026-08-01."), path=path)


def check_plan(path: Path = REGISTRY) -> Dict:
    registry.verify(path)
    plan = _lines(path, "plan")
    if not plan:
        raise SystemExit(f"{path}: no plan line; run `plan` first (and push it) before `run`")
    exp, cur = plan[0]["config"]["sha256"], code_hashes()
    bad = [f for f in HASHED if exp.get(f) != cur[f]]
    if bad:
        raise SystemExit(f"hashed files differ from the plan line: {bad}")
    if registry._clean(GRID) != plan[0]["config"]["grid"]:
        raise SystemExit("GRID differs from the plan line")
    return plan[0]


# ── window ────────────────────────────────────────────────────────────────
def last_t0(venue: V.Venue, h_max: int) -> pd.Timestamp:
    cut = pd.Timestamp(SD.cutoff_date())
    sess = V.sessions(venue, "2025-06-01", cut - pd.Timedelta(days=1))
    return sess[-1 - h_max]


# ── per-listing pure parts ───────────────────────────────────────────────
def sma_regime(adj_close: pd.Series, k: int, window: int = 200) -> np.ndarray:
    """1.0 when the adjusted close at t0 - k is above its `window`-session mean (all valid), 0.0 below, NaN unknown;
    indexed by t0."""
    c = adj_close.astype(float)
    m = c.rolling(window, min_periods=window).mean()
    above = np.where(np.isfinite(m) & np.isfinite(c), (c > m).astype(float), np.nan)
    out = np.full(len(c), np.nan)
    if len(c) > k:
        out[k:] = above[:-k]
    return out


def sequential(pos: np.ndarray, hold: np.ndarray) -> np.ndarray:
    """Indices of the candidates kept by the one-position rule: an entry only at a position > the previous exit
    position (pos + hold)."""
    keep = []
    free = -1
    for i, (p, d) in enumerate(zip(pos, hold)):
        if p > free:
            keep.append(i)
            free = p + d
    return np.asarray(keep, dtype=int)


def candidates(raw: pd.DataFrame, adj: Optional[pd.DataFrame], venue: V.Venue, k: int, h_max: int,
               mkt: Optional[pd.Series] = None) -> pd.DataFrame:
    """t0 positions with dd_k >= threshold in the window, with entry, peak, the forward bars index and the filter
    flags. `mkt`: median broad-equity dd_k by calendar date (systemic filter)."""
    idx = raw.index
    first, last = pd.Timestamp(GRID["signal_first"]), last_t0(venue, h_max)
    in_win = np.asarray((idx >= first) & (idx <= last))
    valid = SH.bar_valid(raw)
    ref = S.reference_high(raw["close"], k, raw["dividend"]).to_numpy(dtype=float)
    close = raw["close"].to_numpy(dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        dd = 1.0 - close / ref
    fire = in_win & valid & np.isfinite(dd) & (dd >= GRID["threshold"])
    pos = np.flatnonzero(fire)
    if len(pos) == 0:
        return pd.DataFrame()
    adj_close = (adj["close"].reindex(idx) if adj is not None else pd.Series(np.nan, index=idx)).astype(float)
    reg = SH.regular_trend_series(adj_close, sorted({int(p - k) for p in pos if p - k >= 0}))
    trend = np.full(len(idx), np.nan)
    trend[k:] = reg[: len(idx) - k]
    near = np.nan_to_num(SH.range_position(raw), nan=np.inf) <= GRID["scanner"]["range_pos_max"]
    sma = sma_regime(adj_close, k, GRID["sma"]["window"])
    m = mkt.reindex(idx[pos]).to_numpy(dtype=float) if mkt is not None else np.full(len(pos), np.nan)
    df = pd.DataFrame({"pos": pos, "session": idx[pos], "entry": close[pos], "peak": ref[pos], "dd": dd[pos],
                       "trend": trend[pos], "near_low": near[pos], "sma_above": sma[pos], "mkt_dd": m})
    thr = GRID["systemic"]["threshold"]
    df["f_all"] = True
    df["f_scanner"] = (df["trend"] == 1.0) & df["near_low"]
    df["f_sma200_above"] = df["sma_above"] == 1.0
    df["f_sma200_below"] = df["sma_above"] == 0.0
    df["f_systemic"] = df["mkt_dd"] >= thr
    df["f_idiosyncratic"] = df["mkt_dd"] < thr
    return df


def market_drawdown(raw: Mapping[str, pd.DataFrame], broad: Sequence[str], k: int, min_n: int = 5) -> pd.Series:
    """Median dd_k over the broad-equity listings on each calendar date (NaN with fewer than min_n valid)."""
    cols = {}
    for t in broad:
        f = raw.get(t)
        if f is None:
            continue
        cols[t] = S.drawdown_k(f["close"], k, f["dividend"])
    if not cols:
        return pd.Series(dtype=float)
    panel = pd.DataFrame(cols)
    cnt = panel.notna().sum(axis=1)
    return panel.median(axis=1, skipna=True).where(cnt >= min_n)


# ── statistics of one row ─────────────────────────────────────────────────
def _pf(x: np.ndarray) -> Optional[float]:
    pos, neg = x[x > 0].sum(), -x[x < 0].sum()
    if neg <= 0:
        return None
    return float(pos / neg)


def _f(x) -> Optional[float]:
    return float(x) if x is not None and np.isfinite(x) else None


def row_stats(tr: pd.DataFrame, bs: Mapping = GRID["bootstrap"]) -> Dict:
    """tr: the trades of one row (status, status_opt, days, ret, ret_opt, mae, gain, hold, ticker, session, h)."""
    out: Dict = {"n_trades": int(len(tr)),
                 "n_censored": int((tr["status"] == HT.DB_CENSORED).sum()) if len(tr) else 0}
    e = tr[tr["status"].isin([HT.DB_TP, HT.DB_SL, HT.DB_EXPIRED])]
    out["n_listings"] = int(e["ticker"].nunique()) if len(e) else 0
    if len(e) == 0:
        return out
    st, so = e["status"].to_numpy(), e["status_opt"].to_numpy()
    r = e["ret"].to_numpy(dtype=float)
    months = SH.month_key(e["session"])
    out["n_months"] = int(len(np.unique(months)))
    days = e["days"].to_numpy(dtype=float)
    out.update(pct_tp=float((st == HT.DB_TP).mean()), pct_sl=float((st == HT.DB_SL).mean()),
               pct_expired=float((st == HT.DB_EXPIRED).mean()), pct_tp_opt=float((so == HT.DB_TP).mean()),
               pct_ambiguous=float(e["ambiguous"].astype(bool).mean()),
               median_days_tp=_f(np.median(days[st == HT.DB_TP])) if (st == HT.DB_TP).any() else None,
               median_days_exit=_f(np.median(np.where(np.isfinite(days), days, e["h"].to_numpy(dtype=float)))),
               mean_expected_gain=_f(e["gain"].mean()))
    m = cluster_boot_mean(r, months, bs["B"], bs["seed"], bs["ci"])
    out.update(mean_gross=m["mean"], ci_lo=m.get("lo"), ci_hi=m.get("hi"),
               mean_gross_opt=_f(e["ret_opt"].mean()), median_gross=_f(np.median(r)))
    for c in GRID["costs_bps"]:
        out[f"mean_net_{c}"] = m["mean"] - c / 1e4
        out[f"expectancy_net_{c}"] = m["mean"] - c / 1e4
        out[f"profit_factor_net_{c}"] = _pf(r - c / 1e4)
    out.update(win_rate=float((r > 0).mean()), avg_win=_f(r[r > 0].mean()) if (r > 0).any() else None,
               avg_loss=_f(r[r <= 0].mean()) if (r <= 0).any() else None, profit_factor=_pf(r),
               mae_median=_f(np.median(e["mae"].to_numpy(dtype=float))), worst=_f(r.min()),
               mean_hold=_f(np.nanmean(e["hold"].to_numpy(dtype=float))) if e["hold"].notna().any() else None)
    return out


# ── the map ───────────────────────────────────────────────────────────────
TRADE_COLUMNS = ["population", "ticker", "session", "dd", "entry", "peak", "tp", "sl", "gain", "status",
                 "status_opt", "days", "ret", "ret_opt", "ambiguous", "gap", "mae", "hold", "h"]


class Listing:
    """Candidates and forward bars of one listing for one k (computed once, reused by every configuration)."""

    def __init__(self, ticker: str, population: str, raw: pd.DataFrame, adj: Optional[pd.DataFrame],
                 venue: V.Venue, k: int, h_max: int, mkt: Optional[pd.Series]):
        self.ticker, self.population = ticker, population
        self.cand = candidates(raw, adj, venue, k, h_max, mkt)
        self.n = len(self.cand)
        if self.n:
            self.pos = self.cand["pos"].to_numpy()
            self.fw = {c: HT.forward_matrix(raw[c].to_numpy(dtype=float), self.pos, h_max)
                       for c in ("open", "high", "low", "close", "dividend")}
            self.entry = self.cand["entry"].to_numpy(dtype=float)
            self.peak = self.cand["peak"].to_numpy(dtype=float)
            self.flags = {f: self.cand[f"f_{f}"].to_numpy(dtype=bool) for f in GRID["filters"]}

    def trades(self, h: int, mode: str, sl: float, gap: float, filters: Sequence[str]) -> Dict[str, pd.DataFrame]:
        """Per filter: the sequential non-overlapping trades of this configuration."""
        out: Dict[str, pd.DataFrame] = {}
        if not self.n:
            return out
        f = {c: v[:, :h] for c, v in self.fw.items()}
        dcum = np.nan_to_num(f["dividend"], nan=0.0).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            hold = (f["close"][:, -1] + dcum) / self.entry - 1.0
        lv = HT.barrier_levels(self.peak, self.entry, gap, sl)
        r = HT.double_barrier(self.entry, lv["tp"], lv["sl"], f["open"], f["high"], f["low"], f["close"],
                              f["dividend"], stop_mode=mode)
        days = r["days"]
        span = np.where(np.isfinite(days), days, h).astype(int)
        for flt in filters:
            sel = np.flatnonzero(self.flags[flt])
            if len(sel) == 0:
                continue
            kp = sel[sequential(self.pos[sel], span[sel])]
            out[flt] = pd.DataFrame({
                "population": self.population, "ticker": self.ticker,
                "session": self.cand["session"].to_numpy()[kp], "dd": self.cand["dd"].to_numpy()[kp],
                "entry": self.entry[kp], "peak": self.peak[kp], "tp": lv["tp"][kp], "sl": lv["sl"][kp],
                "gain": lv["expected_gain"][kp], "status": r["status"][kp], "status_opt": r["status_opt"][kp],
                "days": days[kp], "ret": r["ret"][kp], "ret_opt": r["ret_opt"][kp], "ambiguous": r["ambiguous"][kp],
                "gap": r["gap"][kp], "mae": r["mae"][kp], "hold": hold[kp], "h": h})
        return out


def drift(raw: pd.DataFrame, venue: V.Venue, h: int, h_max: int) -> np.ndarray:
    """H-session forward returns (dividends included) of every valid session of the window."""
    idx = raw.index
    first, last = pd.Timestamp(GRID["signal_first"]), last_t0(venue, h_max)
    pos = np.flatnonzero(np.asarray((idx >= first) & (idx <= last)) & SH.bar_valid(raw))
    if len(pos) == 0:
        return np.array([])
    c = HT.forward_matrix(raw["close"].to_numpy(dtype=float), pos, h)
    d = np.nan_to_num(HT.forward_matrix(raw["dividend"].to_numpy(dtype=float), pos, h), nan=0.0).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        x = (c[:, -1] + d) / raw["close"].to_numpy(dtype=float)[pos] - 1.0
    return x[np.isfinite(x)]


def compute(raw: Mapping[str, pd.DataFrame], adj: Mapping[str, pd.DataFrame], funds: pd.DataFrame,
            grid: Mapping = GRID) -> Dict:
    h_max = max(grid["horizons"])
    base = grid["base"]
    broad = list(funds.loc[(funds["sector"] == "broad") & (funds["asset_class"] == "equity"), "ticker"])
    rows: List[Dict] = []
    base_trades = pd.DataFrame(columns=TRADE_COLUMNS)
    n_total, last_session = 0, None
    lst = [(r["ticker"], SD.population(r), V.venue_for(r["ticker"], r["venue"])) for _, r in funds.iterrows()
           if r["ticker"] in raw]
    for k in grid["ks"]:
        mkt = market_drawdown(raw, broad, k)
        listings = [Listing(t, pop, raw[t], adj.get(t), v, k, h_max, mkt) for t, pop, v in lst]
        for h in grid["horizons"]:
            for mode in grid["stop_modes"]:
                for sl in grid["sl_pcts"]:
                    for gap in grid["tp_gaps"]:
                        per_filter: Dict[str, List[pd.DataFrame]] = {f: [] for f in grid["filters"]}
                        for L in listings:
                            for flt, df in L.trades(h, mode, sl, gap, grid["filters"]).items():
                                per_filter[flt].append(df)
                        for flt, parts in per_filter.items():
                            T = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=TRADE_COLUMNS)
                            if len(T):
                                SD.assert_rows_clean(T["session"], "trades")
                                n_total += len(T)
                                mx = pd.Timestamp(T["session"].max())
                                last_session = mx if last_session is None else max(last_session, mx)
                            cfg = {"k": k, "stop_mode": mode, "sl_pct": sl, "tp_gap": gap, "filter": flt, "h": h}
                            is_base = all(cfg[c] == base[c] for c in cfg)
                            if is_base:
                                base_trades = T.copy()
                            for pop in grid["populations"]:
                                g = T[T["population"] == pop] if len(T) else T
                                rec = {"population": pop, **cfg, **row_stats(g), "base": is_base}
                                rows.append(rec)
    grid_df = pd.DataFrame(rows).reindex(columns=ROW_COLUMNS).sort_values(GRID_COLUMNS).reset_index(drop=True)
    drifts: Dict = {}
    for t, pop, v in lst:
        for h in grid["horizons"]:
            drifts.setdefault((pop, h), []).append(drift(raw[t], v, h, h_max))
    drift_rows = []
    for (p, h), xs in sorted(drifts.items()):
        x = np.concatenate(xs) if xs else np.array([])
        drift_rows.append({"population": p, "h": h, "n": int(len(x)), "mean": float(x.mean()) if len(x) else None})
    py = []
    be = base_trades[base_trades["status"].isin([HT.DB_TP, HT.DB_SL, HT.DB_EXPIRED])]
    if len(be):
        years = pd.to_datetime(be["session"]).dt.year
        for (pop, y), g in be.groupby([be["population"], years]):
            r = g["ret"].to_numpy(dtype=float)
            py.append({"population": pop, "year": int(y), "n": int(len(g)),
                       "pct_tp": float((g["status"] == HT.DB_TP).mean()),
                       "pct_sl": float((g["status"] == HT.DB_SL).mean()), "mean_gross": float(r.mean()),
                       "mean_net_10": float(r.mean() - 0.001), "sum_gross": float(r.sum())})
    return {"grid": grid_df, "drift": pd.DataFrame(drift_rows), "per_year": pd.DataFrame(py),
            "base_trades": base_trades, "n_trades_total": int(n_total),
            "last_session": None if last_session is None else str(last_session.date())}


def run(path: Path = REGISTRY, root=None, results: Path = RESULTS) -> Dict:
    plan = check_plan(path)
    if _lines(path, "map"):
        raise SystemExit("the map line exists: the exploration was run once")
    raw, adj, funds = SH.load_panels(root)
    h_max = max(GRID["horizons"])
    last_exit = max(V.offset_session(V.venue_for(t, v), last_t0(V.venue_for(t, v), h_max), h_max)
                    for t, v in zip(funds["ticker"], funds["venue"]))
    SD.window_guard(date.fromisoformat(GRID["signal_first"]), last_exit.date())
    if last_exit >= pd.Timestamp(SD.cutoff_date()):
        raise HoldoutViolation(f"last exit {last_exit.date()} reaches the cutoff")
    graw, gadj, _ = SH.guard_panels(raw, adj, U.load_catalogue())
    res = compute(graw, gadj, funds)
    results.mkdir(parents=True, exist_ok=True)
    g = res["grid"]
    g.to_csv(results / "grid.csv", index=False, float_format="%.6g")
    res["per_year"].to_csv(results / "per_year.csv", index=False, float_format="%.6g")
    bt = res["base_trades"].copy()
    bt["session"] = pd.to_datetime(bt["session"]).dt.strftime("%Y-%m-%d")
    bt.to_csv(results / "trades_base.csv", index=False, float_format="%.6g")
    summary = {"study": STUDY, "label": LABEL_IT, "K_rows": int(len(g)), "K_planned": plan["config"]["K_rows"],
               "n_trades_total": res["n_trades_total"], "last_session": res["last_session"],
               "last_exit": str(last_exit.date()), "drift": res["drift"].to_dict(orient="records"),
               "base_rows": g[g["base"]].to_dict(orient="records")}
    (results / "summary.json").write_text(json.dumps(registry._clean(summary), indent=1), encoding="utf-8")
    files = {fn: SD.sha256_file(results / fn) for fn in ("grid.csv", "per_year.csv", "trades_base.csv",
                                                         "summary.json")}
    registry.append_trial(
        f"{STUDY}.map", label="exploratory", config={"results_sha256": files, "K_rows": int(len(g))},
        dataset_window={"signal_first": GRID["signal_first"], "last_session": res["last_session"],
                        "last_exit": str(last_exit.date())},
        metrics={"base_rows": summary["base_rows"], "drift": summary["drift"], "pass_fail": None},
        note="Line 2 (" + LABEL_IT + "): the map on the frozen panels (results/ sha256 above); no pass/fail.",
        path=path)
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="etf_scanner.explore_rebound_drivers", description=LABEL_IT)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    p = sub.add_parser("run")
    p.add_argument("--root", default=None)
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        e = write_plan()
        print(f"plan line {e['entry_hash'][:12]}: K_rows = {n_rows()}")
        return 0
    s = run(root=a.root)
    print(json.dumps({k: s[k] for k in ("K_rows", "n_trades_total", "last_session", "last_exit")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
