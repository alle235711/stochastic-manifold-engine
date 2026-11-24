"""
research/bad_news/export.py — write the dataset folder bad_news_rebound_v1 for quantdesk-data (I/O).

Only redistributable material: EDGAR metadata and cleaned 8-K texts (US government, public domain), the derived event
and class tables, the S&P 500 membership sources (fja05680/sp500, MIT, with its licence; Wikipedia, CC BY-SA 4.0, with
attribution). Yahoo bars are NOT copied (Yahoo terms): only their sha256 in the manifest. Every dated row is re-checked
against the cut-off before writing (HoldoutViolation, never caught).

    python -m research.bad_news.export --out /path/to/quantdesk-data/bad_news_rebound_v1
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import pickle
import shutil
from pathlib import Path

import pandas as pd

from . import cutoff, study

MEMBERSHIP = Path("/home/user/bnr_data/membership")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def export(out: Path) -> dict:
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} exists and is not empty: frozen folders are never overwritten")
    out.mkdir(parents=True, exist_ok=True)
    d = study.data_dir()
    man = {"files": {}, "not_copied": {}}

    fl = pd.read_pickle(d / "filings.pkl")
    cutoff.assert_clean(fl["filing_date"], "filings")
    cutoff.assert_clean(fl["accepted_utc"], "filings accepted")
    fl2 = fl.assign(items=fl["items"].apply(lambda t: ";".join(t)), accepted_utc=fl["accepted_utc"].astype(str))
    p = out / "edgar_filings.csv.gz"
    with gzip.open(p, "wt", encoding="utf-8") as fh:
        fl2.to_csv(fh, index=False)
    man["files"][p.name] = {"rows": len(fl2), "first": fl2["filing_date"].min(), "last": fl2["filing_date"].max()}

    texts = pickle.load(open(d / "texts.pkl", "rb"))
    p = out / "edgar_8k_texts.jsonl.gz"
    with gzip.open(p, "wt", encoding="utf-8") as fh:
        for a in sorted(texts):
            fh.write(json.dumps({"adsh": a, "text": texts[a]}) + "\n")
    man["files"][p.name] = {"rows": len(texts)}

    for name in ["events_stocks.csv", "events_etfs.csv", "classified_primary.csv", "classified_late.csv"]:
        df = pd.read_csv(d / name)
        cutoff.assert_clean(df["t"], name)
        shutil.copy(d / name, out / name)
        man["files"][name] = {"rows": len(df), "first": str(df["t"].min()), "last": str(df["t"].max())}

    mdir = out / "membership"
    mdir.mkdir()
    for f in sorted(MEMBERSHIP.glob("*")):
        shutil.copy(f, mdir / f.name)
        man["files"][f"membership/{f.name}"] = {}
    (mdir / "ATTRIBUTION.md").write_text(
        "fja_*: github fja05680/sp500, MIT licence (fja_LICENSE.txt). wiki_*: Wikipedia, 'List of S&P 500 companies' "
        "and 'Historical components of the S&P 500' (action=raw, 2026-11-24), CC BY-SA 4.0, (c) Wikipedia "
        "contributors. Rows dated 2026-08-01 or later are present in these raw copies but dropped by every parser of the "
        "study (survivorship_membership.py) and never entered a table.\n", encoding="utf-8")

    for f in sorted(out.rglob("*")):
        if f.is_file():
            man["files"].setdefault(str(f.relative_to(out)), {})["sha256"] = _sha(f)
    etf_man = json.loads((d / "etf" / "etf_manifest.json").read_text())
    man["not_copied"]["etf_panel.csv.gz"] = {**etf_man, "why": "Yahoo Finance terms: not redistributed; refetch with "
                                             "research.bad_news.prices.fetch_etfs and compare the sha256"}
    man["not_copied"]["stock panel"] = "quantdesk-data scenarios_probability_qc_d1_v1/panel.csv.gz (already there)"
    (out / "MANIFEST.json").write_text(json.dumps(man, indent=1, default=str), encoding="utf-8")
    return man


if __name__ == "__main__":  # pragma: no cover
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    print(json.dumps(export(Path(a.out)), indent=1, default=str)[:2000])
