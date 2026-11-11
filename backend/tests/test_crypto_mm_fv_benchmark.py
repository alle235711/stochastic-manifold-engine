"""
C2 slow benchmarks (RUN_SLOW=1 ../venv/bin/pytest tests/test_crypto_mm_fv_benchmark.py -s): estimator spread over
many seeds, the P3 markout as a function of the true lag, and one full NYSE session (6.5 h) of synthetic recorded
data through fv-calibrate + fv-replay with 4 policies x 3 latencies (throughput and peak memory).
"""

import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from crypto.mm import fv_calibrate as fc
from crypto.mm import session_calendar as sc
from crypto.mm import synthetic_fv as sf
from crypto.mm.policies import FairValuePolicy, FVPolicyConfig, TouchPolicy
from crypto.mm.simulator import Agent, SimConfig, Simulator
from models.market_making.fairvalue import FVParams, OUParams

pytestmark = pytest.mark.slow
NS = 1_000_000_000
T0 = 1_800_000_000 * NS


def test_calibration_spread_over_seeds():
    th, ka, s2 = [], [], []
    for seed in range(12):
        spec = sf.FVSynthSpec(start_ns=T0, duration_s=2 * 3600, theta_s=1.5, seed=100 + seed)
        c = fc.calibrate(lambda: sf.generate(spec), sc.always_open(), fc.FVCalConfig(), maker_fee=None)
        th.append(c["theta_ns"] / 1e6 - 1500)
        ka.append(c["basis"]["kappa"] / spec.kappa)
        s2.append(c["sigma2_session"] / (spec.sigma_bps * 1e-4) ** 2)
    print(f"\ntheta error ms: max |.| {np.max(np.abs(th)):.0f}; kappa_hat/kappa: median {np.median(ka):.2f} "
          f"[{np.min(ka):.2f}, {np.max(ka):.2f}]; sigma2_hat/sigma2: median {np.median(s2):.3f} "
          f"[{np.min(s2):.3f}, {np.max(s2):.3f}] (12 seeds x 2 h)")
    assert np.max(np.abs(th)) <= 100 and 0.95 < np.median(s2) < 1.08 and 0.5 < np.median(ka) < 2.0


def test_p3_markout_grows_with_the_true_lag():
    out = []
    for theta in (0.0, 0.5, 1.0, 2.0, 4.0):
        spec = sf.FVSynthSpec(start_ns=T0, duration_s=3600, theta_s=theta, seed=21)
        ou = OUParams(spec.kappa, (spec.eta_bps * 1e-4) ** 2, spec.mu_bps * 1e-4)
        cfgp = FVPolicyConfig(fv=FVParams(int(theta * NS), ((spec.sigma_bps * 1e-4) ** 2,) * 2, (ou, ou)),
                              r_perp=(1e-4) ** 2 / 12, r_under=(spec.under_noise_bps * 1e-4) ** 2, delta0_bps=2.0)
        cfg = SimConfig(tick=spec.tick, order_qty=0.2, max_units=5, capital=1000, maker_fee=0.0002,
                        participation_cap=None)
        ags = [Agent("P0", TouchPolicy(), 50_000_000, cfg),
               Agent("P3", FairValuePolicy(cfgp, sc.always_open()), 50_000_000, cfg)]
        Simulator(ags, cfg).run(sf.generate(spec))
        m = {a.name: float(np.nanmean([x[1] for _, _, x in a.all_markouts]) * 1e4) for a in ags}
        out.append((theta, m["P0"], m["P3"]))
    print("\ntheta_s, markout 10 s P0, P3 (bp): " + "; ".join(f"{t:g}: {a:+.2f}, {b:+.2f}" for t, a, b in out))
    p3 = [b for _, _, b in out]
    p0 = [a for _, a, _ in out]
    assert abs(p3[0]) < 0.3 and p3[-1] > p3[1] > 0.1 and p0[-1] < p0[0] - 0.5


def _ns(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()) * NS


def test_one_full_session_calibrate_and_replay_throughput_and_memory(tmp_path):
    rec, eq = tmp_path / "rec", tmp_path / "eq"
    t0 = time.time()
    for day, seed in (("2026-10-05", 1), ("2026-10-06", 2)):
        spec = sf.FVSynthSpec(start_ns=_ns(f"{day}T13:30:00"), duration_s=6.5 * 3600, theta_s=1.5, seed=seed)
        sf.write_rec(sf.generate(spec), rec, eq, "SONYUSDT", "SONY")
    (tmp_path / "split.json").write_text(json.dumps({"dev_start": "2026-10-05T00:00:00Z",
                                                     "dev_end": "2026-10-07T00:00:00Z",
                                                     "frozen_at": "2026-10-04T00:00:00Z"}))
    (tmp_path / "map.json").write_text(json.dumps({"binance_usdm": {"SONYUSDT": {"underlying": "SONY",
                                                                                 "confirmed": True}}}))
    gen_s = time.time() - t0
    code = f"""
import resource, time, json
from pathlib import Path
from crypto.mm.__main__ import main
from crypto.fees import FeeBook
D = Path({str(tmp_path)!r})
fees = FeeBook({{"binance": {{"usdm": {{"maker": 0.0002, "taker": 0.0005}}}}}})
common = ["--symbols", "SONYUSDT", "--rec-split", str(D / "split.json"), "--rec-dir", str(D / "rec"),
          "--eq-dir", str(D / "eq"), "--map", str(D / "map.json"), "--no-registry"]
t0 = time.time()
assert main(["fv-calibrate", "--from", "2026-10-05", "--to", "2026-10-05", "--out", str(D / "cal")] + common,
            fees=fees) == 0
t1 = time.time()
assert main(["fv-replay", "--from", "2026-10-06", "--to", "2026-10-06", "--calibration-dir", str(D / "cal"),
             "--out", str(D / "rep")] + common, fees=fees) == 0
hwm = [l for l in open("/proc/self/status") if l.startswith("VmHWM")]
peak = int(hwm[0].split()[1]) / 1024 if hwm else resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
print(json.dumps({{"cal_s": t1 - t0, "replay_s": time.time() - t1, "maxrss_mb": peak}}))
"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(Path(__file__).resolve().parents[1]), timeout=7200)
    assert out.returncode == 0, out.stderr[-2000:]
    m = json.loads(out.stdout.strip().splitlines()[-1])
    summ = json.loads((tmp_path / "rep" / "SONYUSDT" / "summary.json").read_text())
    ev = summ["sim"]["events"]
    size = sum(p.stat().st_size for p in tmp_path.rglob("*.ndjson.gz")) / 2
    print(f"\none session: {ev} events ({summ['sim']['under']} underlying), generation {gen_s:.0f} s, calibration "
          f"{m['cal_s']:.1f} s (3 passes), replay {m['replay_s']:.1f} s with 12 agents "
          f"({m['replay_s'] / ev * 1e6:.1f} us/event), peak RSS {m['maxrss_mb']:.0f} MB, "
          f"{size / 1e6:.1f} MB of gz per session-day")
    assert m["maxrss_mb"] < 1500
