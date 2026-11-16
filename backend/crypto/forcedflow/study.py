# flake8: noqa: E501
"""
crypto/forcedflow/study.py — orchestration of the gates (I/O: reads the Binance / Kraken caches, writes results and
registry lines). The maths is in events.py, stats.py, execution.py, portfolio.py; the rules in rules.py.

Steps (CLI `python -m crypto.forcedflow events|confirm|transfer|replay|portfolio`):
  events    R★ on both Binance windows (no price after T is read) -> events_<universe>.parquet, events_2025.csv
  confirm   C1, ONE SHOT (refused if the registry already has a C1 line): outcomes, bootstrap, gate; label confirmatory
  transfer  G1 on Kraken 1-minute trade candles
  replay    G2 on Kraken prints (primary + sensitivities)
  portfolio G3 on 1000 USDT
Every evaluated configuration appends one line to docs/crypto/forcedflow/registry_forcedflow.jsonl.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from crypto import holdout
from research.registry import append_trial, read_trials

from . import binance as B
from .events import cell_col, detect, outcomes
from .execution import eligible_mask, replay_event, transfer_return
from .portfolio import Leg, MinuteBook, im_rate_for, simulate
from .rules import (STUDY, ExecutionRule, Gates, OutcomeRule, PortfolioRule, PRIMARY_UNIVERSE, StatsRule, Windows,
                    CoverageRule, kraken_symbol, preregistration)
from .stats import bar_values, cluster_bootstrap, daily_stats, newey_west_se, without_best_days

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
WORK = BACKEND / "data" / "crypto" / "forcedflow"
RESULTS = REPO / "docs" / "crypto" / "forcedflow" / "results"
REGISTRY = REPO / "docs" / "crypto" / "forcedflow" / "registry_forcedflow.jsonl"
CELLS = [OutcomeRule().primary, *OutcomeRule().secondary]
PRIMARY = cell_col(*OutcomeRule().primary)
CRASH_DAY = "2025-10-10"
FUNDING_START_MS = int(pd.Timestamp("2025-11-12", tz="UTC").timestamp() * 1000)  # Kraken public funding history starts 2025-11-11 23:00
IN_SAMPLE_D1H48 = 0.00898  # DIRECTION_2 §4.4: mean per event-bar, d=1, 4 h (in sample)
MIN_MS = 60_000


def _ts(iso: str) -> pd.Timestamp:
    return pd.Timestamp(iso.replace("Z", "+00:00"))


def _ms(t) -> int:
    return int(pd.Timestamp(t).timestamp() * 1000)


def _write(name: str, obj) -> Path:
    RESULTS.mkdir(parents=True, exist_ok=True)
    p = RESULTS / name
    p.write_text(json.dumps(obj, indent=1, default=str))
    return p


def _register(study_suffix: str, label: str, metrics: dict, config: dict, note: str) -> str:
    e = append_trial(f"{STUDY}.{study_suffix}", label=label, metrics=metrics, config=config,
                     dataset_window={"binance": [list(w) for w in Windows().binance_confirm], "kraken": list(Windows().kraken)},
                     note=note, path=REGISTRY)
    return e["entry_hash"]


# ── universes ─────────────────────────────────────────────────────────────────────────────────────────────────────
def broad_symbols() -> List[str]:
    try:
        return [s for s in B.broad_universe() if s not in PRIMARY_UNIVERSE]
    except Exception:  # noqa: BLE001 — the broad universe is reported only; a missing input means "not run"
        return []


def _first_listed() -> Dict[str, pd.Timestamp]:
    try:
        u = pd.read_csv(B.EXPLORE_UNIVERSE)
        return {r.symbol: pd.Timestamp(r.first_ts, tz="UTC") if pd.Timestamp(r.first_ts).tzinfo is None else pd.Timestamp(r.first_ts)
                for r in u.itertuples()}
    except Exception:  # noqa: BLE001
        return {}


# ── events (no outcome) ───────────────────────────────────────────────────────────────────────────────────────────
def build_events(universe: str = "primary") -> pd.DataFrame:
    syms = list(PRIMARY_UNIVERSE) if universe == "primary" else broad_symbols()
    windows = (0, 1) if universe == "primary" else (1,)
    rows, counts = [], {}
    for wi in windows:
        ws, we = (_ts(x) for x in Windows().binance_confirm[wi])
        for s in syms:
            close, oi, info = B.load_symbol_window(s, wi, B.DEFAULT_ROOT)
            if close.empty:
                counts[f"{s}|w{wi}"] = {"no_klines": True, **info}
                continue
            se = detect(s, close, oi, ws, we)
            counts[f"{s}|w{wi}"] = {**se.counts, **info}
            e = se.events.copy()
            e["window"] = wi
            rows.append(e)
    ev = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    if len(ev):
        ev["ksym"] = ev["symbol"].map(kraken_symbol)
        if universe == "broad":
            fl = _first_listed()
            ev["listed_90d"] = [bool(s in fl and T - fl[s] >= pd.Timedelta(days=90)) for s, T in zip(ev.symbol, ev["T"])]
    WORK.mkdir(parents=True, exist_ok=True)
    ev.to_parquet(WORK / f"events_{universe}.parquet")
    (WORK / f"events_{universe}_counts.json").write_text(json.dumps(counts, indent=1, default=str))
    if universe == "primary":
        k = ev[(ev.window == 1) & ev.eligible][["symbol", "ksym", "T"]].copy()
        k["T"] = k["T"].map(lambda t: pd.Timestamp(t).isoformat())
        k.to_csv(WORK / "events_2025.csv", index=False)
    tot = pd.DataFrame(counts).T.select_dtypes("number").sum().to_dict() if counts else {}
    summary = {"universe": universe, "events": int(len(ev)), "eligible": int(ev["eligible"].sum()) if len(ev) else 0,
               "event_bars_eligible": int(ev[ev.eligible]["T"].nunique()) if len(ev) else 0,
               "by_window": ev[ev.eligible].groupby("window")["T"].agg(["count", "nunique"]).to_dict() if len(ev) else {},
               "counts_total": tot}
    (WORK / f"events_{universe}_summary.json").write_text(json.dumps(summary, indent=1, default=str))
    return ev


def load_events(universe: str = "primary") -> pd.DataFrame:
    p = WORK / f"events_{universe}.parquet"
    if not p.exists():
        raise SystemExit(f"{p} missing: run `python -m crypto.forcedflow events --universe {universe}` first")
    ev = pd.read_parquet(p)
    ev["T"] = pd.to_datetime(ev["T"], utc=True)
    return ev


def with_outcomes(ev: pd.DataFrame) -> pd.DataFrame:
    """Reads prices AFTER T (Binance closes on the same grid): only C1 and the reports call it."""
    parts = []
    for (s, wi), g in ev[ev.eligible].groupby(["symbol", "window"]):
        ws, we = (_ts(x) for x in Windows().binance_confirm[int(wi)])
        close, _, _ = B.load_symbol_window(s, int(wi), B.DEFAULT_ROOT)
        parts.append(outcomes(close, g, ws, we, CELLS))
    return pd.concat(parts, ignore_index=True) if parts else ev.iloc[0:0]


# ── C1 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cell_report(ev: pd.DataFrame, col: str) -> dict:
    b = bar_values(ev, col)
    out = {"pooled": {**cluster_bootstrap(b), "without_best_days": without_best_days(b)}}
    for wi in (0, 1):
        bw = bar_values(ev[ev.window == wi], col)
        out[f"window{wi}"] = {**cluster_bootstrap(bw), "without_best_days": without_best_days(bw)}
    by_year = {}
    for y, g in b.groupby(b.index.year):
        by_year[str(y)] = {"n_bars": int(len(g)), "mean": float(g.mean())}
    out["by_year"] = by_year
    day = b[b.index.floor("D") == pd.Timestamp(CRASH_DAY, tz="UTC")]
    out["day_2025_10_10"] = {"n_bars": int(len(day)), "mean": float(day.mean()) if len(day) else None,
                             "sum": float(day.sum()) if len(day) else None}
    rest = b[b.index.floor("D") != pd.Timestamp(CRASH_DAY, tz="UTC")]
    out["without_2025_10_10"] = cluster_bootstrap(rest)
    out["coins_per_bar"] = float(ev[np.isfinite(ev[col])].groupby("T").size().mean()) if len(b) else None
    out["symbol_events"] = int(np.isfinite(ev[col]).sum())
    out["symbol_events_nan_outcome"] = int((~np.isfinite(ev[col].to_numpy(float))).sum())
    return out


def c1_decision(rep: dict) -> dict:
    p = rep["pooled"]
    reasons = []
    if p["mean"] is None or p["mean"] <= 0:
        reasons.append("pooled mean <= 0")
    if p["lb95"] is None or p["lb95"] <= 0:
        reasons.append("one-sided 95% lower bound <= 0")
    for wi in (0, 1):
        w = rep[f"window{wi}"]
        if w["n_bars"] >= CoverageRule().min_event_bars_per_window and (w["mean"] is None or w["mean"] <= 0):
            reasons.append(f"window {wi} mean <= 0 (n_bars={w['n_bars']})")
    wb = p["without_best_days"]["mean"]
    if wb is None or wb <= 0:
        reasons.append("pooled mean without the 5 best days <= 0")
    mde = p.get("mde")
    label = "confirmed" if not reasons else (
        "not confirmed (power): MDE larger than the in-sample estimate" if (mde is not None and mde > IN_SAMPLE_D1H48) else "not confirmed")
    return {"passed": not reasons, "fail_reasons": reasons, "label": label, "mde": mde, "in_sample_estimate": IN_SAMPLE_D1H48,
            "windows_evaluable_alone": [wi for wi in (0, 1) if rep[f"window{wi}"]["n_bars"] >= CoverageRule().min_event_bars_per_window]}


def events_fingerprint() -> dict:
    import hashlib
    p = WORK / "events_primary.parquet"
    ev = load_events("primary")
    return {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "events": int(len(ev)),
            "eligible": int(ev.eligible.sum()), "event_bars": int(ev[ev.eligible]["T"].nunique()),
            "by_window": {str(k): int(v) for k, v in ev[ev.eligible].groupby("window")["T"].nunique().items()}}


def _pinned_events_sha() -> Optional[str]:
    for t in read_trials(REGISTRY):
        if t["study"] == f"{STUDY}.amendment1":
            return t["metrics"]["events_primary"]["sha256"]
    return None


def _gate_passed(name: str) -> bool:
    rows = [t for t in read_trials(REGISTRY) if t["study"] == f"{STUDY}.{name}"]
    return bool(rows) and bool(rows[-1]["metrics"]["decision"]["passed"])


def _require(prev: str) -> None:
    """Amendment 1: each step runs only if the previous gate's registry line says it passed."""
    if not _gate_passed(prev):
        raise SystemExit(f"{prev} has not passed (or has not been run): stop rule, this step is not evaluated")


def confirm() -> dict:
    studies = {t["study"] for t in read_trials(REGISTRY)}
    if f"{STUDY}.C1" in studies or f"{STUDY}.C1.start" in studies:
        raise SystemExit("C1 is one-shot and is already started/in the registry: refusing to run it again")
    pin = _pinned_events_sha()
    fp = events_fingerprint()
    if pin is None or fp["sha256"] != pin:
        raise SystemExit("events_primary.parquet is not the one pinned by amendment 1: refusing")
    _register("C1.start", "confirmatory", {"status": "C1 started: no price after T read before this line", "events": fp},
              {"gate": Gates().C1}, "C1 start marker (one shot): written before any outcome is computed")
    ev = with_outcomes(load_events("primary"))
    res = {"cells": {}, "rule": Gates().C1}
    for d, h in CELLS:
        res["cells"][cell_col(d, h)] = _cell_report(ev, cell_col(d, h))
    res["decision"] = c1_decision(res["cells"][PRIMARY])
    broad_p = WORK / "events_broad.parquet"
    if broad_p.exists():
        eb = load_events("broad")
        eb = eb[eb.listed_90d] if "listed_90d" in eb else eb
        eb = with_outcomes(eb)
        prim25 = ev[ev.window == 1]
        allb = pd.concat([prim25, eb], ignore_index=True)
        res["broad_2025"] = {"broad_only": cluster_bootstrap(bar_values(eb, PRIMARY)),
                             "primary_plus_broad": cluster_bootstrap(bar_values(allb, PRIMARY)),
                             "symbols_with_events": int(eb.symbol.nunique())}
    else:
        res["broad_2025"] = "NOT RUN (broad download not available)"
    ev.to_parquet(WORK / "events_primary_outcomes.parquet")
    _write("c1_confirm.json", res)
    p = res["cells"][PRIMARY]["pooled"]
    h = _register("C1", "confirmatory",
                  {"decision": res["decision"], "primary": {k: p[k] for k in ("n_bars", "n_days", "mean", "se", "lb95", "mde", "t")},
                   "without_best_days": p["without_best_days"], "window0": {k: res["cells"][PRIMARY]["window0"][k] for k in ("n_bars", "mean", "lb95")},
                   "window1": {k: res["cells"][PRIMARY]["window1"][k] for k in ("n_bars", "mean", "lb95")}},
                  {"gate": Gates().C1, "cell": "d=1,h=48", "universe": "primary"},
                  "C1 one-shot confirmation on Binance (both windows pooled); full output results/c1_confirm.json")
    res["registry_entry"] = h
    _write("c1_confirm.json", res)
    return res


# ── Kraken helpers ────────────────────────────────────────────────────────────────────────────────────────────────
def _store():
    from .kraken import KrakenStore
    return KrakenStore()


def _instruments(store) -> Dict[str, dict]:
    raw = store.instruments()
    if isinstance(raw, dict):
        return raw
    return {i["symbol"]: i for i in raw}


def kraken_events(ev: pd.DataFrame) -> pd.DataFrame:
    e = ev[(ev.window == 1) & ev.eligible].copy()
    return e.sort_values(["T", "symbol"]).reset_index(drop=True)


def _candles(store, ksym: str, kind: str) -> pd.DataFrame:
    """Amendment 1: Kraken 1-minute TRADE candles with volume 0 are placeholders flat at the previous close (no trade
    happened): they are dropped, so the 5-minute staleness cap of G1 and the stale marks of G3 behave as declared."""
    df = store.candles(ksym, kind, 0, holdout.holdout_start_ms())
    if kind == "trade" and "volume" in df:
        df = df[df["volume"].to_numpy(float) > 0]
    return df.sort_values("ts_ms").drop_duplicates("ts_ms").reset_index(drop=True)


def _opening_ms(store) -> Dict[str, int]:
    out = {}
    for k, i in _instruments(store).items():
        od = i.get("openingDate")
        if od:
            out[k] = int(pd.Timestamp(od).timestamp() * 1000)
    return out


# ── G1 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def transfer() -> dict:
    _require("C1")
    store = _store()
    p = WORK / "events_primary_outcomes.parquet"
    if not p.exists():
        raise SystemExit("run confirm first (G1 is evaluated only after C1 passed)")
    ev = kraken_events(pd.read_parquet(p).assign(T=lambda x: pd.to_datetime(x["T"], utc=True)))
    cache = {k: _candles(store, k, "trade") for k in ev.ksym.unique()}
    for d, h in CELLS:
        vals = []
        for r in ev.itertuples():
            c = cache[r.ksym]
            vals.append(transfer_return(c.ts_ms.to_numpy(np.int64), c.close.to_numpy(float), _ms(r.T), d, h))
        ev[f"K_d{d}_h{h}"] = vals
    res = {"rule": Gates().G1, "cells": {}}
    for d, h in CELLS:
        kc, bc = f"K_d{d}_h{h}", cell_col(d, h)
        sub = ev[np.isfinite(ev[kc]) & np.isfinite(ev[bc])]
        kb, bb = bar_values(sub, kc), bar_values(sub, bc)
        res["cells"][kc] = {"kraken": cluster_bootstrap(kb), "binance_same_events": cluster_bootstrap(bb),
                            "symbol_events": int(len(sub)), "symbol_events_without_kraken_value": int(len(ev) - len(sub)),
                            "kraken_without_2025_10_10": cluster_bootstrap(kb[kb.index.floor("D") != pd.Timestamp(CRASH_DAY, tz="UTC")])}
    c = res["cells"]["K_d1_h48"]
    mk, mb = c["kraken"]["mean"], c["binance_same_events"]["mean"]
    reasons = []
    if mk is None or mk <= 0:
        reasons.append("Kraken mean <= 0")
    if mk is not None and mb is not None and mk < 0.5 * mb:
        reasons.append("Kraken mean < half of Binance on the same events")
    res["decision"] = {"passed": not reasons, "fail_reasons": reasons}
    ev.to_parquet(WORK / "events_g1.parquet")
    res["registry_entry"] = _register("G1", "exploratory", {"decision": res["decision"], "kraken": c["kraken"], "binance_same_events": c["binance_same_events"]},
                                      {"gate": Gates().G1}, "G1 transfer to Kraken trade candles")
    _write("g1_transfer.json", res)
    return res


# ── G2 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _prints(store, ksym: str):
    df = store.executions(ksym, 0, holdout.holdout_start_ms())
    df = df.sort_values("ts_ms", kind="stable")
    m = eligible_mask(df["maker_order_type"].astype(str).tolist())
    e = df[m]
    return (e.ts_ms.to_numpy(float), e.price.to_numpy(float), e.taker_side.to_numpy(int), e.usd_value.to_numpy(float),
            int((~m).sum()))


def _covered_until(cov, t_ms: float) -> Optional[float]:
    for a, b in cov:
        if a <= t_ms < b:
            return float(b)
    return None


def replay_fills(ev: pd.DataFrame, store, *, d: int, h: int, latency_s: float, fee: float,
                 min_usd: float = 333.0) -> pd.DataFrame:
    rows = []
    cache: Dict[str, tuple] = {}
    opening = _opening_ms(store)
    for r in ev.itertuples():
        k = r.ksym
        if k not in cache:
            tr = _candles(store, k, "trade")
            fu = store.funding(k).sort_values("ts_ms")
            cache[k] = (_prints(store, k), tr, fu, store.covered_exec_windows(k))
        (pts, ppx, pside, pusd, n_not_book), tr, fu, cov = cache[k]
        T = _ms(r.T)
        listed = (k in opening and opening[k] < T) if opening else len(tr[(tr.ts_ms >= T - 10 * MIN_MS) & (tr.ts_ms < T + 10 * MIN_MS)]) > 0
        t_dec = T + d * 300_000
        t_x = t_dec + h * 300_000
        fill = replay_event(pts, ppx, T, d, h, latency_s=latency_s, fee=fee,
                            covered_until_ms=_covered_until(cov, t_x + latency_s * 1000),
                            candle_open_ms=tr.ts_ms.to_numpy(np.int64), candle_low=tr.low.to_numpy(float),
                            fund_ts=fu.ts_ms.to_numpy(np.int64), fund_rate=fu.relative_rate.to_numpy(float),
                            pr_side=pside, pr_usd=pusd, min_usd=min_usd)
        a = np.searchsorted(pts, t_dec + latency_s * 1000, "left")
        b = np.searchsorted(pts, t_dec + latency_s * 1000 + 60_000, "right")
        buy_usd = float(np.nansum(pusd[a:b][pside[a:b] == 1]))
        a2 = np.searchsorted(pts, t_x + latency_s * 1000, "left")
        b2 = np.searchsorted(pts, t_x + latency_s * 1000 + 60_000, "right")
        sell_usd = float(np.nansum(pusd[a2:b2][pside[a2:b2] == -1]))
        cov_entry = _covered_until(cov, t_dec + latency_s * 1000) is not None
        rows.append({"symbol": r.symbol, "ksym": k, "T": r.T, "r15": r.r15, "listed": listed, "entry_window_fetched": cov_entry,
                     "executed": fill.executed and listed, "p_buy": fill.p_buy, "p_sell": fill.p_sell, "gross": fill.gross,
                     "net": fill.net if listed else np.nan, "funding": fill.funding, "funding_missing_hours": fill.funding_missing_hours,
                     "exit_mode": fill.exit_mode, "n_entry_prints": fill.n_entry_prints, "n_exit_prints": fill.n_exit_prints,
                     "t_entry": fill.t_entry_ms, "t_exit": fill.t_exit_ms, "taker_buy_usd_entry_window": buy_usd,
                     "taker_sell_usd_exit_window": sell_usd, "min_usd": min_usd,
                     "funding_covered": bool(T >= FUNDING_START_MS),
                     "binance_R": getattr(r, cell_col(d, h)) if hasattr(r, cell_col(d, h)) else np.nan})
    return pd.DataFrame(rows)


def _g2_summary(f: pd.DataFrame) -> dict:
    lst = f[f.listed]
    ex = lst[lst.executed]
    b = bar_values(ex, "net")
    bs = cluster_bootstrap(b)
    return {"symbol_events": int(len(f)), "listed": int(len(lst)), "executed": int(len(ex)),
            "executable_share": float(len(ex) / len(lst)) if len(lst) else None,
            "entry_window_not_fetched": int((~lst.entry_window_fetched).sum()),
            "net": {**bs, "without_best_days": without_best_days(b)},
            "gross_mean_per_bar": float(bar_values(ex, "gross").mean()) if len(ex) else None,
            "binance_R_same_events_per_bar": float(bar_values(ex, "binance_R").mean()) if len(ex) else None,
            "exit_modes": ex.exit_mode.value_counts().to_dict(), "funding_mean": float(ex.funding.mean()) if len(ex) else None,
            "funding_missing_hours_share": float((ex.funding_missing_hours > 0).mean()) if len(ex) else None,
            "taker_buy_usd_entry_window_quantiles": ex.taker_buy_usd_entry_window.quantile([0.05, 0.25, 0.5]).to_dict() if len(ex) else {},
            "share_entry_window_buy_usd_below": {str(x): float((ex.taker_buy_usd_entry_window < x).mean()) for x in (333, 1000, 3000)} if len(ex) else {},
            "without_2025_10_10": cluster_bootstrap(b[b.index.floor("D") != pd.Timestamp(CRASH_DAY, tz="UTC")]),
            "funding": _funding_report(ex)}


def _funding_report(ex: pd.DataFrame) -> dict:
    """Amendment 1: Kraken funding exists only from 2025-11-11 23:00. Reported: (a) the net on the events with
    T >= 2025-11-12 only; (b) if the mean funding paid on those is > 0, the net with that mean imputed to the others."""
    if not len(ex) or "funding_covered" not in ex:
        return {}
    cov = ex[ex.funding_covered]
    fbar = float(cov.funding.mean()) if len(cov) else float("nan")
    out = {"events_covered": int(len(cov)), "events_uncovered": int(len(ex) - len(cov)),
           "mean_funding_paid_covered": fbar, "net_covered_only": cluster_bootstrap(bar_values(cov, "net"))}
    if np.isfinite(fbar) and fbar > 0:
        imp = ex.copy()
        imp.loc[~imp.funding_covered, "net"] = imp.loc[~imp.funding_covered, "net"] - fbar
        out["net_with_imputed_funding"] = cluster_bootstrap(bar_values(imp, "net"))
    else:
        out["net_with_imputed_funding"] = "not needed: mean funding paid on covered events <= 0"
    return out


def replay(sensitivities: bool = False) -> dict:
    _require("G1")
    store = _store()
    p = WORK / "events_primary_outcomes.parquet"
    ev = kraken_events(pd.read_parquet(p).assign(T=lambda x: pd.to_datetime(x["T"], utc=True)))
    X = ExecutionRule()
    # (name, d, h, latency, fee, min_usd); size1000/2000/3000 feed G3 (per-cascade notional f x 1000 on one coin)
    configs = [("primary", 1, 48, X.latency_s, X.fee_taker, 333.0)]
    configs += [(f"size{n}", 1, 48, X.latency_s, X.fee_taker, float(n)) for n in (1000, 2000, 3000)]
    if sensitivities:
        configs += [("latency10", 1, 48, X.latency_sensitivity_s, X.fee_taker, 333.0),
                    ("cost1.5", 1, 48, X.latency_s, X.fee_taker * X.cost_multiplier_sensitivity, 333.0),
                    ("d0", 0, 48, X.latency_s, X.fee_taker, 333.0), ("h12", 1, 12, X.latency_s, X.fee_taker, 333.0),
                    ("d0_h12", 0, 12, X.latency_s, X.fee_taker, 333.0), ("no_size_check", 1, 48, X.latency_s, X.fee_taker, 0.0)]
    res = {"rule": Gates().G2, "amendment1": "entry executable only with >= min_usd of taker-buy prints in the window (333 USD primary)", "configs": {}}
    for name, d, h, L, fee, nmin in configs:
        f = replay_fills(ev, store, d=d, h=h, latency_s=L, fee=fee, min_usd=nmin)
        f.to_parquet(WORK / f"g2_fills_{name}.parquet")
        s = _g2_summary(f)
        res["configs"][name] = s
        if name == "primary":
            reasons = []
            n = s["net"]
            if n["mean"] is None or n["mean"] <= 0.0010:
                reasons.append("net mean per event-bar <= +0.10 %")
            if n["lb90"] is None or n["lb90"] <= 0:
                reasons.append("one-sided 90 % lower bound <= 0")
            if s["executable_share"] is None or s["executable_share"] < 0.90:
                reasons.append("executable share < 90 %")
            res["decision"] = {"passed": not reasons, "fail_reasons": reasons}
            s["registry_entry"] = _register("G2", "exploratory", {"decision": res["decision"], **{k: s[k] for k in ("listed", "executed", "executable_share")}, "net": n},
                                            {"gate": Gates().G2, "d": d, "h": h, "latency_s": L, "fee": fee, "min_usd": nmin}, "G2 replay on Kraken prints, primary")
        else:
            s["registry_entry"] = _register(f"G2.sensitivity.{name}", "exploratory", {"net": s["net"], "executable_share": s["executable_share"]},
                                            {"d": d, "h": h, "latency_s": L, "fee": fee, "min_usd": nmin}, f"G2 sensitivity {name} (reported only)")
    _write("g2_replay.json" if not sensitivities else "g2_replay_with_sensitivities.json", res)
    return res


# ── G3 ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _books(store, ksyms) -> Dict[str, MinuteBook]:
    out = {}
    for k in ksyms:
        tr = _candles(store, k, "trade")
        mk = _candles(store, k, "mark")
        idx = np.union1d(tr.ts_ms.to_numpy(np.int64), mk.ts_ms.to_numpy(np.int64))
        t = tr.set_index("ts_ms").reindex(idx)
        m = mk.set_index("ts_ms").reindex(idx)
        out[k] = MinuteBook(idx, t["low"].to_numpy(float), t["close"].to_numpy(float), m["low"].to_numpy(float))
    return out


def _legs(fills: pd.DataFrame, inst: Dict[str, dict], drop_day: Optional[str] = None) -> List[Leg]:
    f = fills[fills.listed].copy()
    if drop_day:
        f = f[pd.to_datetime(f["T"], utc=True).dt.floor("D") != pd.Timestamp(drop_day, tz="UTC")]
    cid = {t: i for i, t in enumerate(sorted(f["T"].unique()))}
    legs = []
    for r in f.itertuples():
        T = _ms(r.T)
        lv = inst.get(r.ksym, {}).get("retailMarginLevels")
        legs.append(Leg(cid[r.T], r.ksym, float(r.r15), T + 300_000, bool(r.executed), float(r.p_buy), float(r.p_sell),
                        float(r.t_entry), float(r.t_exit), float(r.funding) if np.isfinite(r.funding) else 0.0, im_rate_for(lv)))
    return legs


def _bh(store, ksyms, start: pd.Timestamp, end: pd.Timestamp) -> pd.Series:
    vals = {}
    for k in ksyms:
        dly = store.daily_trade(k).sort_values("ts_ms")
        s = pd.Series(dly.close.to_numpy(float),
                      index=pd.DatetimeIndex(pd.to_datetime((dly.ts_ms.to_numpy(np.int64) + 86_400_000), unit="ms", utc=True)))
        if _ms(start) not in set(dly.ts_ms.to_numpy(np.int64)):
            continue
        vals[k] = s
    df = pd.DataFrame(vals).sort_index()
    df = df[(df.index > start) & (df.index <= end)].ffill()
    v = (df / df.iloc[0]).mean(axis=1)
    v.attrs["n_coins"] = int(df.shape[1])
    return v


def g3() -> dict:
    """Amendment 1: the legs at f use the G2 fills computed with min_usd = f x 1000 USD (the whole cascade notional on
    one coin: pessimistic for the size check)."""
    _require("G2")
    store = _store()
    fills_by_f = {}
    for f_ in PortfolioRule().f_values:
        fl = pd.read_parquet(WORK / f"g2_fills_size{int(f_) * 1000}.parquet")
        fl["T"] = pd.to_datetime(fl["T"], utc=True)
        fills_by_f[f_] = fl
    fills = fills_by_f[PortfolioRule().f_values[0]]
    inst = _instruments(store)
    books = _books(store, fills.ksym.unique())
    ws, we = (_ts(x) for x in Windows().kraken)
    R = PortfolioRule()
    res = {"rule": Gates().G3, "runs": {}}
    bh = _bh(store, [kraken_symbol(s) for s in PRIMARY_UNIVERSE], ws, we)
    bh_ret = bh.pct_change().dropna()
    res["buy_and_hold"] = {"n_coins": int(bh.attrs.get("n_coins", 0)), **daily_stats(bh_ret, bh)}
    runs = [(f"f{int(f)}", f, None, None) for f in R.f_values]
    runs += [(f"f{int(f)}_stop8", f, R.stop_sensitivity, None) for f in R.f_values]
    runs += [(f"f{int(f)}_no_2025_10_10", f, None, CRASH_DAY) for f in R.f_values]
    for name, f, stop, drop in runs:
        legs = _legs(fills_by_f[f], inst, drop)
        r = simulate(legs, books, _ms(ws), _ms(we), f=f, stop=stop)
        st = daily_stats(r.daily_ret, r.nav)
        common = r.daily_ret.index.intersection(bh_ret.index)
        diff = r.daily_ret.loc[common] - bh_ret.loc[common]
        res["runs"][name] = {"growth_per_day": r.growth_per_day, "nav_end_usdt": r.nav_end_reconverted, **st,
                             "liquidations": r.liquidations, "stops": r.stops, "cascades": r.cascades,
                             "cascades_skipped": r.cascades_skipped, "legs_chosen": r.legs_chosen,
                             "legs_executed": r.legs_executed, "legs_unexecutable": r.legs_unexecutable,
                             "max_gross_x_nav": r.max_gross_x_nav,
                             "vs_buy_and_hold": {"mean_diff": float(diff.mean()), "se_nw": newey_west_se(diff.to_numpy())},
                             "log_tail": r.log[-5:]}
        r.nav.to_csv(WORK / f"g3_nav_{name}.csv")
    base = {k: res["runs"][f"f{k}"] for k in (1, 2, 3)}
    passing_f = [k for k, v in base.items() if v["growth_per_day"] >= 0.0010 and (v["mean_without_best"] or 0) > 0]
    reasons = []
    if not passing_f:
        reasons.append("no f in {1,2,3} with compound growth >= 0.10 %/day and positive mean without the 5 best days")
    liq = [k for k in (1, 2) if base[k]["liquidations"] > 0]
    if liq:
        reasons.append(f"liquidation at f in {liq}")
    res["decision"] = {"passed": not reasons, "fail_reasons": reasons, "passing_f": passing_f}
    res["registry_entry"] = _register("G3", "exploratory", {"decision": res["decision"], **{f"f{k}": {kk: base[k][kk] for kk in ("growth_per_day", "mean", "se_nw", "mde", "mean_without_best", "max_drawdown", "liquidations")} for k in (1, 2, 3)}},
                                      {"gate": Gates().G3, "portfolio": preregistration()["portfolio"]}, "G3 portfolio on 1000 USDT (f=1,2,3 + stop and 2025-10-10 sensitivities)")
    _write("g3_portfolio.json", res)
    return res
