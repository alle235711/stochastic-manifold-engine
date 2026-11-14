# flake8: noqa: E501
"""
crypto/thinbook/carry.py — phase 2: the carry map (funding only, instantaneous entry and exit at the hour). Pure.

One state machine per symbol on the hour grid, with the pre-registered signal rule (rules.SignalRule):
flat and |s_T| >= θ_in → open (Kraken short if s_T > 0); open and (carry < θ_out or age >= max_days) → close at T;
a new entry is possible from the next hour. A position held over (T_k, T_{k+1}] collects
`−dir × (fk[k] − fh[k+1])` of notional, `dir` being the sign of the Kraken position.

The mark-to-mark price leg (H2, descriptive: nobody trades at the mark) uses the last finite mark / index close
before the entry and the exit stamp and the Hyperliquid premium of the hour that ends at the stamp.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

import numpy as np

from . import rules as R
from . import stats as S
from .panel import HOUR_MS, SymbolPanel, ffill, hourly_from_minutes


def carry_trades(pan: SymbolPanel, rule: R.SignalRule = R.SignalRule()) -> List[Dict[str, Any]]:
    s, fk, fh, pih = pan.s, pan.fk, pan.fh, pan.pih
    n = s.size
    max_h = int(round(rule.max_days * 24))
    have_px = pan.ic.size == n * 60 and np.isfinite(pan.ic).any()
    if have_px:
        hi = hourly_from_minutes(pan.ic, pan.ih, pan.il)["close"]
        hm = hourly_from_minutes(pan.mc, pan.mh, pan.ml)["close"]
        # value known AT stamp T_k = close of hour k−1 (carried forward at most 6 h)
        idx_at = np.concatenate(([np.nan], ffill(hi, 6)[:-1]))
        mrk_at = np.concatenate(([np.nan], ffill(hm, 6)[:-1]))
    trades: List[Dict[str, Any]] = []
    pos = 0
    k0 = -1
    acc_k = acc_h = 0.0
    missing = 0

    def close(k: int, why: str) -> None:
        nonlocal pos, k0, acc_k, acc_h, missing
        t: Dict[str, Any] = {
            "symbol": pan.symbol,
            "entry_k": k0,
            "exit_k": k,
            "entry_ms": pan.start_ms + k0 * HOUR_MS,
            "exit_ms": pan.start_ms + k * HOUR_MS,
            "dir": pos,
            "hours": k - k0,
            "funding_k": acc_k,
            "funding_h": acc_h,
            "differential": acc_k - acc_h,
            "missing_hours": missing,
            "exit_reason": why,
            "price_leg": float("nan"),
        }
        if have_px:
            m0, m1, i0, i1 = mrk_at[k0], mrk_at[k], idx_at[k0], idx_at[k]
            p0 = pih[k0] if np.isfinite(pih[k0]) else 0.0
            p1 = pih[k] if np.isfinite(pih[k]) else 0.0
            if all(np.isfinite(x) and x > 0 for x in (m0, m1, i0, i1)):
                t["price_leg"] = pos * (m1 / m0 - 1.0) - pos * (i1 * (1 + p1) / (i0 * (1 + p0)) - 1.0)
        trades.append(t)
        pos, k0, acc_k, acc_h, missing = 0, -1, 0.0, 0.0, 0

    for k in range(n):
        if pos != 0:
            # funding of the hour that just ended, (T_{k−1}, T_k]
            a, b = fk[k - 1], fh[k]
            if np.isfinite(a):
                acc_k += -pos * a
            if np.isfinite(b):
                acc_h += -pos * b
            if not (np.isfinite(a) and np.isfinite(b)):
                missing += 1
            carry = -pos * s[k]
            if carry < rule.theta_out_per_day:
                close(k, "carry")
                continue  # re-entry only from the next hour
            if k - k0 >= max_h:
                close(k, "max_days")
                continue
        elif np.isfinite(s[k]) and abs(s[k]) >= rule.theta_in_per_day:
            pos = -1 if s[k] > 0 else 1
            k0 = k
    if pos != 0:
        close(n - 1, "window_end")
    return trades


def signal_days(pan: SymbolPanel, rule: R.SignalRule = R.SignalRule()) -> int:
    """Number of 00:00 UTC stamps with |s_T| >= θ_in (the grid starts at 00:00 UTC)."""
    s0 = pan.s[::24]
    return int(np.sum(np.isfinite(s0) & (np.abs(s0) >= rule.theta_in_per_day)))


def describe_symbol(pan: SymbolPanel) -> Dict[str, float]:
    d = (pan.fk - pan.fh) * 24.0
    fk, fh = pan.fk * 24.0, pan.fh * 24.0
    ok = np.isfinite(fk) & np.isfinite(fh)
    out = {
        "hours": int(ok.sum()),
        "mean_abs_fk_per_day": float(np.nanmean(np.abs(fk))) if np.isfinite(fk).any() else float("nan"),
        "mean_abs_fh_per_day": float(np.nanmean(np.abs(fh))) if np.isfinite(fh).any() else float("nan"),
        "mean_abs_d_per_day": float(np.nanmean(np.abs(d))) if ok.any() else float("nan"),
        "corr_hourly": float(np.corrcoef(fk[ok], fh[ok])[0, 1]) if ok.sum() > 50 and fk[ok].std() > 0 and fh[ok].std() > 0 else float("nan"),
    }
    # daily means and their autocorrelation at 1, 3, 7 days
    nd = d.size // 24
    dd = np.nanmean(np.where(np.isfinite(d[: nd * 24]), d[: nd * 24], np.nan).reshape(nd, 24), axis=1) if nd else np.zeros(0)
    for lag in (1, 3, 7):
        a, b = dd[:-lag], dd[lag:]
        m = np.isfinite(a) & np.isfinite(b)
        out[f"acf_{lag}d"] = float(np.corrcoef(a[m], b[m])[0, 1]) if m.sum() > 20 and a[m].std() > 0 and b[m].std() > 0 else float("nan")
    return out


def g1(
    trades: Sequence[Dict[str, Any]],
    sig_days: Dict[str, int],
    *,
    start_ms: int,
    end_ms: int,
    rule: R.CarryMapRule = R.CarryMapRule(),
    draws: int = 2000,
    seed: int = R.SEED,
) -> Dict[str, Any]:
    """The pre-registered G1 statistic and its two fail conditions."""
    n = len(trades)
    diff = np.array([t["differential"] for t in trades], float)
    days = np.array([t["hours"] / 24.0 for t in trades], float)
    px = np.array([t["price_leg"] for t in trades], float)
    t_in = np.array([t["entry_ms"] for t in trades], np.int64)
    n_blocks = int(np.ceil((end_ms - start_ms) / (7 * S.DAY_MS)))
    blocks = S.block_ids(t_in, start_ms) if n else np.zeros(0, np.int64)
    net = S.ratio_summary(diff - rule.passive_round_trip_cost, days, blocks, n_blocks=n_blocks, draws=draws, seed=seed)
    gross = S.ratio_summary(diff, days, blocks, n_blocks=n_blocks, draws=draws, seed=seed)
    per_trade = S.ratio_summary(diff, np.ones(n), blocks, n_blocks=n_blocks, draws=draws, seed=seed)
    okpx = np.isfinite(px)
    price = S.ratio_summary(px[okpx], np.ones(int(okpx.sum())), blocks[okpx], n_blocks=n_blocks, draws=draws, seed=seed)
    both = S.ratio_summary((px + diff)[okpx], np.ones(int(okpx.sum())), blocks[okpx], n_blocks=n_blocks, draws=draws, seed=seed)
    n_sym = int(sum(1 for v in sig_days.values() if v >= rule.g1_min_signal_days))
    fail_net = not (net["point"] >= rule.g1_min_net_per_day)
    fail_sym = n_sym < rule.g1_min_symbols
    return {
        "trades": n,
        "symbols_with_trades": len({t["symbol"] for t in trades}),
        "days_held": float(days.sum()),
        "net_per_day_held": net,
        "gross_per_day_held": gross,
        "differential_per_trade": per_trade,
        "share_negative_differential": float(np.mean(diff < 0)) if n else float("nan"),
        "mean_days_per_trade": float(days.mean()) if n else float("nan"),
        "price_leg_per_trade_at_marks": price,
        "differential_plus_price_leg_per_trade": both,
        "trades_with_price_leg": int(okpx.sum()),
        "symbols_with_min_signal_days": n_sym,
        "fail_net": bool(fail_net),
        "fail_symbols": bool(fail_sym),
        "passed": bool(not fail_net and not fail_sym),
    }
