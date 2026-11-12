"""
One cell of the map: (symbol, horizon, family) -> information with an interval, cost, ceiling, verdict.

Inputs are arrays already thinned to at most `max_samples` rows, the counts BEFORE thinning (they set the number of
periods per day), and the raw period volatility (for the Gaussian-form ceiling). The statistics:

  KSG        information of the standardised next-bar return given the family's features (linear projection to
             `max_features` coordinates when the family has more, refitted inside every permutation). It includes
             information about the SCALE and the artefact of dividing the label and the features by the same
             volatility (a few 1e-3 nats): it is an UPPER-side figure, the one used to EXCLUDE.
  copula     Gaussian-copula information on the FULL feature set (a lower bound of the true information that sees
             monotone/linear dependence of the location and is blind to scale effects): the one used for NON ESCLUSO,
             together with its block-shift permutation test.
  flags      `scale_only` (KSG finds information, the copula and its test do not: not monetisable, Prop. 4.3),
             `riduzione-sospetta` (the copula on the full set exceeds the projected KSG: the projection lost
             information, an ESCLUSO is withdrawn).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

import numpy as np

from models.ceiling import bounds as B
from models.ceiling import costs as C
from models.ceiling import mi as MI

from .config import MapConfig

KSG_SD_COEFF = 0.6  # sd(KSG) ~ 0.6 / sqrt(n) nats (measured: 0.57 at n = 1000, 0.57 at 8000, 0.63 at 30000; rho = 0)

COLUMNS = (
    "symbol", "horizon_s", "family", "verdict", "reason", "flags", "n_valid", "n_used", "n_days", "n_per_day", "d",
    "d_used", "features", "mi", "mi_lo", "mi_hi", "mi_local", "mi_local_lo", "mi_local_hi", "se", "mde_info",
    "mde_daily", "copula_mi", "copula_lo", "copula_hi", "p_value", "sigma_h", "half_spread", "fee_taker",
    "cost_one_way", "passive_cost", "cost_mode", "target_log", "ceiling_info_daily", "ceiling_cost_daily", "k_hi",
    "required_info", "n_needed",
    "q_star", "note",
)


@dataclass
class CellInput:
    symbol: str
    horizon_s: int
    family: str
    X: Optional[np.ndarray] = None
    ys: Optional[np.ndarray] = None
    names: Tuple[str, ...] = ()
    n_valid: int = 0
    n_days: float = 0.0
    sigma_h: float = float("nan")
    half_spread: Optional[float] = None
    fee_taker: Optional[float] = None
    passive_cost: Optional[float] = None  # measured NET one-way cost of passive execution (C1/C2 replay), fraction
    available: bool = True
    unavailable_reason: str = ""
    note: str = ""
    extra: Dict[str, object] = field(default_factory=dict)


def _blank(ci: CellInput) -> Dict[str, object]:
    r: Dict[str, object] = {c: None for c in COLUMNS}
    r.update(symbol=ci.symbol, horizon_s=ci.horizon_s, family=ci.family, features=",".join(ci.names),
             n_valid=ci.n_valid, n_days=ci.n_days, fee_taker=ci.fee_taker, half_spread=ci.half_spread,
             sigma_h=ci.sigma_h, note=ci.note, flags="")
    return r


def _thin(a: np.ndarray, limit: int) -> np.ndarray:
    n = a.shape[0]
    if n <= limit:
        return a
    stride = int(math.ceil(n / limit))
    return a[::stride]


def evaluate_cell(ci: CellInput, cfg: MapConfig) -> Dict[str, object]:
    r = _blank(ci)
    r["target_log"] = cfg.target_log
    if not ci.available:
        r.update(verdict=B.VERDICT_UNDETERMINED, reason=ci.unavailable_reason or "famiglia non disponibile")
        return r
    n = 0 if ci.X is None else int(ci.X.shape[0])
    n_per_day = ci.n_valid / ci.n_days if ci.n_days > 0 else float("nan")
    r["n_per_day"] = n_per_day
    if n < cfg.min_samples or not math.isfinite(n_per_day) or not math.isfinite(ci.sigma_h):
        r.update(n_used=n, d=0 if ci.X is None else ci.X.shape[1])
        if n >= 2:
            mde_info = MI.mde(KSG_SD_COEFF / math.sqrt(n))
            r["mde_info"] = mde_info
            r["mde_daily"] = mde_info * n_per_day if math.isfinite(n_per_day) else None
        r.update(verdict=B.VERDICT_UNDETERMINED,
                 reason=f"dati insufficienti ({n} osservazioni < {cfg.min_samples}); MDE analitico "
                        f"{0 if r['mde_info'] is None else r['mde_info']:.4f} nat/periodo")
        return r
    X = np.asarray(ci.X, dtype=float)
    ys = np.asarray(ci.ys, dtype=float)
    d = X.shape[1]
    r.update(n_used=n, d=d)
    flags = []
    # 1. KSG (upper side)
    if d <= cfg.max_features:
        e = MI.estimate_mi(X, ys, k=cfg.k, n_perm=0, seed=cfg.seed)
        d_used = d
    else:
        e = MI.estimate_mi_reduced(X, ys, cfg.max_features, k=cfg.k, n_perm=0, seed=cfg.seed)
        d_used = int(e.get("kept", cfg.max_features))
        flags.append(f"proiezione {d}->{d_used}")
    info_hi = max(e["hi"], e["hi_local"])
    # 2. Gaussian copula on the full feature set + block-shift permutation test (location, blind to scale)
    cop = MI.estimate_mi(X, ys, method="gaussian", n_perm=cfg.n_perm, B=300, seed=cfg.seed)
    p = cop["p_value"]
    info_lo = min(cop["lo"], info_hi)
    if d > cfg.max_features and cop["lo"] > e["hi"] + 1e-12:
        flags.append("riduzione-sospetta")
    if e["lo"] > 0 and math.isfinite(p) and p > cfg.alpha:
        flags.append("scale_only")
    r.update(d_used=d_used, mi=e["mi"], mi_lo=e["lo"], mi_hi=e["hi"], mi_local=e["mi_local"],
             mi_local_lo=e["lo_local"], mi_local_hi=e["hi_local"], se=e["se"], mde_info=e["mde"],
             mde_daily=e["mde"] * n_per_day, copula_mi=cop["mi"], copula_lo=cop["lo"], copula_hi=cop["hi"],
             p_value=p)
    # 3. cost, one way (the weaker exclusion, valid for round-trip and carried positions). Without a measured passive
    #    cost the verdict is about strategies that PAY the taker cost; a measured passive cost (C1/C2) that is lower
    #    replaces it (pessimistic rule of costs.effective_cost); a passive cost <= 0 is the regime of Prop. 4.11 where
    #    the flow, not the cost, binds: the cost is floored at 0 and the cost-based exclusion cannot fire.
    taker = C.taker_cost(ci.fee_taker, ci.half_spread)
    eff = C.effective_cost(taker, ci.passive_cost)
    c1 = eff["one_way"]
    r.update(cost_one_way=c1, passive_cost=ci.passive_cost, cost_mode=eff["mode"] or "taker")
    if eff["negative_passive"]:
        flags.append("passivo<=0")
    # 4. verdict
    v = B.verdict(info_lo, info_hi, ci.sigma_h, n_per_day, c1, target=cfg.target_log, p_independence=p,
                  alpha=cfg.alpha, a=cfg.slack_a, kappa_v=cfg.kappa_v, enough_data=True)
    verdict, reason = v["verdict"], v["reason"]
    if verdict == B.VERDICT_EXCLUDED and "riduzione-sospetta" in flags:
        verdict, reason = B.VERDICT_UNDETERMINED, "proiezione con perdita di informazione (copula): esclusione ritirata"
    if verdict == B.VERDICT_NOT_EXCLUDED and "scale_only" in flags:
        verdict, reason = B.VERDICT_UNDETERMINED, "solo informazione di scala (copula/test non significativi)"
    r.update(verdict=verdict, reason=reason, ceiling_info_daily=v["ceiling_info_hi"],
             ceiling_cost_daily=v["ceiling_cost_hi"], k_hi=v["k_hi"], flags=";".join(flags))
    # 5. what it would take
    if c1 is not None:
        req = B.required_information(ci.sigma_h, c1, n_per_day, cfg.target_log)
        r["required_info"] = req
        if req is not None and req > 0 and e["mde"] > 0:
            r["n_needed"] = n * (e["mde"] / req) ** 2
        r["q_star"] = B.q_star(info_hi, c1, cfg.kappa_v * ci.sigma_h**2, n_per_day, cfg.target_log)
    return r
