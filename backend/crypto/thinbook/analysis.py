# flake8: noqa: E501
"""
crypto/thinbook/analysis.py — the pre-registered statistics of gates G2 and G3 (pure; no I/O).
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

import numpy as np

from . import rules as R
from . import stats as S
from .panel import HOUR_MS
from .replay import TERMS, PortfolioState, ReplayConfig, SymbolSim

_RR = R.ReplayRule()


def n_week_blocks(start_ms: int, end_ms: int) -> int:
    return int(np.ceil((end_ms - start_ms) / (7 * S.DAY_MS)))


def g2_cell(
    round_trips: Sequence[Mapping[str, Any]],
    episodes: Sequence[Mapping[str, Any]],
    cfg: ReplayConfig,
    *,
    start_ms: int,
    end_ms: int,
    n_cells: int = 6,
    draws: int = _RR.bootstrap_draws,
    seed: int = R.SEED,
) -> Dict[str, Any]:
    """Net per round trip (Σ net / Σ entry notional), its Bonferroni lower bound, the fill probability, the terms."""
    n = len(round_trips)
    net = np.array([rt["net"] for rt in round_trips], float)
    usd = np.array([rt["entry_usd"] for rt in round_trips], float)
    t0 = np.array([rt["t_first"] for rt in round_trips], np.int64)
    nb = n_week_blocks(start_ms, end_ms)
    blocks = S.block_ids(t0, start_ms) if n else np.zeros(0, np.int64)
    level = 1.0 - 0.10 / n_cells
    summ = S.ratio_summary(net, usd, blocks, n_blocks=nb, draws=draws, seed=seed, lower_level=level)
    tot_usd = float(usd.sum())
    terms = {t: (float(sum(rt[t] for rt in round_trips)) / tot_usd if tot_usd > 0 else float("nan")) for t in TERMS}
    hours = np.array([rt["hours"] for rt in round_trips], float)
    # entry episodes: Kaplan–Meier P(full fill within 12 h), censored when quoting stops
    dur = np.array([(e["t_end"] - e["t_start"]) / HOUR_MS for e in episodes], float)
    full = np.array([bool(e["full"]) for e in episodes], bool)
    km_full, n_ep = S.km_prob_within(dur, full, _RR.exit_deadline_hours)
    any_dur = np.array(
        [((e["t_any"] if e["t_any"] is not None else e["t_end"]) - e["t_start"]) / HOUR_MS for e in episodes], float
    )
    any_obs = np.array([e["t_any"] is not None for e in episodes], bool)
    km_any, _ = S.km_prob_within(any_dur, any_obs, _RR.exit_deadline_hours)
    raw_full = float(np.mean(full & (dur <= _RR.exit_deadline_hours))) if n_ep else float("nan")
    passed = bool(summ["point"] > 0 and summ["lower"] > 0 and km_full >= _RR.fill_prob_min)
    resid = float(np.max(np.abs([rt["residual"] for rt in round_trips]))) if n else 0.0
    return {
        "label": cfg.label(),
        "delta": cfg.delta,
        "size_usd": cfg.size_usd,
        "round_trips": n,
        "symbols": len({rt["symbol"] for rt in round_trips}),
        "entry_usd": tot_usd,
        "net_usd": float(net.sum()),
        "net_per_round_trip": summ,
        "lower_level": level,
        "terms_per_notional": terms,
        "funding_differential_per_notional": terms["fund_k"] - terms["fund_h"] if n else float("nan"),
        "mean_hours_held": float(hours.mean()) if n else float("nan"),
        "notional_weighted_days": float((hours * usd).sum() / usd.sum() / 24.0) if tot_usd > 0 else float("nan"),
        "share_round_trips_positive": float(np.mean(net > 0)) if n else float("nan"),
        "taker_exit_share_usd": (float(sum(rt["taker_out_usd"] for rt in round_trips)
                                       / max(sum(rt["exit_usd"] for rt in round_trips), 1e-12)) if n else float("nan")),
        "phantom_entry_share_usd": float(sum(rt["phantom_in_usd"] for rt in round_trips) / tot_usd) if tot_usd else float("nan"),
        "phantom_exit_share_usd": (float(sum(rt["phantom_out_usd"] for rt in round_trips)
                                         / max(sum(rt["exit_usd"] for rt in round_trips), 1e-12)) if n else float("nan")),
        "through_book_share_usd": (float(sum(rt.get("through_usd", 0.0) for rt in round_trips)
                                         / max(sum(rt["entry_usd"] + rt["exit_usd"] for rt in round_trips), 1e-12))
                                   if n else float("nan")),
        "episodes": n_ep,
        "km_full_fill_12h": km_full,
        "km_any_fill_12h": km_any,
        "raw_full_fill_12h": raw_full,
        "total_net_per_target_usd": float(net.sum() / cfg.size_usd),
        "max_abs_identity_residual_usd": resid,
        "passed": passed,
    }


def select_cell(cells: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """G2: pass iff at least one cell passes; the selected cell is the passing one with the largest total net per
    USD of target size (None when the gate fails)."""
    ok = [c for c in cells if c["passed"]]
    best = max(ok, key=lambda c: c["total_net_per_target_usd"]) if ok else None
    return {"passed": bool(ok), "selected": best["label"] if best else None, "passing": [c["label"] for c in ok]}


def benchmark_returns(sims: Sequence[SymbolSim]) -> Dict[str, Any]:
    """Equal-weight buy-and-hold of the universe coins at the index, bought at the first 00:00 UTC at which a coin
    has an index (no costs, no rebalancing). Daily returns on the same day grid as the portfolio NAV."""
    nh = sims[0].nh
    days = nh // 24
    px = np.array([np.concatenate((s.f0_h[: days * 24 : 24], [s.f0_h[nh]])) for s in sims], float)  # (n, days+1)
    first = np.array([np.argmax(np.isfinite(r)) if np.isfinite(r).any() else -1 for r in px])
    val = np.ones_like(px)
    for i, r in enumerate(px):
        if first[i] < 0:
            val[i] = 1.0
            continue
        base = r[first[i]]
        v = r / base
        v[: first[i]] = 1.0
        # carry the last finite value forward over gaps
        idx = np.where(np.isfinite(v), np.arange(v.size), 0)
        np.maximum.accumulate(idx, out=idx)
        val[i] = v[idx]
    nav = val.mean(axis=0)
    return {"nav": nav, "returns": nav[1:] / nav[:-1] - 1.0, "coins": int((first >= 0).sum())}


def portfolio_summary(
    ps: PortfolioState,
    totals: Mapping[str, float],
    *,
    draws: int = _RR.bootstrap_draws,
    seed: int = R.SEED,
    bench: Sequence[float] = (),
) -> Dict[str, Any]:
    nav = np.asarray(ps.nav, float)
    r = nav[1:] / nav[:-1] - 1.0
    n_days = r.size
    cap = ps.cfg.capital
    daily = S.daily_summary(r, draws=draws, seed=seed)
    gross = np.asarray(ps.gross, float)
    eqsum = np.asarray(ps.eq_k, float) + np.asarray(ps.eq_h, float)
    dec = {t: float(totals[t]) / cap / n_days for t in TERMS}
    dec["fund_h"] = -dec["fund_h"]  # reported as a contribution (negative = paid)
    dec["conversion"] = -ps.conversion_paid / cap / n_days
    dec["transfers"] = -ps.transfer_paid / cap / n_days
    dec["liquidation_penalty"] = -ps.penalty_paid / cap / n_days
    explained = sum(dec.values())
    out: Dict[str, Any] = {
        "leverage": ps.cfg.leverage,
        "days": int(n_days),
        "nav_end": float(nav[-1]),
        "daily": daily,
        "max_drawdown": S.max_drawdown(nav),
        "share_days_invested": float(np.mean(gross > 0)) if gross.size else float("nan"),
        "mean_gross_over_nav": float(np.mean(gross / np.where(eqsum > 0, eqsum, np.nan))) if gross.size else float("nan"),
        "liquidations": len(ps.liquidations),
        "liquidation_events": ps.liquidations[:20],
        "transfers": len(ps.transfers),
        "refused_entries": ps.refused_entries,
        "decomposition_per_day_of_capital": dec,
        "decomposition_residual_per_day": float((nav[-1] - cap) / cap / n_days - explained),
        "simple_total_return": float(nav[-1] / cap - 1.0),
    }
    b = np.asarray(bench, float)
    if b.size == n_days:
        out["benchmark_daily"] = S.daily_summary(b, draws=draws, seed=seed)
        out["excess_daily"] = S.daily_summary(r - b, draws=draws, seed=seed)
        out["corr_with_benchmark"] = float(np.corrcoef(r, b)[0, 1]) if r.std() > 0 and b.std() > 0 else float("nan")
    return out


def by_symbol(round_trips: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for rt in round_trips:
        d = out.setdefault(rt["symbol"], {"symbol": rt["symbol"], "round_trips": 0, "entry_usd": 0.0, "net_usd": 0.0,
                                          "fund": 0.0, "days": 0.0})
        d["round_trips"] += 1
        d["entry_usd"] += rt["entry_usd"]
        d["net_usd"] += rt["net"]
        d["fund"] += rt["fund_k"] - rt["fund_h"]
        d["days"] += rt["hours"] / 24.0
    rows = sorted(out.values(), key=lambda d: d["symbol"])
    for d in rows:
        d["net_per_notional"] = d["net_usd"] / d["entry_usd"] if d["entry_usd"] > 0 else float("nan")
    return rows


def hedge_model_error(pan, h_ts_ms: Sequence[int], h_close: Sequence[float], scale: float = 1.0) -> Dict[str, float]:
    """How far the hedge-price model I × (1 + π̄) is from real Hyperliquid prices (descriptive check).

    `h_ts_ms`, `h_close`: Hyperliquid 1 h candles (open time, close). The close of the candle opened at t is compared
    with the Kraken index close of the last minute before t + 1h times (1 + average premium of that hour); `scale`
    is 1000 for k-prefixed coins. Returns the bias (median), the mean and the 90 % quantile of the absolute error,
    and the same with π = 0."""
    from .panel import ffill

    t = np.asarray(h_ts_ms, np.int64)
    c = np.asarray(h_close, float) / scale
    k1 = (t + HOUR_MS - pan.start_ms) // HOUR_MS
    ok = (k1 >= 1) & (k1 < pan.n_hours)
    k1, c = k1[ok], c[ok]
    if k1.size == 0 or pan.ic.size == 0:
        return {"n": 0}
    idx = ffill(pan.ic, 5)[60 * k1 - 1]
    prem = pan.pih[k1]
    good = np.isfinite(idx) & np.isfinite(prem) & np.isfinite(c) & (idx > 0)
    if good.sum() < 50:
        return {"n": int(good.sum())}
    e = c[good] / (idx[good] * (1.0 + prem[good])) - 1.0
    e0 = c[good] / idx[good] - 1.0
    return {
        "n": int(good.sum()),
        "bias_median": float(np.median(e)),
        "mean_abs": float(np.mean(np.abs(e))),
        "q90_abs": float(np.quantile(np.abs(e), 0.90)),
        "q99_abs": float(np.quantile(np.abs(e), 0.99)),
        "mean_abs_without_premium": float(np.mean(np.abs(e0))),
        "bias_median_without_premium": float(np.median(e0)),
    }
