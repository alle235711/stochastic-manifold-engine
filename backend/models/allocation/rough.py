"""
rough.py — rough volatility -> S_H, sigma_h, RV_ALARM and nu haircut inputs
(blueprint §2.2). Pure.
================================================================================
Block correlation of adjacent h-sums of fGn increments and its delta-method
error:
    rho_hat_i = 2^{2H_i - 1} - 1
    SE_rho_i  = 2 ln2 * 2^{2H_i - 1} * SE_H_i

Empirical-Bayes shrinkage over the identifiable tickers (ddof = 1):
    tau2 = max(0, Var_cs(rho_hat) - mean(SE_rho^2))   (tau2 = 0 if < 5)
    f_i  = tau2 / (tau2 + SE_rho_i^2);  rho_tilde = f rho_hat
    H_tilde = 1/2 + f (H_hat - 1/2)

Horizon risk and signal:
    sigma_h_i = sigma1_i * h^{H_tilde_i}
    S_H_i     = rho_tilde_i * S_{t-h,t} / sigma_h_i
A non-identifiable ticker has S_H = None and H_tilde = 1/2 (no evidence of
memory, so sigma_h uses the square-root-of-time rule). Tag: persist if
rho_tilde > 0, revert if < 0, neutral if exactly 0 (tau2 = 0).

H_ret identifiability: SE <= 0.10 (the estimator's rule for noise="none").
nu_hat(t) = SNR(t) * sigma_eps on the trailing H_vol fit; the nu haircut
fires when the current nu_hat is in the top decile of its previous
252-session history (identifiable points only).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .features import (
    FAILED, NOT_IDENTIFIABLE, UNAVAILABLE, Feature, directional_label,
    missing,
)

SE_MAX = 0.10
MIN_EB = 5
LN2 = math.log(2.0)


def block_rho(h):
    """rho_H = 2^{2H-1} - 1 (correlation of adjacent equal-length sums)."""
    return 2.0 ** (2.0 * np.asarray(h, dtype=float) - 1.0) - 1.0


def block_rho_se(h, se_h):
    """Delta method: d rho / dH = 2 ln2 2^{2H-1}."""
    return 2.0 * LN2 * 2.0 ** (2.0 * np.asarray(h, dtype=float) - 1.0) \
        * np.asarray(se_h, dtype=float)


def eb_shrink_rho(rho_hat, se_rho, identifiable, min_n: int = MIN_EB
                  ) -> Dict[str, Any]:
    """Empirical-Bayes shrinkage towards 0 in rho space (identifiable only).

    tau2 = max(0, Var_cs(rho_hat) - mean(SE^2)) with ddof = 1 over the
    identifiable entries (0 if fewer than min_n); f = tau2/(tau2 + SE^2);
    rho_tilde = f rho_hat. Non-identifiable entries get NaN.
    """
    rho = np.asarray(rho_hat, dtype=float)
    se = np.asarray(se_rho, dtype=float)
    ok = np.asarray(identifiable, dtype=bool) & np.isfinite(rho) & \
        np.isfinite(se)
    tau2 = 0.0
    if int(ok.sum()) >= min_n:
        tau2 = max(0.0, float(np.var(rho[ok], ddof=1)
                              - np.mean(se[ok] ** 2)))
    se_ok = np.where(ok, se, 1.0)
    denom = tau2 + se_ok ** 2
    f = np.where(ok, np.divide(tau2, denom, out=np.zeros_like(rho),
                               where=denom > 0), np.nan)
    rho_t = np.where(ok, np.nan_to_num(f) * np.where(ok, rho, 0.0), np.nan)
    return {"tau2": tau2, "n_identifiable": int(ok.sum()), "f": f,
            "rho_tilde": rho_t, "identifiable": ok}


def eb_shrinkage(h, se_h, identifiable, min_n: int = MIN_EB
                 ) -> Dict[str, Any]:
    """EB on rho_hat = 2^{2H-1} - 1, mapped back to H_tilde."""
    h = np.asarray(h, dtype=float)
    se_h = np.asarray(se_h, dtype=float)
    ok = np.asarray(identifiable, dtype=bool) & np.isfinite(h) & \
        np.isfinite(se_h)
    rho = np.where(ok, block_rho(np.where(ok, h, 0.5)), np.nan)
    se_rho = np.where(ok, block_rho_se(np.where(ok, h, 0.5),
                                       np.where(ok, se_h, 0.0)), np.nan)
    core = eb_shrink_rho(rho, se_rho, ok, min_n)
    f = core["f"]
    h_t = np.where(ok, 0.5 + np.nan_to_num(f) * (h - 0.5), 0.5)
    return {"tau2": core["tau2"], "n_identifiable": core["n_identifiable"],
            "rho_hat": rho, "se_rho": se_rho, "f": f,
            "rho_tilde": core["rho_tilde"], "h_tilde": h_t,
            "identifiable": ok}


def sigma_h(sigma1, h_tilde, horizon: int):
    return np.asarray(sigma1, dtype=float) * float(horizon) ** \
        np.asarray(h_tilde, dtype=float)


def signal_tag(rho_tilde: float) -> str:
    if rho_tilde > 0:
        return "persist"
    return "revert" if rho_tilde < 0 else "neutral"


@dataclass(frozen=True)
class RoughInputs:
    """Scalars extracted from one run_rough_volatility payload."""
    h_ret: Optional[float]
    se_ret: Optional[float]
    rv_alarm: Optional[bool]
    nu_now: Optional[float]
    nu_history: Sequence[Optional[float]]
    status: str


def _last(seq) -> Optional[Any]:
    return seq[-1] if seq else None


def extract_rough(payload: Optional[Dict[str, Any]],
                  alarm_source: str = "H_vol") -> RoughInputs:
    """Latest trailing scalars of a run_rough_volatility payload."""
    if not payload or payload.get("status") != "ok":
        return RoughInputs(None, None, None, None, [], "failed")
    tr = payload["H_ret"]["trailing"]
    tv = payload["H_vol"]["trailing"]
    sig = payload["diagnostics"]["sigma_eps"]
    nu = [None if (s is None or not ident) else float(s) * float(sig)
          for s, ident in zip(tv["snr"], tv["identifiable"])]
    states = {"H_vol": payload["regimes"]["H_vol"]["state"],
              "H_ret": payload["regimes"]["H_ret"]["state"]}
    if alarm_source == "H_vol_or_H_ret":
        alarm = bool(_last(states["H_vol"])) or bool(_last(states["H_ret"]))
    else:
        alarm = bool(_last(states[alarm_source]))
    return RoughInputs(_last(tr["H"]), _last(tr["se"]), alarm, _last(nu),
                       nu[:-1], "ok")


def nu_top_decile(nu_now: Optional[float],
                  history: Sequence[Optional[float]], window: int = 252,
                  quantile: float = 0.9, min_points: int = 21
                  ) -> Optional[bool]:
    """Current nu_hat >= the q-quantile of its previous `window` values."""
    if nu_now is None:
        return None
    hist = [x for x in list(history)[-window:] if x is not None]
    if len(hist) < min_points:
        return None
    return bool(nu_now >= float(np.quantile(hist, quantile)))


def rough_features(tickers: List[str], rough: Dict[str, RoughInputs],
                   sigma1: Dict[str, Optional[float]],
                   past_sum: Dict[str, Optional[float]], horizon: int = 21
                   ) -> Dict[str, Any]:
    """Per-ticker S_H, VOL_H, RV_ALARM and the EB diagnostics."""
    h = np.array([np.nan if rough[t].h_ret is None else rough[t].h_ret
                  for t in tickers])
    se = np.array([np.nan if rough[t].se_ret is None else rough[t].se_ret
                   for t in tickers])
    ident = np.isfinite(h) & np.isfinite(se) & (se <= SE_MAX)
    eb = eb_shrinkage(h, se, ident)
    out: Dict[str, Dict[str, Feature]] = {}
    for i, t in enumerate(tickers):
        s1 = sigma1.get(t)
        if s1 is None or not s1 > 0:
            vol = missing("VOL_H", "fraction/21d", UNAVAILABLE)
            sh = missing("S_H", "z/21d", UNAVAILABLE)
        else:
            sg = float(sigma_h(s1, eb["h_tilde"][i], horizon))
            vol = Feature("VOL_H", sg, "fraction/21d", reliable=True)
            ps = past_sum.get(t)
            if rough[t].status != "ok":
                sh = missing("S_H", "z/21d", FAILED)
            elif not ident[i]:
                sh = missing("S_H", "z/21d", NOT_IDENTIFIABLE)
            elif ps is None:
                sh = missing("S_H", "z/21d", UNAVAILABLE)
            else:
                rt = float(eb["rho_tilde"][i])
                val = rt * float(ps) / sg
                se_s = float(eb["f"][i] * eb["se_rho"][i]) * abs(
                    float(ps)) / sg
                sh = Feature("S_H", val, "z/21d", se=se_s, reliable=True,
                             label=directional_label(val),
                             tag=signal_tag(rt))
        alarm = rough[t].rv_alarm
        if rough[t].status != "ok":
            rv = missing("RV_ALARM", "flag", FAILED)
        elif alarm is None:
            rv = missing("RV_ALARM", "flag", UNAVAILABLE)
        else:
            rv = Feature("RV_ALARM", 1.0 if alarm else 0.0, "flag",
                         reliable=True, label="ON" if alarm else "OFF")
        out[t] = {"S_H": sh, "VOL_H": vol, "RV_ALARM": rv}
    diag = {"tau2": eb["tau2"], "n_identifiable": eb["n_identifiable"],
            "shrinkage": {t: (None if not ident[i] else float(eb["f"][i]))
                          for i, t in enumerate(tickers)},
            "h_tilde": {t: float(eb["h_tilde"][i])
                        for i, t in enumerate(tickers)}}
    return {"features": out, "diagnostics": diag}
