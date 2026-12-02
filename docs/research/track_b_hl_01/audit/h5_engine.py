"""
audit/h5_engine.py — independent re-implementation of the H5 cells of TRACK_B_HL_01 (written from scratch; it does not import
backend/crypto/hlb). It implements the SPECIFICATION given in docs/research/TRACK_B_HL_01.md and the registry
(registry_audit.jsonl line 0, section point1):

  features  logret_b = ln(C_b / last valid close before b); sigma = EWMA of logret^2 (half-life 30 bars, seeded with the mean
            of the first 30 squared returns, floor 0.2 %); adv = rolling median over 30 bars of v*c (zeros where no candle);
            age = bars since the first candle; eligible = age >= 30 & adv >= 200 000 & close and sigma valid; tier = terciles of
            adv among the eligible coins of the bar (0 small, 1 mid, 2 large)
  order     decision at the close of bar b with information of bars <= b: buy limit L = floor_tick(C_b exp(-k sigma_b));
            live during bar b+1; rejected if open_{b+1} <= L; no fill from a bar with n = 0 trades; filled iff
            low_{b+1} <= L exp(-delta sigma_b) - tick (strictly through, never on touch); exit at the close of bar b+1+h, taker
            with slip by tier
  book      K = 20 positions of 1/20 of the capital, gross cap 1, one position per coin, seeded random admission among the fills
            of one bar (seed 20261128, one numpy default_rng stream consumed in increasing fill bar), fixed notional
  costs     maker 1.5 bp, taker 4.5 bp (on the exit price), slip 5/15/30 bp by tier (large/mid/small), funding of the hours
            held: rows stamped at the hours f+1 .. f+23 of the fill day charged only when they are a cost (fill instant
            unknown), later rows always; the row stamped at the open of the fill day is not paid

`mask_n0=True` treats every bar with n = 0 as missing before any computation (registry A1).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
import pandas as pd

DAY_MS = 86_400_000
HOUR_MS = 3_600_000
SLIP = {0: 0.0030, 1: 0.0015, 2: 0.0005}
MAKER, TAKER = 0.00015, 0.00045
SEED = 20261128


class Panel:
    def __init__(self, df: pd.DataFrame, meta: dict, mask_n0: bool = False):
        df = df.copy()
        if mask_n0:
            df = df[df["n"] > 0]
        self.coins = sorted(df["coin"].unique())
        t0, t1 = int(df["t"].min()), int(df["t"].max())
        self.t_open = np.arange(t0, t1 + 1, DAY_MS, dtype=np.int64)
        nc, nb = len(self.coins), len(self.t_open)
        ci = {c: i for i, c in enumerate(self.coins)}
        r = df["coin"].map(ci).to_numpy()
        j = ((df["t"].to_numpy(np.int64) - t0) // DAY_MS).astype(np.int64)

        def put(col, fill):
            a = np.full((nc, nb), fill, dtype=np.float64)
            a[r, j] = df[col].to_numpy(np.float64)
            return a

        self.o, self.h, self.l, self.c = put("o", np.nan), put("h", np.nan), put("l", np.nan), put("c", np.nan)
        self.v, self.n = put("v", 0.0), put("n", 0.0)
        m = {u["name"]: u for u in meta["universe"]}
        self.szd = np.array([float(m[c]["szDecimals"]) for c in self.coins])
        self.maxlev = np.array([float(m[c]["maxLeverage"]) for c in self.coins])
        self.delisted = np.array([bool(m[c].get("isDelisted", False)) for c in self.coins])

    @property
    def shape(self):
        return self.c.shape


# ----------------------------------------------------------------------------------------------- features
def log_returns(c: np.ndarray) -> np.ndarray:
    out = np.full(c.shape, np.nan)
    for i in range(c.shape[0]):
        last = np.nan
        for b in range(c.shape[1]):
            if np.isfinite(c[i, b]):
                if np.isfinite(last):
                    out[i, b] = np.log(c[i, b] / last)
                last = c[i, b]
    return out


def ewma_sigma(r: np.ndarray, hl: float = 30.0, seed: int = 30, floor: float = 0.002) -> np.ndarray:
    lam = 0.5 ** (1.0 / hl)
    out = np.full(r.shape, np.nan)
    for i in range(r.shape[0]):
        var, cnt, acc = np.nan, 0, 0.0
        for b in range(r.shape[1]):
            x = r[i, b]
            if np.isfinite(x):
                cnt += 1
                if cnt <= seed:
                    acc += x * x
                    if cnt == seed:
                        var = acc / seed
                else:
                    var = lam * var + (1 - lam) * x * x
            if cnt >= seed:
                out[i, b] = np.sqrt(var)
    return np.where(np.isfinite(out), np.maximum(out, floor), np.nan)


def features(p: Panel, min_age: int = 30, min_adv: float = 200_000.0, adv_days: int = 30) -> dict:
    r = log_returns(p.c)
    sig = ewma_sigma(r)
    notional = np.where(np.isfinite(p.c), p.v * p.c, 0.0)
    adv = pd.DataFrame(notional.T).rolling(adv_days, min_periods=adv_days).median().to_numpy().T
    first = np.array([np.argmax(np.isfinite(p.c[i])) if np.isfinite(p.c[i]).any() else p.shape[1] for i in range(p.shape[0])])
    age = np.arange(p.shape[1])[None, :] - first[:, None]
    elig = (age >= min_age) & np.isfinite(p.c) & np.isfinite(sig) & (np.nan_to_num(adv) >= min_adv)
    tier = np.full(p.shape, -1, dtype=np.int64)
    advz = np.nan_to_num(adv)
    for b in range(p.shape[1]):
        e = np.flatnonzero(elig[:, b])
        if e.size:
            o = e[np.argsort(advz[e, b], kind="stable")]
            tier[o, b] = np.minimum((3 * np.arange(o.size)) // o.size, 2)
    return dict(logret=r, sigma=sig, adv=adv, age=age, eligible=elig, tier=tier)


def tick_size(px: np.ndarray, szd: np.ndarray) -> np.ndarray:
    """Hyperliquid perp price grid: at most 5 significant figures and at most 6 - szDecimals decimals; integers always valid."""
    px = np.asarray(px, float)
    dec_sig = 4 - np.floor(np.log10(px))
    dec = np.minimum(6 - szd, dec_sig)
    return np.where(dec < 0, 1.0, 10.0 ** (-np.maximum(dec, 0)))


# ----------------------------------------------------------------------------------------------- candidates
def candidates(p: Panel, f: dict, *, k: float, tiers, delta: float = 0.0) -> pd.DataFrame:
    nc, nb = p.shape
    mask = f["eligible"] & np.isin(f["tier"], list(tiers)) & np.isfinite(f["sigma"])
    mask[:, nb - 1] = False
    ci, b = np.nonzero(mask)
    fb = b + 1
    sig = f["sigma"][ci, b]
    raw = p.c[ci, b] * np.exp(-k * sig)
    tk = tick_size(raw, p.szd[ci])
    lim = np.floor(raw / tk + 1e-9) * tk
    o1, l1, n1 = p.o[ci, fb], p.l[ci, fb], p.n[ci, fb]
    present = np.isfinite(o1) & (n1 > 0)
    accepted = present & (o1 > lim)
    thr = lim * np.exp(-delta * sig) - tk
    filled = accepted & (l1 <= thr)
    sel = np.flatnonzero(filled)
    return pd.DataFrame(dict(ci=ci[sel], dec=b[sel], fill=fb[sel], limit=lim[sel], tick=tk[sel], sigma=sig[sel],
                             tier=f["tier"][ci[sel], b[sel]], low=l1[sel], open=o1[sel],
                             n_orders=int(ci.size), n_accepted=int(accepted.sum())))


# ----------------------------------------------------------------------------------------------- book
def admission(c: pd.DataFrame, h: int, nb: int, K: int = 20, cap: float = 1.0, seed: int = SEED) -> np.ndarray:
    rng = np.random.default_rng(seed)
    w0 = 1.0 / K
    exit_bar = np.minimum(c["fill"].to_numpy() + h, nb - 1)
    order = np.lexsort((np.arange(len(c)), c["fill"].to_numpy()))
    fillb = c["fill"].to_numpy()
    coin = c["ci"].to_numpy()
    acc = np.zeros(len(c), bool)
    active = np.zeros(nb + 1)
    busy = {}
    i = 0
    while i < order.size:
        f = fillb[order[i]]
        j = i
        while j < order.size and fillb[order[j]] == f:
            j += 1
        grp = order[i:j]
        grp = grp[rng.permutation(grp.size)]
        room = cap - active[f]
        for q in grp:
            cc = coin[q]
            if busy.get(cc, -1) >= f:
                continue
            if room + 1e-12 < w0:
                continue
            acc[q] = True
            room -= w0
            busy[cc] = exit_bar[q]
            active[f:exit_bar[q] + 1] += w0
        i = j
    return acc


def funding_arrays(fund: pd.DataFrame, coins) -> Dict[str, Dict[int, float]]:
    out: Dict[str, Dict[int, float]] = {}
    for c, g in fund.groupby("coin"):
        out[c] = dict(zip((g["time"].to_numpy(np.int64) // HOUR_MS).tolist(), g["rate"].tolist()))
    return out


def run_cell(p: Panel, f: dict, *, k: float, tiers, h: int, delta: float = 0.0, fund: Optional[pd.DataFrame] = None,
             K: int = 20, cap: float = 1.0, funding_from_trades: Optional[pd.DataFrame] = None) -> Tuple[pd.DataFrame, pd.DataFrame, dict]:
    nc, nb = p.shape
    cand = candidates(p, f, k=k, tiers=tiers, delta=delta)
    exit_ok = (cand["fill"] + h) <= nb - 1  # holdings truncated by the end of the window are dropped (as registered)
    cand = cand[exit_ok].reset_index(drop=True)
    acc = admission(cand, h, nb, K=K, cap=cap)
    tr = cand[acc].reset_index(drop=True)
    w = 1.0 / K
    closes = p.c.copy()
    for i in range(nc):  # forward-fill of the last valid close (marks of holdings through a bar without candle)
        s = pd.Series(closes[i]).ffill().to_numpy()
        closes[i] = s
    fr = funding_arrays(fund, p.coins) if fund is not None else None
    rows = []
    bar_net = np.zeros(nb)
    bar_gross = np.zeros(nb)
    bar_fee = np.zeros(nb)
    bar_slip = np.zeros(nb)
    bar_fund = np.zeros(nb)
    for q in range(len(tr)):
        ci, fb, E, tier = int(tr.at[q, "ci"]), int(tr.at[q, "fill"]), float(tr.at[q, "limit"]), int(tr.at[q, "tier"])
        e = fb + h
        path = closes[ci, fb:e + 1]
        Ce = path[-1]
        X = Ce * (1 - SLIP[tier])
        prev = np.concatenate([[E], path[:-1]])
        incr = (path - prev) / E
        slip_cost = (Ce - X) / E
        fee_in, fee_out = MAKER, TAKER * X / E
        fund_by_bar = np.zeros(h + 1)
        if fr is not None:
            Hf = int(p.t_open[fb] // HOUR_MS)
            He_end = int(p.t_open[e] // HOUR_MS) + 23
            d = fr.get(p.coins[ci], {})
            for hr in range(Hf + 1, He_end + 1):
                pay = -d.get(hr, 0.0)  # long: pays when the rate is positive
                if hr <= Hf + 23:
                    pay = min(pay, 0.0)
                fund_by_bar[min(max((hr - Hf) // 24, 0), h)] += pay
        net = incr.sum() - slip_cost - fee_in - fee_out + fund_by_bar.sum()
        sl = slice(fb, e + 1)
        bar_gross[sl] += w * incr
        bar_net[sl] += w * incr
        bar_net[e] -= w * (slip_cost + fee_out)
        bar_net[fb] -= w * fee_in
        bar_net[sl] += w * fund_by_bar
        bar_fee[fb] -= w * fee_in
        bar_fee[e] -= w * fee_out
        bar_slip[e] -= w * slip_cost
        bar_fund[sl] += w * fund_by_bar
        rows.append((p.coins[ci], int(p.t_open[fb]), int(p.t_open[e] + DAY_MS - 1), E, float(Ce), float(X), tier, float(tr.at[q, "sigma"]),
                     float(incr.sum()), float(slip_cost), fee_in, fee_out, float(fund_by_bar.sum()), float(net)))
    trades = pd.DataFrame(rows, columns=["coin", "fill_open_ms", "exit_close_ms", "entry", "close_exit", "exit_px", "tier", "sigma",
                                         "gross", "slip_cost", "fee_in", "fee_out", "funding", "net"])
    daily = pd.DataFrame(dict(day=(p.t_open // DAY_MS).astype(np.int64), net=bar_net, gross=bar_gross, fee=bar_fee, slip=bar_slip,
                              funding=bar_fund))
    info = dict(n_candidates=int(len(cand)), n_accepted=int(acc.sum()), n_orders=int(cand["n_orders"].iloc[0]) if len(cand) else 0)
    return trades, daily, info


def load_inputs(raw: Path, mask_n0: bool = False) -> Panel:
    df = pd.read_parquet(raw / "candles_1d.parquet")
    meta = json.loads((raw / "meta.json").read_text())
    return Panel(df, meta, mask_n0=mask_n0)
