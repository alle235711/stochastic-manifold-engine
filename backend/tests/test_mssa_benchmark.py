"""
CPU benchmark of the M-SSA package (marker ``slow``: RUN_SLOW=1).

Targets (single-thread i7-1360P class, docs/mssa/MSSA_NOTES.md):
    static analysis M = 107, N = 504, L = 63, 199 surrogates   <= 30 s
    break series, 500 daily evaluations                         <= 30 s
    pulse_snapshot H60, M = 107                                 <= 5 s
    peak traced memory                                         <= 1.5 max_bytes
The assertions allow a x3 margin; the measured times are printed.
"""

import time
import tracemalloc

import numpy as np
import pytest

from models.mssa import (PRESET_DAILY, PRESET_H60, MSSAParams, analyze,
                         break_series, eod_reference, pulse_snapshot)
from models.mssa.preprocessing import transform_panel

M = 107
MARGIN = 3.0


def _prices(N, M=M, seed=20261007):
    r = np.random.default_rng(seed)
    f = r.normal(0, 0.01, (N, 4))
    ret = f @ r.uniform(0.2, 1.0, (4, M)) + r.normal(0, 0.008, (N, M))
    return 100 * np.exp(np.cumsum(ret, axis=0))


def _timed(fn):
    tracemalloc.start()
    t = time.perf_counter()
    out = fn()
    dt = time.perf_counter() - t
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return out, dt, peak


@pytest.mark.slow
def test_benchmark_static_analysis():
    P = _prices(504)
    p = MSSAParams(window_length=63, n_surrogates=199)
    res, dt, peak = _timed(lambda: analyze(P, p))
    print(f"\n[mssa bench] static M={M} N=504 L=63 199 surrogates: "
          f"{dt:.2f} s, peak {peak / 2**20:.1f} MiB, k*={res.k_signal}")
    assert dt <= 30.0 * MARGIN
    assert peak <= 1.5 * p.max_bytes


@pytest.mark.slow
def test_benchmark_break_series():
    bp = PRESET_DAILY.break_params
    N = 500 + bp.history_needed - 1
    y = transform_panel(_prices(N), "log_price")
    p = PRESET_DAILY.params
    bs, dt, peak = _timed(lambda: break_series(y, p, bp))
    print(f"\n[mssa bench] break series {len(bs)} evaluations M={M}: "
          f"{dt:.2f} s, peak {peak / 2**20:.1f} MiB")
    assert len(bs) == 500
    assert dt <= 30.0 * MARGIN
    assert peak <= 1.5 * p.max_bytes


@pytest.mark.slow
def test_benchmark_pulse_snapshot():
    p, bp = PRESET_H60.params, PRESET_H60.break_params
    N = bp.history_needed + bp.z_window + 50
    P = _prices(N, seed=7)
    _res, ref = eod_reference(P, p, bp)
    snap, dt, peak = _timed(lambda: pulse_snapshot(P, p, bp, ref))
    print(f"\n[mssa bench] pulse_snapshot H60 M={M}: {dt:.2f} s, "
          f"peak {peak / 2**20:.1f} MiB")
    assert snap.global_vector.shape == (13,)
    assert dt <= 5.0 * MARGIN
    assert peak <= 1.5 * p.max_bytes
