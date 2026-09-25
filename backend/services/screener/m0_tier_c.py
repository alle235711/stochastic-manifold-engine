"""
services.screener.m0_tier_c
============================
M0 Tier C — On-demand econometric validation of H1 persistence entropy
vs realized volatility for a single ticker.

Strictly indicative on a short (~1y) window: reports raw correlations,
Granger F-stats / p-values, and a simple drawdown event study. Never claims
definitive validation — relationship_strength is capped at ``moderate``.

Runs only on live market data (refuses ``synthetic_fallback``).
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from ripser import ripser
from scipy import stats

from models.tda_neighborhoods import delay_embedding
from services.screener.basket import MIN_ROWS_DEFAULT, fetch_basket_closes
from services.screener.m1_persistence import _persistence_entropy

logger = logging.getLogger("quant.screener.tier_c")

# Rolling window for sliding persistence entropy — same minimum row count M0
# requires before downstream TDA (M1 consumes M0-validated windows).
PERSISTENCE_ROLLING_WINDOW = MIN_ROWS_DEFAULT

EMBEDDING_DIM = 3
EMBEDDING_TAU = 1
REALIZED_VOL_WINDOW = 20
ANNUALIZATION_FACTOR = np.sqrt(252.0)

DRAWDOWN_THRESHOLD = 0.05
DRAWDOWN_WINDOW = 5
PRE_EVENT_DAYS = 10
MIN_ALIGNED_OBS = 100
MIN_EVENTS_FOR_TTEST = 3
TIER_C_TIMEOUT_S = 15.0

_GRANGER_LAGS = (1, 3, 5)

# In-process cache: key -> result dict (expensive Ripser loop).
_tier_c_cache: Dict[str, Dict[str, Any]] = {}

_VALID_RELATIONSHIP_STRENGTHS = frozenset({
    "no_data",
    "insufficient_sample",
    "none_detected",
    "weak",
    "moderate",
})


def classify_relationship_strength(
    pearson: Optional[float],
    granger: Dict[str, Dict[str, Optional[float]]],
    *,
    has_data: bool = True,
    sample_size: int = 0,
) -> str:
    """
    Map raw test statistics to a capped strength label.

    Never returns ``strong`` — sample windows are too short for that claim.
    """
    if not has_data:
        return "no_data"
    if sample_size < MIN_ALIGNED_OBS:
        return "insufficient_sample"

    p_abs = abs(pearson) if pearson is not None and np.isfinite(pearson) else 0.0
    granger_ps = [
        (entry or {}).get("p_value")
        for entry in granger.values()
    ]
    granger_ps_finite = [p for p in granger_ps if p is not None and np.isfinite(p)]
    any_p_10 = any(p < 0.1 for p in granger_ps_finite)
    any_p_05 = any(p < 0.05 for p in granger_ps_finite)

    if p_abs >= 0.5 and any_p_05:
        return "moderate"
    if 0.2 <= p_abs < 0.5 or any_p_10:
        return "weak"
    if p_abs < 0.2 and not any_p_10:
        return "none_detected"
    return "none_detected"


def _h1_entropy_from_window(log_prices: np.ndarray) -> float:
    """Delay-embed a log-price window, Ripser H1, M1-style persistence entropy."""
    if len(log_prices) < PERSISTENCE_ROLLING_WINDOW:
        return float("nan")
    X = delay_embedding(log_prices, EMBEDDING_DIM, EMBEDDING_TAU)
    if len(X) < EMBEDDING_DIM + 2:
        return float("nan")
    # Use the trailing embedding window (same length as persistence rolling window).
    X_win = X[-PERSISTENCE_ROLLING_WINDOW:]
    result = ripser(X_win, maxdim=1)
    dgm_h1 = np.asarray(result["dgms"][1]) if len(result["dgms"]) > 1 else np.empty((0, 2))
    if dgm_h1.size == 0:
        return _persistence_entropy(np.array([], dtype=np.float64))
    deaths = dgm_h1[:, 1]
    births = dgm_h1[:, 0]
    mask = np.isfinite(deaths)
    finite_life = deaths[mask] - births[mask]
    return _persistence_entropy(finite_life)


def _rolling_h1_entropy(
    closes: pd.Series,
    *,
    deadline: float,
) -> Tuple[pd.Series, bool]:
    """
    Point-by-point sliding H1 persistence entropy (step = 1 day).

    Returns (entropy_series indexed by date, timed_out).
    """
    log_p = np.log(closes.to_numpy(dtype=np.float64))
    dates = closes.index
    values: List[float] = []
    out_dates: List[pd.Timestamp] = []
    timed_out = False

    # Need enough history for embedding + rolling window at each end point.
    min_len = PERSISTENCE_ROLLING_WINDOW + (EMBEDDING_DIM - 1) * EMBEDDING_TAU + 1
    for end in range(min_len, len(log_p) + 1):
        if time.monotonic() > deadline:
            timed_out = True
            break
        window = log_p[:end]
        ent = _h1_entropy_from_window(window)
        values.append(ent)
        out_dates.append(dates[end - 1])

    if not values:
        return pd.Series(dtype=np.float64), timed_out

    return pd.Series(values, index=out_dates, dtype=np.float64), timed_out


def _annualized_realized_vol(log_returns: pd.Series) -> pd.Series:
    return log_returns.rolling(REALIZED_VOL_WINDOW).std() * ANNUALIZATION_FACTOR


def _align_series(
    entropy: pd.Series,
    realized_vol: pd.Series,
) -> Tuple[pd.Series, pd.Series]:
    combined = pd.concat(
        {"entropy": entropy, "realized_vol": realized_vol},
        axis=1,
        join="inner",
    ).dropna()
    return combined["entropy"], combined["realized_vol"]


def _granger_tests(entropy: pd.Series, realized_vol: pd.Series) -> Dict[str, Dict[str, Optional[float]]]:
    """
    Test whether entropy Granger-causes realized volatility at lags 1, 3, 5.

    With ~250 observations statistical power is limited; interpret p-values
    as indicative only.
    """
    out: Dict[str, Dict[str, Optional[float]]] = {
        f"lag_{k}": {"f_stat": None, "p_value": None} for k in _GRANGER_LAGS
    }
    try:
        from statsmodels.tsa.stattools import grangercausalitytests
    except ImportError:
        logger.warning("[tier_c] statsmodels unavailable — Granger tests skipped")
        return out

    df = pd.DataFrame({"vol": realized_vol, "entropy": entropy}).dropna()
    if len(df) < max(_GRANGER_LAGS) + 10:
        return out

    # Column 0 = caused (vol), column 1 = potential cause (entropy).
    for lag in _GRANGER_LAGS:
        try:
            gc = grangercausalitytests(
                df[["vol", "entropy"]].to_numpy(),
                maxlag=[lag],
                verbose=False,
            )
            ftest = gc[lag][0]["ssr_ftest"]
            out[f"lag_{lag}"] = {
                "f_stat": float(ftest[0]),
                "p_value": float(ftest[1]),
            }
        except Exception as exc:
            logger.debug("[tier_c] Granger lag %s failed: %s", lag, exc)
    return out


def _find_drawdown_events(close: pd.Series) -> List[int]:
    """Indices where close fell >5% over a 5-day trading window."""
    events: List[int] = []
    arr = close.to_numpy(dtype=np.float64)
    for i in range(DRAWDOWN_WINDOW, len(arr)):
        ret = arr[i] / arr[i - DRAWDOWN_WINDOW] - 1.0
        if ret <= -DRAWDOWN_THRESHOLD:
            events.append(i)
    return events


def _event_study(
    entropy: pd.Series,
    close: pd.Series,
) -> Dict[str, Any]:
    """
    Compare mean entropy in the 10 days before drawdown events vs baseline.
    """
    ent = entropy.reindex(close.index)
    event_indices = _find_drawdown_events(close)
    n_events = len(event_indices)

    if n_events == 0:
        return {
            "n_events": 0,
            "mean_entropy_pre_event": None,
            "baseline_mean": float(ent.dropna().mean()) if ent.notna().any() else None,
            "baseline_std": float(ent.dropna().std(ddof=1)) if ent.notna().sum() > 1 else None,
            "t_stat": None,
            "t_p_value": None,
            "status": "no_events",
        }

    pre_event_mask = np.zeros(len(ent), dtype=bool)
    pre_event_values: List[float] = []
    for idx in event_indices:
        start = max(0, idx - PRE_EVENT_DAYS)
        for j in range(start, idx):
            pre_event_mask[j] = True
            v = ent.iloc[j]
            if np.isfinite(v):
                pre_event_values.append(float(v))

    baseline = ent[(~pre_event_mask) & ent.notna()].to_numpy(dtype=np.float64)
    mean_pre = float(np.mean(pre_event_values)) if pre_event_values else None
    baseline_mean = float(np.mean(baseline)) if baseline.size else None
    baseline_std = float(np.std(baseline, ddof=1)) if baseline.size > 1 else None

    if n_events < MIN_EVENTS_FOR_TTEST:
        return {
            "n_events": n_events,
            "mean_entropy_pre_event": mean_pre,
            "baseline_mean": baseline_mean,
            "baseline_std": baseline_std,
            "t_stat": None,
            "t_p_value": None,
            "status": "insufficient_events_for_test",
        }

    if not pre_event_values or baseline.size < 2:
        return {
            "n_events": n_events,
            "mean_entropy_pre_event": mean_pre,
            "baseline_mean": baseline_mean,
            "baseline_std": baseline_std,
            "t_stat": None,
            "t_p_value": None,
            "status": "insufficient_events_for_test",
        }

    t_stat, t_p = stats.ttest_ind(
        np.asarray(pre_event_values, dtype=np.float64),
        baseline,
        equal_var=False,
    )
    return {
        "n_events": n_events,
        "mean_entropy_pre_event": mean_pre,
        "baseline_mean": baseline_mean,
        "baseline_std": baseline_std,
        "t_stat": float(t_stat),
        "t_p_value": float(t_p),
        "status": "ok",
    }


def _cache_key(ticker: str, lookback_days: int) -> str:
    return f"{ticker.upper()}:{int(lookback_days)}"


def run_tier_c_validation(
    ticker: str,
    lookback_days: int = 252,
    *,
    use_cache: bool = True,
) -> Dict[str, Any]:
    """
    On-demand Tier C econometric validation for a single ticker.

    Fetches ~``lookback_days`` of OHLCV, builds rolling H1 persistence entropy
    (delay embedding + Ripser, window = ``PERSISTENCE_ROLLING_WINDOW``) and
    20-day annualized realized volatility, then reports Pearson/Spearman,
    Granger causality (entropy → vol at lags 1/3/5; ~250 obs ⇒ limited power),
    and a simple drawdown event study.

    Refuses to run on ``synthetic_fallback`` data.
    """
    sym = (ticker or "").strip().upper()
    now_iso = datetime.now(timezone.utc).isoformat()
    base: Dict[str, Any] = {
        "module": "screener_tier_c",
        "ticker": sym,
        "lookback_days": int(lookback_days),
        "computed_at": now_iso,
        "persistence_rolling_window": PERSISTENCE_ROLLING_WINDOW,
    }

    if not sym:
        return {
            **base,
            "status": "error",
            "reason": "empty_ticker",
            "relationship_strength": "no_data",
        }

    key = _cache_key(sym, lookback_days)
    if use_cache and key in _tier_c_cache:
        cached = dict(_tier_c_cache[key])
        cached["from_cache"] = True
        return cached

    # Extra history for embedding warmup beyond the evaluation window.
    fetch_days = int(lookback_days) + PERSISTENCE_ROLLING_WINDOW + 30
    fetched = fetch_basket_closes([sym], lookback_days=fetch_days, allow_fallback=True)

    if fetched["data_source"] == "synthetic_fallback":
        result = {
            **base,
            "status": "skipped_synthetic_data",
            "reason": "Tier C requires live market data; synthetic_fallback refused.",
            "data_source": fetched["data_source"],
            "relationship_strength": "no_data",
            "sample_size": 0,
        }
        return result

    if sym not in fetched["labels"]:
        return {
            **base,
            "status": "error",
            "reason": f"ticker {sym} not available in fetched data",
            "data_source": fetched["data_source"],
            "relationship_strength": "no_data",
            "sample_size": 0,
        }

    closes: pd.Series = fetched["closes"][sym].dropna()
    if len(closes) > lookback_days:
        closes = closes.iloc[-lookback_days:]

    log_returns = np.log(closes / closes.shift(1)).iloc[1:]
    realized_vol = _annualized_realized_vol(log_returns)

    deadline = time.monotonic() + TIER_C_TIMEOUT_S
    t0 = time.monotonic()
    entropy, timed_out = _rolling_h1_entropy(closes, deadline=deadline)
    elapsed_s = time.monotonic() - t0

    ent_aligned, vol_aligned = _align_series(entropy, realized_vol)
    sample_size = int(len(ent_aligned))

    pearson_r = pearson_p = spearman_r = spearman_p = None
    if sample_size >= 3:
        pr = stats.pearsonr(ent_aligned.to_numpy(), vol_aligned.to_numpy())
        sr = stats.spearmanr(ent_aligned.to_numpy(), vol_aligned.to_numpy())
        pearson_r, pearson_p = float(pr.statistic), float(pr.pvalue)
        spearman_r, spearman_p = float(sr.statistic), float(sr.pvalue)

    granger = _granger_tests(ent_aligned, vol_aligned)
    event_study = _event_study(entropy.reindex(closes.index), closes)

    relationship_strength = classify_relationship_strength(
        pearson_r,
        granger,
        has_data=True,
        sample_size=sample_size,
    )

    status = "ok"
    if timed_out:
        status = "timeout"

    result = {
        **base,
        "status": status,
        "data_source": fetched["data_source"],
        "elapsed_seconds": round(elapsed_s, 3),
        "timed_out": timed_out,
        "pearson": pearson_r,
        "pearson_p": pearson_p,
        "spearman": spearman_r,
        "spearman_p": spearman_p,
        "granger": granger,
        "event_study": event_study,
        "relationship_strength": relationship_strength,
        "sample_size": sample_size,
    }

    if use_cache and status == "ok":
        _tier_c_cache[key] = dict(result)

    assert result["relationship_strength"] in _VALID_RELATIONSHIP_STRENGTHS
    assert result["relationship_strength"] != "strong"

    return result
