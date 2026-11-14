# flake8: noqa: E501
"""Markdown tables of docs/crypto/THINBOOK.md from the JSON outputs of `python -m crypto.thinbook map|replay|portfolio`.

    python docs/crypto/thinbook/make_tables.py map      docs/crypto/thinbook/results/map.json
    python docs/crypto/thinbook/make_tables.py replay   docs/crypto/thinbook/results/replay.json
    python docs/crypto/thinbook/make_tables.py portfolio docs/crypto/thinbook/results/portfolio.json

Reads the result files only (no market data). Percentages are of notional (map, replay) or of capital (portfolio).
"""
import json
import sys


def pct(x, d=3):
    return "n/d" if x is None else f"{100 * x:+.{d}f}"


def upct(x, d=3):
    return "n/d" if x is None else f"{100 * x:.{d}f}"


def t_map(m):
    g = m["g1"]
    print("| insieme | monete | operazioni | giorni in posizione | differenziale per operazione | netto per giorno in posizione (costo 0,15 %) [IC 90 %] | lordo per giorno | operazioni con differenziale < 0 | durata media (giorni) | gamba di prezzo ai mark per operazione [IC 90 %] | differenziale + prezzo |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    rows = [("universo", g, m["universe_members"])] + [(k, v, v["symbols"]) for k, v in m["bands"].items()]
    for name, x, n in rows:
        net, gr, dt, px, both = (x[k] for k in ("net_per_day_held", "gross_per_day_held", "differential_per_trade", "price_leg_per_trade_at_marks", "differential_plus_price_leg_per_trade"))
        print(f"| {name} | {n} | {x['trades']} | {x['days_held']:.0f} | {pct(dt['point'])} ± {upct(dt['se'])} | **{pct(net['point'])}** [{pct(net['lo90'])}, {pct(net['hi90'])}] | {pct(gr['point'])} | {upct(x['share_negative_differential'], 0)} % | {x['mean_days_per_trade']:.2f} | {pct(px['point'])} [{pct(px['lo90'])}, {pct(px['hi90'])}] | {pct(both['point'])} ± {upct(both['se'])} |")
    print()
    print(f"G1: netto per giorno {pct(g['net_per_day_held']['point'])} % (soglia +0,100), monete con >= 20 giorni di segnale: {g['symbols_with_min_signal_days']} (soglia 10) -> {'PASSA' if g['passed'] else 'FALLISCE'}")
    h = m.get("hedge_model_check", {})
    if h.get("symbols"):
        print(f"modello del prezzo di copertura ({h['symbols']} monete, mediana fra monete): distorsione {pct(h['bias_median'])} %, errore assoluto medio {upct(h['mean_abs'])} %, q90 {upct(h['q90_abs'])} %, q99 {upct(h['q99_abs'])} %; senza il premio: {upct(h['mean_abs_without_premium'])} %")


TERMS = [("margin_in", "margine quotato, ingresso"), ("margin_out", "margine quotato, uscita"), ("adverse_in", "selezione avversa, ingresso"),
         ("adverse_out", "selezione avversa, uscita"), ("basis", "base della copertura"), ("hedge_cost", "costo della copertura"),
         ("fee_k", "commissioni Kraken"), ("fund_k", "funding Kraken"), ("fund_h", "funding Hyperliquid (pagato)")]


def t_replay(r):
    print("| cella | giri | monete | nozionale (USD) | netto per giro [IC 90 %] | limite inferiore (Bonferroni) | P(fill completo ≤ 12 h) KM | P(qualche fill ≤ 12 h) | giorni per giro | uscita da taker (quota) | fill fantasma in/out | quotazione oltre il libro | esito |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c in r["cells"]:
        s = c["net_per_round_trip"]
        print(f"| `{c['label']}` | {c['round_trips']} | {c['symbols']} | {c['entry_usd']:.0f} | **{pct(s['point'])}** [{pct(s['lo90'])}, {pct(s['hi90'])}] | {pct(s['lower'])} | {c['km_full_fill_12h']:.2f} | {c['km_any_fill_12h']:.2f} | {c['notional_weighted_days']:.2f} | {upct(c['taker_exit_share_usd'], 0)} % | {upct(c['phantom_entry_share_usd'], 0)} / {upct(c['phantom_exit_share_usd'], 0)} % | {upct(c.get('through_book_share_usd'), 0)} % | {'passa' if c['passed'] else 'no'} |")
    print()
    print("| termine (% del nozionale d'ingresso) | " + " | ".join(f"`{c['label']}`" for c in r["cells"]) + " |")
    print("|---|" + "---|" * len(r["cells"]))
    for k, name in TERMS:
        sign = -1.0 if k == "fund_h" else 1.0
        print(f"| {name} | " + " | ".join(pct(sign * c["terms_per_notional"][k]) for c in r["cells"]) + " |")
    print("| **netto** | " + " | ".join("**" + pct(c["net_per_round_trip"]["point"]) + "**" for c in r["cells"]) + " |")
    if r.get("g2"):
        print()
        print(f"G2: {'PASSA' if r['g2']['passed'] else 'FALLISCE'}; celle che passano: {r['g2']['passing']}; scelta: {r['g2']['selected']}")


def t_portfolio(p):
    print("| configurazione | leva | netto % al giorno | ES Newey–West | t | MDE | IC 90 % (blocchi 7 g) | crescita geometrica | drawdown massimo | giorni investiti | lordo medio / NAV | liquidazioni | giri | buy-and-hold % al giorno | eccesso |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for x in p["runs"]:
        d = x["daily"]
        b, e = x.get("benchmark_daily", {}), x.get("excess_daily", {})
        print(f"| `{x['label']}` | {x['leverage']:g} | **{pct(d['mean'], 4)}** | {upct(d['se_nw'], 4)} | {d['t']:.2f} | {upct(d['mde'], 4)} | [{pct(d['lo90'], 4)}, {pct(d['hi90'], 4)}] | {pct(d['geo'], 4)} | {upct(x['max_drawdown'], 2)} % | {upct(x['share_days_invested'], 0)} % | {x['mean_gross_over_nav']:.2f} | {x['liquidations']} | {x['round_trips']} | {pct(b.get('mean'), 3)} ± {upct(b.get('se_nw'), 3)} | {pct(e.get('mean'), 3)} ± {upct(e.get('se_nw'), 3)} |")
    print()
    names = TERMS + [("conversion", "conversione USDT→USD/USDC"), ("transfers", "trasferimenti"), ("liquidation_penalty", "penali di liquidazione")]
    runs = [x for x in p["runs"]]
    print("| termine (% del capitale al giorno) | " + " | ".join(f"`{x['label']}` ℓ={x['leverage']:g}" for x in runs) + " |")
    print("|---|" + "---|" * len(runs))
    for k, name in names:
        print(f"| {name} | " + " | ".join(pct(x["decomposition_per_day_of_capital"][k], 4) for x in runs) + " |")
    print("| **totale** | " + " | ".join("**" + pct(x["simple_total_return"] / x["days"], 4) + "**" for x in runs) + " |")
    if p.get("g3"):
        print()
        print(f"G3: {'PASSA' if p['g3']['passed'] else 'FALLISCE'} (netto a leva 5 = {pct(p['g3']['net_per_day_lev5'], 4)} % al giorno, liquidazioni a leva <= 3: {p['g3']['liquidations_lev_le_3']})")


if __name__ == "__main__":
    kind, path = sys.argv[1], sys.argv[2]
    obj = json.load(open(path, encoding="utf-8"))
    {"map": t_map, "replay": t_replay, "portfolio": t_portfolio}[kind](obj)
