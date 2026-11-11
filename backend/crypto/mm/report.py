"""
Replay report (C1_THEORY §6.4): daily.csv (one row per agent and UTC day: Prop. 1.1 decomposition, returns,
buy-and-hold), markout.csv (markout curve of the simulated fills), summary.json and report.md.

Inference: unit = complete UTC day; mean with Newey–West SE (lag floor(4(T/100)^(2/9))), circular block bootstrap
CI, MDE = (z_0.975 + z_0.80) SE; one Benjamini–Hochberg family at q = 0.10 over every primary (policy vs null) and
contrast (P2 − P1, P1 − P0, per latency). T < 60 days, a non-'through' fill mode or unknown fees for net figures
=> descriptive only, stated in the report.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from models.market_making import markout as mkt
from models.market_making import stats as st

from .calibrate import _clean

DAILY_COLS = [
    "policy",
    "latency_ms",
    "fill_mode",
    "day",
    "partial",
    "n_fills",
    "n_buy",
    "n_sell",
    "volume_quote",
    "initial_inventory",
    "spread",
    "markout",
    "inventory",
    "funding",
    "fees",
    "gross",
    "net",
    "ret",
    "ret_net",
    "bh",
    "excess_vs_bh",
    "excess_vs_bh_net",
    "max_abs_units",
    "end_units",
    "n_orders",
    "gap_s",
    "identity_residual",
]
MIN_DAYS_INFERENTIAL = 60


def _fmt(x: Any) -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return ""
    return repr(float(x)) if isinstance(x, (float, np.floating)) else str(x)


def _p(x: Optional[float]) -> str:
    return "n/a" if x is None or not math.isfinite(x) else f"{x:.3g}"


def _bps(x: Optional[float]) -> str:
    return "n/a" if x is None or not math.isfinite(x) else f"{x * 1e4:.3f}"


def agent_rows(agent) -> List[Dict[str, Any]]:
    pol, lat = agent.policy.name, agent.L / 1e6
    rows = []
    for d in agent.days:
        dec = d.decomposition
        rows.append(
            {
                "policy": pol,
                "latency_ms": lat,
                "fill_mode": agent.cfg.fill_mode,
                "day": d.day.split(" ")[0],
                "partial": "(partial)" in d.day,
                "n_fills": d.n_fills,
                "n_buy": d.n_buy,
                "n_sell": d.n_sell,
                "volume_quote": d.volume_quote,
                "initial_inventory": dec["initial_inventory"],
                "spread": dec["spread"],
                "markout": dec["markout"],
                "inventory": dec["inventory"],
                "funding": dec["funding"],
                "fees": dec["fees"],
                "gross": dec["gross"],
                "net": dec["net"],
                "ret": d.ret,
                "ret_net": d.ret_net,
                "bh": d.bh,
                "excess_vs_bh": d.excess_vs_bh,
                "excess_vs_bh_net": d.excess_vs_bh_net,
                "max_abs_units": d.max_abs_units,
                "end_units": d.end_units,
                "n_orders": d.n_orders,
                "gap_s": d.gap_s,
                "identity_residual": d.identity_residual,
            }
        )
    return rows


def _series(rows: List[Dict[str, Any]], key: str) -> np.ndarray:
    full = [r for r in rows if not r["partial"]] or rows
    return np.array([np.nan if r[key] is None else r[key] for r in full], dtype=float)


def summarize(agents: Sequence, *, fee_known: bool) -> Dict[str, Any]:
    per: Dict[str, Any] = {}
    rows_by: Dict[str, List[Dict[str, Any]]] = {}
    tests: List[Dict[str, Any]] = []
    for a in agents:
        key = f"{a.policy.name}@{a.L / 1e6:g}ms"
        rows = agent_rows(a)
        rows_by[key] = rows
        r = _series(rows, "ret")
        s: Dict[str, Any] = {
            "policy": a.policy.name,
            "latency_ms": a.L / 1e6,
            "days": int(r.size),
            "fills": int(sum(x["n_fills"] for x in rows)),
            "max_abs_units": float(max([x["max_abs_units"] for x in rows], default=0.0)),
            "ret": st.mean_hac(r),
            "ret_boot": st.circular_block_bootstrap_ci(r),
            "excess_vs_bh": st.mean_hac(_series(rows, "excess_vs_bh")),
            "totals": {
                k: float(np.nansum([x[k] for x in rows if x[k] is not None]))
                for k in ("initial_inventory", "spread", "markout", "inventory", "funding", "gross")
            },
            "max_identity_residual": float(max([x["identity_residual"] for x in rows], default=0.0)),
        }
        fe = getattr(a, "fair_edges", None)
        if fe:
            s["fair_edge_bps"] = st.mean_hac(np.asarray(fe) * 1e4)  # C2: side·(F − p)/p at the fills
        blocked = getattr(a.policy, "blocked", None)
        if blocked is not None:
            s["p3f_blocked_decisions"] = dict(blocked)
        if fee_known:
            s["ret_net"] = st.mean_hac(_series(rows, "ret_net"))
            s["totals"]["fees"] = float(np.nansum([x["fees"] or 0.0 for x in rows]))
            s["totals"]["net"] = float(np.nansum([x["net"] or 0.0 for x in rows]))
        per[key] = s
        if a.policy.name != "null":
            tests.append(
                {
                    "test": f"{key} vs null (mean daily R)",
                    "p": s["ret"]["p"],
                    "mean": s["ret"]["mean"],
                    "se": s["ret"]["se"],
                    "mde": s["ret"]["mde"],
                    "n": s["ret"]["n"],
                }
            )
    # paired contrasts per latency
    lats = sorted({a.L for a in agents})
    for L in lats:
        for hi, lo in (("P2", "P1"), ("P1", "P0"), ("P3", "P0"), ("P3f", "P3")):
            ka, kb = f"{hi}@{L / 1e6:g}ms", f"{lo}@{L / 1e6:g}ms"
            if ka in rows_by and kb in rows_by:
                da = {x["day"]: x["ret"] for x in rows_by[ka] if not x["partial"]} or {
                    x["day"]: x["ret"] for x in rows_by[ka]
                }
                db = {x["day"]: x["ret"] for x in rows_by[kb] if not x["partial"]} or {
                    x["day"]: x["ret"] for x in rows_by[kb]
                }
                common = sorted(set(da) & set(db))
                diff = np.array([da[d] - db[d] for d in common])
                h = st.mean_hac(diff)
                tests.append(
                    {
                        "test": f"{ka} - {kb} (paired daily R)",
                        "p": h["p"],
                        "mean": h["mean"],
                        "se": h["se"],
                        "mde": h["mde"],
                        "n": h["n"],
                    }
                )
    mask = st.benjamini_hochberg([t["p"] for t in tests], q=0.10)
    for t, m in zip(tests, mask):
        t["bh_discovery_q10"] = bool(m)
    return {"per_agent": per, "tests": tests, "rows": rows_by}


def markout_rows(agent, horizons_ns: Sequence[int]) -> List[Dict[str, Any]]:
    if not agent.all_markouts:
        return []
    M = np.array([m for _, _, m in agent.all_markouts], dtype=float) * 1e4
    curve = mkt.markout_curve(M, list(horizons_ns), B=500)
    return [
        {
            "policy": agent.policy.name,
            "latency_ms": agent.L / 1e6,
            "tau_s": c["tau"] / 1e9,
            "n": c["n"],
            "mean_bps": c["mean"],
            "se_hac_bps": c["se_hac"],
            "lo_hac_bps": c["lo_hac"],
            "hi_hac_bps": c["hi_hac"],
            "lo_boot_bps": c["lo_boot"],
            "hi_boot_bps": c["hi_boot"],
        }
        for c in curve
    ]


def write(out_dir: Path, agents: Sequence, meta: Dict[str, Any], sim_stats: Dict[str, Any]) -> Dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fee_known = meta.get("maker_fee") is not None
    summ = summarize(agents, fee_known=fee_known)
    with open(out_dir / "daily.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(DAILY_COLS)
        for rows in summ["rows"].values():
            for r in rows:
                w.writerow([_fmt(r[c]) if not isinstance(r[c], (str, bool)) else r[c] for c in DAILY_COLS])
    mrows = [r for a in agents for r in markout_rows(a, meta["horizons_ns"])]
    with open(out_dir / "markout.csv", "w", newline="") as fh:
        cols = [
            "policy",
            "latency_ms",
            "tau_s",
            "n",
            "mean_bps",
            "se_hac_bps",
            "lo_hac_bps",
            "hi_hac_bps",
            "lo_boot_bps",
            "hi_boot_bps",
        ]
        w = csv.writer(fh)
        w.writerow(cols)
        for r in mrows:
            w.writerow([_fmt(r[c]) if not isinstance(r[c], str) else r[c] for c in cols])
    T = max((s["days"] for s in summ["per_agent"].values()), default=0)
    descriptive = T < MIN_DAYS_INFERENTIAL or meta.get("fill_mode") != "through"
    summary = {
        "meta": meta,
        "sim": sim_stats,
        "per_agent": summ["per_agent"],
        "tests": summ["tests"],
        "descriptive_only": descriptive,
        "days": T,
        "markout": mrows,
    }
    (out_dir / "summary.json").write_text(json.dumps(_clean(summary), indent=2, default=str))
    (out_dir / "report.md").write_text(render_md(summary, fee_known))
    return summary


def render_md(s: Dict[str, Any], fee_known: bool) -> str:
    m = s["meta"]
    L = [
        f"# {m.get('study_title', 'C1 market-making replay')} — {m.get('symbol')} ({m.get('source')})",
        "",
        "EXPLORATORY. Simulation only: no order was sent anywhere. Fill rule: a resting order fills only on a print "
        "strictly THROUGH its price, after its latency (C1_THEORY Prop. 2.3: a lower bound)."
        + (
            ""
            if m.get("fill_mode") == "through"
            else f" **Fill mode '{m.get('fill_mode')}' is a SENSITIVITY analysis, not the main figure.**"
        ),
        "",
        f"- window: {m.get('window')}  ·  days: {s['days']}  ·  holdout start: {m.get('holdout_start')}",
        "- maker fee: "
        + (str(m.get("maker_fee")) if fee_known else "unknown (null in fees.json) => gross only, " "no net figure"),
        f"- funding: {m.get('funding_note')}",
        f"- calibration: {m.get('calibration_sha256')}  ·  rec split: {m.get('rec_split') or '-'}",
        f"- capital {m.get('capital')}  ·  order notional {m.get('order_notional')}  ·  max inventory "
        f"{m.get('max_units')} orders  ·  participation cap {m.get('participation_cap')}  ·  gamma {m.get('gamma')}",
        f"- events {s['sim'].get('events')} (trades {s['sim'].get('trades')}, books {s['sim'].get('books')}, gaps "
        f"{s['sim'].get('gaps')}); clock regressions clamped: {s['sim'].get('regressions')}; median rx−ex "
        f"(ms, recorder only): {s['sim'].get('rx_minus_ex_median_ms')}",
        "",
        (
            "**Descriptive only**: fewer than 60 complete days, or a sensitivity fill mode."
            if s["descriptive_only"]
            else "Inferential: >= 60 complete days, strict fill rule."
        ),
        "",
        "## Per policy and latency (mean daily return on capital, bp/day)",
        "",
        "| agent | days | fills | mean R | SE (HAC) | MDE | mean R − BH | spread | markout | inventory | "
        + ("fees | net | " if fee_known else "")
        + "max |inv| |",
        "|---|---|---|---|---|---|---|---|---|---|" + ("---|---|" if fee_known else "") + "---|",
    ]
    for k, a in s["per_agent"].items():
        t = a["totals"]
        row = (
            f"| {k} | {a['days']} | {a['fills']} | {_bps(a['ret']['mean'])} | {_bps(a['ret']['se'])} | "
            f"{_bps(a['ret']['mde'])} | {_bps(a['excess_vs_bh']['mean'])} | {t['spread']:.4f} | "
            f"{t['markout']:.4f} | {t['inventory'] + t['initial_inventory']:.4f} | "
        )
        if fee_known:
            row += f"{t.get('fees', float('nan')):.4f} | {t.get('net', float('nan')):.4f} | "
        row += f"{a['max_abs_units']:.1f} |"
        L.append(row)
    L += [
        "",
        "Decomposition columns are totals in quote currency over the window (C1_THEORY Prop. 1.1); "
        "'inventory' includes the carried initial inventory. The comparison with buy-and-hold has the asset's daily "
        "variance in it (Obs. 1.3): read its MDE before reading its sign.",
        "",
        "## Tests (one Benjamini–Hochberg family, q = 0.10)",
        "",
        "| test | n | mean (bp/day) | SE | MDE | p | BH |",
        "|---|---|---|---|---|---|---|",
    ]
    for t in s["tests"]:
        L.append(
            f"| {t['test']} | {t['n']} | {_bps(t['mean'])} | {_bps(t['se'])} | {_bps(t['mde'])} | "
            f"{_p(t['p'])} | {'yes' if t['bh_discovery_q10'] else 'no'} |"
        )
    L += [
        "",
        "## Markout of the simulated fills (bp, positive = favourable)",
        "",
        "| agent | tau (s) | n | mean | 95% HAC | 95% bootstrap |",
        "|---|---|---|---|---|---|",
    ]
    for r in s["markout"]:
        L.append(
            f"| {r['policy']}@{r['latency_ms']:g}ms | {r['tau_s']:g} | {r['n']} | {r['mean_bps']:.3f} | "
            f"[{r['lo_hac_bps']:.3f}, {r['hi_hac_bps']:.3f}] | [{r['lo_boot_bps']:.3f}, {r['hi_boot_bps']:.3f}] |"
        )
    c2 = [(k, a) for k, a in s["per_agent"].items() if "fair_edge_bps" in a or "p3f_blocked_decisions" in a]
    if c2:
        L += [
            "",
            "## C2: edge vs the external fair value at the fills, and the P3f filter",
            "",
            "Planned edge = side·(F − p)/p at each fill, F = the fair value behind the quote (C2_THEORY §3). "
            "Net per fill ~ planned edge + markout vs F − fee; the 1 %/day condition is §3.4.",
            "",
            "| agent | fills | planned edge (bp) | SE | P3f decisions blocked (session/stale/uncertain/edge) |",
            "|---|---|---|---|---|",
        ]
        for k, a in c2:
            fe = a.get("fair_edge_bps") or {}
            bl = a.get("p3f_blocked_decisions")
            bls = "-" if not bl else (f"{bl['session']}/{bl['stale']}/{bl['uncertain']}/"
                                      f"{bl['edge_bid'] + bl['edge_ask']}")
            L.append(f"| {k} | {a['fills']} | {_p(fe.get('mean'))} | {_p(fe.get('se'))} | {bls} |")
    L += ["", "Files: daily.csv (one row per agent and day), markout.csv, summary.json.", ""]
    return "\n".join(L)
