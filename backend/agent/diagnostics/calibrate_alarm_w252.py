"""
calibrate_alarm_w252.py — GATE 0 decision D2: run the rough-volatility alarm
calibration ONCE for the window the agent uses (W = 252).
================================================================================
    cd backend && ../venv/bin/python -m agent.diagnostics.calibrate_alarm_w252

Same null, seed, sizes, grid and selection rule as the W = 126 defaults in
models/rough_volatility/regimes.py (seed 20260928, 20 series x 2520 days,
target ARL0 >= 252). Writes docs/agent/phase2/alarm_calibration_w252.json;
the selected thresholds go into agent_config.json features.alarm_thresholds
and reach run_rough_volatility through params (models/ is not modified).
"""

from __future__ import annotations

import json
import time

from agent.diagnostics._data import DOCS_DIR
from models.rough_volatility.regimes import calibrate_alarm

OUT = DOCS_DIR.parent / "phase2" / "alarm_calibration_w252.json"


def main() -> None:
    t0 = time.perf_counter()
    cal = calibrate_alarm(window=252, target_arl0=252, n_series=20,
                          series_len=2520, seed=20260928)
    cal["seconds"] = time.perf_counter() - t0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(cal, indent=1))
    print(json.dumps({k: cal[k] for k in ("selected", "median_se",
                                          "seconds")}, indent=1))


if __name__ == "__main__":
    main()
