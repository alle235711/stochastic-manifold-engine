"""
research/listing_age/study.py — gates E1 (discovery) and C1 (validation, one shot) + T1 (target), with registry lines.

Order enforced here: prereg (line 1) -> E1 -> [amendments] -> C1.start (frozen trial) -> C1. `c1` refuses unless E1
passed, refuses if a C1.start line already exists (one shot), and reads validation only through the loader with the
entry_hash of its own C1.start line (frozen) as trial_id.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from research import registry

from . import rules
from .book import BookResult, run_book
from .data import Panel, build_panel
from .stats import kelly_lambda, regress_on, summarize


def _registry_lines(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    registry.verify(path)  # a broken hash chain stops every gate (RegistryError)
    return registry.read_trials(path)


def _voided(lines: List[Dict[str, Any]]) -> set:
    return {e["config"].get("voids") for e in lines if e.get("study", "").startswith(f"{rules.STUDY}.amendment")}


def _find(lines: List[Dict[str, Any]], study: str) -> List[Dict[str, Any]]:
    return [e for e in lines if e.get("study") == study]


def _days(grid: np.ndarray, lo: int, hi: int) -> np.ndarray:
    t = grid[:-1]
    return (t >= lo) & (t <= hi)


def event_level(res: BookResult, panel: Panel, mask: np.ndarray) -> Dict[str, Any]:
    """Per listing: sum over its short days of (short return incl. funding) + hedge-basket return, unit notional."""
    A = panel.arrays
    with np.errstate(invalid="ignore", divide="ignore"):
        R = np.where(np.isfinite(A["vwap"]) & np.isfinite(A["exit_px"]), A["exit_px"] / A["vwap"] - 1.0, 0.0)
    f = np.where(np.isfinite(A["fund_unit"]), A["fund_unit"], 0.0)
    W = res.weights
    short = (W < 0) & mask[:, None]
    per_day = (-R + f) * short + res.bench_hedge[:, None] * short  # short leg net of funding, minus hedge (long)
    tot = per_day.sum(axis=0)
    ndays = short.sum(axis=0)
    have = ndays > 0
    x = tot[have]
    if x.size == 0:
        return {"n_listings": 0}
    order = np.argsort(x)[::-1]
    s = float(x.sum())
    syms = np.array(panel.symbols)[have]
    return {
        "n_listings": int(x.size),
        "mean_excess_per_listing": float(x.mean()),
        "median_excess_per_listing": float(np.median(x)),
        "share_positive": float(np.mean(x > 0)),
        "top5_share_of_total": float(x[order[:5]].sum() / s) if s != 0 else None,
        "mean_without_top5": float(np.delete(x, order[:5]).mean()) if x.size > 5 else None,
        "worst5": [[str(syms[i]), float(x[i])] for i in order[::-1][:5]],
        "best5": [[str(syms[i]), float(x[i])] for i in order[:5]],
        "note": "arithmetic sum over the listing's short days of (-R - (-fund)) + hedge basket return; unit notional",
    }


def book_report(res: BookResult, panel: Panel, mask: np.ndarray, lambdas: List[float]) -> Dict[str, Any]:
    r = res.r_net[mask]
    out: Dict[str, Any] = {"net": summarize(r, lambdas=lambdas)}
    out["gross"] = summarize(res.r_gross[mask], boot=False)
    out["legs_mean_per_day"] = {k: float(v[mask].mean()) for k, v in res.legs.items()}
    out["exposure"] = {
        "mean_n_short": float(res.n_short[mask].mean()),
        "mean_n_hedge": float(res.n_hedge[mask].mean()),
        "days_flat": int(np.sum(np.abs(res.weights[mask]).sum(axis=1) == 0)),
        "mean_turnover_per_day": float(res.turnover[mask].mean()),
        "worst_stress_day": float(res.stress[mask].min()) if mask.any() else None,
        "stress_q01": float(np.quantile(res.stress[mask], 0.01)) if mask.any() else None,
    }
    out["benchmarks_mean_per_day"] = {
        "cash": 0.0,
        "bh_hedge_set_eq": float(res.bench_hedge[mask].mean()),
        "bh_short_assets_eq": float(res.bench_short_assets[mask].mean()),
        "bh_btc": float(res.bench_btc[mask].mean()),
    }
    out["benchmarks_growth_per_day"] = {
        "bh_hedge_set_eq": summarize(res.bench_hedge[mask], boot=False)["growth"]["1"]["growth_per_day"],
        "bh_btc": summarize(res.bench_btc[mask], boot=False)["growth"]["1"]["growth_per_day"],
        "bh_short_assets_eq": summarize(res.bench_short_assets[mask], boot=False)["growth"]["1"]["growth_per_day"],
    }
    out["regression_on_bh_hedge_set"] = regress_on(r, res.bench_hedge[mask])
    out["regression_on_btc"] = regress_on(r, res.bench_btc[mask])
    by_year: Dict[str, Any] = {}
    years = pd.to_datetime(panel.grid[:-1], unit="ms", utc=True).year.to_numpy()
    for y in sorted(set(years[mask].tolist())):
        mk = mask & (years == y)
        s = summarize(res.r_net[mk], boot=False)
        by_year[str(y)] = {"T": s["T"], "mean": s.get("mean"), "t_nw": s.get("t_nw"), "sharpe": s.get("sharpe_annual")}
    out["by_year"] = by_year
    out["event_level"] = event_level(res, panel, mask)
    return out


def _write(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, default=float) + "\n")


def run_e1(reg_path: Path, out_dir: Path, root: Optional[Path] = None) -> Dict[str, Any]:
    lines = _registry_lines(reg_path)
    if not _find(lines, f"{rules.STUDY}.prereg"):
        raise RuntimeError("no pre-registration line in the registry")
    prev = _find(lines, f"{rules.STUDY}.E1")
    if prev:
        if prev[-1]["entry_hash"] not in _voided(lines):
            raise RuntimeError("E1 already registered: a rerun needs an amendment line that voids it")
    lo, hi = rules.WINDOWS.e1
    panel = build_panel(lo, hi, period="discovery", root=root)
    if panel.rows_read["klines_perp"] == 0 or not panel.symbols:
        raise RuntimeError("no klines read: refusing to register an empty E1")
    mask = _days(panel.grid, lo, hi)
    results: Dict[str, Any] = {"window": [lo, hi], "symbols": len(panel.symbols), "rows_read": panel.rows_read}
    prim = run_book(panel.arrays, rules.PRIMARY, panel.btc)
    r = prim.r_net[mask]
    lam = kelly_lambda(float(r.mean()), float(r.var(ddof=1)))
    lambdas = sorted({1.0, lam, 2.0, 3.0})
    results["primary"] = book_report(prim, panel, mask, lambdas)
    results["lambda_star"] = lam
    s = results["primary"]["net"]
    passed = bool(s["mean"] > 0 and s["t_nw"] >= rules.GATES.e1_min_t)
    results["E1"] = {"pass": passed, "mean": s["mean"], "t_nw": s["t_nw"], "threshold_t": rules.GATES.e1_min_t}
    results["secondary"] = {}
    for name, rule in rules.SECONDARY.items():
        res = run_book(panel.arrays, rule, panel.btc)
        results["secondary"][name] = book_report(res, panel, mask, [1.0])
    _write(out_dir / "e1.json", results)
    registry.append_trial(
        f"{rules.STUDY}.E1",
        label="exploratory",
        config={"rule": asdict(rules.PRIMARY), "gate": "mean > 0 and NW t >= 2.0", "frozen": False},
        dataset_window={"period": "discovery", "days": [lo, hi]},
        metrics={"pass": passed, "net": {k: s[k] for k in ("T", "mean", "se_nw", "t_nw", "sharpe_annual", "mde")},
                 "lambda_star": lam, "legs": results["primary"]["legs_mean_per_day"]},
        note="primary book on discovery; E1 decides whether validation is ever read",
        path=reg_path,
    )
    for name in rules.SECONDARY:
        sn = results["secondary"][name]["net"]
        registry.append_trial(
            f"{rules.STUDY}.E1.secondary.{name}",
            label="exploratory",
            config={"rule": asdict(rules.SECONDARY[name]), "frozen": False},
            dataset_window={"period": "discovery", "days": [lo, hi]},
            metrics={k: sn.get(k) for k in ("T", "mean", "se_nw", "t_nw", "sharpe_annual")},
            note="secondary: reported, never a gate, never promoted",
            path=reg_path,
        )
    return results


def run_c1(reg_path: Path, out_dir: Path, root: Optional[Path] = None) -> Dict[str, Any]:
    lines = _registry_lines(reg_path)
    e1 = [e for e in _find(lines, f"{rules.STUDY}.E1") if e["entry_hash"] not in _voided(lines)]
    if not e1 or not e1[-1]["metrics"].get("pass"):
        raise RuntimeError("E1 did not pass (or was not run): validation is not read")
    if _find(lines, f"{rules.STUDY}.C1.start"):
        raise RuntimeError("C1 already started: one shot only")
    lam = float(e1[-1]["metrics"]["lambda_star"])
    amendments = [e["entry_hash"] for e in lines if e.get("study", "").startswith(f"{rules.STUDY}.amendment")]
    cfg = dict(rules.preregistration_config())
    cfg.update(frozen=True, e1_entry=e1[-1]["entry_hash"], lambda_star=lam, amendments=amendments)
    start = registry.append_trial(
        f"{rules.STUDY}.C1.start",
        label="confirmatory",
        config=cfg,
        dataset_window={"period": "validation", "c1": list(rules.WINDOWS.c1), "tail": list(rules.WINDOWS.tail)},
        metrics={"event": "C1.start", "returns_computed": 0},
        note="frozen trial: its entry_hash is the trial_id of every validation read of this study",
        path=reg_path,
    )
    lo, hi = rules.WINDOWS.c1[0], rules.WINDOWS.tail[1]
    panel = build_panel(lo, hi, period="validation", warmup_days=rules.WINDOWS.warmup_days,
                        trial_id=start["entry_hash"], registry_path=reg_path, root=root)
    if panel.rows_read["klines_perp"] == 0 or not panel.symbols:
        raise RuntimeError("no klines read: C1 cannot be evaluated (the C1.start line stays; report it)")
    m_c1 = _days(panel.grid, *rules.WINDOWS.c1)
    m_tail = _days(panel.grid, *rules.WINDOWS.tail)
    lambdas = sorted({1.0, lam, 2.0, 3.0})
    prim = run_book(panel.arrays, rules.PRIMARY, panel.btc)
    results: Dict[str, Any] = {"symbols": len(panel.symbols), "rows_read": panel.rows_read, "lambda_star": lam}
    results["primary_c1"] = book_report(prim, panel, m_c1, lambdas)
    s = results["primary_c1"]["net"]
    passed = bool(s["mean"] > 0 and s["t_nw"] >= rules.GATES.c1_min_t)
    label = "confermato" if passed else (
        "non confermato (potenza)" if (s["mean"] > 0 and s["mde"] > s["mean"]) else "non confermato")
    g_lam = s["growth"][f"{lam:g}"]
    target = bool(passed and g_lam["growth_per_day"] >= rules.GATES.target_growth_per_day)
    results["C1"] = {"pass": passed, "label": label, "mean": s["mean"], "t_nw": s["t_nw"], "mde": s["mde"]}
    results["T1"] = {"evaluated": passed, "reached": target, "lambda_star": lam, "growth": g_lam,
                     "target_growth_per_day": rules.GATES.target_growth_per_day}
    results["primary_tail"] = book_report(prim, panel, m_tail, [1.0])
    results["secondary_c1"] = {}
    for name, rule in rules.SECONDARY.items():
        res = run_book(panel.arrays, rule, panel.btc)
        results["secondary_c1"][name] = book_report(res, panel, m_c1, [1.0])
    _write(out_dir / "c1.json", results)
    registry.append_trial(
        f"{rules.STUDY}.C1",
        label="confirmatory",
        config={"trial_id": start["entry_hash"], "rule": asdict(rules.PRIMARY), "frozen": True},
        dataset_window={"period": "validation", "days": list(rules.WINDOWS.c1)},
        metrics={"pass": passed, "label": label, "net": {k: s[k] for k in ("T", "mean", "se_nw", "t_nw", "sharpe_annual", "mde")},
                 "T1": results["T1"], "legs": results["primary_c1"]["legs_mean_per_day"]},
        note="one shot; no variant afterwards",
        path=reg_path,
    )
    for name in rules.SECONDARY:
        sn = results["secondary_c1"][name]["net"]
        registry.append_trial(
            f"{rules.STUDY}.C1.secondary.{name}",
            label="exploratory",
            config={"rule": asdict(rules.SECONDARY[name]), "frozen": False},
            dataset_window={"period": "validation", "days": list(rules.WINDOWS.c1)},
            metrics={k: sn.get(k) for k in ("T", "mean", "se_nw", "t_nw", "sharpe_annual")},
            note="secondary on the C1 window: reported only",
            path=reg_path,
        )
    return results
