# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
crypto/f1/deltaneutral.py — delta-neutral variant of the LOW-funding trade: long perp + short SPOT of the same asset.

Same events and window as the perp-only trade. Price leg becomes the BASIS change  r_perp - r_spot ; carry is the same
funding received by the long perp. Costs of the pair (round trip), as fractions of the per-leg notional N:
  perp fees 2 x taker_perp, spot fees 2 x taker_spot (UNKNOWN -> only the gross is shown), spread proxies S_perp + S_spot,
  borrow cost for the spot short = r_ann * H / 8760  (r_ann is an explicit PARAMETER; none is assumed: the result is shown
  as a function of r_ann in 0..50 %). Capital per pair = N (the short-sale proceeds are collateral, not reusable).
Pure: DataFrames in, dicts out. Events are only those with BOTH legs complete (so perp-only and neutral are compared on
the same events).
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

import numpy as np
import pandas as pd

from ..events import STATUS_COMPLETE
from ..stats import cluster_bootstrap_means
from .build import hname

BORROW_GRID = (0.0, 0.10, 0.20, 0.30, 0.40, 0.50)
HOURS_PER_YEAR = 8760.0


def dn_frame(ev: pd.DataFrame, pct: float, h: int, *, exclude_carry_gap: bool = True) -> pd.DataFrame:
    n = hname(h)
    g = ev[(ev["pct"] == pct) & (ev["tail"] == "lo")]
    ret = g[f"ret_{n}"].to_numpy(float)
    sret = g[f"spot_ret_{n}"].to_numpy(float)
    ok = (
        np.isfinite(ret)
        & np.isfinite(sret)
        & (g[f"status_{n}"].to_numpy(str) == STATUS_COMPLETE)
        & ~((g[f"cgap_{n}"].to_numpy(float) > 0) if exclude_carry_gap else np.zeros(len(g), bool))
    )
    carry = -g[f"carry_long_{n}"].to_numpy(float)  # received by the long perp
    sp_perp, sp_spot = g["spread_perp"].to_numpy(float), g["spread_spot"].to_numpy(float)
    return pd.DataFrame(
        {
            "symbol": g["symbol"].to_numpy(str),
            "day": g["day"].to_numpy(str),
            "ret_perp": ret,
            "ret_spot": sret,
            "basis": ret - sret,
            "carry": carry,
            "gross_perp": ret + carry,
            "gross_dn": ret - sret + carry,
            "spread_pair": sp_perp + sp_spot,
        }
    )[ok].reset_index(drop=True)


def n_candidates(ev: pd.DataFrame, pct: float, h: int) -> Dict[str, int]:
    """Events of the cell, those with a spot leg at all, and the spot status counts of the rest."""
    n = hname(h)
    g = ev[(ev["pct"] == pct) & (ev["tail"] == "lo")]
    st = g[f"spot_status_{n}"].astype(str)
    out = {"events": int(len(g)), "with_spot_window": int((st == STATUS_COMPLETE).sum())}
    for k, v in st[st != STATUS_COMPLETE].value_counts().items():
        out[f"spot_{k}"] = int(v)
    return out


def summarize_dn(
    df: pd.DataFrame,
    h: int,
    *,
    fee_perp: Optional[float],
    fee_spot: Optional[float],
    borrow_grid: Sequence[float] = BORROW_GRID,
    B: int = 2000,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {"n": int(len(df)), "horizon_h": h}
    if df.empty:
        return out
    frac = h / HOURS_PER_YEAR
    cols = {c: df[c].to_numpy(float) for c in ("ret_perp", "ret_spot", "basis", "carry", "gross_perp", "gross_dn")}
    for r in borrow_grid:
        cols[f"gross_dn_b{r * 100:g}"] = cols["gross_dn"] - r * frac
    fees_known = fee_perp is not None and fee_spot is not None
    fee_rt = 2.0 * fee_perp + 2.0 * fee_spot if fees_known else None
    sp_ok = np.isfinite(df["spread_pair"].to_numpy(float))
    if fees_known:
        for r in borrow_grid:
            cols[f"net_dn_b{r * 100:g}"] = cols["gross_dn"] - fee_rt - r * frac
            cols[f"net_dn_s1_b{r * 100:g}"] = np.where(
                sp_ok, cols["gross_dn"] - fee_rt - df["spread_pair"].to_numpy(float) - r * frac, np.nan
            )
    res = cluster_bootstrap_means(cols, df["day"], B=B)
    out["means"] = {k: {x: v[x] for x in ("mean", "lo", "hi")} for k, v in res.items()}
    out["std_events"] = {
        "gross_perp": float(np.nanstd(cols["gross_perp"], ddof=1)) if len(df) > 1 else None,
        "gross_dn": float(np.nanstd(cols["gross_dn"], ddof=1)) if len(df) > 1 else None,
    }
    sd_p, sd_d = out["std_events"]["gross_perp"], out["std_events"]["gross_dn"]
    out["std_ratio_dn_over_perp"] = (sd_d / sd_p) if sd_p else None
    gd = float(np.mean(cols["gross_dn"]))
    out["breakeven_borrow_rate_ann_gross"] = gd / frac if frac > 0 else None  # borrow that zeroes the gross (no fees)
    out["fee_perp"] = fee_perp
    out["fee_spot"] = fee_spot
    out["fees_status"] = "known" if fees_known else "unknown: spot taker fee missing in fees.json — only gross is shown"
    if fee_perp is not None and not fees_known:
        # the largest spot taker fee for which the pair still has net >= 0 at zero borrow cost (perp fee known, spread not charged)
        out["breakeven_spot_taker_fee_at_zero_borrow"] = (gd - 2.0 * fee_perp) / 2.0
    if sp_ok.any():
        out["spread_pair_mean"] = float(np.mean(df["spread_pair"].to_numpy(float)[sp_ok]))
    return out
