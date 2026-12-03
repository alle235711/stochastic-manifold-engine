"""Markdown tables of the etf_peak_recovery map, read from results/ only (no panel, no recomputation).

    cd backend && ../venv/bin/python ../docs/research/etf_peak_recovery/make_tables.py > /tmp/tables.md

The report docs/research/ETF_PEAK_RECOVERY_EXPLORATION.md quotes these tables; values in %, except n.
"""

from pathlib import Path

import pandas as pd

RES = Path(__file__).resolve().parent / "results"


def pct(x, nd=2, sign=True):
    if pd.isna(x):
        return "—"
    return f"{100 * x:+.{nd}f}" if sign else f"{100 * x:.{nd}f}"


def num(x, nd=2):
    return "—" if pd.isna(x) else f"{x:.{nd}f}"


def table(df, cols):
    head = "| " + " | ".join(h for h, _ in cols) + " |"
    sep = "|" + "|".join("---" for _ in cols) + "|"
    rows = ["| " + " | ".join(f(r) for _, f in cols) + " |" for _, r in df.iterrows()]
    return "\n".join([head, sep, *rows])


STD = [
    ("n", lambda r: f"{int(r.n_trades)}"),
    ("TP %", lambda r: pct(r.pct_tp, 1, False)),
    ("SL %", lambda r: pct(r.pct_sl, 1, False)),
    ("scad. %", lambda r: pct(r.pct_expired, 1, False)),
    ("gg→TP (med.)", lambda r: num(r.median_days_tp, 0)),
    ("lordo", lambda r: pct(r.mean_gross)),
    ("IC 90 %", lambda r: f"[{pct(r.ci_lo)}; {pct(r.ci_hi)}]"),
    ("netto 10 pb", lambda r: pct(r.mean_net_10)),
    ("netto 50 pb", lambda r: pct(r.mean_net_50)),
    ("PF", lambda r: num(r.profit_factor)),
    ("hold H", lambda r: pct(r.mean_hold)),
]


def main():
    g = pd.read_csv(RES / "grid.csv", keep_default_na=False, na_values=[""])
    out = []
    for pop in ("UCITS", "US"):
        p = g[g.population == pop]
        b = p[(p["filter"] == "all") & (p.sl_pct == 0.01) & (p.tp_gap == 0.005)].sort_values(["k", "stop_mode", "h"])
        out += [f"### A. Regola base, {pop} (filtro all, SL 1 %, TP picco −0,5 %)", "",
                table(b, [("k", lambda r: f"{int(r.k)}"), ("stop", lambda r: r.stop_mode),
                          ("H", lambda r: f"{int(r.h)}"), *STD, ("ambigui %", lambda r: pct(r.pct_ambiguous, 2, False)),
                          ("lordo ottim.", lambda r: pct(r.mean_gross_opt))]), ""]
        s = p[(p["filter"] == "all") & (p.k == 3) & (p.h == 20)].sort_values(["stop_mode", "tp_gap", "sl_pct"])
        out += [f"### B. Stop e distanza dal picco, {pop} (k = 3, H = 20, filtro all)", "",
                table(s, [("stop", lambda r: r.stop_mode), ("TP gap", lambda r: pct(r.tp_gap, 1, False)),
                          ("SL", lambda r: pct(r.sl_pct, 1, False)), *STD,
                          ("guad. atteso", lambda r: pct(r.mean_expected_gain))]), ""]
        f = p[(p.k == 3) & (p.h == 20) & (p.tp_gap == 0.005) & (p.sl_pct.isin([0.01, 0.03]))].sort_values(
            ["sl_pct", "stop_mode", "filter"])
        out += [f"### C. Filtri di regime, {pop} (k = 3, H = 20, TP picco −0,5 %)", "",
                table(f, [("SL", lambda r: pct(r.sl_pct, 1, False)), ("stop", lambda r: r.stop_mode),
                          ("filtro", lambda r: r["filter"]), ("mesi", lambda r: f"{int(r.n_months)}"), *STD]), ""]
        h = p[(p["filter"] == "all") & (p.k == 3) & (p.tp_gap == 0.005) & (p.sl_pct.isin([0.01, 0.03]))].sort_values(
            ["sl_pct", "stop_mode", "h"])
        out += [f"### D. Orizzonte, {pop} (k = 3, filtro all, TP picco −0,5 %)", "",
                table(h, [("SL", lambda r: pct(r.sl_pct, 1, False)), ("stop", lambda r: r.stop_mode),
                          ("H", lambda r: f"{int(r.h)}"), *STD]), ""]
    py = pd.read_csv(RES / "per_year.csv")
    out += ["### E. Regola base per anno (k = 3, intrabar, SL 1 %, TP picco −0,5 %, H = 20)", "",
            table(py, [("pop.", lambda r: r.population), ("anno", lambda r: f"{int(r.year)}"),
                       ("n", lambda r: f"{int(r.n)}"), ("TP %", lambda r: pct(r.pct_tp, 1, False)),
                       ("SL %", lambda r: pct(r.pct_sl, 1, False)), ("lordo", lambda r: pct(r.mean_gross)),
                       ("netto 10 pb", lambda r: pct(r.mean_net_10))]), ""]
    top = g.sort_values("mean_net_50", ascending=False).head(12)
    out += ["### F. Le 12 righe con il netto a 50 pb più alto (selezione in-sample: candidati, non risultati)", "",
            table(top, [("pop.", lambda r: r.population), ("k", lambda r: f"{int(r.k)}"),
                        ("stop", lambda r: r.stop_mode), ("SL", lambda r: pct(r.sl_pct, 1, False)),
                        ("TP gap", lambda r: pct(r.tp_gap, 1, False)), ("filtro", lambda r: r["filter"]),
                        ("H", lambda r: f"{int(r.h)}"), ("mesi", lambda r: f"{int(r.n_months)}"), *STD]), ""]
    counts = {"righe": len(g), "IC inferiore > 0": int((g.ci_lo > 0).sum()),
              "netto 10 pb > 0": int((g.mean_net_10 > 0).sum()), "netto 50 pb > 0": int((g.mean_net_50 > 0).sum()),
              "senza operazioni": int((g.n_trades == 0).sum())}
    out += ["### G. Conteggi sulla griglia", "", "| " + " | ".join(counts) + " |",
            "|" + "|".join("---" for _ in counts) + "|", "| " + " | ".join(str(v) for v in counts.values()) + " |"]
    print("\n".join(out))


if __name__ == "__main__":
    main()
