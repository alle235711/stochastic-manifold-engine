# flake8: noqa: E501
"""
docs/research/direction/quickcheck_f1_binance.py — quick check behind docs/research/DIRECTION.md (2026-11-13).

ONE pass over `explore_v1`, DISCOVERY period only (2020-01-01 <= t < 2025-01-01), read only through
`research.datakit.loader.load`. Exploratory; every cell computed here is declared below BEFORE the run and is
logged in docs/research/direction/registry_direction.jsonl (own hash chain, `research.registry.append_trial`).

Pre-declared (written before looking at any outcome):
  Events, family A (the F1 definition, unchanged): per symbol, funding rate strictly below the expanding p-quantile
    of its own history (>= 270 earlier settlements), p in {1 %, 5 %}, tail `lo`; plus `hi` at p = 1 % as a reference;
    24 h declustering; entry at the Open of the hourly bar after the settlement; exit at the Open H hours later.
  Events, family B (absolute carry): rate normalised to 8 h (rate * 8 / interval) <= theta,
    theta in {-0.10 %, -0.25 %, -0.50 %, -1.00 %}; same declustering, entry and exit.
  H = 24 h (primary); 8 h and 72 h only for family A, p = 1 %, tail lo.
  Per event (position = long perpetual, notional 1): simple price return rA, funding received k, BTCUSDT perpetual
    return m over the same window, beta = OLS slope of the perp's hourly returns on BTC's over the 720 bars before
    the entry (>= 360 pairs), hedged price leg hA = rA - beta * m, spread proxy S = mean(Corwin-Schultz, Abdi-Ranaldo)
    on the 24 closed bars before the entry (crypto.f1.spread), fee f = 0.0005 per side (taker, crypto/fees.json).
    Net (pessimistic taker) = gross - (2 f + S) for the alt leg and - beta * (2 f + S_btc) for the hedge; stress: 2 S.
    Spot twin (when the dataset has one and the causal hourly correlation is >= 0.9 on >= 200 earlier bars):
    rB, basis change db = log-return difference, k + db.
  Inference: mean over events; standard error = 7-day block bootstrap (B = 2000, seed 20261113).
  Daily book (per cell): K = 10 slots of weight 1/10 of the capital, an event is skipped when 10 are open, the net
    return of an event is booked on its exit day; daily mean, sd, Sharpe, Newey-West SE, Kelly growth bound.
Nothing after 2024-12-31 is read; no parameter is tuned on the outcome; no second pass.

Run (from backend/):  DATAKIT_ROOT=<explore_v1> ../venv/bin/python ../docs/research/direction/quickcheck_f1_binance.py
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from crypto.events import carry_long, decluster, extreme_flags  # noqa: E402
from crypto.f1.build import HourlyGrid  # noqa: E402
from crypto.f1.carry import normalize_settlement_ms  # noqa: E402
from crypto.f1.spread import combine, trailing_spreads  # noqa: E402
from research import registry  # noqa: E402
from research.datakit import layout  # noqa: E402
from research.datakit.loader import load  # noqa: E402

HOUR = 3_600_000
DAY = 24 * HOUR
DISC_END = layout.PERIODS["discovery"][1]
FEE = 0.0005
SEED = 20261113
B = 2000
K_SLOTS = 10
REG = HERE / "registry_direction.jsonl"

CELLS = (
    [("A", "p1_lo", 24), ("A", "p5_lo", 24), ("A", "p1_hi", 24), ("A", "p1_lo", 8), ("A", "p1_lo", 72)]
    + [("B", f"th{t}", 24) for t in ("0.10", "0.25", "0.50", "1.00")]
)


def grid_of(kind: str, sym: str):
    try:
        k = load(kind, symbols=[sym])
    except Exception as e:  # unknown symbol for this kind
        if type(e).__name__ in ("UnknownSymbolError", "DatakitError"):
            return None
        raise
    return HourlyGrid.from_klines(k) if len(k) else None


def simple_ret(g: HourlyGrid, a_ms, b_ms):
    pa, pb = g.open_at(a_ms), g.open_at(b_ms)
    with np.errstate(invalid="ignore", divide="ignore"):
        return pb / pa - 1.0


def beta_before(g: HourlyGrid, btc: HourlyGrid, entry_ms: int, bars: int = 720, min_pairs: int = 360) -> float:
    t = entry_ms - np.arange(bars, -1, -1) * HOUR
    a, b = g.open_at(t), btc.open_at(t)
    with np.errstate(invalid="ignore", divide="ignore"):
        ra, rb = a[1:] / a[:-1] - 1.0, b[1:] / b[:-1] - 1.0
    ok = np.isfinite(ra) & np.isfinite(rb)
    if ok.sum() < min_pairs:
        return float("nan")
    ra, rb = ra[ok], rb[ok]
    v = float(np.var(rb))
    return float(np.cov(ra, rb, bias=True)[0, 1] / v) if v > 0 else float("nan")


def corr_before(g: HourlyGrid, s: HourlyGrid, entry_ms: int, min_pairs: int = 200) -> float:
    lo = max(g.t0, s.t0)
    if entry_ms - lo < (min_pairs + 1) * HOUR:
        return float("nan")
    t = np.arange(lo, entry_ms + 1, HOUR)
    a, b = g.open_at(t), s.open_at(t)
    with np.errstate(invalid="ignore", divide="ignore"):
        ra, rb = np.diff(np.log(a)), np.diff(np.log(b))
    ok = np.isfinite(ra) & np.isfinite(rb)
    if ok.sum() < min_pairs:
        return float("nan")
    return float(np.corrcoef(ra[ok], rb[ok])[0, 1])


def block_boot(y: np.ndarray, entry_ms: np.ndarray, rng) -> tuple:
    ok = np.isfinite(y)
    y, e = y[ok], entry_ms[ok]
    if y.size < 5:
        return (float("nan"),) * 3 + (int(y.size),)
    blk = (e // (7 * DAY)).astype(np.int64)
    ids, inv = np.unique(blk, return_inverse=True)
    s = np.bincount(inv, weights=y, minlength=ids.size)
    c = np.bincount(inv, minlength=ids.size).astype(float)
    draw = rng.integers(0, ids.size, size=(B, ids.size))
    means = s[draw].sum(1) / np.maximum(c[draw].sum(1), 1.0)
    return float(y.mean()), float(means.std(ddof=1)), float(np.median(y)), int(y.size)


def nw_se(x: np.ndarray) -> float:
    T = x.size
    L = int(math.floor(4 * (T / 100.0) ** (2.0 / 9.0)))
    d = x - x.mean()
    v = float(d @ d) / T
    for j in range(1, L + 1):
        v += 2.0 * (1.0 - j / (L + 1.0)) * float(d[j:] @ d[:-j]) / T
    return math.sqrt(max(v, 0.0) / T)


def daily_book(entry: np.ndarray, exit_: np.ndarray, net: np.ndarray, first_day: int, last_day: int) -> dict:
    ok = np.isfinite(net)
    entry, exit_, net = entry[ok], exit_[ok], net[ok]
    order = np.argsort(entry, kind="stable")
    open_exits: list = []
    days = np.zeros(last_day - first_day + 1)
    taken = skipped = 0
    conc = []
    for i in order:
        open_exits = [x for x in open_exits if x > entry[i]]
        if len(open_exits) >= K_SLOTS:
            skipped += 1
            continue
        open_exits.append(exit_[i])
        conc.append(len(open_exits))
        taken += 1
        days[int(exit_[i] // DAY) - first_day] += net[i] / K_SLOTS
    mu, sd = float(days.mean()), float(days.std(ddof=1))
    return {
        "days": int(days.size), "taken": taken, "skipped_full": skipped,
        "mean_daily": mu, "sd_daily": sd, "sharpe_daily": mu / sd if sd > 0 else None,
        "sharpe_annual": mu / sd * math.sqrt(365) if sd > 0 else None, "nw_se": nw_se(days),
        "kelly_leverage": mu / sd**2 if sd > 0 else None, "kelly_growth_per_day": mu * mu / (2 * sd * sd) if sd > 0 else None,
        "frac_days_with_exit": float((days != 0).mean()), "mean_open_at_entry": float(np.mean(conc)) if conc else None,
        "worst_day": float(days.min()), "best_day": float(days.max()),
    }


def main() -> None:
    t_start = time.time()
    uni = load("universe")
    symbols = sorted(uni["symbol"].tolist())
    btc = grid_of("klines_perp", "BTCUSDT")
    btc_cs, btc_ar = trailing_spreads(btc.close, btc.high, btc.low, np.arange(btc.n))
    btc_S = combine(btc_cs, btc_ar)
    rows = {c: [] for c in CELLS}
    counts = {c: {"flagged": 0, "after_exit_cut": 0} for c in CELLS}
    n_sym = 0
    for si, sym in enumerate(symbols):
        f = load("funding", symbols=[sym])
        if not len(f):
            continue
        g = grid_of("klines_perp", sym)
        if g is None:
            continue
        n_sym += 1
        ct = normalize_settlement_ms(f["calc_time"].to_numpy())
        o = np.argsort(ct, kind="stable")
        ct = ct[o]
        rt = f["last_funding_rate"].to_numpy(float)[o]
        iv = f["funding_interval_hours"].to_numpy(float)[o]
        iv = np.where(np.isfinite(iv) & (iv > 0), iv, 8.0)
        r8 = rt * 8.0 / iv
        spot = grid_of("klines_spot", sym)
        cs, ar = trailing_spreads(g.close, g.high, g.low, np.arange(g.n))
        S_all = combine(cs, ar)
        flags = {}
        for p in (0.01, 0.05):
            hi, lo = extreme_flags(rt, p, min_history=270, mode="expanding")
            flags[f"p{int(p * 100)}_lo"] = lo
            flags[f"p{int(p * 100)}_hi"] = hi
        for th in ("0.10", "0.25", "0.50", "1.00"):
            flags[f"th{th}"] = r8 <= -float(th) / 100.0
        for cell in CELLS:
            fam, name, H = cell
            idx = np.flatnonzero(flags[name])
            if not idx.size:
                continue
            keep = decluster(ct[idx].tolist(), 24 * HOUR)
            idx = idx[keep]
            counts[cell]["flagged"] += int(idx.size)
            entry = (ct[idx] // HOUR) * HOUR + HOUR
            exit_ = entry + H * HOUR
            okw = exit_ < DISC_END
            idx, entry, exit_ = idx[okw], entry[okw], exit_[okw]
            counts[cell]["after_exit_cut"] += int(idx.size)
            if not idx.size:
                continue
            rA = simple_ret(g, entry, exit_)
            k = -carry_long(ct, rt, entry, H)
            m = simple_ret(btc, entry, exit_)
            gi = g.index(entry)
            S = np.where((gi >= 0) & (gi < g.n), S_all[np.clip(gi, 0, g.n - 1)], np.nan)
            bi = btc.index(entry)
            Sb = np.where((bi >= 0) & (bi < btc.n), btc_S[np.clip(bi, 0, btc.n - 1)], np.nan)
            for j in range(idx.size):
                beta = float("nan") if sym == "BTCUSDT" else beta_before(g, btc, int(entry[j]))
                rB = db = float("nan")
                if spot is not None:
                    c = corr_before(g, spot, int(entry[j]))
                    if np.isfinite(c) and c >= 0.9:
                        sa, sb = spot.open_at(entry[j]), spot.open_at(exit_[j])
                        pa, pb = g.open_at(entry[j]), g.open_at(exit_[j])
                        if all(np.isfinite(x) and x > 0 for x in (sa, sb, pa, pb)):
                            rB = float(sb / sa - 1.0)
                            db = float(np.log(pb / pa) - np.log(sb / sa))
                rows[cell].append((sym, int(entry[j]), int(exit_[j]), float(rt[idx[j]]), float(r8[idx[j]]), float(rA[j]),
                                   float(k[j]), float(m[j]), beta, float(S[j]), float(Sb[j]), rB, db))
        if si % 50 == 0:
            print(f"[{time.time() - t_start:6.0f}s] {si}/{len(symbols)} {sym}", flush=True)

    rng = np.random.default_rng(SEED)
    first_day = layout.PERIODS["discovery"][0] // DAY
    last_day = DISC_END // DAY - 1
    out = {"window": "discovery 2020-01-01 <= t < 2025-01-01", "n_symbols_with_data": n_sym, "fee_per_side": FEE,
           "seed": SEED, "B": B, "cells": {}}
    for cell in CELLS:
        fam, name, H = cell
        r = rows[cell]
        tag = f"{fam}:{name}:H{H}"
        if not r:
            out["cells"][tag] = {"n": 0}
            continue
        sym = np.array([x[0] for x in r])
        a = np.array([x[1:] for x in r], float)
        entry, exit_ = a[:, 0].astype(np.int64), a[:, 1].astype(np.int64)
        rate, r8, rA, k, m, beta, S, Sb, rB, db = (a[:, i] for i in range(2, 12))
        sign = -1.0 if name.endswith("_hi") else 1.0  # the fade: long on lo, short on hi
        price = sign * rA
        carry = sign * k
        hedged_price = sign * (rA - beta * m)
        gross = price + carry
        gross_h = hedged_price + carry
        cost_alt = 2 * FEE + S
        cost_h = np.abs(beta) * (2 * FEE + Sb)
        net = gross - cost_alt
        net_h = gross_h - cost_alt - cost_h
        net_h_stress = gross_h - (2 * FEE + 2 * S) - np.abs(beta) * (2 * FEE + 2 * Sb)
        days = entry // DAY
        ud, cnt = np.unique(days, return_counts=True)
        res = {"n_events": int(len(r)), "n_symbols": int(np.unique(sym).size), "n_event_days": int(ud.size),
               "sum_md2_over_n": float((cnt.astype(float) ** 2).sum() / cnt.sum()), "max_in_a_day": int(cnt.max()),
               "median_rate": float(np.median(rate)), "median_rate_8h_eq": float(np.median(r8)),
               "n_no_price": int((~np.isfinite(rA)).sum()), "n_no_beta": int((np.isfinite(rA) & ~np.isfinite(beta)).sum()),
               "n_no_spread": int((np.isfinite(rA) & ~np.isfinite(S)).sum()), "median_beta": float(np.nanmedian(beta)),
               "median_spread_proxy": float(np.nanmedian(S)), "legs": {}, "by_year": {}}
        legs = {"carry": carry, "price": price, "hedged_price": hedged_price, "gross": gross, "gross_hedged": gross_h,
                "net": net, "net_hedged": net_h, "net_hedged_stress2S": net_h_stress,
                "spot_price": sign * rB, "basis_change": sign * db, "carry_plus_basis": np.where(np.isfinite(db), carry + sign * db, np.nan),
                "spot_hedged": sign * (rB - beta * m)}
        for nm, y in legs.items():
            mu, se, med, n = block_boot(y, entry, rng)
            sd = float(np.nanstd(y, ddof=1)) if n > 1 else float("nan")
            res["legs"][nm] = {"n": n, "mean": mu, "se_block7d": se, "t": (mu / se if se and se > 0 else None), "median": med, "sd": sd}
        yrs = (entry // DAY).astype("datetime64[D]").astype("datetime64[Y]").astype(int) + 1970
        for y in sorted(set(yrs.tolist())):
            mk = (yrs == y) & np.isfinite(net_h)
            res["by_year"][str(y)] = {"n": int(mk.sum()), "carry": float(np.nanmean(carry[mk])) if mk.any() else None,
                                      "hedged_price": float(np.nanmean(hedged_price[mk])) if mk.any() else None,
                                      "net_hedged": float(np.nanmean(net_h[mk])) if mk.any() else None,
                                      "net_unhedged": float(np.nanmean(net[mk])) if mk.any() else None}
        res["book_net_hedged"] = daily_book(entry, exit_, net_h, first_day, last_day)
        res["book_net_unhedged"] = daily_book(entry, exit_, net, first_day, last_day)
        res["book_gross_hedged"] = daily_book(entry, exit_, gross_h, first_day, last_day)
        out["cells"][tag] = res
        registry.append_trial(
            "direction.quickcheck_f1_binance", label="exploratory",
            config={"family": fam, "cell": name, "H": H, "fee": FEE, "K_slots": K_SLOTS, "B": B, "seed": SEED, "hedge": "BTCUSDT perp, beta 720 bars"},
            dataset_window={"dataset": "explore_v1", "period": "discovery", "from": "2020-01-01", "to_exclusive": "2025-01-01"},
            metrics={"n_events": res["n_events"], "net_hedged_mean": res["legs"]["net_hedged"]["mean"], "net_hedged_t": res["legs"]["net_hedged"]["t"],
                     "carry_mean": res["legs"]["carry"]["mean"], "hedged_price_mean": res["legs"]["hedged_price"]["mean"],
                     "book_net_hedged_mean_daily": res["book_net_hedged"]["mean_daily"], "book_net_hedged_sharpe_annual": res["book_net_hedged"]["sharpe_annual"]},
            note="quick check for docs/research/DIRECTION.md", path=REG,
        )
    out["elapsed_s"] = round(time.time() - t_start, 1)
    (HERE / "quickcheck_f1_binance.json").write_text(json.dumps(out, indent=1, allow_nan=True))  # NaN -> null afterwards (strict JSON in the repo)
    print(json.dumps({k: (v if k != "cells" else "...") for k, v in out.items()}))


if __name__ == "__main__":
    os.environ.setdefault("DATAKIT_ROOT", str(HERE.parents[3] / "quantdesk-data" / "explore_v1"))
    main()
