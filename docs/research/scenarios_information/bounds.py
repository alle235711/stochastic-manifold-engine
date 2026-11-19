"""Arithmetic of SCENARIOS_INFORMATION.md: growth bounds, required effect, power and pre-gate probabilities. No data.

Run from the repo root:  python docs/research/scenarios_information/bounds.py   (writes results/bounds.json)

Every input is an ASSUMPTION written in the document (§3 and the table of §4), with its source or the label
CONGETTURA; this file only does the algebra, so a reader can change one number and see what moves. The only measured
input is kappa of scenario I (QC1, `results/qc1_delist_coverage.json`: share of announcement DAYS with at least one
coin that had a perpetual on Kraken Futures or Hyperliquid at t0).

Model (§3 of the document; DERIVATO FORMALMENTE: second-order expansion of the logarithm, independent positions,
daily returns of a held position i.i.d., no correlation between concurrent positions).
  Event families on stocks/options. Usable events nu per trading day, holding h days, at most k_max concurrent
  positions (1000 EUR and minimum commissions), executable share kappa. Expected busy slots k = min(k_max, kappa*nu*h),
  each with 1/k_max of the capital. With m the gross excess per event over the buy-and-hold, c the round-trip cost and
  sigma_e the per-event sd of the excess over h days:
      mu_d = (k/k_max) (m - c)/h ,    sd_d = sqrt(k)/k_max * sigma_e/sqrt(h)
      g(L) = L mu_d - L^2 sd_d^2 / 2 ,  L in [0, L_max]                  (log growth per day, nats)
  Isolated event days (scenario I): a fraction p_d = nu*kappa of calendar days carries one position-day:
      g(L) = p_d [ L (m - c) - L^2 sigma_e^2 / 2 ].
  Target: g = ln(1.005) per day. m_star = the gross excess per event that reaches it at the best L <= L_max.
  Provability (DISCOVERY_FRONTIER Prop. 6.1, 6.3(d)): a confirmation on n units with mean mu, sd sigma and design
  effect deff carries G = (n/deff)(mu/sigma)^2/2 nat; one-sided power = Phi(sqrt(2G) - z_{1-alpha}).
  Pre-gate (Bayes): P(pass) = p*power + (1-p)*alpha ; P(real | pass) = p*power / P(pass); alpha = 0.05/3 when three
  confirmations are run (DF Thm 4.5: the a priori odds are unchanged, the threshold rises by log 3).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from scipy.optimize import brentq
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
G_TARGET = math.log(1.005)
ALPHA = 0.05
ALPHA_3 = 0.05 / 3

_QC1 = HERE / "results" / "qc1_delist_coverage.json"
KAPPA_I = json.loads(_QC1.read_text())["kappa_day"]["union"] if _QC1.exists() else None

# nu: usable events per trading day (calendar day for I); h: holding days; k_max: concurrent positions; L_max: maximum
# leverage of the accessible instrument; kappa: executable share; m_hi: plausible upper gross excess per event;
# c: round-trip cost; sigma_e: per-event sd of the excess; p: prior that a net effect > 0 exists on the user's
# instrument; mu, sigma, n, deff: the confirmation design (units = events, sessions or months, see `unit`).
S = {
    "A": dict(name="Lettore: titoli Benzinga letti da Gemini, deriva a 5 sedute",
              nu=30, h=5, k_max=3, L_max=5, kappa=1.0, m_hi=0.004, c=0.002, sigma_e=0.06,
              p=0.25, mu=0.0003, sigma=0.0048, n=145, deff=1.0, unit="seduta (P1 del Lettore)"),
    "B": dict(name="8-K di small cap senza notizie di agenzia, letti da un LLM, dall'apertura successiva, 2 sedute",
              nu=6, h=2, k_max=3, L_max=5, kappa=1.0, m_hi=0.010, c=0.006, sigma_e=0.06,
              p=0.12, mu=0.003, sigma=0.06, n=870, deff=1.5, unit="evento"),
    "C": dict(name="Acquisti di gruppo degli insider (Form 4, codice P), small cap, 20 sedute",
              nu=1.6, h=20, k_max=3, L_max=5, kappa=1.0, m_hi=0.020, c=0.006, sigma_e=0.12,
              p=0.30, mu=0.005, sigma=0.12, n=3000, deff=3.0, unit="evento"),
    "D": dict(name="Calendario PDUFA estratto da EDGAR: corsa prima della decisione, uscita due sedute prima",
              nu=0.4, h=18, k_max=3, L_max=5, kappa=1.0, m_hi=0.050, c=0.006, sigma_e=0.20,
              p=0.15, mu=0.015, sigma=0.20, n=550, deff=1.2, unit="evento"),
    "E": dict(name="Registro ClinicalTrials.gov: cambi di stato prima del comunicato, put",
              nu=0.15, h=5, k_max=1, L_max=1, kappa=0.3, m_hi=0.050, c=0.030, sigma_e=0.25,
              p=0.05, mu=0.020, sigma=0.25, n=150, deff=1.0, unit="evento"),
    "F": dict(name="Contratti del Dipartimento della Difesa >= 10 % della capitalizzazione, 1 seduta",
              nu=0.2, h=1, k_max=3, L_max=5, kappa=1.0, m_hi=0.010, c=0.008, sigma_e=0.06,
              p=0.05, mu=0.003, sigma=0.06, n=300, deff=1.2, unit="evento"),
    "G": dict(name="Testi dei 10-K/10-Q che non cambiano (Lazy Prices), solo lato lungo, un trimestre",
              nu=10, h=63, k_max=3, L_max=5, kappa=1.0, m_hi=0.015, c=0.004, sigma_e=0.15,
              p=0.25, mu=0.004, sigma=0.025, n=66, deff=1.0, unit="mese (portafoglio dell'universo)"),
    "H": dict(name="Attenzione retail (pageview, liste dei piu' scambiati): corto con CFD, 20 sedute",
              nu=1.0, h=20, k_max=3, L_max=5, kappa=0.3, m_hi=0.047, c=0.025, sigma_e=0.25,
              p=0.05, mu=0.005, sigma=0.25, n=1000, deff=3.0, unit="evento"),
    "I": dict(name="Ritiri dal listino Binance: corto sul perpetual Kraken/Hyperliquid a +30 s (cancello statistico, "
                   "all'indietro, spot Binance 2022-02..2023-12)",
              nu=23 / 943, h=1, k_max=1, L_max=2, kappa=KAPPA_I, m_hi=0.065, c=0.008, sigma_e=0.08,
              p=0.60, mu=0.030, sigma=0.067, n=14, deff=1.0, unit="giorno d'annuncio (media del giorno)", iso=True),
    "I_fwd": dict(name="Ritiri Binance: verifica in avanti sul perpetual dell'utente, 24 mesi di carta",
                  nu=23 / 943, h=1, k_max=1, L_max=2, kappa=KAPPA_I, m_hi=0.065, c=0.008, sigma_e=0.08,
                  p=0.35, mu=0.025, sigma=0.067, n=13, deff=1.0, unit="giorno d'annuncio coperto", iso=True),
    "J": dict(name="Competenza di dominio su eventi tecnici a data nota, opzioni comprate (premio = 10 % del NAV)",
              nu=10 / 252, h=1, k_max=1, L_max=0.1, kappa=1.0, m_hi=0.20, c=0.03, sigma_e=1.0,
              p=0.10, mu=0.03, sigma=1.0, n=20, deff=1.0, unit="evento (rendimento sul premio)"),
}


def growth(s: dict, m: float) -> tuple:
    """(g, L_used, mu_d, sd_d) at the best leverage in [0, L_max]."""
    if s.get("iso"):
        pd_ = s["nu"] * s["kappa"]
        mu, var = pd_ * (m - s["c"]), pd_ * s["sigma_e"] ** 2
    else:
        k = min(s["k_max"], s["kappa"] * s["nu"] * s["h"])
        mu = (k / s["k_max"]) * (m - s["c"]) / s["h"]
        var = (k / s["k_max"] ** 2) * s["sigma_e"] ** 2 / s["h"]
    if mu <= 0 or var <= 0:
        return 0.0, 0.0, mu, math.sqrt(max(var, 0.0))
    L = min(mu / var, s["L_max"])
    return L * mu - 0.5 * L * L * var, L, mu, math.sqrt(var)


def m_star(s: dict) -> float:
    f = lambda m: growth(s, m)[0] - G_TARGET  # noqa: E731
    hi = s["c"] + 0.001
    while f(hi) < 0:
        hi = s["c"] + 2 * (hi - s["c"])
        if hi > 1e3:
            return float("inf")
    return brentq(f, s["c"], hi)


def power(s: dict, alpha: float) -> tuple:
    G = (s["n"] / s["deff"]) * (s["mu"] / s["sigma"]) ** 2 / 2
    return G, float(norm.cdf(math.sqrt(2 * G) - norm.ppf(1 - alpha)))


def main() -> dict:
    out = {}
    for k, s in S.items():
        g, L, mu, sd = growth(s, s["m_hi"])
        g1 = growth(dict(s, L_max=min(1.0, s["L_max"])), s["m_hi"])[0]
        G, pw = power(s, ALPHA)
        _, pw3 = power(s, ALPHA_3)
        pp, pp3 = s["p"] * pw + (1 - s["p"]) * ALPHA, s["p"] * pw3 + (1 - s["p"]) * ALPHA_3
        ms = m_star(s)
        out[k] = {"name": s["name"], "g_hi_pct_day": 100 * (math.exp(g) - 1), "g_hi_L1_pct_day": 100 * (math.exp(g1) - 1),
                  "L_used": L, "SR_d": (mu / sd) if sd > 0 else 0.0, "m_star_pct": 100 * ms,
                  "m_star_over_m_hi": ms / s["m_hi"], "G_nat": G, "power": pw, "P_pass": pp,
                  "P_real_given_pass": s["p"] * pw / pp, "power_a3": pw3, "P_pass_a3": pp3,
                  "P_real_given_pass_a3": s["p"] * pw3 / pp3, "inputs": {kk: v for kk, v in s.items() if kk != "name"}}
    return out


if __name__ == "__main__":
    res = main()
    hdr = (f"{'':6}{'g_hi%/g':>8}{'L=1':>7}{'L':>6}{'SR_d':>7}{'m* %':>8}{'m*/m_hi':>8}{'G nat':>7}{'pot.':>6}"
           f"{'P(pas)':>7}{'P(v|p)':>7}{'pot/3':>6}{'P(p)/3':>7}")
    print(f"kappa_I (QC1, giorni) = {KAPPA_I}")
    print(hdr)
    for k, r in res.items():
        print(f"{k:6}{r['g_hi_pct_day']:8.3f}{r['g_hi_L1_pct_day']:7.3f}{r['L_used']:6.2f}{r['SR_d']:7.3f}"
              f"{r['m_star_pct']:8.2f}{r['m_star_over_m_hi']:8.1f}{r['G_nat']:7.2f}{r['power']:6.2f}{r['P_pass']:7.3f}"
              f"{r['P_real_given_pass']:7.2f}{r['power_a3']:6.2f}{r['P_pass_a3']:7.3f}")
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "bounds.json").write_text(json.dumps({"kappa_I": KAPPA_I, "g_target": G_TARGET,
                                                              "scenarios": res}, indent=1))
