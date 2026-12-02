"""audit/make_tables.py — markdown tables of AUDIT.md from results/*.json (no recomputation)."""
import json
from pathlib import Path

R = Path(__file__).resolve().parent / "results"
J = lambda n: json.loads((R / n).read_text())  # noqa: E731


def t_bracket():
    w = J("window_2025-10-10.json")
    st = J("stress_runs.json")
    rx = J("ref_max.json")
    out = ["| Cella | ref min(O,C3) | ref_mark | ref_index | ref_max max(O,C3) | ii | i_4h | i_d (registrata) |", "|---|---|---|---|---|---|---|---|"]
    for c in ("C1", "C2", "C3"):
        s = w[c]["scenarios"]
        f = lambda k: f"{s[k]['L_star_k1.0']:.3f}"  # noqa: E731
        mx = f"{rx[c]['L_star_ref_max']:.3f}" if c in rx else "—"
        out.append(f"| {c} | {f('ref')} | {f('ref_mark')} | {f('ref_index')} | {mx} | {f('ii')} | {f('i_4h')} | {f('i_d')} |")
    return "\n".join(out)


def t_stress(cell="C1", cap="1.0"):
    d = J("stress_runs.json")[cell][cap]
    rows = ["| Giorno | pos. | senza CEX | L* ref | L* i_d | L* i_4h | L* ii | L* ref_mark | L* ref_index |", "|---|---|---|---|---|---|---|---|---|"]
    for date, x in d.items():
        if x.get("n_positions", 0) == 0:
            continue
        L = x["L_star"]
        rows.append(f"| {date}{'' if x['has_4h'] else '*'} | {x['n_positions']} | {x['n_without_cex']} | " + " | ".join(f"{L[s]['k1.0']:.2f}" for s in ("ref", "i_d", "i_4h", "ii", "ref_mark", "ref_index")) + " |")
    return "\n".join(rows)


def t_caps():
    g = J("growth.json")["cells"]
    rows = ["| Cella | tetto | netto pb/g | t HAC | Sharpe | giorno peggiore | Kelly chiusure | L* pess (k=1) | L* ref (k=1) | L_safe pess (k=1,5) | L_safe ref (k=1,5) | L* senza 2025-10-10 pess/ref |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for c, v in g.items():
        for cap, e in v.items():
            rows.append(f"| {c} | {cap} | {e['net_mean_pb']:.2f} | {e['net_t']:.2f} | {e['sharpe_ann']:.2f} | {e['worst_day']*100:.1f} % | {e['kelly_closes']:.2f} | {e['L_star_k1']['pess']:.3f} | {e['L_star_k1']['ref']:.3f} | {e['L_safe_k1_5']['pess']:.3f} | {e['L_safe_k1_5']['ref']:.3f} | {e['L_star_k1_without_1010']['pess']:.2f} / {e['L_star_k1_without_1010']['ref']:.2f} |")
    return "\n".join(rows)


def t_boot(cell="C1", cap="1.0"):
    e = J("growth.json")["cells"][cell][cap]
    ex = J("extras.json")["shrunk"].get(f"{cell}_cap{cap}")
    rows = ["| Regola | L | mercato | P(×2) | P(<0,5) | P(liq.) | mediana W₃₆₅ | P(×2) condiz. «nessun 2025-10-10» | P(×2) stress 28 gg/anno | P(liq.) stress |", "|---|---|---|---|---|---|---|---|---|---|"]
    for k, s in e["sims"].items():
        b, x, st = s["base"], s["conditional_no_1010"], s["long_history_stress"]
        rows.append(f"| {k.split('@')[0]} | {s['L']:.3f} | {s['market']} | {b['p_x2']:.3f} | {b['p_below_half']:.3f} | {b['p_liquidation']:.3f} | {b['median']:.2f} | {x['p_x2']:.3f} | {st['p_x2']:.3f} | {st['p_liquidation']:.3f} |")
    out = "\n".join(rows)
    if ex:
        r2 = ["", f"Edge corretto per selezione (Sharpe {ex['sr_hat_ann']:.2f} → {ex['sr_shrunk_ann']:.2f}), mercato pessimistico:", "", "| Regola | L | P(×2) | P(<0,5) | mediana | P(×2) stress | P(<0,5) stress |", "|---|---|---|---|---|---|---|"]
        for k, s in ex["sims"].items():
            r2.append(f"| {k} | {s['L']:.3f} | {s['base']['p_x2']:.3f} | {s['base']['p_below_half']:.3f} | {s['base']['median']:.2f} | {s['stress']['p_x2']:.3f} | {s['stress']['p_below_half']:.3f} |")
        out += "\n" + "\n".join(r2)
    return out


def t_dsr():
    r = J("dsr_audit.json")
    rows = ["| N | C1 (a) | C1 (b) | C1 registrata | C2 (a) | C2 (b) | C3 (a) | C3 (b) |", "|---|---|---|---|---|---|---|---|"]
    ns = sorted(int(n) for n in r["dsr_vs_N"]["C1"])
    for n in ns:
        g = lambda c, k: f"{r['dsr_vs_N'][c][str(n)][k]:.3f}"  # noqa: E731
        rows.append(f"| {n} | {g('C1','a')} | {g('C1','b')} | {g('C1','registered')} | {g('C2','a')} | {g('C2','b')} | {g('C3','a')} | {g('C3','b')} |")
    return "\n".join(rows)


def t_power():
    p = J("growth.json")["power"]
    rows = ["| Serie | SR in campione | SR corretto (N_eff PR) | SR corretto (N=32 MC) | SR corretto (N=127) | LB bootstrap 95 % | MDE 212 g | potenza 212 g (naive / PR / N=127) | giorni per potenza 0,8 (naive / PR / N=127) |", "|---|---|---|---|---|---|---|---|---|"]
    for k, v in p.items():
        e = v["effects"]
        keys = list(e)
        d = v["days_for_power_0.8"]
        pw = v["validation_212d"]["power"]
        rows.append(f"| {k} | {e['naive']:.2f} | {e[keys[1]]:.2f} | {e[keys[2]]:.2f} | {e['shrunk_N127']:.2f} | {e['bootstrap_lb95']:.2f} | {v['validation_212d']['MDE_sharpe_ann']:.2f} | {pw['naive']:.2f} / {pw[keys[1]]:.2f} / {pw['shrunk_N127']:.2f} | {d['naive']:.0f} / {d[keys[1]]:.0f} / {d['shrunk_N127']:.0f} |")
    return "\n".join(rows)


if __name__ == "__main__":
    for n, f in (("BRACKET 10-10", t_bracket), ("STRESS C1", t_stress), ("CAPS", t_caps), ("BOOT C1 cap1", t_boot), ("DSR", t_dsr), ("POWER", t_power)):
        print("\n####", n, "\n" + f())
    print("\n#### BOOT C1 cap0.5\n" + t_boot("C1", "0.5"))
