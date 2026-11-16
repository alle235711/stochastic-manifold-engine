"""Quick check for DIRECTION_3 (study N): spot price around the announcement and the launch of a new Binance
USD-M perpetual, for tokens that already trade on Binance spot. Exploration window only (announcements before
2023-12-20); the announcements from 2024-01-01 to 2026-07-31 are NOT read here: they are the confirmation window
of the next session.

Run from `backend/`:
    python ../docs/research/direction_3/quickcheck_futlaunch.py prereg
    python ../docs/research/direction_3/quickcheck_futlaunch.py fetch ANN_DIR DATA_DIR
    python ../docs/research/direction_3/quickcheck_futlaunch.py run ANN_DIR DATA_DIR

PRE-REGISTRATION (written before any price of these events was downloaded)
------------------------------------------------------------------------------------------------------------------
Mechanism under test: a scheduled, public change of who can trade. (i) Announcement at t0 ("Binance Futures Will
Launch ... Perpetual Contract"): attention; (ii) launch at t1 (known in advance, minutes to days later): leverage
and short selling become available on the largest venue. Neither needs speed: the entry is 1-2 minutes after t0 or at t1.
Events: announcements of catalogue 48 whose title contains "Futures Will Launch", t0 < 2023-12-20; every USDT-margined
symbol named in the title (formats XYZUSDT, XYZ/USDT, "USD(S)-M XYZ Perpetual"); the spot market <BASE>USDT (BASE = the
symbol without a leading 1000 / 1000000) must have Binance spot 1-minute klines on the UTC day before t0; t1 = open
time of the first 1-minute kline of the perpetual in the public archive; kept if 10 min <= t1 - t0 <= 7 days.
Excluded events are counted by reason. Binance is a measurement source only.
Prices: Binance spot 1-minute closes C[.]; m0 = minute containing t0; entry E = C[m0 + 1] (60-120 s after t0);
L = C[minute before t1].
Outcomes (log returns; PRIMARY = BTC-adjusted, i.e. minus the BTCUSDT spot return over the same interval):
    PRE = ln(C[m0-1]/C[m0-61]) (leak check), J = ln(E/C[m0-1]) (reaction, not tradeable),
    RU = ln(L/E)  (entry -> launch),   PL_h = ln(C[t1 + h]/L), h in {60, 240, 1440} minutes (after the launch),
    R_h = ln(C[m0+1+h]/E), h in {15, 60, 240} minutes (reported).
Statistics: mean, median, sd, share > 0, 90 % CI by bootstrap clustered on the UTC day of t0 (2000 draws, seed
20261116); by year; by reaction bucket (J < 2 %, 2-10 %, >= 10 %).
Decision rule KQ7 (fixed now): the family is a candidate if (a) mean BTC-adjusted RU >= +1.0 % with the CI90 lower
end > 0 (long from the announcement to the launch), or (b) mean BTC-adjusted PL_240 <= -1.0 % with the CI90 upper
end < 0 (short after the launch). Otherwise: not supported in exploration. Numbers looked at: RU, PL_60, PL_240,
PL_1440 (4 cells) plus the descriptive ones.
"""
from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "backend"))
from crypto import bulk  # noqa: E402
from research import registry  # noqa: E402

REGISTRY = HERE / "registry_direction3.jsonl"
SEED = 20261116
MIN = 60_000
DAY = 86_400_000
EXPLORE_END_MS = int(datetime(2023, 12, 20, tzinfo=timezone.utc).timestamp() * 1000)
HARD_END_MS = int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)  # nothing at/after this is read
S3 = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
VISION = "https://data.binance.vision/data"

PREREG = {
    "events": "catalogue 48 titles with 'Futures Will Launch', t0 < 2023-12-20, USDT-margined symbols in the title",
    "requirement": "Binance spot <BASE>USDT 1m klines on the UTC day before t0; 10 min <= t1 - t0 <= 7 d",
    "t1": "open time of the first 1m kline of the perpetual in the public archive",
    "prices": "Binance spot 1m closes; entry E = C[m0+1]; L = C[minute before t1]",
    "outcomes": ["PRE", "J", "RU = ln(L/E)", "PL_h = ln(C[t1+h]/L) h in 60,240,1440", "R_h h in 15,60,240"],
    "primary": "BTC-adjusted (minus BTCUSDT spot return over the same interval)",
    "bootstrap": {"cluster": "UTC day of t0", "draws": 2000, "seed": SEED, "ci": 0.90},
    "decision_rule_KQ7": "candidate if mean adj RU >= +1.0% with CI90 lower > 0, or mean adj PL_240 <= -1.0% with "
                         "CI90 upper < 0; otherwise not supported in exploration",
    "confirmation_window_untouched": "announcements 2024-01-01 .. 2026-07-31",
    "cells": 4,
}


def parse_symbols(title: str) -> list:
    out = []
    for m in re.finditer(r"\b([A-Z0-9]{2,20}?)/?(USDT)\b", title):
        out.append(m.group(1))
    if not out:
        m = re.search(r"USDⓈ-M(?:argined)? ([A-Z0-9 ,&and]+?) Perpetual", title)
        if m:
            for x in re.split(r",|\band\b|&", m.group(1)):
                x = x.strip()
                if re.fullmatch(r"[A-Z0-9]{2,15}", x):
                    out.append(x)
    return list(dict.fromkeys(out))


def spot_base(sym: str) -> str:
    return re.sub(r"^(1000000|1000)", "", sym)


def events(ann_dir: Path) -> pd.DataFrame:
    a = pd.read_csv(ann_dir / "binance_announcements_listing.csv")
    a = a[a["title"].str.contains("Futures Will Launch") & (a["release_ms"] < EXPLORE_END_MS)]  # cut before anything else
    rows = []
    for r in a.itertuples():
        for s in parse_symbols(str(r.title)):
            rows.append({"id": r.id, "t0": int(r.release_ms), "perp": s + "USDT", "spot": spot_base(s) + "USDT", "title": r.title})
    return pd.DataFrame(rows).drop_duplicates(["perp"]).reset_index(drop=True)  # first announcement of each perp


def _get(client: httpx.Client, url: str, params=None):
    for attempt in range(5):
        try:
            r = client.get(url, params=params)
        except httpx.HTTPError:
            time.sleep(1 + attempt)
            continue
        if r.status_code in (200, 404):
            return r
        time.sleep(1 + attempt)
    raise RuntimeError(f"failed: {url}")


def first_perp_minute(client: httpx.Client, perp: str):
    r = _get(client, S3, {"prefix": f"data/futures/um/daily/klines/{perp}/1m/", "max-keys": "5"})
    days = sorted(re.findall(rf"{perp}-1m-(\d{{4}}-\d{{2}}-\d{{2}})\.zip<", r.text))
    if not days or days[0] >= "2024-01-01":
        return None
    z = _get(client, f"{VISION}/futures/um/daily/klines/{perp}/1m/{perp}-1m-{days[0]}.zip")
    if z.status_code != 200:
        return None
    df = bulk.parse_klines_zip(z.content, check_holdout=False, what=f"{perp} first day")
    return int(df["open_time"].min())


def spot_day(client: httpx.Client, sym: str, day: str, cache: Path):
    p = cache / f"{sym}_{day}.parquet"
    if p.exists():
        return pd.read_parquet(p)
    if day >= "2024-01-01":
        raise RuntimeError("request beyond the exploration window")
    z = _get(client, f"{VISION}/spot/daily/klines/{sym}/1m/{sym}-1m-{day}.zip")
    if z.status_code != 200:
        return None
    df = bulk.parse_klines_zip(z.content, check_holdout=False, what=f"{sym} {day}")[["open_time", "close"]]
    df = df[df["open_time"] < HARD_END_MS]
    df.to_parquet(p, index=False)
    return df


def day_str(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def cmd_fetch(ann_dir: Path, data: Path) -> None:
    if not any(t["study"] == "direction3.quickcheck_futlaunch.prereg" for t in registry.read_trials(REGISTRY)):
        raise SystemExit("pre-registration line missing")
    cache = data / "spot1m"
    cache.mkdir(parents=True, exist_ok=True)
    ev = events(ann_dir)

    def one(row) -> dict:
        client = httpx.Client(timeout=60, follow_redirects=True)
        out = {"perp": row.perp, "spot": row.spot, "t0": row.t0, "id": row.id, "status": "ok", "t1": None}
        t1 = first_perp_minute(client, row.perp)
        if t1 is None:
            out["status"] = "no_perp_archive"
            return out
        out["t1"] = t1
        if not (10 * MIN <= t1 - row.t0 <= 7 * DAY):
            out["status"] = "t1_out_of_range"
            return out
        if spot_day(client, row.spot, day_str(row.t0 - DAY), cache) is None:
            out["status"] = "no_spot_before"
            return out
        d, last = row.t0 - DAY, t1 + 2 * DAY
        while d <= last:
            for s in (row.spot, "BTCUSDT"):
                spot_day(client, s, day_str(d), cache)
            d += DAY
        return out

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(one, list(ev.itertuples())))
    pd.DataFrame(res).to_csv(data / "futlaunch_events.csv", index=False)
    print(pd.DataFrame(res)["status"].value_counts().to_string(), flush=True)


def series(sym: str, t_from: int, t_to: int, cache: Path) -> pd.Series:
    parts, d = [], t_from
    while d <= t_to + DAY:
        p = cache / f"{sym}_{day_str(d)}.parquet"
        if p.exists():
            parts.append(pd.read_parquet(p))
        d += DAY
    df = pd.concat(parts).drop_duplicates("open_time").set_index("open_time")["close"]
    assert df.index.max() < HARD_END_MS
    return df


def cluster_ci(v: np.ndarray, c: np.ndarray):
    rng = np.random.default_rng(SEED)
    uniq, inv = np.unique(c, return_inverse=True)
    s = np.bincount(inv, weights=v, minlength=uniq.size)
    n = np.bincount(inv, minlength=uniq.size).astype(float)
    pick = rng.integers(0, uniq.size, size=(2000, uniq.size))
    m = s[pick].sum(1) / n[pick].sum(1)
    return [float(np.quantile(m, 0.05)), float(np.quantile(m, 0.95))]


def stat(df: pd.DataFrame, col: str) -> dict:
    x = df[[col, "day"]].dropna()
    if len(x) < 8:
        return {"n": int(len(x))}
    v = x[col].to_numpy()
    return {"n": int(len(v)), "mean": float(v.mean()), "median": float(np.median(v)), "sd": float(v.std(ddof=1)),
            "share_pos": float((v > 0).mean()), "ci90": cluster_ci(v, x["day"].to_numpy())}


def cmd_run(ann_dir: Path, data: Path) -> None:
    cache = data / "spot1m"
    ev = pd.read_csv(data / "futlaunch_events.csv")
    counts = ev["status"].value_counts().to_dict()
    rows = []
    for r in ev[ev["status"] == "ok"].itertuples():
        t0, t1 = int(r.t0), int(r.t1)
        c = series(r.spot, t0 - DAY, t1 + 2 * DAY, cache)
        b = series("BTCUSDT", t0 - DAY, t1 + 2 * DAY, cache)
        m0, m1 = t0 // MIN * MIN, t1 // MIN * MIN

        def px(s, t):  # close of the minute that OPENS at t
            return s.get(t, np.nan)

        def lr(s, a, z):
            pa, pz = px(s, a), px(s, z)
            return float(np.log(pz / pa)) if np.isfinite(pa) and np.isfinite(pz) and pa > 0 else np.nan

        row = {"perp": r.perp, "t0": t0, "t1": t1, "day": t0 // DAY, "year": int(day_str(t0)[:4]), "gap_h": (t1 - t0) / 3_600_000}
        legs = {"PRE": (m0 - 61 * MIN, m0 - MIN), "J": (m0 - MIN, m0 + MIN), "RU": (m0 + MIN, m1 - MIN),
                "PL_60": (m1 - MIN, m1 + 60 * MIN), "PL_240": (m1 - MIN, m1 + 240 * MIN), "PL_1440": (m1 - MIN, m1 + 1440 * MIN),
                "R_15": (m0 + MIN, m0 + 16 * MIN), "R_60": (m0 + MIN, m0 + 61 * MIN), "R_240": (m0 + MIN, m0 + 241 * MIN)}
        for k, (a, z) in legs.items():
            raw = lr(c, a, z)
            row[k] = raw
            row[k + "_adj"] = raw - lr(b, a, z)
        rows.append(row)
    df = pd.DataFrame(rows)
    res = {"counts": counts, "events": int(len(df)), "days": int(df["day"].nunique()),
           "gap_hours_quantiles": [float(df["gap_h"].quantile(q)) for q in (0.1, 0.5, 0.9)], "all": {}, "by_year": {}, "by_J": {}}
    cols = [k + s for k in ("PRE", "J", "RU", "PL_60", "PL_240", "PL_1440", "R_15", "R_60", "R_240") for s in ("", "_adj")]
    res["all"] = {c: stat(df, c) for c in cols}
    for y, g in df.groupby("year"):
        res["by_year"][str(y)] = {c: stat(g, c) for c in ("J_adj", "RU_adj", "PL_240_adj", "PL_1440_adj")}
    for name, lo, hi in (("J<2%", -9, 0.02), ("2-10%", 0.02, 0.10), (">=10%", 0.10, 9)):
        g = df[(df["J"] >= lo) & (df["J"] < hi)]
        res["by_J"][name] = {c: stat(g, c) for c in ("RU_adj", "PL_60_adj", "PL_240_adj", "PL_1440_adj", "R_60_adj")}
    ru, pl = res["all"]["RU_adj"], res["all"]["PL_240_adj"]
    a = ru.get("mean", 0) >= 0.01 and ru.get("ci90", [0, 0])[0] > 0
    b = pl.get("mean", 0) <= -0.01 and pl.get("ci90", [0, 0])[1] < 0
    res["decision_KQ7"] = {"long_announcement_to_launch": bool(a), "short_after_launch": bool(b)}
    (HERE / "quickcheck_futlaunch.json").write_text(json.dumps(registry._clean(res), indent=1, sort_keys=True))
    registry.append_trial("direction3.quickcheck_futlaunch", label="exploratory", config=PREREG,
                          dataset_window={"start": "2020-01-01", "end_exclusive": "2023-12-20"}, metrics=res,
                          note="spot price around the announcement and the launch of new Binance perpetuals (exploration)", path=REGISTRY)
    pc = lambda s: {k: (round(100 * v, 2) if k in ("mean", "median", "sd") else ([round(100 * x, 2) for x in v] if k == "ci90" else (round(v, 2) if isinstance(v, float) else v))) for k, v in s.items()}
    print("counts", counts, "events", len(df), "gap hours q10/50/90", res["gap_hours_quantiles"])
    for c in cols:
        print(f"{c:12s}", pc(res["all"][c]))
    for y, g in res["by_year"].items():
        print(y, {c: pc(v) for c, v in g.items()})
    for y, g in res["by_J"].items():
        print(y, {c: pc(v) for c, v in g.items()})
    print("KQ7:", res["decision_KQ7"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prereg":
        e = registry.append_trial("direction3.quickcheck_futlaunch.prereg", label="exploratory", config=PREREG,
                                  dataset_window={"start": "2020-01-01", "end_exclusive": "2023-12-20"},
                                  metrics={"status": "pre-registration; no price of these events downloaded yet"},
                                  note="written before the fetch", path=REGISTRY)
        print(e["entry_hash"])
    elif cmd == "fetch":
        cmd_fetch(Path(sys.argv[2]), Path(sys.argv[3]))
    elif cmd == "run":
        cmd_run(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise SystemExit(__doc__)
