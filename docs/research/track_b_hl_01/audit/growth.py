"""
audit/growth.py — points 4-6: tail rules, Kelly/leverage, block bootstrap with the liquidation model, stress-frequency scenario, power.
Definitions registered in registry_audit.jsonl lines 1 (B0) and 3 (B2) before any number here was computed.

Day return at leverage L and end e of the bracket (cross margin):
    L <= L*_t(e, k=1)  ->  rho_t = L r_t            (r_t = daily net of the unit book, 1/20 per slot, study costs and funding)
    L  > L*_t(e, k=1)  ->  liquidation: the engine's outcome table (stress days: minute-level model; other days: closed form at the daily lows);
                           equity after execution at the pessimistic exit price < 2/3 MM  =>  backstop  =>  equity 0 (ruin, absorbing)
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import day_level as DL  # noqa: E402
import h5_engine as E  # noqa: E402
from dsr_audit import emax, nw_lag, nw_lrv  # noqa: E402

LO, HI = 19430, 20454
SEED = 20261202
BLOCK = 10


def kelly_closes(r: np.ndarray, grid=None) -> float:
    grid = np.arange(0.05, 20.0001, 0.05) if grid is None else grid
    best, bm = -np.inf, 0.0
    for m in grid:
        x = 1 + m * r
        if np.any(x <= 0):
            break
        g = float(np.mean(np.log(x)))
        if g > best:
            best, bm = g, float(m)
    return bm


def build_day_tables(p, f, cell_spec, cap, fund, mmr, stress_tab):
    """Returns r (T,), days (T,), Lstar_ref (T,), Lstar_pess (T,) at k=1 and k=1.5 + eq tables for stress days."""
    tr, daily, _ = E.run_cell(p, f, **cell_spec, fund=fund, cap=cap)
    d = daily[(daily.day >= LO) & (daily.day < HI)].reset_index(drop=True)
    pdy = DL.per_day(p, f, tr, mmr).set_index("day")
    T = len(d)
    out = dict(days=d.day.to_numpy(), r=d.net.to_numpy(), Ls_pess={1.0: np.full(T, np.inf), 1.5: np.full(T, np.inf)},
               Ls_ref={1.0: np.full(T, np.inf), 1.5: np.full(T, np.inf)})
    date_of = {int(x): str(pd.to_datetime(int(x) * 86400, unit="s").date()) for x in d.day}
    stress = {}
    for i, day in enumerate(d.day.to_numpy()):
        day = int(day)
        if day in pdy.index:
            for k in (1.0, 1.5):
                out["Ls_pess"][k][i] = pdy.loc[day, f"L_star_k{k}"]
                out["Ls_ref"][k][i] = pdy.loc[day, f"L_star_k{k}"]  # non-stress days: the registered rule for both ends
        s = stress_tab.get(date_of[day])
        if s and s.get("n_positions", 0) > 0:
            out["Ls_pess"][1.0][i] = s["L_star"]["i_d"]["k1.0"]
            out["Ls_pess"][1.5][i] = s["L_star"]["i_d"]["k1.5"]
            out["Ls_ref"][1.0][i] = s["L_star"]["ref"]["k1.0"]
            out["Ls_ref"][1.5][i] = s["L_star"]["ref"]["k1.5"]
            stress[i] = s
    out["stress"] = stress
    out["is_stress"] = np.array([i in stress for i in range(T)])
    out["date"] = [date_of[int(x)] for x in d.day]
    return out


def day_returns(tab, L: float, end: str) -> np.ndarray:
    """rho_t (T,), np.nan where the account is ruined by a liquidation on that day."""
    Ls = tab["Ls_ref" if end == "ref" else "Ls_pess"][1.0]
    rho = L * tab["r"]
    ruin = L > Ls
    rho = np.where(ruin, np.nan, rho)
    return rho


def simulate(rho_pool: np.ndarray, n_paths: int = 10000, days: int = 365, block: int = BLOCK, seed: int = SEED, idx_pool=None):
    rng = np.random.default_rng(seed)
    T = rho_pool.size
    nb = -(-days // block)
    final = np.empty(n_paths)
    liq = np.zeros(n_paths, bool)
    mdd = np.empty(n_paths)
    for k in range(n_paths):
        st = rng.integers(0, T, size=nb)
        idx = ((st[:, None] + np.arange(block)[None, :]) % T).ravel()[:days]
        x = rho_pool[idx]
        if np.isnan(x).any():
            liq[k] = True
            final[k] = 0.0
            mdd[k] = 1.0
            continue
        w = np.cumprod(1 + x)
        if (1 + x <= 0).any() or (w <= 0).any():
            final[k] = 0.0
            mdd[k] = 1.0
            liq[k] = True
            continue
        final[k] = w[-1]
        pk = np.maximum.accumulate(np.concatenate([[1.0], w]))
        mdd[k] = float(np.max(1 - np.concatenate([[1.0], w]) / pk))
    return dict(p_x2=float(np.mean(final >= 2.0)), p_below_half=float(np.mean(final < 0.5)), p_liquidation=float(np.mean(liq)),
                median=float(np.median(final)), q05=float(np.quantile(final, 0.05)), median_mdd=float(np.median(mdd)))


def simulate_stressed(tab, L: float, end: str, rate_per_year: float, n_paths: int = 10000, days: int = 365, seed: int = SEED):
    """Stratified: the number of stress days of a year ~ Poisson(rate); stress days drawn uniformly from the discovery stress pool, the
    rest i.i.d. from the non-stress pool (the autocorrelation of the net series is ~0, so i.i.d. is the declared simplification)."""
    rho = day_returns(tab, L, end)
    st = np.flatnonzero(tab["is_stress"])
    ns = np.flatnonzero(~tab["is_stress"])
    rng = np.random.default_rng(seed)
    final = np.empty(n_paths)
    liq = np.zeros(n_paths, bool)
    for k in range(n_paths):
        n_s = min(rng.poisson(rate_per_year), days)
        x = np.concatenate([rho[rng.choice(st, n_s)], rho[rng.choice(ns, days - n_s)]])
        if np.isnan(x).any():
            liq[k] = True
            final[k] = 0.0
            continue
        final[k] = float(np.prod(1 + x))
    return dict(p_x2=float(np.mean(final >= 2.0)), p_below_half=float(np.mean(final < 0.5)), p_liquidation=float(np.mean(liq)),
                median=float(np.median(final)), rate_per_year=rate_per_year)
