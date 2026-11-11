"""
Replay report (C1_THEORY §6.4): daily.csv (one row per agent and UTC day: Prop. 1.1 decomposition, returns,
buy-and-hold), markout.csv (markout curve of the simulated fills), summary.json and report.md.

Inference: unit = complete UTC day; mean with Newey–West SE (lag floor(4(T/100)^(2/9))), circular block bootstrap
CI, MDE = (z_0.975 + z_0.80) SE; one Benjamini–Hochberg family at q = 0.10 over every primary (policy vs null) and
contrast (P2 − P1, P1 − P0, per latency). T < 60 days, a non-'through' fill mode or unknown fees for net figures
=> descriptive only, stated in the report.

Which return: R_d = Pi_d / C with Pi_d the day's P&L marked to mid (C_THEORY Prop. 1.1) and C the (constant) capital.
When the maker fee is known the statistics, the tests and the paired contrasts use the NET return (gross - fees);
with an unknown fee only the gross exists and the report says so. Exact identities (checked by tests to 1e-9):
    Pi_d(gross) = initial_inventory_d + spread_d + markout_d + inventory_d - funding_d      (per day)
    Pi_d(net)   = Pi_d(gross) - fees_d
    mean R      = (1/|F|) sum_{d in F} Pi_d / C,   F = days used in the statistics
so  mean R * |F| * C = sum_{d in F} Pi_d.  The statistics use only the COMPLETE UTC days F (a partial last day is
excluded when at least one complete day exists); sums over every row also contain the excluded days.
"""

from __future__ import annotations

import csv
import json
import math
from datetime import date, timedelta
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
    "covered_s",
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
                "covered_s": d.covered_s,
            }
        )
    return rows


def _used(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Rows entering the statistics: the complete UTC days (all rows only if no day is complete)."""
    return [r for r in rows if not r["partial"]] or rows


def _series(rows: List[Dict[str, Any]], key: str) -> np.ndarray:
    return np.array([np.nan if r[key] is None else r[key] for r in _used(rows)], dtype=float)


def _totals(rows: List[Dict[str, Any]], fee_known: bool) -> Dict[str, float]:
    t = {
        k: float(np.nansum([x[k] for x in rows if x[k] is not None]))
        for k in ("initial_inventory", "spread", "markout", "inventory", "funding", "gross")
    }
    if fee_known:
        t["fees"] = float(np.nansum([x["fees"] or 0.0 for x in rows]))
        t["net"] = float(np.nansum([x["net"] or 0.0 for x in rows]))
    return t


def reconcile(rows: List[Dict[str, Any]], capital: float, mean_gross: Optional[float], mean_net: Optional[float],
              fee_known: bool) -> Dict[str, Any]:
    """
    The exact link between `mean R` and the decomposition totals (module docstring). `*_check` recomputes the
    mean from the sums, `*_error` is its distance from the reported mean (0 up to rounding).
    """
    used = _used(rows)
    ids = {id(r) for r in used}
    excl = [r for r in rows if id(r) not in ids]

    def g(rs):
        return float(np.nansum([r["gross"] for r in rs]))

    def n(rs):
        return float(np.nansum([r["net"] for r in rs if r["net"] is not None]))

    def comp(r):  # gross - (initial + spread + markout + inventory - funding)
        return abs(r["gross"] - (r["initial_inventory"] + r["spread"] + r["markout"] + r["inventory"] - r["funding"]))

    out: Dict[str, Any] = {
        "capital": capital,
        "rows": len(rows),
        "days_used": len(used),
        "days_excluded": len(excl),
        "sum_gross_all": g(rows),
        "sum_gross_used": g(used),
        "sum_gross_excluded": g(excl),
        # per-row identity: gross = initial + spread + markout + inventory - funding
        "max_gross_component_residual": float(max([comp(r) for r in rows], default=0.0)),
    }
    chk = out["sum_gross_used"] / (capital * len(used)) if used else float("nan")
    out["mean_R_gross_check"] = chk
    out["mean_R_gross_error"] = (
        abs(chk - mean_gross) if (mean_gross is not None and math.isfinite(mean_gross) and math.isfinite(chk)) else None
    )
    if fee_known:
        out["sum_net_all"], out["sum_net_used"], out["sum_net_excluded"] = n(rows), n(used), n(excl)
        out["max_net_component_residual"] = float(
            max([abs(r["net"] - (r["gross"] - (r["fees"] or 0.0))) for r in rows if r["net"] is not None], default=0.0)
        )
        chn = out["sum_net_used"] / (capital * len(used)) if used else float("nan")
        out["mean_R_net_check"] = chn
        out["mean_R_net_error"] = (
            abs(chn - mean_net) if (mean_net is not None and math.isfinite(mean_net) and math.isfinite(chn)) else None
        )
    return out


def _requested_days(meta: Dict[str, Any]) -> List[str]:
    a, b = meta.get("first_day"), meta.get("last_day")
    if not (a and b) and meta.get("window") and ".." in str(meta["window"]):
        a, b = str(meta["window"]).split("..", 1)
    if not (a and b):
        return []
    d0, d1 = date.fromisoformat(str(a)), date.fromisoformat(str(b))
    return [(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]


def _hms(sec: float) -> str:
    return f"{int(sec // 3600):02d}:{int(sec % 3600 // 60):02d}:{int(sec % 60):02d}"


def days_detail(rows_by: Dict[str, List[Dict[str, Any]]], meta: Dict[str, Any]) -> List[Dict[str, Any]]:
    """One entry per requested UTC day (plus any row outside the request): used / excluded, with the reason."""
    rows = next(iter(rows_by.values()), [])  # every agent sees the same days
    by_day = {r["day"]: r for r in rows}
    used_days = {r["day"] for r in _used(rows)}
    days = sorted(set(_requested_days(meta)) | set(by_day))
    out = []
    for d in days:
        r = by_day.get(d)
        if r is None:
            out.append(
                {
                    "day": d,
                    "status": "no_row",
                    "covered_s": None,
                    "reason": "no market event in this UTC day, so the simulator produced no row for it",
                }
            )
        elif d in used_days:
            out.append({"day": d, "status": "used", "covered_s": r["covered_s"], "reason": ""})
        else:
            cs = float(r["covered_s"])
            out.append(
                {
                    "day": d,
                    "status": "excluded_partial",
                    "covered_s": cs,
                    "reason": f"partial day: market data cover {cs:.0f} s of 86400 s (last event at "
                    f"{_hms(cs)} UTC); the simulator flags the "
                    "last day partial when its last event is more than 1 s before midnight, and partial days are "
                    "left out of the daily-return statistics",
                }
            )
    return out


def summarize(agents: Sequence, *, fee_known: bool) -> Dict[str, Any]:
    per: Dict[str, Any] = {}
    rows_by: Dict[str, List[Dict[str, Any]]] = {}
    tests: List[Dict[str, Any]] = []
    # the statistics, the tests and the contrasts use NET when the fee is known, GROSS otherwise
    series = "net" if fee_known else "gross"
    hkey = "ret_net" if fee_known else "ret"
    ekey = "excess_vs_bh_net" if fee_known else "excess_vs_bh"
    for a in agents:
        key = f"{a.policy.name}@{a.L / 1e6:g}ms"
        rows = agent_rows(a)
        rows_by[key] = rows
        used = _used(rows)
        s: Dict[str, Any] = {
            "policy": a.policy.name,
            "latency_ms": a.L / 1e6,
            "days": int(len(used)),
            "fills": int(sum(x["n_fills"] for x in rows)),  # every row, partial days included (back-compat)
            "fills_used": int(sum(x["n_fills"] for x in used)),
            "max_abs_units": float(max([x["max_abs_units"] for x in rows], default=0.0)),
            "ret": st.mean_hac(_series(rows, "ret")),  # GROSS
            "ret_boot": st.circular_block_bootstrap_ci(_series(rows, "ret")),
            "excess_vs_bh": st.mean_hac(_series(rows, "excess_vs_bh")),  # GROSS
            "series": series,
            "totals": _totals(rows, fee_known),  # every row (back-compat)
            "totals_used": _totals(used, fee_known),  # the days entering the statistics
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
            s["ret_net_boot"] = st.circular_block_bootstrap_ci(_series(rows, "ret_net"))
            s["excess_vs_bh_net"] = st.mean_hac(_series(rows, "excess_vs_bh_net"))
        s["headline"] = s["ret_net"] if fee_known else s["ret"]
        s["excess_headline"] = s["excess_vs_bh_net"] if fee_known else s["excess_vs_bh"]
        s["reconciliation"] = reconcile(
            rows,
            float(a.cfg.capital),
            s["ret"]["mean"],
            s["ret_net"]["mean"] if fee_known else None,
            fee_known,
        )
        per[key] = s
        if a.policy.name != "null":
            tests.append(
                {
                    "test": f"{key} vs null (mean daily R, {series})",
                    "p": s["headline"]["p"],
                    "mean": s["headline"]["mean"],
                    "se": s["headline"]["se"],
                    "mde": s["headline"]["mde"],
                    "n": s["headline"]["n"],
                }
            )
    # paired contrasts per latency
    lats = sorted({a.L for a in agents})
    for L in lats:
        for hi, lo in (("P2", "P1"), ("P1", "P0"), ("P3", "P0"), ("P3f", "P3")):
            ka, kb = f"{hi}@{L / 1e6:g}ms", f"{lo}@{L / 1e6:g}ms"
            if ka in rows_by and kb in rows_by:
                da = {x["day"]: x[hkey] for x in _used(rows_by[ka])}
                db = {x["day"]: x[hkey] for x in _used(rows_by[kb])}
                common = sorted(set(da) & set(db))
                diff = np.array([da[d] - db[d] for d in common])
                h = st.mean_hac(diff)
                tests.append(
                    {
                        "test": f"{ka} - {kb} (paired daily R, {series})",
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
    return {"per_agent": per, "tests": tests, "rows": rows_by, "series": series, "excess_key": ekey}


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
        "series": summ["series"],
        "days_detail": days_detail(summ["rows"], meta),
        "markout": mrows,
    }
    (out_dir / "summary.json").write_text(json.dumps(_clean(summary), indent=2, default=str))
    (out_dir / "report.md").write_text(render_md(summary, fee_known))
    return summary


def _e(x: Optional[float]) -> str:
    return "n/a" if x is None or not math.isfinite(x) else f"{x:.1e}"


def _excluded_line(s: Dict[str, Any]) -> str:
    ex = [d for d in s.get("days_detail", []) if d["status"] != "used"]
    if not ex:
        return "- excluded days: none"
    return "- excluded days: " + "; ".join(f"{d['day']} ({d['status']})" for d in ex) + " — reasons in the Days table"


def render_md(s: Dict[str, Any], fee_known: bool) -> str:
    m = s["meta"]
    ser = s.get("series", "net" if fee_known else "gross")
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
        f"- window requested: {m.get('window')} ({len(_requested_days(m)) or '?'} UTC days)  ·  days used in the "
        f"statistics: {s['days']}  ·  holdout start: {m.get('holdout_start')}",
        _excluded_line(s),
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
        f"## Per policy and latency (mean daily return on capital, bp/day; series: {ser.upper()})",
        "",
        f"R_d = Π_d / C with C = {m.get('capital')} (constant). "
        + (
            "Maker fee known: **mean R net** (= (gross − fees) / C) is the series of the SE, MDE, BH comparison and "
            "of every test below; mean R gross is shown for reference."
            if fee_known
            else "Maker fee unknown: only the **gross** return exists; no net figure is shown or tested."
        ),
        "Totals are in quote currency over the days used (the complete UTC days), see the reconciliation below.",
        "",
        "| agent | days used | fills | mean R gross | "
        + ("mean R net | " if fee_known else "")
        + f"SE (HAC, {ser}) | MDE ({ser}) | mean R − BH ({ser}) | spread | markout | inventory* | funding | gross | "
        + ("fees | net | " if fee_known else "")
        + "max |inv| |",
        "|---|---|---|---|"
        + ("---|" if fee_known else "")
        + "---|---|---|---|---|---|---|---|---|"
        + ("---|---|" if fee_known else "")
        + "---|",
    ]
    for k, a in s["per_agent"].items():
        t = a["totals_used"]
        h = a["headline"]
        row = f"| {k} | {a['days']} | {a['fills_used']} | {_bps(a['ret']['mean'])} | "
        if fee_known:
            row += f"{_bps(a['ret_net']['mean'])} | "
        row += (
            f"{_bps(h['se'])} | {_bps(h['mde'])} | {_bps(a['excess_headline']['mean'])} | {t['spread']:.4f} | "
            f"{t['markout']:.4f} | {t['inventory'] + t['initial_inventory']:.4f} | {t['funding']:.4f} | "
            f"{t['gross']:.4f} | "
        )
        if fee_known:
            row += f"{t.get('fees', float('nan')):.4f} | {t.get('net', float('nan')):.4f} | "
        row += f"{a['max_abs_units']:.1f} |"
        L.append(row)
    L += [
        "",
        "Decomposition columns are totals in quote currency (C1_THEORY Prop. 1.1): gross = spread + markout + "
        "inventory* − funding, where 'inventory*' includes the carried initial inventory; net = gross − fees. "
        "The comparison with buy-and-hold has the asset's daily variance in it (Obs. 1.3): read its MDE before "
        "reading its sign.",
        "",
        "## Reconciliation of mean R with the totals (exact)",
        "",
        "mean R = (1/|F|) Σ_{d∈F} Π_d / C over the days used F, hence mean R · |F| · C = Σ_{d∈F} Π_d. "
        "Sums over every row also contain the excluded (partial) days. 'check' recomputes mean R from the sums "
        "and 'error' is its distance from the reported mean (rounding only).",
        "",
        "| agent | rows | days used | Σ gross all rows | Σ gross used | Σ gross excluded | mean R gross (bp/d) | "
        "check | error |"
        + (" Σ net used | mean R net (bp/d) | check | error |" if fee_known else ""),
        "|---|---|---|---|---|---|---|---|---|" + ("---|---|---|---|" if fee_known else ""),
    ]
    for k, a in s["per_agent"].items():
        r = a["reconciliation"]
        row = (
            f"| {k} | {r['rows']} | {r['days_used']} | {r['sum_gross_all']:.4f} | {r['sum_gross_used']:.4f} | "
            f"{r['sum_gross_excluded']:.4f} | {_bps(a['ret']['mean'])} | {_bps(r['mean_R_gross_check'])} | "
            f"{_e(r['mean_R_gross_error'])} |"
        )
        if fee_known:
            row += (
                f" {r['sum_net_used']:.4f} | {_bps(a['ret_net']['mean'])} | {_bps(r['mean_R_net_check'])} | "
                f"{_e(r['mean_R_net_error'])} |"
            )
        L.append(row)
    L += ["", "## Days (requested window)", "", "| day (UTC) | status | detail |", "|---|---|---|"]
    for d in s.get("days_detail", []):
        L.append(f"| {d['day']} | {d['status']} | {d['reason'] or '-'} |")
    L += [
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
