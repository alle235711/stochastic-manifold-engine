"""Quick check for DIRECTION_3 (study P): deep passive quotes on the Kraken TradFi perpetuals, strict fill rule.

Run from `backend/`:
    python ../docs/research/direction_3/quickcheck_deepquotes.py prereg
    python ../docs/research/direction_3/quickcheck_deepquotes.py run DATA_DIR

STATUS OF THIS STUDY. Quoting on thin Kraken books and hedging elsewhere is the family of a CLOSED direction
(THINBOOK) and of the variant E that DIRECTION_2 excluded. It is measured here only to know whether the fact found by
study M (market orders pay 21 bp and liquidations 49 bp to the makers, IoC takers take 8 bp back) leaves anything for
a quote that only sweeps can reach. It does not choose a direction by itself.

PRE-REGISTRATION (written before the first run)
------------------------------------------------------------------------------------------------------------------
Data: the public executions of the nine `PF_<X>XUSD` symbols (as study M) and the Binance 1-minute klines of the
same underlyings (close, high, low) as external price. Window as study M.
Quotes: at the start of every minute m with F = B_close[m-1] available, a bid at F(1-delta) and an ask at F(1+delta),
S USD each, cancelled at the end of the minute (so the anchor is 0-60 s stale: no speed is assumed).
delta in {10, 20, 30, 50, 75, 100, 150} bp; S in {250 (PRIMARY), 100, 500}.
Real fills (project rule, volume variant): a book print (maker type Post/Limit) with taker SELL at a price STRICTLY
below our bid fills the bid for min(S, USD printed strictly through) at OUR price; symmetric for the ask. Never on touch.
Phantom fills (always adverse; conditioned so that they can only hurt): if during minute m the external price trades
through our bid by more than 10 bp (Binance low[m] <= bid (1 - 0.0010)) the unfilled part of the bid is filled at our
bid; symmetric with high[m] for the ask. (An arbitrageur with a 5 bp fee takes a quote that is 10 bp stale.)
Valuation of every fill: hedge in the NEXT minute at the WORST external price (a bought position is sold at
low[m+1], a sold one bought at high[m+1]), hedge cost 6.5 bp (4.5 fee + 2 half spread), Kraken maker fee 2 bp.
    edge_in = s (hedge - fill) / F - 0.0002 - 0.00065      (s = +1 bought, -1 sold)
Unwinding the pair, two scenarios: U1 passive = 8.5 bp; U2 taker = 5 bp + the symbol's USD-weighted mean distance
paid by Market-order takers (study M's e) + 6.5 bp.
Reported per delta and S: real / phantom fills, USD filled per day, mean edge_in of real and of phantom fills, net
USD per day over the nine symbols under U1 and U2, months with positive net, share of the net made by the 5 best days.
Decision rule KQ6 (fixed now): the family is worth reporting to the user as an option only if some delta has, at
S = 250, net under U2 >= 3 USD per day over the nine symbols, positive in at least 5 of the 6 calendar months, with
less than 50 % of the total from the 5 best days. Otherwise: not worth reopening.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from quickcheck_tradfi import CUTOFF_MS, MIN, REGISTRY, U9, ms, registry  # noqa: E402

DELTAS_BP = (10, 20, 30, 50, 75, 100, 150)
SIZES = (250.0, 100.0, 500.0)
PHANTOM = 0.0010
FEE_MAKER, HEDGE = 0.0002, 0.00065
PREREG = {
    "status": "family of a closed direction (THINBOOK / DIRECTION_2 variant E): measured to know, not to choose",
    "quotes": "bid F(1-delta), ask F(1+delta), F = Binance close of the previous minute, S USD, one minute",
    "delta_bp": list(DELTAS_BP), "size_usd": list(SIZES), "primary_size": 250,
    "real_fill": "book print strictly through our price, min(S, USD through), at our price",
    "phantom_fill": "external low/high of the minute through our quote by > 10 bp -> unfilled part filled (adverse)",
    "valuation": "hedge next minute at the worst external price; maker fee 2 bp; hedge 6.5 bp",
    "unwind": {"U1": "8.5 bp", "U2": "5 bp + symbol's mean Market-order distance + 6.5 bp"},
    "decision_rule_KQ6": "worth reporting only if some delta at S=250 has net(U2) >= 3 USD/day on the nine symbols, "
                         "positive in >= 5 of 6 months, top-5 days < 50% of the total",
}


def simulate(root: Path, und: str, market_e: float):
    ksym, k_open, bsym, b_first, _ = U9[und]
    start = max(ms(k_open), ms(b_first)) + 86_400_000
    n = int((CUTOFF_MS - start) // MIN)
    bk = pd.read_parquet(root / "binance" / f"{bsym}_klines.parquet")
    bk = bk[bk["count"] > 0]
    i = ((bk["open_time"].to_numpy() - start) // MIN).astype(np.int64)
    ok = (i >= 0) & (i < n)
    c, h, lo = (np.full(n, np.nan) for _ in range(3))
    c[i[ok]], h[i[ok]], lo[i[ok]] = bk["close"].to_numpy()[ok], bk["high"].to_numpy()[ok], bk["low"].to_numpy()[ok]
    ex = pd.read_parquet(root / "kraken" / f"{ksym}_executions.parquet")
    ex = ex[ex["maker_order_type"].isin(("Post", "Limit")) & (ex["taker_side"] != 0)]
    m = ((ex["ts_ms"].to_numpy() - start) // MIN).astype(np.int64)
    keep = (m >= 1) & (m + 1 < n)
    ex, m = ex[keep], m[keep]
    p, usd, side = ex["price"].to_numpy(), ex["usd_value"].to_numpy(), ex["taker_side"].to_numpy()
    F = np.full(n, np.nan)
    F[1:] = c[:-1]
    rows = []
    valid = np.isfinite(F) & np.isfinite(np.r_[h[1:], np.nan]) & np.isfinite(np.r_[lo[1:], np.nan]) & np.isfinite(h) & np.isfinite(lo)
    nxt_h, nxt_lo = np.r_[h[1:], np.nan], np.r_[lo[1:], np.nan]
    day = (start + MIN * np.arange(n)) // 86_400_000
    for dbp in DELTAS_BP:
        d = dbp * 1e-4
        bid, ask = F * (1 - d), F * (1 + d)
        # USD printed strictly through, per minute and side
        thr_bid = np.bincount(m[(side == -1) & (p < bid[m])], weights=usd[(side == -1) & (p < bid[m])], minlength=n)
        thr_ask = np.bincount(m[(side == 1) & (p > ask[m])], weights=usd[(side == 1) & (p > ask[m])], minlength=n)
        for S in SIZES:
            for sgn, thr, quote, ph, hedge in ((+1, thr_bid, bid, lo <= bid * (1 - PHANTOM), nxt_lo),
                                               (-1, thr_ask, ask, h >= ask * (1 + PHANTOM), nxt_h)):
                real = np.where(valid, np.minimum(S, thr), 0.0)
                phantom = np.where(valid & ph, S - real, 0.0)
                edge = sgn * (hedge - quote) / F - FEE_MAKER - HEDGE          # per unit notional, both kinds
                for kind, q in (("real", real), ("phantom", phantom)):
                    idx = np.flatnonzero(q > 0)
                    if idx.size:
                        rows.append(pd.DataFrame({"und": und, "delta": dbp, "S": S, "kind": kind, "day": day[idx],
                                                  "usd": q[idx], "edge": edge[idx], "u2": 0.0005 + market_e + HEDGE}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(), n / 1440.0


def cmd_run(root: Path) -> None:
    mk = json.loads((HERE / "quickcheck_markout.json").read_text())
    frames, days = [], {}
    for und in U9:
        # the symbol's Market-order distance: recomputed from the prints (study M stored it only pooled by type)
        me = market_distance(root, und)
        f, nd = simulate(root, und, me)
        frames.append(f)
        days[und] = nd
    df = pd.concat(frames, ignore_index=True)
    ndays = max(days.values())
    df["pnl_in"] = df["usd"] * df["edge"]
    df["net_u1"] = df["pnl_in"] - df["usd"] * 0.00085
    df["net_u2"] = df["pnl_in"] - df["usd"] * df["u2"]
    df["month"] = pd.to_datetime(df["day"] * 86_400_000, unit="ms").dt.strftime("%Y-%m")
    res, worth = {}, False
    for (dbp, S), g in df.groupby(["delta", "S"]):
        r = {}
        for kind, k in g.groupby("kind"):
            r[kind] = {"fills": int(len(k)), "usd_per_day": float(k["usd"].sum() / ndays),
                       "mean_edge_bp": float((k["pnl_in"].sum() / k["usd"].sum()) * 1e4)}
        for col in ("net_u1", "net_u2"):
            tot = g[col].sum()
            bd = g.groupby("day")[col].sum()
            bm = g.groupby("month")[col].sum()
            r[col] = {"usd_per_day": float(tot / ndays), "months_positive": int((bm > 0).sum()), "months": int(len(bm)),
                      "top5_days_share": float(bd.nlargest(5).sum() / tot) if tot > 0 else None,
                      "real_only_usd_per_day": float(g.loc[g["kind"] == "real", col].sum() / ndays)}
        res[f"d{dbp}_S{int(S)}"] = r
        u2 = r["net_u2"]
        if S == 250 and u2["usd_per_day"] >= 3 and u2["months_positive"] >= 5 and (u2["top5_days_share"] or 1) < 0.5:
            worth = True
    res["decision_KQ6"] = "worth reporting" if worth else "not worth reopening"
    res["days"] = ndays
    (HERE / "quickcheck_deepquotes.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial("direction3.quickcheck_deepquotes", label="exploratory", config=PREREG,
                          dataset_window={"start": "2026-02-07", "end_exclusive": "2026-08-01"}, metrics=res,
                          note="deep passive quotes on Kraken TradFi perpetuals; family of a closed direction", path=REGISTRY)
    for k, r in res.items():
        if isinstance(r, dict) and k.endswith("S250"):
            print(k, {a: ({x: (round(y, 2) if isinstance(y, float) else y) for x, y in b.items()}) for a, b in r.items()})
    print("KQ6:", res["decision_KQ6"])


def market_distance(root: Path, und: str) -> float:
    ksym, k_open, bsym, b_first, _ = U9[und]
    start = max(ms(k_open), ms(b_first)) + 86_400_000
    n = int((CUTOFF_MS - start) // MIN)
    bk = pd.read_parquet(root / "binance" / f"{bsym}_klines.parquet")
    bk = bk[bk["count"] > 0]
    c = np.full(n, np.nan)
    i = ((bk["open_time"].to_numpy() - start) // MIN).astype(np.int64)
    ok = (i >= 0) & (i < n)
    c[i[ok]] = bk["close"].to_numpy()[ok]
    ex = pd.read_parquet(root / "kraken" / f"{ksym}_executions.parquet")
    ex = ex[(ex["taker_order_type"] == "Market") & ex["maker_order_type"].isin(("Post", "Limit")) & (ex["taker_side"] != 0)]
    m = ((ex["ts_ms"].to_numpy() - start) // MIN).astype(np.int64)
    keep = (m >= 1) & (m < n)
    ex, m = ex[keep], m[keep]
    e = ex["taker_side"].to_numpy() * (ex["price"].to_numpy() - c[m - 1]) / c[m - 1]
    w = ex["usd_value"].to_numpy()
    good = np.isfinite(e)
    return float((e[good] * w[good]).sum() / w[good].sum())


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prereg":
        e = registry.append_trial("direction3.quickcheck_deepquotes.prereg", label="exploratory", config=PREREG,
                                  dataset_window={"start": "2026-02-07", "end_exclusive": "2026-08-01"},
                                  metrics={"status": "pre-registration; not run yet"},
                                  note="written before the first run", path=REGISTRY)
        print(e["entry_hash"])
    elif cmd == "run":
        cmd_run(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
