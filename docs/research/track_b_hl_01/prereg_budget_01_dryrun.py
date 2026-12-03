"""
prereg_budget_01_dryrun.py — DRY RUN of the registry line of TB_HL_02_BUDGET
(docs/research/track_b_hl_01/PREREG_BUDGET_01.md).

    cd backend && python ../docs/research/track_b_hl_01/prereg_budget_01_dryrun.py

Writes NOTHING to the study registry (registry.jsonl) or to the audit registry (audit/registry_audit.jsonl): the line
is built by the real `research.registry.append_trial` (the existing hash function, the same canonical JSON, the same
prev_hash rule) on a temporary COPY of the study registry, then printed. The sha256 of both real files and the integrity
of both chains are checked before and after and must be unchanged. There is no write option: the real append is a
later, deliberate step (PREREG_BUDGET_01.md §9).

`ts` and the git fields enter the hash; they are fixed here (DRY_RUN_TS, the merge commit of PR #53) so that the output
is reproducible. A real append carries its own ts and commit, and the spec sha256 changes when the draft becomes the
frozen text: the printed hash verifies the mechanism and the content of the line, it is not a commitment.

Reads no market data: only the two registries and the draft text.
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parents[2] / "backend"
sys.path.insert(0, str(BACKEND))

from research import registry  # noqa: E402

STUDY = HERE / "registry.jsonl"
AUDIT = HERE / "audit" / "registry_audit.jsonl"
SPEC = HERE / "PREREG_BUDGET_01.md"

DRY_RUN_TS = datetime(2026, 12, 2, 16, 0, 0, tzinfo=timezone.utc)
GIT = {"git_commit": "b4d56b791d8caf5dc1677bc81a0cab711490a089", "git_dirty": False}  # main after PR #53

# AUDIT.md, "Registro dell'audit e conteggio delle prove": 23 registered (A0 3 + B0 14 + B1 2 + D1 2 + D2 1 + D3 1)
# + 4 diagnostics declared in D0 = 27. The registry fields alone give 20 (A0 has no field: its config says
# counts_as_trials = 1 for A1 on C1, while AUDIT.md counts A1 on C1, C2, C3; D0 has 0 in the field).
AUDIT_A0_A1_TRIALS = 3
AUDIT_D0_DIAGNOSTICS = 4
AUDIT_TOTAL_PER_AUDIT_MD = 27
THIS_TRIALS = 3  # K = 10 (primary), K = 5, K = 20


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def counts() -> dict:
    study_trials = max(int((e.get("config") or {}).get("cumulative_trials") or 0) for e in registry.read_trials(STUDY))
    audit_fields = sum(int((e.get("config") or {}).get("trials_registered_by_this_line") or 0)
                       for e in registry.read_trials(AUDIT))
    audit_total = audit_fields + AUDIT_A0_A1_TRIALS + AUDIT_D0_DIAGNOSTICS
    assert audit_fields == 20 and audit_total == AUDIT_TOTAL_PER_AUDIT_MD, (audit_fields, audit_total)
    return {"study": study_trials, "audit": audit_total, "audit_registry_fields_only": audit_fields,
            "this": THIS_TRIALS, "total": study_trials + audit_total + THIS_TRIALS,
            "total_registry_fields_only": study_trials + audit_fields + 1 + THIS_TRIALS}


def build_config(n: dict) -> dict:
    return dict(
        id="TB_HL_02_BUDGET", phase=2, family="H5", stage="pre-registration: ex-ante position budget", interval="1d",
        cell="C1 (7c4c23cf9923: k 2.5, large tercile, h 0, delta 0)", margin="cross",
        spec_file="docs/research/track_b_hl_01/PREREG_BUDGET_01.md", spec_sha256=sha256(SPEC),
        budget={"K_primary": 10, "K_sensitivities": [5, 20], "weight_per_slot": "L*E_t/K",
                "priority": "trailing adv rank descending, ties alphabetical, no returns",
                "k_choice": "inherited from AUDIT.md section 4 R1 (cap 0.5 = 10 positions), "
                            "chosen AFTER seeing its result"},
        leverage={"rule": "L = min(f*Kelly, L_safe_pess_stress)", "f": 0.5, "f_declared": True,
                  "stress": "crash depth of 2025-10-10 x 1.25", "buffer_k": 1.5},
        decision_rule="adopt the budget only if (a) conservative-fill net t >= 2.5, "
                      "(b) L_safe_pess_stress(budget) >= 1.5 x L_safe_pess_stress(no budget), "
                      "(c) shrunk P(x2)(budget) > shrunk P(x2)(no budget); "
                      "else C1 without budget at L = L_safe_pess_stress",
        dsr="reported as a statistic with a band on N_eff; never decides",
        trials_registered_by_this_line=n["this"], cumulative_trials=n["total"],
        trial_count={"study": n["study"], "audit": n["audit"], "this": n["this"], "total": n["total"]},
        validation={"read": False, "frozen_token": False,
                    "note": "discovery window only; no 'frozen' field: this line is not a validation token"},
    )


def main() -> int:
    before = {p.name: sha256(p) for p in (STUDY, AUDIT)}
    n_study_before, n_audit_before = registry.verify(STUDY), registry.verify(AUDIT)
    head = registry.read_trials(STUDY)[-1]["entry_hash"]
    n = counts()
    cfg = build_config(n)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "registry_copy.jsonl"
        tmp.write_bytes(STUDY.read_bytes())
        assert tmp.resolve() != STUDY.resolve()
        e = registry.append_trial(
            "track_b_hl_01", label="exploratory", config=cfg,
            dataset_window={"discovery": "[2023-03-14, 2026-01-01)", "interval": "1d"}, metrics={},
            note="pre-registration: TB_HL_02_BUDGET (H5 / C1 with an ex-ante position budget; "
                 "K = 10 primary, 5 and 20)",
            path=tmp, now=DRY_RUN_TS, git=GIT)
        n_copy = registry.verify(tmp)
        assert e["prev_hash"] == head and n_copy == n_study_before + 1
    after = {p.name: sha256(p) for p in (STUDY, AUDIT)}
    assert before == after, "a real registry file changed"
    assert (registry.verify(STUDY), registry.verify(AUDIT)) == (n_study_before, n_audit_before)

    print("DRY RUN: nothing was written to the study or audit registry")
    print(f"chains before/after (unchanged): study {n_study_before} lines, audit {n_audit_before} lines; "
          f"sha256 study {before['registry.jsonl'][:16]}…, audit {before['registry_audit.jsonl'][:16]}…")
    print(f"prev_hash (study head): {e['prev_hash']}")
    print("line that would be appended (canonical JSON):")
    print(registry.canonical(e))
    print(f"entry_hash: {e['entry_hash']}")
    print(f"trial count: study {n['study']} + audit {n['audit']} + this {n['this']} = N total {n['total']} "
          f"(registry fields only: {n['total_registry_fields_only']})")
    print(f"temporary copy chain after the append: {n_copy} lines OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
