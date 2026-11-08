"""Loughran-McDonald dictionary baseline (design D.3) - loader for a USER-PROVIDED file.

The dictionary could not be downloaded from the development environment (no route to
``sraf.nd.edu``), and its licence has NOT been read (design V14, "to verify"): the study never
ships the file. Get it yourself from the Software Repository for Accounting and Finance,
University of Notre Dame:  https://sraf.nd.edu/loughranmcdonald-master-dictionary/
(file ``Loughran-McDonald_MasterDictionary_<year>.csv``), read the terms of use on that page
(academic / non-commercial research use is what is documented there as far as the author knows;
check before any other use), and point ``scorer.lm_dictionary_path`` in ``reader_config.json``
or ``--lm-dictionary PATH`` at it. The file's sha256 goes into the trial record.

Accepted formats
  * Master Dictionary CSV: a header with ``Word``, ``Negative``, ``Positive`` (case-insensitive);
    a word is negative/positive when the column is non-zero (the column holds the year the word
    was added to the list). Other columns are ignored.
  * Two plain text word lists (one word per line): ``--lm-positive`` and ``--lm-negative``.

Score of a text: tokens = upper-case alphabetic words; P and N = number of positive and negative
tokens; ``S = sign(P - N)`` in {-1, 0, +1}. Deterministic, no state."""

from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import FrozenSet, Optional, Tuple

_TOKEN = re.compile(r"[A-Za-z]+")


class LMDictionaryError(RuntimeError):
    pass


@dataclass(frozen=True)
class LMDictionary:
    positive: FrozenSet[str]
    negative: FrozenSet[str]
    sha256: str
    source: str

    def counts(self, text: str) -> Tuple[int, int]:
        p = n = 0
        for tok in _TOKEN.findall(text or ""):
            t = tok.upper()
            if t in self.positive:
                p += 1
            if t in self.negative:
                n += 1
        return p, n

    def score(self, text: str) -> int:
        p, n = self.counts(text)
        return (p > n) - (p < n)


def _sha(paths) -> str:
    h = hashlib.sha256()
    for p in paths:
        h.update(Path(p).read_bytes())
    return h.hexdigest()


def load_master_csv(path: Path | str) -> LMDictionary:
    p = Path(path)
    if not p.exists():
        raise LMDictionaryError(f"dictionary file not found: {p} (see the docstring of reader.lm_dictionary "
                                f"for where to get it)")
    pos, neg = set(), set()
    with open(p, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rd = csv.DictReader(fh)
        cols = {(c or "").strip().lower(): c for c in (rd.fieldnames or [])}
        missing = [c for c in ("word", "negative", "positive") if c not in cols]
        if missing:
            raise LMDictionaryError(f"{p}: missing column(s) {missing}; is this the Master Dictionary CSV?")
        for row in rd:
            w = (row[cols["word"]] or "").strip().upper()
            if not w:
                continue
            if _nonzero(row[cols["positive"]]):
                pos.add(w)
            if _nonzero(row[cols["negative"]]):
                neg.add(w)
    if not pos or not neg:
        raise LMDictionaryError(f"{p}: no positive or no negative words found")
    return LMDictionary(frozenset(pos), frozenset(neg), _sha([p]), str(p.name))


def _nonzero(v: Optional[str]) -> bool:
    try:
        return float(str(v).strip() or 0) != 0.0
    except ValueError:
        return False


def load_word_lists(positive: Path | str, negative: Path | str) -> LMDictionary:
    sets = []
    for p in (positive, negative):
        if not Path(p).exists():
            raise LMDictionaryError(f"word list not found: {p}")
        words = {ln.strip().upper() for ln in Path(p).read_text(encoding="utf-8", errors="replace").splitlines()
                 if ln.strip() and not ln.startswith("#")}
        if not words:
            raise LMDictionaryError(f"{p}: empty word list")
        sets.append(frozenset(words))
    return LMDictionary(sets[0], sets[1], _sha([positive, negative]), f"{Path(positive).name}+{Path(negative).name}")
