"""
x2_2027.py — measurements of docs/research/X2_2027.md under the pre-registration of prereg.py (registry line 1).

    cd backend
    python ../docs/research/x2_2027/x2_2027.py theory                       # closed forms only, no data
    python ../docs/research/x2_2027/x2_2027.py data --kf ZIP                 # U1/U2 series + Sharpe stats (reads data)
        (DATAKIT_ROOT=/path/quantdesk-data/explore_v1 for U2)
    python ../docs/research/x2_2027/x2_2027.py synthetic                     # M1: GBM with the windows' sd
    python ../docs/research/x2_2027/x2_2027.py bootstrap                     # M2: block bootstrap, s grid
    python ../docs/research/x2_2027/x2_2027.py summary                       # P_bar, selection, verdict
    python ../docs/research/x2_2027/x2_2027.py register                      # registry lines 2.. (once)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))

from models.premia.growth import sharpe_stats  # noqa: E402
from models.x2.goal import (  # noqa: E402
    digital_call_probability, frontier_given_loss, martingale_bound, p_ceiling, p_hit_constant,
    p_terminal_max_constant, sharpe_for_ceiling, target_after_tax, terminal_quantities_constant, three_level,
    x_star_hit, x_star_terminal,
)
from models.x2.sim import Policy, block_bootstrap_paths, gbm_paths, simulate  # noqa: E402
from prereg import PREREG, REGISTRY, STUDY, S_GRID  # noqa: E402

RES = HERE / "results"
CUT = pd.Timestamp("2026-08-01")
DAY_MS = 86_400_000
HOUR_MS = 3_600_000
B26 = target_after_tax(0.26)
B33 = target_after_tax(0.33)
K_PROJECT = 185 + 3
SEED = PREREG["seed"]
NPATH = PREREG["paths_per_cell"]


def _dump(name: str, obj) -> None:
    RES.mkdir(parents=True, exist_ok=True)
    (RES / f"{name}.json").write_text(json.dumps(obj, indent=1, default=float))


def _load(name: str):
    return json.loads((RES / f"{name}.json").read_text())


# ---------------------------------------------------------------------------------------------------------------
# theory (no data)
# ---------------------------------------------------------------------------------------------------------------


def cmd_theory(_args) -> None:
    out = {"b": {"x2_gross": 2.0, "tax26": B26, "tax33": B33}, "rows": []}
    for b_name, b in (("x2_gross", 2.0), ("tax26", B26), ("tax33", B33)):
        out[f"x_star_terminal_{b_name}"] = x_star_terminal(b)
        out[f"martingale_bound_{b_name}"] = martingale_bound(b)
        out[f"sharpe_for_ceiling_50_{b_name}"] = sharpe_for_ceiling(0.5, b)
        out[f"sharpe_for_terminal_50_{b_name}"] = math.sqrt(2 * math.log(b))
        for s in S_GRID + [1.5, 2.0]:
            hs = x_star_hit(s, b)
            row = {"b": b_name, "s": s,
                   "terminal_max_constant": float(p_terminal_max_constant(s, b)),
                   "hit_max_constant": hs["p"], "x_hit": hs["x"],
                   "ceiling": float(p_ceiling(s, b)),
                   "kelly_terminal": terminal_quantities_constant(s, max(s, 1e-6), b) if s > 0 else None,
                   "xstar_terminal": terminal_quantities_constant(s, x_star_terminal(b), b)}
            for beta in (0.10, 0.20, 0.30):
                row[f"frontier_beta{int(beta * 100)}"] = frontier_given_loss(s, b, 0.5, beta)["p_target"]
            out["rows"].append(row)
    # one-shot dealer digital (call spread): fair, implied premium, skew, cost (index, sigma 0.17)
    dig = []
    for s in (0.0, 0.2, 0.4):
        for si, sk, c in ((0.17, 0.0, 0.0), (0.19, 0.0, 0.0), (0.17, -0.15, 0.0), (0.19, -0.15, 0.05),
                          (0.19, -0.25, 0.05)):
            r = digital_call_probability(s, 0.17, B26, sigma_implied=si, skew=sk, cost=c)
            dig.append({"s": s, "sigma_phys": 0.17, "sigma_implied": si, "skew": sk, "cost": c, **r})
    out["digital_option"] = dig
    # carry as collateral yield: ceiling with r = carry
    out["carry_as_r"] = [{"r": r, "s": s, "ceiling": float(p_ceiling(s, B26, r=r))}
                         for r in (0.0, 0.03, 0.06, 0.10) for s in (0.0, 0.2, 0.4)]
    _dump("theory", out)
    print(json.dumps({k: v for k, v in out.items() if not isinstance(v, list)}, indent=1))


# ---------------------------------------------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------------------------------------------


def load_u1(kf_zip: Path):
    z = zipfile.ZipFile(kf_zip)
    lines = z.read(z.namelist()[0]).decode("latin1").splitlines()
    i0 = next(i for i, ln in enumerate(lines) if ln.startswith(","))
    hdr = [c.strip() for c in lines[i0].split(",")]
    rows = []
    for ln in lines[i0 + 1:]:
        parts = [p.strip() for p in ln.split(",")]
        if len(parts) != len(hdr) or not parts[0].isdigit():
            break
        rows.append(parts)
    df = pd.DataFrame(rows, columns=["date"] + hdr[1:])
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    df = df.set_index("date")[["Mkt-RF", "RF"]].astype(float) / 100.0
    dropped = int((df.index >= CUT).sum())
    return df[df.index < CUT], dropped


def load_u2():
    from research.datakit.loader import load
    k = load("klines_perp", symbols=["BTCUSDT"], period="discovery")
    f = load("funding", symbols=["BTCUSDT"], period="discovery")
    ot = k["open_time"].to_numpy(np.int64)
    if ot.max() >= int(CUT.value // 1_000_000):
        raise RuntimeError("holdout")
    c = k["close"].to_numpy(float)
    hour = (ot % DAY_MS) // HOUR_MS
    m = hour == 23
    day_close = pd.Series(c[m], index=(ot[m] // DAY_MS) + 1)  # close at 00:00 UTC of day index
    day_close = day_close[~day_close.index.duplicated(keep="last")].sort_index()
    idx = np.arange(day_close.index.min(), day_close.index.max() + 1)
    day_close = day_close.reindex(idx)
    ret = day_close.shift(-1) / day_close - 1.0  # from 00:00 d to 00:00 d+1
    t = f["calc_time"].to_numpy(np.int64)
    t = np.round(t / HOUR_MS).astype(np.int64) * HOUR_MS
    w = (t - 1) // DAY_MS  # (00:00 d, 00:00 d+1] -> d
    fund = pd.Series(f["last_funding_rate"].to_numpy(float)).groupby(w).sum().reindex(idx).fillna(0.0)
    x = (ret - fund.values).dropna()
    gaps = int(day_close.isna().sum())
    dates = pd.to_datetime(x.index * DAY_MS, unit="ms")
    return pd.Series(x.values, index=dates), {"missing_day_closes": gaps, "funding_mean_daily": float(fund.mean()),
                                              "funding_annual_sum": float(fund.mean() * 365)}


def _planning(x: np.ndarray, P: float, fin: float):
    sd = x.std(ddof=1)
    net = x - fin / P
    st = sharpe_stats(net, P, k_trials=K_PROJECT)
    s_hat, se = st["sharpe"], st["se"]
    prior_var = 0.5 ** 2
    post_var = 1.0 / (1.0 / prior_var + 1.0 / se ** 2)
    post_mean = post_var * (s_hat / se ** 2)
    return {"sd_annual": float(sd * math.sqrt(P)), "sharpe_net": s_hat, "se": se,
            "lb95_bonf_project": st["lb95_bonf"], "z_bonf": st["z_bonf"], "K": K_PROJECT,
            "post_mean": float(post_mean), "post_sd": float(math.sqrt(post_var)),
            "sharpe_gross": float(x.mean() / sd * math.sqrt(P)), "n": int(x.size)}


def cmd_data(args) -> None:
    u1, dropped = load_u1(Path(args.kf))
    x1 = u1["Mkt-RF"].to_numpy()
    last20 = u1.loc["2006-08-01":"2026-07-31", "Mkt-RF"].to_numpy()
    u2, meta2 = load_u2()
    np.savez_compressed(args.cache, u1=x1, u1_20=last20, u2=u2.to_numpy())
    fin1 = PREREG["costs"]["U1_index"]["base"]["fin_spread_per_year"]
    out = {
        "U1": {"first": str(u1.index[0].date()), "last": str(u1.index[-1].date()), "dropped_rows_ge_cut": dropped,
               **_planning(x1, 252, fin1)},
        "U1_last20": {"first": "2006-08-01", "last": str(u1.index[-1].date()), **_planning(last20, 252, fin1)},
        "U2": {"first": str(u2.index[0].date()), "last": str(u2.index[-1].date()), **meta2, **_planning(u2.to_numpy(), 365, 0.0)},
    }
    for k in ("U1", "U1_last20", "U2"):
        v = out[k]
        P = 252 if k.startswith("U1") else 365
        arr = x1 if k == "U1" else (last20 if k == "U1_last20" else u2.to_numpy())
        v["worst_bar"] = float(arr.min())
        v["share_bars_below_minus5pct"] = float(np.mean(arr < -0.05))
        v["skew"] = float(pd.Series(arr).skew())
        v["excess_kurtosis"] = float(pd.Series(arr).kurt())
    _dump("data", out)
    print(json.dumps(out, indent=1))


# ---------------------------------------------------------------------------------------------------------------
# policies of the pre-registration
# ---------------------------------------------------------------------------------------------------------------


def policies_for(s_plan: float, b: float, primary_only: bool = False):
    pol = {
        "P0_const_xstar": Policy("const", x=x_star_terminal(b), lock=False),
        "P1_kelly": Policy("const", x=max(s_plan, 1e-6), lock=False),
        "P2_lock": Policy("const_lock", x=x_star_hit(s_plan, b)["x"]),
        "P3_browne": Policy("browne", b=b),
        "P4_three_q15": Policy("three_level", b=b, h=0.55, q_loss=0.15),
        "P4_three_q25": Policy("three_level", b=b, h=0.55, q_loss=0.25),
    }
    if not primary_only:
        for xg in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0):
            pol[f"P2_lock_grid_x{xg}"] = Policy("const_lock", x=xg)
    return pol


def _cells(name: str, P: float, cfg_costs: dict, caps: dict, s_plan: float, sd: float, full: bool):
    """Yield (cell_key, policy, kwargs)."""
    base, stress = cfg_costs["base"], cfg_costs["stress"]
    prim = caps["primary"]
    for pkey, pol in policies_for(s_plan, B26, primary_only=not full).items():
        yield (pkey, "base", prim, "tax26"), pol, dict(cost=base["cost_per_unit_turnover"],
                                                     fin_spread=base["fin_spread_per_year"], lev_cap=prim, b_eval=B26)
        if not pkey.startswith("P2_lock_grid"):
            yield (pkey, "stress", prim, "tax26"), pol, dict(cost=stress["cost_per_unit_turnover"],
                                                           fin_spread=stress["fin_spread_per_year"], lev_cap=prim,
                                                           b_eval=B26)
    if full:
        for cap in caps["sensitivity"]:
            yield ("P3_browne", "base", cap, "tax26"), Policy("browne", b=B26), dict(
                cost=base["cost_per_unit_turnover"], fin_spread=base["fin_spread_per_year"], lev_cap=cap, b_eval=B26)
            yield ("P2_lock", "base", cap, "tax26"), Policy("const_lock", x=x_star_hit(s_plan, B26)["x"]), dict(
                cost=base["cost_per_unit_turnover"], fin_spread=base["fin_spread_per_year"], lev_cap=cap, b_eval=B26)
        yield ("P3_browne", "base", prim, "tax33"), Policy("browne", b=B33), dict(
            cost=base["cost_per_unit_turnover"], fin_spread=base["fin_spread_per_year"], lev_cap=prim, b_eval=B33)


UNDER = {
    "U1": dict(series="u1", P=252, costs="U1_index", caps="U1_index", full=True),
    "U1_last20": dict(series="u1_20", P=252, costs="U1_index", caps="U1_index", full=False),
    "U2": dict(series="u2", P=365, costs="U2_btc", caps="U2_btc", full=True),
}


def _run(mode: str, cache: Path, only=None) -> list:
    data = _load("data")
    arr = np.load(cache)
    rows = []
    for uname, u in UNDER.items():
        if only and uname not in only:
            continue
        x = arr[u["series"]]
        P = u["P"]
        n = int(P)
        sd = float(x.std(ddof=1) * math.sqrt(P))
        s_plan = data[uname]["post_mean"]
        rng = np.random.default_rng(SEED)
        if mode == "bootstrap":
            base_paths = block_bootstrap_paths(x, 0.0, NPATH, n, P, PREREG["underlyings"]["U1_index" if uname.startswith("U1") else "U2_btc"]["mean_block"], rng)
        else:
            z = rng.standard_normal((NPATH, n))
        cells = list(_cells(uname, P, PREREG["costs"][u["costs"]], PREREG["leverage_caps"][u["caps"]], s_plan, sd,
                            u["full"]))
        if mode == "synthetic":  # chain: no cap/no cost, cap only, cap+costs for browne/lock/three at primary cap
            extra = []
            for pkey in ("P2_lock", "P3_browne", "P4_three_q15"):
                pol = policies_for(s_plan, B26, True)[pkey]
                extra.append(((pkey, "nocost", np.inf, "tax26"), pol, dict(cost=0.0, fin_spread=0.0, lev_cap=np.inf,
                                                                          b_eval=B26)))
                extra.append(((pkey, "nocost", PREREG["leverage_caps"][u["caps"]]["primary"], "tax26"), pol,
                              dict(cost=0.0, fin_spread=0.0, lev_cap=PREREG["leverage_caps"][u["caps"]]["primary"],
                                   b_eval=B26)))
            cells = [c for c in cells if c[0][0] in ("P0_const_xstar", "P1_kelly", "P2_lock", "P3_browne",
                                                   "P4_three_q15") and c[0][1] == "base" and c[0][3] == "tax26"
                     and c[0][2] == PREREG["leverage_caps"][u["caps"]]["primary"]] + extra
        for s in S_GRID:
            t0 = time.time()
            if mode == "bootstrap":
                R = base_paths + s * (x.std(ddof=1)) / math.sqrt(P)
                sig_known = None
            else:
                dt = 1.0 / P
                R = np.expm1((s * sd - 0.5 * sd * sd) * dt + sd * math.sqrt(dt) * z)
                sig_known = sd
            for key, pol, kw in cells:
                res = simulate(R, pol, steps_per_year=P, sigma0=sd, sigma_known=sig_known,
                               ruin=PREREG["account"]["ruin_floor"], h=0.5, ewma_halflife=20.0, **kw)
                rows.append({**res, "label": res["policy"], "mode": mode, "underlying": uname, "s": s,
                             "policy": key[0], "costs": key[1],
                             "cap": key[2] if np.isfinite(key[2]) else "inf", "tax": key[3]})
            print(f"{mode} {uname} s={s:+.2f} cells={len(cells)} {time.time() - t0:.1f}s", flush=True)
    return rows


def cmd_fees(args) -> None:
    """Amendment 1 (registry line 2): fixed fee per order and a no-trade band."""
    data = _load("data")
    arr = np.load(Path(args.cache))
    rows = []
    for uname in ("U1", "U2"):
        u = UNDER[uname]
        x = arr[u["series"]]
        P = u["P"]
        n = int(P)
        sd = float(x.std(ddof=1) * math.sqrt(P))
        s_plan = data[uname]["post_mean"]
        ck = u["costs"]
        base = PREREG["costs"][ck]["base"]
        cap = PREREG["leverage_caps"][ck]["primary"]
        rng = np.random.default_rng(SEED)
        base_paths = block_bootstrap_paths(x, 0.0, NPATH, n, P, PREREG["underlyings"][
            "U1_index" if uname == "U1" else "U2_btc"]["mean_block"], rng)
        cells = []
        for fee in (0.001, 0.002, 0.005):
            for band in (0.0, 0.25, 0.5):
                cells.append(("P3_browne", Policy("browne", b=B26), fee, band))
                cells.append(("P2_lock", Policy("const_lock", x=x_star_hit(s_plan, B26)["x"]), fee, band))
        cells.append(("P4_three_q15", Policy("three_level", b=B26, h=0.55, q_loss=0.15), 0.002, 0.25))
        for s in S_GRID:
            t0 = time.time()
            R = base_paths + s * (x.std(ddof=1)) / math.sqrt(P)
            for pkey, pol, fee, band in cells:
                res = simulate(R, pol, steps_per_year=P, sigma0=sd, ruin=PREREG["account"]["ruin_floor"], h=0.5,
                               ewma_halflife=20.0, cost=base["cost_per_unit_turnover"],
                               fin_spread=base["fin_spread_per_year"], lev_cap=cap, b_eval=B26, fixed_fee=fee,
                               band=band)
                rows.append({"mode": "fees", "underlying": uname, "s": s, "policy": pkey, "fee": fee, "band": band,
                             "cap": cap, **res})
            print(f"fees {uname} s={s:+.2f} cells={len(cells)} {time.time() - t0:.1f}s", flush=True)
    _dump("fees", rows)


def cmd_synthetic(args) -> None:
    _dump("synthetic", _run("synthetic", Path(args.cache)))


def cmd_bootstrap(args) -> None:
    _dump("bootstrap", _run("bootstrap", Path(args.cache)))


# ---------------------------------------------------------------------------------------------------------------
# summary
# ---------------------------------------------------------------------------------------------------------------


def _p_bar(curve_s, curve_p, mean, sd, n=4001):
    zz = np.linspace(-6, 6, n)
    w = norm.pdf(zz)
    w /= w.sum()
    ss = np.clip(mean + sd * zz, curve_s[0], curve_s[-1])
    return float(np.sum(w * np.interp(ss, curve_s, curve_p)))


def _canon(rows: list, data: dict) -> pd.DataFrame:
    """Map the simulator's policy label back to the pre-registered key. Bug fix (declared in X2_2027 §6): the first
    run stored `**res` after the key, so the label overwrote it; the numbers are unaffected."""
    df = pd.DataFrame(rows)
    if "label" in df.columns:
        return df

    def key(r):
        lab = r["policy"]
        if lab.startswith("browne"):
            return "P3_browne"
        if lab.startswith("three_level"):
            return "P4_three_q15" if "qC=0.15" in lab else "P4_three_q25"
        sp = data[r["underlying"]]["post_mean"]
        if lab.startswith("const_lock"):
            return "P2_lock" if lab == f"const_lock(x={x_star_hit(sp, B26)['x']:.3g})" else \
                "P2_lock_grid_x" + lab[len("const_lock(x="):-1]
        if lab.startswith("const"):
            return "P1_kelly" if lab == f"const(x={max(sp, 1e-6):.3g})" else "P0_const_xstar"
        raise ValueError(lab)
    df["label"] = df["policy"]
    df["policy"] = df.apply(key, axis=1)
    return df


def cmd_summary(_args) -> None:
    data = _load("data")
    boot = _load("bootstrap")
    syn = _load("synthetic")
    df = _canon(boot, data)
    out = {"cells_bootstrap": int(len(df)), "cells_synthetic": int(len(syn)), "per_underlying": {}}
    metrics = ["p_target", "p_below_half", "median_W", "mean_maxdd", "p_ruin", "mean_leverage_active",
               "share_bars_capped", "mean_turnover"]
    for uname in UNDER:
        d = df[df.underlying == uname]
        if d.empty:
            continue
        m, sdv = data[uname]["post_mean"], data[uname]["post_sd"]
        cells = []
        for key, g in d.groupby(["policy", "costs", "cap", "tax"]):  # noqa: B007
            g = g.sort_values("s")
            s = g["s"].to_numpy(float)
            rec = {"policy": key[0], "costs": key[1], "cap": key[2], "tax": key[3]}
            for mt in metrics:
                rec[f"{mt}_bar"] = _p_bar(s, g[mt].to_numpy(float), m, sdv)
                rec[f"{mt}_at_mean"] = float(np.interp(m, s, g[mt]))
                rec[f"{mt}_at_mean_minus_sd"] = float(np.interp(m - sdv, s, g[mt]))
                rec[f"{mt}_at_mean_plus_sd"] = float(np.interp(m + sdv, s, g[mt]))
            rec["curve"] = {f"{si:+.2f}": {mt: float(v) for mt, v in zip(metrics, row)}
                            for si, row in zip(s, g[metrics].to_numpy(float))}
            cells.append(rec)
        cand = [c for c in cells if c["costs"] == "base" and c["tax"] == "tax26"
                and str(c["cap"]) == str(PREREG["leverage_caps"]["U1_index" if uname.startswith("U1") else "U2_btc"]["primary"])
                and (c["policy"] in ("P2_lock", "P3_browne") or c["policy"].startswith("P4_three"))]
        best = None
        if cand:
            cand.sort(key=lambda c: (-c["p_target_bar"], c["mean_maxdd_bar"]))
            best = cand[0]
            # tie rule: within 1 MC SE of the best, lower mean max drawdown wins
            se = math.sqrt(best["p_target_bar"] * (1 - best["p_target_bar"]) / NPATH)
            ties = [c for c in cand if best["p_target_bar"] - c["p_target_bar"] <= se]
            best = min(ties, key=lambda c: c["mean_maxdd_bar"])
            pb, plo = best["p_target_bar"], best["p_target_at_mean_minus_sd"]
            verdict = "YES" if (pb >= 0.50 and plo >= 0.45) else ("NO" if pb < 0.45 else "BORDERLINE")
        else:
            verdict = None
        out["per_underlying"][uname] = {"planning": data[uname], "cells": cells,
                                        "selected": {k: v for k, v in (best or {}).items() if k != "curve"},
                                        "verdict_reachable_50": verdict}
    # decisive term chain at the planning s, primary cap, browne / lock
    chain = {}
    sy = _canon(syn, data)
    for uname in UNDER:
        if uname not in data or sy[sy.underlying == uname].empty:
            continue
        m = data[uname]["post_mean"]
        capp = PREREG["leverage_caps"]["U1_index" if uname.startswith("U1") else "U2_btc"]["primary"]
        ch = {}
        for pkey in ("P3_browne", "P2_lock", "P4_three_q15"):
            def at(frame, costs, cap):
                g = frame[(frame.policy == pkey) & (frame.costs == costs) & (frame.cap.astype(str) == str(cap))
                          & (frame.tax == "tax26")].sort_values("s")
                return float(np.interp(m, g["s"].to_numpy(float), g["p_target"].to_numpy(float))) if len(g) else None
            su = sy[sy.underlying == uname]
            bo = df[df.underlying == uname]
            ch[pkey] = {
                "closed_form": float(p_ceiling(m, B26)) if pkey == "P3_browne" else (
                    float(p_hit_constant(m, x_star_hit(m, B26)["x"], B26)) if pkey == "P2_lock" else
                    three_level(m, B26, 0.55, 0.15)["p_target"]),
                "gbm_daily_nocap_nocost": at(su, "nocost", "inf"),
                "gbm_daily_cap": at(su, "nocost", capp),
                "gbm_daily_cap_costs": at(su, "base", capp),
                "bootstrap_shape_cap_costs": at(bo, "base", capp),
                "bootstrap_stress_costs": at(bo, "stress", capp),
            }
        chain[uname] = {"s_plan": m, **ch}
    out["chain"] = chain
    _dump("summary", out)
    for uname, v in out["per_underlying"].items():
        print(uname, v["verdict_reachable_50"], json.dumps({k: v["selected"].get(k) for k in (
            "policy", "costs", "cap", "p_target_bar", "p_target_at_mean_minus_sd", "p_target_at_mean_plus_sd",
            "p_below_half_bar", "median_W_bar", "mean_maxdd_bar")}))
    print(json.dumps(chain, indent=1))


def cmd_fees_summary(_args) -> None:
    """Amendment 1: P_bar per (underlying, policy, fee, band); best band per fee; realistic verdict at fee 0.002."""
    data = _load("data")
    df = pd.DataFrame(_load("fees"))
    metrics = ["p_target", "p_below_half", "median_W", "mean_maxdd", "p_ruin", "mean_orders", "mean_turnover"]
    out = {"cells": int(len(df)), "per_underlying": {}}
    for uname, d in df.groupby("underlying"):
        m, sdv = data[uname]["post_mean"], data[uname]["post_sd"]
        cells = []
        for key, g in d.groupby(["policy", "fee", "band"]):
            g = g.sort_values("s")
            s = g["s"].to_numpy(float)
            rec = {"policy": key[0], "fee": key[1], "band": key[2]}
            for mt in metrics:
                rec[f"{mt}_bar"] = _p_bar(s, g[mt].to_numpy(float), m, sdv)
                rec[f"{mt}_at_mean_minus_sd"] = float(np.interp(m - sdv, s, g[mt]))
                rec[f"{mt}_at_mean_plus_sd"] = float(np.interp(m + sdv, s, g[mt]))
            rec["curve_p_target"] = {f"{si:+.2f}": float(v) for si, v in zip(s, g["p_target"])}
            rec["curve_p_below_half"] = {f"{si:+.2f}": float(v) for si, v in zip(s, g["p_below_half"])}
            cells.append(rec)
        best_per_fee = {}
        for fee in sorted(set(c["fee"] for c in cells)):
            cf = [c for c in cells if c["fee"] == fee]
            b = max(cf, key=lambda c: c["p_target_bar"])
            best_per_fee[str(fee)] = {k: b[k] for k in ("policy", "band", "p_target_bar", "p_target_at_mean_minus_sd",
                                                       "p_target_at_mean_plus_sd", "p_below_half_bar",
                                                       "median_W_bar", "mean_maxdd_bar", "mean_orders_bar")}
        r = best_per_fee.get("0.002")
        verdict = None
        if r:
            verdict = "YES" if (r["p_target_bar"] >= 0.5 and r["p_target_at_mean_minus_sd"] >= 0.45) else (
                "NO" if r["p_target_bar"] < 0.45 else "BORDERLINE")
        out["per_underlying"][uname] = {"cells": cells, "best_per_fee": best_per_fee, "realistic_verdict": verdict}
    _dump("fees_summary", out)
    for u, v in out["per_underlying"].items():
        print(u, v["realistic_verdict"], json.dumps(v["best_per_fee"], indent=1))


def cmd_correct(_args) -> None:
    """POST HOC, declared (X2_2027 §6, deviation 3): for U1 the s grid is the GROSS Sharpe of Mkt-RF (the simulator
    charges the financing spread itself), while the pre-registered planning distribution was NET of that spread:
    the spread was counted twice. Consistent reading: integrate the curves over the posterior of the GROSS Sharpe
    (same prior, same SE). U2 is unaffected (fin_spread = 0)."""
    data = _load("data")
    summ = _load("summary")
    fees = _load("fees_summary")
    out = {"rule": cmd_correct.__doc__, "per_underlying": {}}
    for uname in ("U1", "U1_last20"):
        d = data[uname]
        se = d["se"]
        pv = 1.0 / (1.0 / 0.25 + 1.0 / se ** 2)
        pm = pv * d["sharpe_gross"] / se ** 2
        ps = math.sqrt(pv)
        rows = []
        for c in summ["per_underlying"][uname]["cells"]:
            s = np.array([float(k) for k in c["curve"]])
            o = np.argsort(s)
            rec = {"policy": c["policy"], "costs": c["costs"], "cap": c["cap"], "tax": c["tax"]}
            for mt in ("p_target", "p_below_half", "median_W", "mean_maxdd", "p_ruin"):
                y = np.array([v[mt] for v in c["curve"].values()])[o]
                rec[f"{mt}_bar"] = _p_bar(s[o], y, pm, ps)
                rec[f"{mt}_at_mean_minus_sd"] = float(np.interp(pm - ps, s[o], y))
                rec[f"{mt}_at_mean_plus_sd"] = float(np.interp(pm + ps, s[o], y))
            rows.append(rec)
        frows = []
        if uname in fees["per_underlying"]:
            for c in fees["per_underlying"][uname]["cells"]:
                s = np.array([float(k) for k in c["curve_p_target"]])
                o = np.argsort(s)
                y = np.array(list(c["curve_p_target"].values()))[o]
                yb = np.array(list(c["curve_p_below_half"].values()))[o]
                frows.append({"policy": c["policy"], "fee": c["fee"], "band": c["band"],
                              "p_target_bar": _p_bar(s[o], y, pm, ps),
                              "p_target_at_mean_minus_sd": float(np.interp(pm - ps, s[o], y)),
                              "p_target_at_mean_plus_sd": float(np.interp(pm + ps, s[o], y)),
                              "p_below_half_bar": _p_bar(s[o], yb, pm, ps)})
        cand = [r for r in rows if r["costs"] == "base" and str(r["cap"]) == "20" and r["tax"] == "tax26"
                and (r["policy"] in ("P2_lock", "P3_browne") or r["policy"].startswith("P4_three"))]
        best = max(cand, key=lambda r: r["p_target_bar"])
        pb, plo = best["p_target_bar"], best["p_target_at_mean_minus_sd"]
        verdict = "YES" if (pb >= 0.50 and plo >= 0.45) else ("NO" if pb < 0.45 else "BORDERLINE")
        fb = max([r for r in frows if r["fee"] == 0.002], key=lambda r: r["p_target_bar"]) if frows else None
        fverdict = None
        if fb:
            fverdict = "YES" if (fb["p_target_bar"] >= 0.5 and fb["p_target_at_mean_minus_sd"] >= 0.45) else (
                "NO" if fb["p_target_bar"] < 0.45 else "BORDERLINE")
        out["per_underlying"][uname] = {"posterior_gross": {"mean": pm, "sd": ps}, "cells": rows, "fees": frows,
                                        "selected": best, "verdict": verdict, "fee_2eur_best": fb,
                                        "fee_2eur_verdict": fverdict}
        print(uname, round(pm, 3), round(ps, 3), verdict, best["policy"], round(pb, 3), round(plo, 3),
              round(best["p_target_at_mean_plus_sd"], 3), "| fee2", fverdict, fb and (fb["policy"], fb["band"],
                                                                                    round(fb["p_target_bar"], 3)))
    _dump("summary_corrected", out)


def cmd_register(_args) -> None:
    from research import registry
    lines = registry.read_trials(REGISTRY)
    if any(str(ln.get("study", "")).startswith(f"{STUDY}.bootstrap") for ln in lines):
        raise SystemExit("already registered")
    summ = _load("summary")
    data = _load("data")
    for uname in ("U1", "U1_last20", "U2"):
        registry.append_trial(study=f"{STUDY}.sharpe.{uname}", label="exploratory", config={"rule": "prereg"},
                              dataset_window={"first": data[uname]["first"], "last": data[uname]["last"]},
                              metrics={k: data[uname][k] for k in ("sharpe_net", "se", "lb95_bonf_project", "K",
                                                                    "post_mean", "post_sd")},
                              note="sample Sharpe net of the base financing spread; counted estimate", path=REGISTRY)
    for uname, v in summ["per_underlying"].items():
        registry.append_trial(study=f"{STUDY}.bootstrap.{uname}", label="exploratory",
                              config={"cells": len(v["cells"]), "paths_per_cell": NPATH, "seed": SEED},
                              dataset_window={"first": data[uname]["first"], "last": data[uname]["last"]},
                              metrics={"selected": v["selected"], "verdict_reachable_50": v["verdict_reachable_50"]},
                              note="P(x2 net) bootstrap with Sharpe as parameter; selection per prereg", path=REGISTRY)
    registry.append_trial(study=f"{STUDY}.chain", label="exploratory", config={"rule": "prereg decisive_term"},
                          metrics=summ["chain"], note="ceiling -> discrete -> cap -> costs -> shape", path=REGISTRY)
    print("registered", len(registry.read_trials(REGISTRY)))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("theory")
    p = sub.add_parser("data")
    p.add_argument("--kf", required=True)
    p.add_argument("--cache", default="/tmp/x2_2027_series.npz")
    for c in ("synthetic", "bootstrap", "fees"):
        p = sub.add_parser(c)
        p.add_argument("--cache", default="/tmp/x2_2027_series.npz")
    sub.add_parser("summary")
    sub.add_parser("fees_summary")
    sub.add_parser("correct")
    sub.add_parser("register")
    a = ap.parse_args()
    {"theory": cmd_theory, "data": cmd_data, "synthetic": cmd_synthetic, "bootstrap": cmd_bootstrap, "fees": cmd_fees,
     "summary": cmd_summary, "fees_summary": cmd_fees_summary, "correct": cmd_correct, "register": cmd_register}[a.cmd](a)


if __name__ == "__main__":
    main()
