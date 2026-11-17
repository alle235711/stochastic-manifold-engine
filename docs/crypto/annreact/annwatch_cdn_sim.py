"""Simulation (no network): how late does a poller of the public announcement list see a new article, given the CDN?

Assumptions (measured on 2026-11-17, see ANNOUNCEMENTS.md 11.2): K = 8 cache keys per catalogue (accepted pageSize
values), each cached copy lives TTL = 120 s and is refreshed from an up-to-date origin by the first request after it
expires; nobody else requests these keys (if others do, copies are fresher, never staler); one request per catalogue
every DT = 5 s. Policies: 'rotation' (fixed order), 'expiry' (the key whose copy expires first: what annwatch does) and 'staggered'
(expiry, with key j introduced only after j * TTL / K seconds so that the copies start spread over the TTL; not in annwatch).
Whatever the order, each key brings fresh content at most once per TTL, so with K keys evenly spread the delay is
uniform on [0, TTL / K]: mean >= 7.5 s and p90 >= 13.5 s; no schedule over these 8 keys reaches p90 <= 5 s.
Delay = (time of the first answer whose copy was fetched after the publication) - publication time. Run from backend/:
    python ../docs/crypto/annreact/annwatch_cdn_sim.py
"""
import numpy as np

K, TTL, DT, HORIZON, SEED = 8, 120.0, 5.0, 40_000.0, 20261117


def simulate(policy: str, rng) -> np.ndarray:
    fetched = np.full(K, -np.inf)          # origin fetch time of each cached copy
    t, i, log = 0.0, 0, []                 # log: (request time, origin fetch time of the copy returned)
    while t < HORIZON:
        if policy == "rotation":
            k = i % K
        else:
            exp = fetched + TTL
            if policy == "staggered":          # key j enters only after j * TTL / K seconds: copies spread over the TTL
                exp = np.where(np.isinf(fetched) & (t < np.arange(K) * TTL / K), np.inf, exp)
            k = int(np.argmin(exp))
        if t >= fetched[k] + TTL:
            fetched[k] = t
        log.append((t, fetched[k]))
        t += DT * (1 + 0.02 * rng.standard_normal())
        i += 1
    req = np.array(log)
    tau = rng.uniform(1_000, HORIZON - 1_000, 20_000)
    ok = req[:, 1][None, :] >= tau[:, None]
    first = np.argmax(ok, axis=1)
    return req[first, 0] - tau


if __name__ == "__main__":
    rng = np.random.default_rng(SEED)
    for pol in ("rotation", "expiry", "staggered"):
        d = simulate(pol, rng)
        print(f"{pol:9s} delay s: mean {d.mean():5.1f}  p50 {np.median(d):5.1f}  p90 {np.quantile(d, 0.9):5.1f}  max {d.max():5.1f}"
              f"  share <= 5 s {np.mean(d <= 5):.2f}")
    print(f"bound TTL/K = {TTL / K:.1f} s (worst case with copies evenly spread), mean TTL/(2K) = {TTL / (2 * K):.1f} s")
