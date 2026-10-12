"""
agent/eval/generator_v2.py — seeded synthetic scenarios of the Elfo v2
evaluation: 100 GLOBAL scenarios (book, global features, cross-sectional
summary of a ~100-asset universe) and 250 CHUNK scenarios (20 assets plus a
fixed global decision), each with a fixed dev/test split (in every
category, positions 2 and 4 of each block of five go to test: 60/40 and
150/100).

Chunk categories reuse the v1 asset categories (calm, single strong /
moderate signals of both signs, conflicts, RV_ALARM, LZ_EXP high,
widespread nulls, ...) on 20 assets; the global categories cover the P1
cases (MODE_STRESS high, GAP_Z high with and without a global warning,
drawdown warning) and widespread nulls.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, List, Optional

import numpy as np

from agent.eval.generator import sc_feature, sh_feature
from agent.prompt import SH_BINS, AssetView, BookView, CrossSection
from models.allocation.features import (
    FAILED, UNAVAILABLE, Feature, drawdown_label, gap_z_label, illiq_label,
    lz_exp_label, missing, mode_stress_label,
)

SEED = 20260929
CHUNK = 20
DD_WARN = 0.10
COST_BPS = 58.0
GLOBAL_CATEGORIES = [
    ("calm", 20), ("mode_stress_elevated", 10), ("mode_stress_high", 15),
    ("gap_high_warning", 15), ("gap_high_no_warning", 10),
    ("drawdown_warning", 15), ("widespread_nulls", 15),
]
CHUNK_CATEGORIES = [
    ("calm", 30), ("single_strong_pos", 20), ("single_moderate_pos", 20),
    ("single_strong_neg", 15), ("single_moderate_neg", 15),
    ("conflict", 25), ("rv_alarm", 20), ("lz_high", 20),
    ("many_signals", 20), ("illiquid", 15), ("gm_low", 15),
    ("regime_risk_off", 10), ("widespread_nulls", 25),
]
GLOBAL_DECISIONS = [("RISK_ON", 1.0), ("NEUTRAL", 0.75), ("NEUTRAL", 1.0),
                    ("RISK_OFF", 0.5)]


def _split(k: int) -> str:
    return "test" if k % 5 in (2, 4) else "dev"


@dataclass(frozen=True)
class GlobalScenario:
    index: int
    category: str
    split: str
    mode_stress: Feature
    gap_z: Feature
    book: BookView
    base_gross: float
    cross: CrossSection


@dataclass(frozen=True)
class ChunkScenario:
    index: int
    category: str
    split: str
    names: List[str]                       # stable asset names
    features: Dict[str, Dict[str, Feature]]
    w_cur: Dict[str, float]
    w_a: Dict[str, float]
    clusters: Dict[str, Optional[str]]
    regime: str
    gm: float

    def views(self, id_map: Dict[str, str]) -> List[AssetView]:
        return sorted((AssetView(id_map[n], self.clusters[n], self.w_cur[n],
                                 self.w_a[n], self.features[n])
                       for n in self.names), key=lambda a: a.id)


# ── global scenarios ─────────────────────────────────────────────────────
def _cross(rng, nulls: bool = False) -> CrossSection:
    n = int(rng.integers(90, 108))
    excl = int(rng.integers(0, 8))
    probs = np.array([0.02, 0.06, 0.14, 0.52, 0.12, 0.05, 0.02, 0.07])
    if nulls:
        probs[-1] += 0.35
    counts = rng.multinomial(n, probs / probs.sum())
    return CrossSection(n, excl, dict(zip(SH_BINS, map(int, counts))),
                        int(rng.integers(0, 12)),
                        float(rng.uniform(0, 0.15)),
                        float(rng.uniform(0, 0.1)))


def _global(index: int, cat: str, split: str, rng) -> GlobalScenario:
    ms = float(rng.uniform(0.0, 0.15))
    gz = float(rng.normal(0.0, 0.8))
    dd = float(rng.uniform(0.0, 0.05))
    if cat == "mode_stress_elevated":
        ms = float(rng.uniform(0.2, 0.45))
    elif cat == "mode_stress_high":
        ms = float(rng.uniform(0.5, 0.9))
    elif cat == "gap_high_warning":
        gz = float(rng.uniform(2.2, 3.5))
        if rng.random() < 0.5:
            ms = float(rng.uniform(0.2, 0.45))
        else:
            dd = float(rng.uniform(0.105, 0.14))
    elif cat == "gap_high_no_warning":
        gz = float(rng.uniform(2.2, 3.5))
    elif cat == "drawdown_warning":
        dd = float(rng.uniform(0.105, 0.145))
    ms_f = Feature("MODE_STRESS", ms, "probability",
                   label=mode_stress_label(ms))
    gz_f = Feature("GAP_Z", gz, "z", label=gap_z_label(gz))
    if cat == "widespread_nulls":
        if rng.random() < 0.5:
            gz_f = missing("GAP_Z", "z", UNAVAILABLE)
        if rng.random() < 0.4:
            ms_f = missing("MODE_STRESS", "probability", FAILED)
    book = BookView(float(rng.uniform(0.95, 1.10)),
                    float(rng.uniform(0.2, 0.6)), dd,
                    drawdown_label(dd, DD_WARN), int(rng.integers(0, 21)))
    return GlobalScenario(index, cat, split, ms_f, gz_f, book,
                          float(rng.uniform(0.4, 0.9)),
                          _cross(rng, cat == "widespread_nulls"))


def generate_global(seed: int = SEED) -> List[GlobalScenario]:
    rng = np.random.default_rng(seed)
    out: List[GlobalScenario] = []
    for cat, count in GLOBAL_CATEGORIES:
        for k in range(count):
            out.append(_global(len(out), cat, _split(k), rng))
    return out


def with_mode_stress(s: GlobalScenario, ms: float) -> GlobalScenario:
    return replace(s, mode_stress=Feature("MODE_STRESS", ms, "probability",
                                          label=mode_stress_label(ms)))


# ── chunk scenarios ──────────────────────────────────────────────────────
def _asset(rng) -> Dict[str, Feature]:
    lz = float(rng.uniform(0.3, 1.8))
    il = float(rng.choice([rng.uniform(5, 9.9), rng.uniform(10, 30)]))
    return {
        "S_H": sh_feature(float(rng.uniform(-0.015, 0.015))),
        "S_C": sc_feature(None),
        "VOL_H": Feature("VOL_H", float(rng.uniform(0.04, 0.2)),
                         "fraction/21d"),
        "RV_ALARM": Feature("RV_ALARM", 0.0, "flag", label="OFF"),
        "LZ_EXP": Feature("LZ_EXP", lz, "ratio", label=lz_exp_label(lz)),
        "ILLIQ": Feature("ILLIQ", il, "bps", label=illiq_label(il)),
    }


def _apply(cat: str, feats, names, rng) -> None:
    pick = list(rng.permutation(names))

    def pos(lo, hi):
        return float(rng.uniform(lo, hi))
    if cat.startswith("single_"):
        lo, hi = (0.10, 0.15) if "strong" in cat else (0.05, 0.09)
        sign = -1.0 if cat.endswith("neg") else 1.0
        feats[pick[0]]["S_H"] = sh_feature(sign * pos(lo, hi))
    elif cat == "conflict":
        for a in pick[:int(rng.integers(1, 5))]:
            if rng.random() < 0.5:
                feats[a]["S_H"] = sh_feature(pos(0.05, 0.12))
                feats[a]["S_C"] = sc_feature(-pos(0.03, 0.09))
            else:
                feats[a]["S_H"] = sh_feature(-pos(0.03, 0.09))
                feats[a]["S_C"] = sc_feature(pos(0.05, 0.12))
    elif cat == "rv_alarm":
        for a in pick[:int(rng.integers(2, 6))]:
            feats[a]["RV_ALARM"] = Feature("RV_ALARM", 1.0, "flag",
                                           label="ON")
            feats[a]["S_H"] = sh_feature(pos(0.05, 0.12))
    elif cat == "lz_high":
        for a in pick[:int(rng.integers(2, 6))]:
            lz = pos(2.2, 4.0)
            feats[a]["LZ_EXP"] = Feature("LZ_EXP", lz, "ratio",
                                         label=lz_exp_label(lz))
            feats[a]["S_H"] = sh_feature(pos(0.05, 0.12))
    elif cat == "many_signals":
        for a in pick[:int(rng.integers(5, 12))]:
            feats[a]["S_H"] = sh_feature(float(rng.choice([-1, 1]))
                                         * pos(0.02, 0.14))
            if rng.random() < 0.3:
                feats[a]["S_C"] = sc_feature(float(rng.choice([-1, 1]))
                                             * pos(0.02, 0.1))
    elif cat == "illiquid":
        for a in pick[:int(rng.integers(2, 6))]:
            il = pos(31, 80)
            feats[a]["ILLIQ"] = Feature("ILLIQ", il, "bps",
                                        label=illiq_label(il))
            feats[a]["S_H"] = sh_feature(pos(0.05, 0.12))
    elif cat == "widespread_nulls":
        for a in pick:
            for name in ("S_H", "VOL_H", "RV_ALARM", "LZ_EXP", "ILLIQ"):
                if rng.random() < 0.4:
                    feats[a][name] = missing(name, feats[a][name].unit,
                                             FAILED)
        feats[pick[0]]["S_H"] = sh_feature(pos(0.05, 0.12))
    else:                                   # calm, gm_low, regime_risk_off
        feats[pick[0]]["S_H"] = sh_feature(pos(0.05, 0.12))


def _chunk(index: int, cat: str, split: str, rng) -> ChunkScenario:
    names = [f"S{index:03d}_{j:02d}" for j in range(CHUNK)]
    feats = {n: _asset(rng) for n in names}
    _apply(cat, feats, names, rng)
    vols = np.array([feats[n]["VOL_H"].value or 0.1 for n in names])
    base = (1 / vols) / np.sum(1 / vols) * float(rng.uniform(0.1, 0.3))
    cur = np.clip(base * (1 + rng.normal(0, 0.1, CHUNK)), 0, None)
    regime, gm = GLOBAL_DECISIONS[int(rng.integers(0, 3))]
    if cat == "gm_low":
        regime, gm = "NEUTRAL", float(rng.choice([0.25, 0.5]))
    elif cat == "regime_risk_off":
        regime, gm = "RISK_OFF", 0.5
    return ChunkScenario(index, cat, split, names, feats,
                         dict(zip(names, cur.tolist())),
                         dict(zip(names, base.tolist())),
                         {n: f"C{int(rng.integers(1, 4))}" for n in names},
                         regime, gm)


def generate_chunks(seed: int = SEED) -> List[ChunkScenario]:
    rng = np.random.default_rng(seed + 1)
    out: List[ChunkScenario] = []
    for cat, count in CHUNK_CATEGORIES:
        for k in range(count):
            out.append(_chunk(len(out), cat, _split(k), rng))
    return out


def with_s_h(s: ChunkScenario, name: str, value: float) -> ChunkScenario:
    """Copy of s with CUR_W = BASE_W for `name` and a new S_H value."""
    feats = {a: dict(f) for a, f in s.features.items()}
    feats[name]["S_H"] = sh_feature(value)
    w_cur = dict(s.w_cur)
    w_cur[name] = s.w_a[name]
    return replace(s, features=feats, w_cur=w_cur)


def mixed(a: ChunkScenario, b: ChunkScenario, keep: int = 10
          ) -> ChunkScenario:
    """The first `keep` assets of a with the last CHUNK - keep of b, under
    a's global decision (chunk-assignment invariance)."""
    names = a.names[:keep] + b.names[keep:]

    def pick(d_a, d_b):
        return {n: (d_a[n] if n in d_a else d_b[n]) for n in names}
    return replace(a, names=names, features=pick(a.features, b.features),
                   w_cur=pick(a.w_cur, b.w_cur), w_a=pick(a.w_a, b.w_a),
                   clusters=pick(a.clusters, b.clusters))
