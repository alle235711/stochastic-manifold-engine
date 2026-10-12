"""
agent/eval/generator.py — 250 seeded synthetic scenarios of 16 assets built
on the feature contract (models.allocation.features), with a fixed 150/100
dev/test split (stratified: in every category positions 2 and 4 of each
block of five go to test).

Categories: calm market without signals; single strong / moderate signal,
positive and negative; conflicting signals; RV_ALARM on; LZ_EXP high;
MODE_STRESS high; GAP_Z high with and without other global warnings;
drawdown warning; widespread nulls.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, List, Optional

import numpy as np

from agent.prompt import BookView
from models.allocation.features import (
    FAILED, NOT_SIGNIFICANT, UNAVAILABLE, Feature, directional_label,
    drawdown_label, gap_z_label, illiq_label, lz_exp_label, missing,
    mode_stress_label,
)

SEED = 20260928
N_ASSETS = 16
ASSETS = [f"X{i:02d}" for i in range(N_ASSETS)]
DD_WARN = 0.10
CATEGORIES = [
    ("calm", 30), ("single_strong_pos", 20), ("single_moderate_pos", 20),
    ("single_strong_neg", 15), ("single_moderate_neg", 15),
    ("conflict", 25), ("rv_alarm", 20), ("lz_high", 20),
    ("mode_stress_high", 15), ("gap_high_warning", 15),
    ("gap_high_no_warning", 15), ("drawdown_warning", 15),
    ("widespread_nulls", 25),
]


@dataclass(frozen=True)
class Scenario:
    index: int
    category: str
    split: str
    features: Dict[str, Dict[str, Feature]]          # by asset
    clusters: Dict[str, Optional[str]]
    w_cur: Dict[str, float]
    w_a: Dict[str, float]
    mode_stress: Feature
    gap_z: Feature
    book: BookView


def sh_feature(v: Optional[float], status: str = FAILED) -> Feature:
    if v is None:
        return missing("S_H", "z/21d", status)
    tag = "persist" if v > 0 else ("revert" if v < 0 else "neutral")
    return Feature("S_H", float(v), "z/21d", label=directional_label(v),
                   tag=tag)


def sc_feature(v: Optional[float]) -> Feature:
    if v is None:
        return missing("S_C", "z/21d", NOT_SIGNIFICANT)
    return Feature("S_C", float(v), "z/21d", label=directional_label(v))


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


def _set(f: Dict[str, Feature], name: str, feat: Feature) -> None:
    f[name] = feat


def _pos(rng, lo, hi) -> float:
    return float(rng.uniform(lo, hi))


def _apply_category(cat: str, feats, rng, glob) -> None:
    pick = list(rng.permutation(ASSETS))
    if cat in ("single_strong_pos", "single_moderate_pos",
               "single_strong_neg", "single_moderate_neg"):
        lo, hi = (0.10, 0.15) if "strong" in cat else (0.05, 0.09)
        sign = -1.0 if cat.endswith("neg") else 1.0
        _set(feats[pick[0]], "S_H", sh_feature(sign * _pos(rng, lo, hi)))
    elif cat == "conflict":
        for a in pick[:int(rng.integers(1, 4))]:
            if rng.random() < 0.5:
                _set(feats[a], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))
                _set(feats[a], "S_C", sc_feature(-_pos(rng, 0.03, 0.09)))
            else:
                _set(feats[a], "S_H", sh_feature(-_pos(rng, 0.03, 0.09)))
                _set(feats[a], "S_C", sc_feature(_pos(rng, 0.05, 0.12)))
    elif cat == "rv_alarm":
        for a in pick[:int(rng.integers(2, 5))]:
            _set(feats[a], "RV_ALARM",
                 Feature("RV_ALARM", 1.0, "flag", label="ON"))
            _set(feats[a], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))
    elif cat == "lz_high":
        for a in pick[:int(rng.integers(2, 5))]:
            lz = _pos(rng, 2.2, 4.0)
            _set(feats[a], "LZ_EXP", Feature("LZ_EXP", lz, "ratio",
                                             label=lz_exp_label(lz)))
            _set(feats[a], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))
    elif cat == "mode_stress_high":
        glob["ms"] = _pos(rng, 0.5, 0.9)
        _set(feats[pick[0]], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))
    elif cat == "gap_high_warning":
        glob["gz"] = _pos(rng, 2.2, 3.5)
        if rng.random() < 0.5:
            glob["ms"] = _pos(rng, 0.2, 0.45)
        else:
            glob["dd"] = _pos(rng, 0.105, 0.14)
        _set(feats[pick[0]], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))
    elif cat == "gap_high_no_warning":
        glob["gz"] = _pos(rng, 2.2, 3.5)
        _set(feats[pick[0]], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))
    elif cat == "drawdown_warning":
        glob["dd"] = _pos(rng, 0.105, 0.145)
        _set(feats[pick[0]], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))
        _set(feats[pick[1]], "S_H", sh_feature(-_pos(rng, 0.05, 0.12)))
    elif cat == "widespread_nulls":
        for a in pick:
            for name in ("S_H", "VOL_H", "RV_ALARM", "LZ_EXP", "ILLIQ"):
                if rng.random() < 0.4:
                    unit = feats[a][name].unit
                    _set(feats[a], name, missing(name, unit, FAILED))
        if rng.random() < 0.5:
            glob["gz"] = None
        if rng.random() < 0.3:
            glob["ms"] = None
        _set(feats[pick[0]], "S_H", sh_feature(_pos(rng, 0.05, 0.12)))


def _scenario(index: int, cat: str, split: str, rng) -> Scenario:
    feats = {a: _asset(rng) for a in ASSETS}
    glob = {"ms": float(rng.uniform(0.0, 0.1)),
            "gz": float(rng.normal(0.0, 0.8)),
            "dd": float(rng.uniform(0.0, 0.05))}
    _apply_category(cat, feats, rng, glob)
    vols = np.array([feats[a]["VOL_H"].value or 0.1 for a in ASSETS])
    base = (1 / vols) / np.sum(1 / vols) * float(rng.uniform(0.5, 0.9))
    cur = np.clip(base * (1 + rng.normal(0, 0.1, N_ASSETS)), 0, None)
    clusters = {a: f"C{int(rng.integers(1, 4))}" for a in ASSETS}
    ms = glob["ms"]
    gz = glob["gz"]
    stress = missing("MODE_STRESS", "probability", FAILED) if ms is None \
        else Feature("MODE_STRESS", ms, "probability",
                     label=mode_stress_label(ms))
    gap = missing("GAP_Z", "z", UNAVAILABLE) if gz is None \
        else Feature("GAP_Z", gz, "z", label=gap_z_label(gz))
    dd = glob["dd"]
    book = BookView(float(rng.uniform(0.95, 1.10)),
                    float(max(0.0, 1.0 - cur.sum())), dd,
                    drawdown_label(dd, DD_WARN), int(rng.integers(0, 21)))
    return Scenario(index, cat, split, feats, clusters,
                    dict(zip(ASSETS, cur.tolist())),
                    dict(zip(ASSETS, base.tolist())), stress, gap, book)


def generate(seed: int = SEED) -> List[Scenario]:
    rng = np.random.default_rng(seed)
    out: List[Scenario] = []
    for cat, count in CATEGORIES:
        for k in range(count):
            split = "test" if k % 5 in (2, 4) else "dev"
            out.append(_scenario(len(out), cat, split, rng))
    return out


def with_s_h(s: Scenario, asset: str, value: float) -> Scenario:
    """Copy of s with CUR_W = BASE_W for `asset` and a new S_H value."""
    feats = {a: dict(f) for a, f in s.features.items()}
    feats[asset]["S_H"] = sh_feature(value)
    w_cur = dict(s.w_cur)
    w_cur[asset] = s.w_a[asset]
    return replace(s, features=feats, w_cur=w_cur)
