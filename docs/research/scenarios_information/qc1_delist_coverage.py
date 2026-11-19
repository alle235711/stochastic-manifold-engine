"""QC1 — Can the user's venues short a coin when Binance announces its spot delisting? (ancillary only, no price)

Study `scen_info.qc1_delist_venue_coverage`, exploratory. Run from `backend/`:

    python ../docs/research/scenarios_information/qc1_delist_coverage.py prereg   # registry line 1 (commit + push BEFORE run)
    python ../docs/research/scenarios_information/qc1_delist_coverage.py run      # queries + result line

Why. `docs/crypto/ANNOUNCEMENTS.md` §4/§9 left the DL family (Binance spot delistings, short side) as a lead:
G(30, 300) = +6.56 % [+4.05; +8.64] on 81 events in 23 days, a slow decline that tolerates 30 s of delay, "if a venue
accessible to the user lets one short those coins" (only 1 of 94 had a Kraken perpetual). This check answers that
question and nothing else. It decides the executable share kappa used in the bound of scenario I of
`docs/research/SCENARIOS_INFORMATION.md`; it decides nothing about returns.

What is read. Only TIMESTAMPS of records that existed in the 48 h BEFORE each announcement:
  * Hyperliquid  POST api.hyperliquid.xyz/info {"type": "fundingHistory", "coin": C, "startTime": t0-48h, "endTime": t0}
    for C in (T, "k"+T); funding rates are discarded in the parser, only `time` is kept;
  * Kraken Futures  GET futures.kraken.com/api/charts/v1/trade/PF_<T>USD/1h?from=..&to=.. (seconds), window
    [t0-48h, t0); OHLC and volume are discarded, only `time` is kept (volume-0 placeholders exist only for listed
    instruments, so any candle means "listed").
No current metadata (today's instrument lists) is requested: every request window ends at the announcement time,
which is <= 2026-07-31; `crypto.holdout.assert_window` / `assert_times_clean` are called on every request and every
parsed timestamp, and `HoldoutViolation` is never caught.

Events. The DELIST_SPOT rows with spot_before == True of
`docs/research/direction_3/confirmation_events_metadata.csv` (94 events, 2024-01-01 ... 2026-07-31; their Binance
prices were already looked at by annreact, so this adds no new contact with outcome data). The file sha256 is pinned
in the pre-registration and re-checked at run time. Tickers are matched by name (a homonym is possible, not checked).
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "backend"))
from crypto import holdout  # noqa: E402
from research import registry  # noqa: E402

REGISTRY = HERE / "registry.jsonl"
RESULTS = HERE / "results"
EVENTS = REPO / "docs" / "research" / "direction_3" / "confirmation_events_metadata.csv"
STUDY = "scen_info.qc1_delist_venue_coverage"
H48 = 48 * 3_600_000
UA = {"User-Agent": "sme-research/0.1 (public data)"}
HL_URL = "https://api.hyperliquid.xyz/info"
KF_URL = "https://futures.kraken.com/api/charts/v1/trade/PF_{t}USD/1h"

PREREG = {
    "question": "share of Binance spot-delisting announcements (DL family, 2024-01-01..2026-07-31) whose coin had a "
                "perpetual LISTED at t0 on Hyperliquid or Kraken Futures (the user's venues that allow a short)",
    "events": {"file": "docs/research/direction_3/confirmation_events_metadata.csv",
               "filter": "family == DELIST_SPOT and spot_before == True", "expected_n": 94},
    "listed_rule": {
        "hyperliquid": "fundingHistory(coin in [T, 'k'+T], startTime=t0-48h, endTime=t0) has >= 1 record with time <= t0",
        "kraken_futures": "charts/v1/trade/PF_<T>USD/1h in [t0-48h, t0) has >= 1 candle",
        "union": "listed on at least one of the two",
    },
    "parsed_fields": "timestamps only; funding rates, OHLC and volumes are discarded inside the parser",
    "outputs": ["kappa_event = share of the 94 events listed (per venue and union)",
                "kappa_day = share of distinct announcement days (UTC) with >= 1 listed coin",
                "per-year shares", "per-event table (ticker, t0, hl coin, kraken yes/no)"],
    "decision_for_ordering": {
        "executable": "kappa_event_union >= 0.40",
        "partly_executable": "0.15 <= kappa_event_union < 0.40 (bound of scenario I scaled by kappa)",
        "not_executable": "kappa_event_union < 0.15 (scenario I leaves the top three)",
    },
    "holdout": "every request window ends at t0 <= 2026-07-31; crypto.holdout checks on windows and parsed times",
    "label": "exploratory; ancillary (no price, no return)",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_events() -> pd.DataFrame:
    df = pd.read_csv(EVENTS)
    ev = df[(df["family"] == "DELIST_SPOT") & (df["spot_before"].astype(str) == "True")].copy()
    ev["t0"] = ev["t0"].astype("int64")
    return ev.sort_values(["t0", "ticker"]).reset_index(drop=True)


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def hl_listed(client: httpx.Client, ticker: str, t0: int) -> tuple:
    """(coin, n_records, statuses): timestamps of funding records in [t0-48h, t0] only."""
    holdout.assert_window(t0 - H48, t0 + 1, what=f"hyperliquid fundingHistory {ticker}")
    statuses = {}
    for coin in (ticker, "k" + ticker):
        body = {"type": "fundingHistory", "coin": coin, "startTime": int(t0 - H48), "endTime": int(t0)}
        rows, status = None, None
        for attempt in range(4):
            time.sleep(2.5)
            try:
                r = client.post(HL_URL, json=body)
            except (httpx.TimeoutException, httpx.TransportError):
                continue
            status = r.status_code
            if status == 200:
                try:
                    rows = r.json()
                except ValueError:
                    rows = None
                break
            if status in (429, 502, 503, 504):
                time.sleep(10 * (attempt + 1))
                continue
            break
        statuses[coin] = status
        times = [int(x["time"]) for x in (rows or []) if isinstance(x, dict) and "time" in x]
        times = [t for t in times if t <= t0]          # parser: only timestamps, nothing after t0
        holdout.assert_times_clean(times, what=f"hyperliquid {coin}")
        if times:
            return coin, len(times), statuses
    return None, 0, statuses


def kf_listed(client: httpx.Client, ticker: str, t0: int) -> tuple:
    """(n_candles, status): timestamps of 1h trade candles of PF_<T>USD in [t0-48h, t0)."""
    holdout.assert_window(t0 - H48, t0, what=f"kraken charts PF_{ticker}USD")
    frm, to = (t0 - H48) // 1000, (t0 - 1) // 1000
    status = None
    for attempt in range(4):
        time.sleep(0.6)
        try:
            r = client.get(KF_URL.format(t=ticker), params={"from": frm, "to": to})
        except (httpx.TimeoutException, httpx.TransportError):
            continue
        status = r.status_code
        if status == 200:
            try:
                payload = r.json()
            except ValueError:
                return 0, status
            candles = payload.get("candles", []) if isinstance(payload, dict) else []
            times = [int(c["time"]) for c in candles if isinstance(c, dict) and "time" in c]
            times = [t for t in times if t < t0]
            holdout.assert_times_clean(times, what=f"kraken PF_{ticker}USD")
            return len(times), status
        if status in (429, 502, 503, 504):
            time.sleep(10 * (attempt + 1))
            continue
        return 0, status
    return 0, status


def cmd_prereg() -> None:
    if registry.read_trials(REGISTRY) and any(r["study"] == STUDY for r in registry.read_trials(REGISTRY)):
        raise SystemExit("already pre-registered")
    ev = load_events()
    cfg = dict(PREREG, events_sha256=sha256(EVENTS), script_sha256=sha256(Path(__file__)))
    line = registry.append_trial(STUDY + ".prereg", label="exploratory", metrics={"n_events_found": int(len(ev))},
                                 config=cfg, dataset_window={"from": "2024-01-01", "to": "2026-07-31",
                                                             "read": "event metadata only (no request yet)"},
                                 note="pre-registration of QC1; commit and push before `run`", path=REGISTRY)
    print(json.dumps({"entry_hash": line["entry_hash"], "n_events": int(len(ev))}, indent=1))


def cmd_run() -> None:
    trials = registry.read_trials(REGISTRY)
    pre = [r for r in trials if r["study"] == STUDY + ".prereg"]
    if not pre:
        raise SystemExit("run `prereg` first (and push it)")
    if sha256(EVENTS) != pre[0]["config"]["events_sha256"]:
        raise SystemExit("events file changed since the pre-registration")
    ev = load_events()
    rows = []
    with httpx.Client(timeout=60, headers=UA, follow_redirects=True) as client:
        for r in ev.itertuples():
            t0, tk = int(r.t0), str(r.ticker)
            coin, n_hl, st = hl_listed(client, tk, t0)
            n_kf, st_kf = kf_listed(client, tk, t0)
            rows.append({"ticker": tk, "t0": t0, "t0_utc": iso(t0), "day": iso(t0)[:10], "year": int(r.year),
                         "hl_coin": coin, "hl_records_48h": n_hl, "hl_status": json.dumps(st),
                         "kraken_candles_48h": n_kf, "kraken_status": st_kf,
                         "hl": coin is not None, "kraken": n_kf > 0})
            print(f"{iso(t0)} {tk:8s} HL={coin or '-':8s} KF={n_kf:3d} {st} {st_kf}", flush=True)
    out = pd.DataFrame(rows)
    out["union"] = out["hl"] | out["kraken"]
    RESULTS.mkdir(parents=True, exist_ok=True)
    out.to_csv(RESULTS / "qc1_delist_coverage.csv", index=False)
    days = out.groupby("day")[["hl", "kraken", "union"]].any()
    by_year = {int(y): {"n": int(len(g)), "hl": float(g["hl"].mean()), "kraken": float(g["kraken"].mean()),
                        "union": float(g["union"].mean())} for y, g in out.groupby("year")}
    k = float(out["union"].mean())
    verdict = "executable" if k >= 0.40 else "partly_executable" if k >= 0.15 else "not_executable"
    res = {"n_events": int(len(out)), "n_days": int(len(days)),
           "kappa_event": {v: float(out[v].mean()) for v in ("hl", "kraken", "union")},
           "kappa_day": {v: float(days[v].mean()) for v in ("hl", "kraken", "union")},
           "n_listed": {v: int(out[v].sum()) for v in ("hl", "kraken", "union")},
           "by_year": by_year, "verdict_for_ordering": verdict,
           "hl_non200": int(sum(1 for s in out["hl_status"] if any(v not in (200, None) for v in json.loads(s).values()))),
           "kraken_non200": int((out["kraken_status"] != 200).sum())}
    (RESULTS / "qc1_delist_coverage.json").write_text(json.dumps(res, indent=1))
    registry.append_trial(STUDY, label="exploratory", metrics=res,
                          config={"prereg_entry_hash": pre[0]["entry_hash"], "script_sha256": sha256(Path(__file__))},
                          dataset_window={"from": "2024-01-01", "to": "2026-07-31",
                                          "read": "timestamps of records in [t0-48h, t0] only"},
                          note="QC1 result (ancillary; decides the kappa of scenario I only)", path=REGISTRY)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    {"prereg": cmd_prereg, "run": cmd_run}.get(cmd, lambda: sys.exit(__doc__))()
