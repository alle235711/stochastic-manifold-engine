"""Fixed synthetic Stage-1 fixture shared by the live-bar regression test and the script that wrote its oracle.

`snapshot()` runs the Stage-1 code (`prefilter.evaluate_stage1` per listing and `prefilter.run_stage1` over a fake
daily source) on deterministic frames and returns plain JSON-able dicts. The committed oracle
`tests/fixtures/etf_scanner/stage1_base_oracle.json` was produced by this very function on the unmodified BASE
commit (before the live-bar change); the regression test compares the current output, with `include_live_bar`
off, to it key by key. No network: every frame is built here."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Dict, List

import numpy as np
import pandas as pd

from etf_scanner import prefilter as PF
from etf_scanner import venues as V

NOW = pd.Timestamp("2026-03-02 16:10", tz="UTC")                # XETRA / MIL / EPA: session in progress
TARGET = pd.Timestamp("2026-03-02")


def raw_daily(venue: V.Venue, last=(100.0, 100.4, 100.2), last_session="2026-02-27", slope=0.10, noise=0.002,
              div=None, seed=0) -> pd.DataFrame:
    """RAW daily frame in the `bars.normalize_daily(adjusted=False)` schema, a regular exponential trend."""
    sess = V.sessions(venue, "2024-11-01", last_session)
    n = len(sess)
    c = 100.0 * np.exp(slope * (np.arange(n) - n + 1) / 252 + np.random.default_rng(seed).normal(0, noise, n))
    c[-3:] = last
    df = pd.DataFrame({"open": c, "high": c * 1.004, "low": c * 0.996, "close": c, "volume": 1e4, "dividend": 0.0,
                       "adj_close": c, "stale": False, "open_ok": True}, index=sess)
    for day, amount in (div or {}).items():
        df.loc[pd.Timestamp(day), "dividend"] = amount
    return df


def listing(ticker, isin, venue="XETRA", currency="EUR", sector="broad") -> Dict:
    return {"ticker": ticker, "isin": isin, "venue": venue, "currency": currency, "sector": sector, "name": ticker,
            "role": "tradable"}


def cases() -> List[Dict]:
    xe, mi, ls = V.VENUES["XETRA"], V.VENUES["MIL"], V.VENUES["LSE"]
    return [
        {"listing": listing("DEEP.DE", "IE0000000001"), "venue": xe,
         "raw": raw_daily(xe, last=(100.0, 100.4, 97.0), seed=1)},                 # regular trend, dd 3.4 %
        {"listing": listing("FLAT.DE", "IE0000000002"), "venue": xe,
         "raw": raw_daily(xe, last=(100.0, 100.4, 100.2), seed=2)},                # shallow: not a candidate
        {"listing": listing("NOISY.DE", "IE0000000003"), "venue": xe,
         "raw": raw_daily(xe, last=(100.0, 100.4, 97.0), noise=0.03, seed=3)},     # irregular trend
        {"listing": listing("STALE.DE", "IE0000000004"), "venue": xe,
         "raw": raw_daily(xe, last=(100.0, 100.4, 97.0), last_session="2026-02-25", seed=4)},
        {"listing": listing("NODATA.DE", "IE0000000005"), "venue": xe, "raw": None},
        {"listing": listing("DIV.DE", "IE0000000006"), "venue": xe,
         "raw": raw_daily(xe, last=(100.0, 100.4, 97.5), div={"2026-02-26": 1.0}, seed=6)},   # dividend-corrected peak
        {"listing": listing("ITA.MI", "IE0000000007", "MIL"), "venue": mi,
         "raw": raw_daily(mi, last=(100.0, 100.4, 97.2), seed=7)},
        {"listing": listing("GBPX.L", "IE0000000008", "LSE", "GBP"), "venue": ls,
         "raw": raw_daily(ls, last=(100.0, 100.4, 97.1), seed=8)},
    ]


class FakeDaily:
    """`daily()` serves the case frames of the requested tickers; the end is exclusive, as yf.download."""

    def __init__(self, frames: Dict[str, pd.DataFrame]):
        self.frames = frames
        self.calls = []

    def daily(self, tickers, start, end, adjusted):
        self.calls.append((tuple(tickers), pd.Timestamp(start), pd.Timestamp(end), adjusted))
        got = {t: self.frames[t].loc[self.frames[t].index < pd.Timestamp(end)] for t in tickers
               if self.frames.get(t) is not None}
        return SimpleNamespace(frames=got, reports={}, missing=[t for t in tickers if t not in got], errors=[])


def snapshot() -> Dict:
    cfg = PF.Stage1Config()
    rows = []
    for c in cases():
        v = c["venue"]
        tgt = PF.target_session(v, NOW)
        rows.append(PF.evaluate_stage1(c["listing"], c["raw"], tgt, v, cfg).as_dict())
    listings = pd.DataFrame([c["listing"] for c in cases()])
    src = FakeDaily({c["listing"]["ticker"]: c["raw"] for c in cases()})
    res = PF.run_stage1(listings, src, NOW, cfg, log=lambda *_: None, clock=lambda: 0.0)
    return {"rows": rows,
            "run_rows": [r.as_dict() for r in res.rows],
            "run_summary": {k: v for k, v in res.summary().items() if k != "duration_s"},
            "sessions": dict(res.sessions),
            "daily_calls": [[list(t), str(s.date()), str(e.date()), a] for t, s, e, a in src.calls]}


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    return o


def to_json(snap: Dict) -> str:
    return json.dumps(_clean(snap), indent=1, sort_keys=True)
