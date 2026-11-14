# flake8: noqa: E501
"""
docs/research/direction_2/quickcheck_forced_flow.py — quick check V1 behind docs/research/DIRECTION_2.md (2026-11-14).

Question: on liquid Binance USDⓈ-M perpetuals, does a large 5-minute price move REVERT more when it comes with a
fall of open interest (positions closed: deleveraging / liquidations = forced flow) than when it comes with a rise of
open interest (positions opened = speculative / possibly informed flow)? And is the reversal of the "forced" class
larger than a pessimistic taker round trip?

Data (public, no keys): data.binance.vision — monthly 5m klines `futures/um/monthly/klines/<S>/5m/` and daily
`futures/um/daily/metrics/<S>/` (5-minute open interest `sum_open_interest`, in coins). Window: 2022-01-01 <= t <
2025-01-01, i.e. inside the discovery period of `explore_v1` (2025-01 -> 2026-07 is left untouched as a future
validation window; nothing on or after 2026-08-01 is requested). `crypto.holdout.assert_window` is called on the
requested window and every parsed timestamp is re-checked against 2025-01-01.

PRE-DECLARED (this docstring and PREREG below are written and registered BEFORE any price or OI is downloaded):
  Universe: the 40 Binance USDT perpetuals with the largest median daily quote volume over 2022-2024 (explore_v1
    1h klines, via research.datakit.loader) among those listed before 2021-12-01 whose base coin has a crypto
    perpetual PF_<BASE>USD on Kraken Futures today (instrument list of 2026-11-14; survivorship declared).
  Bars: 5 minutes, close C_t at close time T_t = open_time + 5 min. r_t = ln(C_t / C_{t-1}).
    sigma_t = std of r over the previous 288 bars (>= 250 valid), z_t = r_t / sigma_t.
    OI_t = sum_open_interest with create_time == T_t (missing -> event discarded and counted).
    dOI_t = OI_t / OI_{t-1} - 1; zOI_t = dOI_t / std(dOI over the previous 288 bars, >= 250 valid).
  Event: |z_t| >= Z, Z in {4, 6}; declustered per symbol: no new event within 12 bars after an event.
    15-minute variant ("w3"): r over 3 bars, sigma*sqrt(3), dOI over 3 bars, standardised the same way.
  Class (primary, standardised): F (forced) zOI <= -2; S (speculative) zOI >= +2; N otherwise.
    Secondary (absolute): F dOI <= -1 %, S dOI >= +1 %.
  Outcome: entry at C_{t+d}, d in {0, 1} bars (d = 1 primary: a slow bot, and a guard against a one-period
    misalignment of the OI timestamp); exit at C_{t+d+h}, h in {1, 3, 12, 48} bars (5 m, 15 m, 1 h, 4 h).
    Reversal return R = -sign(r_t) * (C_{t+d+h} / C_{t+d} - 1) (fraction of notional, gross).
  PRIMARY CELL: Z = 4, 5-minute event, standardised class, d = 1, h = 12 (1 h).
  Statistics: mean R per class with a cluster bootstrap by UTC day (2000 draws, seed 20261114); F - S on the same
    draws; by year, by sign of the move; costs as PARAMETERS c in {0.10, 0.20, 0.30} % round trip (Kraken taker
    0.05 % per side + half spread / slippage), net = R - c.
  Daily book (rough): per UTC day the sum over event-bars of the mean net R of the events of that bar (one unit of
    notional per event-bar, overlaps ignored): mean, sd, SR_d, Kelly growth g* = SR_d^2 / 2 and leverage mu/sd^2.
  Decision rules for THIS session (declared before the numbers):
    K1 — if the primary cell's F mean gross reversal is <= 0.30 % (the pessimistic round trip), the event class
         does not pay a taker round trip: the direction is NOT chosen as "taker after forced flow".
    K2 — if the 90 % bootstrap interval of F - S (primary cell) contains or is below 0, the open-interest split does
         not discriminate: the forced/informed mechanism is NOT supported, and the document says so.
  Nothing else is evaluated; any further cell is a new trial and is registered as such.

Run (from backend/):
  python ../docs/research/direction_2/quickcheck_forced_flow.py prereg
  python ../docs/research/direction_2/quickcheck_forced_flow.py fetch <workdir>
  python ../docs/research/direction_2/quickcheck_forced_flow.py run <workdir> [--registry]
"""
from __future__ import annotations

import io
import json
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "registry_direction2.jsonl"
OUT_JSON = HERE / "quickcheck_forced_flow.json"
STUDY = "direction2.quickcheck_forced_flow"

START = datetime(2022, 1, 1, tzinfo=timezone.utc)
END = datetime(2025, 1, 1, tzinfo=timezone.utc)  # exclusive; discovery only
BASE = "https://data.binance.vision"

UNIVERSE = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "BNBUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT",
    "1000SHIBUSDT", "NEARUSDT", "DOTUSDT", "ETCUSDT", "FILUSDT", "GALAUSDT", "BCHUSDT", "ATOMUSDT", "CRVUSDT",
    "DYDXUSDT", "SANDUSDT", "AXSUSDT", "AAVEUSDT", "UNIUSDT", "RUNEUSDT", "TRXUSDT", "MANAUSDT", "CHZUSDT", "TRBUSDT",
    "SUSHIUSDT", "ALGOUSDT", "GRTUSDT", "ENSUSDT", "XLMUSDT", "ICPUSDT", "SNXUSDT", "ZECUSDT", "XMRUSDT", "EGLDUSDT",
    "COMPUSDT",
]

PREREG = {
    "question": "reversal after large 5m moves on liquid perps, split by concurrent open-interest change",
    "universe": UNIVERSE,
    "universe_rule": "top 40 by median daily quote volume 2022-2024 (explore_v1 1h), listed before 2021-12-01, base has a crypto PF_<BASE>USD on Kraken Futures (list of 2026-11-14)",
    "window": [START.isoformat(), END.isoformat()],
    "bars": "5m; r=ln(C_t/C_{t-1}); sigma over previous 288 bars (>=250); z=r/sigma",
    "oi": "sum_open_interest (coins) with create_time == bar close time; dOI=OI_t/OI_{t-1}-1; zOI over previous 288 bars",
    "events": {"Z": [4, 6], "windows": ["w1 (5m)", "w3 (15m)"], "decluster_bars": 12},
    "classes": {"primary": "zOI<=-2 F, zOI>=+2 S, else N", "secondary": "dOI<=-1% F, dOI>=+1% S"},
    "outcome": {"d_bars": [0, 1], "h_bars": [1, 3, 12, 48], "R": "-sign(r_t)*(C_{t+d+h}/C_{t+d}-1)"},
    "primary_cell": {"Z": 4, "window": "w1", "class": "standardised", "d": 1, "h": 12},
    "stats": {"bootstrap": "cluster by UTC day", "draws": 2000, "seed": 20261114, "interval": 0.90},
    "costs_round_trip": [0.0010, 0.0020, 0.0030],
    "decision_rules": {
        "K1": "primary-cell F mean gross reversal <= 0.30% -> not chosen as taker-after-forced-flow",
        "K2": "90% CI of F-S in primary cell contains or is below 0 -> mechanism not supported",
    },
}

Z_LIST = (4.0, 6.0)
D_LIST = (0, 1)
H_LIST = (1, 3, 12, 48)
COSTS = (0.0010, 0.0020, 0.0030)
SEED = 20261114
DRAWS = 2000
CUTOFF_MS = int(END.timestamp() * 1000)


# ───────────────────────── registry ─────────────────────────
def _registry():
    sys.path.insert(0, str(HERE.parents[2] / "backend"))
    from research.registry import append_trial  # noqa: E402

    return append_trial


def prereg() -> None:
    append_trial = _registry()
    e = append_trial(
        STUDY + ".prereg",
        label="exploratory",
        metrics={"status": "pre-registration; no price or open interest downloaded yet"},
        config=PREREG,
        dataset_window={"start": START.isoformat(), "end_exclusive": END.isoformat(), "source": "data.binance.vision"},
        note="DIRECTION_2 V1: cells and decision rules declared before any download",
        path=REGISTRY,
    )
    print(e["entry_hash"])


# ───────────────────────── fetch ─────────────────────────
def _months():
    m, out = date(START.year, START.month, 1), []
    while m < END.date():
        out.append(f"{m.year:04d}-{m.month:02d}")
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    return out


def _days():
    d, out = START.date(), []
    while d < END.date():
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _keys():
    keys = []
    for s in UNIVERSE:
        keys += [f"data/futures/um/monthly/klines/{s}/5m/{s}-5m-{m}.zip" for m in _months()]
        keys += [f"data/futures/um/daily/metrics/{s}/{s}-metrics-{d}.zip" for d in _days()]
    return keys


def fetch(workdir: Path) -> None:
    import hashlib

    import httpx

    sys.path.insert(0, str(HERE.parents[2] / "backend"))
    from crypto.holdout import assert_window  # noqa: E402

    assert_window(int(START.timestamp() * 1000), CUTOFF_MS, what="direction2 V1")
    workdir.mkdir(parents=True, exist_ok=True)
    keys = [k for k in _keys() if not (workdir / k).exists() and not (workdir / (k + ".missing")).exists()]
    print(f"to download: {len(keys)}")

    def worker(chunk):
        c = httpx.Client(timeout=60, follow_redirects=True, headers={"User-Agent": "sme-research/0.1 (public data)"})
        n_ok = n_miss = 0
        for k in chunk:
            for attempt in range(4):
                try:
                    r = c.get(f"{BASE}/{k}")
                    if r.status_code == 404:
                        (workdir / (k + ".missing")).parent.mkdir(parents=True, exist_ok=True)
                        (workdir / (k + ".missing")).write_text("404")
                        n_miss += 1
                        break
                    r.raise_for_status()
                    cs = c.get(f"{BASE}/{k}.CHECKSUM")
                    if cs.status_code == 200 and cs.text.strip():
                        if cs.text.split()[0].lower() != hashlib.sha256(r.content).hexdigest():
                            raise RuntimeError(f"checksum mismatch {k}")
                    dest = workdir / k
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(r.content)
                    n_ok += 1
                    break
                except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                    if attempt == 3:
                        print("FAILED", k, exc)
        return n_ok, n_miss

    n = 32
    chunks = [keys[i::n] for i in range(n)]
    with ThreadPoolExecutor(n) as ex:
        res = list(ex.map(worker, chunks))
    print("ok", sum(r[0] for r in res), "missing", sum(r[1] for r in res))


# ───────────────────────── load ─────────────────────────
def _read_zip_csv(p: Path) -> pd.DataFrame:
    with zipfile.ZipFile(p) as z:
        name = z.namelist()[0]
        raw = z.read(name)
    first = raw[:80].decode("utf-8", "replace")
    header = 0 if first[:1].isalpha() else None
    return pd.read_csv(io.BytesIO(raw), header=header)


def load_symbol(workdir: Path, s: str):
    sys.path.insert(0, str(HERE.parents[2] / "backend"))
    from crypto.bulk import normalize_epoch_ms  # noqa: E402

    kl = []
    for m in _months():
        p = workdir / f"data/futures/um/monthly/klines/{s}/5m/{s}-5m-{m}.zip"
        if p.exists():
            df = _read_zip_csv(p)
            if df.columns[0] != "open_time":
                df = df.iloc[:, :6]
                df.columns = ["open_time", "open", "high", "low", "close", "volume"]
            kl.append(df[["open_time", "close"]])
    k = pd.concat(kl, ignore_index=True)
    t = normalize_epoch_ms(k["open_time"].to_numpy(), what=f"{s} 5m klines")
    if (t >= CUTOFF_MS).any():  # parsed re-check: nothing at or after the discovery cut
        raise RuntimeError(f"{s}: kline timestamp >= cutoff")
    k = pd.Series(k["close"].astype(float).to_numpy(), index=pd.to_datetime(t + 300_000, unit="ms", utc=True))
    k = k[~k.index.duplicated()].sort_index()

    mt = []
    for d in _days():
        p = workdir / f"data/futures/um/daily/metrics/{s}/{s}-metrics-{d}.zip"
        if p.exists():
            df = _read_zip_csv(p)
            mt.append(df[["create_time", "sum_open_interest"]])
    m = pd.concat(mt, ignore_index=True)
    mi = pd.to_datetime(m["create_time"], utc=True)
    if (mi >= END).any():
        raise RuntimeError(f"{s}: metrics timestamp >= cutoff")
    oi = pd.Series(pd.to_numeric(m["sum_open_interest"], errors="coerce").to_numpy(), index=mi)
    oi = oi[~oi.index.duplicated()].sort_index()
    return k, oi


# ───────────────────────── events ─────────────────────────
def events_for_symbol(close: pd.Series, oi: pd.Series, s: str):
    grid = pd.date_range(START + timedelta(minutes=5), END, freq="5min", inclusive="left")
    C = np.array(close.reindex(grid).to_numpy(), dtype=float)
    O = np.array(oi.reindex(grid).to_numpy(), dtype=float)
    O[O <= 0] = np.nan
    out = []
    lr = np.log(C)
    for w in (1, 3):
        r = lr - np.roll(lr, w)
        r[:w] = np.nan
        r1 = lr - np.roll(lr, 1)
        r1[:1] = np.nan
        sig = pd.Series(r1).shift(1).rolling(288, min_periods=250).std().to_numpy() * np.sqrt(w)
        z = r / sig
        doi = O / np.roll(O, w) - 1
        doi[:w] = np.nan
        doi1 = O / np.roll(O, 1) - 1
        doi1[:1] = np.nan
        soi = pd.Series(doi1).shift(1).rolling(288, min_periods=250).std().to_numpy() * np.sqrt(w)
        zoi = doi / soi
        for Z in Z_LIST:
            cand = np.where(np.abs(z) >= Z)[0]
            last = -10**9
            n_no_oi = 0
            for i in cand:
                if i - last < 12:
                    continue
                last = i
                if not np.isfinite(zoi[i]):
                    n_no_oi += 1
                    continue
                row = {"sym": s, "i": int(i), "t": grid[i], "w": w, "Z": Z, "r": float(r[i]), "z": float(z[i]),
                       "doi": float(doi[i]), "zoi": float(zoi[i])}
                for d in D_LIST:
                    row[f"pre_d{d}"] = float(np.sign(r[i]) * (C[i + d] / C[i] - 1)) if i + d < len(C) else np.nan
                    for h in H_LIST:
                        j0, j1 = i + d, i + d + h
                        row[f"R_d{d}_h{h}"] = (float(-np.sign(r[i]) * (C[j1] / C[j0] - 1))
                                                if j1 < len(C) and np.isfinite(C[j0]) and np.isfinite(C[j1]) else np.nan)
                out.append(row)
            out.append({"sym": s, "w": w, "Z": Z, "_no_oi": n_no_oi})
    return out


def _boot_mean(df: pd.DataFrame, col: str, rng_seed: int, mask_a, mask_b=None):
    """Cluster bootstrap by UTC day of mean(col | mask_a) and, if mask_b, of mean_a - mean_b on the same draws."""
    day = df["t"].dt.floor("D")
    days = day.unique()
    idx = {d: np.where(day.to_numpy() == d)[0] for d in days}
    vals = df[col].to_numpy()
    a = mask_a.to_numpy()
    b = mask_b.to_numpy() if mask_b is not None else None
    rng = np.random.default_rng(rng_seed)
    # precompute per-day sums/counts
    sa = np.array([np.nansum(vals[idx[d]][a[idx[d]]]) for d in days])
    na = np.array([np.sum(a[idx[d]] & np.isfinite(vals[idx[d]])) for d in days])
    if b is not None:
        sb = np.array([np.nansum(vals[idx[d]][b[idx[d]]]) for d in days])
        nb = np.array([np.sum(b[idx[d]] & np.isfinite(vals[idx[d]])) for d in days])
    ma, mb, md = [], [], []
    for _ in range(DRAWS):
        k = rng.integers(0, len(days), len(days))
        x = sa[k].sum() / max(na[k].sum(), 1)
        ma.append(x)
        if b is not None:
            y = sb[k].sum() / max(nb[k].sum(), 1)
            mb.append(y)
            md.append(x - y)
    q = lambda v: [float(np.quantile(v, 0.05)), float(np.quantile(v, 0.95))]  # noqa: E731
    res = {"ci90_a": q(ma)}
    if b is not None:
        res["ci90_b"] = q(mb)
        res["ci90_diff"] = q(md)
        res["se_diff"] = float(np.std(md))
    res["se_a"] = float(np.std(ma))
    return res


def summarise(ev: pd.DataFrame) -> dict:
    res = {"n_events": {}, "cells": {}}
    for (w, Z), g in ev.groupby(["w", "Z"]):
        key = f"w{w}_Z{int(Z)}"
        res["n_events"][key] = int(len(g))
        for scheme in ("std", "abs"):
            if scheme == "std":
                F, S = g["zoi"] <= -2, g["zoi"] >= 2
            else:
                F, S = g["doi"] <= -0.01, g["doi"] >= 0.01
            N = ~(F | S)
            for d in D_LIST:
                for h in H_LIST:
                    col = f"R_d{d}_h{h}"
                    cell = {}
                    for name, msk in (("F", F), ("N", N), ("S", S)):
                        v = g.loc[msk, col].dropna()
                        cell[name] = {"n": int(len(v)), "mean": float(v.mean()) if len(v) else None,
                                      "median": float(v.median()) if len(v) else None,
                                      "hit": float((v > 0).mean()) if len(v) else None,
                                      "pre_move": float(g.loc[msk, f"pre_d{d}"].mean()) if d > 0 and msk.any() else None}
                    primary = (w == 1 and Z == 4 and scheme == "std" and d == 1 and h == 12)
                    if primary or (h in (12,) and d in (0, 1)):
                        b = _boot_mean(g.reset_index(drop=True), col, SEED, F.reset_index(drop=True), S.reset_index(drop=True))
                        cell["boot"] = b
                    res["cells"][f"{key}_{scheme}_d{d}_h{h}"] = cell
    return res


def daily_book(ev: pd.DataFrame, cls_mask: pd.Series, col: str, cost: float) -> dict:
    e = ev.loc[cls_mask & ev[col].notna()].copy()
    e["net"] = e[col] - cost
    per_bar = e.groupby("t")["net"].mean()
    per_day = per_bar.groupby(per_bar.index.floor("D")).sum()
    all_days = pd.date_range(START, END, freq="D", inclusive="left")
    per_day = per_day.reindex(all_days, fill_value=0.0)
    mu, sd = float(per_day.mean()), float(per_day.std())
    sr = mu / sd if sd > 0 else float("nan")
    return {"days": int(len(per_day)), "active_days": int((per_day != 0).sum()), "event_bars": int(len(per_bar)),
            "mean_day": mu, "sd_day": sd, "SR_d": sr, "SR_ann": sr * np.sqrt(365) if np.isfinite(sr) else None,
            "kelly_growth_g_star": 0.5 * sr * sr if np.isfinite(sr) else None,
            "kelly_leverage": mu / sd**2 if sd > 0 else None,
            "worst_day": float(per_day.min()), "best_day": float(per_day.max()),
            "by_year_mean_day": {str(y): float(v) for y, v in per_day.groupby(per_day.index.year).mean().items()}}


def run(workdir: Path, registry: bool) -> None:
    rows, no_oi = [], {}
    for s in UNIVERSE:
        k, oi = load_symbol(workdir, s)
        for r in events_for_symbol(k, oi, s):
            if "_no_oi" in r:
                no_oi[f"{s}_w{r['w']}_Z{int(r['Z'])}"] = r["_no_oi"]
            else:
                rows.append(r)
        print(s, len(k), len(oi), flush=True)
    ev = pd.DataFrame(rows)
    ev["t"] = pd.to_datetime(ev["t"], utc=True)
    ev.to_parquet(workdir / "events.parquet")
    out = {"prereg": PREREG, "discarded_no_oi": no_oi, "summary": summarise(ev)}
    # extras inside the declared family: by year and by sign for the primary cell
    g = ev[(ev.w == 1) & (ev.Z == 4)]
    F, S = g["zoi"] <= -2, g["zoi"] >= 2
    col = "R_d1_h12"
    out["primary_by_year"] = {
        str(y): {c: {"n": int(m.loc[gy.index].sum()), "mean": float(gy.loc[m.loc[gy.index], col].mean())}
                 for c, m in (("F", F), ("S", S))}
        for y, gy in g.groupby(g.t.dt.year)}
    out["primary_by_sign"] = {
        sg: {c: {"n": int((m & (np.sign(g.r) == v)).sum()), "mean": float(g.loc[m & (np.sign(g.r) == v), col].mean())}
             for c, m in (("F", F), ("S", S))}
        for sg, v in (("down_moves", -1), ("up_moves", 1))}
    out["primary_book"] = {f"{c}_cost{cost}": daily_book(g, m, col, cost)
                           for c, m in (("F", F), ("S", S), ("all", F | ~F)) for cost in COSTS}
    # OI timestamp alignment diagnostic: corr(|r_t|, |dOI_{t+k}|) for k=-1,0,1 on all bars of 3 symbols
    diag = {}
    for s in ("BTCUSDT", "SOLUSDT", "DOGEUSDT"):
        k, oi = load_symbol(workdir, s)
        grid = pd.date_range(START + timedelta(minutes=5), END, freq="5min", inclusive="left")
        r = np.log(k.reindex(grid)).diff().abs()
        d = oi.reindex(grid).pct_change(fill_method=None).abs()
        diag[s] = {f"lag{lag}": float(r.corr(d.shift(-lag))) for lag in (-1, 0, 1)}
    out["oi_alignment_corr_absr_absdoi"] = diag
    OUT_JSON.write_text(json.dumps(out, indent=1, default=str))
    p = out["summary"]["cells"]["w1_Z4_std_d1_h12"]
    print(json.dumps({k: p[k] for k in ("F", "N", "S")}, indent=1), json.dumps(p.get("boot"), indent=1))
    if registry:
        append_trial = _registry()
        f, s_ = p["F"], p["S"]
        b = p["boot"]
        k1 = (f["mean"] or 0) <= 0.0030
        k2 = b["ci90_diff"][0] <= 0
        e = append_trial(
            STUDY,
            label="exploratory",
            metrics={"primary_F": f, "primary_S": s_, "primary_N": p["N"], "boot": b,
                     "K1_fails": bool(k1), "K2_fails": bool(k2),
                     "n_cells_family": len(out["summary"]["cells"]) * 3},
            config=PREREG,
            dataset_window={"start": START.isoformat(), "end_exclusive": END.isoformat(), "source": "data.binance.vision"},
            note="DIRECTION_2 V1 results; full output in quickcheck_forced_flow.json",
            path=REGISTRY,
        )
        print(e["entry_hash"])


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "prereg":
        prereg()
    elif cmd == "fetch":
        fetch(Path(sys.argv[2]))
    elif cmd == "run":
        run(Path(sys.argv[2]), "--registry" in sys.argv)
    else:
        raise SystemExit(__doc__)
