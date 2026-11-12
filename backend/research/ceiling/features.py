"""
From bars to observations and labels, per family (pure numpy/scipy, no I/O).

Timing (the only rule that matters for look-ahead): an observation X_t is built from bars <= t, i.e. from information
available at the END of bar t. The label is the return of the NEXT bar, y_t = log(mid_end[t+1] / mid_end[t]).

The label is STANDARDISED by a causal volatility: y*_t = y_t / sigma_t with sigma_t^2 an EWMA of the squared returns of
bars <= t (half-life `ewma_halflife_bars`). Why: information about the SCALE of the next return cannot be monetised
(CEILING_THEORY Prop. 4.3); and for a strategy that uses X (and therefore sigma_t) y -> y/sigma_t is a deterministic
function of (y, X), so the information ceiling of Thm 4.2 / Cor. 5.1 holds for y* (the costs enter as c/sigma_t, the
exclusion by information does not depend on them). The raw volatility of the period (for the Gaussian-form ceiling)
is measured separately by the caller.

Families (<= 5 features each; `all` is their union):
    price       z_0, z_1, z_2 (last three returns / sigma), S_4 (sum of the last four / (2 sigma)), log sigma
    book        imb_end, imb_tw, micro_end / sigma, log half-spread, imb_end − imb_tw
    flow        signed-flow imbalance of bars t, t−1, t−2 ((buy − sell)/(buy + sell)), log(1 + n_trades), log volume
                relative to its EWMA
    funding     funding rate, premium (mark − index)/index, funding rate change over 24 bars
    underlying  basis deviation / sigma, underlying return / sigma, own return / sigma, difference
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy.signal import lfilter

FAMILY_FEATURES: Dict[str, Tuple[str, ...]] = {
    "price": ("z0", "z1", "z2", "s4", "log_sigma"),
    "book": ("imb_end", "imb_tw", "micro_z", "log_hs", "imb_delta"),
    "flow": ("fi0", "fi1", "fi2", "log_n", "log_vol_rel"),
    "funding": ("fr", "prem", "d_fr"),
    "underlying": ("basis_z", "ru_z", "rp_z", "ru_minus_rp"),
}
ALL_FAMILIES = tuple(FAMILY_FEATURES)
# the column whose presence says the family is OBSERVED at all (the others may be derived from the price)
REQUIRED = {"price": "z0", "book": "imb_end", "flow": "log_vol_rel", "funding": "fr", "underlying": "basis_z"}


def aggregate(day: Dict[str, np.ndarray], h: int) -> Dict[str, np.ndarray]:
    """h-second bars of a day from its 1-second bars (h must divide 86400)."""
    n1 = day["mid_end"].size
    if n1 % h:
        raise ValueError(f"horizon {h} s does not divide the {n1} one-second bars")
    m = n1 // h

    def last(a):
        return a.reshape(m, h)[:, -1]

    def nmean(a):
        with np.errstate(invalid="ignore"):
            blk = a.reshape(m, h)
            cnt = np.isfinite(blk).sum(axis=1)
            tot = np.where(np.isfinite(blk), blk, 0.0).sum(axis=1)
            return np.where(cnt > 0, tot / np.maximum(cnt, 1), np.nan)

    return {
        "mid_end": last(day["mid_end"]),
        "half_spread": nmean(day["half_spread"]),
        "imb_tw": nmean(day["imb_tw"]),
        "imb_end": last(day["imb_end"]),
        "micro_end": last(day["micro_end"]),
        "buy_q": day["buy_q"].reshape(m, h).sum(axis=1),
        "sell_q": day["sell_q"].reshape(m, h).sum(axis=1),
        "n_trd": day["n_trd"].reshape(m, h).sum(axis=1),
        "fr_end": last(day["fr_end"]),
        "prem_end": last(day["prem_end"]),
        "u_end": last(day["u_end"]),
        "gap": day["gap"].reshape(m, h).max(axis=1),
    }


def ewma_nan(x: np.ndarray, halflife: float) -> np.ndarray:
    """Causal EWMA that skips NaNs (normalised weights): value at t uses finite x[<= t] only; NaN until the first."""
    a = 1.0 - 0.5 ** (1.0 / float(halflife))
    fin = np.isfinite(x)
    num = lfilter([a], [1.0, -(1.0 - a)], np.where(fin, x, 0.0))
    den = lfilter([a], [1.0, -(1.0 - a)], fin.astype(float))
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / den
    return np.where(den > 1e-12, out, np.nan)


def _lag(x: np.ndarray, k: int) -> np.ndarray:
    out = np.full(x.size, np.nan)
    if k < x.size:
        out[k:] = x[:-k] if k else x
    return out


def feature_bank(bars: Dict[str, np.ndarray], *, halflife: float, warmup: int) -> Dict[str, np.ndarray]:
    """
    All features and labels of a sequence of bars (contiguous in time; NaN rows allowed). Returns a dict of arrays of
    the same length: the features of FAMILY_FEATURES, `y` (next-bar log return), `ys` (standardised label), `sigma`,
    `hs` (half spread), `flow_ok`, `valid_base` (bar usable: not gap, finite state, past the warm-up).
    """
    mid = bars["mid_end"]
    n = mid.size
    with np.errstate(invalid="ignore", divide="ignore"):
        lm = np.log(mid)
    lr = np.full(n, np.nan)
    lr[1:] = lm[1:] - lm[:-1]  # return OF bar t (from the end of t−1 to the end of t)
    y = np.full(n, np.nan)
    y[:-1] = lr[1:]  # label of the decision at the end of bar t
    s2 = ewma_nan(lr * lr, halflife)
    with np.errstate(invalid="ignore"):
        sigma = np.sqrt(s2)
    fin = sigma[np.isfinite(sigma) & (sigma > 0)]
    floor = 0.1 * float(np.median(fin)) if fin.size else 0.0
    sigma = np.where(np.isfinite(sigma), np.maximum(sigma, floor), np.nan)
    sigma = np.where(sigma > 0, sigma, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        ys = y / sigma
        z0, z1, z2 = lr / sigma, _lag(lr, 1) / sigma, _lag(lr, 2) / sigma
        s4 = (lr + _lag(lr, 1) + _lag(lr, 2) + _lag(lr, 3)) / (2.0 * sigma)
        hs = bars["half_spread"]
        buy, sell = bars["buy_q"], bars["sell_q"]
        vol = buy + sell
        fi = np.where(vol > 0, (buy - sell) / np.where(vol > 0, vol, 1.0), 0.0)
        vol_ewma = ewma_nan(np.where(vol > 0, vol, np.nan), 5.0 * halflife)
        bank = {
            "z0": z0, "z1": z1, "z2": z2, "s4": s4, "log_sigma": np.log(sigma),
            "imb_end": bars["imb_end"], "imb_tw": bars["imb_tw"], "micro_z": bars["micro_end"] / sigma,
            "log_hs": np.log(np.where(hs > 0, hs, np.nan)), "imb_delta": bars["imb_end"] - bars["imb_tw"],
            "fi0": fi, "fi1": _lag(fi, 1), "fi2": _lag(fi, 2), "log_n": np.log1p(bars["n_trd"]),
            "log_vol_rel": np.log(np.where(vol > 0, vol, np.nan) / vol_ewma),
            "fr": bars["fr_end"], "prem": bars["prem_end"], "d_fr": bars["fr_end"] - _lag(bars["fr_end"], 24),
        }
        u = bars["u_end"]
        lu = np.log(u)
        ru = np.full(n, np.nan)
        ru[1:] = lu[1:] - lu[:-1]
        basis = lu - lm
        basis_dev = basis - ewma_nan(basis, 10.0 * halflife)
        bank["basis_z"] = basis_dev / sigma
        bank["ru_z"] = ru / sigma
        bank["rp_z"] = z0
        bank["ru_minus_rp"] = (ru - lr) / sigma
    base = np.isfinite(mid) & np.isfinite(y) & np.isfinite(sigma) & (bars["gap"] == 0) & (_lag(bars["gap"], 1) == 0)
    if warmup > 0:
        base[: min(warmup, n)] = False
    bank.update({"y": y, "ys": ys, "sigma": sigma, "hs": hs, "valid_base": base})
    return bank


def family_matrix(bank: Dict[str, np.ndarray], family: str, available: Optional[List[str]] = None
                  ) -> Tuple[np.ndarray, Tuple[str, ...], np.ndarray]:
    """
    (X, names, valid) of a family: X is (n, d) with the columns of the family (for `all`: the union of the families
    in `available`), `valid` marks the rows where the base row is usable and every column is finite.
    """
    # a column that is entirely NaN is not observed in this source (no book in klines, no premium in the bulk
    # streams): it is not a feature of the family, it does not invalidate every row
    observed = [f for f in ALL_FAMILIES if np.isfinite(bank[REQUIRED[f]]).any()]
    if family == "all":
        fams = [f for f in observed if available is None or f in available]
        pairs = [(f"{f}.{c}", c) for f in fams for c in FAMILY_FEATURES[f]]
    else:
        pairs = [(c, c) for c in FAMILY_FEATURES[family]] if family in observed else []
    pairs = [(nm, c) for nm, c in pairs if np.isfinite(bank[c]).any()]
    names = tuple(nm for nm, _ in pairs)
    cols = [bank[c] for _, c in pairs]
    if not cols:
        return np.zeros((bank["y"].size, 0)), (), np.zeros(bank["y"].size, dtype=bool)
    X = np.column_stack(cols)
    valid = bank["valid_base"] & np.isfinite(X).all(axis=1) & np.isfinite(bank["ys"])
    return X, names, valid


def family_available(bank: Dict[str, np.ndarray], family: str, min_rows: int = 50) -> bool:
    """A family exists in a bank if it has at least `min_rows` valid rows."""
    if family == "all":
        return any(family_available(bank, f, min_rows) for f in ALL_FAMILIES)
    return int(family_matrix(bank, family)[2].sum()) >= min_rows
