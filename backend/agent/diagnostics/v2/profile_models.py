"""
agent/diagnostics/v2/profile_models.py — Phase 0.4: cost profile of the v1
model suite at the v2 scale, and the T_EOD projection with P workers.

Measured on the cached daily frames (universe_candidates.py) with the
approved v1 model options (agent.fast_loop.model_params):
  * per ticker (T1): rough volatility on the history since the anchor,
    CWT cycle signal + HF energy on the last 504 returns; 20 tickers,
    median and p95 (one warm-up call excluded);
  * cross-sectional (T2): quantum dynamics (756 rows), metric graph (252
    rows, service defaults and the Lambda = 0 cluster graph), N in
    {16, 50, 100, 120}; the tickers beyond the admitted universe are
    synthetic series (agent.sim) and are labelled as such;
  * T3: Compiler (from the payloads) and risk gate with N = 120;
  * memory: peak RSS of a spawned worker after importing the models and
    running one rough + CWT task (resource.getrusage, KiB on Linux).

Projection (ADR-01): T_EOD(P) = T0 + sum_T1 / P_eff + T2 + T3 with the
chunked pool (chunks of 5, P_eff = min(P, n_chunks)); the one-off GAP_Z
reference rebuild (36 metric-graph runs) is reported separately.

    cd backend && ../venv/bin/python -m agent.diagnostics.v2.profile_models
Output: docs/agent_v2/phase0/profile.json and profile.md.
"""

from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from agent.config import load_config
from agent.diagnostics.v2._fetch import CACHE_DIR, load_long
from agent.fast_loop import LiveModels, _window, aligned, model_params

DOCS = Path(__file__).resolve().parents[4] / "docs" / "agent_v2" / "phase0"
SIZES = (16, 50, 100, 120)
N_TICKERS_T1 = 20


def _pct(xs: List[float]) -> Dict[str, float]:
    a = np.asarray(xs, dtype=float)
    return {"median_s": float(np.median(a)),
            "p95_s": float(np.percentile(a, 95)),
            "max_s": float(a.max()), "n": int(a.size)}


def _timed(fn, *a, **k):
    t0 = time.perf_counter()
    out = fn(*a, **k)
    return out, time.perf_counter() - t0


def per_ticker(frames: Dict[str, pd.DataFrame], tickers: List[str],
               p: Dict[str, Any]) -> Dict[str, Any]:
    from models.allocation.cwt_signal import cycle_signal, hf_energy_z
    models = LiveModels()
    anchor = pd.Timestamp(p["rough_anchor"])
    rough_t, cwt_t = [], []
    for i, t in enumerate([tickers[0]] + tickers):
        f = frames[t]
        hist = f.loc[f.index >= anchor]
        _pay, dt_r = _timed(models.rough, hist, p["rough"], ticker=t)
        r = np.diff(np.log(f["Close"].to_numpy(dtype=float)))[-504:]

        def cwt():
            cycle_signal(r, 0.05, 21)
            hf_energy_z(np.abs(r), (2.0, 8.0), 252)
        _o, dt_c = _timed(cwt)
        if i == 0:
            continue                                   # warm-up
        rough_t.append(dt_r)
        cwt_t.append(dt_c)
    tot = [a + b for a, b in zip(rough_t, cwt_t)]
    return {"rough": _pct(rough_t), "cwt": _pct(cwt_t), "total": _pct(tot),
            "tickers": tickers}


def panel(frames, universe: List[str], n: int):
    """First n admitted tickers, completed with synthetic series."""
    from agent.sim import synthetic_frames
    real = universe[:n]
    extra = [f"SYN{i:02d}" for i in range(n - len(real))]
    fr = {t: frames[t] for t in real}
    if extra:
        idx = frames[real[0]].index
        syn, _fx = synthetic_frames(extra, n_days=len(idx),
                                    start=str(idx[0].date()), seed=11)
        for t in extra:
            s = syn[t]
            s.index = idx
            fr[t] = s
    return fr, real + extra, len(extra)


def cross_sectional(frames, universe, p) -> Dict[str, Any]:
    models = LiveModels()
    out = {}
    for n in SIZES:
        fr, syms, n_syn = panel(frames, universe, n)
        ret, hi, lo, cl = aligned(fr, syms)
        m = len(ret)
        _q, t_qd = _timed(models.qd, *_window(ret, hi, lo, cl, m - 1,
                                              p["qd_rows"]), syms, p["qd"])
        win = _window(ret, hi, lo, cl, m - 1, p["graph_rows"])
        _g, t_g = _timed(models.graph, *win, syms, p["graph"])
        _gc, t_gc = _timed(models.graph, *win, syms, p["cluster_graph"])
        out[str(n)] = {"qd_s": t_qd, "graph_s": t_g, "cluster_graph_s": t_gc,
                       "synthetic_tickers": n_syn,
                       "qd_status": _q.get("status"),
                       "graph_status": _g.get("status")}
        print(f"N={n}: qd {t_qd:.2f}s graph {t_g:.2f}s cluster {t_gc:.2f}s",
              flush=True)
    return out


def gate_cost(n: int = 120, reps: int = 5) -> Dict[str, Any]:
    from models.allocation.risk_gate import GateLimits, run_gate
    rng = np.random.default_rng(1)
    ts = []
    for _ in range(reps):
        a = rng.normal(size=(n, n)) * 0.01
        sigma = a @ a.T / n + np.diag(rng.uniform(1e-4, 4e-4, n))
        w = rng.dirichlet(np.ones(n)) * 0.9
        cl = [f"C{int(x)}" for x in rng.integers(1, 6, n)]
        _o, dt = _timed(run_gate, w, np.zeros(n), np.zeros(n),
                        rng.uniform(20, 500, n), 1e6, sigma, cl,
                        np.full(n, 5e-4), np.full(n, 1e9), 3.4,
                        GateLimits())
        ts.append(dt)
    return _pct(ts)


def compiler_cost(frames, universe, p, cfg) -> Dict[str, Any]:
    """Compiler on N = 107 real tickers with the real payloads."""
    from agent.fast_loop import compiler_params
    from models.allocation.compiler import MarketSlice, compile_cycle
    models = LiveModels()
    syms = list(universe)
    ret, hi, lo, cl = aligned({t: frames[t] for t in syms}, syms)
    m = len(ret)
    anchor = pd.Timestamp(p["rough_anchor"])
    t0 = time.perf_counter()
    rough = {t: models.rough(frames[t].loc[frames[t].index >= anchor],
                             p["rough"], ticker=t) for t in syms}
    t_rough = time.perf_counter() - t0
    qd = models.qd(*_window(ret, hi, lo, cl, m - 1, p["qd_rows"]), syms,
                   p["qd"])
    win = _window(ret, hi, lo, cl, m - 1, p["graph_rows"])
    g = models.graph(*win, syms, p["graph"])
    gc = models.graph(*win, syms, p["cluster_graph"])
    market = {t: MarketSlice(frames[t]["Open"].to_numpy(),
                             frames[t]["High"].to_numpy(),
                             frames[t]["Low"].to_numpy(),
                             frames[t]["Close"].to_numpy(),
                             frames[t]["Volume"].to_numpy(),
                             str(frames[t].index[-1].date())) for t in syms}
    comp, t_comp = _timed(compile_cycle, str(frames[syms[0]].index[-1].date()),
                          syms, market, rough, qd, g, gc, None,
                          aligned_returns=ret.to_numpy(),
                          p=compiler_params(cfg))
    feats = comp["features"]
    none = {k: sum(1 for t in syms if feats[t][k].value is None)
            for k in feats[syms[0]]}
    nz_sc = sum(1 for t in syms if feats[t]["S_C"].value not in (None,))
    return {"n": len(syms), "serial_rough_all_s": t_rough,
            "compile_s": t_comp, "none_counts": none,
            "s_c_non_null": nz_sc, "mode_stress":
            comp["global"]["MODE_STRESS"].value,
            "clusters_k": comp["clusters"].get("k"),
            "cluster_reason": comp["clusters"].get("reason")}


def _worker_rss(conn, ticker_csv: str, ticker: str, p) -> None:
    import resource
    os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                      MKL_NUM_THREADS="1")
    base = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    from models.allocation.cwt_signal import cycle_signal, hf_energy_z
    frames = load_long(Path(ticker_csv))
    f = frames[ticker]
    models = LiveModels()
    hist = f.loc[f.index >= pd.Timestamp(p["rough_anchor"])]
    models.rough(hist, p["rough"], ticker=ticker)
    r = np.diff(np.log(f["Close"].to_numpy(dtype=float)))[-504:]
    cycle_signal(r, 0.05, 21)
    hf_energy_z(np.abs(r), (2.0, 8.0), 252)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    conn.send({"start_kib": base, "peak_kib": peak})
    conn.close()


def worker_memory(ticker: str, p) -> Dict[str, Any]:
    ctx = mp.get_context("spawn")
    a, b = ctx.Pipe()
    proc = ctx.Process(target=_worker_rss,
                       args=(b, str(CACHE_DIR / "daily.csv"), ticker, p))
    proc.start()
    res = a.recv()
    proc.join()
    return res


def projection(t1_per_ticker: float, t2: float, t3: float, t0: float,
               n: int, cpu: int) -> Dict[str, Any]:
    out = {}
    chunks = math.ceil(n / 5)
    for pw in sorted({1, 2, 4, min(max(cpu - 2, 1), 8)}):
        p_eff = min(pw, chunks)
        rounds = math.ceil(chunks / p_eff)
        t1 = rounds * 5 * t1_per_ticker
        out[str(pw)] = {"t1_s": t1, "t_eod_s": t0 + t1 + t2 + t3}
    return out


def markdown(res: Dict[str, Any]) -> str:
    pt = res["per_ticker"]
    lines = ["# Profilazione (Fase 0.4)", "",
             f"Macchina: {res['cpu']} CPU logiche, "
             f"{res['mem_total_gib']:.1f} GiB di RAM, nessuna GPU. "
             "Tempi in secondi, suite di test NON in esecuzione.", "",
             "## Modelli per-ticker (T1), 20 ticker", "",
             "| Modello | Mediana | p95 | Max |", "|---|---|---|---|"]
    for k in ("rough", "cwt", "total"):
        v = pt[k]
        lines.append(f"| {k} | {v['median_s']:.3f} | {v['p95_s']:.3f} | "
                     f"{v['max_s']:.3f} |")
    lines += ["", "## Modelli trasversali (T2)", "",
              "| N | QD | Grafo (servizio) | Grafo cluster (Λ=0) | "
              "Ticker sintetici |", "|---|---|---|---|---|"]
    for n, v in res["cross_sectional"].items():
        lines.append(f"| {n} | {v['qd_s']:.2f} | {v['graph_s']:.2f} | "
                     f"{v['cluster_graph_s']:.2f} | "
                     f"{v['synthetic_tickers']} |")
    g = res["gate_n120"]
    c = res["compiler"]
    lines += ["", f"Risk Gate con N = 120: mediana {g['median_s']:.3f} s, "
              f"p95 {g['p95_s']:.3f} s.",
              f"Compiler con N = {c['n']} (payload reali): "
              f"{c['compile_s']:.2f} s; rough vol seriale su tutti i ticker "
              f"{c['serial_rough_all_s']:.1f} s.",
              f"Feature nulle per nome (N = {c['n']}): "
              f"`{json.dumps(c['none_counts'])}`; S_C non nulli "
              f"{c['s_c_non_null']}; k dei cluster {c['clusters_k']} "
              f"({c['cluster_reason']}).", "",
              "## Memoria per worker (spawn)", "",
              "Picco RSS dopo un task: "
              f"{res['worker_mem']['peak_kib'] / 1024:.0f} MiB (avvio "
              f"{res['worker_mem']['start_kib'] / 1024:.0f} MiB).",
              "", "## Proiezione di T_EOD (N = "
              f"{res['n_universe']})", "",
              "| P | T1 (s) | T_EOD (s) |", "|---|---|---|"]
    for pw, v in res["projection"].items():
        lines.append(f"| {pw} | {v['t1_s']:.1f} | {v['t_eod_s']:.1f} |")
    lines += ["", f"Ricostruzione una tantum del riferimento GAP_Z "
              f"(36 grafi): ≈ {res['gap_reference_rebuild_s']:.0f} s.",
              "", f"**Decisione (ADR-02): {res['decision']}**", ""]
    return "\n".join(lines)


def main() -> int:
    cfg = load_config()
    p = model_params(cfg)
    frames = load_long(CACHE_DIR / "daily.csv")
    inc = json.loads((DOCS / "universe_candidates.json").read_text())
    universe = inc["included"]
    t20 = universe[::max(1, len(universe) // N_TICKERS_T1)][:N_TICKERS_T1]
    res: Dict[str, Any] = {"cpu": os.cpu_count(),
                           "mem_total_gib": os.sysconf("SC_PAGE_SIZE")
                           * os.sysconf("SC_PHYS_PAGES") / 2 ** 30,
                           "n_universe": len(universe)}
    res["per_ticker"] = per_ticker(frames, t20, p)
    print("per ticker", json.dumps(res["per_ticker"]["total"]), flush=True)
    res["cross_sectional"] = cross_sectional(frames, universe, p)
    res["gate_n120"] = gate_cost()
    res["compiler"] = compiler_cost(frames, universe, p, cfg)
    res["worker_mem"] = worker_memory(t20[0], p)
    n = len(universe)
    cs = res["cross_sectional"]["100"]
    t2 = cs["qd_s"] + cs["graph_s"] + cs["cluster_graph_s"]
    t3 = res["compiler"]["compile_s"] + 4 * res["gate_n120"]["p95_s"]
    t0 = 5.0                                           # vectorised prep
    per = res["per_ticker"]["total"]["p95_s"]
    res["projection"] = projection(per, t2, t3, t0, n, res["cpu"])
    res["gap_reference_rebuild_s"] = 36 * cs["graph_s"]
    worst = max(v["t_eod_s"] for v in res["projection"].values())
    res["decision"] = ("calcolo completo sull'universo (T_EOD ≤ 30 min "
                       "anche con P = 1)" if worst <= 1800 else
                       "calcolo completo con P worker; tier solo se "
                       "T_EOD(P) > 30 min")
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "profile.json").write_text(json.dumps(res, indent=2) + "\n")
    (DOCS / "profile.md").write_text(markdown(res))
    print(markdown(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
