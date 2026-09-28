"""
agent/eval/cart.py — minimal deterministic CART (distillation diagnostic).
================================================================================
Gini impurity, depth <= 4, exhaustive splits at the midpoints between
consecutive distinct values of every feature, no sklearn. Ties are broken by
the lowest feature index, then the lowest threshold; the leaf prediction is
the majority class (ties: first class in sorted order). Trained on the dev
decisions, scored on the test decisions: accuracy >= 95% means the Elfo's
stances are distillable into a depth-4 tree of the features.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

import numpy as np


@dataclass
class Node:
    prediction: str
    n: int
    feature: Optional[int] = None
    threshold: Optional[float] = None
    left: Optional["Node"] = None
    right: Optional["Node"] = None


def _gini(counts: np.ndarray) -> np.ndarray:
    tot = counts.sum(axis=-1, keepdims=True)
    p = np.divide(counts, tot, out=np.zeros_like(counts, dtype=float),
                  where=tot > 0)
    return 1.0 - np.sum(p ** 2, axis=-1)


def _best_split(x: np.ndarray, y: np.ndarray, n_classes: int):
    n = y.size
    onehot = np.eye(n_classes)[y]
    parent = float(_gini(onehot.sum(axis=0)))
    best = (parent, None, None)
    for j in range(x.shape[1]):
        order = np.argsort(x[:, j], kind="stable")
        xs = x[order, j]
        left = np.cumsum(onehot[order], axis=0)[:-1]
        right = onehot.sum(axis=0)[None, :] - left
        nl = np.arange(1, n)
        ok = xs[1:] > xs[:-1]
        if not ok.any():
            continue
        imp = (nl * _gini(left) + (n - nl) * _gini(right)) / n
        imp = np.where(ok, imp, np.inf)
        i = int(np.argmin(imp))
        if imp[i] < best[0] - 1e-15:
            best = (float(imp[i]), j, float(0.5 * (xs[i] + xs[i + 1])))
    return best


def fit(x, y: Sequence[str], max_depth: int = 4,
        min_samples: int = 2) -> Node:
    x = np.asarray(x, dtype=float)
    classes = sorted(set(y))
    yi = np.array([classes.index(v) for v in y])

    def build(idx: np.ndarray, depth: int) -> Node:
        counts = np.bincount(yi[idx], minlength=len(classes))
        node = Node(classes[int(np.argmax(counts))], int(idx.size))
        if depth >= max_depth or idx.size < min_samples or \
                np.count_nonzero(counts) == 1:
            return node
        imp, j, thr = _best_split(x[idx], yi[idx], len(classes))
        if j is None:
            return node
        mask = x[idx, j] <= thr
        node.feature, node.threshold = j, thr
        node.left = build(idx[mask], depth + 1)
        node.right = build(idx[~mask], depth + 1)
        return node

    return build(np.arange(len(yi)), 0)


def predict(node: Node, x) -> List[str]:
    x = np.asarray(x, dtype=float)
    out = []
    for row in x:
        cur = node
        while cur.feature is not None:
            cur = cur.left if row[cur.feature] <= cur.threshold \
                else cur.right
        out.append(cur.prediction)
    return out


def accuracy(node: Node, x, y: Sequence[str]) -> float:
    pred = predict(node, x)
    return float(np.mean([p == t for p, t in zip(pred, y)])) if y else 0.0
