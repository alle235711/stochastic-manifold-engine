"""
agent/sniper/features.py — intraday adapters of the non-stationary models and
the anonymous payload (design §5; the math in models/ is unchanged).
================================================================================
Returns (S3): within-session log returns log(C_t / C_{t-1}); the first bar of
every session uses log(C / O) of the bar itself, so the overnight gap never
enters and the grid stays regular (dt = 1 bar). The window is the last
W = lookback_sessions x bars_per_session bars ending at the decision bar t.

Wavelet (target only): run_wavelet_analysis(r, dt=1, bands=[(2, 8), (8,
bars_per_session)], n_ridges=3). The CWT is two-sided, so at the right edge
every local statistic lies inside the cone of influence: the payload carries
the latest COI-valid value and its AGE in bars (design S4, approval 8):
  * shock index: latest defined intensity (age 3 bars at dj = 1/8),
    ranked among the window's intensities recomputed on the same scales
    (the edge has fewer valid scales than the interior);
  * band 2-8 z: latest valid robust z (age 11);
  * ridge: the first of the 3 ridges whose median period, over the last
    session of times at which every scale <= 1 session is COI-valid, is
    <= 1 session; age = bars between t and the newest of those times.
Window statistics (AR(1) alpha, the 2-8 share of the band variance averaged
over the common valid times) have no age.

Quantum dynamics (target + peers, design S5): aligned T x N matrices of the
window (peers without bar t dropped first, then align_closes at 90%
coverage), calib_days = calib_frac * T, cs_window and T_gap = 1 session,
the state restarts from the ground state at every bar (a pure function of
the window: replay = live).

Payload: flat, fixed key order, floats rounded to 4 decimals, None when
undefined; a degraded model sets *_status = "degraded" and all of its keys
to None (never invented). No ticker, name, date or absolute price: only
z-scores, ratios, percentiles, fractions, counts and ages. No signed price
feature (approval 6): S sees exactly the information S0 uses plus its own
state and the unsigned cost in bar sigmas.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from agent.nyse import NY
from agent.sniper.clock import fmt, session_of_ts, utc
from models.quantum_dynamics import run_quantum_dynamics
from models.wavelet_transform import run_wavelet_analysis
from utils.align import align_closes

WV_KEYS = ("wv_status", "wv_ar1", "wv_ridge_period_rel",
           "wv_ridge_power_rel", "wv_ridge_sig95_frac", "wv_ridge_age",
           "wv_shock_pctile", "wv_shock_frac", "wv_shock_age", "wv_b28_z",
           "wv_b28_age", "wv_short_share")
QD_KEYS = ("qd_status", "qd_n_assets", "qd_gap_rel", "qd_gap_min_rel",
           "qd_gap_pctile", "qd_fidelity", "qd_fidelity_d1h", "qd_pop_rel",
           "qd_pop_d1h", "qd_pr_rel")
MARKET_KEYS = WV_KEYS + QD_KEYS
STATE_KEYS = ("st_position", "st_bars_to_close", "st_entry_allowed",
              "px_cost_sigma")
PAYLOAD_KEYS = MARKET_KEYS + STATE_KEYS
INT_KEYS = {"wv_ridge_age", "wv_shock_age", "wv_b28_age", "qd_n_assets",
            "st_bars_to_close"}
STATUS_KEYS = {"wv_status", "qd_status"}
SHORT_BAND = (2, 8)            # the shock index needs the "2-8" band


class StaleBar(Exception):
    """The target's bar t is not available (yet)."""


def r4(x: Any) -> Optional[float]:
    """Round to 4 decimals; non-finite -> None; -0.0 -> 0.0."""
    if x is None:
        return None
    f = float(x)
    if not math.isfinite(f):
        return None
    v = round(f, 4)
    return 0.0 if v == 0 else v


def midrank_pctile(values: Sequence[float], x: float) -> Optional[float]:
    """(#{v < x} + 0.5 #{v == x}) / n over the finite values."""
    a = np.asarray([v for v in values if v is not None], dtype=float)
    a = a[np.isfinite(a)]
    if a.size == 0 or x is None or not math.isfinite(x):
        return None
    return float((np.sum(a < x) + 0.5 * np.sum(a == x)) / a.size)


def session_log_returns(df: pd.DataFrame) -> pd.Series:
    """Within-session log returns; first bar of a session = log(C / O)."""
    c = df["Close"].to_numpy(dtype=float)
    o = df["Open"].to_numpy(dtype=float)
    days = np.array([d.date() for d in df.index.tz_convert(NY)])
    out = np.log(c / o)
    if c.size > 1:
        same = days[1:] == days[:-1]
        inner = np.log(c[1:] / c[:-1])
        out[1:] = np.where(same, inner, out[1:])
    return pd.Series(out, index=df.index)


def _last_defined(xs: Sequence[Any]) -> Optional[int]:
    for i in range(len(xs) - 1, -1, -1):
        if xs[i] is not None:
            return i
    return None


# ── wavelet ──────────────────────────────────────────────────────────────
def wavelet_block(r: np.ndarray, bps: int, wcfg
                  ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    out: Dict[str, Any] = {k: None for k in WV_KEYS}
    res = run_wavelet_analysis(
        np.asarray(r, dtype=float), 1.0,
        {"dj": wcfg.dj, "n_ridges": wcfg.n_ridges, "kappa": wcfg.kappa,
         "bands": [SHORT_BAND, (SHORT_BAND[1], bps)]})
    out["wv_status"] = res["status"]
    diag: Dict[str, Any] = {"wv_reason": res.get("reason")}
    if res["status"] != "ok":
        out["wv_status"] = "degraded"
        return out, diag
    n = len(r)
    last = n - 1
    out["wv_ar1"] = res["diagnostics"]["alpha"]
    si = res["shock_index"]
    inten = si["intensity"]
    i = _last_defined(inten)
    if i is not None:
        out["wv_shock_pctile"] = _shock_pctile(res, i)
        out["wv_shock_frac"] = si["significant_fraction"][i]
        out["wv_shock_age"] = last - i
    z = si["band_2_8_zscore"]
    i = _last_defined(z)
    if i is not None:
        out["wv_b28_z"] = z[i]
        out["wv_b28_age"] = last - i
    bv = res["band_variance"]
    s28 = bv.get(f"{SHORT_BAND[0]}-{SHORT_BAND[1]}", {}).get("series")
    s8b = bv.get(f"{SHORT_BAND[1]}-{bps}", {}).get("series")
    if s28 and s8b:
        common = [k for k in range(n) if s28[k] is not None and
                  s8b[k] is not None]
        if common:
            a = float(np.mean([s28[k] for k in common]))
            b = float(np.mean([s8b[k] for k in common]))
            out["wv_short_share"] = a / (a + b) if a + b > 0 else None
    ridge_diag = _ridge(res, bps, last, out)
    diag.update({"wv_N": n, "wv_J": res["diagnostics"]["J"],
                 "wv_warnings": res.get("warnings"), **ridge_diag})
    return out, diag


def _shock_pctile(res: Dict[str, Any], i: int) -> Optional[float]:
    """Mid-rank of the shock intensity at time i among the intensities of
    the window computed on the SAME scales (those COI-valid at i).

    The model's intensity sums max(0, P/thr95 - 1) over the scales valid at
    each time: near the edge only the smallest scales are valid, so ranking
    the edge value against interior sums of many more scales would be
    biased low. Restricting every time to the scale set of time i keeps the
    comparison like for like (same power and thresholds as the model)."""
    vr = res["valid_range"]
    scales = [j for j, r in enumerate(vr) if r is not None and
              r[0] <= i <= r[1]]
    if not scales:
        return None
    lo = max(vr[j][0] for j in scales)
    hi = min(vr[j][1] for j in scales)
    thr = np.asarray([res["threshold95"][j] for j in scales], dtype=float)
    p = np.asarray([[np.nan if v is None else v for v in
                     res["power"][j][lo:hi + 1]] for j in scales],
                   dtype=float)
    inten = np.nansum(np.maximum(0.0, p / thr[:, None] - 1.0), axis=0)
    return midrank_pctile(inten.tolist(), float(inten[i - lo]))


def _ridge(res: Dict[str, Any], bps: int, last: int,
           out: Dict[str, Any]) -> Dict[str, Any]:
    periods = np.asarray(res["periods"], dtype=float)
    vr = res["valid_range"]
    sub = [j for j, p in enumerate(periods) if p <= bps]
    ranges = [vr[j] for j in sub]
    if not sub or any(x is None for x in ranges):
        return {"wv_ridge": "no_valid_window"}
    n_lo = max(x[0] for x in ranges)
    n_hi = min(x[1] for x in ranges)
    if n_hi < n_lo:
        return {"wv_ridge": "no_valid_window"}
    times = range(max(n_lo, n_hi - bps + 1), n_hi + 1)
    power, thr = res["power"], res["threshold95"]
    for k, rg in enumerate(res["ridges"]):
        pts = [(t, rg["scale_index"][t]) for t in times
               if rg["scale_index"][t] is not None]
        if not pts:
            continue
        med = float(np.median([periods[j] for _t, j in pts]))
        if med > bps:
            continue
        ratios = [power[j][t] / thr[j] for t, j in pts
                  if power[j][t] is not None and thr[j]]
        sig = [bool(rg["sig95"][t]) for t, _j in pts
               if rg["sig95"][t] is not None]
        out["wv_ridge_period_rel"] = med / bps
        out["wv_ridge_power_rel"] = float(np.median(ratios)) if ratios \
            else None
        out["wv_ridge_sig95_frac"] = float(np.mean(sig)) if sig else None
        out["wv_ridge_age"] = last - n_hi
        return {"wv_ridge": k, "wv_ridge_points": len(pts)}
    return {"wv_ridge": "none_within_one_session"}


# ── quantum dynamics ─────────────────────────────────────────────────────
def qd_block(frames: Dict[str, pd.DataFrame], target: str,
             window: pd.DatetimeIndex, cfg
             ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """frames: closed bars (bar_end <= t) per ticker, target included."""
    out: Dict[str, Any] = {k: None for k in QD_KEYS}
    out["qd_status"] = "degraded"
    inst, q = cfg.instrument, cfg.qd
    bps, minutes = inst.bars_per_session, inst.minutes
    last = window[-1]
    cols: Dict[str, Dict[str, pd.Series]] = {}
    for t, f in frames.items():
        if f.empty or last not in f.index:
            continue                   # peers without bar t are dropped
        ret = session_log_returns(f)
        cols[t] = {"Close": f["Close"].reindex(window),
                   "High": f["High"].reindex(window),
                   "Low": f["Low"].reindex(window),
                   "ret": ret.reindex(window)}
    close = pd.DataFrame({t: c["Close"] for t, c in cols.items()})
    aligned = align_closes(close, min_coverage=q.min_coverage)
    diag: Dict[str, Any] = {"qd_candidates": len(frames),
                            "qd_with_bar_t": len(cols)}
    if aligned.empty or target not in aligned.columns or \
            aligned.index[-1] != last:
        diag["qd_reason"] = "alignment lost the target or bar t"
        return out, diag
    rows, names = aligned.index, list(aligned.columns)

    def mat(field: str) -> np.ndarray:
        return pd.DataFrame({t: cols[t][field] for t in names}).loc[
            rows, names].to_numpy(dtype=float)
    T = len(rows)
    params = {"calib_days": int(round(q.calib_frac * T)),
              "cs_window": q.cs_window_sessions * bps,
              "T_gap": q.t_gap_sessions * bps,
              "horizons": [m // minutes for m in q.horizons_minutes],
              "n_track": q.n_track, "Lambda_V": q.lambda_v}
    res = run_quantum_dynamics(mat("ret"), mat("High"), mat("Low"),
                               mat("Close"), labels=names, params=params)
    diag.update({"qd_T": T, "qd_params": params})
    if res.get("status") != "ok":
        diag["qd_reason"] = res.get("reason")
        return out, diag
    ad = res["adiabatic"]
    ig = np.asarray(ad["instantaneous_gap"], dtype=float)
    fid = np.asarray(ad["ground_fidelity"], dtype=float)
    pop = np.asarray(res["populations"], dtype=float)
    pr = np.asarray(res["participation_ratio"], dtype=float)
    meta = res["meta"]
    nv = int(meta["N_v"])
    v = next((i for i, mem in enumerate(meta["vertex_members"])
              if target in mem), None)
    lag = max(1, 60 // minutes)
    med = float(np.median(ig))
    out.update({
        "qd_status": "ok", "qd_n_assets": int(meta["N"]),
        "qd_gap_rel": ig[-1] / med if med > 0 else None,
        "qd_gap_min_rel": float(ig.min()) / med if med > 0 else None,
        "qd_gap_pctile": midrank_pctile(ig.tolist(), float(ig[-1])),
        "qd_fidelity": fid[-1],
        "qd_fidelity_d1h": fid[-1] - fid[-1 - lag] if fid.size > lag
        else None,
        "qd_pop_rel": pop[-1, v] * nv if v is not None else None,
        "qd_pop_d1h": (pop[-1, v] - pop[-1 - lag, v]) * nv
        if v is not None and pop.shape[0] > lag else None,
        "qd_pr_rel": pr[-1] / nv,
    })
    diag.update({"qd_N_v": nv, "qd_T_dyn": int(meta["T_dyn"]),
                 "qd_warnings": res.get("warnings")})
    return out, diag


# ── the payload ──────────────────────────────────────────────────────────
@dataclass
class MarketPayload:
    bar_end: str
    session: str
    features: Dict[str, Any]           # MARKET_KEYS, in order
    diagnostics: Dict[str, Any]
    payload_hash: str
    compute_ms: float


def canonical_hash(features: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(
        list(features.items()), separators=(",", ":")).encode()
    ).hexdigest()


def _finish(raw: Dict[str, Any], keys: Sequence[str]) -> Dict[str, Any]:
    out = {}
    for k in keys:
        v = raw.get(k)
        if k in STATUS_KEYS or isinstance(v, (str, bool)) or v is None:
            out[k] = v
        elif k in INT_KEYS:
            out[k] = int(v)
        else:
            out[k] = r4(v)
    return out


def compute_market_payload(provider, cfg, target: str,
                           peers: Sequence[str], bar_end, now
                           ) -> MarketPayload:
    """Market features of decision bar t (bar_end) using bars <= t only."""
    t = utc(bar_end)
    inst = cfg.instrument
    W = inst.window_bars
    since = fmt(t - pd.Timedelta(days=3 * inst.lookback_sessions + 10))
    t0 = time.perf_counter()

    def upto(ticker: str) -> pd.DataFrame:
        f = provider.bars(ticker, inst.interval, now, since)
        f = f.loc[f["bar_end"] <= t]
        assert f.empty or f["bar_end"].max() <= t, "look-ahead bar"
        return f
    tgt = upto(target)
    if tgt.empty or tgt["bar_end"].iloc[-1] != t:
        raise StaleBar(f"{target} bar ending {fmt(t)} not available")
    win = tgt.iloc[-W:]
    assert win["bar_end"].iloc[-1] == t
    r = session_log_returns(tgt).iloc[-W:].to_numpy()
    wv, wdiag = wavelet_block(r, inst.bars_per_session, cfg.wavelet)
    frames = {target: tgt}
    for p in peers:
        frames[p] = upto(p)
    qd, qdiag = qd_block(frames, target, win.index, cfg)
    ms = (time.perf_counter() - t0) * 1000.0
    feats = _finish({**wv, **qd}, MARKET_KEYS)
    sigma = float(np.std(r, ddof=1)) if r.size > 1 else None
    diag = {"n_bars": int(len(win)), "sigma_bar": sigma,
            "abs_ret_median": float(np.median(np.abs(r))) if r.size
            else None, **wdiag, **qdiag}
    return MarketPayload(fmt(t), str(session_of_ts(win.index[-1])), feats,
                         diag, canonical_hash(feats), ms)


def cost_sigma(commission_usd: Optional[float], notional: float,
               spread: float, sigma_bar: Optional[float]) -> Optional[float]:
    """Round-trip cost / sigma of a bar return (unsigned)."""
    if commission_usd is None or not notional > 0 or not sigma_bar:
        return None
    rt = 2.0 * (commission_usd / notional + 0.5 * spread)
    return rt / sigma_bar


def decision_payload(market: Dict[str, Any], position: str,
                     bars_to_close: int, entry_allowed: bool,
                     px_cost_sigma: Optional[float]) -> Dict[str, Any]:
    """Market features + the book state, in PAYLOAD_KEYS order."""
    raw = dict(market)
    raw.update({"st_position": position, "st_bars_to_close": bars_to_close,
                "st_entry_allowed": bool(entry_allowed),
                "px_cost_sigma": px_cost_sigma})
    return _finish(raw, PAYLOAD_KEYS)
