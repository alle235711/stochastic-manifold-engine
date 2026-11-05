"""
agent/report_v2.py — protocol v2 report of a v2 ledger (replay or live).
================================================================================
Pre-registered protocol v2 (agent/protocol/elfo_protocol_v2.json):
  primary     mean of d_t = r_B_t - r_A_t on the sessions with
              as_of > llm_training_cutoff; H1: E[d] > 0, one-sided, 5%,
              Newey-West HAC (the v1 test, agent.report.hac_mean_test);
  secondary   the same test before the cutoff (CONTAMINABLE); r_A - r_C
              (deterministic signals); r_A - r_A0 (exit rules); r_X - r_B
              (intraday execution, shadow); r_H - r_B (analyst); Sharpe,
              maximum drawdown and turnover of each book; exit fills and
              their slippage against the level.
Returns are attributed to the epoch that decided the holdings (as in v1);
statistics are computed per epoch and never aggregated across epochs, nor
with v1. The ledger is opened read-only.

Protocol v4 and later: the report adds the measurement layer
(agent.measure_v4: estimates with HAC SE, bootstrap CI, T and MDE, IC,
BH family, operational reliability) and the legacy "reject H0" column is not
printed: there is no pass/fail of the project.

CLI (from backend/): python -m agent.report_v2 --ledger PATH [--out DIR]
    [--intraday PATH] [--market-cache PATH] [--incidents PATH]
    [--repro-ledger PATH] [--through DATE]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from agent.config import file_sha256, load_config_v2
from agent.protocol import load_protocol_v2, protocol_v2_path
from agent.report import (
    ALPHA, _diff, _f, _load, _test_row, book_returns, book_stats,
    hac_mean_test,
)

BOOKS_V2 = ("C", "A", "B", "A0", "X", "H")
CONTRASTS = (("B", "A", "d = r_B − r_A"), ("A", "C", "r_A − r_C"),
             ("A", "A0", "r_A − r_A0 (uscite)"),
             ("X", "B", "r_X − r_B (esecuzione intraday)"),
             ("H", "B", "r_H − r_B (analista)"))


def _exit_fills(path: Path) -> pd.DataFrame:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return pd.read_sql_query("SELECT * FROM exit_fills", conn)
    except Exception:
        return pd.DataFrame(columns=["book", "session", "slippage_rel",
                                     "intraday"])
    finally:
        conn.close()


def build_report_v2(ledger_path: Path, cfg=None, *, intraday_path=None,
                    cache_path=None, incidents_path=None, repro_ledger=None,
                    through=None) -> Dict[str, Any]:
    cfg = cfg or load_config_v2()
    cutoff = str(cfg.protocol.llm_training_cutoff)
    proto = load_protocol_v2(cfg)
    current = file_sha256(protocol_v2_path(cfg))
    data = _load(Path(ledger_path))
    ret = book_returns(data["nav"], data["cycles"], data["fills"], BOOKS_V2)
    ex = _exit_fills(Path(ledger_path))
    rep: Dict[str, Any] = {
        "ledger": str(ledger_path),
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": {"version": proto["version"], "hash": current,
                     "frozen": proto.get("frozen"), "alpha": ALPHA,
                     "hac_lag": proto["primary_endpoint"]["hac_lag"]},
        "llm_training_cutoff": cutoff, "epochs": [],
        "nav": [{"as_of": r.as_of, "book": r.book, "nav": float(r.nav),
                 "epoch": r.epoch} for r in ret.itertuples()],
    }
    for e in data["epochs"].sort_values("opened_as_of").itertuples():
        params = json.loads(e.params) if e.params else {}
        er = ret[ret.epoch == e.epoch_id]
        post, pre = er[er.as_of > cutoff], er[er.as_of <= cutoff]
        span = er["as_of"]
        entry = {
            "epoch_id": e.epoch_id,
            "identity": {k: params.get(k) for k in (
                "model_fingerprint", "prompt_global_hash",
                "prompt_assets_hash", "compiler_version", "config_hash",
                "protocol_hash", "universe_hash")},
            "opened_as_of": e.opened_as_of,
            "protocol_hash_ok": params.get("protocol_hash") == current,
            "sessions": [span.min(), span.max()] if len(span) else None,
            "n_post": int(post.as_of.nunique()),
            "n_pre": int(pre.as_of.nunique()),
            "primary": hac_mean_test(_diff(post, "B", "A")),
            "pre_cutoff": {**hac_mean_test(_diff(pre, "B", "A")),
                           "contaminable": True},
            "contrasts": {f"{x}-{y}": {"label": lab,
                                       "post": hac_mean_test(_diff(post, x,
                                                                   y)),
                                       "all": hac_mean_test(_diff(er, x,
                                                                  y))}
                          for x, y, lab in CONTRASTS},
            "books": {b: {name: book_stats(part.r, part.turnover)
                          for name, part in (("all", er[er.book == b]),
                                             ("post", post[post.book == b]))}
                      for b in BOOKS_V2 if (er.book == b).any()},
        }
        if len(span):
            f = ex[(ex.session >= span.min()) & (ex.session <= span.max())]
            entry["exit_fills"] = {
                f"{b}:{'intraday' if intr else 'open'}": {
                    "n": int(len(g)),
                    "mean_slippage_rel": float(g.slippage_rel.mean())}
                for (b, intr), g in f.groupby(["book", "intraday"])}
        rep["epochs"].append(entry)
    if int(proto["version"]) >= 4:
        from agent.measure_v4 import build_measure
        rep["measure_v4"] = build_measure(
            Path(ledger_path), cfg=cfg, protocol=proto,
            cache_path=cache_path, intraday_path=intraday_path,
            incidents_path=incidents_path, repro_ledger=repro_ledger,
            through=through)
        rep["timing_v4"] = _timing_section(
            Path(ledger_path), cfg, cache_path)
    return rep


def _timing_section(ledger_path: Path, cfg, cache_path) -> Dict[str, Any]:
    """S-TIMING (agent.measure_timing_v4): reads the ledger and the market
    cache read-only, per epoch; descriptive/insufficient without closes."""
    from agent import measure_v4 as m4
    from agent.measure_timing_v4 import FILL_COLUMNS, build_timing
    tab = m4.read_ledger_tables(ledger_path)
    ret = m4.book_returns(tab)
    closes = None
    if cache_path is not None and Path(cache_path).exists():
        closes = m4.closes_from_cache(Path(cache_path), list(cfg.symbols))
    cutoff = str(cfg.protocol.llm_training_cutoff)
    conn = sqlite3.connect(f"file:{ledger_path}?mode=ro", uri=True)
    try:
        fills = pd.read_sql_query(
            "SELECT " + ", ".join(FILL_COLUMNS) + " FROM fills", conn)
    finally:
        conn.close()
    return {"epochs": [
        {"epoch_id": e["epoch_id"],
         **build_timing(tab, ret, closes, list(cfg.symbols), e["epoch_id"],
                        cutoff, fills)}
        for e in tab["epochs"].sort_values("opened_as_of").to_dict(
            "records")]}


def render_markdown(rep: Dict[str, Any]) -> str:
    v4 = "measure_v4" in rep
    L = ["# Elfo v2 — report del protocollo", "",
         f"- Ledger: `{rep['ledger']}`",
         f"- Generato: {rep['generated_utc']}",
         f"- Protocollo v{rep['protocol']['version']} (congelato: "
         f"{rep['protocol']['frozen']}), hash `{rep['protocol']['hash']}`; "
         f"lag HAC `{rep['protocol']['hac_lag']}`; α unilaterale "
         f"{rep['protocol']['alpha']}",
         f"- Cutoff dell'LLM: {rep['llm_training_cutoff']} (endpoint "
         "primario: sedute successive)",
         f"- Epoche: {len(rep['epochs'])} (statistiche mai aggregate fra "
         "epoche)", ""]
    head = ("| Test | T | media | SE HAC | lag | t | p (unilaterale) | "
            "rifiuto H0 | stato |")
    sep = "|---|---|---|---|---|---|---|---|---|"
    for e in rep["epochs"]:
        L += [f"## Epoca `{e['epoch_id']}`", "",
              f"- Sedute {e['sessions']}: {e['n_pre']} prima e "
              f"{e['n_post']} dopo il cutoff; hash del protocollo "
              f"{'coincide' if e['protocol_hash_ok'] else 'DIVERSO'}",
              f"- Fingerprint del modello "
              f"`{e['identity']['model_fingerprint']}`", ""]
        if not v4:      # protocol v2 / v3: the legacy tests table
            L += [head, sep,
                  _test_row("**Primario** d = r_B − r_A (dopo il cutoff)",
                            e["primary"]),
                  _test_row("d = r_B − r_A prima del cutoff — CONTAMINABILE",
                            e["pre_cutoff"])]
            for k, c in e["contrasts"].items():
                if k == "B-A":
                    continue
                L.append(_test_row(f"{c['label']} dopo il cutoff",
                                   c["post"]))
        L += ["", "| Book | periodo | T | rendimento | Sharpe | max DD | "
              "turnover (ann.) |", "|---|---|---|---|---|---|---|"]
        for b, per in e["books"].items():
            for name, s in per.items():
                L.append(f"| {b} | {name} | {s['T']} | "
                         f"{_f(s.get('total_return'), '{:+.2%}')} | "
                         f"{_f(s.get('sharpe'), '{:.2f}')} | "
                         f"{_f(s.get('max_drawdown'), '{:.2%}')} | "
                         f"{_f(s.get('turnover_ann'), '{:.2f}')} |")
        if e.get("exit_fills"):
            L += ["", "Uscite eseguite: " + ", ".join(
                f"{k} ×{v['n']} (slippage medio "
                f"{v['mean_slippage_rel']:+.2%})"
                for k, v in sorted(e["exit_fills"].items()))]
        L.append("")
    if v4:
        from agent.measure_v4 import render_markdown as render_measure
        L.append(render_measure(rep["measure_v4"]))
        from agent.measure_timing_v4 import render_markdown as render_tm
        for t in rep["timing_v4"]["epochs"]:
            L.append(f"### Epoca `{t['epoch_id']}` — S-TIMING")
            L.append(render_tm(t))
    return "\n".join(L)


def write_outputs(rep: Dict[str, Any], out_dir: Path) -> Dict[str, str]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"markdown": out_dir / "report.md",
             "json": out_dir / "report.json", "nav_csv": out_dir / "nav.csv"}
    paths["markdown"].write_text(render_markdown(rep))
    paths["json"].write_text(json.dumps(
        {k: v for k, v in rep.items() if k != "nav"}, indent=2,
        default=str) + "\n")
    pd.DataFrame(rep["nav"], columns=["as_of", "book", "nav", "epoch"]
                 ).to_csv(paths["nav_csv"], index=False)
    if "timing_v4" in rep:
        from agent.measure_timing_v4 import per_asset_rows
        rows = [r for t in rep["timing_v4"]["epochs"]
                for r in per_asset_rows(t, t["epoch_id"])]
        paths["timing_assets_csv"] = out_dir / "timing_assets.csv"
        pd.DataFrame(rows, columns=[
            "epoch", "book", "ticker", "abar", "rbar", "static_term",
            "timing_term"]).to_csv(paths["timing_assets_csv"], index=False)
    return {k: str(v) for k, v in paths.items()}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Elfo v2 protocol report")
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--intraday", default=None, help="agent_intraday.db")
    ap.add_argument("--market-cache", default=None, help="market_cache.db")
    ap.add_argument("--incidents", default=None,
                    help="<ledger>.incidents.jsonl (default: next to the "
                    "ledger when it exists)")
    ap.add_argument("--repro-ledger", default=None,
                    help="second ledger of a run on the same inputs")
    ap.add_argument("--through", default=None, help="last as_of considered")
    args = ap.parse_args(argv)
    ledger = Path(args.ledger)
    out = Path(args.out) if args.out else \
        ledger.with_name(ledger.stem + "_report")
    inc = Path(args.incidents) if args.incidents else \
        ledger.with_name(ledger.stem + ".incidents.jsonl")
    rep = build_report_v2(
        ledger, intraday_path=args.intraday and Path(args.intraday),
        cache_path=args.market_cache and Path(args.market_cache),
        incidents_path=inc if inc.exists() else None,
        repro_ledger=args.repro_ledger and Path(args.repro_ledger),
        through=args.through)
    print(json.dumps(write_outputs(rep, out), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
