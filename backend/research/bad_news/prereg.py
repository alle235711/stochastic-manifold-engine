"""research/bad_news/prereg.py — write line 1 of the study registry (the pre-registration). Run once."""

from __future__ import annotations

import hashlib
from pathlib import Path

from research import registry

from . import paths, rules


def rules_sha256() -> str:
    return hashlib.sha256(Path(rules.__file__).read_bytes()).hexdigest()


def write_prereg(path: Path = paths.REGISTRY) -> dict:
    if path.exists() and path.read_text(encoding="utf-8").strip():
        raise SystemExit(f"{path} already has lines: the pre-registration is written once")
    return registry.append_trial(
        f"{rules.STUDY}.prereg",
        label="confirmatory",
        config={"prereg": rules.PREREG, "rules_py_sha256": rules_sha256()},
        dataset_window={"exploration": rules.EXPLORATION, "confirmation_reserved": rules.CONFIRMATION_RESERVED,
                        "cutoff": rules.CUTOFF.isoformat()},
        metrics={"prices_read": False, "returns_computed": False, "edgar_read": False},
        note="Line 1: pre-registration of events, classifier, validation V0/V1, quick check, arithmetic, survivorship "
             "and stop rule. Written and pushed before any price of the study is read.",
        path=path,
    )


if __name__ == "__main__":  # pragma: no cover
    e = write_prereg()
    print(e["entry_hash"], e["config"]["rules_py_sha256"])
