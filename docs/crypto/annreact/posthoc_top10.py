"""Post hoc, descriptive (after C1; decides nothing): the ten events that make 96 % of C1.

Run from `backend/`:   python ../docs/crypto/annreact/posthoc_top10.py
Per event: what printed on Binance in the C1 entry second and exit second (from the per-event prints already fetched by
`python -m crypto.annreact posthoc-sides`; announcements before 2026-07-31, nothing later), and on which venues the
token was LISTED at t0, from instrument METADATA only (listing dates; no price, no ticker, no candle is requested):
  Kraken Futures  GET futures.kraken.com/derivatives/api/v3/instruments   -> PF_<T>USD openingDate (+ mtf, tradeable)
  Kraken spot     GET api.kraken.com/0/public/AssetPairs                  -> NO listing date in the metadata: listed today or not
  OKX (EEA host)  GET eea.okx.com/api/v5/public/instruments SPOT | SWAP   -> listTime
  Bybit           api.bybit.com / api.bybit.eu answer 403 (geo-block) from the sandbox: not determinable here
  Hyperliquid     `meta` (names only) has no listing date. Declared deviation: for a coin present in today's `meta`, one
                  read-only `fundingHistory` query restricted to [t0 - 48 h, t0] (funding records, no price; only their
                  timestamps are parsed; nothing after t0).
Tokens are matched BY TICKER (a homonym on another venue is possible and not checked).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "backend"))
from crypto.annreact import data as io_, rules, study  # noqa: E402
from crypto.thinbook.net import hyperliquid_info  # noqa: E402  (read-only whitelist; the one POST of the crypto tree)
from research import registry  # noqa: E402

UA = {"User-Agent": "research-client/0.1 (public data)"}
H48 = 48 * 3_600_000


def iso(ms) -> str:
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def base_ticker(t: str) -> str:
    return re.sub(r"^(1000000|1000)", "", t)


def venue_metadata() -> dict:
    c = httpx.Client(timeout=60, follow_redirects=True, headers=UA)
    kf = {}
    for i in c.get("https://futures.kraken.com/derivatives/api/v3/instruments").json()["instruments"]:
        s = i.get("symbol", "")
        if s.startswith("PF_") and s.endswith("USD") and i.get("openingDate"):
            kf[s[3:-3]] = {"open_ms": int(datetime.fromisoformat(i["openingDate"].replace("Z", "+00:00")).timestamp() * 1000),
                           "mtf": i.get("mtf"), "tradeable": i.get("tradeable")}
    ks = {}
    for p in c.get("https://api.kraken.com/0/public/AssetPairs").json()["result"].values():
        ws = p.get("wsname") or ""
        if "/" in ws:
            b, q = ws.split("/")
            ks.setdefault(b, []).append(q)
    okx = {"SPOT": {}, "SWAP": {}}
    for typ in okx:
        for i in c.get("https://eea.okx.com/api/v5/public/instruments", params={"instType": typ}).json()["data"]:
            parts = i["instId"].split("-")
            if len(parts) >= 2 and i.get("listTime"):
                okx[typ].setdefault(parts[0], {})[parts[1]] = int(i["listTime"])
    bybit = c.get("https://api.bybit.eu/v5/market/instruments-info", params={"category": "spot"}).status_code
    return {"kraken_futures": kf, "kraken_spot": ks, "okx": okx, "bybit_http_status": bybit}


def hyperliquid_universe() -> dict:
    """Names of the perpetuals in today's `meta` (delisted ones stay in it, flagged); no price in this answer."""
    meta = hyperliquid_info({"type": "meta"}, retries=2)
    return {u["name"]: bool(u.get("isDelisted")) for u in meta.get("universe", []) if isinstance(u, dict) and "name" in u}


def hyperliquid_listed(ticker: str, t0: int, universe: dict):
    """(coin, n) if a funding record exists in [t0 - 48 h, t0] for <T> or k<T>; only the timestamps are parsed.
    Coins absent from today's `meta` are not queried (the endpoint answers an unknown coin with an error)."""
    known = [c for c in (ticker, "k" + ticker) if c in universe]
    for coin in known:
        rows = hyperliquid_info({"type": "fundingHistory", "coin": coin, "startTime": int(t0 - H48), "endTime": int(t0)}, retries=2)
        times = [int(r["time"]) for r in rows or [] if isinstance(r, dict) and "time" in r and int(r["time"]) <= t0]
        if times:
            return coin, len(times), known
    return None, 0, known


def main() -> None:
    if study.S_C1 not in study.studies():
        raise SystemExit("post hoc only after C1")
    tab = pd.read_csv(study.RESULTS / "c1_events.csv")
    p = tab[tab["fam"].isin(rules.PRIMARY_FAMILIES) & tab["G3_300"].notna()].sort_values("G3_300", ascending=False)
    top = p.head(10)
    meta = venue_metadata()
    hl = hyperliquid_universe()
    sanity = {"kraken_futures": "ETH" in meta["kraken_futures"], "kraken_spot": "ETH" in meta["kraken_spot"],
              "okx_spot": "ETH" in meta["okx"]["SPOT"], "okx_swap": "ETH" in meta["okx"]["SWAP"], "hyperliquid": "ETH" in hl,
              "n": {"kraken_futures": len(meta["kraken_futures"]), "kraken_spot_bases": len(meta["kraken_spot"]),
                    "okx_spot_bases": len(meta["okx"]["SPOT"]), "okx_swap_bases": len(meta["okx"]["SWAP"]), "hyperliquid": len(hl)}}
    if not all(v for k, v in sanity.items() if k != "n"):
        raise SystemExit(f"venue metadata sanity check failed: {sanity}")
    rows = []
    for r in top.itertuples():
        t0, tk = int(r.t0), base_ticker(str(r.ticker))
        if io_.day_str(t0 + rules.WINDOW_AFTER_MS) >= rules.HOLDOUT_DAY:
            raise io_.holdout.HoldoutViolation("event window reaches the holdout")
        key = f"{r.fam}_{r.ticker}_{t0}"
        bars = io_.load_bars(key, io_.ROOT / "confirm")
        pre = study.cap.price_before(bars[0], bars[3], t0 // 1000 * 1000, 0)          # last close before s0 (bars of the 180 s before)
        df = pd.read_parquet(io_.ROOT / "confirm_prints" / f"{key}.parquet")
        d = study.entry_exit_detail(df["ts"].to_numpy(), df["price"].to_numpy(), df["qty"].to_numpy(), df["taker_buy"].to_numpy(dtype=bool), t0, pre)
        market = "spot" if r.fam == "FL" else "perp"
        row = {"fam": r.fam, "ticker": r.ticker, "symbol": r.symbol, "market": market, "t0": t0,
               "t0_utc": iso(t0), "G3_300_c1": float(r.G3_300), **d}
        row["at_price_band"] = bool(market == "perp" and d["first_sweep_stops_at_15pct"] and d.get("entry_at_or_above_first_stop"))
        kf = meta["kraken_futures"].get(tk)
        row["kraken_perp"] = ("yes, opened " + iso(kf["open_ms"])[:16] if kf and kf["open_ms"] < t0 else
                              "no: opened later, " + iso(kf["open_ms"])[:16] if kf else "no: absent today")
        row["kraken_perp_mtf"] = None if not kf else kf["mtf"]
        ks = meta["kraken_spot"].get(tk)
        row["kraken_spot_today"] = ("listed today (" + ",".join(sorted(ks)) + "); date not in the metadata") if ks else "absent today"
        for typ, key in (("SPOT", "okx_eea_spot"), ("SWAP", "okx_eea_swap")):
            q = meta["okx"][typ].get(tk)
            if not q:
                row[key] = "no: absent today"
            else:
                first = min(q.values())
                row[key] = ("yes, listed " if first < t0 else "no: listed later, ") + iso(first)[:16]
        coin, n, known = hyperliquid_listed(tk, t0, hl)
        row["hyperliquid_perp"] = (f"yes ({coin}: {n} funding records in the 48 h before t0)" if coin else
                                   "no: in today's meta, but no funding record in the 48 h before t0" if known else "no: absent from today's meta")
        row["bybit"] = f"not determinable from the sandbox (HTTP {meta['bybit_http_status']})"
        row["listed_at_t0_kraken_perp_or_hyperliquid"] = bool(row["kraken_perp"].startswith("yes") or coin)
        row["listed_at_t0_any_checked_venue"] = bool(row["listed_at_t0_kraken_perp_or_hyperliquid"] or row["okx_eea_spot"].startswith("yes")
                                                     or row["okx_eea_swap"].startswith("yes"))
        rows.append(row)
    out = pd.DataFrame(rows)
    out.to_csv(study.RESULTS / "c1_posthoc_top10.csv", index=False)
    res = {"post_hoc": True, "share_of_total_from_top10": float(top["G3_300"].sum() / p["G3_300"].sum()),
           "mean_G3_300_without_top10": float(p["G3_300"].iloc[10:].mean()), "events": rows,
           "n_listed_kraken_perp_at_t0": int(sum(x["kraken_perp"].startswith("yes") for x in rows)),
           "n_listed_hyperliquid_at_t0": int(sum(x["hyperliquid_perp"].startswith("yes") for x in rows)),
           "n_listed_okx_eea_at_t0": int(sum(x["okx_eea_spot"].startswith("yes") or x["okx_eea_swap"].startswith("yes") for x in rows)),
           "n_listed_kraken_spot_today": int(sum(x["kraken_spot_today"].startswith("listed") for x in rows)),
           "n_listed_at_t0_kraken_perp_or_hyperliquid": int(sum(x["listed_at_t0_kraken_perp_or_hyperliquid"] for x in rows)),
           "n_listed_at_t0_any_checked_venue": int(sum(x["listed_at_t0_any_checked_venue"] for x in rows)),
           "n_perp_events": int(sum(x["market"] == "perp" for x in rows)),
           "n_at_price_band": int(sum(x["at_price_band"] for x in rows)),
           "n_spot_first_sweep_stops_at_15pct": int(sum(x["market"] == "spot" and x["first_sweep_stops_at_15pct"] for x in rows)),
           "sanity_ETH": sanity,
           "supersedes": "the previous posthoc_top10 line (pre-price read from the 5-second print window: missing for four events; band flag redefined after looking at the first ten seconds of six of these events)"}
    (study.RESULTS / "c1_posthoc_top10.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial("annreact.posthoc_top10", label="exploratory",
                          config={"post_hoc": True, "what": "the ten events with the largest G(3,300) of C1: prints in the entry and exit "
                                  "second, flat-top (price band) flag, venues where the token was listed at t0 from instrument metadata "
                                  "(no price requested); Hyperliquid via funding-record timestamps in [t0-48h, t0] (declared deviation)"},
                          dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"}, metrics=res,
                          note="post hoc, after C1; descriptive; no variant of C1", path=study.REGISTRY)
    pd.set_option("display.width", 260)
    pd.set_option("display.max_columns", 40)
    pd.set_option("display.max_colwidth", 60)
    print(out[["fam", "ticker", "t0_utc", "G3_300_c1", "pre_price", "onset_second_s", "onset_high_vs_pre", "entry_second_s", "entry_price",
               "entry_max_taker_buy_price", "entry_low_vs_pre", "entry_vs_pre", "entry_distinct_prices", "first_sweep_stops_at_15pct",
               "at_price_band"]].round(5).to_string())
    print(out[["ticker", "entry_usd_taker_buy", "entry_usd_taker_sell", "entry_usd_taker_buy_5s", "exit_price", "exit_min_taker_sell_price",
               "exit_vs_pre", "exit_usd_taker_sell", "exit_usd_taker_buy", "exit_usd_taker_sell_5s"]].round(5).to_string())
    print(out[["ticker", "kraken_perp", "kraken_perp_mtf", "kraken_spot_today", "okx_eea_spot", "okx_eea_swap", "hyperliquid_perp"]].to_string())
    print({k: v for k, v in res.items() if k != "events"})


if __name__ == "__main__":
    main()
