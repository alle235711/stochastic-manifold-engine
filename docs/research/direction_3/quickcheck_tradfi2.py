"""Second quick check for DIRECTION_3 (two studies, each pre-registered before its data are read).

Run from `backend/`:

    python ../docs/research/direction_3/quickcheck_tradfi2.py prereg
    python ../docs/research/direction_3/quickcheck_tradfi2.py fetch DATA_DIR
    python ../docs/research/direction_3/quickcheck_tradfi2.py run-markout DATA_DIR
    python ../docs/research/direction_3/quickcheck_tradfi2.py run-close DATA_DIR

Public data only (GET); rows dated on or after 2026-08-01 are dropped at parse time.

STUDY M - markout of the existing makers on Kraken TradFi perpetuals against an EXTERNAL price
------------------------------------------------------------------------------------------------------------------
Question: do the makers of the Kraken tokenised-stock perpetuals keep the spread they quote, measured against the
price of the same underlying on a liquid venue (Binance USD-M TradFi perpetual, measurement source only)? If they do
not (markout ~ maker fee or below) the spread is the price of adverse selection and quoting there is closed at once;
if they do, 'C2 on an operating venue' (quoting around an external fair value) is a candidate.

Universe U9 and window: as in quickcheck_tradfi.py. Prints: every public execution of the nine `PF_<X>XUSD`
symbols; prints whose maker order type is not Post/Limit (Assignment, Unwind, ...) are excluded and counted; taker
side unknown -> excluded and counted. External price: Binance 1-minute kline close B[m] (minute labelled by its open,
only minutes with trades). For a print at time t in minute m, taker side s (+1 buy, -1 sell), price p:
    F_pre = B[m-1]  (last external minute closed before the print's minute: causal);
    e   = s (p - F_pre) / F_pre                  (distance paid by the taker = margin quoted by the maker);
    mo_k = s (p - B[m+k]) / B[m+k], k in {0, 1, 5, 30}   (maker's P&L per unit notional against the later external
          price: > 0 the maker keeps, < 0 adverse selection ate the margin).
Weights: USD value (PRIMARY) and equal. Splits: session state (RTH/EXT/NIGHT/WEEKEND), size bucket (< 200, 200-1000,
1000-5000, >= 5000 USD), underlying, taker order type. Intervals: day-cluster bootstrap, 2000 draws, seed 20261116.
Descriptive: prints and USD per day, distinct taker orders are not identifiable from the parsed columns (not used),
two-sidedness = |sum of signed USD| / sum of USD per day.
Decision rule KQ4 (fixed now), on the USD-weighted mean of mo_5 over all prints:
    >= +8 bp and CI90 lower end > +4 bp  -> candidate (room for the 2 bp maker fee, price improvement and hedge);
    <= +2 bp (the maker fee)             -> closed at once (the spread is the price of adverse selection);
    in between                           -> not chosen as primary, reported.

STUDY C - end-of-day continuation from predictable rebalancing flows (leveraged ETFs, dealers' gamma)
------------------------------------------------------------------------------------------------------------------
Real price proxy: Binance index-price 1-minute klines of the USD-M TradFi perpetuals (what the index is outside
regular hours is irrelevant here: only regular-session minutes are used). Universe U16: single stocks TSLA, NVDA,
MSTR, COIN, HOOD, CRCL, PLTR, AMZN, GOOGL, META, AAPL, MSFT, INTC, AMD (threshold group S) and ETFs SPY, QQQ (group E).
Sessions: NYSE regular sessions with a full close at 16:00 New York (early closes excluded), from each symbol's first
full week to 2026-07-31. With I(hh:mm) = index close of the minute ENDING at hh:mm New York:
    s  = ln(I(15:30) / I(16:00 of the previous session));
    event if |s| >= theta: group S theta in {3 % (PRIMARY), 2 %, 5 %}; group E theta in {1 % (PRIMARY), 0.5 %, 2 %};
    y1  = sign(s) ln(I(16:00) / I(15:30))            continuation into the close, real price;
    y1p = sign(s) ln(P(15:59 close) / P(15:30 close)) the same on the Binance perpetual (tradeable proxy);
    y2  = sign(s) ln(I(10:00 next session) / I(16:00)) what happens afterwards (reported).
Statistics per cell: events, distinct days, mean and median of y1, y1p, y2, day-cluster bootstrap 90 % CI (2000
draws, seed 20261116). Decision rule KQ3 (fixed now): end-of-day continuation is a candidate only if, in a PRIMARY
cell, mean y1p >= 0.25 % and the CI90 lower end > 0.10 %. Cells counted: 6.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from quickcheck_tradfi import (BINANCE, CUTOFF_MS, MIN, REGISTRY, SEED, U9, _get_zip, _parse_kline_zip, cal,  # noqa: E402
                               days_of_month, fk, log, months, ms, registry)
from quickcheck_tradfi_run import STATES, cluster_ci, session_states  # noqa: E402

U16 = {  # underlying -> (Binance symbol, first day in the archive, group)
    "TSLA": ("TSLAUSDT", "2026-01-28", "S"), "NVDA": ("NVDAUSDT", "2026-03-26", "S"),
    "MSTR": ("MSTRUSDT", "2026-02-09", "S"), "COIN": ("COINUSDT", "2026-02-09", "S"),
    "HOOD": ("HOODUSDT", "2026-02-02", "S"), "CRCL": ("CRCLUSDT", "2026-02-09", "S"),
    "PLTR": ("PLTRUSDT", "2026-02-09", "S"), "AMZN": ("AMZNUSDT", "2026-02-09", "S"),
    "GOOGL": ("GOOGLUSDT", "2026-03-26", "S"), "META": ("METAUSDT", "2026-03-26", "S"),
    "AAPL": ("AAPLUSDT", "2026-04-06", "S"), "MSFT": ("MSFTUSDT", "2026-04-20", "S"),
    "INTC": ("INTCUSDT", "2026-02-02", "S"), "AMD": ("AMDUSDT", "2026-05-06", "S"),
    "SPY": ("SPYUSDT", "2026-04-06", "E"), "QQQ": ("QQQUSDT", "2026-04-06", "E"),
}
THETA = {"S": (0.03, 0.02, 0.05), "E": (0.01, 0.005, 0.02)}

PREREG_M = {
    "universe": {k: v[0] for k, v in U9.items()}, "external_price": "Binance USD-M 1m kline close (measurement only)",
    "prints": "all public executions; maker type Post/Limit only; unknown taker side excluded; both counted",
    "definitions": {"F_pre": "B[m-1]", "e": "s(p-F_pre)/F_pre", "mo_k": "s(p-B[m+k])/B[m+k], k in 0,1,5,30"},
    "weights": ["usd (primary)", "equal"], "splits": ["state", "size bucket", "underlying", "taker order type"],
    "bootstrap": {"cluster": "UTC day", "draws": 2000, "seed": SEED, "ci": 0.90},
    "decision_rule_KQ4": "USD-weighted mean mo_5: >= +8bp and CI90 lower > +4bp -> candidate; <= +2bp -> closed at "
                         "once; in between -> not primary",
}
PREREG_C = {
    "universe": {k: (v[0], v[2]) for k, v in U16.items()}, "price": "Binance index-price 1m klines, regular session",
    "signal": "s = ln(I(15:30)/I(prev 16:00)); event |s| >= theta", "theta": THETA, "primary": {"S": 0.03, "E": 0.01},
    "outcomes": {"y1": "sign(s) ln(I(16:00)/I(15:30))", "y1p": "same on the Binance perpetual closes",
                 "y2": "sign(s) ln(I(10:00 next)/I(16:00))"},
    "bootstrap": {"cluster": "session day", "draws": 2000, "seed": SEED, "ci": 0.90},
    "decision_rule_KQ3": "candidate only if a primary cell has mean y1p >= 0.25% and CI90 lower > 0.10%",
    "cells": 6,
}


# ── fetch ────────────────────────────────────────────────────────────────────────────────────────────────────────
def fetch(root: Path) -> None:
    n = len(registry.read_trials(REGISTRY))
    if n < 4:
        raise SystemExit("pre-registration lines of studies M and C missing: run `prereg` first")

    def kraken_exec(und: str) -> None:
        ksym, k_open, _, b_first, _ = U9[und]
        path = root / "kraken" / f"{ksym}_executions.parquet"
        if path.exists():
            return
        cl = fk.PublicGet(max_rps=4.0)
        a = max(ms(k_open), ms(b_first)) + 86_400_000
        parts, pages = [], 0
        step = 7 * 86_400_000
        cur = a
        while cur < CUTOFF_MS:
            df, info = fk.fetch_executions_window(cl, ksym, cur, min(cur + step, CUTOFF_MS))
            parts.append(df)
            pages += info["pages"]
            cur += step
        df = pd.concat(parts, ignore_index=True).drop_duplicates("uid")
        assert df.empty or int(df["ts_ms"].max()) < CUTOFF_MS
        df.to_parquet(path, index=False)
        log(f"kraken {ksym} executions: {len(df)} prints ({pages} pages)")
        cl.close()

    def binance_extra() -> None:
        out = root / "binance"
        client = httpx.Client(timeout=120, follow_redirects=True)
        for und, (sym, first, _) in U16.items():
            for kind in ("klines", "indexPriceKlines"):
                path = out / f"{sym}_{kind}.parquet"
                if path.exists():
                    continue
                parts = []
                for month in months(first):
                    data = _get_zip(client, f"{BINANCE}/monthly/{kind}/{sym}/1m/{sym}-1m-{month}.zip")
                    if data is not None:
                        parts.append(_parse_kline_zip(data, f"{sym} {kind} {month}"))
                        continue
                    for day in days_of_month(month, first):
                        data = _get_zip(client, f"{BINANCE}/daily/{kind}/{sym}/1m/{sym}-1m-{day}.zip")
                        if data is not None:
                            parts.append(_parse_kline_zip(data, f"{sym} {kind} {day}"))
                df = pd.concat(parts, ignore_index=True).drop_duplicates("open_time").sort_values("open_time")
                assert df["open_time"].max() < CUTOFF_MS
                df.to_parquet(path, index=False)
                log(f"binance {sym} {kind}: {len(df)} rows")

    with ThreadPoolExecutor(4) as ex:
        futs = [ex.submit(kraken_exec, u) for u in U9] + [ex.submit(binance_extra)]
        for f in futs:
            f.result()
    log("fetch done")


# ── study M ──────────────────────────────────────────────────────────────────────────────────────────────────────
SIZE_EDGES = (0.0, 200.0, 1000.0, 5000.0, float("inf"))
SIZE_NAMES = ("<200", "200-1000", "1000-5000", ">=5000")
KS = (0, 1, 5, 30)


def markout_frame(root: Path, und: str) -> tuple:
    ksym, k_open, bsym, b_first, _ = U9[und]
    start = max(ms(k_open), ms(b_first)) + 86_400_000
    ex = pd.read_parquet(root / "kraken" / f"{ksym}_executions.parquet")
    n_all = len(ex)
    book = ex["maker_order_type"].str.lower().isin(("post", "limit", "lmt", "post_only"))
    sided = ex["taker_side"] != 0
    counts = {"prints": int(n_all), "excluded_maker_type": int((~book).sum()),
              "excluded_no_side": int((book & ~sided).sum()),
              "maker_types": ex["maker_order_type"].value_counts().to_dict(),
              "taker_types": ex["taker_order_type"].value_counts().to_dict()}
    ex = ex[book & sided].copy()
    bk = pd.read_parquet(root / "binance" / f"{bsym}_klines.parquet")
    bk = bk[bk["count"] > 0]
    n = int((CUTOFF_MS - start) // MIN)
    b = np.full(n, np.nan)
    i = ((bk["open_time"].to_numpy() - start) // MIN).astype(np.int64)
    ok = (i >= 0) & (i < n)
    b[i[ok]] = bk["close"].to_numpy()[ok]
    grid = start + MIN * np.arange(n, dtype=np.int64)
    st, _, _ = session_states(grid)
    m = ((ex["ts_ms"].to_numpy() - start) // MIN).astype(np.int64)
    keep = (m >= 1) & (m + 30 < n)
    ex, m = ex[keep], m[keep]
    s, p = ex["taker_side"].to_numpy().astype(float), ex["price"].to_numpy()
    out = pd.DataFrame({
        "und": und, "day": (ex["ts_ms"].to_numpy() // 86_400_000), "usd": ex["usd_value"].to_numpy(),
        "state": st[m], "taker_type": ex["taker_order_type"].to_numpy(), "side": s,
        "e": s * (p - b[m - 1]) / b[m - 1],
    })
    for k in KS:
        out[f"mo{k}"] = s * (p - b[m + k]) / b[m + k]
    return out, counts


def wmean_ci(df: pd.DataFrame, col: str, weight: str = "usd") -> dict:
    x = df[[col, weight, "day"]].dropna()
    if len(x) < 30:
        return {"n": int(len(x))}
    w = x[weight].to_numpy() if weight else np.ones(len(x))
    v, d = x[col].to_numpy(), x["day"].to_numpy()
    uniq, inv = np.unique(d, return_inverse=True)
    num = np.bincount(inv, weights=w * v, minlength=uniq.size)
    den = np.bincount(inv, weights=w, minlength=uniq.size)
    rng = np.random.default_rng(SEED)
    pick = rng.integers(0, uniq.size, size=(2000, uniq.size))
    boot = num[pick].sum(1) / den[pick].sum(1)
    return {"n": int(len(x)), "days": int(uniq.size), "mean": float(num.sum() / den.sum()),
            "ci90": [float(np.quantile(boot, 0.05)), float(np.quantile(boot, 0.95))]}


def run_markout(root: Path) -> None:
    frames, counts = [], {}
    for und in U9:
        f, c = markout_frame(root, und)
        frames.append(f)
        counts[und] = c
    df = pd.concat(frames, ignore_index=True)
    df["one"] = 1.0
    df["size"] = pd.cut(df["usd"], SIZE_EDGES, labels=SIZE_NAMES, right=False).astype(str)
    cols = ["e"] + [f"mo{k}" for k in KS]
    res = {"counts": counts, "prints_used": int(len(df)), "usd_total": float(df["usd"].sum()),
           "days": int(df["day"].nunique()),
           "all_usd_weighted": {c: wmean_ci(df, c) for c in cols},
           "all_equal_weighted": {c: wmean_ci(df, c, "one") for c in cols}}
    for key, col in (("by_state", "state"), ("by_size", "size"), ("by_underlying", "und"), ("by_taker_type", "taker_type")):
        res[key] = {}
        for name, g in df.groupby(col):
            label = STATES[int(name)] if col == "state" else str(name)
            res[key][label] = {"prints": int(len(g)), "usd": float(g["usd"].sum()),
                               **{c: wmean_ci(g, c) for c in ("e", "mo1", "mo5", "mo30")}}
    daily = df.assign(signed=df["usd"] * df["side"]).groupby(["und", "day"]).agg(usd=("usd", "sum"), net=("signed", "sum"), n=("usd", "size"))
    res["per_day"] = {u: {"usd": float(g["usd"].mean()), "prints": float(g["n"].mean()),
                          "two_sidedness": float((g["net"].abs() / g["usd"]).median())}
                      for u, g in daily.groupby(level=0)}
    mo5 = res["all_usd_weighted"]["mo5"]
    verdict = ("candidate" if (mo5["mean"] >= 0.0008 and mo5["ci90"][0] > 0.0004) else
               "closed" if mo5["mean"] <= 0.0002 else "not primary")
    res["decision_KQ4"] = verdict
    (HERE / "quickcheck_markout.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial("direction3.quickcheck_markout", label="exploratory", config=PREREG_M,
                          dataset_window={"start": "2026-02-07", "end_exclusive": "2026-08-01"},
                          metrics={k: res[k] for k in ("prints_used", "usd_total", "days", "all_usd_weighted",
                                                       "all_equal_weighted", "by_state", "by_size", "decision_KQ4")},
                          note="markout of the existing makers of Kraken TradFi perpetuals against the Binance price",
                          path=REGISTRY)
    log(f"KQ4: {verdict}; mo5 = {mo5}")


# ── study C ──────────────────────────────────────────────────────────────────────────────────────────────────────
def close_rows(root: Path, und: str) -> list:
    sym, first, group = U16[und]
    idx = pd.read_parquet(root / "binance" / f"{sym}_indexPriceKlines.parquet").set_index("open_time")["close"]
    prp = pd.read_parquet(root / "binance" / f"{sym}_klines.parquet").set_index("open_time")["close"]
    from datetime import date
    d0 = date.fromisoformat(first) + timedelta(days=7)
    sess = [(o // 1_000_000, c // 1_000_000) for o, c in cal.sessions(d0, date(2026, 7, 31))]
    sess = [(o, c) for o, c in sess if c - o == 390 * MIN and c <= CUTOFF_MS]  # full sessions only
    rows = []
    for k in range(1, len(sess) - 1):
        o, c = sess[k]
        prev_c, next_o = sess[k - 1][1], sess[k + 1][0]

        def at(series, t_end):  # close of the minute ENDING at t_end
            return series.get(t_end - MIN, np.nan)

        i1530, i1600, ip, i10 = at(idx, c - 30 * MIN), at(idx, c), at(idx, prev_c), at(idx, next_o + 30 * MIN)
        p1530, p1559 = at(prp, c - 30 * MIN), at(prp, c)
        if not np.isfinite([i1530, i1600, ip]).all():
            continue
        s = float(np.log(i1530 / ip))
        sg = np.sign(s)
        rows.append({"und": und, "group": group, "day": int(o // 86_400_000), "s": s,
                     "y1": float(sg * np.log(i1600 / i1530)),
                     "y1p": float(sg * np.log(p1559 / p1530)) if np.isfinite([p1530, p1559]).all() else np.nan,
                     "y2": float(sg * np.log(i10 / i1600)) if np.isfinite(i10) else np.nan})
    return rows


def run_close(root: Path) -> None:
    rows = []
    for und in U16:
        rows += close_rows(root, und)
    df = pd.DataFrame(rows)
    res = {"stock_days": int(len(df)), "sessions": int(df["day"].nunique()), "cells": {}}
    best_primary = False
    for group, thetas in THETA.items():
        g = df[df["group"] == group]
        res[f"sd_s_{group}"] = float(g["s"].std())
        res[f"sd_last30_{group}"] = float(g["y1"].std())
        for th in thetas:
            ev = g[g["s"].abs() >= th]
            cell = {"events": int(len(ev)), "days": int(ev["day"].nunique())}
            for c in ("y1", "y1p", "y2"):
                x = ev[[c, "day"]].dropna()
                if len(x) >= 10:
                    cell[c] = {"n": int(len(x)), "mean": float(x[c].mean()), "median": float(x[c].median()),
                               "sd": float(x[c].std()), "ci90": cluster_ci(x[c].to_numpy(), x["day"].to_numpy())}
            res["cells"][f"{group}_{th}"] = cell
            if th == thetas[0] and "y1p" in cell and cell["y1p"]["mean"] >= 0.0025 and cell["y1p"]["ci90"][0] > 0.0010:
                best_primary = True
    res["decision_KQ3"] = "candidate" if best_primary else "not a candidate"
    (HERE / "quickcheck_close.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial("direction3.quickcheck_close", label="exploratory", config=PREREG_C,
                          dataset_window={"start": "2026-02-04", "end_exclusive": "2026-08-01"}, metrics=res,
                          note="end-of-day continuation after large intraday moves (rebalancing flows)", path=REGISTRY)
    log(f"KQ3: {res['decision_KQ3']}")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prereg":
        if len(registry.read_trials(REGISTRY)) != 2:
            raise SystemExit("expected exactly the two lines of the first quick check in the registry")
        for study, cfg in (("direction3.quickcheck_markout.prereg", PREREG_M), ("direction3.quickcheck_close.prereg", PREREG_C)):
            e = registry.append_trial(study, label="exploratory", config=cfg,
                                      dataset_window={"start": "2026-01-28", "end_exclusive": "2026-08-01"},
                                      metrics={"status": "pre-registration; data of this study not read yet"},
                                      note="written before the executions / the extra index klines were downloaded", path=REGISTRY)
            print(study, e["entry_hash"])
    elif cmd == "fetch":
        fetch(Path(sys.argv[2]))
    elif cmd == "run-markout":
        run_markout(Path(sys.argv[2]))
    elif cmd == "run-close":
        run_close(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
