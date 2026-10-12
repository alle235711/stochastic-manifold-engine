"""
services.regime_detection_service — regime state of a ticker from the
existing engines.
================================================================================
Composition only, no new estimator:

  • Hidden-Markov regime (services.markov_engine): Gaussian HMM on
    [log-return, 21-day realised vol], states ordered by volatility; the
    posterior at the last bar is a Bayesian regime classification.
  • Topology of the correlation network (services.screener M0 → M1):
    correlation-distance matrix d = √(2(1 − ρ)) and Vietoris–Rips persistence
    entropy of H₀/H₁. Live data only (the synthetic fallback basket is
    refused, so no synthetic topology is ever reported as real).

Not implemented (declared in the payload): Wasserstein drift between
successive persistence diagrams and a Naive-Bayes regime classifier.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np

from services.markov_engine import _label_states, detect_current_regime
from services.screener.basket import DEFAULT_BASKET
from services.screener.m0_validation import run_m0_validation
from services.screener.m1_persistence import run_m1_persistence
from utils.market_fetch import fetch_ohlcv

logger = logging.getLogger("quant.regime")

VOL_WINDOW = 21
NOT_IMPLEMENTED = ["wasserstein_drift", "naive_bayes_classifier"]
CAVEATS = [
    "La timeline è il percorso di Viterbi sull'intera finestra: per le date "
    "passate è una stima in-sample (usa anche osservazioni successive); solo "
    "lo stato dell'ultima barra è causale.",
    "Gli stati HMM sono ordinati per volatilità realizzata (0 = bassa); la "
    "posterior misura l'appartenenza a un regime di volatilità, non una "
    "previsione di direzione.",
    "L'entropia di persistenza descrive la complessità della rete di "
    "correlazione del basket; la sua lettura come rischio di regime è un'ipotesi.",
]


def _degraded(reason: str) -> Dict[str, Any]:
    return {"status": "degraded", "reason": reason, "warnings": [reason],
            "hmm": None, "topology": None,
            "not_implemented": list(NOT_IMPLEMENTED), "caveats": list(CAVEATS)}


def _hmm_block(close, n_states: int, timeline_days: int) -> Dict[str, Any]:
    report = detect_current_regime(close, n_states=n_states, vol_window=VOL_WINDOW)
    fitted = report.fitted
    k = int(report.n_states)
    labels = _label_states(k)                     # same labels as the engine

    path: List[int] = list(report.state_path)
    dates = [d.strftime("%Y-%m-%d") for d in close.index[VOL_WINDOW:]]
    if len(dates) != len(path):                       # defensive: fall back to indices
        dates = [str(i) for i in range(len(path))]
    tail = slice(max(0, len(path) - int(timeline_days)), len(path))
    timeline = [{"date": d, "state": int(s), "label": labels[int(s)]}
                for d, s in zip(dates[tail], path[tail])]

    means = np.asarray(fitted.means, dtype=np.float64)
    posteriors = [float(p) for p in report.posteriors]
    states = []
    for i in range(k):
        states.append({
            "index": i,
            "label": labels[i],
            "posterior": posteriors[i] if i < len(posteriors) else None,
            "mean_log_return_daily": float(means[i, 0]) if means.ndim == 2 else None,
            "mean_realized_vol_ann": float(means[i, 1]) if means.ndim == 2 else None,
        })
    high = int(report.high_vol_state_index)
    return {
        "n_states": k,
        "states": states,
        "active_state": int(report.active_state),
        "active_label": labels[int(report.active_state)],
        "p_high_vol": posteriors[high] if high < len(posteriors) else None,
        "transition_matrix": [[float(x) for x in row] for row in report.transition_matrix],
        "converged": bool(fitted.converged),
        "fallback": bool(fitted.fallback),
        "n_obs": len(path),
        "timeline": timeline,
    }


def _topology_block(basket: List[str], lookback_days: int,
                    as_of_date: Optional[str]) -> Dict[str, Any]:
    try:
        m0 = run_m0_validation(basket=basket, lookback_days=lookback_days,
                               allow_fallback=False, run_stability=False,
                               as_of_date=as_of_date)
    except Exception as exc:                                # live fetch failed
        return {"status": "unavailable", "reason": f"basket fetch failed: {exc}"}
    if m0.get("status") != "ok":
        return {"status": "unavailable",
                "reason": f"M0 validation: {m0.get('reason') or m0.get('status')}",
                "data_source": m0.get("data_source")}
    m1 = run_m1_persistence(m0=m0)
    if m1.get("status") != "ok":
        return {"status": "unavailable", "reason": f"M1: {m1.get('status')}",
                "data_source": m0.get("data_source")}
    handoff = m0["handoff"]
    D = np.asarray(handoff["distance_matrix"], dtype=np.float64)
    corr = np.clip(1.0 - 0.5 * D * D, -1.0, 1.0)            # d = √(2(1 − ρ))
    agg = m1.get("aggregates") or {}
    return {
        "status": "ok",
        "data_source": m0.get("data_source"),
        "labels": list(handoff["labels"]),
        "corr": [[round(float(v), 4) for v in row] for row in corr],
        "h0_entropy": agg.get("h0_entropy"),
        "h1_entropy": agg.get("h1_entropy"),
        "total_entropy": agg.get("total_entropy"),
        "total_amplitude": agg.get("total_amplitude"),
        "start_date": handoff.get("start_date"),
        "end_date": handoff.get("end_date"),
        "dropped": m0.get("dropped") or [],
    }


def detect_regime(
    ticker: str,
    *,
    n_states: int = 3,
    lookback_days: int = 504,
    basket_lookback_days: int = 252,
    timeline_days: int = 60,
    as_of_date: Optional[str] = None,
) -> Dict[str, Any]:
    """HMM regime of ``ticker`` + persistence topology of its basket."""
    sym = (ticker or "").strip().upper()
    try:
        df, _used = fetch_ohlcv(sym, lookback_days=lookback_days,
                                buffer_days=30, as_of_date=as_of_date)
    except Exception as exc:
        logger.debug("[regime] fetch failed for %s: %s", sym, exc)
        return _degraded(f"fetch failed for {sym}: {exc}")

    close = df["Close"].astype(float).dropna()
    if len(close) < VOL_WINDOW + 60:
        return _degraded(f"only {len(close)} closes for {sym} "
                         f"(need >= {VOL_WINDOW + 60})")
    try:
        hmm = _hmm_block(close, int(n_states), int(timeline_days))
    except Exception as exc:
        return _degraded(f"HMM failed: {exc}")

    basket = [sym] + [s for s in DEFAULT_BASKET if s != sym]
    topology = _topology_block(basket, int(basket_lookback_days), as_of_date)

    warnings: List[str] = []
    if hmm["fallback"]:
        warnings.append("HMM degenerate fallback (single state)")
    if topology.get("status") != "ok":
        warnings.append(f"topology unavailable: {topology.get('reason')}")
    return {
        "status": "ok",
        "ticker": sym,
        "as_of": str(close.index[-1].date()),
        "hmm": hmm,
        "topology": topology,
        "not_implemented": list(NOT_IMPLEMENTED),
        "caveats": list(CAVEATS),
        "warnings": warnings,
    }
