"""
audit/register.py — append one line to the AUDIT registry (hash-chained, same tool as every study:
backend/research/registry.py). The audit has its own chain, `registry_audit.jsonl`, whose first line quotes the head hash
of the study registry (docs/research/track_b_hl_01/registry.jsonl) and the study's trial count, so that the total count
(study + audit) is knowable. The study registry is NOT modified (its `registered_trials()` takes the max of the
`cumulative_trials` fields; writing there would change N for any later run of the study code).

    python audit/register.py LABEL FILE.json     # FILE.json = {"note": ..., "config": {...}, "dataset_window": {...}}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from research import registry  # noqa: E402

PATH = HERE / "registry_audit.jsonl"


def main(label: str, spec_file: str) -> None:
    spec = json.loads(Path(spec_file).read_text())
    e = registry.append_trial("track_b_hl_01_audit", label="exploratory", config=spec["config"],
                              dataset_window=spec.get("dataset_window", {}), metrics=spec.get("metrics", {}),
                              note=f"[{label}] " + spec.get("note", ""), path=PATH)
    print(label, e["entry_hash"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
