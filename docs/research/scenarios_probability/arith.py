"""
Arithmetic of SCENARIOS_PROBABILITY.md (no market data). Every number of the tables "limite superiore", "lordo
necessario" and "probabilità a priori" is produced here from the hypotheses written in SCENARIOS below, so that a
reader can change one hypothesis and see what moves.

Model (DERIVATO FORMALMENTE: second-order expansion of log(1 + x), CEILING_THEORY §4.1, ADVANTAGES Cor. 2):
  an event strategy takes `nu` trades per session, each with net excess e (gross minus round-trip cost c) and
  standard deviation s per unit of notional, at most `conc` trades open at once, gross leverage cap L, overnight
  financing `fin` per unit of notional per night held (CFD only). With fraction f of capital per trade,
      g(f) = nu * (f * (e - fin * nights) - 0.5 * f^2 * s^2),   0 <= f <= L / conc,
  maximised at f* = clip(e_net / s^2, 0, L / conc). Target g_dag = ln(1.005) nat per session (trading day).
  "gross needed" solves max_f g(f) = g_dag for the gross per trade, everything else fixed.

Gate (DISCOVERY_FRONTIER Prop. 6.1, 6.3(d)): n events in the reserved window, design effect deff, per-event Sharpe
  of the NET effect under H1 s1 = (gross_h1 - c) / s, G = n * s1^2 / (2 deff); one-sided test at 5 %:
  power = Phi(sqrt(2 G) - z_0.95). Prior p0 = P(H1 true). P(pass) = p0 * power + (1 - p0) * 0.05;
  P(H1 | pass) = p0 * power / P(pass).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from statistics import NormalDist

N = NormalDist()
G_DAG = math.log(1.005)
Z95 = N.inv_cdf(0.95)
K_SEL = 10  # scenarios compared in this document

# bp = basis points; s = per-trade standard deviation of the excess return over the holding interval.
# p0 = my prior that H1 (gross_h1) is true AND survives to the reserved window; p0_target = prior that the gross is at
# least the "gross needed" for +0.5 %/day. Reasons are in SCENARIOS_PROBABILITY.md §3. Values AFTER the quick check
# QC-D1 (§4): AO 0.10 -> 0.05 (p0_target 0.01 -> 0.004), CA 0.10 -> 0.04 (0.003 -> 0.001); the others unchanged.
# S8 EV: confirmation needs a historical end-of-day option panel (2023-01..2026-07, ~300 names x 14 seasons);
# S5 ORB: per-trade gross per dollar implied by the paper's own numbers (+1600 % in 8 years at <= 4x, no spread):
# about 5 bp (sources/letteratura.md), so H1 = 5 bp, optimistic 10 bp.
SCENARIOS = {
    "S1 RL": dict(vehicle="azioni, margine Reg T 2:1", L=2, conc=2, nu=0.4, nights=5, fin=0.0, c=12, s=600,
                  gross_h1=40, gross_opt=80, n_conf=5000, deff=3.0, p0=0.15, p0_target=0.002),
    "S2 CA": dict(vehicle="azioni, ordini d'asta MOC/MOO, 2:1", L=2, conc=2, nu=2, nights=1, fin=0.0, c=8, s=150,
                  gross_h1=12, gross_opt=25, n_conf=8000, deff=4.0, p0=0.04, p0_target=0.001),
    "S3 LE": dict(vehicle="CFD su indice USA, 20:1 (ESMA)", L=20, conc=1, nu=1 / 3, nights=0, fin=0.0, c=3, s=35,
                  gross_h1=6, gross_opt=10, n_conf=880, deff=1.0, p0=0.20, p0_target=0.02),
    "S4 AO": dict(vehicle="CFD su azioni (corto), 5:1", L=5, conc=2, nu=1.5, nights=0, fin=0.0, c=10, s=250,
                  gross_h1=25, gross_opt=45, n_conf=3000, deff=1.5, p0=0.05, p0_target=0.004),
"S5 ORB": dict(vehicle="CFD su azioni, 5:1", L=5, conc=4, nu=4, nights=0, fin=0.0, c=15, s=120,
                   gross_h1=5, gross_opt=10, n_conf=2400, deff=1.5, p0=0.08, p0_target=0.002),
    "S6 SC": dict(vehicle="CFD su azioni, 5:1", L=5, conc=2, nu=3, nights=0, fin=0.0, c=8, s=60,
                  gross_h1=10, gross_opt=16, n_conf=6000, deff=2.0, p0=0.05, p0_target=0.005),
    "S7 MR": dict(vehicle="CFD su mega cap, 5:1", L=5, conc=2, nu=4, nights=0, fin=0.0, c=6, s=30,
                  gross_h1=4, gross_opt=8, n_conf=10000, deff=2.0, p0=0.03, p0_target=0.002),
"S8 EV": dict(vehicle="opzioni USA a rischio definito", L=1, conc=4, nu=1.5, nights=1, fin=0.0, c=600, s=7000,
                  gross_h1=900, gross_opt=1400, n_conf=4200, deff=2.0, p0=0.08, p0_target=0.01),
    "S9 IX": dict(vehicle="azioni small/mid cap, 2:1", L=2, conc=2, nu=0.3, nights=5, fin=0.0, c=25, s=500,
                  gross_h1=60, gross_opt=150, n_conf=500, deff=1.5, p0=0.08, p0_target=0.003),
    "S10 DH": dict(vehicle="azioni, 2:1", L=2, conc=2, nu=0.3, nights=10, fin=0.0, c=12, s=900,
                   gross_h1=60, gross_opt=150, n_conf=2500, deff=4.0, p0=0.08, p0_target=0.001),
}


def growth(gross_bp: float, p: dict) -> tuple[float, float]:
    e = (gross_bp - p["c"]) / 1e4 - p["fin"] * p["nights"]
    s2 = (p["s"] / 1e4) ** 2
    fmax = p["L"] / p["conc"]
    f = min(max(e / s2, 0.0), fmax) if e > 0 else 0.0
    return p["nu"] * (f * e - 0.5 * f * f * s2), f


def gross_needed(p: dict) -> float | None:
    lo, hi = p["c"], p["c"] + 50 * p["s"]
    if growth(hi, p)[0] < G_DAG:
        return None
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if growth(mid, p)[0] >= G_DAG:
            hi = mid
        else:
            lo = mid
    return hi


def gate(p: dict) -> dict:
    s1 = max(p["gross_h1"] - p["c"], 0.0) / p["s"]  # an H1 below the cost can pass only by chance
    G = p["n_conf"] * s1 * s1 / (2 * p["deff"])
    power = N.cdf(math.sqrt(2 * G) - Z95) if G > 0 else 0.0
    p_pass = p["p0"] * power + (1 - p["p0"]) * 0.05
    se_bp = p["s"] * math.sqrt(p["deff"] / p["n_conf"])
    # selection among the K_SEL scenarios of this document (DISCOVERY_FRONTIER Cor. 3.3): G -> G - log K
    G_sel = G - math.log(K_SEL)
    power_sel = N.cdf(math.sqrt(2 * G_sel) - Z95) if G_sel > 0 else 0.05
    return {"G_nat": G, "power": power, "p_pass": p_pass, "p_true_given_pass": p["p0"] * power / p_pass,
            "se_bp": se_bp, "mde_bp": (Z95 + N.inv_cdf(0.80)) * se_bp, "G_after_selection": G_sel,
            "power_after_selection": power_sel, "p_target": p["p0_target"] * power}


def table() -> dict:
    out = {}
    for k, p in SCENARIOS.items():
        g_h1, f_h1 = growth(p["gross_h1"], p)
        g_opt, f_opt = growth(p["gross_opt"], p)
        gn = gross_needed(p)
        out[k] = {**p, "g_h1_pct_day": 100 * g_h1, "f_h1": f_h1, "g_opt_pct_day": 100 * g_opt, "f_opt": f_opt,
                  "gross_needed_bp": gn, "gross_needed_over_opt": (gn / p["gross_opt"]) if gn else None,
                  **gate(p)}
    return out


if __name__ == "__main__":
    res = table()
    print(f"target g = ln(1.005) = {G_DAG:.6f} nat/session; daily Sharpe at Kelly sqrt(2g) = {math.sqrt(2*G_DAG):.4f}"
          f" (annual, 252: {math.sqrt(2*G_DAG*252):.2f})")
    hdr = ("scen", "L", "c", "s", "H1", "opt", "g(H1)%", "g(opt)%", "needed", "need/opt", "G", "power", "P(pass)",
           "P(H1|pass)", "MDE", "G-lnK", "pow_sel", "P(target)")
    print(" | ".join(hdr))
    for k, r in res.items():
        print(" | ".join([k, f"{r['L']}", f"{r['c']}", f"{r['s']}", f"{r['gross_h1']}", f"{r['gross_opt']}",
                          f"{r['g_h1_pct_day']:.3f}", f"{r['g_opt_pct_day']:.3f}",
                          f"{r['gross_needed_bp']:.1f}" if r["gross_needed_bp"] else "—",
                          f"{r['gross_needed_over_opt']:.2f}" if r["gross_needed_over_opt"] else "—",
                          f"{r['G_nat']:.2f}", f"{r['power']:.2f}", f"{r['p_pass']:.3f}",
                          f"{r['p_true_given_pass']:.2f}", f"{r['mde_bp']:.1f}", f"{r['G_after_selection']:.2f}",
                          f"{r['power_after_selection']:.2f}", f"{r['p_target']:.4f}"]))
    Path(__file__).with_name("results").mkdir(exist_ok=True)
    Path(__file__).with_name("results").joinpath("arith.json").write_text(json.dumps(res, indent=1))
