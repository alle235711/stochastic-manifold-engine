"""Synthetic intraday data and fakes for the Intraday Sniper tests (no
network, no Ollama)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from agent.nyse import NY, is_session, session_close
from agent.sniper.clock import SessionClock, fmt, utc
from agent.sniper.config import SNIPER_CONFIG_PATH, SniperConfig
from agent.sniper.features import (
    MARKET_KEYS, MarketPayload, StaleBar, canonical_hash,
)
from services.local_llm import LLMResult, LLMUnavailable

TARGET = "TGT"
PEERS = ["PA", "PB", "PC", "PD", "PE"]
# 11 sessions with Thanksgiving (2025-11-27) and an early close (11-28)
SESSIONS = ["2025-11-14", "2025-11-17", "2025-11-18", "2025-11-19",
            "2025-11-20", "2025-11-21", "2025-11-24", "2025-11-25",
            "2025-11-26", "2025-11-28", "2025-12-01"]


def sniper_cfg(**over) -> SniperConfig:
    """Small windows: 5 sessions of lookback (130 bars), 5 warm-up and 3
    calibration sessions."""
    raw = json.loads(Path(SNIPER_CONFIG_PATH).read_text())
    raw["instrument"]["lookback_sessions"] = 5
    raw["s0"]["warmup_sessions"] = 5
    raw["s0"]["calibration_sessions"] = 3
    for path, v in over.items():
        node = raw
        keys = path.split(".")
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = v
    return SniperConfig.model_validate(raw)


def synthetic_5m(tickers: Sequence[str], sessions: Sequence[str],
                 seed: int = 7, drift: Optional[Dict[str, float]] = None
                 ) -> Dict[str, pd.DataFrame]:
    """5m OHLCV bars (UTC index = bar start, bar_end column), one common
    factor + idiosyncratic noise, small overnight gaps."""
    rng = np.random.default_rng(seed)
    drift = drift or {}
    price = {t: 100.0 + 20.0 * i for i, t in enumerate(tickers)}
    rows: Dict[str, List] = {t: [] for t in tickers}
    for s in sessions:
        d = pd.Timestamp(s).date()
        op = utc(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY))
        cl = utc(session_close(d))
        for t in tickers:
            price[t] *= float(np.exp(rng.normal(0, 0.004)))
        k = 0
        start = op
        while start < cl:
            f = rng.normal(0, 0.0012)
            for t in tickers:
                o = price[t]
                r = 0.8 * f + rng.normal(0, 0.0009) + \
                    drift.get(s, 0.0) * (t == tickers[0])
                c = o * float(np.exp(r))
                hi = max(o, c) * (1 + abs(rng.normal(0, 0.0004)))
                lo = min(o, c) * (1 - abs(rng.normal(0, 0.0004)))
                rows[t].append((start, o, hi, lo, c, 1000.0 + k,
                                min(start + pd.Timedelta(minutes=5), cl)))
                price[t] = c
            start = start + pd.Timedelta(minutes=5)
            k += 1
    out = {}
    for t, r in rows.items():
        df = pd.DataFrame(r, columns=["bar_start", "Open", "High", "Low",
                                      "Close", "Volume", "bar_end"])
        out[t] = df.set_index(pd.DatetimeIndex(df.pop("bar_start"),
                                               name="bar_start"))
    return out


def aggregate(df5: pd.DataFrame, minutes: int = 15) -> pd.DataFrame:
    """5m -> `minutes` bars on the session grid (bar_end capped at the
    close)."""
    rows = []
    days = [x.date() for x in df5.index.tz_convert(NY)]
    for d, g in df5.groupby(days, sort=True):
        op = utc(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY))
        cl = utc(session_close(d))
        key = ((g.index - op).total_seconds() // (60 * minutes)).astype(int)
        for k, h in g.groupby(key, sort=True):
            s = op + pd.Timedelta(minutes=int(k) * minutes)
            rows.append((s, h.Open.iloc[0], h.High.max(), h.Low.min(),
                         h.Close.iloc[-1], h.Volume.sum(),
                         min(s + pd.Timedelta(minutes=minutes), cl)))
    df = pd.DataFrame(rows, columns=["bar_start", "Open", "High", "Low",
                                     "Close", "Volume", "bar_end"])
    return df.set_index(pd.DatetimeIndex(df.pop("bar_start"),
                                         name="bar_start"))


def populate(store, sessions: Sequence[str] = SESSIONS,
             tickers: Sequence[str] = (TARGET, *PEERS), seed: int = 7,
             fx: float = 1.10, drift: Optional[Dict[str, float]] = None
             ) -> Dict[str, pd.DataFrame]:
    b5 = synthetic_5m(tickers, sessions, seed, drift)
    for t, df in b5.items():
        store.put_bars(t, "15m", aggregate(df, 15))
    store.put_bars(tickers[0], "5m", b5[tickers[0]])
    d0 = pd.Timestamp(sessions[0]) - pd.Timedelta(days=10)
    store.put_fx({str((d0 + pd.Timedelta(days=i)).date()): fx
                  for i in range(60)})
    return b5


def put_calibration(store, cfg, window_to: str, shock: float = 0.9,
                    gap: float = 0.1, spread: float = 2e-4,
                    ticker: str = TARGET) -> None:
    store.put_calibration({
        "version": f"test-{window_to}", "ticker": ticker,
        "interval": cfg.instrument.interval, "window_from": window_to,
        "window_to": window_to, "n_obs": 100, "rule": "regime_filter_v1",
        "thresholds": {"shock": shock, "gap": gap, "q_shock": 0.9,
                       "q_gap": 0.1, "confirm_bars": cfg.s0.confirm_bars},
        "spread": spread, "created_utc": "2025-01-01T00:00:00"})


def scripted_features(script: Callable[[int, str], Dict]) -> Callable:
    """A features function: neutral values except script(bar_index,
    session); raises StaleBar like the real one."""
    def features(provider, cfg, ticker, peers, bar_end, now):
        t = utc(bar_end)
        df = provider.bars(ticker, cfg.instrument.interval, now,
                           fmt(t - pd.Timedelta(hours=8)))
        if df.empty or not (df["bar_end"] == t).any():
            raise StaleBar("missing")
        sess = str(t.tz_convert(NY).date())
        clock = SessionClock.of(sess, cfg)
        k = clock.bar_ends().index(t)
        f = {key: 0.5 for key in MARKET_KEYS}
        f.update({"wv_status": "ok", "qd_status": "ok", "wv_ridge_age": 34,
                  "wv_shock_age": 3, "wv_b28_age": 11, "qd_n_assets": 6})
        f.update(script(k, sess))
        return MarketPayload(fmt(t), sess, f, {"sigma_bar": 0.002,
                                               "abs_ret_median": 0.001},
                             canonical_hash(f), 1.0)
    return features


def fx_frame(sessions: Sequence[str], rate: float = 1.1) -> pd.DataFrame:
    idx = pd.DatetimeIndex([pd.Timestamp(s) for s in sessions])
    return pd.DataFrame({"Open": rate, "High": rate, "Low": rate,
                         "Close": rate, "Volume": 0.0}, index=idx)


def fake_fetcher(frames: Dict[str, pd.DataFrame]) -> Callable:
    """yf.download(group_by='ticker') look-alike over prepared frames."""
    calls: List[Dict] = []

    def fetch(symbols, **kw):
        calls.append({"symbols": list(symbols), **kw})
        parts = {s: frames[s][["Open", "High", "Low", "Close", "Volume"]]
                 for s in symbols if s in frames}
        if not parts:
            return pd.DataFrame()
        return pd.concat(parts, axis=1)
    fetch.calls = calls
    return fetch


class FakeBackend:
    """generate_structured scripted by mode; counts calls."""

    def __init__(self, mode: str = "valid", action: str = "BUY",
                 evidence=None, fingerprint: str = "fp-test",
                 policy: Optional[Callable[[str], str]] = None):
        self.mode, self.action, self.fp = mode, action, fingerprint
        self.evidence = ["qd_gap_rel"] if evidence is None else evidence
        self.policy = policy
        self.calls: List[Dict] = []
        self.preloads = 0

    def fingerprint(self) -> str:
        if self.mode == "down":
            raise LLMUnavailable("introspection failed")
        return self.fp

    def preload(self) -> None:
        self.preloads += 1

    def generate_structured(self, messages, schema, *, seed, max_tokens,
                            timeout_s):
        self.calls.append({"messages": messages, "seed": seed,
                           "max_tokens": max_tokens,
                           "timeout_s": timeout_s})
        tel = {"latency_s": 0.01, "prompt_tokens": 600,
               "completion_tokens": 20}
        if self.mode == "timeout":
            raise LLMUnavailable("timeout")
        if self.mode == "invalid_json":
            return LLMResult("not json {", None, tel)
        if self.mode == "schema":
            obj = {"action": "SHORT", "reason_code": "WEAK_EVIDENCE",
                   "evidence": []}
            return LLMResult(json.dumps(obj), obj, tel)
        action = self.policy(messages[1]["content"]) if self.policy \
            else self.action
        obj = {"action": action, "reason_code": "STABLE_REGIME",
               "evidence": list(self.evidence)}
        return LLMResult(json.dumps(obj), obj, tel)


def sessions_after(day: str, n: int) -> List[str]:
    out, d = [], pd.Timestamp(day).date()
    while len(out) < n:
        d = d + timedelta(days=1)
        if is_session(d):
            out.append(str(d))
    return out
