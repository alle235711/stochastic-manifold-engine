"""
Elfo DSS v2, Phase 7.2 — replay v2 smoke (CI): a frozen synthetic cache
with 70 sessions of 60m bars, 8 replayed sessions with the intraday layer
(weekly calibration + pulse before each EOD), the mock Elfo and fake models:
every session done, pulse runs and calibrations recorded, a second run is a
no-op (resumable), and the protocol v2 report covers the six books.
"""

import numpy as np
import pandas as pd

from agent import replay_v2
from agent.data.market_cache import MarketCache, frozen_copy, h60_bar_end
from agent.ledger import Ledger
from agent.nyse import NY
from agent.report_v2 import build_report_v2, render_markdown
from agent.sim import FakeModels
from agent_v2_helpers import SYMBOLS, synthetic_cache, v2_config

BOOKS6 = ["C", "A", "B", "A0", "X", "H"]


def _h60(cache, frames, days):
    for t, f in frames.items():
        for d in days:
            j = f.index.get_loc(pd.Timestamp(d))
            c0, c1 = float(f["Close"].iloc[j - 1]), float(f["Close"].iloc[j])
            path = c0 * (c1 / c0) ** (np.arange(1, 8) / 7.0)
            start = pd.Timestamp(f"{d} 09:30", tz=NY)
            idx = pd.DatetimeIndex([(start + pd.Timedelta(hours=k))
                                    .tz_convert("UTC") for k in range(7)])
            df = pd.DataFrame({"Open": path, "High": path, "Low": path,
                               "Close": path, "Volume": np.ones(7)},
                              index=idx)
            df["bar_end"] = [h60_bar_end(x) for x in df.index]
            cache.put_h60(t, df)


def test_replay_v2_smoke_resumable_with_intraday(tmp_path, monkeypatch):
    monkeypatch.setattr(replay_v2, "REPLAY_V2_DIR", tmp_path / "replay")
    cfg = v2_config(tmp_path, updates={"pulse": {"profile_sessions": 20,
                                                 "calibration_sessions": 60}})
    cache, frames, _fx = synthetic_cache(tmp_path / "mc.db", n_days=1000)
    days = [str(d.date()) for d in frames[SYMBOLS[0]].index]
    _h60(cache, frames, days[-70:])
    sha, db = frozen_copy(cache, tmp_path / "snap")
    cache.close()
    info = replay_v2.run_replay(cfg, db, "smoke", start=days[-8],
                                end=days[-1], intraday=True,
                                suite_base=FakeModels(), prefill=False)
    assert info["n_sessions"] == 8 and info["status"] == {"done": 8}
    # the first session has no earlier EOD to freeze references from
    assert info["pulse_runs"] == 7 and info["calibrations"] >= 1
    assert info["rough"]["rough_truncated"] > 0
    led = Ledger(info["paths"]["ledger"])
    h = led.book_state_hash(BOOKS6)
    led.close()
    again = replay_v2.run_replay(cfg, db, "smoke", start=days[-8],
                                 end=days[-1], intraday=True,
                                 suite_base=FakeModels(), prefill=False)
    assert again["status"] == {"already_done": 8}
    led = Ledger(info["paths"]["ledger"])
    assert led.book_state_hash(BOOKS6) == h
    led.close()
    led = Ledger(info["paths"]["ledger"])                # no analyst action:
    nav = {b: [(r["as_of"], r["nav"]) for r in led.nav_history(b)]
           for b in ("B", "H")}                        # H equals B exactly
    led.close()
    assert nav["H"] == nav["B"]
    rep = build_report_v2(info["paths"]["ledger"], cfg)
    ep = rep["epochs"][0]
    assert set(ep["books"]) == set(BOOKS6)
    assert set(ep["contrasts"]) == {"B-A", "A-C", "A-A0", "X-B", "H-B"}
    assert ep["primary"]["T"] >= 0 and ep["protocol_hash_ok"]
    # protocol v4: measurement layer on the persisted tables of a real
    # (synthetic-market) replay ledger, with asset returns from the snapshot
    rep = build_report_v2(info["paths"]["ledger"], cfg, cache_path=db)
    md = render_markdown(rep)
    assert "Livello di misura" in md and "rifiuto" not in md.lower()
    mv = rep["measure_v4"]["epochs"][0]
    from agent.measure_v4 import ENDPOINTS
    assert {e["id"] for e in mv["endpoints"]} == set(ENDPOINTS)
    assert mv["decomposition"]["status"] == "ok"
    assert mv["predictive_quality"]["status"] == "ok"
    assert all(e["regime"] == "descriptive" for e in mv["endpoints"])
    assert set(mv["books"]) == set(BOOKS6)
    tr = mv["decomposition"]["books"]["B"]["target_return"]
    assert tr["T"] >= 5 and tr["mean"] is not None
    assert mv["reliability"]["completed_sessions"] >= 7
    snap = MarketCache(db, readonly=True)
    assert snap.content_hash()[:16] == sha
    snap.close()


def test_gap_reference_dates():
    idx = pd.DatetimeIndex(pd.bdate_range("2020-01-01", periods=1200))
    p = {"gap_ref_points": 36, "gap_ref_step": 21, "graph_rows": 252}
    sess = [str(d.date()) for d in idx[-3:]]
    need = replay_v2.gap_dates(idx, sess, p)
    assert len(need) == 3 * 36
    last = idx.get_loc(pd.Timestamp(sess[-1]))
    assert str(idx[last - 21].date()) in need
    assert str(idx[last - 21 * 37].date()) not in need
