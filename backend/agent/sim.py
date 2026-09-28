"""
agent/sim.py — synthetic market and cheap, deterministic stand-ins of the
model payloads, for the cycle simulations in the tests and the CI smoke
replay (the real models are the default everywhere else).
================================================================================
SyntheticMarket: factor-model log-returns with an intraday range, positive
volumes, business-day index, plus an EURUSD series (with weekend bars, as
yfinance returns them). FakeModels returns payloads with the keys the
Compiler reads: rough volatility (trailing H_ret/H_vol, regimes), quantum
dynamics (no crossings unless asked), metric graph (star graph whose
eigenfunctions and spectrum give a well-defined log-ratio k = 3).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from agent.providers import FrameProvider


def synthetic_frames(symbols: Sequence[str], n_days: int = 560,
                     start: str = "2023-01-02", seed: int = 7,
                     crash_at: int = -1, crash_size: float = 0.0,
                     crash_len: int = 1):
    """{symbol: OHLCV frame} on business days + EURUSD close series."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=n_days)
    n = len(symbols)
    beta = rng.uniform(0.6, 1.4, n)
    mkt = rng.normal(0.0003, 0.011, n_days)
    if crash_at >= 0:
        mkt[crash_at:crash_at + crash_len] -= crash_size
    ret = beta * mkt[:, None] + rng.normal(0, 0.012, (n_days, n))
    close = (50 + 150 * rng.random(n)) * np.exp(np.cumsum(ret, axis=0))
    opens = np.vstack([close[:1], close[:-1]]) * np.exp(
        rng.normal(0, 0.003, (n_days, n)))
    rng_hl = np.abs(rng.normal(0.008, 0.003, (n_days, n)))
    high = np.maximum(opens, close) * (1 + rng_hl)
    low = np.minimum(opens, close) * (1 - rng_hl)
    vol = rng.uniform(1e6, 2e7, (n_days, n))
    frames = {s: pd.DataFrame({"Open": opens[:, i], "High": high[:, i],
                               "Low": low[:, i], "Close": close[:, i],
                               "Volume": vol[:, i]}, index=idx)
              for i, s in enumerate(symbols)}
    fx_idx = pd.date_range(idx[0], idx[-1], freq="D")
    fx = pd.Series(1.10 + 0.02 * np.sin(np.arange(fx_idx.size) / 30.0),
                   index=fx_idx)
    return frames, fx


def synthetic_provider(symbols: Sequence[str], **kw) -> FrameProvider:
    frames, fx = synthetic_frames(symbols, **kw)
    return FrameProvider(frames, fx)


class FakeModels:
    """Deterministic payloads shaped like the real models' outputs."""

    def __init__(self, crossings: bool = False):
        self.crossings = crossings
        self.calls = {"rough": 0, "qd": 0, "graph": 0}

    def rough(self, df: pd.DataFrame, params: Dict[str, Any],
              ticker: Optional[str] = None):
        """Causal per-day series (as the real model's trailing ones)."""
        self.calls["rough"] += 1
        n = len(df)
        r = np.diff(np.log(df["Close"].to_numpy()))
        h: List[Optional[float]] = [None] * n
        se: List[Optional[float]] = [None] * n
        if r.size >= 21:
            sums = np.lib.stride_tricks.sliding_window_view(r, 21).sum(axis=1)
            for j, s in enumerate(sums):             # returns j..j+20
                h[j + 21] = 0.5 + 0.2 * float(np.tanh(s * 5))
                se[j + 21] = 0.055
        return {"status": "ok", "n_days": n,
                "H_ret": {"trailing": {"H": h, "se": se}},
                "H_vol": {"trailing": {"snr": [0.8] * n,
                                       "identifiable": [True] * n}},
                "diagnostics": {"sigma_eps": 0.3},
                "regimes": {"H_vol": {"state": [0] * n},
                            "H_ret": {"state": [0] * n}}}

    def qd(self, r, h, lo, c, labels, params):
        self.calls["qd"] += 1
        n_v = len(labels)
        recs = []
        if self.crossings:
            u = np.zeros(n_v)
            u[0] = 1.0
            recs = [{"index": r.shape[0] - 253, "pair": [0, 1],
                     "P_hat": 0.6, "P_LZ": 0.5, "u_k": u.tolist(),
                     "u_k1": np.roll(u, 1).tolist()}]
        return {"status": "ok",
                "meta": {"T_dyn": r.shape[0] - 252,
                         "vertex_members": [[t] for t in labels]},
                "adiabatic": {"near_crossings_by_pair": recs,
                              "ground_fidelity": [0.8]}}

    def graph(self, r, h, lo, c, labels, params):
        self.calls["graph"] += 1
        n = len(labels)
        corr = np.corrcoef(np.asarray(r).T)
        rho = float(corr[np.triu_indices(n, 1)].mean())
        spectrum = [0.0, 0.1 + rho, 0.25 + rho, 1.2, 1.5, 1.8]
        edges = [{"u": 0, "v": i, "length": 0.7, "is_tree": True}
                 for i in range(1, n)]
        group = np.arange(n) % 3
        modes: List[Dict[str, Any]] = []
        for j in range(6):
            vals = np.ones(n) / np.sqrt(n) if j == 0 else \
                np.cos(np.pi * j * (group + 0.5) / 3) + 0.01 * np.arange(n)
            modes.append({"index": j + 1,
                          "arcs": [[float(vals[0]), float(vals[i])]
                                   for i in range(1, n)]})
        return {"status": "ok", "spectrum": {"extrapolated": spectrum},
                "graph": {"n_vertices": n, "edges": edges,
                          "vertex_members": [[t] for t in labels]},
                "eigenfunction_samples": modes}


# ── v2: synthetic 60-minute bars with a known U-shaped profile ───────────
U_PROFILE = (0.30, 0.11, 0.08, 0.07, 0.08, 0.12, 0.24)


def synthetic_intraday(n_tickers: int = 100, n_days: int = 500,
                       warmup: int = 63, profile=U_PROFILE, seed: int = 11,
                       sigma_range=(0.01, 0.03)):
    """Driftless GBM on K = 7 bars per session, bar 1 with the overnight gap.

    Returns (closes (D, N, K), prev_close (D, N), sigma1 (D, N), dates,
    sigma_true (N,), v_true (K,)) for the D = n_days sessions after a
    `warmup` of sessions used to estimate sigma_hat_1 (sd, ddof 1, of the
    last 63 close-to-close log-returns known before each session).
    """
    rng = np.random.default_rng(seed)
    v = np.asarray(profile, dtype=float)
    v = v / v.sum()
    sig = rng.uniform(*sigma_range, n_tickers)
    total = n_days + warmup
    eps = rng.standard_normal((total, n_tickers, v.size))
    r = eps * sig[None, :, None] * np.sqrt(v)[None, None, :]
    daily = r.sum(axis=-1)                               # (T, N)
    log_c = np.log(100.0) + np.concatenate(
        [np.zeros((1, n_tickers)), np.cumsum(daily, axis=0)])
    prev = log_c[:-1]                                    # C_{d-1}
    bars = prev[..., None] + np.cumsum(r, axis=-1)
    s1 = np.full((total, n_tickers), np.nan)
    for d in range(warmup, total):
        s1[d] = np.std(daily[d - 63:d], axis=0, ddof=1)
    dates = [str(x.date()) for x in pd.bdate_range("2023-01-02",
                                                   periods=total)]
    sl = slice(warmup, total)
    return (np.exp(bars[sl]), np.exp(prev[sl]), s1[sl], dates[sl], sig, v)
