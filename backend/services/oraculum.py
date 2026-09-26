"""
services.oraculum — Systemic Oraculum context aggregator.

Gathers compact snapshots from every major quantitative engine so the
Quant Agent can reason about cross-module signal convergence without
requiring page-specific payloads from the frontend.

Two opt-in blocks (off by default, so the existing /systemic-analysis flow's
shape and latency are unchanged unless a caller explicitly requests them):
  - support_matrix   : Kaplan-Meier support/resistance levels (Module:
                        /market/support-matrix) — the most directly useful
                        module for setting limit-order entry/take-profit.
  - sandbox_backtest  : the 3-strategy Quant Sandbox walk-forward backtest
                        (buy_and_hold / static_hjb / regime_aware_hjb) — the
                        only module with actual historical OOS verification.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from alerts import alert_engine
from backtesting.engine import run_backtest
from models.affine_scheme import run_affine_scheme
from models.convergence import compute_convergence
from models.ensemble_sde_forecast import (
    EnsembleSDEConfig,
    build_inputs_from_arrays,
    run_ensemble_sde_forecast,
)
from models.hodge_decomposition import run_hodge_decomposition
from models.quantum_graph_spectrum import run_quantum_graph_spectrum
from models.sheaf_cohomology import run_sheaf_cohomology
from models.tda_clique import run_tda_clique
from routes.predict import _compute_unified
from services.backtester import DEFAULT_COMMISSION_PER_TRADE_EUR
from services.backtester import run_backtest as run_sandbox_backtest
from services.backtester import result_to_payload as sandbox_result_to_payload
from services.markov_engine import detect_current_regime
from services.screener import build_screener_context
from services.support_matrix import build_support_probability_matrix
from services.backtester import _fetch_ticker_close  # type: ignore
from utils.market_fetch import fetch_ohlcv

logger = logging.getLogger("quant.oraculum")

_BACKTEST_TIMEOUT_S = 90.0
_ENSEMBLE_SDE_TIMEOUT_S = 20.0
_HISTORICAL_SUPPORTS_TIMEOUT_S = 15.0
_RD_MODEL_TIMEOUT_S = 30.0
_SANDBOX_BACKTEST_TIMEOUT_S = 90.0
_SUPPORT_MATRIX_TIMEOUT_S = 30.0


def _compact_convergence(conv: Dict[str, Any]) -> Dict[str, Any]:
    snaps = conv.get("model_snapshots") or {}
    tda = {}
    clique = snaps.get("clique") or {}
    if clique and not clique.get("degraded"):
        tda["max_beta1"] = clique.get("max_beta1")
        tda["n_peers"] = clique.get("n_peers")
    sheaf = snaps.get("sheaf") or {}
    if sheaf and not sheaf.get("degraded"):
        tda["obstruction_index"] = (sheaf.get("metrics") or {}).get("obstruction_index")

    return {
        "status": "ok",
        "dispersion_score": conv.get("dispersion_score"),
        "dispersion_label": conv.get("dispersion_label"),
        "dispersion_note": (
            "dispersion_score is the population stddev of the 5 geometry model "
            "outputs (sheaf/clique/affine/hodge/quantum). HIGH dispersion means "
            "the 5 geometry models disagree with each other - it is NOT a "
            "confirmation or strength-of-signal metric. LOW dispersion means "
            "the models broadly agree."
        ),
        "signals": conv.get("signals"),
        "models_available": conv.get("models_available"),
        "models_failed": conv.get("models_failed"),
        "warnings": (conv.get("warnings") or [])[:8],
        "geometry_tda": tda,
    }


def _compact_hamiltonian(ham: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Trim solve_hjb()'s per-side Hamiltonian decomposition to the two terms that
    matter for the LLM's regime reasoning: the certainty-equivalent return rate
    of each side and its jump higher-order (skew/kurtosis) penalty — the part
    that makes the jump-diffusion policy asymmetric between long and short.
    """
    ham = ham or {}

    def _side(side: str) -> Dict[str, Any]:
        s = ham.get(side) or {}
        return {
            "certainty_equivalent": s.get("certainty_equivalent"),
            "jump_higher_order": s.get("jump_higher_order"),
        }

    return {"long": _side("long"), "short": _side("short")}


def _compact_predictive(payload: Dict[str, Any]) -> Dict[str, Any]:
    result = payload.get("result") or {}
    modules = result.get("modules") or {}
    fp = modules.get("fokker_planck") or {}
    hjb = modules.get("hjb") or {}
    heat = modules.get("heat_kernel") or {}
    holo = modules.get("holomorphic") or {}

    return {
        "status": payload.get("status", "ok"),
        "composite_score": result.get("composite_score"),
        "signal": result.get("signal"),
        "weights": result.get("weights"),
        "contributions": result.get("contributions"),
        "terms": result.get("terms"),
        "methodology_note": result.get("methodology_note"),
        "dispersion_score": result.get("dispersion_score"),
        "dispersion_label": result.get("dispersion_label"),
        "current_price": result.get("current_price"),
        "degraded": result.get("degraded"),
        "fokker_planck": {
            "prob_up_t5": fp.get("prob_up_t5"),
            "prob_up_t21": fp.get("prob_up_t21"),
            "expected_price_t1": fp.get("expected_price_t1"),
            "expected_price_t5": fp.get("expected_price_t5"),
            "expected_price_t21": fp.get("expected_price_t21"),
            "var_95_t5": fp.get("var_95_t5"),
            "var_95_t21": fp.get("var_95_t21"),
            "current_price": fp.get("current_price"),
        },
        "hjb": {
            # Mirror solve_hjb()'s own keys verbatim — the previous
            # value_at_spot / gamma aliases never existed on the result, so the
            # LLM always saw None for the HJB value and risk aversion.
            "optimal_action": hjb.get("optimal_action"),
            "value_at_current_price": hjb.get("value_at_current_price"),
            "risk_aversion_used": hjb.get("risk_aversion_used"),
            "confidence": hjb.get("confidence"),
            "hamiltonian": _compact_hamiltonian(hjb.get("hamiltonian")),
        },
        "heat_kernel": {
            "cross_asset_risk_score": heat.get("cross_asset_risk_score"),
            "anchor": heat.get("anchor"),
            "degraded": heat.get("degraded"),
        },
        "holomorphic": {
            "singularity_probability": holo.get("singularity_probability"),
            "regime": holo.get("regime"),
            "winding_number": holo.get("winding_number"),
        },
        **_behavioral_scenario(result.get("parameter_field") or {}),
    }


_COUNTERFACTUAL_NOTE = (
    "COUNTERFACTUAL SCENARIO: the Fokker-Planck/HJB coefficients above were "
    "deformed by a user-imposed collective-sentiment index psi (not estimated "
    "from market data). They describe a hypothetical regime, not the "
    "geometry-implied baseline; say so explicitly in the analysis."
)


def _behavioral_scenario(pf: Dict[str, Any]) -> Dict[str, Any]:
    """
    Echo of the ParameterField behavioral deformation for the LLM context.
    Empty when ψ = 0, so the neutral context is byte-identical to the
    pre-behavioral one.
    """
    beh = pf.get("behavioral") or {}
    if not beh.get("applied"):
        return {}
    return {
        "behavioral_scenario": {
            "sentiment_index": beh.get("sentiment_index"),
            "note": _COUNTERFACTUAL_NOTE,
            "kappa": pf.get("kappa"), "kappa_geom": beh.get("kappa_geom"),
            "theta": pf.get("theta"), "theta_geom": beh.get("theta_geom"),
            "lambda_j": pf.get("lambda_j"), "lambda_j_geom": beh.get("lambda_j_geom"),
            "jump_mu": pf.get("jump_mu"), "jump_sigma": pf.get("jump_sigma"),
            "jump_mean_relative": pf.get("jump_mean_relative"),
        }
    }


def _compact_backtest(result: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "status": "ok",
        "model": result.get("model"),
        "period": result.get("period"),
        "win_rate": result.get("win_rate"),
        "sharpe_ratio": result.get("sharpe_ratio"),
        "hit_rate_range": result.get("hit_rate_range"),
        "model_return": result.get("model_return"),
        "benchmark_return": result.get("benchmark_return"),
        "n_trades": result.get("n_trades"),
        "updated_at": result.get("updated_at"),
    }


def _compact_regime(report: Dict[str, Any]) -> Dict[str, Any]:
    fitted = report.get("fitted") or {}
    return {
        "status": "ok",
        "active_state": report.get("active_state"),
        "state_label": report.get("state_label"),
        "posteriors": report.get("posteriors"),
        "n_states": report.get("n_states"),
        "converged": fitted.get("converged"),
        "fallback": fitted.get("fallback"),
        "transition_matrix": report.get("transition_matrix"),
        "active_state_volatility": report.get("active_state_volatility"),
    }


def _compact_screener(screener: Dict[str, Any]) -> Dict[str, Any]:
    """Keep M0/M1/M2 headline metrics; drop verbose arrays."""
    m0 = screener.get("validation_m0") or screener.get("m0") or {}
    m1 = screener.get("persistence_m1") or screener.get("m1") or {}
    m2 = screener.get("ranking_m2") or screener.get("m2") or {}
    aggregates = m1.get("aggregates") or {}
    diagrams = m1.get("diagrams") or {}

    return {
        "status": screener.get("status"),
        "data_source": screener.get("data_source"),
        "data_warning": screener.get("data_warning"),
        "primary_ticker": screener.get("primary_ticker"),
        "primary_ticker_row": screener.get("primary_ticker_row"),
        "validation_note": (
            "M0 validates data quality and topological math sanity only; "
            "persistence entropy is not statistically validated vs realized volatility."
        ),
        "m0": {
            "tier_a_passed": m0.get("tier_a_passed"),
            "tier_b_passed": m0.get("tier_b_passed"),
            "betti": m0.get("betti"),
            "stability_bottleneck_h1": m0.get("stability_bottleneck_h1"),
        },
        "m1": {
            "aggregates": aggregates,
            "persistence_entropy": {
                dim: (diagrams.get(dim) or {}).get("persistence_entropy")
                for dim in ("H0", "H1")
            },
        },
        "m2": m2,
        # Present only when the caller supplied a tier_c result (see
        # _fetch_screener) — already includes its own short-window/sample-size
        # caveat note via services.screener.m3_context._compact_tier_c.
        "tier_c_validation": screener.get("tier_c_validation"),
        "reason": screener.get("reason"),
    }


async def _safe(label: str, coro) -> Dict[str, Any]:
    try:
        data = await coro
        return data
    except Exception as exc:
        logger.warning("[oraculum] %s failed: %s", label, exc)
        return {"status": "degraded", "reason": str(exc)}


async def _fetch_convergence(ticker: str, days: int, horizon: str) -> Dict[str, Any]:
    conv = await compute_convergence(ticker=ticker, days=days, horizon=horizon)
    return _compact_convergence(conv)


async def _fetch_screener(
    ticker: str, lookback_days: int, tier_c: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    # NOTE: build_screener_context's signature is
    # (basket=None, lookback_days=252, *, primary_ticker=None,
    # allow_fallback=True, tier_c=None) — primary_ticker/allow_fallback/tier_c
    # are keyword-only, must NOT be passed positionally.
    raw = await asyncio.to_thread(
        build_screener_context,
        None,
        max(120, lookback_days),
        primary_ticker=ticker,
        allow_fallback=True,
        tier_c=tier_c,
    )
    return _compact_screener(raw)


async def _fetch_predictive(ticker: str, days: int, horizon: str,
                            sentiment_index: float = 0.0) -> Dict[str, Any]:
    payload = await _compute_unified(ticker, horizon, 2.0, days,
                                     sentiment_index=round(float(sentiment_index), 4))
    return _compact_predictive(payload)


async def _fetch_backtest(ticker: str) -> Dict[str, Any]:
    end_dt = datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=int(2 * 365.25))
    start = start_dt.strftime("%Y-%m-%d")
    end = end_dt.strftime("%Y-%m-%d")

    async def _run() -> Dict[str, Any]:
        result = await asyncio.to_thread(
            run_backtest,
            ticker,
            "ensemble_sde",
            start,
            end,
            5,
            progress_callback=None,
        )
        return _compact_backtest(result)

    return await asyncio.wait_for(_run(), timeout=_BACKTEST_TIMEOUT_S)


# ── Support-probability matrix (Kaplan-Meier levels) — opt-in ─────────────────

def _compact_support_matrix(result: Dict[str, Any], current_price: float) -> Dict[str, Any]:
    levels = result.get("levels")
    levels = [] if levels is None else list(levels)
    T_horizons = list(result.get("T_horizons") or [])
    P_KM = result.get("P_KM")
    n_touches = result.get("n_touches")
    risk_score = result.get("risk_score")
    level_strength = result.get("level_strength")

    rows: List[Dict[str, Any]] = []
    for i, lvl in enumerate(levels):
        lvl_f = float(lvl)
        bounce: Dict[str, float] = {}
        if P_KM is not None:
            for j, t in enumerate(T_horizons):
                try:
                    v = float(P_KM[i][j])
                except (IndexError, TypeError, ValueError):
                    continue
                if np.isfinite(v):
                    bounce[f"t{int(t)}"] = round(v, 4)
        dist_pct = round(100.0 * (lvl_f - current_price) / current_price, 2) if current_price else None
        rows.append({
            "level": round(lvl_f, 4),
            "side": "support" if lvl_f < current_price else "resistance",
            "distance_from_price_pct": dist_pct,
            "level_strength": (
                round(float(level_strength[i]), 4)
                if level_strength is not None and i < len(level_strength) else None
            ),
            "n_touches": int(n_touches[i]) if n_touches is not None and i < len(n_touches) else None,
            "risk_score": (
                round(float(risk_score[i]), 4)
                if risk_score is not None and i < len(risk_score) else None
            ),
            "bounce_probability_km_by_horizon_days": bounce,
        })
    rows.sort(key=lambda r: abs(r["distance_from_price_pct"]) if r["distance_from_price_pct"] is not None else 1e9)

    return {
        "status": "ok",
        "current_price": round(float(current_price), 6),
        # Capped to the 12 levels closest to current price — keeps the prompt
        # compact; these are also the most actionable for limit-order sizing.
        "levels": rows[:12],
        "note": (
            "P_KM is the Kaplan-Meier (censoring-corrected) bounce/survival "
            "probability at each horizon (in trading days). The closest "
            "support below current price is a candidate limit-buy entry; the "
            "closest resistance above is a candidate take-profit - cross-check "
            "against the Fokker-Planck expected price band before suggesting "
            "concrete levels."
        ),
    }


def _support_matrix_sync(ticker: str) -> Dict[str, Any]:
    df, _used = fetch_ohlcv(ticker, lookback_days=500, buffer_days=30)
    prices = df["Close"].to_numpy(dtype=np.float64)
    highs = df["High"].to_numpy(dtype=np.float64)
    lows = df["Low"].to_numpy(dtype=np.float64)
    volumes = df["Volume"].to_numpy(dtype=np.float64)
    current_price = float(prices[-1])
    result = build_support_probability_matrix(
        prices=prices, highs=highs, lows=lows, volumes=volumes,
        T_horizons=np.array([1, 3, 5, 10, 20]),
    )
    return _compact_support_matrix(result, current_price)


async def _fetch_support_matrix(ticker: str) -> Dict[str, Any]:
    return await asyncio.wait_for(
        asyncio.to_thread(_support_matrix_sync, ticker),
        timeout=_SUPPORT_MATRIX_TIMEOUT_S,
    )


# ── Quant Sandbox — 3-strategy walk-forward backtest — opt-in ─────────────────
# Distinct from _fetch_backtest above (which runs the single-model
# backtesting.engine walk-forward, "ensemble_sde"). This is the Sandbox page's
# 3-strategy comparison (buy_and_hold / static_hjb / regime_aware_hjb), the
# only module with actual historical out-of-sample verification.

def _compact_sandbox_backtest(payload: Dict[str, Any]) -> Dict[str, Any]:
    strategies = payload.get("strategies") or {}
    compact_strats: Dict[str, Any] = {}
    for name, strat in strategies.items():
        compact = {
            "label": strat.get("label", name),
            "metrics": strat.get("metrics", {}),
            "costs": strat.get("costs", {}),
            "final_equity": (strat.get("equity") or [None])[-1],
            "initial_equity": (strat.get("equity") or [None])[0],
        }
        if "concentration" in strat:
            compact["concentration"] = strat["concentration"]
        compact_strats[name] = compact
    regimes = payload.get("regimes") or {}
    regime_path = regimes.get("regime_path") or []
    high_idx = regimes.get("high_vol_state_index")
    n_total = max(len(regime_path), 1)
    n_high = sum(1 for s in regime_path if s == high_idx) if regime_path else 0

    return {
        "status": "ok",
        "note": (
            "This is the only module with actual historical out-of-sample "
            "verification (walk-forward, 3 competing strategies). Use it as "
            "the realism anchor when discussing how a suggested policy might "
            "have performed historically - the other modules are purely "
            "theoretical/forward-looking estimates. BUT: each non-buy_and_hold "
            "strategy carries a `concentration.return_concentration_flag` - "
            "check it before calling this module a 'realism anchor' (see the "
            "explicit rule on HIGH concentration in your system instruction). "
            "`costs` separates bid-ask drag from the flat per-trade commission "
            "(EUR->USD FX conversion is NOT modeled, see backtester.py docstring)."
        ),
        "ticker": payload.get("ticker"),
        "start_date": payload.get("start_date"),
        "end_date": payload.get("end_date"),
        "initial_capital": payload.get("initial_capital"),
        "bid_ask_bps": payload.get("bid_ask_bps"),
        "commission_per_trade_eur": payload.get("commission_per_trade_eur"),
        "rebalance_threshold": payload.get("rebalance_threshold"),
        "base_gamma": payload.get("base_gamma"),
        "n_bars": payload.get("n_bars"),
        "risk_free_rate": payload.get("risk_free_rate"),
        "strategies": compact_strats,
        "regimes": {
            "n_states": regimes.get("n_states"),
            "high_vol_state_index": high_idx,
            "transition_matrix": regimes.get("transition_matrix"),
            "converged": regimes.get("converged"),
            "fallback": regimes.get("fallback"),
            "high_vol_days": n_high,
            "high_vol_fraction": round(n_high / n_total, 4),
        },
    }


async def _fetch_sandbox_backtest(
    ticker: str,
    initial_capital: float,
    commission_per_trade_eur: Optional[float] = None,
) -> Dict[str, Any]:
    end_dt = datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=int(2 * 365.25))
    start = start_dt.strftime("%Y-%m-%d")
    end = end_dt.strftime("%Y-%m-%d")
    capital = float(initial_capital) if initial_capital and initial_capital > 0 else 1000.0
    commission = (
        float(commission_per_trade_eur)
        if commission_per_trade_eur is not None
        else DEFAULT_COMMISSION_PER_TRADE_EUR
    )

    async def _run() -> Dict[str, Any]:
        result = await asyncio.to_thread(
            run_sandbox_backtest,
            ticker=ticker,
            start_date=start,
            end_date=end,
            initial_capital=capital,
            commission_per_trade_eur=commission,
        )
        return _compact_sandbox_backtest(sandbox_result_to_payload(result))

    return await asyncio.wait_for(_run(), timeout=_SANDBOX_BACKTEST_TIMEOUT_S)


# ── Ensemble SDE Forecast — always-on ──────────────────────────────────────

def _compact_ensemble_sde(payload: Dict[str, Any], current_price: float) -> Dict[str, Any]:
    pred = payload.get("predictive_distribution") or {}
    var_dyn = payload.get("dynamic_var") or {}
    scenarios = payload.get("risk_scenarios") or {}
    pf = payload.get("particle_filter") or {}
    violation = payload.get("support_violation") or {}

    horizons = pred.get("horizons") or []
    quantiles = pred.get("quantiles") or {}
    q50 = quantiles.get("q50") or []
    q05 = quantiles.get("q05") or []
    q95 = quantiles.get("q95") or []

    median_by_horizon = {
        f"t{int(h)}": round(float(q50[i]), 4)
        for i, h in enumerate(horizons) if i < len(q50)
    }
    cone_90pct_by_horizon = {
        f"t{int(h)}": {"q05": round(float(q05[i]), 4), "q95": round(float(q95[i]), 4)}
        for i, h in enumerate(horizons) if i < len(q05) and i < len(q95)
    }

    var_horizons = var_dyn.get("horizons") or []
    var_vals = var_dyn.get("var") or []
    cvar_vals = var_dyn.get("cvar") or []
    var_cvar_by_horizon = {
        f"t{int(h)}": {"var": round(float(var_vals[i]), 4), "cvar": round(float(cvar_vals[i]), 4)}
        for i, h in enumerate(var_horizons) if i < len(var_vals) and i < len(cvar_vals)
    }

    levels = violation.get("levels") or []
    probs = violation.get("probabilities") or []
    viol_horizons = violation.get("horizons") or []
    rows = sorted(
        ((abs(float(lvl) - current_price), lvl, probs[i] if i < len(probs) else [])
         for i, lvl in enumerate(levels)),
        key=lambda r: r[0],
    )
    compact_violation = [
        {
            "level": round(float(lvl), 4),
            "violation_probability_by_horizon": {
                f"t{int(h)}": round(float(p), 4)
                for h, p in zip(viol_horizons, probs_row)
            },
        }
        for _, lvl, probs_row in rows[:6]
    ]

    return {
        "status": "ok",
        "current_price": round(current_price, 6),
        "median_price_by_horizon": median_by_horizon,
        "cone_90pct_by_horizon": cone_90pct_by_horizon,
        "var_cvar_by_horizon": var_cvar_by_horizon,
        "risk_scenarios": {
            k: round(float(v.get("return")), 4)
            for k, v in scenarios.items()
            if k in ("bear", "base", "bull") and v.get("return") is not None
        },
        "particle_filter_model_weights": pf.get("model_weights"),
        "support_violation_nearest_levels": compact_violation,
        "note": (
            "particle_filter_model_weights (gbm/ou/jump) show which SDE regime "
            "the particle filter assigns most probability to - a high 'jump' "
            "weight means the model detects jump-diffusion behavior, relevant "
            "for volatile/event-driven tickers. support_violation_nearest_levels "
            "gives P(price breaches this level within horizon) for the levels "
            "closest to current spot."
        ),
    }


def _ensemble_sde_sync(ticker: str) -> Dict[str, Any]:
    df, _used = fetch_ohlcv(ticker, lookback_days=500, buffer_days=30)
    close = df["Close"].to_numpy(dtype=np.float64)
    highs = df["High"].to_numpy(dtype=np.float64)
    lows = df["Low"].to_numpy(dtype=np.float64)
    volumes = df["Volume"].to_numpy(dtype=np.float64)
    dates = df.index.to_numpy()

    log_ret = np.log(close / np.roll(close, 1))[1:]
    realized_vol = np.concatenate([
        [np.nan],
        pd.Series(log_ret).rolling(21, min_periods=5).std(ddof=1).to_numpy() * np.sqrt(252),
    ])
    prices_df, vol_df = build_inputs_from_arrays(dates=dates, close=close, realized_vol=realized_vol)

    # Same support-level inline computation as server.py's own SDE endpoint
    # (include_support=True path) - not shared/cached with _fetch_support_matrix,
    # matching existing production behavior.
    try:
        sm = build_support_probability_matrix(
            prices=close, highs=highs, lows=lows, volumes=volumes,
            T_horizons=np.array([1, 3, 5, 10, 20]),
        )
        support_levels = sm.get("levels", [])
    except Exception:
        support_levels = []

    cfg = EnsembleSDEConfig(rolling_window=60, n_particles=300, n_paths=1000, forecast_horizon=6)
    result = run_ensemble_sde_forecast(
        prices_df=prices_df, volatility_df=vol_df, jumps_df=None,
        support_levels=support_levels, horizons=np.array([1, 3, 5, 10, 6]), config=cfg,
    )
    current_price = float(close[-1])
    return _compact_ensemble_sde(result, current_price)


async def _fetch_ensemble_sde(ticker: str) -> Dict[str, Any]:
    return await asyncio.wait_for(
        asyncio.to_thread(_ensemble_sde_sync, ticker),
        timeout=_ENSEMBLE_SDE_TIMEOUT_S,
    )


# ── Historical Supports (pure technical pivots) — always-on ───────────────
# Faithful Python port of frontend/src/pages/quant/SwdaSupportsPage.jsx's
# extractLevels(): 5-bar local min/max pivots + simple price-band clustering.
# No volume weighting, no survival modeling - intentionally a DIFFERENT,
# simpler algorithm than support_matrix (Kaplan-Meier + VWPL clustering),
# which already covers the probabilistic side. This block exists today only
# client-side in the browser; there is no backend equivalent to call.

def _extract_pivot_levels(highs: np.ndarray, lows: np.ndarray, ref_price: float) -> List[Dict[str, Any]]:
    n = len(highs)
    if n < 5 or not ref_price:
        return []

    band = ref_price * 0.012
    pivots: List[float] = []
    for i in range(2, n - 2):
        is_low = (
            lows[i] <= lows[i - 1] and lows[i] <= lows[i - 2]
            and lows[i] <= lows[i + 1] and lows[i] <= lows[i + 2]
        )
        is_high = (
            highs[i] >= highs[i - 1] and highs[i] >= highs[i - 2]
            and highs[i] >= highs[i + 1] and highs[i] >= highs[i + 2]
        )
        if is_low:
            pivots.append(float(lows[i]))
        if is_high:
            pivots.append(float(highs[i]))

    clusters: List[Dict[str, Any]] = []
    for p in sorted(pivots):
        hit = next((cl for cl in clusters if abs(cl["price"] - p) <= band), None)
        if hit is not None:
            hit["touches"] += 1
            hit["price"] = (hit["price"] * (hit["touches"] - 1) + p) / hit["touches"]
        else:
            clusters.append({"price": p, "touches": 1})

    levels = [
        {
            "price": round(cl["price"], 2),
            "type": "support" if cl["price"] <= ref_price else "resistance",
            "touches": cl["touches"],
            "strength": round(min(1.0, cl["touches"] / 12), 4),
            "confidence": round(min(0.95, 0.5 + cl["touches"] / 20), 4),
        }
        for cl in clusters
        if cl["touches"] >= 3
    ]
    levels.sort(key=lambda lv: lv["price"], reverse=True)
    return levels[:8]


def _compact_historical_supports(levels: List[Dict[str, Any]], ref_price: float) -> Dict[str, Any]:
    return {
        "status": "ok",
        "current_price": round(ref_price, 6),
        "levels": levels,
        "note": (
            "These are PURE TECHNICAL PIVOT levels (5-bar local min/max, simple "
            "price-band clustering, no volume weighting, no survival model) - "
            "DO NOT CONFUSE with support_matrix above, which is a separate "
            "Kaplan-Meier probabilistic model. This block answers 'where has "
            "price technically reversed before'; support_matrix answers 'what "
            "is the statistical probability of holding at this level'."
        ),
    }


def _historical_supports_sync(ticker: str) -> Dict[str, Any]:
    df, _used = fetch_ohlcv(ticker, lookback_days=180, buffer_days=30)
    highs = df["High"].to_numpy(dtype=np.float64)
    lows = df["Low"].to_numpy(dtype=np.float64)
    close = df["Close"].to_numpy(dtype=np.float64)
    ref_price = float(close[-1])
    levels = _extract_pivot_levels(highs, lows, ref_price)
    return _compact_historical_supports(levels, ref_price)


async def _fetch_historical_supports(ticker: str) -> Dict[str, Any]:
    return await asyncio.wait_for(
        asyncio.to_thread(_historical_supports_sync, ticker),
        timeout=_HISTORICAL_SUPPORTS_TIMEOUT_S,
    )


# ── Risk Alert Engine — always-on ──────────────────────────────────────────
# Read-only: reports CONFIGURED rules, never re-evaluates them (check_rule()
# has side effects - sends email, writes a journal entry, updates
# last_fired - so it must not run just to build advisor context).

def _compact_risk_alerts(ticker: str) -> Dict[str, Any]:
    sym = (ticker or "").strip().upper()
    rules = [r for r in alert_engine.get_rules() if not str(r.get("id", "")).startswith("_")]
    if not rules:
        return {"status": "no_rules_defined", "active_rules": 0}

    ticker_rules = [r for r in rules if str(r.get("ticker", "")).strip().upper() == sym]
    return {
        "status": "ok",
        "active_rules": sum(1 for r in rules if r.get("enabled", True)),
        "total_rules": len(rules),
        "rules_for_this_ticker": [
            {
                "model": r.get("model"),
                "metric": r.get("metric"),
                "threshold": r.get("threshold"),
                "direction": r.get("direction"),
                "enabled": r.get("enabled", True),
                "last_fired": r.get("last_fired"),
            }
            for r in ticker_rules
        ],
        "note": (
            "Configured rule definitions (and last_fired if ever triggered) - "
            "NOT a live re-evaluation. Firing a rule has side effects (email, "
            "journal entry), so rules are not re-executed just to build this "
            "context."
        ),
    }


async def _fetch_risk_alerts(ticker: str) -> Dict[str, Any]:
    return await asyncio.wait_for(
        asyncio.to_thread(_compact_risk_alerts, ticker),
        timeout=5.0,
    )


async def _fetch_regime(ticker: str, lookback_days: int = 504) -> Dict[str, Any]:
    end_dt = datetime.now(timezone.utc).date()
    start_dt = end_dt - timedelta(days=int(lookback_days * 1.6) + 60)

    def _run() -> Dict[str, Any]:
        close = _fetch_ticker_close(ticker, start_dt.isoformat(), end_dt.isoformat())
        close = close.iloc[-lookback_days:] if len(close) > lookback_days else close
        report = detect_current_regime(close)
        return _compact_regime(report.to_dict())

    return await asyncio.to_thread(_run)


# ── R&D geometry models (Clique/Sheaf/Affine/Hodge/Quantum) — opt-in ──────
# Experimental/exploratory: no statistical validation of predictive power.
# Run in parallel, best-effort per model (a slow/failing model must not
# block the others), under one overall timeout. Same default params used by
# the corresponding frontend pages / server.py Query defaults.

_RD_CAUTION_NOTE = (
    "These 5 models are experimental/exploratory (no statistical validation "
    "of predictive power) - included only because explicitly requested. "
    "Treat as descriptive geometric features of the current price/peer-"
    "correlation structure, never as trading signals."
)


def _compact_sheaf_for_rd(result: Dict[str, Any]) -> Dict[str, Any]:
    if result.get("degraded") or result.get("error"):
        return {"status": "degraded", "reason": result.get("error") or "insufficient data"}
    metrics = result.get("metrics") or {}
    return {
        "status": "ok",
        "obstruction_index": metrics.get("obstruction_index"),
        "arbitrage": metrics.get("arbitrage"),
        "n_overlaps": metrics.get("n_overlaps"),
    }


def _compact_clique_for_rd(result: Dict[str, Any]) -> Dict[str, Any]:
    if result.get("degraded") or result.get("error"):
        return {"status": "degraded", "reason": result.get("error") or "insufficient data"}
    return {
        "status": "ok",
        "max_beta1": result.get("max_beta1"),
        "interpretation": result.get("interpretation"),
    }


def _compact_affine_for_rd(result: Dict[str, Any]) -> Dict[str, Any]:
    if result.get("degraded") or result.get("error"):
        return {"status": "degraded", "reason": result.get("error") or "insufficient data"}
    return {
        "status": "ok",
        "discriminant": result.get("discriminant"),
        "smoothness_score": result.get("smoothness_score"),
        "singularity_type": result.get("singularity_type"),
    }


def _compact_hodge_for_rd(result: Dict[str, Any]) -> Dict[str, Any]:
    if result.get("degraded") or result.get("error"):
        return {"status": "degraded", "reason": result.get("error") or "insufficient data"}
    return {
        "status": "ok",
        "gradient_pct": result.get("gradient_pct"),
        "solenoidal_pct": result.get("solenoidal_pct"),
        "harmonic_pct": result.get("harmonic_pct"),
        "interpretation": result.get("interpretation"),
    }


def _compact_quantum_for_rd(result: Dict[str, Any]) -> Dict[str, Any]:
    if result.get("degraded") or result.get("error"):
        return {"status": "degraded", "reason": result.get("error") or "insufficient data"}
    return {
        "status": "ok",
        "n_signal": result.get("n_signal"),
        "interpretation": result.get("interpretation"),
        "spectral_gap": result.get("spectral_gap"),
    }


def _rd_sheaf_sync(ticker: str) -> Dict[str, Any]:
    return _compact_sheaf_for_rd(run_sheaf_cohomology(ticker=ticker, days=30, horizon="medium", connectivity=0.5))


def _rd_clique_sync(ticker: str) -> Dict[str, Any]:
    return _compact_clique_for_rd(run_tda_clique(ticker=ticker, days=90, horizon="medium", n_peers=10))


def _rd_affine_sync(ticker: str) -> Dict[str, Any]:
    return _compact_affine_for_rd(run_affine_scheme(ticker=ticker, days=120, horizon="medium"))


def _rd_hodge_sync(ticker: str) -> Dict[str, Any]:
    return _compact_hodge_for_rd(run_hodge_decomposition(ticker=ticker, days=60, horizon="medium", n_assets=8))


def _rd_quantum_sync(ticker: str) -> Dict[str, Any]:
    return _compact_quantum_for_rd(run_quantum_graph_spectrum(ticker=ticker, days=180, horizon="medium", n_assets=30))


async def _fetch_rd_geometry_models(ticker: str) -> Dict[str, Any]:
    """Run all 5 R&D models concurrently, best-effort, under one timeout."""
    named_syncs = [
        ("sheaf_cohomology", _rd_sheaf_sync),
        ("clique_homology", _rd_clique_sync),
        ("affine_scheme", _rd_affine_sync),
        ("hodge_decomposition", _rd_hodge_sync),
        ("quantum_graph_spectrum", _rd_quantum_sync),
    ]

    async def _one(name: str, fn) -> Dict[str, Any]:
        return await _safe(f"rd:{name}", asyncio.to_thread(fn, ticker))

    try:
        results = await asyncio.wait_for(
            asyncio.gather(*[_one(name, fn) for name, fn in named_syncs]),
            timeout=_RD_MODEL_TIMEOUT_S,
        )
    except asyncio.TimeoutError:
        return {
            "status": "degraded",
            "reason": f"R&D models did not complete within {_RD_MODEL_TIMEOUT_S}s",
            "note": _RD_CAUTION_NOTE,
        }

    out: Dict[str, Any] = {"status": "ok", "note": _RD_CAUTION_NOTE}
    out.update(dict(zip((name for name, _ in named_syncs), results)))
    return out


async def get_systemic_context(
    ticker: str,
    *,
    horizon: str = "medium",
    days: int = 90,
    lookback_days: int = 252,
    include_backtest: bool = True,
    include_support_matrix: bool = False,
    include_sandbox_backtest: bool = False,
    include_ensemble_sde: bool = True,
    include_historical_supports: bool = True,
    include_risk_alerts: bool = True,
    include_rd_models: bool = False,
    tier_c: Optional[Dict[str, Any]] = None,
    capital_eur: Optional[float] = None,
    commission_per_trade_eur: Optional[float] = None,
    sentiment_index: float = 0.0,
) -> Dict[str, Any]:
    """
    Aggregate compact snapshots from all major quantitative engines.

    Each block is best-effort: a failure in one module does not prevent
    the others from being attached to the systemic state payload.

    `include_support_matrix` and `include_sandbox_backtest` default to False
    so the existing /quant-agent/systemic-analysis call site (which does not
    pass them) keeps its exact current shape and latency. /quant-agent/advisor
    opts into both for the fuller, slower context a concrete trade suggestion
    needs. `tier_c` is a passthrough (see services.screener.build_screener_context
    — same optional-tier_c pattern already used by QuantAgentService.build_context).
    `capital_eur` sizes the sandbox backtest's initial_capital when requested.
    `commission_per_trade_eur` overrides the sandbox backtest's flat per-order
    commission (default services.backtester.DEFAULT_COMMISSION_PER_TRADE_EUR
    when None) — lets a caller reflect e.g. a broker's free-order package.

    `include_ensemble_sde` / `include_historical_supports` / `include_risk_alerts`
    default to True — cheap, always-relevant blocks (Ensemble SDE forecast,
    pure technical pivot levels, configured alert rules). Kept as explicit
    flags (not hardcoded) for the same reason as include_backtest etc: callers
    must be able to opt out.

    `include_rd_models` defaults to False — the 5 R&D geometry models
    (Clique/Sheaf/Affine/Hodge/Quantum) are experimental, not always relevant,
    and their combined output is voluminous. Opt-in only.

    `sentiment_index` ψ ∈ [-1, 1] (default 0.0) is forwarded to the unified
    predictive engine only; ψ ≠ 0 adds a `behavioral_scenario` block to the
    predictive snapshot. Every other block is sentiment-independent.
    """
    sym = (ticker or "SPY").strip().upper()
    days = max(30, min(365, int(days)))
    lookback_days = max(120, min(1260, int(lookback_days)))
    horizon = (horizon or "medium").strip().lower()

    task_specs: List[tuple] = [
        ("convergence", _fetch_convergence(sym, days, horizon)),
        ("screener", _fetch_screener(sym, lookback_days, tier_c)),
        ("predictive", _fetch_predictive(sym, days, horizon, sentiment_index)),
        ("regime", _fetch_regime(sym, lookback_days)),
    ]
    if include_backtest:
        task_specs.append(("backtest", _fetch_backtest(sym)))
    if include_support_matrix:
        task_specs.append(("support_matrix", _fetch_support_matrix(sym)))
    if include_sandbox_backtest:
        task_specs.append((
            "sandbox_backtest",
            _fetch_sandbox_backtest(sym, capital_eur, commission_per_trade_eur),
        ))
    if include_ensemble_sde:
        task_specs.append(("ensemble_sde", _fetch_ensemble_sde(sym)))
    if include_historical_supports:
        task_specs.append(("historical_supports", _fetch_historical_supports(sym)))
    if include_risk_alerts:
        task_specs.append(("risk_alerts", _fetch_risk_alerts(sym)))
    if include_rd_models:
        task_specs.append(("rd_geometry_models", _fetch_rd_geometry_models(sym)))

    results = await asyncio.gather(*[_safe(name, coro) for name, coro in task_specs])
    blocks: Dict[str, Any] = dict(zip((name for name, _ in task_specs), results))

    convergence = blocks["convergence"]
    screener = blocks["screener"]
    predictive = blocks["predictive"]
    regime = blocks["regime"]
    backtest = blocks.get("backtest", {"status": "skipped"})
    support_matrix = blocks.get("support_matrix", {"status": "skipped"})
    sandbox_backtest = blocks.get("sandbox_backtest", {"status": "skipped"})
    ensemble_sde = blocks.get("ensemble_sde", {"status": "skipped"})
    historical_supports = blocks.get("historical_supports", {"status": "skipped"})
    risk_alerts = blocks.get("risk_alerts", {"status": "skipped"})
    rd_geometry_models = blocks.get("rd_geometry_models", {"status": "skipped"})

    modules_ok = sum(
        1 for block in (convergence, screener, predictive, regime, backtest,
                        support_matrix, sandbox_backtest, ensemble_sde,
                        historical_supports, risk_alerts, rd_geometry_models)
        if isinstance(block, dict) and block.get("status") == "ok"
    )

    return {
        "ticker": sym,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "horizon": horizon,
        "days": days,
        "lookback_days": lookback_days,
        "modules_ok": modules_ok,
        "modules_total": len(task_specs),
        "convergence": convergence,
        "screener": screener,
        "predictive": predictive,
        "regime": regime,
        "backtest": backtest,
        "support_matrix": support_matrix,
        "sandbox_backtest": sandbox_backtest,
        "ensemble_sde": ensemble_sde,
        "historical_supports": historical_supports,
        "risk_alerts": risk_alerts,
        "rd_geometry_models": rd_geometry_models,
        "tda_summary": {
            "screener_entropy": (screener.get("m1") or {}).get("persistence_entropy"),
            "screener_aggregates": (screener.get("m1") or {}).get("aggregates"),
            "geometry_max_beta1": (convergence.get("geometry_tda") or {}).get("max_beta1"),
            "obstruction_index": (convergence.get("geometry_tda") or {}).get("obstruction_index"),
        },
    }
