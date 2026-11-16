"""Analysis of the DIRECTION_3 quick check (families A-D). See the pre-registration in quickcheck_tradfi.py.

Run through `python ../docs/research/direction_3/quickcheck_tradfi.py run DATA_DIR` from `backend/`.
Nothing here differs from the pre-registered text; where the text left a detail open it is marked `DETAIL:`.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from quickcheck_tradfi import CUTOFF_MS, HERE, MIN, PREREG, REGISTRY, SEED, U9, cal, log, ms, registry

STATES = ("RTH", "EXT", "NIGHT", "WEEKEND")
OUT_JSON = HERE / "quickcheck_tradfi.json"


# ── calendar ─────────────────────────────────────────────────────────────────────────────────────────────────────
def session_states(t_ms: np.ndarray):
    """state code per minute (0 RTH, 1 EXT, 2 NIGHT, 3 WEEKEND) and, per minute, the ms of the next RTH open."""
    idx = pd.to_datetime(t_ms, unit="ms", utc=True).tz_convert("America/New_York")
    d = idx.date
    hm = idx.hour * 60 + idx.minute
    uniq = sorted(set(d))
    trading = {x: cal.is_trading_day(x) for x in uniq + [uniq[0] - timedelta(days=1), uniq[-1] + timedelta(days=1)]}
    for x in list(trading):
        for y in (x - timedelta(days=1), x + timedelta(days=1)):
            trading.setdefault(y, cal.is_trading_day(y))
    close_min = {x: (13 * 60 if cal.early_close(x) else 16 * 60) for x in uniq}
    td = np.array([trading[x] for x in d])
    cm = np.array([close_min[x] for x in d])
    prev_td = np.array([trading[x - timedelta(days=1)] for x in d])
    next_td = np.array([trading[x + timedelta(days=1)] for x in d])
    st = np.full(len(t_ms), 3, dtype=np.int8)
    rth = td & (hm >= 570) & (hm < cm)
    ext = td & (((hm >= 240) & (hm < 570)) | ((hm >= cm) & (hm < 1200)))
    night = (td & (hm >= 1200) & next_td) | (td & (hm < 240) & prev_td)
    st[night] = 2
    st[ext] = 1
    st[rth] = 0
    # next RTH open (ms) strictly after each minute
    opens = sorted(o // 1_000_000 for o, _ in cal.sessions(uniq[0] - timedelta(days=1), uniq[-1] + timedelta(days=10)))
    opens = np.array(opens, dtype=np.int64)
    nxt = opens[np.searchsorted(opens, t_ms, side="right").clip(max=len(opens) - 1)]
    return st, nxt, opens


# ── loading ──────────────────────────────────────────────────────────────────────────────────────────────────────
def load_underlying(root: Path, und: str) -> dict:
    ksym, k_open, bsym, b_first, coin = U9[und]
    start = max(ms(k_open), ms(b_first)) + 86_400_000
    grid = np.arange(start, CUTOFF_MS, MIN, dtype=np.int64)

    def on_grid(ts, val):
        out = np.full(grid.size, np.nan)
        i = (np.asarray(ts, dtype=np.int64) - start) // MIN
        ok = (i >= 0) & (i < grid.size)
        out[i[ok]] = np.asarray(val, dtype=float)[ok]
        return out

    kt = pd.read_parquet(root / "kraken" / f"{ksym}_trade.parquet")
    kt = kt[kt["volume"] > 0]  # zero-volume placeholders are not prints (FORCED_FLOW audit, finding 3)
    km = pd.read_parquet(root / "kraken" / f"{ksym}_mark.parquet")
    bk = pd.read_parquet(root / "binance" / f"{bsym}_klines.parquet")
    bk = bk[bk["count"] > 0]
    bi = pd.read_parquet(root / "binance" / f"{bsym}_indexPriceKlines.parquet")
    for df, c in ((kt, "ts_ms"), (km, "ts_ms"), (bk, "open_time"), (bi, "open_time")):
        assert df.empty or int(df[c].max()) < CUTOFF_MS, "holdout row in an array"
    st, nxt, opens = session_states(grid)
    return {
        "und": und, "grid": grid, "state": st, "next_open": nxt, "opens": opens,
        "kt": on_grid(kt["ts_ms"], kt["close"]), "kt_usd": on_grid(kt["ts_ms"], kt["volume"] * kt["close"]),
        "km": on_grid(km["ts_ms"], km["close"]),
        "b": on_grid(bk["open_time"], bk["close"]), "i": on_grid(bi["open_time"], bi["close"]),
    }


# ── family A ─────────────────────────────────────────────────────────────────────────────────────────────────────
def half_life(g: np.ndarray, step: int) -> float:
    x = g[::step]
    a, b = x[:-1], x[1:]
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 200:
        return float("nan")
    phi = np.corrcoef(a[ok], b[ok])[0, 1]
    return float(np.log(0.5) / np.log(phi) * step) if 0 < phi < 1 else float("nan")


def family_a(d: dict) -> dict:
    out = {}
    days = d["grid"].size / 1440.0
    out["kraken_usd_per_day"] = float(np.nansum(d["kt_usd"]) / days)
    out["kraken_minutes_with_prints"] = {s: float(np.isfinite(d["kt"][d["state"] == i]).mean()) for i, s in enumerate(STATES)}
    out["binance_minutes_with_trades"] = {s: float(np.isfinite(d["b"][d["state"] == i]).mean()) for i, s in enumerate(STATES)}
    for name, k in (("mark", d["km"]), ("trade", d["kt"])):
        g = np.log(k / d["b"])
        res = {"half_life_min_1m": half_life(g, 1), "half_life_min_15m": half_life(g, 15)}
        for i, s in enumerate(STATES):
            x = g[(d["state"] == i) & np.isfinite(g)]
            if x.size < 100:
                res[s] = {"n": int(x.size)}
                continue
            ax = np.abs(x)
            res[s] = {
                "n": int(x.size), "median": float(np.median(x)),
                "mad_sd": float(1.4826 * np.median(np.abs(x - np.median(x)))),
                "abs_q50": float(np.quantile(ax, 0.5)), "abs_q90": float(np.quantile(ax, 0.9)),
                "abs_q99": float(np.quantile(ax, 0.99)),
                "share_abs_ge": {str(th): float((ax >= th).mean()) for th in (0.001, 0.002, 0.003, 0.005, 0.01)},
            }
        out[f"gap_{name}"] = res
    return out


# ── family B ─────────────────────────────────────────────────────────────────────────────────────────────────────
def first_finite(a: np.ndarray, lo: int, hi: int):
    hi = min(hi, a.size - 1)
    for j in range(lo, hi + 1):
        if np.isfinite(a[j]):
            return j
    return -1


def rule_r0(d: dict, theta_in: float, theta_out: float = 0.0005) -> list:
    kt, km, b, st, grid, nxt = d["kt"], d["km"], d["b"], d["state"], d["grid"], d["next_open"]
    g = np.log(kt / b)
    cand = np.flatnonzero(np.isfinite(g) & (st != 0) & (np.abs(g) >= theta_in))
    prints = np.flatnonzero(np.isfinite(g))
    trades, t_free, no_print = [], 0, 0
    for t in cand:
        if t < t_free:
            continue
        s = 1.0 if g[t] > 0 else -1.0
        jk = first_finite(kt, t + 1, t + 15)
        jb = first_finite(b, t + 1, t + 15)
        if jk < 0 or jb < 0:
            no_print += 1
            continue
        t_exit_ms = nxt[t] + 30 * MIN
        i_time = int((t_exit_ms - grid[0]) // MIN)
        if i_time >= grid.size:  # the time exit would fall after the cut-off: no entry (never read beyond)
            continue
        # exit decision: first Kraken-print minute u > jk with convergence / sign flip, else the time exit
        u, reason = i_time, "time"
        lo = np.searchsorted(prints, jk + 1)
        for q in prints[lo:]:
            if q >= i_time:
                break
            if abs(g[q]) <= theta_out or (g[q] > 0) != (s > 0):
                u, reason = int(q), "converged"
                break
        xk = first_finite(kt, u + 1, u + 15)
        flag_mark = False
        if xk < 0:
            xk = first_finite(km, u + 1, u + 15)
            flag_mark = True
            kx = km[xk] if xk >= 0 else np.nan
        else:
            kx = kt[xk]
        xb = first_finite(b, u + 1, u + 15)
        if xk < 0 or xb < 0 or not np.isfinite(kx):
            continue
        gross = s * (-(kx / kt[jk] - 1.0) + (b[xb] / b[jb] - 1.0))
        trades.append({
            "und": d["und"], "t": int(grid[t]), "day": int(grid[t] // 86_400_000), "state": STATES[st[t]],
            "g_entry": float(g[t]), "g_fill": float(np.log(kt[jk] / b[jb])), "gross": float(gross),
            "hold_min": int(max(xk, xb) - t), "reason": reason, "exit_on_mark": flag_mark,
        })
        t_free = max(xk, xb) + 1
    return trades, no_print


def cluster_ci(values: np.ndarray, clusters: np.ndarray, draws: int = 2000, seed: int = SEED):
    if values.size == 0:
        return [float("nan"), float("nan")]
    rng = np.random.default_rng(seed)
    uniq, inv = np.unique(clusters, return_inverse=True)
    sums = np.bincount(inv, weights=values, minlength=uniq.size)
    cnts = np.bincount(inv, minlength=uniq.size).astype(float)
    pick = rng.integers(0, uniq.size, size=(draws, uniq.size))
    means = sums[pick].sum(1) / cnts[pick].sum(1)
    return [float(np.quantile(means, 0.05)), float(np.quantile(means, 0.95))]


def summarize_trades(trades: list, no_print: int) -> dict:
    if not trades:
        return {"trades": 0, "no_print_entries": no_print}
    df = pd.DataFrame(trades)
    v, c = df["gross"].to_numpy(), df["day"].to_numpy()
    out = {
        "trades": int(len(df)), "days": int(df["day"].nunique()), "no_print_entries": int(no_print),
        "mean_gross": float(v.mean()), "median_gross": float(np.median(v)), "sd_gross": float(v.std(ddof=1)) if len(v) > 1 else None,
        "ci90": cluster_ci(v, c), "share_positive": float((v > 0).mean()),
        "mean_abs_g_entry": float(df["g_entry"].abs().mean()), "mean_abs_g_fill": float(df["g_fill"].abs().mean()),
        "median_hold_min": float(df["hold_min"].median()), "share_converged": float((df["reason"] == "converged").mean()),
        "share_exit_on_mark": float(df["exit_on_mark"].mean()),
        "by_state": {s: {"trades": int((df["state"] == s).sum()),
                         "mean_gross": float(df.loc[df["state"] == s, "gross"].mean()) if (df["state"] == s).any() else None}
                     for s in STATES[1:]},
        "by_underlying": {u: {"trades": int(len(x)), "mean_gross": float(x["gross"].mean())} for u, x in df.groupby("und")},
        "net_mean_at_cost": {str(cst): float(v.mean() - cst) for cst in (0.002, 0.003, 0.004)},
    }
    return out


# ── family C ─────────────────────────────────────────────────────────────────────────────────────────────────────
def daily_funding(root: Path, und: str) -> pd.DataFrame:
    ksym, _, bsym, _, coin = U9[und]
    cols = {}
    f = pd.read_parquet(root / "kraken" / f"{ksym}_funding.parquet")
    if len(f):
        cols["kraken"] = f.groupby(f["ts_ms"] // 86_400_000)["relative_rate"].agg(["sum", "count"])
    p = root / "binance" / f"{bsym}_funding.parquet"
    if p.exists():
        f = pd.read_parquet(p)
        cols["binance"] = f.groupby(f["calc_time"] // 86_400_000)["rate"].agg(["sum", "count"])
    p = root / "hyperliquid" / f"{coin.replace(':', '_')}_funding.parquet"
    if p.exists():
        f = pd.read_parquet(p)
        if len(f):
            cols["hyperliquid"] = f.groupby(f["ts_ms"] // 86_400_000)["rate"].agg(["sum", "count"])
    out = {}
    for k, v in cols.items():
        full = v["count"] >= v["count"].max()  # DETAIL: only complete days (all settlements of the day present)
        out[k] = v.loc[full, "sum"]
    return pd.DataFrame(out)


def family_c(root: Path) -> dict:
    res = {}
    for und in U9:
        df = daily_funding(root, und)
        r = {}
        for v in df.columns:
            x = df[v].dropna()
            if len(x) < 10:
                continue
            r[v] = {"days": int(len(x)), "mean_per_day": float(x.mean()), "mean_abs_per_day": float(x.abs().mean()),
                    "share_positive": float((x > 0).mean()), "ac1": float(x.autocorr(1)),
                    "q05": float(x.quantile(0.05)), "q95": float(x.quantile(0.95))}
        for a, b in (("kraken", "binance"), ("kraken", "hyperliquid"), ("hyperliquid", "binance")):
            if a in df and b in df:
                x = (df[a] - df[b]).dropna()
                if len(x) >= 10:
                    r[f"{a}-{b}"] = {"days": int(len(x)), "mean_per_day": float(x.mean()),
                                     "mean_abs_per_day": float(x.abs().mean()), "ac1": float(x.autocorr(1)),
                                     "corr": float(df[a].corr(df[b]))}
        res[und] = r
    return res


# ── family D ─────────────────────────────────────────────────────────────────────────────────────────────────────
def family_d_rows(d: dict) -> list:
    grid, b, idx, st = d["grid"], d["b"], d["i"], d["state"]
    rows = []
    opens = d["opens"][(d["opens"] > grid[0] + 2 * 86_400_000) & (d["opens"] + 31 * MIN < grid[-1])]
    for o in opens:
        io = int((o - grid[0]) // MIN)
        # last RTH minute before this open
        j = io - 1
        while j >= 0 and st[j] != 0:
            j -= 1
        if j < 0 or io - j > 6 * 1440:
            continue
        ic = idx[j]
        y_i = idx[io + 30]
        if not (np.isfinite(ic) and np.isfinite(y_i)):
            continue
        row = {"und": d["und"], "session": int(o // 86_400_000), "closed_min": io - j, "y": float(np.log(y_i / ic))}
        for name, lag in (("m60", 60), ("h6", 360), ("h24", 1440)):
            s = io - lag
            row[name] = float(np.log(b[s] / ic)) if (s > j and np.isfinite(b[s])) else float("nan")
        rows.append(row)
    return rows


def family_d(rows: list) -> dict:
    df = pd.DataFrame(rows)
    out = {"openings": int(len(df)), "sessions": int(df["session"].nunique())}
    rng = np.random.default_rng(SEED)
    for name in ("m60", "h6", "h24"):
        x, y, c = df[name].to_numpy(), df["y"].to_numpy(), df["session"].to_numpy()
        ok = np.isfinite(x) & np.isfinite(y)
        x, y, c = x[ok], y[ok], c[ok]
        if x.size < 30:
            out[name] = {"n": int(x.size)}
            continue

        def ols(xx, yy):
            xm, ym = xx.mean(), yy.mean()
            bb = ((xx - xm) * (yy - ym)).sum() / ((xx - xm) ** 2).sum()
            return bb, ym - bb * xm

        bb, aa = ols(x, y)
        r2 = float(np.corrcoef(x, y)[0, 1] ** 2)
        uniq, inv = np.unique(c, return_inverse=True)
        groups = [np.flatnonzero(inv == k) for k in range(uniq.size)]
        bs = []
        for _ in range(2000):
            pick = rng.integers(0, uniq.size, uniq.size)
            ii = np.concatenate([groups[k] for k in pick])
            bs.append(ols(x[ii], y[ii])[0])
        fade = np.sign(x) * (x - y)
        buckets = {}
        for lo, hi in ((0.0, 0.005), (0.005, 0.01), (0.01, 1.0)):
            m = (np.abs(x) >= lo) & (np.abs(x) < hi)
            buckets[f"{lo}-{hi}"] = {"n": int(m.sum()), "sessions": int(np.unique(c[m]).size),
                                     "mean_fade": float(fade[m].mean()) if m.any() else None,
                                     "ci90": cluster_ci(fade[m], c[m]) if m.sum() > 5 else None}
        out[name] = {"n": int(x.size), "sessions": int(uniq.size), "b": float(bb), "a": float(aa), "r2": r2,
                     "b_ci90": [float(np.quantile(bs, 0.05)), float(np.quantile(bs, 0.95))],
                     "sd_x": float(x.std()), "sd_y": float(y.std()), "sd_resid": float((y - aa - bb * x).std()),
                     "fade_buckets": buckets}
    return out


# ── run ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def cmd_run(root: Path) -> None:
    res = {"A": {}, "B": {}, "C": {}, "D": {}}
    data = {}
    for und in U9:
        data[und] = load_underlying(root, und)
        res["A"][und] = family_a(data[und])
        log(f"A {und}: {res['A'][und]['kraken_usd_per_day']:.0f} USD/day on Kraken")
    for th in PREREG["family_B"]["theta_in"]:
        trades, nop = [], 0
        for und in U9:
            t, n = rule_r0(data[und], th)
            trades += t
            nop += n
        res["B"][str(th)] = summarize_trades(trades, nop)
        log(f"B theta={th}: {res['B'][str(th)].get('trades')} trades, mean gross {res['B'][str(th)].get('mean_gross')}")
    res["C"] = family_c(root)
    rows = []
    for und in U9:
        rows += family_d_rows(data[und])
    res["D"] = family_d(rows)
    p = res["B"][str(PREREG["family_B"]["primary_theta_in"])]
    kq1 = bool(p.get("trades", 0) >= 100 and p.get("days", 0) >= 40 and p.get("mean_gross", 0) >= 0.004
               and p.get("ci90", [0, 0])[0] > 0.002)
    dm = res["D"].get("m60", {})
    kq2 = ("fade" if (dm.get("b", 1) < 0.8 and dm.get("b_ci90", [0, 2])[1] < 1) else
           "efficient" if (dm.get("b_ci90", [0, 2])[0] <= 1 <= dm.get("b_ci90", [0, 2])[1]) else "other")
    res["decision"] = {"KQ1_pass": kq1, "KQ2": kq2}
    OUT_JSON.write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial(
        "direction3.quickcheck_tradfi", label="exploratory", config=PREREG,
        dataset_window={"start": "2025-12-18", "end_exclusive": "2026-08-01"},
        metrics={"B": res["B"], "D": res["D"], "decision": res["decision"],
                 "A_kraken_usd_per_day": {u: res["A"][u]["kraken_usd_per_day"] for u in U9}},
        note="results of the pre-registered quick check; full tables in quickcheck_tradfi.json", path=REGISTRY)
    log(f"decision: {res['decision']}")
