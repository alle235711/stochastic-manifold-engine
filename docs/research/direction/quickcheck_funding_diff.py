# flake8: noqa: E501
"""
docs/research/direction/quickcheck_funding_diff.py — quick check behind docs/research/DIRECTION.md (2026-11-13).

Funding ONLY (no price is read): hourly funding of Kraken Futures perpetuals (public
`/derivatives/api/v4/historicalfundingrates`, which returns about the last year) against the hourly funding of the
same coin on Hyperliquid (public `fundingHistory`), window 2025-11-11 <= t < 2026-08-01. Rows dated on or after
2026-08-01 are dropped BEFORE any computation (the Kraken endpoint has no date filter, so they are in the raw
download; they are never parsed into the arrays).

Pre-declared (written before looking at the outcome):
  Universe: Kraken perpetuals, not tradfi, median traded USD volume per day in [1e4, 1e6) over the window (daily
    trade candles of the public charts API), listed on Hyperliquid too; the first N by mean |Kraken funding|.
  d(t) = f_Kraken(t) - f_Hyperliquid(t) per hour; position +1 = short Kraken / long Hyperliquid (receives d),
    -1 = the opposite (receives -d).
  Rule: at each UTC midnight, if flat and |D| > 0.3 %/day, where D = mean of d over the previous UTC day times 24,
    open in the direction of sign(D) and hold exactly 3 days; then flat again (a new signal may open the next day).
  Reported per coin and pooled: carry per trade (sum of the signed differential over the 3 days), its Kraken and
    Hyperliquid parts, share of days in position, and the net per trade for round-trip costs of 0.2 %, 0.4 %, 0.8 %
    of the notional (four legs; PARAMETERS, not measurements: spreads were not observed).
  No price leg: the change of the inter-venue basis over the holding period is NOT in these numbers.

Run:  python quickcheck_funding_diff.py <kraken_fr_dir> <hl_fr_dir> [--registry]
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CUT_ISO = "2026-08-01T00:00:00Z"
CUT_MS = 1785542400000
HOUR = 3_600_000
T0 = 1762819200000  # 2025-11-11 00:00 UTC
N_H = (CUT_MS - T0) // HOUR
THETA, HOLD_D = 0.003, 3
COSTS = (0.002, 0.004, 0.008)


def kraken_series(path: str) -> np.ndarray:
    import datetime as dt

    out = np.full(N_H, np.nan)
    for x in json.load(open(path)).get("rates", []):
        if x["timestamp"] >= CUT_ISO:
            continue
        ms = int(dt.datetime.strptime(x["timestamp"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
        i = (ms - T0) // HOUR
        if 0 <= i < N_H:
            out[i] = float(x["relativeFundingRate"])
    return out


def hl_series(path: str) -> np.ndarray:
    out = np.full(N_H, np.nan)
    for x in json.load(open(path)):
        if x["time"] >= CUT_MS:
            continue
        i = (int(x["time"]) + HOUR // 2 - T0) // HOUR
        if 0 <= i < N_H:
            out[i] = float(x["fundingRate"])
    return out


def main() -> None:
    kdir, hdir = sys.argv[1], sys.argv[2]
    sel = json.load(open(os.path.join(hdir, "_selection.json")))
    rows, trades_all = [], []
    for s in sel:
        hp = os.path.join(hdir, s["hl"] + ".json")
        if not os.path.exists(hp):
            continue
        fk, fh = kraken_series(os.path.join(kdir, s["kraken"] + ".json")), hl_series(hp)
        nd = N_H // 24
        K, Hh = fk[: nd * 24].reshape(nd, 24), fh[: nd * 24].reshape(nd, 24)
        ok = (np.isfinite(K).sum(1) >= 20) & (np.isfinite(Hh).sum(1) >= 20)
        dK, dH = np.nansum(K, 1), np.nansum(Hh, 1)          # funding per day (sum of the hourly rates)
        dK[~ok] = np.nan
        dH[~ok] = np.nan
        D = dK - dH
        good = np.isfinite(D)
        if good.sum() < 60:
            continue
        trades, day, in_pos = [], 1, 0
        while day + HOLD_D <= nd:
            if np.isfinite(D[day - 1]) and abs(D[day - 1]) > THETA and np.all(np.isfinite(D[day:day + HOLD_D])):
                sg = np.sign(D[day - 1])
                trades.append((sg * dK[day:day + HOLD_D].sum(), -sg * dH[day:day + HOLD_D].sum(), abs(D[day - 1])))
                in_pos += HOLD_D
                day += HOLD_D
            else:
                day += 1
        t = np.array(trades) if trades else np.zeros((0, 3))
        rows.append({
            "kraken": s["kraken"], "hl": s["hl"], "kraken_med_usd_vol_per_day": s["kraken_med_usd_vol"], "days": int(good.sum()),
            "mean_abs_kraken_per_day": float(np.nanmean(np.abs(dK))), "mean_abs_hl_per_day": float(np.nanmean(np.abs(dH))),
            "mean_abs_diff_per_day": float(np.nanmean(np.abs(D))), "corr_daily": float(np.corrcoef(dK[good], dH[good])[0, 1]),
            "n_trades": int(len(trades)), "share_days_in_position": float(in_pos / good.sum()),
            "carry_per_trade": float(t[:, :2].sum(1).mean()) if len(t) else None,
            "kraken_part": float(t[:, 0].mean()) if len(t) else None, "hl_part": float(t[:, 1].mean()) if len(t) else None,
            "signal_abs_per_day": float(t[:, 2].mean()) if len(t) else None,
        })
        trades_all.extend([(a + b) for a, b, _ in trades])
    ta = np.array(trades_all)
    pooled = {"n_coins": len(rows), "n_trades": int(ta.size), "carry_per_trade_mean": float(ta.mean()) if ta.size else None,
              "carry_per_trade_median": float(np.median(ta)) if ta.size else None, "share_trades_negative_carry": float((ta < 0).mean()) if ta.size else None,
              "net_per_trade": {f"cost_{c:.3f}": float(ta.mean() - c) for c in COSTS} if ta.size else None,
              "net_per_day_in_position": {f"cost_{c:.3f}": float((ta.mean() - c) / HOLD_D) for c in COSTS} if ta.size else None,
              "mean_share_days_in_position": float(np.mean([r["share_days_in_position"] for r in rows])) if rows else None}
    out = {"window": "2025-11-11 <= t < 2026-08-01", "theta_in_per_day": THETA, "hold_days": HOLD_D, "costs_round_trip": COSTS, "pooled": pooled, "coins": rows}
    (HERE / "quickcheck_funding_diff.json").write_text(json.dumps(out, indent=1))
    pc = lambda x: "n/a" if x is None else f"{100 * x:+.3f}%"
    print("%-16s %-8s %10s %5s %9s %9s %9s %6s %4s %6s %9s %9s %9s" % ("kraken", "hl", "USDvol/d", "days", "|fK|/d", "|fHL|/d", "|diff|/d", "corr", "n", "inpos", "carry/tr", "K part", "HL part"))
    for r in rows:
        print("%-16s %-8s %10.0f %5d %9s %9s %9s %6.2f %4d %6.2f %9s %9s %9s" % (r["kraken"], r["hl"], r["kraken_med_usd_vol_per_day"], r["days"], pc(r["mean_abs_kraken_per_day"]),
              pc(r["mean_abs_hl_per_day"]), pc(r["mean_abs_diff_per_day"]), r["corr_daily"], r["n_trades"], r["share_days_in_position"], pc(r["carry_per_trade"]), pc(r["kraken_part"]), pc(r["hl_part"])))
    print(json.dumps(pooled, indent=1))
    if "--registry" in sys.argv:
        sys.path.insert(0, str(HERE.parents[2] / "backend"))
        from research import registry

        registry.append_trial(
            "direction.quickcheck_funding_diff", label="exploratory",
            config={"theta_in_per_day": THETA, "hold_days": HOLD_D, "costs_round_trip": list(COSTS), "venues": ["kraken_futures", "hyperliquid"],
                    "universe": "Kraken non-tradfi perps, median USD volume/day in [1e4,1e6), on Hyperliquid, first N by mean |Kraken funding|", "n_coins": len(rows)},
            dataset_window={"from": "2025-11-11", "to_exclusive": "2026-08-01", "data": "funding only (no prices)"},
            metrics=pooled, note="quick check for docs/research/DIRECTION.md; carry only, no price leg, costs are parameters",
            path=HERE / "registry_direction.jsonl",
        )


if __name__ == "__main__":
    main()
