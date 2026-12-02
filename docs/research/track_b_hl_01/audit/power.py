"""
audit/power.py — point 6: power and MDE of the validation (212 days) and of the final test, with the selection-corrected effect.
Registered (B0 'power', B2): primary effect SR_shrunk = max(0, SR_hat - SR0(N_eff primary, V = 1/(T-1))) (numerator of the DSR);
sensitivity: lower 95 % one-sided circular-block-bootstrap bound of the discovery Sharpe. One-sided test at 5 %, power 0.8.

Test statistic of the study's validation rule: one-sided HAC t >= 1.645 on the mean of the daily net. With kappa = SE_HAC sqrt(T)/sd of the
discovery series (heavy tails / dependence inflation), the mean t at annualised true Sharpe S over T days is S sqrt(T/365)/kappa.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import stats as sps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dsr_audit import emax, nw_lag, nw_lrv  # noqa: E402

Z95, Z80 = 1.6448536, 0.8416212
ANN = 365.0


def kappa_of(x: np.ndarray) -> float:
    return math.sqrt(nw_lrv(x, nw_lag(x.size)) / x.size) / (x.std(ddof=1) / math.sqrt(x.size))


def power_at(S_ann: float, T: int, kappa: float) -> float:
    return float(sps.norm.cdf(S_ann * math.sqrt(T / ANN) / kappa - Z95))


def mde_sharpe_ann(T: int, kappa: float) -> float:
    return (Z95 + Z80) * kappa * math.sqrt(ANN / T)


def days_for_power(S_ann: float, kappa: float, power: float = 0.8) -> float:
    zb = sps.norm.ppf(power)
    return ANN * ((Z95 + zb) * kappa / S_ann) ** 2


def boot_sharpe_lb(x: np.ndarray, reps: int = 10000, block: int = 10, seed: int = 20261202) -> float:
    rng = np.random.default_rng(seed)
    T = x.size
    nb = -(-T // block)
    sr = np.empty(reps)
    for r in range(reps):
        st = rng.integers(0, T, size=nb)
        y = x[((st[:, None] + np.arange(block)[None, :]) % T).ravel()[:T]]
        sr[r] = y.mean() / y.std(ddof=1) * math.sqrt(ANN)
    return float(np.quantile(sr, 0.05))


def run(series: dict, n_eff_primary: float, n_mc: float) -> dict:
    out = {}
    for name, x in series.items():
        T = x.size
        sr = float(x.mean() / x.std(ddof=1) * math.sqrt(ANN))
        kap = kappa_of(x)
        sr0 = lambda n: math.sqrt(1.0 / (T - 1)) * emax(n) * math.sqrt(ANN)  # noqa: E731
        eff = {"naive": sr,
               "shrunk_primary(N_eff=%.1f)" % n_eff_primary: max(0.0, sr - sr0(n_eff_primary)),
               "shrunk_MC(N=%d)" % n_mc: max(0.0, sr - sr0(n_mc)),
               "shrunk_N127": max(0.0, sr - sr0(127)),
               "bootstrap_lb95": boot_sharpe_lb(x)}
        r = dict(sr_hat_ann=sr, kappa=kap, sr0_ann={"N_eff": sr0(n_eff_primary), "N_mc": sr0(n_mc), "N127": sr0(127)})
        for T_win, label in ((212, "validation_212d"), (124, "final_test_124d_to_2026-12-02"), (365, "one_year"), (730, "two_years")):
            r[label] = dict(MDE_sharpe_ann=mde_sharpe_ann(T_win, kap),
                            power={k: power_at(v, T_win, kap) for k, v in eff.items()})
        r["days_for_power_0.8"] = {k: (days_for_power(v, kap) if v > 0 else None) for k, v in eff.items()}
        r["effects"] = eff
        out[name] = r
    return out
