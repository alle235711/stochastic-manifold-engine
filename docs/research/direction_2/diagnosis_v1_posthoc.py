# flake8: noqa: E501
"""
docs/research/direction_2/diagnosis_v1_posthoc.py — POST-HOC diagnosis of V1 (written AFTER reading the V1 results).

Declared as post hoc: it moves no V1 decision rule (K1 failed, K2 passed) and its numbers are hypothesis-generating
only. It answers three questions that decide whether a refined hypothesis is worth a confirmatory test on untouched
data (Binance 2025-01 -> 2026-07, Kraken):
  (1) OI timestamp alignment: corr(|r_t|, |dOI_{t+k}|) for k = -1, 0, +1 (fixed: infinities removed);
  (2) size dependence: mean reversal of the F and S classes by bucket of the absolute event return |r|,
      separately for down and up moves, d in {0, 1}, h in {12, 48} (5-minute and 15-minute event windows, Z = 4);
  (3) frequency: events per day and distinct event-bars per day (market-wide cascades fire many symbols at once).
Uses the events table written by quickcheck_forced_flow.py (no new download, same window 2022-01-01 -> 2025-01-01).

Run (from backend/):  python ../docs/research/direction_2/diagnosis_v1_posthoc.py <workdir> [--registry]
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "diagnosis_v1_posthoc.json"
spec = importlib.util.spec_from_file_location("qff", HERE / "quickcheck_forced_flow.py")
q = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q)

BUCKETS = [0.0, 0.005, 0.01, 0.02, 0.04, 1.0]


def alignment(workdir: Path) -> dict:
    out = {}
    for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT", "LINKUSDT"):
        k, oi = q.load_symbol(workdir, s)
        grid = pd.date_range(q.START + pd.Timedelta(minutes=5), q.END, freq="5min", inclusive="left")
        r = np.log(k.reindex(grid)).diff().abs()
        o = oi.reindex(grid)
        o = o.where(o > 0)
        d = o.pct_change(fill_method=None).abs().replace([np.inf, -np.inf], np.nan)
        out[s] = {f"lag{lag:+d}": round(float(r.corr(d.shift(-lag))), 4) for lag in (-2, -1, 0, 1, 2)}
    return out


def size_table(ev: pd.DataFrame) -> dict:
    res = {}
    for w in (1, 3):
        g = ev[(ev.w == w) & (ev.Z == 4)].copy()
        g["absr"] = g.r.abs()
        g["b"] = pd.cut(g.absr, BUCKETS, right=False)
        g["cls"] = np.where(g.zoi <= -2, "F", np.where(g.zoi >= 2, "S", "N"))
        g["side"] = np.where(g.r < 0, "down", "up")
        for side in ("down", "up"):
            for cls in ("F", "S"):
                gg = g[(g.side == side) & (g.cls == cls)]
                for b, gb in gg.groupby("b", observed=True):
                    key = f"w{w}_{side}_{cls}_{b.left:.3f}-{b.right:.3f}"
                    days = gb.t.dt.floor("D").nunique()
                    res[key] = {
                        "n": int(len(gb)), "event_bars": int(gb.t.nunique()), "days_with_event": int(days),
                        "events_per_day": round(len(gb) / 1096, 3), "event_bars_per_day": round(gb.t.nunique() / 1096, 3),
                        **{f"mean_d{d}_h{h}": round(float(gb[f"R_d{d}_h{h}"].mean()) * 100, 3) for d in (0, 1) for h in (12, 48)},
                        **{f"median_d{d}_h{h}": round(float(gb[f"R_d{d}_h{h}"].median()) * 100, 3) for d in (0, 1) for h in (12, 48)},
                        "p05_d1_h48": round(float(gb["R_d1_h48"].quantile(0.05)) * 100, 3),
                        "by_year_mean_d1_h48": {str(y): round(float(v) * 100, 3) for y, v in gb.groupby(gb.t.dt.year)["R_d1_h48"].mean().items()},
                        # bar-level average: one unit per event-bar (market-wide bars count once)
                        "bar_mean_d1_h48": round(float(gb.groupby("t")["R_d1_h48"].mean().mean()) * 100, 3),
                    }
    return res


def main(workdir: Path, registry: bool) -> None:
    ev = pd.read_parquet(workdir / "events.parquet")
    out = {"note": "POST HOC: written after reading V1; hypothesis-generating only", "alignment_corr_absr_absdoi": alignment(workdir),
           "size_table_pct": size_table(ev)}
    OUT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out["alignment_corr_absr_absdoi"], indent=1))
    for k, v in out["size_table_pct"].items():
        print(f"{k:28s} n {v['n']:6d} bars/day {v['event_bars_per_day']:6.3f}  d0h12 {v['mean_d0_h12']:+.3f} d0h48 {v['mean_d0_h48']:+.3f}  d1h12 {v['mean_d1_h12']:+.3f} d1h48 {v['mean_d1_h48']:+.3f} (med {v['median_d1_h48']:+.3f}, p05 {v['p05_d1_h48']:+.3f}, bar-avg {v['bar_mean_d1_h48']:+.3f})  years {v['by_year_mean_d1_h48']}")
    if registry:
        sys.path.insert(0, str(HERE.parents[2] / "backend"))
        from research.registry import append_trial  # noqa: E402

        e = append_trial(
            q.STUDY + ".posthoc_diagnosis",
            label="exploratory",
            metrics={"alignment": out["alignment_corr_absr_absdoi"], "n_size_cells": len(out["size_table_pct"]),
                     "size_table_pct": out["size_table_pct"]},
            config={"post_hoc": True, "source": "events of V1 (same window)", "buckets_abs_r": BUCKETS,
                    "classes": "zOI<=-2 F, zOI>=+2 S", "Z": 4, "windows": ["w1", "w3"], "d": [0, 1], "h": [12, 48]},
            dataset_window={"start": q.START.isoformat(), "end_exclusive": q.END.isoformat()},
            note="POST HOC diagnosis of V1 (after reading results): alignment, size dependence, frequency",
            path=q.REGISTRY,
        )
        print(e["entry_hash"])


if __name__ == "__main__":
    main(Path(sys.argv[1]), "--registry" in sys.argv)
