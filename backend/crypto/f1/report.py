# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
crypto/f1/report.py — F1 report: legs per cell, robustness, spread-cost nets, delta-neutral comparison (computation + markdown).

Everything is EXPLORATORY and DESCRIPTIVE on the development window. No threshold of success exists; slices are extra looks
at the same events, not independent tests. See crypto.f1.robustness / deltaneutral for the definitions.
"""

from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional, Sequence

import pandas as pd

from . import deltaneutral as dnm
from . import robustness as rb
from .build import HORIZONS_H


def _pct(x: Optional[float]) -> str:
    return "–" if x is None or x != x else f"{100 * x:+.2f}%"


def _ci(d: Optional[Mapping[str, Any]]) -> str:
    if not d or d.get("mean") is None:
        return "–"
    return f"{_pct(d['mean'])} [{_pct(d.get('lo'))}, {_pct(d.get('hi'))}]"


def compute_report(
    ev: pd.DataFrame,
    *,
    fee_perp: Optional[float],
    fee_spot: Optional[float],
    pcts: Sequence[float] = (1.0, 5.0),
    horizons: Sequence[int] = HORIZONS_H,
    B: int = 2000,
    exclude_carry_gap: bool = True,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "fee_perp_taker": fee_perp,
        "fee_spot_taker": fee_spot,
        "exclude_carry_gap": exclude_carry_gap,
        "cells": {},
        "robustness": {},
        "dn": {},
    }
    for pct in pcts:
        for tail in ("lo", "hi"):
            for h in horizons:
                key = f"p{pct:g}_{tail}_{h}h"
                cf = rb.cell_frame(ev, pct, tail, h, fee_perp, exclude_carry_gap=exclude_carry_gap)
                df = cf["frame"]
                cell = {k: v for k, v in cf.items() if k != "frame"}
                cell["legs"] = rb.summarize(df, B=B)
                cell["spread"] = rb.spread_cost_table(df, B=B) if fee_perp is not None else None
                out["cells"][key] = cell
                if tail == "lo":
                    out["robustness"][key] = rb.robustness(df, B=B)
        for h in horizons:
            key = f"p{pct:g}_lo_{h}h"
            dn = dnm.dn_frame(ev, pct, h, exclude_carry_gap=exclude_carry_gap)
            out["dn"][key] = {
                "candidates": dnm.n_candidates(ev, pct, h),
                **dnm.summarize_dn(dn, h, fee_perp=fee_perp, fee_spot=fee_spot, B=B),
            }
            # the perp-only gross on the SAME events (the neutral comparison is only fair on the same events)
    return out


def _group_table(rows, title: str) -> list:
    L = [
        f"\n**{title}**\n",
        "| group | n | days | price leg | carry | gross | net [95% CI, cluster by day] |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        L.append(
            f"| {r['group']} | {r['n']} | {r['n_days']} | {_pct(r['price']['mean'])} | {_pct(r['carry']['mean'])} | "
            f"{_pct(r['gross']['mean'])} | {_ci(r['net'])} |"
        )
    return L


def render_md(rep: Mapping[str, Any], meta: Mapping[str, Any], surv: Optional[Mapping[str, Any]] = None) -> str:
    fee = rep["fee_perp_taker"]
    L = [
        "# F1 — funding-extreme: legs, robustness, spread cost, delta-neutral  (EXPLORATORY, development window only)\n",
        f"- development window: data before {meta.get('holdout_start')} (the holdout is never read); symbols ok: "
        f"{meta.get('n_symbols_ok')} / {meta.get('n_symbols')}",
        f"- threshold {meta.get('threshold')}, min history {meta.get('min_history')} settlements, entry delay {meta.get('entry_delay_bars')} h bar, events declustered 24 h per (symbol, pct, tail)",
        f"- perp taker fee: {('unknown' if fee is None else _pct(fee))}; round trip = 2 x fee; spot taker fee: "
        f"{('unknown' if rep['fee_spot_taker'] is None else _pct(rep['fee_spot_taker']))}",
        "- fade = long perp after a LOW-funding extreme, short after a HIGH one; price leg and carry shown separately; "
        "carry = real settlements in (entry, exit], fraction of the entry notional; events with a funding-series hole are "
        f"{'excluded' if rep['exclude_carry_gap'] else 'kept'} and counted",
        "- spread = Corwin–Schultz / Abdi–Ranaldo PROXIES from the 24 closed 1 h bars before the entry (OHLC estimates, not "
        "observed spreads); `net-1S` charges one full proxy per round trip, `net-2S` twice (stress)",
        "- every slice below is one more look at the same events: DESCRIPTIVE, not a test. No success threshold exists.\n",
    ]
    if surv:
        L += ["## Survivorship", ""]
        L.append(
            f"- symbols in the sample: {surv.get('n_ok')} ok of {surv.get('n_symbols')}; series that END before the window end "
            f"(delisted or otherwise): **{surv.get('n_ended_before_window_end')}**, active to the window end: {surv.get('n_active_to_window_end')}"
        )
        if surv.get("ended_symbols_sample"):
            L.append(f"- ended (first 15): {', '.join(surv['ended_symbols_sample'])}")
        L.append(f"- symbols with data per year: `{json.dumps(surv.get('symbols_with_data_by_year'))}`")
        L.append(
            f"- funding intervals: symbols whose interval changed over time {surv.get('n_symbols_mixed_intervals')}; "
            f"symbols that ever had interval `{json.dumps(surv.get('symbols_by_interval_ever_seen'))}`"
        )
        L.append(f"- spot pairing: `{json.dumps(surv.get('spot_state_counts'))}`")
        L.append(
            f"- data errors, by reason: symbols lost `{json.dumps(surv.get('symbol_error_counts') or {})}`; "
            f"spot leg lost (symbol kept, perp only) `{json.dumps(surv.get('spot_error_counts') or {})}` "
            "(symbols and messages: `f1_symbols.csv`, `meta.json`)"
        )
        L.append(
            "- delisted perps are in the sample only if the bulk archive still lists them (the ended count above is the evidence: "
            "0 would mean they are NOT there). Events whose window runs past the end of a series are counted as `series_end` and "
            "left out of the means (never filled); the portfolio closes such positions at the last Close.\n"
        )
    L += [
        "## Cells (fade trade)",
        "",
        "| cell | events | complete | carry-gap | price leg [CI] | carry | gross | net [CI] | net-1S [CI] (n) | net-2S [CI] | spread proxy mean / median |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for k, c in rep["cells"].items():
        lg, sp = c["legs"], c.get("spread") or {}
        L.append(
            f"| {k} | {c['n_events']} | {c['n_complete']} | {c['n_carry_gap']} | {_ci(lg['price']) if lg['n'] else '–'} | "
            f"{_pct(lg['carry']['mean']) if lg['n'] else '–'} | {_pct(lg['gross']['mean']) if lg['n'] else '–'} | "
            f"{_ci(lg['net']) if lg['n'] else '–'} | {_ci(sp.get('net_s1'))} ({sp.get('n_with_spread', '–')}) | {_ci(sp.get('net_s2'))} | "
            f"{_pct(sp.get('spread_mean'))} / {_pct(sp.get('spread_median'))} |"
        )
    L += [
        "",
        "Incomplete events (price window not available) per cell: "
        + "; ".join(
            f"{k}: {json.dumps(c['n_incomplete_by_reason'])}"
            for k, c in rep["cells"].items()
            if c["n_incomplete_by_reason"]
        )
        + "\n",
    ]
    L += ["## Robustness of the LOW-funding cells", ""]
    for k, r in rep["robustness"].items():
        a = r["all"]
        L.append(f"### {k}\n")
        if not a["n"]:
            L.append("no usable events\n")
            continue
        conc = r["concentration"]
        L.append(
            f"- all: n = {a['n']}, price {_pct(a['price']['mean'])}, carry {_pct(a['carry']['mean'])}, net {_ci(a['net'])}"
        )
        for f in rb.TOP_FRACTIONS:
            t = conc[f"top{f * 100:g}pct"]
            share = (
                "n/a (total not positive)"
                if t["share_of_sum"] is None
                else f"{100 * t['share_of_sum']:.0f}% of the total net"
            )
            L.append(
                f"- top {f * 100:g}% of events by net (k = {t['k']}): {share}; mean of the top {_pct(t['mean_top'])}, "
                f"mean WITHOUT them {_pct(t['mean_without'])}"
            )
        d = r["drop_top_days"]
        L.append(
            f"- without the {rb.TOP_DAYS_DROPPED} days with most events ({', '.join(d['dropped_days'])}; {d['events_dropped']} events): "
            f"n = {d['n']}, net {_ci(d['net'])}"
        )
        L += _group_table(r["by_year"], "by year")
        L += _group_table(
            r["by_volume_decile"],
            "by decile of trailing-24h quote volume at the entry (D1 lowest; deciles of this cell's events)",
        )
        L += _group_table(r["by_interval"], "by funding interval of the event settlement")
        L += _group_table(
            r["by_btc_regime"],
            f"by BTC 7-day return at the entry (down <= -{100 * rb.BTC_REGIME_EDGE:g}%, up >= +{100 * rb.BTC_REGIME_EDGE:g}%)",
        )
        L.append("")
    L += ["## Delta-neutral variant (long perp + short spot, LOW funding)", ""]
    L.append(
        "Same events, both legs complete. Price leg = basis change (perp return − spot return). Borrow cost of the short is a "
        "PARAMETER (annual rate): the table is a function of it. "
        f"Spot taker fee: {('unknown — fees.json has null: only the GROSS is shown and no net figure exists' if rep['fee_spot_taker'] is None else _pct(rep['fee_spot_taker']))}.\n"
    )
    L += [
        "| cell | events / with spot | n used | perp-only gross | DN gross | basis | std perp-only → DN | break-even borrow (gross) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for k, d in rep["dn"].items():
        c = d["candidates"]
        if not d.get("n"):
            L.append(f"| {k} | {c['events']} / {c['with_spot_window']} | 0 | – | – | – | – | – |")
            continue
        m = d["means"]
        sd = d["std_events"]
        be = d.get("breakeven_borrow_rate_ann_gross")
        ratio = d.get("std_ratio_dn_over_perp")
        spread_txt = (
            "–"
            if sd["gross_perp"] is None or sd["gross_dn"] is None or ratio is None
            else f"{100 * sd['gross_perp']:.2f}% → {100 * sd['gross_dn']:.2f}% (x{ratio:.2f})"
        )
        L.append(
            f"| {k} | {c['events']} / {c['with_spot_window']} | {d['n']} | {_ci(m['gross_perp'])} | {_ci(m['gross_dn'])} | "
            f"{_ci(m['basis'])} | {spread_txt} | {'–' if be is None else f'{100 * be:.0f}% p.a.'} |"
        )
    L += ["", "**DN gross after the borrow cost, by annual rate** (mean [95% CI]; no fees, no spread):", ""]
    L += [
        "| cell | " + " | ".join(f"{100 * r:g}%" for r in dnm.BORROW_GRID) + " |",
        "|---|" + "---|" * len(dnm.BORROW_GRID),
    ]
    for k, d in rep["dn"].items():
        if d.get("n"):
            L.append(
                f"| {k} | " + " | ".join(_ci(d["means"][f"gross_dn_b{r * 100:g}"]) for r in dnm.BORROW_GRID) + " |"
            )
    if rep["fee_spot_taker"] is not None and rep["fee_perp_taker"] is not None:
        L += ["", "**DN net of both legs' fees and 1 x the pair spread proxy, by borrow rate:**", ""]
        L += [
            "| cell | " + " | ".join(f"{100 * r:g}%" for r in dnm.BORROW_GRID) + " |",
            "|---|" + "---|" * len(dnm.BORROW_GRID),
        ]
        for k, d in rep["dn"].items():
            if d.get("n"):
                L.append(
                    f"| {k} | " + " | ".join(_ci(d["means"][f"net_dn_s1_b{r * 100:g}"]) for r in dnm.BORROW_GRID) + " |"
                )
    else:
        L += [
            "",
            "Break-even spot taker fee at zero borrow (perp fee known, spread NOT charged; an upper bound, not a net figure):",
            "",
        ]
        for k, d in rep["dn"].items():
            if d.get("breakeven_spot_taker_fee_at_zero_borrow") is not None:
                L.append(f"- {k}: {_pct(d['breakeven_spot_taker_fee_at_zero_borrow'])}")
    L += [
        "",
        "## Limits",
        "",
        "- spread/slippage are OHLC proxies (24 pairs of 1 h bars): noisy, measure the bounce of traded prices, not the depth a taker order of your size sweeps; real bookTicker history was NOT used.",
        "- carry is a fraction of the ENTRY notional (the funding payment really scales with the notional at each settlement; the portfolio stage uses the hourly Open as mark).",
        "- the funding threshold is expanding (past only) but the symbol list, the declustering window and the cells are choices made looking at earlier output of the same data.",
        "- events whose price window runs into the delisting / the holdout are excluded from the means; delisting losses are therefore only partly visible here.",
        "- funding interval changes over time within a symbol; the threshold is on the raw rate per settlement, so a 1 h-interval symbol and an 8 h one are not on the same per-hour scale (see the by-interval slice).",
    ]
    return "\n".join(L) + "\n"
