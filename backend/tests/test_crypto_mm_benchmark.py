"""
C1 slow benchmarks (RUN_SLOW=1 ../venv/bin/pytest tests/test_crypto_mm_benchmark.py -s): interval coverage with
many replications, adiabatic slopes over a wider range and a larger inventory grid, Hawkes inventory variance
on a long path, and one synthetic day of replay in the real bulk format (throughput and peak memory).
"""

import json
import math
import subprocess
import sys
import time
from datetime import date

import numpy as np
import pytest

from crypto.mm import synthetic as sy
from crypto.mm.sources import day_start_ns
from models.market_making import fill_model as fm
from models.market_making import quoting as qt

pytestmark = pytest.mark.slow


def test_window_and_kernel_coverage_many_replications():
    A, k, d0, T = 0.8, 0.6, 1.0, 400.0
    lam0 = A * math.exp(-k * d0)
    R = 20000
    ck = cl = 0
    for r in range(R):
        rng = np.random.default_rng(1_000_000 + r)
        n = rng.poisson(lam0 * T)
        d = d0 + rng.exponential(1 / k, n)
        f = fm.fit_exponential(d, T, d0)
        ck += f.k_ci[0] <= k <= f.k_ci[1]
        cl += f.Lambda0_ci[0] <= lam0 <= f.Lambda0_ci[1]
    print(f"\nwindow coverage k {ck / R:.4f} Lambda0 {cl / R:.4f} (R={R})")
    assert abs(ck / R - 0.95) < 0.006 and 0.945 < cl / R < 0.965


def test_adiabatic_slopes_wide_range_Q10():
    p0 = qt.GLFTParams(A=0.9, k=0.3, sigma=0.3, gamma=0.01)
    Q = 10
    gap = qt.spectrum(p0, Q).gap
    Ps = np.array([1600.0, 3200.0, 6400.0, 12800.0, 25600.0, 51200.0])
    e0, e1 = [], []
    for P in Ps:

        def f(t, P=P):
            return qt.GLFTParams(
                A=0.9 * (1 + 0.3 * math.cos(2 * math.pi * t / P)),
                k=0.3,
                sigma=0.3 * (1 + 0.3 * math.sin(2 * math.pi * t / P)),
                gamma=0.01,
            )

        t = 0.3 * P
        v = qt.solve_v_ode(f, Q, t + 40 / gap, [t], max_segment=5 / gap)[t]
        be, ae = qt.quotes_from_v(v, f(t))
        b0, a0 = qt.adiabatic_quotes(f(t), Q)
        b1, a1, _ = qt.first_order_correction(f, t, Q, P * 1e-4)
        sl = slice(1, -1)
        e0.append(max(np.nanmax(abs(be - b0)[sl]), np.nanmax(abs(ae - a0)[sl])))
        e1.append(max(np.nanmax(abs(be - b1)[sl]), np.nanmax(abs(ae - a1)[sl])))
    s0 = np.polyfit(np.log(Ps[2:]), np.log(e0[2:]), 1)[0]
    s1 = np.polyfit(np.log(Ps[2:]), np.log(e1[2:]), 1)[0]
    print(f"\nQ=10 errors order0 {e0}\norder1 {e1}\nslopes {s0:.3f} {s1:.3f}")
    assert abs(s0 + 1) < 0.05 and abs(s1 + 2) < 0.1


def test_hawkes_inventory_variance_long_path():
    rng = np.random.default_rng(8)
    mu, beta, a, c, T = 0.3, 3.0, 0.5, 0.2, 400000.0
    ev = fm.simulate_bivariate_hawkes([mu, mu], beta * np.array([[a, c], [c, a]]), beta, T, rng)
    lam = mu / (1 - a - c)
    W = 200.0
    edges = np.arange(0, T + W, W)
    d = np.histogram(ev[0], edges)[0] - np.histogram(ev[1], edges)[0]
    ratio = d.var(ddof=1) / W / (2 * lam * fm.inventory_variance_factor(a, c))
    print(f"\nHawkes Var(Nb - Na)/T over theory: {ratio:.4f}")
    assert abs(ratio - 1) < 0.07


def test_one_synthetic_day_replay_throughput_and_memory(tmp_path):
    """Generation and replay in separate processes so that the peak RSS measured is the replay's own."""
    spec = sy.SynthSpec(
        start_ns=day_start_ns(date(2024, 3, 1)),
        duration_s=2 * 86400,
        A=0.4,
        k=0.5,
        sigma_bps=1.0,
        xi_bps=0.3,
        book_dt_s=0.1,
        seed=1,
    )
    sy.write_bulk_days(sy.generate(spec), tmp_path / "cache", "SYNUSDT")
    code = f"""
import resource, time, json
from datetime import date
from pathlib import Path
from crypto.mm.__main__ import main
from crypto.fees import FeeBook
class NoNet:
    def fetch_to_file(self, *a, **k): raise AssertionError("network")
    def fetch(self, *a, **k): raise AssertionError("network")
fees = FeeBook({{"binance": {{"usdm": {{"maker": None, "taker": None, "symbol_overrides": {{}}}}}}}})
D = Path({str(tmp_path)!r})
common = ["--source", "bulk", "--symbols", "SYNUSDT", "--bulk-cache", str(D / "cache"), "--no-registry"]
assert main(["calibrate", *common, "--from", "2024-03-01", "--to", "2024-03-01", "--out", str(D / "cal")],
            client=NoNet(), fees=fees, today=date(2026, 11, 9)) == 0
t0 = time.time()
assert main(["replay", *common, "--from", "2024-03-02", "--to", "2024-03-02", "--calibration-dir", str(D / "cal"),
             "--out", str(D / "rep"), "--no-funding"], client=NoNet(), fees=fees, today=date(2026, 11, 9)) == 0
# VmHWM, not ru_maxrss: on Linux ru_maxrss survives fork+exec and would report the parent's (pytest's) peak
hwm = [l for l in open("/proc/self/status") if l.startswith("VmHWM")]
peak = int(hwm[0].split()[1]) / 1024 if hwm else resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
print(json.dumps({{"replay_s": time.time() - t0, "maxrss_mb": peak}}))
"""
    t0 = time.time()
    out = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parents[1]),
        timeout=3600,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    m = json.loads(out.stdout.strip().splitlines()[-1])
    events = int(json.loads((tmp_path / "rep" / "SYNUSDT" / "summary.json").read_text())["sim"]["events"])
    print(
        f"\none day: {events} events, replay {m['replay_s']:.1f} s with 12 agents "
        f"({m['replay_s'] / events * 1e6:.1f} us/event), peak RSS {m['maxrss_mb']:.0f} MB, "
        f"total {time.time() - t0:.0f} s"
    )
    assert m["maxrss_mb"] < 1500
