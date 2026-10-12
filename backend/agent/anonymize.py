"""
agent/anonymize.py — anonymous asset ids (A01…A16) from a permutation seeded
per epoch. Applied always, live and replay; the mapping is stored with the
epoch and never sent to the LLM.
"""

from __future__ import annotations

from typing import Dict, Sequence

import numpy as np


def id_mapping(tickers: Sequence[str], seed: int, prefix: str = "A",
               width: int = 2) -> Dict[str, str]:
    """{ticker: id}; ticker i gets id number perm[i] + 1."""
    perm = np.random.default_rng(int(seed)).permutation(len(tickers))
    return {t: f"{prefix}{int(p) + 1:0{width}d}"
            for t, p in zip(tickers, perm)}


def invert(mapping: Dict[str, str]) -> Dict[str, str]:
    return {v: k for k, v in mapping.items()}
