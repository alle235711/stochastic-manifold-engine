"""
x2_2027_grid.py — the realistic grid of docs/research/X2_2027_GRID.md under the pre-registration of prereg_grid.py
(registry line 12). Same simulator, same paths, same planning distribution, same three cost cases as X2_2027.

    cd backend
    python ../docs/research/x2_2027/x2_2027_grid.py check  --series SERIES.npz     # replicates X2_2027 numbers
    python ../docs/research/x2_2027/x2_2027_grid.py select --series SERIES.npz     # stage A: rule per cell
    python ../docs/research/x2_2027/x2_2027_grid.py run    --series SERIES.npz [--scenarios fee,base]
    python ../docs/research/x2_2027/x2_2027_grid.py tables                          # tables from the result files
    python ../docs/research/x2_2027/x2_2027_grid.py register {selection|results}

SERIES.npz holds u1 = the daily Mkt-RF excess returns 1926-07-01 .. 2026-07-31 of X2_2027 (build with `series`).
No other market data is read; no Sharpe estimate is made (the numbers are read from results/data.json).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing as mp
import os
import sys
import time
import zipfile
from pathlib import Path

import numpy as np
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))

from models.x2.goal import x_star_hit  # noqa: E402
from models.x2.sim import Policy, block_bootstrap_paths, simulate  # noqa: E402
from prereg_grid import FLOORS, GRID, NET_MULTIPLES, REGISTRY, S_FIXED, S_GRID, S_RUN, STUDY, TAX  # noqa: E402

RES = HERE / "results"                      # inputs of X2_2027 (data.json, bootstrap.json)
OUT = Path(os.environ.get("X2GRID_OUT", RES))  # outputs of the grid (X2GRID_OUT only for smoke tests)
P = 252
SEED = GRID["seed"]
NPATH = int(os.environ.get("X2GRID_PATHS", GRID["paths_per_cell"]))
CAP = 20
FEE_TOTAL = 0.002          # 2 EUR per order on 1000 EUR
RUIN = 0.01
MIX_SHARES = [0.1, 0.2, 0.3, 0.5]                      # share of X; 0 = Y alone = the Y single row
X_CELLS = ["m200F0", "m150F0"]
Y_CELLS = ["m150F50", "m125F50"]
B_NET = {m: 1.0 + (m - 1.0) / (1.0 - TAX) for m in NET_MULTIPLES}

# ---------------------------------------------------------------------------------------------------------------
# cells, rules, scenarios
# ---------------------------------------------------------------------------------------------------------------


def cell_name(m: float, F: float) -> str:
    return f"m{int(round(m * 100))}F{int(round(F * 100))}"


def build_cells(s_plan_net: float) -> dict:
    cells = {}
    for m in NET_MULTIPLES:
        for F in FLOORS:
            b = B_NET[m]
            bp = (b - F) / (1.0 - F)
            q = (1.0 - F) / (b - F)
            cells[cell_name(m, F)] = {"name": cell_name(m, F), "m": m, "F": F, "b": b, "b_cushion": bp, "q": q,
                                      "x": x_star_hit(s_plan_net, bp)["x"]}
    return cells


def candidates(cell: dict) -> list:
    if cell["F"] == 0.0:
        return ["P2", "P3", "P4a", "P4b"]
    return ["P2", "P3"]


def make_policy(cell: dict, kind: str) -> Policy:
    b = cell["b"]
    if kind == "P2":
        return Policy("const_lock", x=cell["x"])
    if kind == "P3":
        return Policy("browne", b=b)
    if kind == "P4a":
        return Policy("three_level", b=b, h=0.55, q_loss=0.15)
    if kind == "P4b":
        return Policy("three_level", b=b, h=0.55, q_loss=0.25)
    raise ValueError(kind)


SCENARIOS = {
    "base": dict(cost=0.0005, fin=0.02, fee=False, cap=CAP, protected=False, alts=True),
    "fee": dict(cost=0.0005, fin=0.02, fee=True, cap=CAP, protected=False, alts=True),
    "stress": dict(cost=0.0015, fin=0.035, fee=False, cap=CAP, protected=False, alts=True),
    "cap5": dict(cost=0.0005, fin=0.02, fee=True, cap=5, protected=False, alts=False),
    "cap10": dict(cost=0.0005, fin=0.02, fee=True, cap=10, protected=False, alts=False),
    "cap50": dict(cost=0.0005, fin=0.02, fee=True, cap=50, protected=False, alts=False),
    "fin0.5": dict(cost=0.0005, fin=0.005, fee=True, cap=CAP, protected=False, alts=False),
    "fin3.5": dict(cost=0.0005, fin=0.035, fee=True, cap=CAP, protected=False, alts=False),
    "fin5": dict(cost=0.0005, fin=0.05, fee=True, cap=CAP, protected=False, alts=False),
    "cost15": dict(cost=0.0015, fin=0.02, fee=True, cap=CAP, protected=False, alts=False),
    "protected": dict(cost=0.0005, fin=0.02, fee=True, cap=CAP, protected=True, alts=False),
}

# ---------------------------------------------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------------------------------------------


def _load_json(name: str):
    return json.loads((RES / f"{name}.json").read_text())


def planning() -> dict:
    d = _load_json("data")["U1"]
    se = d["se"]
    pv = 1.0 / (1.0 / 0.25 + 1.0 / se ** 2)
    return {"net_mean": d["post_mean"], "net_sd": d["post_sd"],
            "gross_mean": pv * d["sharpe_gross"] / se ** 2, "gross_sd": math.sqrt(pv), "se": se}


def mixture_weights(grid, mean: float, sd: float, n: int = 4001) -> np.ndarray:
    """c_i with: integral of the linear interpolant of a curve on `grid` against N(mean, sd) = sum_i c_i curve_i
    (clipped at the grid ends, exactly the integral of x2_2027.py::_p_bar)."""
    grid = np.asarray(grid, dtype=float)
    zz = np.linspace(-6, 6, n)
    w = norm.pdf(zz)
    w /= w.sum()
    ss = np.clip(mean + sd * zz, grid[0], grid[-1])
    return np.array([float(np.sum(w * np.interp(ss, grid, np.eye(grid.size)[i]))) for i in range(grid.size)])


def weighted_quantile(values: np.ndarray, weights: np.ndarray, qs) -> list:
    o = np.argsort(values)
    v, w = values[o], weights[o]
    cw = np.cumsum(w)
    cw /= cw[-1]
    return [float(v[min(np.searchsorted(cw, q), v.size - 1)]) for q in qs]


def load_series(path: Path) -> np.ndarray:
    x = np.load(path)["u1"]
    return x


def make_series(kf_zip: Path, out: Path) -> None:
    """Rebuilds the U1 series exactly as x2_2027.py::load_u1 (Mkt-RF, rows >= 2026-08-01 dropped at parse)."""
    import pandas as pd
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
    df = df.set_index("date")["Mkt-RF"].astype(float) / 100.0
    dropped = int((df.index >= pd.Timestamp("2026-08-01")).sum())
    df = df[df.index < pd.Timestamp("2026-08-01")]
    np.savez_compressed(out, u1=df.to_numpy())
    print("rows", df.size, "dropped_ge_cut", dropped, df.index[0].date(), df.index[-1].date(),
          "sha256_zip", hashlib.sha256(Path(kf_zip).read_bytes()).hexdigest())


# global state shared with forked workers
G: dict = {}


def init_globals(series: Path) -> None:
    x = load_series(series)
    rng = np.random.default_rng(SEED)
    G["x"] = x
    G["sd_bar"] = float(x.std(ddof=1))
    G["sigma0"] = float(x.std(ddof=1) * math.sqrt(P))
    G["base"] = block_bootstrap_paths(x, 0.0, NPATH, P, P, 21, rng)
    G["plan"] = planning()
    G["cells"] = build_cells(G["plan"]["net_mean"])
    G["c"] = mixture_weights(S_GRID, G["plan"]["gross_mean"], G["plan"]["gross_sd"])
    G["c_net"] = mixture_weights(S_GRID, G["plan"]["net_mean"], G["plan"]["net_sd"])


def paths_for(s: float) -> np.ndarray:
    return G["base"] + s * G["sd_bar"] / math.sqrt(P)


def sim_sub(cell_key: str, kind: str, s: float, scn: dict, share: float = 1.0, arrays: bool = True) -> dict:
    cell = G["cells"][cell_key]
    pol = make_policy(cell, kind)
    fee_sub = FEE_TOTAL / share if scn["fee"] else 0.0
    band = (0.5 if fee_sub > 0.003 else 0.25) if scn["fee"] else 0.0
    return simulate(paths_for(s), pol, steps_per_year=P, sigma0=G["sigma0"], ruin=RUIN, h=0.5, ewma_halflife=20.0,
                    cost=scn["cost"], fin_spread=scn["fin"], lev_cap=scn["cap"], b_eval=cell["b"],
                    fixed_fee=fee_sub, band=band, floor=cell["F"],
                    floor_protected=bool(scn["protected"]) and cell["F"] > 0.0, return_arrays=arrays)


# ---------------------------------------------------------------------------------------------------------------
# check: replication of X2_2027
# ---------------------------------------------------------------------------------------------------------------


def cmd_check(args) -> None:
    init_globals(Path(args.series))
    boot = _load_json("bootstrap")
    scn = SCENARIOS["base"]
    out = {"paths": NPATH}
    for name, kind, lab in (("P2", "P2", "const_lock(x=3.02)"), ("P3", "P3", "browne(b=2.351)")):
        ref = next(r for r in boot if r["underlying"] == "U1" and r["policy"] == lab and r["costs"] == "base"
                   and r["cap"] == 20 and r["tax"] == "tax26" and abs(r["s"] - 0.4) < 1e-12)
        res = sim_sub("m200F0", kind, 0.4, scn, arrays=False)
        out[name] = {"new": res["p_target"], "x2_2027": ref["p_target"], "diff": res["p_target"] - ref["p_target"],
                     "median_new": res["median_W"], "median_x2_2027": ref["median_W"],
                     "maxdd_new": res["mean_maxdd"], "maxdd_x2_2027": ref["mean_maxdd"]}
    out["x_P2_cell_m200F0"] = G["cells"]["m200F0"]["x"]
    out["ok"] = all(abs(out[k]["diff"]) < 1e-9 for k in ("P2", "P3")) if NPATH == 20000 else None
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "grid_check.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))
    if NPATH == 20000 and not out["ok"]:
        raise SystemExit("replication of X2_2027 failed")


# ---------------------------------------------------------------------------------------------------------------
# stage A: selection of the rule per cell
# ---------------------------------------------------------------------------------------------------------------


def _task_select(a):
    cell_key, kind, s = a
    res = sim_sub(cell_key, kind, s, SCENARIOS["base"])
    arr = res.pop("arrays")
    b = G["cells"][cell_key]["b"]
    return (cell_key, kind, s, (arr["W_T"] >= b).astype(np.uint8), arr["maxdd"].astype(np.float32),
            (arr["W_T"] < 0.5).astype(np.uint8))


def cmd_select(args) -> None:
    init_globals(Path(args.series))
    tasks = [(ck, kind, s) for ck, cell in G["cells"].items() for kind in candidates(cell) for s in S_GRID]
    tasks.sort(key=lambda t: -(t[1].startswith("P4")))
    acc: dict = {}
    t0 = time.time()
    with mp.get_context("fork").Pool(args.procs) as pool:
        for ck, kind, s, hit, dd, bh in pool.imap_unordered(_task_select, tasks):
            i = S_GRID.index(s)
            a = acc.setdefault((ck, kind), {"hit": np.zeros(NPATH), "dd": np.zeros(NPATH), "bh": np.zeros(NPATH)})
            a["hit"] += G["c"][i] * hit
            a["dd"] += G["c"][i] * dd
            a["bh"] += G["c"][i] * bh
    out = {"time_s": time.time() - t0, "paths": NPATH, "cells": {}}
    for ck, cell in G["cells"].items():
        cands = {}
        for kind in candidates(cell):
            a = acc[(ck, kind)]
            cands[kind] = {"p_target_bar": float(a["hit"].mean()),
                           "se": float(a["hit"].std(ddof=1) / math.sqrt(NPATH)),
                           "mean_maxdd_bar": float(a["dd"].mean()), "p_below_half_bar": float(a["bh"].mean())}
        best = max(cands, key=lambda k: cands[k]["p_target_bar"])
        ties = [k for k in cands if cands[best]["p_target_bar"] - cands[k]["p_target_bar"] <= cands[best]["se"]]
        sel = min(ties, key=lambda k: cands[k]["mean_maxdd_bar"])
        out["cells"][ck] = {"cell": cell, "candidates": cands, "best_by_p": best, "ties_within_1se": ties,
                            "selected": sel}
        print(ck, "x=%.3f" % cell["x"], {k: round(v["p_target_bar"], 4) for k, v in cands.items()}, "->", sel,
              "ties", ties, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "grid_selection.json").write_text(json.dumps(out, indent=1))


# ---------------------------------------------------------------------------------------------------------------
# stage B/C: scenarios (singles, alternatives, mixes) on common random numbers
# ---------------------------------------------------------------------------------------------------------------


def row_list(scn: dict, selection: dict) -> list:
    sel = {ck: v["selected"] for ck, v in selection["cells"].items()}
    rows = [{"key": f"S|{ck}:{sel[ck]}", "type": "S", "cell": ck, "kind": sel[ck], "selected": True}
            for ck in G["cells"]]
    if scn["alts"]:
        for ck, cell in G["cells"].items():
            for kind in ("P2", "P3"):
                if kind != sel[ck]:
                    rows.append({"key": f"S|{ck}:{kind}", "type": "S", "cell": ck, "kind": kind, "selected": False})
    for xc in X_CELLS:
        for yc in Y_CELLS:
            for a in MIX_SHARES:
                rows.append({"key": f"M|{xc}:{sel[xc]}|{yc}:{sel[yc]}|{a}", "type": "M", "x": xc, "kx": sel[xc],
                             "y": yc, "ky": sel[yc], "alpha": a})
    return rows


def _maxdd_path(Wp: np.ndarray) -> np.ndarray:
    peak = np.maximum.accumulate(Wp, axis=1)
    return (1.0 - Wp / peak).max(axis=1)


def _task_scn(a):
    scn_name, s, selection = a
    scn = SCENARIOS[scn_name]
    rows = row_list(scn, selection)
    cache: dict = {}

    def sub(ck, kind, share):
        sh = share if scn["fee"] else 1.0
        key = (ck, kind, round(sh, 6))
        if key not in cache:
            cache[key] = sim_sub(ck, kind, s, scn, share=sh, arrays=True)
        return cache[key]

    bth = [B_NET[1.25], B_NET[1.5], B_NET[2.0]]
    out = {}
    for r in rows:
        if r["type"] == "S":
            res = sub(r["cell"], r["kind"], 1.0)
            ar = res["arrays"]
            WT = ar["W_T"]
            dd = ar["maxdd"]
            F = G["cells"][r["cell"]]["F"]
            rec = {"WT": WT.astype(np.float32), "dd": dd.astype(np.float32), "dead": ar["dead"].astype(np.uint8),
                   "below_floor": (WT < F - 1e-9).astype(np.uint8)}
            for nm, th in zip(("ge125", "ge150", "ge200"), bth):
                rec[nm] = (WT >= th).astype(np.uint8)
            rec["bh"] = (WT < 0.5).astype(np.uint8)
            rec["scal"] = {k: float(res[k]) for k in (
                "mean_leverage_active", "mean_leverage_total", "share_bars_capped", "mean_orders", "mean_turnover",
                "max_k")}
            rec["scal"]["max_k_path_mean"] = float(ar["k_max"].mean())
        else:
            al = r["alpha"]
            rx = sub(r["x"], r["kx"], al)
            ry = sub(r["y"], r["ky"], 1.0 - al)
            ax, ay = rx["arrays"], ry["arrays"]
            WT = al * ax["W_T"] + (1.0 - al) * ay["W_T"]
            Wp = al * ax["W_path"].astype(np.float64) + (1.0 - al) * ay["W_path"].astype(np.float64)
            Wp[:, -1] = WT
            dd = _maxdd_path(Wp)
            tx = (ax["W_T"] >= G["cells"][r["x"]]["b"]).astype(float)
            ty = (ay["W_T"] >= G["cells"][r["y"]]["b"]).astype(float)
            wx, wy = ax["W_T"], ay["W_T"]
            rec = {"WT": WT.astype(np.float32), "dd": dd.astype(np.float32)}
            for nm, th in zip(("ge125", "ge150", "ge200"), bth):
                rec[nm] = (WT >= th).astype(np.uint8)
            rec["bh"] = (WT < 0.5).astype(np.uint8)
            rec["mom"] = {"x": float(wx.mean()), "y": float(wy.mean()), "xx": float((wx * wx).mean()),
                          "yy": float((wy * wy).mean()), "xy": float((wx * wy).mean()),
                          "tx": float(tx.mean()), "ty": float(ty.mean()), "txty": float((tx * ty).mean())}
        out[r["key"]] = rec
    return scn_name, s, out


def _binom(p: float, n: int) -> float:
    return math.sqrt(max(p * (1 - p), 1e-12) / n)


def cmd_run(args) -> None:
    init_globals(Path(args.series))
    selection = json.loads((OUT / "grid_selection.json").read_text())
    names = args.scenarios.split(",") if args.scenarios else list(SCENARIOS)
    tasks = [(n, s, selection) for n in names for s in S_RUN]
    plan = G["plan"]
    acc: dict = {}
    t0 = time.time()
    with mp.get_context("fork").Pool(args.procs) as pool:
        for scn_name, s, out in pool.imap_unordered(_task_scn, tasks):
            for key, rec in out.items():
                a = acc.setdefault((scn_name, key), {"w": {}, "fixed": {}, "WT": [], "mom": [], "scal": []})
                if s in S_GRID:
                    c = G["c"][S_GRID.index(s)]
                    for m in ("ge125", "ge150", "ge200", "bh", "dd", "dead", "below_floor"):
                        if m in rec:
                            a["w"].setdefault(m, np.zeros(NPATH))
                            a["w"][m] += c * rec[m].astype(float)
                    a["WT"].append((c, rec["WT"]))
                    if "mom" in rec:
                        a["mom"].append((c, rec["mom"]))
                    if "scal" in rec:
                        a["scal"].append((c, rec["scal"]))
                if s in S_FIXED:
                    f = {"mean_W": float(rec["WT"].mean()), "median_W": float(np.median(rec["WT"])),
                         "mean_maxdd": float(rec["dd"].mean())}
                    for m in ("ge125", "ge150", "ge200", "bh", "dead", "below_floor"):
                        if m in rec:
                            p = float(rec[m].mean())
                            f[f"p_{m}"] = p
                            f[f"se_{m}"] = _binom(p, NPATH)
                    if "mom" in rec:
                        f["mom"] = rec["mom"]
                    if "scal" in rec:
                        f["scal"] = rec["scal"]
                    a["fixed"][f"{s:+.2f}"] = f
            print(f"{scn_name} s={s:+.2f} done {time.time() - t0:.0f}s", flush=True)
    for n in names:
        res = {"scenario": n, "spec": SCENARIOS[n], "paths": NPATH, "planning": plan, "rows": {}}
        for (sn, key), a in acc.items():
            if sn != n:
                continue
            row = {"planning": {}, "fixed_s": dict(sorted(a["fixed"].items()))}
            for m, arr in a["w"].items():
                row["planning"][m] = {"value": float(arr.mean()), "se": float(arr.std(ddof=1) / math.sqrt(NPATH))}
            wts = np.concatenate([np.full(v.size, c / v.size) for c, v in a["WT"]])
            vals = np.concatenate([v for _, v in a["WT"]]).astype(float)
            q = weighted_quantile(vals, wts, (0.05, 0.5, 0.95))
            row["planning"]["median_W"] = {"value": q[1]}
            row["planning"]["q05_W"] = {"value": q[0]}
            row["planning"]["q95_W"] = {"value": q[2]}
            row["planning"]["mean_W"] = {"value": float(sum(c * v.astype(float).mean() for c, v in a["WT"]))}
            if a["scal"]:
                row["planning"]["scal"] = {k: float(sum(c * d[k] for c, d in a["scal"])) for k in a["scal"][0][1]}
            if a["mom"]:
                mm = {k: float(sum(c * d[k] for c, d in a["mom"])) for k in a["mom"][0][1]}
                cov = mm["xy"] - mm["x"] * mm["y"]
                vx, vy = mm["xx"] - mm["x"] ** 2, mm["yy"] - mm["y"] ** 2
                ct = mm["txty"] - mm["tx"] * mm["ty"]
                vtx, vty = mm["tx"] * (1 - mm["tx"]), mm["ty"] * (1 - mm["ty"])
                row["planning"]["corr_WT"] = {"value": float(cov / math.sqrt(vx * vy)) if vx > 0 and vy > 0 else None}
                row["planning"]["corr_target"] = {"value": float(ct / math.sqrt(vtx * vty))
                                                  if vtx > 0 and vty > 0 else None}
            res["rows"][key] = row
        (OUT / f"grid_scn_{n}.json").write_text(json.dumps(res, indent=1))
    print("done", time.time() - t0)


# ---------------------------------------------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------------------------------------------


def cmd_register(args) -> None:
    from research import registry
    lines = registry.read_trials(REGISTRY)
    if args.what == "selection":
        if any(ln.get("study") == f"{STUDY}.selection" for ln in lines):
            raise SystemExit("already registered")
        sel = json.loads((OUT / "grid_selection.json").read_text())
        chk = json.loads((OUT / "grid_check.json").read_text())
        registry.append_trial(
            study=f"{STUDY}.selection", label="exploratory",
            config={"rule": "prereg: highest integrated P(target), ties within 1 SE -> lower mean max drawdown",
                    "paths": NPATH, "seed": SEED},
            dataset_window={"U1": ["1926-07-01", "2026-07-31"]},
            metrics={"replication_check": chk, "selected": {ck: v["selected"] for ck, v in sel["cells"].items()},
                     "p_target_bar": {ck: {k: c["p_target_bar"] for k, c in v["candidates"].items()}
                                      for ck, v in sel["cells"].items()}},
            note="stage A of the grid: rule per cell, written before the evaluation runs", path=REGISTRY)
    else:
        if any(ln.get("study") == f"{STUDY}.results" for ln in lines):
            raise SystemExit("already registered")
        tb = json.loads((OUT / "grid_tables.json").read_text())
        registry.append_trial(
            study=f"{STUDY}.results", label="exploratory",
            config={"scenarios": list(SCENARIOS), "paths": NPATH, "seed": SEED},
            dataset_window={"U1": ["1926-07-01", "2026-07-31"]},
            metrics={"final_table_fee": tb["final"]["fee"][:12], "pareto": tb["pareto"]},
            note="evaluation of the grid; every table is in results/grid_*.json", path=REGISTRY)
    print("registered", len(registry.read_trials(REGISTRY)))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("series")
    p.add_argument("--kf", required=True)
    p.add_argument("--out", required=True)
    for c in ("check", "select", "run"):
        p = sub.add_parser(c)
        p.add_argument("--series", required=True)
        p.add_argument("--procs", type=int, default=4)
        if c == "run":
            p.add_argument("--scenarios", default="")
    sub.add_parser("tables")
    p = sub.add_parser("register")
    p.add_argument("what", choices=["selection", "results"])
    a = ap.parse_args()
    if a.cmd == "series":
        make_series(Path(a.kf), Path(a.out))
    elif a.cmd == "tables":
        from x2_2027_grid_tables import cmd_tables
        cmd_tables()
    else:
        {"check": cmd_check, "select": cmd_select, "run": cmd_run, "register": cmd_register}[a.cmd](a)


if __name__ == "__main__":
    main()
