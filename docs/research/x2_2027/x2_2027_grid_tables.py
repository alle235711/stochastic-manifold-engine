"""
x2_2027_grid_tables.py — builds the tables of docs/research/X2_2027_GRID.md from the result files of x2_2027_grid.py
(results/grid_selection.json, results/grid_scn_*.json). No simulation, no data: reshaping and closed forms only.
Outputs results/grid_tables.json and results/grid_tables.md (the report pastes the latter verbatim).
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import numpy as np
from scipy.stats import norm, spearmanr

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
OUT = Path(os.environ.get("X2GRID_OUT", RES))

M_KEY = {1.25: "ge125", 1.5: "ge150", 2.0: "ge200"}
CASES = ["base", "fee", "stress"]
CASE_LABEL = {"base": "base (0,05 % + 2 %/anno)", "fee": "2 € per ordine (base + 2 €, banda 25 %)",
              "stress": "stress (0,15 % + 3,5 %/anno)"}
S_FIXED = ["+0.00", "+0.24", "+0.34", "+0.44", "+0.54"]
SENS_SCN = {"cap": ["cap5", "cap10", "fee", "cap50"], "fin": ["fin0.5", "fee", "fin3.5", "fin5"]}


def load(name):
    return json.loads((OUT / name).read_text())


def label(ck: str) -> str:
    m, F = int(ck[1:4]) / 100, int(ck[5:]) / 100
    return f"×{m:g}, F={F:g}".replace(".", ",")


def pc(v, d=1):
    return "—" if v is None else f"{100 * v:.{d}f}".replace(".", ",")


def num(v, d=2):
    return "—" if v is None else f"{v:.{d}f}".replace(".", ",")


def ci(rec, d=1):
    v, se = rec["value"], rec.get("se")
    if se is None:
        return pc(v, d)
    return f"{pc(v, d)} ± {pc(1.96 * se, d)}"


def theory_bar(q, mu, sd):
    return float(norm.cdf((norm.ppf(q) + mu) / math.sqrt(1.0 + sd * sd)))


def theory_at(q, s):
    return float(norm.cdf(norm.ppf(q) + s))


def key_single(ck, kind):
    return f"S|{ck}:{kind}"


def mix_label(row):
    p = row.split("|")
    xk, yk, a = p[1], p[2], float(p[3])
    xc, yc = xk.split(":")[0], yk.split(":")[0]
    return f"{label(xc)} ({a:g}) + {label(yc)} ({1 - a:g})".replace(".", ",")


def build():
    sel = load("grid_selection.json")
    scn = {n: load(f"grid_scn_{n}.json") for n in ["base", "fee", "stress", "cap5", "cap10", "cap50", "fin0.5",
                                                   "fin3.5", "fin5", "cost15", "protected"]
           if (OUT / f"grid_scn_{n}.json").exists()}
    plan = scn["fee"]["planning"]
    mu, sd = plan["gross_mean"], plan["gross_sd"]
    cells = sel["cells"]
    chosen = {ck: v["selected"] for ck, v in cells.items()}
    md = []
    out = {"planning": plan, "selected": chosen}

    # ----- selection
    md.append("### Selezione della regola per cella (costi base, tetto 20; P(bersaglio) integrata)\n")
    md.append("| cella | x (P2) | P2 | P3 Browne | P4 q=0,15 | P4 q=0,25 | selezionata |")
    md.append("|---|---|---|---|---|---|---|")
    for ck, v in cells.items():
        c = v["candidates"]
        cell = ["—" if k not in c else f"{pc(c[k]['p_target_bar'])}" for k in ("P2", "P3", "P4a", "P4b")]
        md.append(f"| {label(ck)} | {num(v['cell']['x'], 2)} | " + " | ".join(cell) + f" | **{v['selected']}** |")
    md.append("")

    # ----- Table 1
    out["table1"] = {}
    for case in CASES:
        d = scn[case]["rows"]
        md.append(f"### Tabella 1 — {CASE_LABEL[case]}; regola selezionata; media sulla distribuzione di "
                  f"pianificazione ({num(mu, 3)} ± {num(sd, 3)}); ± = intervallo Monte Carlo al 95 %\n")
        md.append("| cella | regola | P(bersaglio) | P(<½) | P(cuscino esaurito) | P(pavimento sfondato, CFD) | "
                  "mediana | media | DD max medio | leva k max | leva media (cuscino / totale) | "
                  "**teorico senza attriti** | punti persi |")
        md.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        rows = []
        for ck, cell in ((k, v["cell"]) for k, v in cells.items()):
            r = d[key_single(ck, chosen[ck])]["planning"]
            own = r[M_KEY[cell["m"]]]
            th = theory_bar(cell["q"], mu, sd)
            sc = r["scal"]
            rows.append({"cell": ck, "rule": chosen[ck], "p_target": own, "p_below_half": r["bh"],
                         "p_dead": r["dead"], "p_below_floor": r["below_floor"], "median": r["median_W"]["value"],
                         "mean": r["mean_W"]["value"], "dd": r["dd"], "max_k": sc["max_k"],
                         "lev_cushion": sc["mean_leverage_active"], "lev_total": sc["mean_leverage_total"],
                         "theory": th, "points_lost": th - own["value"]})
            md.append(f"| {label(ck)} | {chosen[ck]} | {ci(own)} | {ci(r['bh'])} | {ci(r['dead'])} | "
                      f"{ci(r['below_floor']) if cell['F'] > 0 else '0 (W≥0)'} | {num(r['median_W']['value'])} | "
                      f"{num(r['mean_W']['value'])} | {pc(r['dd']['value'], 0)} | {num(sc['max_k'], 1)} | "
                      f"{num(sc['mean_leverage_active'], 1)} / {num(sc['mean_leverage_total'], 1)} | "
                      f"{pc(th)} | {num(100 * (th - own['value']), 1)} |")
        out["table1"][case] = rows
        md.append("")
    md.append("Unità: probabilità in %; mediana e media in multipli del capitale iniziale; 'leva k max' = massimo "
              "della leva (nozionale / cuscino) raggiunto in almeno un percorso (il tetto); 'punti persi' = teorico − "
              "P(bersaglio), in punti percentuali.\n")

    # ----- Table 2 fixed s
    out["table2"] = {}
    md.append("### Tabella 2 — sensibilità allo Sharpe lordo vero s (P(bersaglio) / P(<½), in %; ± = 95 % binomiale)\n")
    for case in CASES:
        d = scn[case]["rows"]
        md.append(f"**{CASE_LABEL[case]}**\n")
        hdr = " | ".join(f"s={s.replace('+', '').replace('.', ',')}" for s in S_FIXED)
        md.append(f"| cella | grandezza | {hdr} |")
        md.append("|---|---|" + "---|" * len(S_FIXED))
        out["table2"][case] = {}
        for ck, v in cells.items():
            cell = v["cell"]
            f = d[key_single(ck, chosen[ck])]["fixed_s"]
            mk = M_KEY[cell["m"]].replace("ge", "p_ge")
            se_k = M_KEY[cell["m"]].replace("ge", "se_ge")
            md.append(f"| {label(ck)} | P(bersaglio) | " + " | ".join(
                f"{pc(f[s][mk])} ± {pc(1.96 * f[s][se_k])}" for s in S_FIXED) + " |")
            md.append("| | P(<½) | " + " | ".join(f"{pc(f[s]['p_bh'])}" for s in S_FIXED) + " |")
            md.append("| | teorico senza attriti | " + " | ".join(
                f"{pc(theory_at(cell['q'], float(s)))}" for s in S_FIXED) + " |")
            out["table2"][case][ck] = {s: {"p_target": f[s][mk], "p_below_half": f[s]["p_bh"],
                                           "theory": theory_at(cell["q"], float(s))} for s in S_FIXED}
        md.append("")
    md.append("Sharpe netto dello spread di finanziamento del 2 %: circa s − 0,12 (0,02/0,171 sul campione 1926–2026; "
              "s=0,34 lordo ≈ 0,22 netto; s=0,44 ≈ 0,32, il campione dà 0,34 netto).\n")

    # ----- Table 3 mixes
    out["table3"] = {}
    md.append("### Tabella 3 — portafoglio misto X + Y sugli stessi percorsi (totale del capitale; in %)\n")
    mix_keys = [k for k in scn["fee"]["rows"] if k.startswith("M|")]
    for case in CASES:
        d = scn[case]["rows"]
        md.append(f"**{CASE_LABEL[case]}**\n")
        md.append("| X (quota) + Y | P(≥×1,25) | P(≥×1,5) | P(≥×2) | P(<½) | mediana | DD max medio | "
                  "corr(W_X, W_Y) | corr(bersagli) |")
        md.append("|---|---|---|---|---|---|---|---|---|")
        out["table3"][case] = []
        # Y alone rows (share 0)
        for yc in sorted({k.split("|")[2].split(":")[0] for k in mix_keys}):
            r = d[key_single(yc, chosen[yc])]["planning"]
            md.append(f"| solo Y {label(yc)} (0) | {ci(r['ge125'])} | {ci(r['ge150'])} | {ci(r['ge200'])} | "
                      f"{ci(r['bh'])} | {num(r['median_W']['value'])} | {pc(r['dd']['value'], 0)} | — | — |")
        for k in mix_keys:
            r = d[k]["planning"]
            md.append(f"| {mix_label(k)} | {ci(r['ge125'])} | {ci(r['ge150'])} | {ci(r['ge200'])} | {ci(r['bh'])} | "
                      f"{num(r['median_W']['value'])} | {pc(r['dd']['value'], 0)} | "
                      f"{num(r['corr_WT']['value'], 2)} | {num(r['corr_target']['value'], 2)} |")
            out["table3"][case].append({"row": k, **{m: r[m]["value"] for m in ("ge125", "ge150", "ge200", "bh", "dd")},
                                        "median": r["median_W"]["value"], "corr_WT": r["corr_WT"]["value"],
                                        "corr_target": r["corr_target"]["value"]})
        md.append("")
    md.append("La quota tra parentesi è la frazione del capitale di ciascun sotto-conto; la commissione di 2 € è "
              "pagata da ciascun sotto-conto sul proprio capitale (quota piccola ⇒ commissione grande: banda 50 % se "
              "supera lo 0,3 % del sotto-conto). 'corr' è la correlazione della mistura sulla distribuzione di "
              "pianificazione.\n")

    # ----- Table 4 final
    def _is_final(k):
        if k.startswith("M|"):
            return True
        ck, kind = k.split("|")[1].split(":")
        return kind == chosen[ck]

    keys_all = [k for k in scn["fee"]["rows"] if _is_final(k)]
    final = {}
    for case in CASES:
        rows = []
        for k in keys_all:
            r = scn[case]["rows"][k]["planning"]
            rows.append({"row": k, "label": (label(k.split("|")[1].split(":")[0]) + " da solo") if k.startswith("S|")
                         else mix_label(k),
                         "p_below_half": r["bh"]["value"], "se_bh": r["bh"]["se"],
                         "p_ge125": r["ge125"]["value"], "p_ge150": r["ge150"]["value"], "se_ge150": r["ge150"]["se"],
                         "p_ge200": r["ge200"]["value"], "se_ge200": r["ge200"]["se"],
                         "median": r["median_W"]["value"], "dd": r["dd"]["value"]})
        rows.sort(key=lambda z: z["p_below_half"])
        final[case] = rows
    out["final"] = final
    prot = scn.get("protected")
    pbh_prot = {k: prot["rows"][k]["planning"]["bh"]["value"] for k in keys_all} if prot else {}

    def pareto(rows, key):
        res = []
        for a in rows:
            dom = any((b["p_below_half"] <= a["p_below_half"] and b[key] >= a[key]) and
                      (b["p_below_half"] < a["p_below_half"] or b[key] > a[key]) for b in rows)
            if not dom:
                res.append(a["row"])
        return res

    par15 = pareto(final["fee"], "p_ge150")
    par20 = pareto(final["fee"], "p_ge200")
    out["pareto"] = {"ge150": par15, "ge200": par20}
    base_map = {r["row"]: r for r in final["base"]}
    str_map = {r["row"]: r for r in final["stress"]}
    md.append("### Tabella 4 — tabella finale, caso '2 € per ordine', ordinata per P(<½) crescente "
              "(P(<½) con CFD/regola; con turbo il pavimento è garantito dal premio)\n")
    md.append("| # | combinazione | P(<½) | P(<½) con turbo | P(≥×1,5) | P(≥×2) | mediana | DD max | "
              "P(<½) base / stress | P(≥×1,5) base / stress | Pareto |")
    md.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for i, r in enumerate(final["fee"], 1):
        mark = ("1,5" if r["row"] in par15 else "") + (" + " if r["row"] in par15 and r["row"] in par20 else "") + \
               ("2" if r["row"] in par20 else "")
        k = r["row"]
        md.append(f"| {i} | {r['label']} | {pc(r['p_below_half'])} ± {pc(1.96 * r['se_bh'])} | "
                  f"{pc(pbh_prot.get(k))} | {pc(r['p_ge150'])} ± {pc(1.96 * r['se_ge150'])} | "
                  f"{pc(r['p_ge200'])} ± {pc(1.96 * r['se_ge200'])} | {num(r['median'])} | {pc(r['dd'], 0)} | "
                  f"{pc(base_map[k]['p_below_half'])} / {pc(str_map[k]['p_below_half'])} | "
                  f"{pc(base_map[k]['p_ge150'])} / {pc(str_map[k]['p_ge150'])} | {mark or '—'} |")
    md.append("")
    out["final_protected_bh"] = pbh_prot

    # ----- sensitivity (the question: which assumption changes the choice most)
    sens = {}
    base_rows = {r["row"]: r for r in final["fee"]}
    ref_par15, ref_par20 = set(par15), set(par20)

    def scen_rows(name):
        res = []
        for k in keys_all:
            r = scn[name]["rows"][k]["planning"]
            res.append({"row": k, "p_below_half": r["bh"]["value"], "p_ge150": r["ge150"]["value"],
                        "p_ge200": r["ge200"]["value"]})
        return res

    def summarize(rows):
        o15 = pareto(rows, "p_ge150")
        o20 = pareto(rows, "p_ge200")
        bhv = [base_rows[r["row"]]["p_below_half"] for r in rows]
        return {"pareto15": o15, "pareto20": o20,
                "rho_bh": float(spearmanr(bhv, [r["p_below_half"] for r in rows])[0]),
                "rho_ge150": float(spearmanr([base_rows[r["row"]]["p_ge150"] for r in rows],
                                             [r["p_ge150"] for r in rows])[0]),
                "pareto15_overlap": len(set(o15) & ref_par15) / max(len(ref_par15), 1),
                "pareto20_overlap": len(set(o20) & ref_par20) / max(len(ref_par20), 1),
                "d_bh_pareto": float(np.mean([r["p_below_half"] - base_rows[r["row"]]["p_below_half"]
                                              for r in rows if r["row"] in ref_par15 | ref_par20])),
                "d_ge150_pareto": float(np.mean([r["p_ge150"] - base_rows[r["row"]]["p_ge150"]
                                                 for r in rows if r["row"] in ref_par15 | ref_par20])),
                "d_ge200_pareto": float(np.mean([r["p_ge200"] - base_rows[r["row"]]["p_ge200"]
                                                 for r in rows if r["row"] in ref_par15 | ref_par20]))}

    for name in ["cap5", "cap10", "cap50", "fin0.5", "fin3.5", "fin5", "cost15", "protected"]:
        if name in scn:
            sens[name] = summarize(scen_rows(name))
    # Sharpe: fixed-s rows of the 'fee' scenario
    for s in ["+0.00", "+0.24", "+0.34", "+0.44", "+0.54"]:
        rows = []
        for k in keys_all:
            f = scn["fee"]["rows"][k]["fixed_s"][s]
            rows.append({"row": k, "p_below_half": f["p_bh"], "p_ge150": f["p_ge150"], "p_ge200": f["p_ge200"]})
        sens[f"s{s}"] = summarize(rows)
    out["sensitivity"] = sens
    md.append("### Tabella 5 — quale ipotesi sposta di più la scelta (caso '2 € per ordine' come riferimento)\n")
    md.append("Media, sulle righe Pareto di riferimento, della variazione (in punti percentuali) di P(<½), "
              "P(≥×1,5), P(≥×2); correlazione di rango (Spearman) dell'ordine per P(<½) e per P(≥×1,5) su tutte le "
              "22 combinazioni; quota delle righe Pareto di riferimento (×1,5 / ×2) ancora Pareto.\n")
    md.append("| ipotesi | Δ P(<½) | Δ P(≥×1,5) | Δ P(≥×2) | ρ rango P(<½) | ρ rango P(≥×1,5) | Pareto ×1,5 ancora | "
              "Pareto ×2 ancora |")
    md.append("|---|---|---|---|---|---|---|---|")
    names = {"cap5": "leva massima 5", "cap10": "leva massima 10", "cap50": "leva massima 50",
             "fin0.5": "spread di finanziamento 0,5 %", "fin3.5": "spread 3,5 %", "fin5": "spread 5 %",
             "cost15": "costo 0,15 % per unità scambiata", "protected": "turbo (pavimento garantito dal premio)"}
    for n in ["cap5", "cap10", "cap50", "fin0.5", "fin3.5", "fin5", "cost15", "protected",
              "s+0.00", "s+0.24", "s+0.34", "s+0.44", "s+0.54"]:
        if n not in sens:
            continue
        v = sens[n]
        nm = names.get(n, f"Sharpe lordo s={n[1:].replace('+', '').replace('.', ',')}")
        md.append(f"| {nm} | {num(100 * v['d_bh_pareto'], 1)} | {num(100 * v['d_ge150_pareto'], 1)} | "
                  f"{num(100 * v['d_ge200_pareto'], 1)} | {num(v['rho_bh'])} | {num(v['rho_ge150'])} | "
                  f"{pc(v['pareto15_overlap'], 0)} | {pc(v['pareto20_overlap'], 0)} |")
    md.append("")

    # ----- cap / spread detail on the singles (selected rule)
    md.append("### Tabella 6 — tetto di leva e spread di finanziamento sulle sei celle (P(bersaglio) / P(<½), in %; "
              "caso '2 € per ordine')\n")
    md.append("| cella | " + " | ".join(["leva max 5", "10", "20", "50", "spread 0,5 %", "2 %", "3,5 %", "5 %"]) + " |")
    md.append("|---|" + "---|" * 8)
    out["table6"] = {}
    for ck, v in cells.items():
        cell = v["cell"]
        vals = []
        for n in ["cap5", "cap10", "fee", "cap50", "fin0.5", "fee", "fin3.5", "fin5"]:
            if n not in scn:
                vals.append("—")
                continue
            r = scn[n]["rows"][key_single(ck, chosen[ck])]["planning"]
            vals.append(f"{pc(r[M_KEY[cell['m']]]['value'], 0)} / {pc(r['bh']['value'], 0)}")
        md.append(f"| {label(ck)} | " + " | ".join(vals) + " |")
        out["table6"][ck] = vals
    md.append("")

    # ----- alternatives
    md.append("### Tabella 7 — la regola non selezionata (P2 contro P3 Browne) nei tre casi di costo: "
              "P(bersaglio) %, P(<½) %\n")
    md.append("| cella | regola | base | 2 € per ordine | stress |")
    md.append("|---|---|---|---|---|")
    out["table7"] = {}
    for ck, v in cells.items():
        cell = v["cell"]
        for kind in ("P2", "P3"):
            kk = key_single(ck, kind)
            vals = []
            for case in CASES:
                r = scn[case]["rows"].get(kk)
                vals.append("—" if r is None else
                            f"{pc(r['planning'][M_KEY[cell['m']]]['value'])} / {pc(r['planning']['bh']['value'])}")
            md.append(f"| {label(ck)} | {kind}{' (sel.)' if kind == chosen[ck] else ''} | " + " | ".join(vals) + " |")
            out["table7"][kk] = vals
    md.append("")

    # ----- consistency checks
    chk = {}
    b0, b50 = scn["base"]["rows"], scn["base"]["rows"]
    pairs = [("m200F0", "m150F50"), ("m150F0", "m125F50")]
    chk["rescaling"] = {}
    for a, b in pairs:
        pa = b0[key_single(a, chosen[a])]["planning"][M_KEY[cells[a]["cell"]["m"]]]["value"]
        pb = b50[key_single(b, chosen[b])]["planning"][M_KEY[cells[b]["cell"]["m"]]]["value"]
        chk["rescaling"][f"{a}~{b}"] = {"p_F0": pa, "p_F50": pb}
    try:
        corr = json.loads((RES / "summary_corrected.json").read_text())["per_underlying"]["U1"]["selected"]
        chk["x2_2027_replicated_cell"] = {
            "x2_2027_p_target_bar": corr["p_target_bar"], "grid_p_target_bar":
            b0[key_single("m200F0", chosen["m200F0"])]["planning"]["ge200"]["value"],
            "x2_2027_median_integrated": corr["median_W_bar"],
            "grid_median_mixture": b0[key_single("m200F0", chosen["m200F0"])]["planning"]["median_W"]["value"]}
    except Exception as e:  # pragma: no cover
        chk["x2_2027_replicated_cell"] = str(e)
    out["checks"] = chk
    (OUT / "grid_tables.json").write_text(json.dumps(out, indent=1, default=float))
    (OUT / "grid_tables.md").write_text("\n".join(md))
    return out


def cmd_tables() -> None:
    out = build()
    print(json.dumps(out["checks"], indent=1))
    print("pareto", out["pareto"])


if __name__ == "__main__":
    cmd_tables()
