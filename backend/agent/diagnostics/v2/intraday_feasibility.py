"""
agent/diagnostics/v2/intraday_feasibility.py — Phase 0.5: yfinance 60-minute
bars for the whole admitted universe (network).

Measured: batched download time (50 tickers per call), historical depth
(first bar, sessions covered), bars per session (7 expected: six full hours
from 09:30 plus the 15:30-16:00 half hour), completeness of the last closed
bar across the universe and, when the market is open, the delay between the
end of the last closed bar and its availability (3 samples, ADR-03 closed-bar
rule: a bar is usable only if its end <= now - 3 min). Outside market hours
only the historical check runs and the report says so.

    cd backend && ../venv/bin/python -m \
        agent.diagnostics.v2.intraday_feasibility
Output: docs/agent_v2/phase0/intraday.json and intraday.md.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict

import pandas as pd

from agent.diagnostics.v2._fetch import CACHE_DIR, fetch_batched, save_long
from agent.nyse import NY, is_session

DOCS = Path(__file__).resolve().parents[4] / "docs" / "agent_v2" / "phase0"
GRACE = timedelta(minutes=3)


def bar_end(start: pd.Timestamp) -> pd.Timestamp:
    """End of a 60m bar; the 15:30 bar ends at the 16:00 close."""
    end = start + pd.Timedelta(hours=1)
    close = start.normalize() + pd.Timedelta(hours=16)
    return min(end, close)


def market_open(now: datetime) -> bool:
    ny = now.astimezone(NY)
    return is_session(ny.date()) and (
        (ny.hour, ny.minute) >= (9, 30) and ny.hour < 16)


def analyse(frames: Dict[str, pd.DataFrame], now: datetime
            ) -> Dict[str, Any]:
    per, bars_per_session = {}, Counter()
    last_ends = Counter()
    for t, f in frames.items():
        idx = f.index
        if idx.tz is None:
            idx = idx.tz_localize("UTC")
        idx = idx.tz_convert(NY)
        days = pd.Series(1, index=idx).groupby(idx.date).sum()
        bars_per_session.update(days.value_counts().to_dict())
        ends = [bar_end(pd.Timestamp(s)) for s in idx[-2:]]
        closed = [e for e in ends if e <= pd.Timestamp(now).tz_convert(NY)
                  - GRACE]
        last_ends[str(closed[-1]) if closed else None] += 1
        per[t] = {"first_bar": str(idx[0]), "last_bar": str(idx[-1]),
                  "sessions": int(days.size), "bars": int(len(idx))}
    firsts = sorted(v["first_bar"] for v in per.values())
    return {"per_ticker": per, "bars_per_session": {
        str(k): int(v) for k, v in sorted(bars_per_session.items())},
        "last_closed_bar_end": {str(k): v for k, v in last_ends.items()},
        "first_bar_min": firsts[0] if firsts else None,
        "first_bar_max": firsts[-1] if firsts else None,
        "sessions_min": min(v["sessions"] for v in per.values()),
        "sessions_max": max(v["sessions"] for v in per.values())}


def main() -> int:
    inc = json.loads((DOCS / "universe_candidates.json").read_text())
    universe = inc["included"]
    now = datetime.now(timezone.utc)
    frames, missing, elapsed = fetch_batched(universe, period="730d",
                                             interval="60m")
    save_long(frames, CACHE_DIR / "h60.csv")
    res: Dict[str, Any] = {"run_utc": now.isoformat(),
                           "run_ny": now.astimezone(NY).isoformat(),
                           "n_universe": len(universe),
                           "download_s": elapsed, "missing": missing,
                           "market_open": market_open(now)}
    res.update(analyse(frames, now))
    samples = []
    if res["market_open"]:
        for _ in range(3):
            t0 = datetime.now(timezone.utc)
            fr, _m, dt = fetch_batched(universe[:50], period="1d",
                                       interval="60m")
            ends = [bar_end(pd.Timestamp(f.index[-1]).tz_convert(NY))
                    for f in fr.values()]
            samples.append({"at_utc": t0.isoformat(), "download_s": dt,
                            "latest_bar_end": str(max(ends))})
            time.sleep(60)
    res["delay_samples"] = samples
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "intraday.json").write_text(json.dumps(res, indent=2) + "\n")
    bps = res["bars_per_session"]
    md = ["# Fattibilità intraday (Fase 0.5)", "",
          f"- Esecuzione: {res['run_ny']} (New York); mercato "
          f"{'aperto' if res['market_open'] else 'chiuso'}.",
          f"- Download 60m, periodo 730 giorni, {len(universe)} ticker in "
          f"batch da 50: {elapsed:.1f} s; mancanti: {missing or 'nessuno'}.",
          f"- Profondità: prima barra fra {res['first_bar_min']} e "
          f"{res['first_bar_max']}; sessioni coperte "
          f"{res['sessions_min']}–{res['sessions_max']}.",
          f"- Barre per sessione (conteggio ticker-sessione): `{bps}`.",
          f"- Fine dell'ultima barra chiusa (regola: fine ≤ ora − 3 min): "
          f"`{res['last_closed_bar_end']}`."]
    if samples:
        md.append(f"- Ritardo osservato (3 campioni): `{samples}`.")
    else:
        md.append("- Ritardo fra fine barra e disponibilità: NON misurato "
                  "(fuori orario di mercato). Da misurare con lo stesso "
                  "script durante una seduta.")
    (DOCS / "intraday.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
