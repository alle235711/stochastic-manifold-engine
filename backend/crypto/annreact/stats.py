"""Pure statistics of the study: day-cluster bootstrap (the one of quickcheck_futlaunch.cluster_ci), SE, MDE."""
from __future__ import annotations

import numpy as np

from crypto.annreact.rules import DRAWS, GATE_C1, SEED


def boot_means(v, c, seed: int = SEED, draws: int = DRAWS) -> np.ndarray:
    rng = np.random.default_rng(seed)
    uniq, inv = np.unique(np.asarray(c), return_inverse=True)
    s = np.bincount(inv, weights=np.asarray(v, dtype=float), minlength=uniq.size)
    n = np.bincount(inv, minlength=uniq.size).astype(float)
    pick = rng.integers(0, uniq.size, size=(draws, uniq.size))
    return s[pick].sum(1) / n[pick].sum(1)


def summary(v, c) -> dict:
    v = np.asarray(v, dtype=float)
    c = np.asarray(c)
    ok = np.isfinite(v)
    v, c = v[ok], c[ok]
    out = {"n": int(v.size), "days": int(np.unique(c).size)}
    if v.size == 0:
        return out
    out.update(mean=float(v.mean()), median=float(np.median(v)), share_pos=float((v > 0).mean()), sd=float(v.std(ddof=1)) if v.size > 1 else 0.0,
               min=float(v.min()), max=float(v.max()))
    if out["days"] >= 2:
        m = boot_means(v, c)
        se = float(m.std(ddof=1))
        out.update(ci90=[float(np.quantile(m, 0.05)), float(np.quantile(m, 0.95))], lower95=float(np.quantile(m, 0.05)),
                   se=se, t=float(v.mean() / se) if se > 0 else float("nan"), mde=float(GATE_C1["mde_factor"] * se))
    return out


def without_best_days(v, c, k: int = 5) -> dict:
    v = np.asarray(v, dtype=float)
    c = np.asarray(c)
    ok = np.isfinite(v)
    v, c = v[ok], c[ok]
    uniq, inv = np.unique(c, return_inverse=True)
    s = np.bincount(inv, weights=v, minlength=uniq.size)
    best = np.argsort(s)[::-1][:k]
    keep = ~np.isin(inv, best)
    tot = float(v.sum())
    return {"k": int(min(k, uniq.size)), "n": int(keep.sum()), "mean": float(v[keep].mean()) if keep.any() else float("nan"),
            "share_of_total_from_best_days": float(s[best].sum() / tot) if tot != 0 else float("nan")}


def gate_c1(pooled: dict, by_family: dict) -> dict:
    """The pre-registered C1 gate. `by_family` holds the summaries of the primary families."""
    c_mean = pooled.get("mean", float("nan")) >= GATE_C1["mean_min"]
    c_low = pooled.get("lower95", float("nan")) > GATE_C1["lower95_min"]
    fam = {k: (s.get("mean", float("nan")) > 0) for k, s in by_family.items() if s.get("n", 0) >= GATE_C1["family_min_events"]}
    passed = bool(c_mean and c_low and all(fam.values()))
    if passed:
        label = "confirmed"
    elif pooled.get("mean", 0) > 0 and pooled.get("mde", 0) > 0.01:
        label = "not confirmed (power)"
    else:
        label = "not confirmed"
    return {"passed": passed, "label": label, "mean_ge_0.50pct": bool(c_mean), "lower95_gt_0.10pct": bool(c_low),
            "family_mean_positive": fam}
