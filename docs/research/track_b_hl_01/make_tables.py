"""
make_tables.py — Markdown tables of docs/research/TRACK_B_HL_01.md from results/*.json (no computation on data).

    python docs/research/track_b_hl_01/make_tables.py > /tmp/tables.md
"""

from __future__ import annotations

import json
from pathlib import Path

R = Path(__file__).resolve().parent / "results"
TIER = {0: "piccolo", 1: "medio", 2: "grande"}


def f(x, nd=2, scale=1.0):
    return "—" if x is None else f"{x * scale:.{nd}f}"


def label(sp):
    t = TIER.get((sp.get("tiers") or [None])[0], "tutti")
    if sp["hyp"] in ("H1", "H1T"):
        side = "lungo" if sp["side"] > 0 else "corto"
        return f"{sp['hyp']} k={sp['k']} h={sp['h']} {side} {t}"
    if sp["hyp"] == "H2":
        return f"H2 z0={sp['z0']} h={sp['h']} {t}"
    if sp["hyp"] == "H3":
        return f"H3 k={sp['k']} h={sp['h']} {t} {'coperta' if sp.get('hedge') else 'scoperta'}"
    if sp["hyp"] == "H4":
        return f"H4 k={sp['k']} p0={sp['p0'] * 100:.1f}% h={sp['h']} {t}"
    return json.dumps(sp)


def net_table(cells, title):
    out = [f"**{title}**", "",
           "| cella | scambi | lordo pb/g (t) | netto pb/g (t) | Sharpe netto ann. | DSR | commissioni pb/g | slippage pb/g "
           "| funding pb/g | mk0 / mk1 / mk3 / mk6 pb per scambio |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for c in cells:
        g, n, cm = c["gross"], c["net"], c["components_daily_mean"]
        pt = c.get("per_trade") or {}
        mk = " / ".join(f(pt.get(k), 0, 1e4) for k in ("mk0", "mk1", "mk3", "mk6"))
        out.append(f"| {label(c['spec'])} | {c['n_trades']} | {f(g.get('mean'), 1, 1e4)} ({f(g.get('t_hac'))}) | "
                   f"{f(n.get('mean'), 1, 1e4)} ({f(n.get('t_hac'))}) | {f(n.get('sharpe_ann'))} | "
                   f"{f(c['dsr']['dsr'], 3)} | {f(cm['fee'], 1, 1e4)} | {f(cm['slip'], 1, 1e4)} | "
                   f"{f(cm['funding'], 2, 1e4)} | {mk} |")
    return "\n".join(out)


def main():
    for name, title in (("discovery_line2", "Riga 2 — H1, H1-T, H2 (68 celle), scoperta, netto"),
                        ("h3_round1", "H3 (24 celle), scoperta, netto"), ("h4_round1", "H4 (16 celle), scoperta, netto")):
        p = R / f"{name}.json"
        if p.exists():
            d = json.loads(p.read_text())
            print(net_table(d["cells"], title))
            print()


if __name__ == "__main__":
    main()
