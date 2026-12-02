"""
crypto/hlb/features.py — causal per-bar features on a Panel (pure).

Every array is (n_coins, n_bars) and its value at bar b uses only bars <= b (known at the bar close T_b):

  logret      ln(C_b / C_prev) with C_prev the last valid close before b (a gap of empty bars is one return)
  sigma       EWMA volatility of logret, half-life `hl` bars, seeded by the mean of the first `seed` squared returns;
              NaN until `seed` returns exist; floored at `floor`
  notional    v * c (0 where the bar is missing)
  adv         daily-equivalent notional = (bars per day) * rolling median over `adv_bars` bars of notional
  age         number of bars since the coin's first valid bar
  eligible    age >= min_age, adv >= min_adv, close and sigma valid at b
  tier        0 = small, 1 = mid, 2 = large: cross-sectional terciles of adv among eligible coins at bar b
  beta        rolling OLS beta of logret on a reference coin (BTC) over `beta_bars` bars (both valid)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from crypto.hlb.grid import INTERVAL_MS, Panel

DAY_MS = 86_400_000


@dataclass
class Features:
    logret: np.ndarray
    sigma: np.ndarray
    notional: np.ndarray
    adv: np.ndarray
    age: np.ndarray
    eligible: np.ndarray
    tier: np.ndarray
    params: dict


def log_returns(c: np.ndarray) -> np.ndarray:
    """ln(C_b / last valid C before b); NaN where C_b is NaN or no earlier valid close exists."""
    n_c, n_b = c.shape
    out = np.full(c.shape, np.nan)
    last = np.full(n_c, np.nan)
    for b in range(n_b):
        cb = c[:, b]
        ok = np.isfinite(cb) & np.isfinite(last)
        out[ok, b] = np.log(cb[ok] / last[ok])
        upd = np.isfinite(cb)
        last[upd] = cb[upd]
    return out


def ewma_sigma(r: np.ndarray, hl: float = 30.0, seed: int = 30, floor: float = 0.002) -> np.ndarray:
    """Causal EWMA of r^2 (only valid returns update the state). sigma[:, b] includes r[:, b]."""
    lam = 0.5 ** (1.0 / hl)
    n_c, n_b = r.shape
    out = np.full(r.shape, np.nan)
    var = np.full(n_c, np.nan)
    cnt = np.zeros(n_c, dtype=np.int64)
    acc = np.zeros(n_c)
    for b in range(n_b):
        rb = r[:, b]
        ok = np.isfinite(rb)
        sq = np.where(ok, rb * rb, 0.0)
        seeding = ok & (cnt < seed)
        acc[seeding] += sq[seeding]
        cnt[ok] += 1
        just = ok & (cnt == seed)
        var[just] = acc[just] / seed
        upd = ok & (cnt > seed)
        var[upd] = lam * var[upd] + (1.0 - lam) * sq[upd]
        out[:, b] = np.where(cnt >= seed, np.sqrt(var), np.nan)
    return np.where(np.isfinite(out), np.maximum(out, floor), np.nan)


def rolling_median_rows(x: np.ndarray, window: int) -> np.ndarray:
    """Causal rolling median along bars (window ending at b, min_periods = window)."""
    df = pd.DataFrame(x.T)
    return df.rolling(window, min_periods=window).median().to_numpy().T


def bar_age(c: np.ndarray) -> np.ndarray:
    valid = np.isfinite(c)
    first = np.where(valid.any(axis=1), valid.argmax(axis=1), c.shape[1])
    idx = np.arange(c.shape[1])[None, :]
    return np.where(idx >= first[:, None], idx - first[:, None], -1)


def terciles(adv: np.ndarray, eligible: np.ndarray) -> np.ndarray:
    """Per bar, rank eligible coins by adv into terciles 0/1/2 (ties by order); -1 if not eligible."""
    out = np.full(adv.shape, -1, dtype=np.int64)
    for b in range(adv.shape[1]):
        e = np.flatnonzero(eligible[:, b])
        if e.size == 0:
            continue
        order = e[np.argsort(adv[e, b], kind="stable")]
        ranks = np.empty(order.size, dtype=np.int64)
        ranks[np.arange(order.size)] = np.arange(order.size)
        out[order, b] = np.minimum((3 * ranks) // order.size, 2)
    return out


def compute(p: Panel, *, hl: float = 30.0, seed: int = 30, floor: float = 0.002, adv_days: int = 30,
            min_age_days: int = 30, min_adv: float = 200_000.0) -> Features:
    bars_per_day = DAY_MS // INTERVAL_MS[p.interval]
    r = log_returns(p.c)
    sig = ewma_sigma(r, hl=hl, seed=seed, floor=floor)
    notional = np.where(np.isfinite(p.c), p.v * p.c, 0.0)
    adv_bars = adv_days * bars_per_day
    adv = bars_per_day * rolling_median_rows(notional, adv_bars)
    age = bar_age(p.c)
    eligible = ((age >= min_age_days * bars_per_day) & np.isfinite(p.c) & np.isfinite(sig)
                & (np.nan_to_num(adv) >= min_adv))
    tier = terciles(np.nan_to_num(adv), eligible)
    return Features(r, sig, notional, adv, age, eligible, tier,
                    dict(hl=hl, seed=seed, floor=floor, adv_days=adv_days, min_age_days=min_age_days,
                         min_adv=min_adv, bars_per_day=int(bars_per_day)))


def rolling_beta(r: np.ndarray, ref: np.ndarray, window: int) -> np.ndarray:
    """Causal rolling OLS beta of each row of r on ref (bars where both are valid), min `window`//2 pairs."""
    n_c, n_b = r.shape
    out = np.full(r.shape, np.nan)
    ref2 = np.broadcast_to(ref, r.shape)
    ok = np.isfinite(r) & np.isfinite(ref2)
    x = np.where(ok, ref2, 0.0)
    y = np.where(ok, r, 0.0)
    cs = lambda a: np.concatenate([np.zeros((n_c, 1)), np.cumsum(a, axis=1)], axis=1)  # noqa: E731
    sn, sx, sy, sxx, sxy = cs(ok.astype(float)), cs(x), cs(y), cs(x * x), cs(x * y)
    lo = np.maximum(np.arange(n_b) + 1 - window, 0)
    hi = np.arange(n_b) + 1
    n = sn[:, hi] - sn[:, lo]
    mx = (sx[:, hi] - sx[:, lo]) / np.maximum(n, 1)
    my = (sy[:, hi] - sy[:, lo]) / np.maximum(n, 1)
    cxx = (sxx[:, hi] - sxx[:, lo]) / np.maximum(n, 1) - mx * mx
    cxy = (sxy[:, hi] - sxy[:, lo]) / np.maximum(n, 1) - mx * my
    with np.errstate(divide="ignore", invalid="ignore"):
        beta = cxy / cxx
    out[:] = np.where((n >= window // 2) & (cxx > 0), beta, np.nan)
    return out


def shift_bars(x: np.ndarray, k: int, fill=np.nan) -> np.ndarray:
    """x delayed by k bars (k > 0: value at b is x[b-k]) — used by the look-ahead tests."""
    out = np.full(x.shape, fill, dtype=x.dtype if np.issubdtype(x.dtype, np.floating) else np.float64)
    if k > 0:
        out[:, k:] = x[:, :-k]
    elif k < 0:
        out[:, :k] = x[:, -k:]
    else:
        out[:] = x
    return out


def ref_series(p: Panel, f: Features, coin: str = "BTC") -> Optional[np.ndarray]:
    if coin not in p.coins:
        return None
    i = p.coin_index(coin)
    return f.logret[i], f.sigma[i]
