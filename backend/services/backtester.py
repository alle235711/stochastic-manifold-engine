"""
services.backtester
====================
STRICT WALK-FORWARD backtest sandbox.

Three strategies are compared over a common Out-Of-Sample window:

    1. BUY_AND_HOLD           — π=1 from the first OOS bar (benchmark)
    2. STATIC_HJB             — Merton-style optimal control with fixed γ
                                π* = clip(μ̂_t / (γ σ̂_t²), -1, 1)
    3. REGIME_AWARE_HJB       — same closed-form but γ_t = γ_base · m(ŝ_{t+1}),
                                where ŝ_{t+1} = argmax(π_t · P_t) is the
                                one-step-ahead state expectation under the
                                HMM transition matrix P_t fitted on the
                                rolling filtration 𝓕_t.

Strict filtration discipline
----------------------------
At every bar `t ≥ train_window`:
    • The HMM is refit every `refit_every` bars on log-returns observed in
      the window  [t − train_window + 1, t]  (filtration 𝓕_t).
    • The filtered posterior π_t = P(z_t | x_{1:t}) is read from the
      forward pass on this same window.
    • The expected state at t+1 is taken as
            π_{t+1} = π_t · P_t,    ŝ_{t+1} = argmax(π_{t+1})
      and the regime-aware γ multiplier is applied to size the position
      held from t to t+1.

No information beyond bar t is ever used to size the position held over
the (t, t+1] interval.

Wasserstein shift metric
------------------------
For every bar `t ≥ 2·wasserstein_window` we compute the 1-Wasserstein
distance between the empirical distributions of log-returns on the
adjacent windows
        Q = ret[t − 2W : t − W]    (older)
        P = ret[t − W     : t]    (newer)
For sorted 1-D samples of equal length n the closed form is exact:
        W_1(P, Q) = (1/n) Σ |x_(i) − y_(i)|
The series is normalized by the pooled standard deviation so the metric
is scale-free across tickers.

Friction
--------
Two additive cost components, both real and distinct — neither replaces the
other:
  1. Symmetric bid-ask spread of `bid_ask_bps` (default 5 bps = 0.05%) on
     every |Δπ| traded notional, charged on ANY position change however
     small (this is unchanged from the original frictionless-adjacent model).
  2. A flat `commission_per_trade_eur` (default 2.95 EUR) charged only when
     |Δπ| exceeds `rebalance_threshold` (default 0.01 = a 1%-of-notional
     position change) — i.e. only on what a retail trader would actually
     place as a discrete limit order, not on every sub-1% drift of the
     continuous Merton-optimal position.

KNOWN SIMPLIFICATION: EUR→USD currency conversion cost is NOT modeled. Every
ticker here is USD-denominated while a Fineco-style retail account is
EUR-denominated; each round-trip conversion typically costs another ~0.1-0.5%
on top of the above. This is omitted for now (estimating it well requires a
broker-specific FX schedule), not because it is negligible — treat total
modeled cost as a lower bound, not the full picture.

Metrics
-------
Total Return, Annualized Return (CAGR), Annualized Volatility,
Maximum Drawdown, Sharpe Ratio (rf=4%), Sortino Ratio (target=0). All
metrics are computed STRICTLY on the OOS portion of the equity curve.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

from services.markov_engine import (
    DEFAULT_REGIME_GAMMA_MULTIPLIERS,
    FittedHMM,
    _build_features,
    _predict_with_fitted,
    fit_regime_hmm,
    regime_aware_gamma,
)
from utils.peer_resolver import resolve_yahoo

logger = logging.getLogger("quant.backtester")

# ---------------------------------------------------------------------------
# Configuration constants
# ---------------------------------------------------------------------------

TRADING_DAYS_PER_YEAR = 252
DEFAULT_RISK_FREE_RATE = 0.04
DEFAULT_BID_ASK_BPS = 5.0
DEFAULT_GAMMA = 2.0
DEFAULT_DRIFT_VOL_WINDOW = 21
DEFAULT_TRAIN_WINDOW = 252
DEFAULT_REFIT_EVERY = 10
DEFAULT_WASSERSTEIN_WINDOW = 63
DEFAULT_N_REGIMES = 2
# Flat per-order commission, modeling a Fineco-style retail account (their
# published US-stock order fee is in this range for a small account; not
# precise to the cent, but an order of magnitude closer to reality than 0 EUR).
DEFAULT_COMMISSION_PER_TRADE_EUR = 2.95
# Minimum |Δπ| to count as an executed order (and incur the flat commission)
# rather than a sub-threshold drift. Matches the "rebalances >1% pi change"
# measure used to audit HUT's inflated 2025/2026 backtest result.
DEFAULT_REBALANCE_THRESHOLD = 0.01

STRATEGY_NAMES = ("buy_and_hold", "static_hjb", "regime_aware_hjb")
STRATEGY_LABELS = {
    "buy_and_hold": "Buy & Hold",
    "static_hjb": "Static HJB",
    "regime_aware_hjb": "Regime-Aware HJB",
}


# ---------------------------------------------------------------------------
# Data fetch
# ---------------------------------------------------------------------------

def _fetch_ticker_close(ticker: str, start_date: str, end_date: str) -> pd.Series:
    """Adjusted daily close between start_date and end_date (inclusive)."""
    sym = resolve_yahoo(ticker.strip().upper())
    df = yf.Ticker(sym).history(start=start_date, end=end_date, interval="1d", auto_adjust=True)
    if df is None or df.empty:
        raise ValueError(f"No price history for {ticker} between {start_date} and {end_date}.")
    close = df["Close"].dropna()
    close.index = pd.to_datetime(close.index).tz_localize(None)
    if len(close) < 60:
        raise ValueError(
            f"Insufficient history for {ticker}: only {len(close)} bars between "
            f"{start_date} and {end_date} (need ≥ 60)."
        )
    close.name = ticker.upper()
    return close


# ---------------------------------------------------------------------------
# Wasserstein distributional shift
# ---------------------------------------------------------------------------

def wasserstein_1d_sorted(p: np.ndarray, q: np.ndarray) -> float:
    """
    Exact 1-Wasserstein distance between two 1-D empirical distributions of
    equal length using the sorted-sample closed form:
            W_1(P, Q) = (1/n) Σ |x_(i) − y_(i)|
    """
    if len(p) == 0 or len(q) == 0:
        return float("nan")
    n = min(len(p), len(q))
    # Equal-length: if a caller passes unequal sizes, take the most-recent n
    # from each (caller's responsibility — we just enforce equality).
    p_sorted = np.sort(p[-n:])
    q_sorted = np.sort(q[-n:])
    return float(np.mean(np.abs(p_sorted - q_sorted)))


def _wasserstein_shift_series(log_ret: pd.Series, window: int) -> pd.Series:
    """
    Per-bar 1-Wasserstein distance between adjacent windows of log-returns,
    normalized by the pooled standard deviation so the metric is scale-free.

    For bar t < 2·window the value is NaN (insufficient history).
    """
    arr = log_ret.fillna(0.0).to_numpy(dtype=np.float64)
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < 2 * window + 1:
        return pd.Series(out, index=log_ret.index, name="wasserstein_shift")

    for t in range(2 * window, n):
        q = arr[t - 2 * window : t - window]
        p = arr[t - window : t]
        w = wasserstein_1d_sorted(p, q)
        pooled = np.concatenate([p, q])
        sigma = float(np.std(pooled, ddof=0))
        if sigma <= 1e-9:
            out[t] = 0.0
        else:
            out[t] = w / sigma
    return pd.Series(out, index=log_ret.index, name="wasserstein_shift")


# ---------------------------------------------------------------------------
# Policy: closed-form Merton-style HJB
# ---------------------------------------------------------------------------

def _rolling_estimates(
    log_returns: pd.Series, window: int = DEFAULT_DRIFT_VOL_WINDOW,
) -> Tuple[pd.Series, pd.Series]:
    """Annualized μ̂_t and σ̂_t from a rolling window of log-returns."""
    mu = log_returns.rolling(window).mean() * TRADING_DAYS_PER_YEAR
    sig = log_returns.rolling(window).std() * np.sqrt(TRADING_DAYS_PER_YEAR)
    return mu, sig


def _merton_position(
    mu: float, sigma: float, gamma: float, *, leverage_cap: float = 1.0,
) -> float:
    """Closed-form HJB-optimal Merton fraction π* = μ / (γ σ²), clipped."""
    if not (np.isfinite(mu) and np.isfinite(sigma)) or sigma <= 1e-8:
        return 0.0
    pi = mu / (max(gamma, 1e-3) * sigma * sigma)
    if not np.isfinite(pi):
        return 0.0
    return float(np.clip(pi, -leverage_cap, leverage_cap))


# ---------------------------------------------------------------------------
# Walk-forward HMM
# ---------------------------------------------------------------------------

def _state_labels(n_states: int) -> Dict[int, str]:
    if n_states == 1:
        return {0: "single"}
    if n_states == 2:
        return {0: "low_vol", 1: "high_vol"}
    if n_states == 3:
        return {0: "low_vol", 1: "mid_vol", 2: "high_vol"}
    return {0: "low_vol", n_states - 1: "high_vol", **{i: f"mid_{i}" for i in range(1, n_states - 1)}}


@dataclass
class WalkForwardOutput:
    """Per-bar diagnostics from the walk-forward HMM pass."""

    # Length == len(close). Values before `train_window` are sentinel (-1 / NaN).
    regime_path: np.ndarray            # filtered argmax ŝ_t  (int)
    next_state: np.ndarray             # one-step-ahead argmax ŝ_{t+1}  (int)
    next_posterior_high: np.ndarray    # P(ŝ_{t+1} == high_vol_state)  (float)
    n_refits: int
    last_fit: Optional[FittedHMM]
    high_vol_index: int
    state_labels: Dict[int, str]


def _walk_forward_hmm(
    close: pd.Series,
    *,
    train_window: int,
    refit_every: int,
    n_states: int,
) -> WalkForwardOutput:
    """
    Strict walk-forward HMM pass with rolling refit.

    For each bar t ≥ train_window:
        1. If (t − last_refit_bar) ≥ refit_every, refit the HMM on
           returns of the window [t − train_window + 1, t].
        2. Read the filtered posterior π_t at the last index of the
           window's feature matrix.
        3. Compute one-step-ahead π_{t+1} = π_t · P  and store argmax.
    """
    n = len(close)
    regime_path = np.full(n, -1, dtype=np.int64)
    next_state = np.full(n, -1, dtype=np.int64)
    next_post_high = np.full(n, np.nan, dtype=np.float64)

    last_fitted: Optional[FittedHMM] = None
    last_refit_idx = -10 ** 9
    n_refits = 0
    high_vol_index = max(n_states - 1, 0)
    labels = _state_labels(n_states)

    for t in range(train_window, n):
        need_refit = last_fitted is None or (t - last_refit_idx) >= refit_every
        window_close = close.iloc[t - train_window + 1 : t + 1]

        if need_refit:
            try:
                fitted, _ = fit_regime_hmm(window_close, n_states=n_states)
                last_fitted = fitted
                last_refit_idx = t
                n_refits += 1
                high_vol_index = max(fitted.n_states - 1, 0)
                labels = _state_labels(fitted.n_states)
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("[backtester] HMM refit failed at bar %s: %s", t, exc)
                if last_fitted is None:
                    continue

        # Filtered posterior at t via forward pass on the current window.
        try:
            feats = _build_features(window_close)
            path, last_post = _predict_with_fitted(last_fitted, feats)
        except Exception:
            continue

        if not path:
            continue
        s_t = int(path[-1])
        regime_path[t] = s_t

        # One-step-ahead expectation under the transition matrix.
        post_t = np.asarray(last_post, dtype=np.float64)
        if post_t.ndim == 0 or post_t.size == 1:
            # Degenerate 1-state model: next state is just s_t.
            next_state[t] = s_t
            next_post_high[t] = 1.0 if s_t == high_vol_index else 0.0
        else:
            P = last_fitted.transmat
            next_proba = post_t @ P
            next_state[t] = int(np.argmax(next_proba))
            if 0 <= high_vol_index < next_proba.size:
                next_post_high[t] = float(next_proba[high_vol_index])

    return WalkForwardOutput(
        regime_path=regime_path,
        next_state=next_state,
        next_posterior_high=next_post_high,
        n_refits=n_refits,
        last_fit=last_fitted,
        high_vol_index=high_vol_index,
        state_labels=labels,
    )


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def _apply_friction(prev_pi: float, new_pi: float, bid_ask_bps: float) -> float:
    return abs(new_pi - prev_pi) * (bid_ask_bps / 10_000.0)


def _max_drawdown(equity: np.ndarray) -> Dict[str, float]:
    if equity.size == 0:
        return {"mdd": 0.0, "trough_index": 0, "peak_index": 0}
    running_max = np.maximum.accumulate(equity)
    dd = equity / running_max - 1.0
    trough = int(np.argmin(dd))
    peak = int(np.argmax(equity[: trough + 1])) if trough > 0 else 0
    return {"mdd": float(dd[trough]), "trough_index": trough, "peak_index": peak}


def _metrics(equity: np.ndarray, rf: float) -> Dict[str, float]:
    if equity.size < 2:
        return {
            "cagr": 0.0, "annualized_vol": 0.0, "sharpe": 0.0, "sortino": 0.0,
            "max_drawdown": 0.0, "total_return": 0.0,
            "max_drawdown_peak_index": 0, "max_drawdown_trough_index": 0,
        }
    n = len(equity)
    years = max(n / TRADING_DAYS_PER_YEAR, 1e-6)
    total_ret = float(equity[-1] / equity[0] - 1.0)
    cagr = float((equity[-1] / equity[0]) ** (1.0 / years) - 1.0)
    daily_pct = np.diff(equity) / equity[:-1]
    ann_vol = float(daily_pct.std(ddof=0) * np.sqrt(TRADING_DAYS_PER_YEAR))
    rf_daily = (1.0 + rf) ** (1.0 / TRADING_DAYS_PER_YEAR) - 1.0
    excess = daily_pct - rf_daily
    sharpe = float(excess.mean() / max(excess.std(ddof=0), 1e-9) * np.sqrt(TRADING_DAYS_PER_YEAR)) if excess.size else 0.0
    downside = daily_pct[daily_pct < 0]
    downside_dev = downside.std(ddof=0) if downside.size else 0.0
    sortino = float(
        (daily_pct.mean() - rf_daily) / max(downside_dev, 1e-9) * np.sqrt(TRADING_DAYS_PER_YEAR)
    ) if daily_pct.size else 0.0
    mdd = _max_drawdown(equity)
    return {
        "total_return": total_ret,
        "cagr": cagr,
        "annualized_vol": ann_vol,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": mdd["mdd"],
        "max_drawdown_trough_index": mdd["trough_index"],
        "max_drawdown_peak_index": mdd["peak_index"],
    }


# Thresholds for return_concentration_flag, on the % of total log-return
# contributed by the best 5 days. Indicative, not derived from a formal
# study — chosen so that HUT's audited 138% top-5 share (driven almost
# entirely by 3-5 days riding a single ~600% price rally) lands HIGH, while
# a more typical diversified-skill profile (no single handful of days
# dominating) lands LOW.
CONCENTRATION_LOW_THRESHOLD = 40.0
CONCENTRATION_HIGH_THRESHOLD = 70.0


def _return_concentration(equity: np.ndarray) -> Dict[str, Any]:
    """
    How much of the total log-return is owed to the single best, top-3, and
    top-5 days. A backtest's headline return can look like systematic skill
    while actually being 1-2 lucky days riding a single large price move
    (see the HUT audit this metric was added in response to: the +82-95%
    historical return turned out to be 96% explained by 3 days out of 249).

    `return_concentration_flag` is only meaningful when the total log-return
    is positive (the question is "how much of THIS gain is concentrated");
    for a non-positive total there is no gain to explain away, and dividing
    by a negative/near-zero total can sign-flip the percentages, so the flag
    is "N/A" rather than a misleading LOW/MODERATE/HIGH label in that case.
    """
    if equity.size < 6:
        return {
            "top1_pct_of_return": None,
            "top3_pct_of_return": None,
            "top5_pct_of_return": None,
            "return_concentration_flag": "N/A",
        }
    daily_pct = np.diff(equity) / equity[:-1]
    log_ret = np.log1p(daily_pct)
    total_log = float(log_ret.sum())
    sorted_log = np.sort(log_ret)[::-1]

    def _pct(k: int) -> Optional[float]:
        if total_log <= 0:
            return None
        return float(sorted_log[:k].sum() / total_log * 100.0)

    top1, top3, top5 = _pct(1), _pct(3), _pct(5)
    if top5 is None:
        flag = "N/A"
    elif top5 < CONCENTRATION_LOW_THRESHOLD:
        flag = "LOW"
    elif top5 <= CONCENTRATION_HIGH_THRESHOLD:
        flag = "MODERATE"
    else:
        flag = "HIGH"

    return {
        "top1_pct_of_return": top1,
        "top3_pct_of_return": top3,
        "top5_pct_of_return": top5,
        "return_concentration_flag": flag,
    }


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------

@dataclass
class BacktestResult:
    ticker: str
    start_date: str
    end_date: str
    initial_capital: float
    n_bars: int
    n_oos_bars: int
    train_window: int
    refit_every: int
    wasserstein_window: int
    bid_ask_bps: float
    commission_per_trade_eur: float
    rebalance_threshold: float
    base_gamma: float
    risk_free_rate: float
    regimes: Dict[str, Any]
    strategies: Dict[str, Any]
    wasserstein: Dict[str, Any]
    dates: List[str] = field(default_factory=list)


def run_backtest(
    *,
    ticker: str,
    start_date: str,
    end_date: str,
    initial_capital: float = 1000.0,
    base_gamma: float = DEFAULT_GAMMA,
    bid_ask_bps: float = DEFAULT_BID_ASK_BPS,
    commission_per_trade_eur: float = DEFAULT_COMMISSION_PER_TRADE_EUR,
    rebalance_threshold: float = DEFAULT_REBALANCE_THRESHOLD,
    n_regimes: int = DEFAULT_N_REGIMES,
    drift_vol_window: int = DEFAULT_DRIFT_VOL_WINDOW,
    train_window: int = DEFAULT_TRAIN_WINDOW,
    refit_every: int = DEFAULT_REFIT_EVERY,
    wasserstein_window: int = DEFAULT_WASSERSTEIN_WINDOW,
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    regime_multipliers: Optional[Dict[str, float]] = None,
    close_override: Optional[pd.Series] = None,
) -> BacktestResult:
    """
    Strict walk-forward backtest. All positions are sized using information
    in 𝓕_t and held over the (t, t+1] interval. Returned equity curves are
    fully OOS (zeroed prior to bar `train_window`, then walked forward).
    """
    if initial_capital <= 0:
        raise ValueError("initial_capital must be positive.")

    close = (
        close_override.dropna() if close_override is not None
        else _fetch_ticker_close(ticker, start_date, end_date)
    )
    if len(close) < train_window + 60:
        raise ValueError(
            f"Need ≥ {train_window + 60} bars to backtest "
            f"({train_window} for HMM training + 60 for OOS evaluation); got {len(close)}."
        )

    n = len(close)
    log_ret = np.log(close / close.shift(1)).fillna(0.0)
    simple_ret = close.pct_change().fillna(0.0).to_numpy()
    mu_hat, sigma_hat = _rolling_estimates(log_ret, window=drift_vol_window)
    dates = [d.date().isoformat() for d in close.index]

    # --- Walk-forward HMM ----------------------------------------------------
    wf = _walk_forward_hmm(
        close,
        train_window=train_window,
        refit_every=refit_every,
        n_states=n_regimes,
    )
    state_labels = wf.state_labels
    high_vol_index = wf.high_vol_index

    # --- Wasserstein shift series -------------------------------------------
    w_series = _wasserstein_shift_series(log_ret, window=wasserstein_window)

    # --- Position sizing ----------------------------------------------------
    positions = {name: np.zeros(n) for name in STRATEGY_NAMES}
    oos_first = train_window  # first bar at which any strategy holds a position

    for t in range(n):
        if t < oos_first:
            for name in STRATEGY_NAMES:
                positions[name][t] = 0.0
            continue

        # Forward-looking sizing uses 𝓕_t information only.
        mu_t = mu_hat.iloc[t] if t < len(mu_hat) else np.nan
        sig_t = sigma_hat.iloc[t] if t < len(sigma_hat) else np.nan

        positions["buy_and_hold"][t] = 1.0
        positions["static_hjb"][t] = _merton_position(mu_t, sig_t, base_gamma)

        # Regime-aware: use the one-step-ahead expected state ŝ_{t+1}.
        s_next = int(wf.next_state[t]) if wf.next_state[t] >= 0 else 0
        gamma_t = regime_aware_gamma(
            base_gamma, state_labels.get(s_next, "low_vol"), multipliers=regime_multipliers,
        )
        positions["regime_aware_hjb"][t] = _merton_position(mu_t, sig_t, gamma_t)

    # --- Equity walk --------------------------------------------------------
    series: Dict[str, Dict[str, Any]] = {}
    for name in STRATEGY_NAMES:
        eq = np.full(n, float(initial_capital))
        prev_pi = 0.0
        bid_ask_cost_eur = 0.0
        commission_eur = 0.0
        n_trades = 0
        for i in range(1, n):
            pi_held = positions[name][i - 1]
            d_pi = abs(pi_held - prev_pi)
            bid_ask_cost_frac = _apply_friction(prev_pi, pi_held, bid_ask_bps)
            is_trade = d_pi > rebalance_threshold
            commission_frac = (commission_per_trade_eur / eq[i - 1]) if is_trade else 0.0
            cost_frac = bid_ask_cost_frac + commission_frac
            r_i = simple_ret[i]
            eq_prev = eq[i - 1]
            eq[i] = max(eq_prev * (1.0 + pi_held * r_i - cost_frac), 1e-6)
            bid_ask_cost_eur += bid_ask_cost_frac * eq_prev
            if is_trade:
                commission_eur += commission_per_trade_eur
                n_trades += 1
            prev_pi = pi_held
        oos_eq = eq[oos_first:]
        # Rebase OOS equity so it starts at `initial_capital` at the OOS start.
        # The same scale factor is applied to the EUR cost totals so they stay
        # consistent with the (possibly rebased) equity curve they were drawn
        # from — in practice scale ≈ 1.0 since all strategies hold pi=0 (no
        # cost) during the pre-OOS warmup.
        scale = 1.0
        if oos_eq.size > 0 and oos_eq[0] > 0:
            scale = float(initial_capital) / float(oos_eq[0])
            oos_eq = oos_eq * scale
        series[name] = {
            "name": name,
            "label": STRATEGY_LABELS[name],
            "equity": [float(x) for x in oos_eq],
            "position": [float(x) for x in positions[name][oos_first:]],
            "metrics": _metrics(oos_eq, risk_free_rate),
            "costs": {
                "bid_ask_cost_eur": float(bid_ask_cost_eur * scale),
                "commission_eur": float(commission_eur * scale),
                "total_cost_eur": float((bid_ask_cost_eur + commission_eur) * scale),
                "n_trades": int(n_trades),
            },
        }
        # buy_and_hold is, by definition, "the whole period" — concentration
        # is only a meaningful question for the two active policies, whose
        # apparent edge can hide in a handful of days (see _return_concentration).
        if name != "buy_and_hold":
            series[name]["concentration"] = _return_concentration(oos_eq)

    # --- Regimes payload ----------------------------------------------------
    n_oos = max(n - oos_first, 0)
    regime_path_oos = wf.regime_path[oos_first:].tolist()
    high_vol_days = int(sum(1 for s in regime_path_oos if s == high_vol_index))
    transition_matrix: List[List[float]] = []
    if wf.last_fit is not None:
        transition_matrix = wf.last_fit.transmat.tolist()
    state_means = wf.last_fit.means.tolist() if wf.last_fit is not None else []
    state_scores = wf.last_fit.state_scores if wf.last_fit is not None else []

    regimes_payload = {
        "n_states": int(n_regimes if wf.last_fit is None else wf.last_fit.n_states),
        "labels": state_labels,
        "high_vol_state_index": int(high_vol_index),
        "transition_matrix_latest": transition_matrix,
        "state_means_latest": state_means,
        "state_scores_latest": state_scores,
        "n_refits": int(wf.n_refits),
        "refit_every": int(refit_every),
        "train_window": int(train_window),
        "high_vol_days": high_vol_days,
        "high_vol_fraction": float(high_vol_days / max(n_oos, 1)),
        "regime_path": regime_path_oos,
        "next_state": wf.next_state[oos_first:].tolist(),
        "next_posterior_high": [
            None if not np.isfinite(x) else float(x)
            for x in wf.next_posterior_high[oos_first:].tolist()
        ],
        "regime_multipliers": regime_multipliers or DEFAULT_REGIME_GAMMA_MULTIPLIERS,
        "converged": bool(wf.last_fit.converged) if wf.last_fit is not None else False,
        "fallback": bool(wf.last_fit.fallback) if wf.last_fit is not None else True,
    }

    # --- Wasserstein payload ------------------------------------------------
    w_arr = w_series.to_numpy()[oos_first:]
    finite = w_arr[np.isfinite(w_arr)]
    wasserstein_payload = {
        "window": int(wasserstein_window),
        "series": [None if not np.isfinite(x) else float(x) for x in w_arr.tolist()],
        "max": float(finite.max()) if finite.size else None,
        "mean": float(finite.mean()) if finite.size else None,
        "p95": float(np.percentile(finite, 95)) if finite.size else None,
        "n_finite": int(finite.size),
    }

    return BacktestResult(
        ticker=ticker.upper(),
        start_date=str(close.index[oos_first].date()) if n_oos > 0 else dates[0],
        end_date=str(close.index[-1].date()),
        initial_capital=float(initial_capital),
        n_bars=int(n),
        n_oos_bars=int(n_oos),
        train_window=int(train_window),
        refit_every=int(refit_every),
        wasserstein_window=int(wasserstein_window),
        bid_ask_bps=float(bid_ask_bps),
        commission_per_trade_eur=float(commission_per_trade_eur),
        rebalance_threshold=float(rebalance_threshold),
        base_gamma=float(base_gamma),
        risk_free_rate=float(risk_free_rate),
        regimes=regimes_payload,
        strategies=series,
        wasserstein=wasserstein_payload,
        dates=dates[oos_first:],
    )


def result_to_payload(result: BacktestResult) -> Dict[str, Any]:
    return {
        "ticker": result.ticker,
        "start_date": result.start_date,
        "end_date": result.end_date,
        "initial_capital": result.initial_capital,
        "n_bars": result.n_bars,
        "n_oos_bars": result.n_oos_bars,
        "train_window": result.train_window,
        "refit_every": result.refit_every,
        "wasserstein_window": result.wasserstein_window,
        "bid_ask_bps": result.bid_ask_bps,
        "commission_per_trade_eur": result.commission_per_trade_eur,
        "rebalance_threshold": result.rebalance_threshold,
        "fx_conversion_cost": "not modeled (known simplification, see module docstring)",
        "base_gamma": result.base_gamma,
        "risk_free_rate": result.risk_free_rate,
        "dates": result.dates,
        "regimes": result.regimes,
        "strategies": result.strategies,
        "wasserstein": result.wasserstein,
        "oos": True,
    }
