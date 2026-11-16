"""Quick check for DIRECTION_3: TradFi perpetuals (stocks / ETFs) across venues.

Run from `backend/`:

    python ../docs/research/direction_3/quickcheck_tradfi.py prereg            # registry line 1 (before any price)
    python ../docs/research/direction_3/quickcheck_tradfi.py fetch  DATA_DIR   # public GET only (+ Hyperliquid /info)
    python ../docs/research/direction_3/quickcheck_tradfi.py run    DATA_DIR   # families A-D, registry line 2

Everything is public market data, read only. Rows dated on or after 2026-08-01 are dropped at parse time, before they
enter an array; nothing dated after the cut-off is requested where the endpoint has a date filter.

PRE-REGISTRATION (written before any price was downloaded; the dict PREREG below is what goes to the registry)
------------------------------------------------------------------------------------------------------------------
Universe U9: underlyings with a Kraken Futures `PF_<X>XUSD` perpetual opened before 2026-08-01 AND a Binance USD-M
TradFi perpetual: TSLA, NVDA, MSTR, HOOD, GOOGL, CRCL, AAPL, SPY, QQQ. Window per underlying: from the later of the
two listing days + 1 day to 2026-07-31 23:59 UTC. Binance is a measurement source only (not an operating venue).

Prices (1-minute candles, labelled by their OPEN; a decision at minute t uses candles with open <= t-1 ... i.e. the
close of candle t is known at t + 60 s): K^trade = Kraken trade-candle close (only minutes with volume > 0),
K^mark = Kraken mark-candle close, B = Binance kline close (only minutes with trades), I = Binance index-price close.

Session state of a minute (America/New_York, NYSE calendar of crypto.mm.session_calendar):
  RTH      09:30-16:00 on a trading day (13:00 on early closes);
  EXT      04:00-09:30 and 16:00-20:00 on a trading day;
  NIGHT    20:00-04:00 between two consecutive calendar days that are both trading days (Mon-Thu nights);
  WEEKEND  everything else (Fri 20:00 -> Mon 04:00, holidays).

Family A (descriptive, no P&L): gap g = ln(K/B) for K in {mark, trade}; per state: median, MAD-sd, quantiles of |g|,
share of minutes with |g| >= 0.1/0.2/0.3/0.5/1.0 %, half-life from the AR(1) coefficient of g at 1-minute and
15-minute sampling; Kraken liquidity (USD/day, minutes with prints per state).

Family B (ONE rule; this is a look at returns). Rule R0, per underlying, one position at a time:
  decision minutes t: state != RTH, K^trade(t) exists (a real Kraken print in minute t) and B(t) exists;
  entry if |g_t| >= theta_in with g_t = ln(K^trade_t / B_t): short the rich venue, long the cheap one, one unit of
    notional per leg, at the NEXT available prices after a one-minute delay: Kraken = first trade-candle close with
    open in [t+1, t+15] minutes (none -> no entry, counted), Binance = close of minute t+1 (first available <= t+15);
  exit decision at the first minute u > entry with a Kraken print where |g_u| <= theta_out = 0.05 % or sign(g_u) !=
    sign(g_entry), or the first minute >= 30 minutes after the next RTH open, whichever comes first; exit prices by the
    same one-minute-delay rule (Kraken print within 15 minutes; if none, the Kraken MARK close of minute u+1, flagged);
  gross P&L per trade (fraction of one leg's notional) = sum of the two legs' simple returns;
  cells: theta_in in {0.30 % (PRIMARY), 0.20 %, 0.50 %, 1.00 %}; costs are parameters, not measured:
    round trip of 4 taker legs = 0.20 % (Kraken 0.05 % x 2 + other venue 0.05 % x 2), sensitivity 0.30 %, 0.40 %;
  statistics: trades, distinct UTC days, mean / median gross per trade, by entry state, day-cluster bootstrap 90 % CI
    (2000 draws, seed 20261116), holding time, share of exits by convergence; funding NOT included (reported apart).
  Decision rule KQ1 (fixed now): the cross-venue convergence form is taken as the primary mechanism only if the
    PRIMARY cell has >= 100 trades on >= 40 distinct days AND mean gross per trade >= 0.40 % AND the lower end of the
    90 % CI > 0.20 %. Otherwise it is reported as measured and not chosen as the primary mechanism.

Family C (descriptive, funding only): per venue (Kraken, Binance, Hyperliquid `xyz`) and underlying: mean signed
funding per day, mean |funding| per day, share of days with the same sign, daily autocorrelation; cross-venue daily
differentials (Kraken - Binance, Kraken - Hyperliquid, Hyperliquid - Binance): mean, mean |d|, lag-1 autocorrelation.

Family D (statistical, 3 cells; a look at returns): is the off-hours perpetual an unbiased forecast of the reopening?
  For every RTH open O (first Binance index minute of the session) preceded by a closed period: x = ln(B_s / I_c) with
  I_c = last index close of the previous session and B_s the Binance perp close at s = O - 60 min (PRIMARY),
  O - 6 h, O - 24 h (only if still inside the closed period); y = ln(I_{O+30min} / I_c). OLS y = a + b x pooled over
  underlyings, clustered by session date; reported: b, R^2, and the mean of sign(x) * (x - y) (the fade P&L before
  costs) by |x| bucket (< 0.5 %, 0.5-1 %, >= 1 %). Decision rule KQ2: 'fade' is considered only if b < 0.8 with the
  90 % CI excluding 1; 'efficient' if the CI contains 1.

Nothing else is computed in `run`. Any further look is a new registered line.
"""
from __future__ import annotations

import io
import json
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from crypto import bulk  # noqa: E402
from crypto.forcedflow import kraken as fk  # noqa: E402  (read-only reuse of the public GET layer)
from crypto.forcedflow import parsers_kraken as pk  # noqa: E402
from crypto.mm import session_calendar as cal  # noqa: E402
from research import registry  # noqa: E402

REGISTRY = HERE / "registry_direction3.jsonl"
CUTOFF = datetime(2026, 8, 1, tzinfo=timezone.utc)
CUTOFF_MS = int(CUTOFF.timestamp() * 1000)
MIN = 60_000
SEED = 20261116

# underlying -> (Kraken symbol, Kraken opening day, Binance symbol, Binance first day, Hyperliquid coin)
U9 = {
    "TSLA": ("PF_TSLAXUSD", "2026-02-06", "TSLAUSDT", "2026-01-28", "xyz:TSLA"),
    "NVDA": ("PF_NVDAXUSD", "2026-02-06", "NVDAUSDT", "2026-03-26", "xyz:NVDA"),
    "MSTR": ("PF_MSTRXUSD", "2026-02-06", "MSTRUSDT", "2026-02-09", "xyz:MSTR"),
    "HOOD": ("PF_HOODXUSD", "2026-02-06", "HOODUSDT", "2026-02-02", "xyz:HOOD"),
    "GOOGL": ("PF_GOOGLXUSD", "2026-02-06", "GOOGLUSDT", "2026-03-26", "xyz:GOOGL"),
    "CRCL": ("PF_CRCLXUSD", "2026-02-06", "CRCLUSDT", "2026-02-09", "xyz:CRCL"),
    "AAPL": ("PF_AAPLXUSD", "2026-02-06", "AAPLUSDT", "2026-04-06", "xyz:AAPL"),
    "SPY": ("PF_SPYXUSD", "2025-12-17", "SPYUSDT", "2026-04-06", "xyz:SP500"),
    "QQQ": ("PF_QQQXUSD", "2025-12-17", "QQQUSDT", "2026-04-06", "xyz:XYZ100"),
}

PREREG = {
    "universe": {k: {"kraken": v[0], "binance": v[2], "hyperliquid": v[4]} for k, v in U9.items()},
    "window": "later listing day + 1 day .. 2026-07-31 (rows >= 2026-08-01 dropped at parse)",
    "prices": "1m candles labelled by open; K_trade (volume>0), K_mark, B (Binance kline close), I (Binance index close)",
    "states": "RTH / EXT / NIGHT / WEEKEND on the NYSE calendar (America/New_York)",
    "family_A": "descriptive gap g=ln(K/B): quantiles, exceedance shares, AR(1) half-life, Kraken liquidity",
    "family_B": {
        "rule": "R0 cross-venue convergence, one position per underlying, one-minute delay, Kraken prints only at entry",
        "theta_in": [0.003, 0.002, 0.005, 0.010],
        "primary_theta_in": 0.003,
        "theta_out": 0.0005,
        "time_exit": "30 min after the next RTH open",
        "costs_round_trip_parameters": [0.002, 0.003, 0.004],
        "bootstrap": {"cluster": "UTC day", "draws": 2000, "seed": SEED, "ci": 0.90},
    },
    "family_C": "descriptive funding levels, persistence and cross-venue differentials (Kraken, Binance, Hyperliquid xyz)",
    "family_D": {
        "regression": "y=ln(I_{O+30m}/I_c) on x=ln(B_s/I_c), s in {O-60m (primary), O-6h, O-24h}, clustered by session",
        "buckets_abs_x": [0.0, 0.005, 0.01, 1.0],
    },
    "decision_rules": {
        "KQ1": "primary cell of family B: >=100 trades on >=40 days AND mean gross >= 0.40% AND CI90 lower > 0.20% "
               "-> cross-venue convergence is the primary mechanism; otherwise measured, not chosen as primary",
        "KQ2": "family D primary: b < 0.8 with CI90 excluding 1 -> 'fade' is a candidate; CI contains 1 -> efficient",
    },
    "cells_counted": {"A": "descriptive", "B": 4, "C": "descriptive", "D": 3},
}


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc):%H:%M:%S}] {msg}", flush=True)


def ms(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp() * 1000)


# ── fetch ────────────────────────────────────────────────────────────────────────────────────────────────────────
BINANCE = "https://data.binance.vision/data/futures/um"


def months(first_day: str) -> list:
    y, m = int(first_day[:4]), int(first_day[5:7])
    out = []
    while (y, m) <= (2026, 7):  # decided before any request: nothing after 2026-07
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def days_of_month(month: str, first_day: str) -> list:
    d = max(date.fromisoformat(month + "-01"), date.fromisoformat(first_day))
    out = []
    while d.strftime("%Y-%m") == month and d < CUTOFF.date():
        out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _get_zip(client: httpx.Client, url: str):
    for attempt in range(5):
        try:
            r = client.get(url)
        except httpx.HTTPError:
            time.sleep(1 + attempt)
            continue
        if r.status_code == 404:
            return None
        if r.status_code == 200:
            return r.content
        time.sleep(1 + attempt)
    raise RuntimeError(f"download failed: {url}")


def _parse_kline_zip(data: bytes, what: str) -> pd.DataFrame:
    df = bulk.parse_klines_zip(data, check_holdout=False, what=what)
    keep = df["open_time"].to_numpy() < CUTOFF_MS  # cut at read
    return df.loc[keep]


def fetch_binance(root: Path) -> None:
    out = root / "binance"
    out.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=120, follow_redirects=True)
    for und, (_, _, sym, first, _) in U9.items():
        for kind in ("klines", "indexPriceKlines", "premiumIndexKlines"):
            path = out / f"{sym}_{kind}.parquet"
            if path.exists():
                continue
            parts = []
            for month in months(first):
                data = _get_zip(client, f"{BINANCE}/monthly/{kind}/{sym}/1m/{sym}-1m-{month}.zip")
                if data is not None:
                    parts.append(_parse_kline_zip(data, f"{sym} {kind} {month}"))
                    continue
                for day in days_of_month(month, first):  # listing month: daily files
                    data = _get_zip(client, f"{BINANCE}/daily/{kind}/{sym}/1m/{sym}-1m-{day}.zip")
                    if data is not None:
                        parts.append(_parse_kline_zip(data, f"{sym} {kind} {day}"))
            df = pd.concat(parts, ignore_index=True).drop_duplicates("open_time").sort_values("open_time")
            assert df["open_time"].max() < CUTOFF_MS
            df.to_parquet(path, index=False)
            log(f"binance {sym} {kind}: {len(df)} rows")
        path = out / f"{sym}_funding.parquet"
        if not path.exists():
            parts = []
            for month in months(first):
                data = _get_zip(client, f"{BINANCE}/monthly/fundingRate/{sym}/{sym}-fundingRate-{month}.zip")
                if data is not None:
                    f = bulk.parse_funding_zip(data, check_holdout=False, what=f"{sym} funding {month}")
                    parts.append(f.loc[f["calc_time"].to_numpy() < CUTOFF_MS])
            if parts:
                pd.concat(parts, ignore_index=True).to_parquet(path, index=False)
                log(f"binance {sym} funding: {sum(len(p) for p in parts)} rows")


def fetch_kraken(root: Path) -> None:
    out = root / "kraken"
    out.mkdir(parents=True, exist_ok=True)

    def one(und: str) -> None:
        ksym, opened = U9[und][0], U9[und][1]
        cl = fk.PublicGet(max_rps=4.0)
        a, b = ms(opened), CUTOFF_MS
        for kind in ("trade", "mark", "spot"):
            path = out / f"{ksym}_{kind}.parquet"
            if path.exists():
                continue
            try:
                df, dropped, calls = fk._download_candles(cl, kind, "1m", MIN, ksym, a, b)
            except Exception as exc:  # 'spot' may not exist for a tokenised-stock perpetual
                log(f"kraken {ksym} {kind}: FAILED {exc!r}")
                continue
            assert df.empty or int(df["ts_ms"].max()) < CUTOFF_MS
            df.to_parquet(path, index=False)
            log(f"kraken {ksym} {kind}: {len(df)} rows ({calls} calls, {dropped} dropped)")
        path = out / f"{ksym}_funding.parquet"
        if not path.exists():
            payload = cl.get_json("/derivatives/api/v4/historicalfundingrates", {"symbol": ksym})
            cols, dropped = pk.parse_funding(payload, start_ms=0, cutoff_ms=CUTOFF_MS)  # cut at read
            pd.DataFrame(cols).to_parquet(path, index=False)
            log(f"kraken {ksym} funding: {len(cols['ts_ms'])} rows ({dropped} dropped at parse)")
        cl.close()

    with ThreadPoolExecutor(3) as ex:
        list(ex.map(one, list(U9)))


HL_READ_ONLY_TYPES = ("fundingHistory",)


def fetch_hyperliquid(root: Path) -> None:
    """Hyperliquid /info is read-only but uses POST; only the type in HL_READ_ONLY_TYPES is sent."""
    out = root / "hyperliquid"
    out.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=60)
    start0 = ms("2025-09-01")
    for und, v in U9.items():
        coin = v[4]
        path = out / f"{coin.replace(':', '_')}_funding.parquet"
        if path.exists():
            continue
        rows, cur = [], start0
        while cur < CUTOFF_MS:
            body = {"type": HL_READ_ONLY_TYPES[0], "coin": coin, "startTime": cur, "endTime": CUTOFF_MS - 1}
            for attempt in range(6):
                r = client.post("https://api.hyperliquid.xyz/info", json=body)
                if r.status_code == 200:
                    break
                time.sleep(2 + 2 * attempt)
            else:
                raise RuntimeError(f"hyperliquid {coin}: HTTP {r.status_code}")
            page = r.json() or []
            page = [x for x in page if int(x["time"]) < CUTOFF_MS]  # cut at read
            if not page:
                break
            rows += [(int(x["time"]), float(x["fundingRate"]), float(x["premium"])) for x in page]
            nxt = max(int(x["time"]) for x in page) + 1
            if nxt <= cur:
                break
            cur = nxt
            time.sleep(2.5)
        df = pd.DataFrame(rows, columns=["ts_ms", "rate", "premium"]).drop_duplicates("ts_ms").sort_values("ts_ms")
        df.to_parquet(path, index=False)
        log(f"hyperliquid {coin} funding: {len(df)} rows")


def cmd_fetch(root: Path) -> None:
    if not REGISTRY.exists():
        raise SystemExit("pre-registration line missing: run `prereg` first")
    threads = [threading.Thread(target=f, args=(root,)) for f in (fetch_binance, fetch_kraken, fetch_hyperliquid)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    log("fetch done")


def cmd_prereg() -> None:
    if REGISTRY.exists():
        raise SystemExit(f"{REGISTRY} exists: the pre-registration is already written")
    e = registry.append_trial(
        "direction3.quickcheck_tradfi.prereg", label="exploratory", config=PREREG,
        dataset_window={"start": "2025-12-17", "end_exclusive": "2026-08-01"},
        metrics={"status": "pre-registration; no price downloaded yet"},
        note="families A-D, rule R0, decision rules KQ1/KQ2; written before any price download", path=REGISTRY)
    print(e["entry_hash"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prereg":
        cmd_prereg()
    elif cmd == "fetch":
        cmd_fetch(Path(sys.argv[2]))
    elif cmd == "run":
        from quickcheck_tradfi_run import cmd_run  # analysis lives in a second file (written after the fetch started)
        cmd_run(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
