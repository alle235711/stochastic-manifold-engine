"""
allocator.py — deterministic books C and A (blueprint §2.6). Pure.
================================================================================
Core (book C):   w_core_i = (1/sigma_h_i) / sum_j (1/sigma_h_j)
Signal:          s_i = kappa_H S_H_i + kappa_C S_C_i   (None contributes
                 nothing; both None -> s_i = 0 with the no_signal flag)
Tilt:            w_hat_i ∝ w_core_i (1 + tau_max clip(s_i/s_ref, -1, 1)),
                 sum w_hat = 1
Gross:           g = clip(1 - a max(0, GAP_Z - 1) - b S_QD, g_min, 1)
                 (None terms are omitted)
Haircuts:        r_i = product of RV_ALARM x0.5, nu top decile x0.75,
                 LZ_EXP > 2 x0.75, HF energy z > 2 x0.75 (None -> no cut)
Proposal (A):    w_A_i = g r_i w_hat_i; the freed weight stays in cash.

Data gate: the cycle is a recorded no-op for every book if more than 1/3 of
the expected features are None or the data are not of the current session.
Expected: per ticker S_H, VOL_H, RV_ALARM, LZ_EXP, ILLIQ; global
MODE_STRESS and GAP_Z (when enabled). S_C is excluded: it is None by design
whenever no cycle is significant, which is not a data failure.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from .features import DISABLED, Feature

EXPECTED_PER_TICKER = ("S_H", "VOL_H", "RV_ALARM", "LZ_EXP", "ILLIQ")
EXPECTED_GLOBAL = ("MODE_STRESS", "GAP_Z")
MAX_NONE_FRACTION = 1.0 / 3.0


@dataclass(frozen=True)
class AllocatorParams:
    tau_max: float = 0.5
    s_ref: float = 0.10
    kappa_h: float = 1.0
    kappa_c: float = 0.5
    g_min: float = 0.25
    a: float = 0.25
    b: float = 0.5
    haircut_rv_alarm: float = 0.5
    haircut_nu: float = 0.75
    haircut_lz: float = 0.75
    haircut_hf: float = 0.75
    lz_threshold: float = 2.0
    hf_threshold: float = 2.0


def _val(f: Optional[Feature]) -> Optional[float]:
    return None if f is None else f.value


def core_weights(sigma_h: Sequence[Optional[float]]) -> np.ndarray:
    """Inverse-volatility weights; a missing or non-positive sigma -> 0."""
    inv = np.array([1.0 / s if (s is not None and np.isfinite(s) and s > 0)
                    else 0.0 for s in sigma_h])
    tot = inv.sum()
    return inv / tot if tot > 0 else inv


def combined_signal(s_h: Optional[float], s_c: Optional[float],
                    kappa_h: float, kappa_c: float):
    """(s, no_signal): None terms do not contribute."""
    if s_h is None and s_c is None:
        return 0.0, True
    s = 0.0
    if s_h is not None:
        s += kappa_h * s_h
    if s_c is not None:
        s += kappa_c * s_c
    return float(s), False


def tilt(w_core: np.ndarray, s: np.ndarray, tau_max: float,
         s_ref: float) -> np.ndarray:
    raw = np.asarray(w_core, float) * (
        1.0 + tau_max * np.clip(np.asarray(s, float) / s_ref, -1.0, 1.0))
    tot = raw.sum()
    return raw / tot if tot > 0 else raw


def gross_exposure(gap_z: Optional[float], s_qd: Optional[float],
                   a: float, b: float, g_min: float) -> float:
    g = 1.0
    if gap_z is not None:
        g -= a * max(0.0, gap_z - 1.0)
    if s_qd is not None:
        g -= b * s_qd
    return float(min(1.0, max(g_min, g)))


def haircut(feats: Mapping[str, Feature], p: AllocatorParams):
    """(r_i, applied haircuts) from the risk features of one ticker."""
    r, applied = 1.0, []
    if _val(feats.get("RV_ALARM")) == 1.0:
        r *= p.haircut_rv_alarm
        applied.append("RV_ALARM")
    if _val(feats.get("NU_TOP")) == 1.0:
        r *= p.haircut_nu
        applied.append("NU_TOP")
    lz = _val(feats.get("LZ_EXP"))
    if lz is not None and lz > p.lz_threshold:
        r *= p.haircut_lz
        applied.append("LZ_EXP")
    hf = _val(feats.get("HF_Z"))
    if hf is not None and hf > p.hf_threshold:
        r *= p.haircut_hf
        applied.append("HF_ENERGY")
    return r, applied


FeatureMap = Mapping[str, Mapping[str, Feature]]


def propose(tickers: List[str], per_ticker: FeatureMap,
            glob: Mapping[str, Feature],
            p: AllocatorParams = AllocatorParams()) -> Dict[str, Any]:
    """Books C (core) and A (core + tilt + deterministic risk)."""
    sig = [_val(per_ticker[t].get("VOL_H")) for t in tickers]
    w_core = core_weights(sig)
    s, no_signal = [], []
    for t in tickers:
        v, flag = combined_signal(_val(per_ticker[t].get("S_H")),
                                  _val(per_ticker[t].get("S_C")),
                                  p.kappa_h, p.kappa_c)
        s.append(v)
        no_signal.append(flag)
    w_hat = tilt(w_core, np.array(s), p.tau_max, p.s_ref)
    g = gross_exposure(_val(glob.get("GAP_Z")),
                       _val(glob.get("MODE_STRESS")), p.a, p.b, p.g_min)
    r, cuts = [], []
    for t in tickers:
        ri, ci = haircut(per_ticker[t], p)
        r.append(ri)
        cuts.append(ci)
    w_a = g * np.array(r) * w_hat
    return {
        "w_C": dict(zip(tickers, w_core.tolist())),
        "w_hat": dict(zip(tickers, w_hat.tolist())),
        "w_A": dict(zip(tickers, w_a.tolist())),
        "signal": dict(zip(tickers, s)),
        "no_signal": dict(zip(tickers, no_signal)),
        "haircut": dict(zip(tickers, r)),
        "haircuts_applied": dict(zip(tickers, cuts)),
        "g": g, "base_gross": float(w_a.sum()),
    }


def data_gate(per_ticker: Mapping[str, Mapping[str, Feature]],
              glob: Mapping[str, Feature], data_session: Optional[str],
              current_session: str,
              max_none_fraction: float = MAX_NONE_FRACTION
              ) -> Dict[str, Any]:
    """ok = False (no-op cycle) on stale data or too many None features."""
    expected: List[Optional[Feature]] = []
    for feats in per_ticker.values():
        expected += [feats.get(n) for n in EXPECTED_PER_TICKER]
    for n in EXPECTED_GLOBAL:
        f = glob.get(n)
        if f is not None and f.status == DISABLED:
            continue
        expected.append(f)
    n_none = sum(1 for f in expected if f is None or f.value is None)
    frac = n_none / len(expected) if expected else 1.0
    if data_session != current_session:
        return {"ok": False, "reason": "stale_data", "n_none": n_none,
                "n_expected": len(expected), "none_fraction": frac}
    if frac > max_none_fraction:
        return {"ok": False, "reason": "too_many_none", "n_none": n_none,
                "n_expected": len(expected), "none_fraction": frac}
    return {"ok": True, "reason": None, "n_none": n_none,
            "n_expected": len(expected), "none_fraction": frac}


def flatten(per_ticker: Mapping[str, Mapping[str, Feature]]
            ) -> Iterable[Feature]:
    for feats in per_ticker.values():
        yield from feats.values()
