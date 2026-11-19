"""POST HOC (declared, decides nothing): Binance G(30,300) of the 2024-2026 DL events split by whether the coin had a
Kraken Futures perpetual at t0 (QC1). Reads only files already in the repo (e0_events.csv, QC1 csv); no download.

Run from `backend/`:  python ../docs/crypto/delist/posthoc_coverage.py
"""
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "backend"))
from crypto.delistreact import stats  # noqa: E402
from research import registry  # noqa: E402

e0 = pd.read_csv(HERE / "results" / "e0_events.csv")
q = pd.read_csv(HERE.parents[2] / "docs" / "research" / "scenarios_information" / "results" / "qc1_delist_coverage.csv")
q = q[["ticker", "t0", "kraken", "union"]]
t = e0.merge(q, on=["ticker", "t0"], how="left")
assert t["kraken"].notna().all() and len(t) == 94
out = {}
for name, m in (("kraken_perp_at_t0", t["kraken"].astype(bool)), ("no_kraken_perp", ~t["kraken"].astype(bool)),
                ("no_user_venue_kraken_or_hl", ~t["union"].astype(bool))):
    out[name] = {c: stats.day_summary(t.loc[m, c].to_numpy(dtype=float), t.loc[m, "day"].to_numpy())
                 for c in ("G30_300", "G3_300", "W")}
    out[name]["events"] = int(m.sum())
(HERE / "results").mkdir(exist_ok=True)
(HERE / "results" / "posthoc_coverage.json").write_text(json.dumps(out, indent=1, sort_keys=True))
registry.append_trial("delist.posthoc_coverage", label="exploratory",
                      config={"post_hoc": True, "data": "e0_events.csv (2024-2026, already looked at) x QC1 flags"},
                      dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"},
                      metrics=out, note="post hoc after G-DL1 failed: where does the Binance effect live?",
                      path=HERE / "registry.jsonl")
for k, v in out.items():
    print(k, v["events"], {c: (round(v[c].get("mean", float("nan")), 4), [round(x, 4) for x in v[c].get("ci90", [])],
                               v[c].get("days")) for c in ("G30_300", "W")})
