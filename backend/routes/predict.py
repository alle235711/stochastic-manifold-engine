"""
predict.py — Unified Predictive Mathematics Engine API
================================================================================
Wires the 4 predictive modules (Fokker-Planck, HJB, Heat-Kernel, Holomorphic)
on top of the read-only geometry engine and exposes them under /api/predict/*.

All responses follow the BACKEND_CONTRACT:
    { "status": "ok", "module": "...", "ticker": "AAPL", "result": { ... } }

Geometry consumption
--------------------
A single ``compute_convergence`` call runs the 5 geometry models in parallel and
returns their snapshots; we extract obstruction_index / dispersion_score /
max_beta1 / affine_discriminant / lambda_max / n_signal / eigenvalues from it.
NOTE: dispersion_score (formerly convergence_score) is the population stddev
of the 5 normalized model outputs — HIGH means the models disagree, LOW means
they broadly agree. It is not a "strength of signal" metric.
Degraded snapshots map to None so the ParameterField builder applies its safe
fallbacks (never NaN/None into the PDE solvers). Results are cached for 60s.

Behavioral channel
------------------
The endpoints that build a ParameterField (fokker-planck, hjb, unified) accept
``sentiment_index`` ψ ∈ [-1, 1] (default 0.0 = neutral: no deformation of the
geometric ParameterField). ψ is part of every cache key of those endpoints.
heat-kernel and holomorphic do not consume the ParameterField and therefore
do not declare the parameter.

Guards
------
* ``resolve_peers_safe`` for the peer basket (no hardcoded macro tickers).
* ``anchor_in_labels`` after every multi-asset fetch.
* Blocking yfinance / solver work is dispatched to threads (``asyncio.to_thread``).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from fastapi import APIRouter, HTTPException, Query

from models.parameter_field import build_parameter_field
from models.fokker_planck import solve_fokker_planck
from models.hjb_solver import solve_hjb
from models.heat_kernel import build_correlation_graph, propagate_heat
from models.holomorphic import detect_singularity
from models.convergence import compute_convergence

from utils.market_fetch import fetch_ohlcv, fetch_aligned_closes, log_returns
from utils.geometry_guard import anchor_in_labels, resolve_peers_safe

logger = logging.getLogger("quant.predict")

router = APIRouter(prefix="/predict", tags=["predict"])

_SENTIMENT_QUERY_DESC = (
    "Collective sentiment ψ ∈ [-1, 1] (-1 panic, 0 neutral, +1 exuberance); "
    "deforms κ, θ, λ_j, μ_J, σ_J of the ParameterField."
)


def _sentiment_query() -> Any:
    return Query(0.0, ge=-1.0, le=1.0, description=_SENTIMENT_QUERY_DESC)


def _psi_key(sentiment_index: float) -> float:
    """
    Quantize ψ to 1e-4. The same quantized value is used for the cache key AND
    for the solve, so a cached payload is always the exact solution for its key.
    """
    return round(float(sentiment_index), 4)


# ── 60s TTL cache (per spec) ─────────────────────────────────────────────────
_CACHE: Dict[Any, Tuple[float, Any]] = {}
_TTL = 60.0


def _cache_get(key: Any) -> Optional[Any]:
    hit = _CACHE.get(key)
    if hit and (time.time() - hit[0]) < _TTL:
        return hit[1]
    return None


def _cache_set(key: Any, value: Any) -> None:
    _CACHE[key] = (time.time(), value)


# ─────────────────────────────────────────────────────────────────────────────
# Geometry + market data helpers
# ─────────────────────────────────────────────────────────────────────────────
def _ok(snap: Optional[Dict[str, Any]]) -> bool:
    return bool(snap) and not snap.get("degraded") and not snap.get("error")


async def _get_geometry(ticker: str, days: int, horizon: str) -> Dict[str, Any]:
    """Run the 5 geometry models (via convergence) once and extract predictive inputs."""
    sym = ticker.strip().upper()
    key = ("geo", sym, int(days), horizon)
    cached = _cache_get(key)
    if cached is not None:
        return cached

    conv = await compute_convergence(ticker=sym, days=days, horizon=horizon)
    snaps = conv.get("model_snapshots", {}) or {}
    sheaf = snaps.get("sheaf") or {}
    clique = snaps.get("clique") or {}
    affine = snaps.get("affine") or {}
    quantum = snaps.get("quantum") or {}

    geo = {
        # dispersion_score = pstdev of the 5 geometry model outputs. HIGH = the
        # models disagree (NOT a confirmation/strength signal). See
        # models/convergence.py module docstring.
        "dispersion_score": conv.get("dispersion_score"),
        "dispersion_label": conv.get("dispersion_label"),
        "obstruction_index": (sheaf.get("metrics", {}) or {}).get("obstruction_index") if _ok(sheaf) else None,
        "max_beta1": clique.get("max_beta1") if _ok(clique) else None,
        "affine_discriminant": affine.get("discriminant") if _ok(affine) else None,
        "lambda_max": quantum.get("lambda_max") if _ok(quantum) else None,
        "n_signal": quantum.get("n_signal") if _ok(quantum) else None,
        "eigenvalues": (quantum.get("eigenvalues") or []) if _ok(quantum) else [],
        "models_available": conv.get("models_available"),
        "models_failed": conv.get("models_failed"),
        "any_degraded": not (_ok(sheaf) and _ok(clique) and _ok(quantum)),
        "geometry_summary": {
            "obstruction_index": (sheaf.get("metrics", {}) or {}).get("obstruction_index") if _ok(sheaf) else None,
            "max_beta1": clique.get("max_beta1") if _ok(clique) else None,
            "affine_discriminant": affine.get("discriminant") if _ok(affine) else None,
            "singularity_type": affine.get("singularity_type") if _ok(affine) else None,
            "lambda_max": quantum.get("lambda_max") if _ok(quantum) else None,
            "n_signal": quantum.get("n_signal") if _ok(quantum) else None,
            "dispersion_score": conv.get("dispersion_score"),
            "dispersion_label": conv.get("dispersion_label"),
        },
    }
    _cache_set(key, geo)
    return geo


def _fetch_price_volume(ticker: str, lookback_days: int = 260):
    """(close[], volume[], current_price). Raises ValueError on no data."""
    df, _used = fetch_ohlcv(ticker, lookback_days=lookback_days, buffer_days=30)
    close = df["Close"].to_numpy(dtype=np.float64)
    vol = df["Volume"].to_numpy(dtype=np.float64)
    return close, vol, float(close[-1])


async def _current_price_and_history(ticker: str, lookback_days: int = 260):
    try:
        return await asyncio.to_thread(_fetch_price_volume, ticker, lookback_days)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:  # pragma: no cover - upstream feed errors
        raise HTTPException(status_code=502, detail=f"Market data error: {exc}") from exc


def _build_field(price: float, geo: Dict[str, Any], sentiment_index: float = 0.0):
    return build_parameter_field(
        price,
        obstruction_index=geo.get("obstruction_index"),
        # ParameterField's own kwarg is still named convergence_score (out of
        # scope for this rename); it now receives the dispersion_score value.
        convergence_score=geo.get("dispersion_score"),
        max_beta1=geo.get("max_beta1"),
        affine_discriminant=geo.get("affine_discriminant"),
        lambda_max=geo.get("lambda_max"),
        n_signal=geo.get("n_signal"),
        sentiment_index=sentiment_index,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Heat-kernel obstruction vector (anchor=real, peers=idiosyncratic proxy)
# ─────────────────────────────────────────────────────────────────────────────
def _obstruction_vector(labels: List[str], anchor: str, anchor_obstruction: Optional[float],
                        rets: np.ndarray) -> np.ndarray:
    """
    Per-asset initial heat. Anchor uses the real sheaf obstruction_index (or 0.5).
    Peers use a fast idiosyncratic-stress proxy: std of the residual after
    regressing each asset on the equal-weight market factor, squashed via tanh.
    """
    n = len(labels)
    u = np.full(n, 0.5)
    if rets.ndim == 2 and rets.shape[1] == n and rets.shape[0] >= 5:
        factor = rets.mean(axis=1)
        var_f = float(np.var(factor)) + 1e-12
        resid_std = np.zeros(n)
        for i in range(n):
            beta = float(np.cov(rets[:, i], factor, ddof=1)[0, 1] / var_f)
            resid = rets[:, i] - beta * factor
            resid_std[i] = float(np.std(resid, ddof=1))
        med = float(np.median(resid_std)) + 1e-12
        u = np.clip(np.tanh(resid_std / (2.0 * med)), 0.0, 1.0)
    a_idx = labels.index(anchor) if anchor in labels else 0
    if anchor_obstruction is not None and np.isfinite(anchor_obstruction):
        u[a_idx] = float(np.clip(anchor_obstruction, 0.0, 1.0))
    return u


async def _compute_heat(ticker: str, days: int, horizon: str, geo: Dict[str, Any]) -> Dict[str, Any]:
    sym = ticker.strip().upper()
    peers, _err = resolve_peers_safe(sym, n_peers=10)
    lookback = max(60, min(int(days), 252))
    try:
        closes, labels, _used = await asyncio.to_thread(
            fetch_aligned_closes, peers, lookback, 60, 60
        )
    except ValueError as exc:
        return {
            "diffusion_times": [0.5, 1.0, 2.0, 5.0],
            "heat_evolution": {},
            "lead_lag_ranking": [],
            "cross_asset_risk_score": 0.5,
            "anchor": sym,
            "degraded": True,
            "warnings": [f"Heat-kernel peer fetch failed: {exc}"],
        }
    if not anchor_in_labels(sym, labels):
        return {
            "diffusion_times": [0.5, 1.0, 2.0, 5.0],
            "heat_evolution": {},
            "lead_lag_ranking": [],
            "cross_asset_risk_score": 0.5,
            "anchor": sym,
            "degraded": True,
            "warnings": ["Primary anchor missing from aligned peer data."],
        }

    rets_df = log_returns(closes[labels])
    rets = rets_df.to_numpy(dtype=np.float64)
    W = build_correlation_graph(rets, threshold=0.4)
    u0 = _obstruction_vector(labels, sym, geo.get("obstruction_index"), rets)
    res = await asyncio.to_thread(propagate_heat, W, labels, sym, u0)
    return res


# ─────────────────────────────────────────────────────────────────────────────
# Synthesis (unified composite signal)
# ─────────────────────────────────────────────────────────────────────────────
_ACTION_VALUE = {"STRONG_LONG": 1.0, "LONG": 1.0, "FLAT": 0.0, "SHORT": -1.0, "STRONG_SHORT": -1.0}


_METHODOLOGY_NOTE = (
    "fp_term and hjb_term are averaged into drift_consensus_term before "
    "weighting, since both derive from the same underlying parameter "
    "estimate (see docs)."
)


def _synthesize(fp: Dict[str, Any], hjb: Dict[str, Any],
                heat: Dict[str, Any], holo: Dict[str, Any]) -> Dict[str, Any]:
    fp_term = 2.0 * float(fp.get("prob_up_t5", 0.5)) - 1.0
    hjb_term = _ACTION_VALUE.get(hjb.get("optimal_action", "FLAT"), 0.0)
    risk = float(heat.get("cross_asset_risk_score", 0.5))
    heat_term = 1.0 - 2.0 * float(np.clip(risk, 0.0, 1.0))               # inverted
    sing = float(holo.get("singularity_probability", 0.0))
    holo_term = 1.0 - 2.0 * float(np.clip(sing, 0.0, 1.0))              # inverted

    # fp_term and hjb_term both derive from the same ParameterField (kappa,
    # theta, sigma_const, lambda_j) built from geometry signals - they are two
    # mathematical transforms of the same drift/vol estimate (PDE forward
    # solve vs HJB backward solve), not independent signals. Averaging instead
    # of summing them separately avoids amplifying a single estimation error
    # twice in the composite score.
    drift_consensus_term = (fp_term + hjb_term) / 2.0

    # holo_term is the only term computed directly from raw price/volume
    # (contour integral), independent of the geometry -> ParameterField chain
    # that drives drift_consensus_term - hence the higher relative weight
    # among the 3 terms actually combined here.
    w = {"drift_consensus": 0.50, "heat_kernel": 0.20, "holomorphic": 0.30}
    composite = (w["drift_consensus"] * drift_consensus_term
                 + w["heat_kernel"] * heat_term + w["holomorphic"] * holo_term)
    composite = float(np.clip(composite, -1.0, 1.0))

    if composite > 0.6:
        signal = "STRONG_LONG"
    elif composite > 0.2:
        signal = "LONG"
    elif composite >= -0.2:
        signal = "FLAT"
    elif composite >= -0.6:
        signal = "SHORT"
    else:
        signal = "STRONG_SHORT"

    # Per-module contribution breakdown (sums to composite, pre-clip).
    # fp_term and hjb_term each receive half of the drift_consensus weight,
    # since drift_consensus_term = (fp_term + hjb_term) / 2.
    contributions = {
        "fokker_planck": round(0.5 * w["drift_consensus"] * fp_term, 4),
        "hjb": round(0.5 * w["drift_consensus"] * hjb_term, 4),
        "heat_kernel": round(w["heat_kernel"] * heat_term, 4),
        "holomorphic": round(w["holomorphic"] * holo_term, 4),
    }

    return {
        "composite_score": round(composite, 4),
        "signal": signal,
        "weights": w,
        "contributions": contributions,
        "terms": {
            "fp_term": round(fp_term, 4),
            "hjb_term": round(hjb_term, 4),
            "drift_consensus_term": round(drift_consensus_term, 4),
            "heat_term": round(heat_term, 4),
            "holo_term": round(holo_term, 4),
            # legacy fields kept for backward compat (existing UI tiles)
            "fp_prob_up_t5": round(float(fp.get("prob_up_t5", 0.5)), 4),
            "hjb_action": hjb.get("optimal_action", "FLAT"),
            "cross_asset_risk": round(risk, 4),
            "singularity_probability": round(sing, 4),
        },
        "methodology_note": _METHODOLOGY_NOTE,
    }


def _record_predictive_metric(ticker: str, composite: float) -> None:
    """Best-effort feed of the composite into the alert-engine metric store."""
    try:
        from models.convergence import record_metric_reading
        record_metric_reading(ticker.upper(), "predictive_composite", (composite + 1.0) / 2.0)
    except Exception as exc:  # pragma: no cover
        logger.debug("[predict] metric record skipped: %s", exc)


# ─────────────────────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────────────────────
@router.get("/fokker-planck")
async def predict_fokker_planck(
    ticker: str = Query("AAPL", min_length=1),
    horizon: str = Query("medium"),
    days: int = Query(90, ge=30, le=365),
    sentiment_index: float = _sentiment_query(),
):
    """Forward price probability density via the geometry-conditioned FP solver."""
    sym = ticker.strip().upper()
    key = ("fp", sym, horizon, int(days), _psi_key(sentiment_index))
    cached = _cache_get(key)
    if cached is not None:
        return cached

    _close, _vol, price = await _current_price_and_history(sym, lookback_days=90)
    geo = await _get_geometry(sym, days, horizon)
    field = _build_field(price, geo, _psi_key(sentiment_index))
    result = await asyncio.to_thread(solve_fokker_planck, field, horizon=horizon)
    result["geometry_summary"] = geo["geometry_summary"]
    payload = {"status": "ok", "module": "fokker_planck", "ticker": sym, "result": result}
    _cache_set(key, payload)
    return payload


@router.get("/hjb")
async def predict_hjb(
    ticker: str = Query("AAPL", min_length=1),
    horizon: str = Query("medium"),
    gamma: float = Query(2.0, ge=0.1, le=50.0),
    days: int = Query(90, ge=30, le=365),
    sentiment_index: float = _sentiment_query(),
):
    """Optimal holding policy (LONG/FLAT/SHORT) via the HJB value function."""
    sym = ticker.strip().upper()
    key = ("hjb", sym, horizon, round(float(gamma), 3), int(days), _psi_key(sentiment_index))
    cached = _cache_get(key)
    if cached is not None:
        return cached

    _close, _vol, price = await _current_price_and_history(sym, lookback_days=90)
    geo = await _get_geometry(sym, days, horizon)
    field = _build_field(price, geo, _psi_key(sentiment_index))
    result = await asyncio.to_thread(solve_hjb, field, gamma=gamma, horizon=horizon)
    result["geometry_summary"] = geo["geometry_summary"]
    payload = {"status": "ok", "module": "hjb", "ticker": sym, "result": result}
    _cache_set(key, payload)
    return payload


@router.get("/heat-kernel")
async def predict_heat_kernel(
    ticker: str = Query("AAPL", min_length=1),
    horizon: str = Query("medium"),
    days: int = Query(90, ge=30, le=365),
):
    """Propagate geometric stress across the peer-basket correlation graph."""
    sym = ticker.strip().upper()
    key = ("heat", sym, horizon, int(days))
    cached = _cache_get(key)
    if cached is not None:
        return cached

    geo = await _get_geometry(sym, days, horizon)
    result = await _compute_heat(sym, days, horizon, geo)
    payload = {"status": "ok", "module": "heat_kernel", "ticker": sym, "result": result}
    _cache_set(key, payload)
    return payload


@router.get("/holomorphic")
async def predict_holomorphic(
    ticker: str = Query("AAPL", min_length=1),
    horizon: str = Query("medium"),
    days: int = Query(90, ge=30, le=365),
    window: int = Query(21, ge=5, le=63),
):
    """Detect structural singularities in the complex price+i·volume function."""
    sym = ticker.strip().upper()
    key = ("holo", sym, horizon, int(days), int(window))
    cached = _cache_get(key)
    if cached is not None:
        return cached

    close, vol, _price = await _current_price_and_history(sym, lookback_days=260)
    geo = await _get_geometry(sym, days, horizon)
    result = await asyncio.to_thread(
        detect_singularity, close, vol, eigenvalues=geo.get("eigenvalues"), window=window
    )
    result["geometry_summary"] = geo["geometry_summary"]
    payload = {"status": "ok", "module": "holomorphic", "ticker": sym, "result": result}
    _cache_set(key, payload)
    return payload


@router.get("/unified")
async def predict_unified(
    ticker: str = Query("AAPL", min_length=1),
    horizon: str = Query("medium"),
    gamma: float = Query(2.0, ge=0.1, le=50.0),
    days: int = Query(90, ge=30, le=365),
    sentiment_index: float = _sentiment_query(),
):
    """
    Run all 4 modules and synthesize a single composite trading signal.

    The composite is NOT an average of 4 independent confirmations: fp_term
    (Fokker-Planck) and hjb_term (HJB) both derive from the same ParameterField
    and are averaged into drift_consensus_term (50% weight) before being
    combined with heat_term (20%) and holo_term (30%, the only term computed
    independently of the geometry -> ParameterField chain). See _synthesize().
    """
    sym = ticker.strip().upper()
    key = ("unified", sym, horizon, round(float(gamma), 3), int(days), _psi_key(sentiment_index))
    cached = _cache_get(key)
    if cached is not None:
        return cached

    payload = await _compute_unified(sym, horizon, gamma, days,
                                     sentiment_index=_psi_key(sentiment_index))
    _cache_set(key, payload)
    return payload


async def _compute_unified(sym: str, horizon: str, gamma: float, days: int,
                           *, sentiment_index: float = 0.0) -> Dict[str, Any]:
    """Always-recompute core of the unified signal (used by the endpoint + pre-warmer)."""
    sym = sym.strip().upper()
    geo = await _get_geometry(sym, days, horizon)
    close, vol, price = await _current_price_and_history(sym, lookback_days=260)
    field = _build_field(price, geo, sentiment_index)

    # solver work in threads; heat fetches peers concurrently
    fp_task = asyncio.to_thread(solve_fokker_planck, field, horizon=horizon, downsample=2)
    hjb_task = asyncio.to_thread(solve_hjb, field, gamma=gamma, horizon=horizon, downsample=2)
    holo_task = asyncio.to_thread(detect_singularity, close, vol,
                                  eigenvalues=geo.get("eigenvalues"))
    heat_task = _compute_heat(sym, days, horizon, geo)
    fp, hjb, holo, heat = await asyncio.gather(fp_task, hjb_task, holo_task, heat_task)

    synthesis = _synthesize(fp, hjb, heat, holo)
    _record_predictive_metric(sym, synthesis["composite_score"])

    result = {
        **synthesis,
        "current_price": round(price, 6),
        "horizon": horizon,
        # dispersion_score = pstdev of the 5 geometry models. HIGH = disagreement
        # between models, NOT confirmation/strength. See models/convergence.py.
        "dispersion_score": geo.get("dispersion_score"),
        "dispersion_label": geo.get("dispersion_label"),
        # DEPRECATED: use dispersion_score/dispersion_label, stessi valori.
        # NOTE: convergence_label here carries the new LOW/MEDIUM/HIGH_DISPERSION
        # format, not the legacy 3-letter enum from /api/convergence's own
        # deprecated alias - rimuovere in futuro major version.
        "convergence_score": geo.get("dispersion_score"),
        "convergence_label": geo.get("dispersion_label"),
        "geometry_summary": geo["geometry_summary"],
        "parameter_field": field.to_dict(),
        "degraded": bool(field.degraded) or bool(geo.get("any_degraded")),
        "modules": {
            "fokker_planck": fp,
            "hjb": hjb,
            "heat_kernel": heat,
            "holomorphic": holo,
        },
    }
    return {"status": "ok", "module": "unified_predict", "ticker": sym, "result": result}


# ─────────────────────────────────────────────────────────────────────────────
# Background cache pre-warmer
# ─────────────────────────────────────────────────────────────────────────────
PREWARM_TICKERS = ["AAPL"]
PREWARM_HORIZON = "medium"
PREWARM_GAMMA = 2.0
PREWARM_DAYS = 90
PREWARM_INTERVAL = 55  # seconds (< 60s cache TTL so the entry never goes cold)

_prewarm_task: Optional["asyncio.Task"] = None


async def prewarm_unified(ticker: str = "AAPL", horizon: str = PREWARM_HORIZON,
                          gamma: float = PREWARM_GAMMA, days: int = PREWARM_DAYS) -> None:
    """Force-recompute the unified signal and overwrite its cache (no cold window)."""
    sym = ticker.strip().upper()
    try:
        # evict geometry so the warm cache is genuinely fresh
        _CACHE.pop(("geo", sym, int(days), horizon), None)
        payload = await _compute_unified(sym, horizon, gamma, days)
        _cache_set(("unified", sym, horizon, round(float(gamma), 3), int(days), _psi_key(0.0)), payload)
        logger.info("[predict] pre-warmed unified cache for %s", sym)
    except Exception as exc:  # pragma: no cover - best effort
        logger.warning("[predict] pre-warm failed for %s: %s", sym, exc)


async def _prewarm_loop() -> None:
    await asyncio.sleep(5)  # let startup finish before the first heavy compute
    while True:
        for tkr in PREWARM_TICKERS:
            await prewarm_unified(tkr)
        await asyncio.sleep(PREWARM_INTERVAL)


def start_prewarmer() -> None:
    """Kick off the background pre-warm loop on the running event loop."""
    global _prewarm_task
    if _prewarm_task is not None and not _prewarm_task.done():
        return
    try:
        _prewarm_task = asyncio.create_task(_prewarm_loop())
        logger.info("[predict] cache pre-warmer started (every %ds, tickers=%s)",
                    PREWARM_INTERVAL, PREWARM_TICKERS)
    except RuntimeError as exc:  # no running loop
        logger.warning("[predict] could not start pre-warmer: %s", exc)


def stop_prewarmer() -> None:
    global _prewarm_task
    if _prewarm_task is not None:
        _prewarm_task.cancel()
        _prewarm_task = None
        logger.info("[predict] cache pre-warmer stopped")
