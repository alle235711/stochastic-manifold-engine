"""
crypto/thinbook/universe.py — rule U of the pre-registration (pure; no I/O).

Two stages, because the Hyperliquid data are slow to download:
  1. `candidates`: everything that depends on Kraken metadata, on the daily traded value and on the Hyperliquid
     listing only;
  2. `finalise`: the Hyperliquid funding overlap and the identity check of the hedge coin.
Every instrument gets a row with a `status` (`ok` or the first rule that excluded it): nothing is dropped silently.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np

from . import rules as R

DAY_MS = 86_400_000


def base_of(symbol: str) -> Optional[str]:
    """PF_BOMEUSD -> BOME; None if the symbol is not a USD multi-collateral perpetual."""
    if not (symbol.startswith("PF_") and symbol.endswith("USD")):
        return None
    return symbol[3:-3] or None


def base_exclusion(base: str) -> Optional[str]:
    """Reason why a base is not a crypto asset under rule U, or None."""
    if base in R.EXCLUDED_BASES:
        return "stable_fiat_commodity"
    if base.endswith("X") and base not in R.CRYPTO_BASES_ENDING_IN_X:
        return "tokenised_stock_suffix_x"
    return None


def hl_coin_for(base: str, hl_universe: Iterable[Mapping[str, Any]]) -> Optional[str]:
    """Hyperliquid coin for a Kraken base: <base> or k<base>, listed and not delisted."""
    live = {u["name"] for u in hl_universe if not u.get("isDelisted")}
    b = R.KRAKEN_TO_HL_BASE.get(base, base)
    for cand in (b, R.HL_KILO_PREFIX + b):
        if cand in live:
            return cand
    return None


def first_margin_tier(ins: Mapping[str, Any]) -> Mapping[str, Any]:
    """First tier of `retailMarginLevels` (the tier of positions below the first size threshold, in USD).

    The live endpoint gives a list of tiers; older snapshots stored the first tier as a mapping."""
    lv = ins.get("retailMarginLevels") or {}
    if isinstance(lv, Mapping):
        return lv
    tiers = sorted((t for t in lv if isinstance(t, Mapping)), key=lambda t: float(t.get("numNonContractUnits") or 0.0))
    return tiers[0] if tiers else {}


def median_daily_usd(ts_ms: Sequence[int], close: Sequence[float], volume: Sequence[float]) -> float:
    """Median over the days of the window of close × volume (the `trade` 1 d candles). NaN without data."""
    c, v = np.asarray(close, float), np.asarray(volume, float)
    usd = c * v
    usd = usd[np.isfinite(usd)]
    return float(np.median(usd)) if usd.size else float("nan")


def candidates(
    instruments: Sequence[Mapping[str, Any]],
    hl_meta: Mapping[str, Any],
    daily_usd: Mapping[str, float],
    funding_hours: Mapping[str, int],
    rule: R.UniverseRule = R.UniverseRule(),
) -> List[Dict[str, Any]]:
    hl_universe = hl_meta.get("universe", [])
    hl_lev = {u["name"]: float(u.get("maxLeverage") or float("nan")) for u in hl_universe}
    out: List[Dict[str, Any]] = []
    for ins in sorted(instruments, key=lambda i: i["symbol"]):
        sym = ins["symbol"]
        base = base_of(sym)
        if base is None:
            continue
        row: Dict[str, Any] = {
            "symbol": sym,
            "base": base,
            "hl_coin": None,
            "median_daily_usd": daily_usd.get(sym, float("nan")),
            "funding_hours": int(funding_hours.get(sym, 0)),
            "tick_size": float(ins.get("tickSize") or float("nan")),
            "initial_margin": float(first_margin_tier(ins).get("initialMargin") or float("nan")),
            "maintenance_margin": float(first_margin_tier(ins).get("maintenanceMargin") or float("nan")),
            "max_relative_funding_rate": float(ins.get("maxRelativeFundingRate") or float("nan")),
            "opening_date": ins.get("openingDate"),
            "hl_max_leverage": float("nan"),
            "status": "ok",
        }
        why = None
        if rule.platform_required not in (ins.get("platformsPermitted") or []):
            why = "platform"
        elif ins.get("tradfi"):
            why = "tradfi"
        elif base_exclusion(base):
            why = base_exclusion(base)
        else:
            coin = hl_coin_for(base, hl_universe)
            row["hl_coin"] = coin
            if coin is None:
                why = "not_on_hyperliquid"
            else:
                row["hl_max_leverage"] = hl_lev.get(coin, float("nan"))
                v = row["median_daily_usd"]
                if not np.isfinite(v):
                    why = "no_daily_candles"
                elif not (rule.min_median_daily_usd <= v < rule.max_median_daily_usd):
                    why = "liquidity_band"
                elif row["funding_hours"] < rule.min_funding_hours:
                    why = "short_funding_history"
                elif not (np.isfinite(row["tick_size"]) and row["tick_size"] > 0):
                    why = "no_tick_size"
                elif not (np.isfinite(row["initial_margin"]) and np.isfinite(row["maintenance_margin"])):
                    why = "no_margin_levels"
        if why:
            row["status"] = why
        out.append(row)
    return out


def identity_corr(
    k_ts_ms: Sequence[int], k_close: Sequence[float], h_ts_ms: Sequence[int], h_close: Sequence[float], step_ms: int
) -> float:
    """Correlation of `step_ms` log returns of two close series sampled on the same grid (NaN if < 50 pairs).

    Both inputs are candle OPEN times and closes; they are matched on the open time, so a k-prefixed coin
    (price × 1000) has the same log returns."""
    kt, kc = np.asarray(k_ts_ms, np.int64), np.asarray(k_close, float)
    ht, hc = np.asarray(h_ts_ms, np.int64), np.asarray(h_close, float)
    keep = kt % step_ms == 0
    kt, kc = kt[keep], kc[keep]
    common, ik, ih = np.intersect1d(kt, ht, return_indices=True)
    if common.size < 51:
        return float("nan")
    a, b = np.log(kc[ik]), np.log(hc[ih])
    consecutive = np.diff(common) == step_ms
    ra, rb = np.diff(a)[consecutive], np.diff(b)[consecutive]
    ok = np.isfinite(ra) & np.isfinite(rb)
    if ok.sum() < 50 or ra[ok].std() == 0 or rb[ok].std() == 0:
        return float("nan")
    return float(np.corrcoef(ra[ok], rb[ok])[0, 1])


def finalise(
    rows: Sequence[Mapping[str, Any]],
    hl_overlap: Mapping[str, float],
    identity: Mapping[str, float],
    rule: R.UniverseRule = R.UniverseRule(),
) -> List[Dict[str, Any]]:
    """Apply the Hyperliquid funding overlap and the identity check to the stage-1 rows."""
    out = []
    for r in rows:
        row = dict(r)
        if row["status"] == "ok":
            ov = hl_overlap.get(row["symbol"], float("nan"))
            ic = identity.get(row["symbol"], float("nan"))
            row["hl_overlap"] = ov
            row["identity_corr"] = ic
            row["identity_unchecked"] = not np.isfinite(ic)
            if not (np.isfinite(ov) and ov >= rule.min_hl_overlap):
                row["status"] = "hl_funding_overlap"
            elif np.isfinite(ic) and ic < rule.min_identity_corr:
                row["status"] = "identity_mismatch"
        out.append(row)
    return out


def members(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows if r["status"] == "ok"]


def prints_order(symbols: Sequence[str], seed: int = R.SEED) -> List[str]:
    """The pre-registered download order of the prints: a seeded permutation of the sorted symbols."""
    s = sorted(symbols)
    rng = np.random.default_rng(seed)
    return [s[i] for i in rng.permutation(len(s))]
