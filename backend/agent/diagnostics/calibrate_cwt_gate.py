"""
calibrate_cwt_gate.py — Monte-Carlo calibration of the CWT cycle gate p*(N)
(blueprint §2.3).
================================================================================
    cd backend && ../venv/bin/python -m agent.diagnostics.calibrate_cwt_gate

For N in {252, 378, 504, 756}: 4000 iid N(0, 1) series (seed 20260928 + N),
p_min = min over the candidate scales of the chi-square p-values
(models.allocation.cwt_signal.scale_tests, repo wavelet_transform); p*(N) is
the 5% quantile of p_min. Written to models/allocation/cwt_gate_table.json
together with the seed and the generation parameters.
"""

from __future__ import annotations

import json
import time

import numpy as np

from models.allocation.cwt_signal import (
    BAND_VOICES, DJ, LAMBDA_MIN, TABLE_PATH, p_min, scale_tests,
)

NS = (252, 378, 504, 756)
N_SERIES = 4000
QUANTILE = 0.05
SEED = 20260928


def main() -> None:
    t0 = time.perf_counter()
    stars, fp_nominal = [], []
    for n in NS:
        rng = np.random.default_rng(SEED + n)
        pm = np.array([p_min(scale_tests(rng.standard_normal(n)))
                       for _ in range(N_SERIES)])
        stars.append(float(np.quantile(pm, QUANTILE)))
        fp_nominal.append(float(np.mean(pm <= 0.05)))
    table = {
        "N": list(NS), "p_star": stars, "quantile": QUANTILE,
        "n_series": N_SERIES, "seed": f"{SEED} + N",
        "generation": "iid standard normal log-returns (white noise)",
        "dj": DJ, "lambda_min": LAMBDA_MIN, "band_voices": BAND_VOICES,
        "interpolation": "linear in log N, clamped at the ends",
        "fpr_at_nominal_0.05": dict(zip(map(str, NS), fp_nominal)),
        "seconds": round(time.perf_counter() - t0, 1),
    }
    TABLE_PATH.write_text(json.dumps(table, indent=1) + "\n")
    print(json.dumps(table, indent=1))


if __name__ == "__main__":
    main()
