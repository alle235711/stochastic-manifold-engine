"""crypto.forcedflow.study plumbing on a synthetic Kraken store (no network, no real data)."""

import numpy as np
import pandas as pd
import pytest

from crypto.forcedflow import study
from crypto.forcedflow.stats import bar_values

MIN = 60_000


class FakeStore:
    """Two coins; flat 100 then +2 % at the exit; prints every 5 s in the fetched windows."""

    def __init__(self, events):
        self.ev = events
        self.c, self.x = {}, {}
        for k in ("PF_AUSD", "PF_BUSD"):
            Ts = [int(pd.Timestamp(t).timestamp() * 1000) for t in events[events.ksym == k]["T"]]
            opens = np.unique(np.concatenate([np.arange(T - 10 * MIN, T + 255 * MIN, MIN) for T in Ts]))
            px = np.where((opens % 86_400_000) > 0, 100.0, 100.0)
            later = np.zeros_like(opens, dtype=bool)
            for T in Ts:
                later |= (opens >= T + 200 * MIN) & (opens < T + 255 * MIN)
            close = np.where(later, 102.0, px)
            self.c[k] = pd.DataFrame({"ts_ms": opens, "open": close, "high": close, "low": close - 0.5, "close": close,
                                      "volume": 1.0})
            ts, pr, mk = [], [], []
            for T in Ts:
                for a, b in ((T - 10 * MIN, T + 15 * MIN), (T + 50 * MIN, T + 80 * MIN), (T + 230 * MIN, T + 255 * MIN)):
                    t = np.arange(a, b, 5_000)
                    ts.append(t)
                    pr.append(np.where(t >= T + 200 * MIN, 102.0, 100.0) + (np.arange(len(t)) % 3) * 0.01)
                    mk.append(np.where(np.arange(len(t)) % 7 == 0, "Assignment", "Post"))
            ts, pr, mk = np.concatenate(ts), np.concatenate(pr), np.concatenate(mk)
            pr = np.where(mk == "Assignment", 1e6, pr)  # a non-book print at an absurd price must never be used
            side = np.where(np.arange(len(ts)) % 2 == 0, 1, -1).astype(np.int8)
            self.x[k] = pd.DataFrame({"ts_ms": ts, "price": pr, "quantity": 10.0, "mark_price": pr, "usd_value": pr * 10,
                                      "taker_side": side, "taker_order_type": "IOC", "maker_order_type": mk})

    def candles(self, k, kind, a, b):
        df = self.c[k]
        return df[(df.ts_ms >= a) & (df.ts_ms < b)].reset_index(drop=True)

    def executions(self, k, a, b):
        df = self.x[k]
        return df[(df.ts_ms >= a) & (df.ts_ms < b)].reset_index(drop=True)

    def covered_exec_windows(self, k):
        Ts = [int(pd.Timestamp(t).timestamp() * 1000) for t in self.ev[self.ev.ksym == k]["T"]]
        return sorted((a, b) for T in Ts for a, b in ((T - 10 * MIN, T + 15 * MIN), (T + 50 * MIN, T + 80 * MIN),
                                                       (T + 230 * MIN, T + 255 * MIN)))

    def funding(self, k):
        return pd.DataFrame({"ts_ms": np.array([], dtype=np.int64), "relative_rate": np.array([], dtype=float),
                             "abs_rate": np.array([], dtype=float)})

    def daily_trade(self, k):
        d = pd.date_range("2025-01-01", "2026-07-31", freq="D", tz="UTC")
        return pd.DataFrame({"ts_ms": d.as_unit("ms").astype("int64").to_numpy(np.int64), "open": 1.0, "high": 1.0, "low": 1.0,
                             "close": 1.0, "volume": 1.0})

    def instruments(self):
        return [{"symbol": k, "openingDate": "2022-03-22T13:15:36Z",
                 "retailMarginLevels": [{"initialMargin": 0.02, "maintenanceMargin": 0.01}]} for k in self.c]


def _events():
    T = pd.to_datetime(["2025-03-03 12:00", "2025-03-03 12:00", "2025-05-05 08:00"], utc=True)
    return pd.DataFrame({"symbol": ["AUSDT", "BUSDT", "AUSDT"], "ksym": ["PF_AUSD", "PF_BUSD", "PF_AUSD"], "T": T,
                         "r15": [-0.05, -0.07, -0.06], "window": 1, "eligible": True,
                         "R_d1_h48": [0.02, 0.02, 0.02]})


def test_replay_fills_worst_prints_and_no_assignment():
    ev = _events()
    st = FakeStore(ev)
    f = study.replay_fills(ev, st, d=1, h=48, latency_s=2.0, fee=0.0005)
    assert f.listed.all() and f.executed.all()
    assert (f.p_buy == 100.02).all() and (f.p_sell == 102.0).all()  # worst eligible prints, Assignment ignored
    expect = 102.0 / 100.02 - 1 - 0.0005 * (1 + 102.0 / 100.02)
    assert np.allclose(f.net, expect)
    assert bar_values(f, "net").shape[0] == 2


def test_g3_end_to_end_on_fake_store(tmp_path, monkeypatch):
    ev = _events()
    st = FakeStore(ev)
    monkeypatch.setattr(study, "WORK", tmp_path)
    monkeypatch.setattr(study, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(study, "REGISTRY", tmp_path / "reg.jsonl")
    monkeypatch.setattr(study, "_store", lambda: st)
    monkeypatch.setattr(study, "kraken_symbol", lambda s: "PF_" + s[:-4] + "USD")
    monkeypatch.setattr(study, "PRIMARY_UNIVERSE", ("AUSDT", "BUSDT"))
    monkeypatch.setattr(study, "_require", lambda prev: None)
    for n in (1000, 2000, 3000):
        f = study.replay_fills(ev, st, d=1, h=48, latency_s=2.0, fee=0.0005, min_usd=float(n))
        f.to_parquet(tmp_path / f"g2_fills_size{n}.parquet")
    res = study.g3()
    r1 = res["runs"]["f1"]
    assert r1["liquidations"] == 0 and r1["legs_executed"] == 3
    # three round trips of +1.98 % gross on f x NAV (first cascade split in two coins)
    assert r1["growth_per_day"] > 0
    assert res["registry_entry"]


def test_size_rule_blocks_thin_windows():
    ev = _events()
    st = FakeStore(ev)
    f = study.replay_fills(ev, st, d=1, h=48, latency_s=2.0, fee=0.0005, min_usd=1e9)
    assert not f.executed.any()  # no window holds 1e9 USD of taker buys
