"""
services.markov_engine
=======================
Gaussian Hidden Markov regime detection for the Quant Sandbox.

Public surface:
    fit_regime_hmm(returns, n_states, …)        → fitted FittedHMM dataclass
    detect_current_regime(close_series, …)      → CurrentRegimeReport
    regime_aware_gamma(base_gamma, regime, …)   → modulated risk aversion

Design choices:
    • Features = [daily log-return, 21d realized volatility].
    • Robust convergence: fit n_states with several random seeds; if every
      attempt diverges or returns NaN, fall back to a 1-state degenerate
      model so downstream code never crashes.
    • States are re-indexed by realized-volatility magnitude so that
      `state 0` always means LOW-vol and the last state ALWAYS means
      HIGH-vol. This stabilizes downstream regime-aware logic.
"""

from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from hmmlearn.hmm import GaussianHMM

logger = logging.getLogger("quant.markov")

# Suppress hmmlearn's verbose convergence warnings — we handle them ourselves.
warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", category=UserWarning, module="hmmlearn")

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class FittedHMM:
    """A successfully (or degenerately) fitted regime model."""

    n_states: int
    converged: bool
    means: np.ndarray             # shape (k, 2) — [mean_return, mean_vol]
    covars: np.ndarray            # shape (k, 2, 2) — per-state covariance
    transmat: np.ndarray          # shape (k, k)
    startprob: np.ndarray         # shape (k,)
    log_likelihood: float
    n_iter: int
    state_order: List[int]        # original index → re-indexed (vol ascending)
    feature_names: List[str] = field(default_factory=lambda: ["log_return", "realized_vol_21d"])
    fallback: bool = False
    # Per-state daily Sharpe-like score (annualized mean return / annualized vol)
    state_scores: List[float] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        # asdict can mishandle numpy → ensure native lists
        d["means"] = self.means.tolist()
        d["covars"] = self.covars.tolist()
        d["transmat"] = self.transmat.tolist()
        d["startprob"] = self.startprob.tolist()
        return d


@dataclass
class CurrentRegimeReport:
    """Output of `detect_current_regime`."""

    active_state: int
    state_label: str               # "low_vol" | "mid_vol" | "high_vol"
    posteriors: List[float]        # P(state | observation) at the last bar
    state_path: List[int]          # Viterbi path across the input window
    n_states: int
    transition_matrix: List[List[float]]
    active_state_mean_return: float
    active_state_volatility: float
    high_vol_state_index: int
    fitted: FittedHMM

    def to_dict(self) -> Dict[str, Any]:
        return {
            "active_state": int(self.active_state),
            "state_label": self.state_label,
            "posteriors": [float(p) for p in self.posteriors],
            "state_path": [int(s) for s in self.state_path],
            "n_states": int(self.n_states),
            "transition_matrix": [[float(x) for x in row] for row in self.transition_matrix],
            "active_state_mean_return": float(self.active_state_mean_return),
            "active_state_volatility": float(self.active_state_volatility),
            "high_vol_state_index": int(self.high_vol_state_index),
            "fitted": self.fitted.to_dict(),
        }


# ---------------------------------------------------------------------------
# Feature engineering
# ---------------------------------------------------------------------------

def _build_features(close: pd.Series, vol_window: int = 21) -> pd.DataFrame:
    """log-returns + rolling realized vol; drops the warm-up NaNs."""
    close = pd.Series(close).astype(float).dropna()
    if len(close) < vol_window + 10:
        raise ValueError(
            f"Need at least {vol_window + 10} closes for HMM features, got {len(close)}."
        )
    ret = np.log(close / close.shift(1))
    rv = ret.rolling(vol_window).std() * np.sqrt(252.0)
    feats = pd.concat({"log_return": ret, "realized_vol_21d": rv}, axis=1).dropna()
    if feats.empty:
        raise ValueError("Feature matrix degenerate after dropna.")
    return feats


def _reindex_by_volatility(model: GaussianHMM) -> List[int]:
    """
    Re-order states so that index 0 = lowest realized-vol mean and the last
    index = highest. Returns the permutation (old_index -> new_index).
    """
    mean_vol = model.means_[:, 1]
    order = np.argsort(mean_vol)  # ascending
    # Map old -> new: new_index[old_index]
    perm = np.empty_like(order)
    for new_i, old_i in enumerate(order):
        perm[old_i] = new_i
    return perm.tolist()


def _apply_perm(model: GaussianHMM, perm: List[int]):
    """Apply state permutation to model parameters in-place (sorted view)."""
    k = model.n_components
    inv = np.empty(k, dtype=int)
    for old_i, new_i in enumerate(perm):
        inv[new_i] = old_i
    means = model.means_[inv]
    covars = model.covars_[inv]
    transmat = model.transmat_[inv][:, inv]
    startprob = model.startprob_[inv]
    return means, covars, transmat, startprob, inv


# ---------------------------------------------------------------------------
# Fitter
# ---------------------------------------------------------------------------

def _fit_one(features: np.ndarray, n_states: int, *, n_iter: int = 200, seed: int) -> Tuple[Optional[GaussianHMM], bool]:
    model = GaussianHMM(
        n_components=n_states,
        covariance_type="full",
        n_iter=n_iter,
        tol=1e-3,
        random_state=int(seed),
        init_params="stmc",
    )
    # score() inside the try: a degenerate seed (covariance no longer PD
    # after a non-monotone EM) raises there and must only drop this seed,
    # not the whole refit. score() tolerates a near-singular covariance (it
    # retries Cholesky with min_covar) but the covars_ setter, which
    # _predict_with_fitted uses to rebuild the model, does not: re-assigning
    # covars_ runs that validation here, so such a seed is dropped as well.
    try:
        model.fit(features)
        ok = bool(np.isfinite(model.score(features)))
        model.covars_ = model.covars_
    except Exception as exc:
        logger.debug("[markov] fit failed seed=%s n=%s: %s", seed, n_states, exc)
        return None, False
    if not ok:
        return None, False
    return model, bool(model.monitor_.converged)


def _degenerate_hmm(features: np.ndarray) -> FittedHMM:
    """1-state fallback when no fit converges."""
    mean = features.mean(axis=0)
    cov = np.cov(features.T) if features.shape[0] > 1 else np.eye(features.shape[1]) * 1e-6
    cov = np.atleast_2d(cov)
    if cov.shape == ():
        cov = np.array([[float(cov)]])
    if cov.shape[0] != 2:
        cov = np.eye(2) * 1e-6
    score = (mean[0] * 252.0) / max(mean[1], 1e-6)
    return FittedHMM(
        n_states=1,
        converged=False,
        means=np.atleast_2d(mean),
        covars=np.atleast_3d(cov.reshape(1, 2, 2)),
        transmat=np.array([[1.0]]),
        startprob=np.array([1.0]),
        log_likelihood=float("nan"),
        n_iter=0,
        state_order=[0],
        fallback=True,
        state_scores=[float(score)],
    )


def fit_regime_hmm(
    close: pd.Series,
    *,
    n_states: int = 2,
    n_seeds: int = 6,
    vol_window: int = 21,
) -> Tuple[FittedHMM, pd.DataFrame]:
    """
    Fit a Gaussian HMM with `n_states` regimes on log-returns + realized vol.

    Returns (FittedHMM, feature_dataframe). The feature dataframe is returned
    so callers can reuse it for `predict`/`predict_proba` without recomputing.
    """
    if n_states < 1 or n_states > 4:
        raise ValueError("n_states must be in [1, 4].")

    features_df = _build_features(close, vol_window=vol_window)
    X = features_df.to_numpy(dtype=np.float64)

    if n_states == 1 or X.shape[0] < 60:
        return _degenerate_hmm(X), features_df

    best_model: Optional[GaussianHMM] = None
    best_score = -np.inf
    converged_any = False
    for seed in range(n_seeds):
        model, converged = _fit_one(X, n_states, seed=42 + seed * 31)
        if model is None:
            continue
        score = model.score(X)
        if score > best_score:
            best_model = model
            best_score = score
            converged_any = converged_any or converged

    if best_model is None:
        logger.warning("[markov] all n=%d seeds failed → fallback 1-state", n_states)
        return _degenerate_hmm(X), features_df

    perm = _reindex_by_volatility(best_model)
    means, covars, transmat, startprob, _ = _apply_perm(best_model, perm)

    # Sharpe-like score per state (annualized mean / annualized vol).
    daily_mean = means[:, 0]
    ann_vol = means[:, 1]
    scores = (daily_mean * 252.0) / np.where(ann_vol > 1e-6, ann_vol, 1e-6)

    fitted = FittedHMM(
        n_states=int(n_states),
        converged=bool(converged_any),
        means=means,
        covars=covars,
        transmat=transmat,
        startprob=startprob,
        log_likelihood=float(best_score),
        n_iter=int(best_model.monitor_.iter),
        state_order=list(range(n_states)),
        state_scores=[float(s) for s in scores],
    )
    return fitted, features_df


def _label_states(n_states: int) -> Dict[int, str]:
    if n_states == 1:
        return {0: "single"}
    if n_states == 2:
        return {0: "low_vol", 1: "high_vol"}
    if n_states == 3:
        return {0: "low_vol", 1: "mid_vol", 2: "high_vol"}
    # generic
    return {0: "low_vol", n_states - 1: "high_vol", **{i: f"mid_{i}" for i in range(1, n_states - 1)}}


# ---------------------------------------------------------------------------
# Public utilities
# ---------------------------------------------------------------------------

def _predict_with_fitted(fitted: FittedHMM, features_df: pd.DataFrame) -> Tuple[List[int], List[float]]:
    """
    Given a re-ordered FittedHMM, produce Viterbi state path + last-step
    posteriors over the supplied feature window.
    """
    X = features_df.to_numpy(dtype=np.float64)
    if fitted.n_states == 1 or fitted.fallback:
        return [0] * len(X), [1.0]

    # Reconstruct an hmmlearn model with the *already-reordered* params so
    # `decode`/`predict_proba` return labels in the canonical vol-ascending
    # ordering.
    model = GaussianHMM(
        n_components=fitted.n_states, covariance_type="full", init_params="",
    )
    model.startprob_ = fitted.startprob.copy()
    model.transmat_ = fitted.transmat.copy()
    model.means_ = fitted.means.copy()
    model.covars_ = fitted.covars.copy()
    model.n_features = X.shape[1]

    _, path = model.decode(X, algorithm="viterbi")
    post = model.predict_proba(X)
    return path.tolist(), post[-1].tolist()


def detect_current_regime(
    close: pd.Series,
    *,
    n_states: int = 2,
    vol_window: int = 21,
) -> CurrentRegimeReport:
    """End-to-end: fit + label the latest observation."""
    fitted, features_df = fit_regime_hmm(close, n_states=n_states, vol_window=vol_window)
    path, posteriors = _predict_with_fitted(fitted, features_df)

    active = int(path[-1]) if path else 0
    labels = _label_states(fitted.n_states)
    high_vol_index = fitted.n_states - 1

    mean_ret = float(fitted.means[active, 0])
    mean_vol = float(fitted.means[active, 1])

    return CurrentRegimeReport(
        active_state=active,
        state_label=labels[active],
        posteriors=posteriors,
        state_path=path,
        n_states=fitted.n_states,
        transition_matrix=fitted.transmat.tolist(),
        active_state_mean_return=mean_ret,
        active_state_volatility=mean_vol,
        high_vol_state_index=high_vol_index,
        fitted=fitted,
    )


def label_path(fitted: FittedHMM, features_df: pd.DataFrame) -> List[int]:
    """Convenience: Viterbi labels only (no posteriors)."""
    path, _ = _predict_with_fitted(fitted, features_df)
    return path


# ---------------------------------------------------------------------------
# Regime-aware HJB gamma scaler
# ---------------------------------------------------------------------------

# Multiplicative bump to gamma when the high-vol regime is active.
# A factor of 2.5 means the optimal Merton position shrinks ~2.5× → strongly
# defensive. Mid-vol uses 1.5×, low-vol uses 1.0× (no change).
DEFAULT_REGIME_GAMMA_MULTIPLIERS = {
    "low_vol": 1.0,
    "mid_vol": 1.5,
    "high_vol": 2.5,
    "single": 1.0,
}


def regime_aware_gamma(
    base_gamma: float,
    state_label: str,
    *,
    multipliers: Optional[Dict[str, float]] = None,
) -> float:
    """
    Modulate the HJB risk-aversion γ by the active regime label.

    γ' = γ_base × multiplier(state_label)
    """
    m = (multipliers or DEFAULT_REGIME_GAMMA_MULTIPLIERS).get(state_label, 1.0)
    return float(max(0.01, base_gamma * m))
