"""
research/oddlot/qo1b.py — POST HOC diagnostic QO1b (declared after QO1; never changes the QO1 verdict).

Why: QO1 bought every event, also when the stock already traded above the price the odd-lot holder would receive;
no trader would. QO1b adds ONE causal filter, decided after seeing QO1 and registered before computing it:

    buy at the HIGH of session D only if, at the CLOSE of the session before D (known before D opens),
    the net return at the low end would be positive:  T_pess / C_{D-1} - 1 - prop - fixed / (shares * C_{D-1}) > 0
    (primary costs; shares computed at C_{D-1}).

Same events (QO1 rows with an outcome and integrity_ok), same exits, same costs, same statistics; the bars are the
cached QO1 responses (offline: no new price is requested). Interpretation fixed before computing:
mean > 0 with one-sided 95 % lower bound > 0 and >= 20 events  -> "lead": a NEW pre-registration with this filter on
the confirmation window is warranted; otherwise the direction is closed at the quick check.

python -m research.oddlot.qo1b prereg | run      (from backend/)
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from research import registry

from . import edgar_events, prices, rules, study
from .__main__ import REGISTRY, RESULTS

STUDY_PRE = "direction_next2_QO1b_prereg"
STUDY_RES = "direction_next2_QO1b"
MIN_EVENTS = 20


def _sha() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _lines():
    return [json.loads(x) for x in REGISTRY.read_text(encoding="utf-8").splitlines() if x.strip()]


def prev_close(bars, day: date):
    prev = [b for b in bars if b["date"] < day]
    return prev[-1]["close"] if prev else None


def passes_filter(t: float, c_prev: float, cost: dict) -> bool:
    if c_prev is None or c_prev <= 0 or c_prev > rules.CAPITAL_USD:
        return False
    sh = min(rules.SHARES_MAX, int(math.floor(rules.CAPITAL_USD / c_prev)))
    return t / c_prev - 1.0 - cost["prop"] - cost["fixed_usd"] / (sh * c_prev) > 0


def run() -> int:
    lines = _lines()
    pre = [x for x in lines if x["study"] == STUDY_PRE]
    if not pre or pre[-1]["config"]["qo1b_sha256"] != _sha():
        print("no matching QO1b pre-registration line", file=sys.stderr)
        return 2
    if any(x["study"] == STUDY_RES for x in lines):
        print("QO1b already evaluated", file=sys.stderr)
        return 2
    q = json.loads((RESULTS / "qo1.json").read_text(encoding="utf-8"))
    ev = {e["adsh"]: e for e in json.loads((edgar_events.data_root() / "events_discovery.json").read_text())["events"]}
    yc = prices.YahooClient(edgar_events.data_root() / "yahoo", offline=True)
    last = rules.PRICE_LAST_DAY["discovery"]
    counter: Counter = Counter()
    kept, n_in = [], 0
    for r in q["rows"]:
        if r["status"] != "outcome" or not r.get("integrity_ok"):
            continue
        n_in += 1
        e = ev[r["adsh"]]
        e0 = date.fromisoformat(e["e0"])
        start = study.entry_session(e0) - timedelta(days=10)
        od = date.fromisoformat(e["outcome_date"]) if e.get("outcome_date") else e0
        end = min(max(od, e0) + timedelta(days=20), last)
        bars = yc.daily(e["ticker"], start, end, last, counter)
        c = prev_close(bars, date.fromisoformat(r["entry_date"]))
        if passes_filter(float(e["t_pess"]), c, rules.COSTS["primary"]):
            kept.append({**r, "c_prev": c})
    cl = [r["entry_date"][:7] for r in kept]
    res = {"n_in": n_in, "n_kept": len(kept), "counters": dict(counter)}
    for k in ("primary", "ibkr_like", "gross"):
        res[k] = study.summarize([r["net"][k] for r in kept], cl)
    p = res["primary"]
    lead = p.get("n", 0) >= MIN_EVENTS and p["mean"] > 0 and p["lb95_one_sided"] > 0
    res["verdict"] = "LEAD" if lead else "NO_LEAD"
    res["kept"] = [{k: r.get(k) for k in ("ticker", "entry_date", "dutch", "outcome", "ratio", "c_prev", "gross")}
                   | {"net_primary": r["net"]["primary"]} for r in kept]
    a, b = rules.WINDOWS["discovery"]
    res["book"] = study.book(kept, a, max(date.fromisoformat(r["exit_date"]) for r in kept) if kept else b, "primary")
    (RESULTS / "qo1b.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    registry.append_trial(STUDY_RES, label="exploratory",
                          metrics={k: res[k] for k in ("n_in", "n_kept", "primary", "ibkr_like", "gross", "verdict",
                                                       "book")},
                          config={"prereg_entry_hash": pre[-1]["entry_hash"], "qo1b_sha256": _sha()},
                          note="QO1b post hoc diagnostic (declared); does not change the QO1 verdict", path=REGISTRY)
    print(json.dumps({k: res[k] for k in ("n_in", "n_kept", "primary", "gross", "verdict", "book")}, indent=1))
    return 0


def prereg() -> int:
    if any(x["study"] == STUDY_PRE for x in _lines()):
        print("already registered", file=sys.stderr)
        return 2
    line = registry.append_trial(
        STUDY_PRE, label="exploratory", metrics={},
        config={"qo1b_sha256": _sha(), "frozen": True, "origin": "post hoc, after QO1 (INDETERMINATE, point "
                "estimate negative; QO1 bought also when the price was above the tender price)",
                "filter": "C_{D-1} net-at-low-end > 0 (primary costs)", "min_events": MIN_EVENTS,
                "interpretation": "LEAD if n >= 20, mean > 0, one-sided 95 % LB > 0; else NO_LEAD = direction "
                "closed at the quick check"},
        note="QO1b pre-registration: written and pushed before computing any QO1b number", path=REGISTRY)
    print(line["entry_hash"])
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    raise SystemExit(prereg() if cmd == "prereg" else run() if cmd == "run" else 2)
