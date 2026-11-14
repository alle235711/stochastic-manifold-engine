"""
Ancillary check (no returns): what Kraken Futures `analytics/<S>/liquidation-volume?interval=300` measures and how
its bucket is stamped. Compares it with the public executions of the same day whose taker order type is
`Liquidation` / `PartialLiquidation`, bucketed by the 5-minute bucket OPEN or CLOSE.

Run:  python kraken_fetch_executions.py PF_SOLUSD <since_ms> <before_ms> sol.json      (before_ms <= 2026-08-01)
      curl ".../api/charts/v1/analytics/PF_SOLUSD/liquidation-volume?since=<s>&to=<s+86400>&interval=300" > lv.json
      python kraken_liq_units.py sol.json lv.json
"""
import json
import sys

import numpy as np
import pandas as pd

ex = pd.DataFrame(json.load(open(sys.argv[1])))
lv = json.load(open(sys.argv[2]))["result"]
s = pd.Series([float(x) for x in lv["data"]], index=pd.to_datetime(lv["timestamp"], unit="s", utc=True))
ex["t"] = pd.to_datetime(ex.ts, unit="ms", utc=True)
print("taker order types:", ex.taker_type.value_counts().to_dict())
print("analytics sum", round(s.sum(), 2), "nonzero buckets", int((s > 0).sum()), "of", len(s))
for label, m in (("Liquidation", ex.taker_type == "Liquidation"),
                 ("Liquidation+PartialLiquidation", ex.taker_type.isin(["Liquidation", "PartialLiquidation"]))):
    liq = ex[m]
    for name, b in (("bucket=open", liq.t.dt.floor("5min")), ("bucket=close", liq.t.dt.ceil("5min"))):
        q = liq.groupby(b)["qty"].sum().reindex(s.index, fill_value=0.0)
        u = liq.groupby(b)["usd"].sum().reindex(s.index, fill_value=0.0)
        print(f"{label:32s} {name:12s} sum_qty {q.sum():9.2f} sum_usd {u.sum():10.0f} "
              f"corr {np.corrcoef(q, s)[0, 1]:+.3f} buckets_equal {int(np.isclose(q, s, rtol=1e-2, atol=1e-3).sum())}/{len(s)} "
              f"nonzero_equal {int((np.isclose(q, s, rtol=1e-2) & (s > 0)).sum())}/{int((s > 0).sum())}")
print("total traded usd that day", round(ex.usd.sum(), 0))
