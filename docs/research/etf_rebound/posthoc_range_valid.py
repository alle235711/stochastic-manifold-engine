"""Post hoc, descriptive (after the calibration and decision lines; decides nothing): degenerate Yahoo bars.

Run from `backend/`:   ../venv/bin/python ../docs/research/etf_rebound/posthoc_range_valid.py
Found after the run: in the frozen panel many European listings have days whose Yahoo bar has no range
(open = high = low = close): all of 2008 for the iShares DE (EX*.DE), CAC.PA and IMIB.MI listings, 50-90 % of the
first years of most XETRA listings, about 0 % from 2017 on; never on the US listings. On such a day the open and the
low are not real prices, so an entry there gives oc = lc = 0 exactly (192 of the 2102 UCITS pct_3 events).
This script re-measures every cell with entry and exit restricted to "range-valid" bars:
  an event (or a baseline session) t is kept only if the bars of t+1 .. t+h all have high > low;
and reports, next to the +0.5 % exceed share, the share <= -0.5 % (the two tails), for events and baseline.
Reads only the frozen panels through study_daily.load_frozen (sha256 checked against the freeze line); nothing is
downloaded; nothing dated on or after 2026-08-01 exists in them. One registry line `etf_rebound.posthoc`
(exploratory). Outputs: results/posthoc_range_valid.json and .md.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "backend"))
from etf_scanner import study_daily as SD  # noqa: E402
from etf_scanner import study_rules as R  # noqa: E402
from etf_scanner import universe as U  # noqa: E402
from research import registry  # noqa: E402

OUT = HERE / "results"
THR = R.OUTCOMES["threshold"]


def range_valid_ahead(raw: pd.DataFrame, h: int) -> pd.Series:
    ok = (raw["high"] > raw["low"]).astype(float)
    ok[raw["close"].isna()] = np.nan
    ahead = pd.concat([ok.shift(-j) for j in range(1, h + 1)], axis=1)
    return ahead.min(axis=1, skipna=False).eq(1.0)


def main() -> int:
    if any(e["study"] == f"{R.STUDY}.posthoc" and "range_valid" in (e.get("note") or "")
           for e in registry.read_trials(SD.REGISTRY)):
        raise SystemExit("this post-hoc line exists already")
    raw, adj, funds = SD.load_frozen()
    events, base, exposure = SD.scan(raw, adj, funds, with_outcomes=True,
                                     siblings=SD.siblings_map(U.load_catalogue(), raw.keys()))
    flags = {t: {h: range_valid_ahead(raw[t], h) for h in R.OUTCOMES["horizons"]} for t in funds["ticker"]}

    def flag(df: pd.DataFrame, h: int) -> np.ndarray:
        return np.array([bool(flags[t][h].get(s, False)) for t, s in zip(df["ticker"], df["session"])])

    bs = R.STATS["bootstrap"]
    costs = R.OUTCOMES["costs_round_trip"]
    span = SD.span_years_by_population(funds)
    cells, tails = {}, {}
    for pop in ("UCITS", "US"):
        for name in R.DEFINITIONS:
            ev, bb = SD._sel(events, population=pop, definition=name), SD._sel(base, population=pop, definition=name)
            for h in R.OUTCOMES["horizons"]:
                fe, fb = flag(ev, h), flag(bb, h)
                for entry in ("oc", "lc"):
                    col = f"{entry}_{h}"
                    c = SD.cell_stats(ev[fe], bb[fb], col, exposure.get((pop, name), 0), costs, bs["B"], bs["seed"],
                                      span.get(pop))
                    c["dropped_events"] = int((~fe).sum())
                    cells[f"{pop}|{name}|{col}"] = c
                    xe, xb = ev.loc[fe, col].dropna(), bb.loc[fb, col].dropna()
                    tails[f"{pop}|{name}|{col}"] = {
                        "event_up": float((xe >= THR).mean()) if len(xe) else None,
                        "event_down": float((xe <= -THR).mean()) if len(xe) else None,
                        "base_up": float((xb >= THR).mean()) if len(xb) else None,
                        "base_down": float((xb <= -THR).mean()) if len(xb) else None,
                        "event_sd": float(xe.std(ddof=1)) if len(xe) > 1 else None,
                        "base_sd": float(xb.std(ddof=1)) if len(xb) > 1 else None}
    # the same two tails on ALL events (as in the pre-registered cells), for the record
    tails_all = {}
    for pop in ("UCITS", "US"):
        for name in R.DEFINITIONS:
            ev, bb = SD._sel(events, population=pop, definition=name), SD._sel(base, population=pop, definition=name)
            for h in R.OUTCOMES["horizons"]:
                col = f"oc_{h}"
                xe, xb = ev[col].dropna(), bb[col].dropna()
                tails_all[f"{pop}|{name}|{col}"] = {"event_up": float((xe >= THR).mean()),
                                                    "event_down": float((xe <= -THR).mean()),
                                                    "base_up": float((xb >= THR).mean()),
                                                    "base_down": float((xb <= -THR).mean())}
    payload = registry._clean({"cells": cells, "tails_range_valid": tails, "tails_all_events": tails_all})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "posthoc_range_valid.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    (OUT / "posthoc_range_valid.md").write_text(render(payload), encoding="utf-8")
    sha = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
           for p in (Path(__file__), OUT / "posthoc_range_valid.json", OUT / "posthoc_range_valid.md")}
    best = max(((k, c) for k, c in payload["cells"].items() if k.startswith("UCITS") and "|oc_" in k
                and (c.get("contrast") or {}).get("lo") is not None), key=lambda kc: kc[1]["contrast"]["lo"])
    registry.append_trial(
        f"{R.STUDY}.posthoc", label="exploratory", config={"sha256": sha},
        metrics={"primary_range_valid": {k: payload["cells"]["UCITS|pct_3|oc_1"].get(k) for k in ("n", "mean", "lo", "hi")}
                 | {"contrast": payload["cells"]["UCITS|pct_3|oc_1"].get("contrast")},
                 "best_ucits_oc_contrast_lo": {"cell": best[0], "contrast": best[1]["contrast"]}},
        note="Post hoc range_valid: cells re-measured on bars with high > low at t+1..t+h (degenerate Yahoo bars "
             "of European listings found after the run); descriptive, decides nothing.",
        path=SD.REGISTRY)
    print(json.dumps(payload["cells"]["UCITS|pct_3|oc_1"], indent=1)[:1500])
    return 0


def render(p) -> str:
    pct = SD._pct
    L = ["# Post hoc — range-valid bars (descriptive; values in %)", "",
         "Events and baseline sessions kept only when the bars of t+1..t+h all have high > low. "
         "`up` = share ≥ +0.5 %, `down` = share ≤ −0.5 %.", ""]
    for pop in ("UCITS", "US"):
        L += [f"## {pop}", "", "| definition | entry | h | dropped | n | mean | CI90 | median | contrast | CI90 "
              "| up (base) | down (base) | sd (base) |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for name in R.DEFINITIONS:
            for entry in ("oc", "lc"):
                for h in R.OUTCOMES["horizons"]:
                    k = f"{pop}|{name}|{entry}_{h}"
                    c, t = p["cells"][k], p["tails_range_valid"][k]
                    con = c.get("contrast") or {}
                    if not c.get("n"):
                        L.append(f"| {name} | {entry} | {h} | {c.get('dropped_events')} | 0 | — | — | — | — | — | — "
                                 f"| — | — |")
                        continue
                    L.append(f"| {name} | {entry} | {h} | {c['dropped_events']} | {c['n']} | {pct(c['mean'])} "
                             f"| {SD._ci(c)} | {pct(c['median'])} | {pct(con.get('diff'))} | {SD._ci(con)} "
                             f"| {100 * t['event_up']:.1f} ({100 * t['base_up']:.1f}) "
                             f"| {100 * t['event_down']:.1f} ({100 * t['base_down']:.1f}) "
                             f"| {100 * t['event_sd']:.2f} ({100 * t['base_sd']:.2f}) |")
        L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    sys.exit(main())
