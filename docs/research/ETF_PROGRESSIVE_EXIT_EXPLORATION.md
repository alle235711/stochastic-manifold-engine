# ETF Peak-Recovery — uscite progressive e raggiungibilità delle soglie nette (esplorazione)

**Numero totale di configurazioni esaminate: 6498** — Parte 1: 6240 celle (filtro × segmento × costo × soglia × base × orizzonte, N > 0); Parte 2: 258 configurazioni (policy × filtro × costo) valutate a due livelli (L1, L2) e su tre ambiti (intero, metà 1, metà 2), cioè 1548 righe di metriche; confronti appaiati con `P_scalp`: 984 righe. Tutte esplorative, in-sample, **nessun verdetto**. K cumulativo del filone Peak-Recovery prima di questa prova: 1.835 (mappa precedente, altro pannello); questa prova ne aggiunge 6498.

Ramo `claude/gracious-mccarthy-luybfy`. Motore `etf_scanner/progressive_exit.py`, driver `etf_scanner/study_progressive_exit.py`, registro `docs/research/etf_peak_recovery/registry.jsonl` (righe `etf_peak_recovery.progressive_exit.*`). Artefatti in `docs/research/etf_peak_recovery/progressive_exit/`.

## 0. Dati, segnali e convenzioni

- Finestra: segnali dal 2008-01-02, ultimo `t0` tale che `t0 + 20 sedute ≤ 2026-07-31` (R8); nessuna barra dal 2026-08-01 è richiesta o conservata (guardia `study_daily.window_guard` + `holdout_guard`, asserzione esplicita su ogni serie caricata, FX incluso: 2403 serie verificate).
- Universo: 1200 listino con barre su 1201 richiesti (`universe_1000.csv`, composizione = quella di oggi: **survivorship bias**, i fondi chiusi non ci sono).
- Segnali ammessi (definizione «scanner»: k=3, dd ≥ 4 %, trend regolare a t0−3, vicino al minimo): **10130**; scartati per taglio R8 `t0 + 20 > 2026-07-31`: 159; scartati dal filtro scanner (trend/range): 118712.
- Non operabili (esclusi, per scenario di costo identici): N = 0 (prezzo > 700 €): 30; valuta/FX non disponibile: 0; operabili: **10100**.
- Idiosincratico (benchmark SWDA.MI / SPY, calo k-sedute < 2 %): sì 2296, no 7699, non valutabile 135 (contato come non idiosincratico).
- Per valuta: USD 6889, EUR 3154, GBX 59, GBP 28. FX: storico USD 2007-01-01→2026-07-31, GBP 2007-01-01→2026-07-31 (ultima chiusura FX ≤ t0, mai più vecchia di 7 giorni).
- R9 (una posizione per ticker, L1) ignora, nel caso `P0`, `tutti`, c = 1 €: 3183 segnali; L2 salta per slot occupato: 9834.
- Convenzioni: ingresso = chiusura grezza di `t0`; prezzi scanner già in unità principale ISO (GBX → GBP, `scale_factor` verificato sui test con prezzi nativi in pence); costi via `sizing.py` (c = commissione per ordine, s = spread andata/ritorno in bps); R1–R10 della richiesta; stop iniziale −3 % sulla chiusura; orizzonte `H = 20` (P0, P_scalp, P1); `H_max ∈ {15, 20}` (P2, P3).

**Limitazioni dichiarate.** (i) Survivorship bias. (ii) Convenzione `auto_adjust`: il prezzo grezzo è corretto per gli split ma non per i dividendi; le uscite usano il prezzo grezzo, i dividendi sono riportati come sensibilità (`mean_r_div`). (iii) FX durante la detenzione: i rendimenti netti usano il tasso a `t0` per ingresso e uscita; la sensibilità `ev_eur_fx_exit` converte l'uscita al tasso della data di uscita. (iv) L'ordine intrabarra è ignoto: se una barra tocca stop intraday e target, vince lo stop (R5), conservativo. (v) Il prezzo pre-close live ≠ chiusura di `t0`. (vi) Le policy P1/P2/P3 sono scelte in-sample sullo stesso campione su cui sono confrontate: nessuna ha un'ipotesi pre-registrata di direzione. (vii) I segnali dello stesso giorno sono correlati (crolli di mercato): gli intervalli Wilson della Parte 1 trattano i segnali come indipendenti e sono quindi **troppo stretti**; la riga `declustered` (nessun segnale precedente dello stesso ticker nelle 10 sedute) mitiga solo la dipendenza seriale, non quella di mercato; gli intervalli bootstrap della Parte 2 ricampionano per mese di calendario. (viii) Qualità dei dati Yahoo (`bars.normalize_daily` sul download grezzo): {'non_session_dropped': 729, 'missing_sessions': 5445, 'stale': 31537, 'glitch_repairs': 20682, 'dividend_unit_fixes': 5, 'after_cutoff_dropped': 0}; le barre piatte / a volume 0 e le discrepanze fra listino della stessa ISIN sono azzerate al caricamento (`study_hitting_time.guard_panels`); una barra mancante dentro la detenzione non attiva stop né target (timeout sull'ultima chiusura valida, colonna `n_stale_timeout`). (ix) I rendimenti peggiori (−29 % su `VRP` il 2020-03-16 con stop −3 %) sono gap reali di marzo 2020 su ETF di preferred, non errori di dato: lo stop sulla chiusura non limita la perdita.

## 1. Parte 1 — raggiungibilità delle soglie nette

Probabilità che il prezzo-livello `L(x) = P_raw (1 + x + C/I)` (rendimento netto ≥ x) sia raggiunto entro `h` sedute **prima** dello stop −3 % sulla chiusura; base `high` (High ≥ L) e `close` (Close ≥ L). Intervalli Wilson 95 %. `*` = N < 30.

### x = +0.5 % netto: celle con p ≥ 0.90

Celle esaminate per questa soglia: 3120; con p ≥ 0.90: **96** (di cui N ≥ 30: 48, N < 30: 48). Elenco completo in `part1_cells.csv`; qui le prime 40 per p.

| filtro | dim | segmento | costo | base | h | N | k | p | IC lo | IC hi |
|---|---|---|---|---|---|---|---|---|---|---|
| idiosincratici | sector | bond | 0€/10bp | high | 3 | 7* | 7 | 1.000 | 0.646 | 1.000 |
| idiosincratici | sector | bond | 0€/10bp | high | 5 | 7* | 7 | 1.000 | 0.646 | 1.000 |
| idiosincratici | sector | bond | 0€/10bp | high | 10 | 7* | 7 | 1.000 | 0.646 | 1.000 |
| idiosincratici | sector | bond | 0€/10bp | close | 5 | 7* | 7 | 1.000 | 0.646 | 1.000 |
| idiosincratici | sector | bond | 0€/10bp | close | 10 | 7* | 7 | 1.000 | 0.646 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 1 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 2 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 3 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 5 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 10 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 1€/10bp | high | 1 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 1€/10bp | high | 2 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 1€/10bp | high | 3 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 1€/10bp | high | 5 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 1€/10bp | high | 10 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 3€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |

Top-10 per p con N ≥ 30 (x = +0.5 %), su 2760 celle con N ≥ 30:

| filtro | dim | segmento | costo | base | h | N | k | p | IC lo | IC hi |
|---|---|---|---|---|---|---|---|---|---|---|
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 2 | 35 | 34 | 0.971 | 0.855 | 0.995 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 3 | 35 | 34 | 0.971 | 0.855 | 0.995 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 5 | 35 | 34 | 0.971 | 0.855 | 0.995 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 10 | 35 | 34 | 0.971 | 0.855 | 0.995 |
| idiosincratici | sector | utilities | 0€/10bp | high | 3 | 32 | 31 | 0.969 | 0.843 | 0.994 |
| idiosincratici | sector | utilities | 0€/10bp | high | 5 | 32 | 31 | 0.969 | 0.843 | 0.994 |
| idiosincratici | sector | utilities | 0€/10bp | high | 10 | 32 | 31 | 0.969 | 0.843 | 0.994 |
| idiosincratici | sector | small_cap | 0€/10bp | high | 10 | 80 | 77 | 0.963 | 0.895 | 0.987 |
| idiosincratici | sector | small_cap | 0€/10bp | high | 5 | 80 | 76 | 0.950 | 0.878 | 0.980 |
| idiosincratici | sector | small_cap | 0€/10bp | high | 3 | 80 | 75 | 0.938 | 0.862 | 0.973 |

### x = +1.0 % netto: celle con p ≥ 0.75

Celle esaminate per questa soglia: 3120; con p ≥ 0.75: **482** (di cui N ≥ 30: 382, N < 30: 100). Elenco completo in `part1_cells.csv`; qui le prime 40 per p.

| filtro | dim | segmento | costo | base | h | N | k | p | IC lo | IC hi |
|---|---|---|---|---|---|---|---|---|---|---|
| idiosincratici | sector | high_yield | 0€/10bp | high | 1 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 2 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 3 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 5 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | sector | high_yield | 0€/10bp | high | 10 | 4* | 4 | 1.000 | 0.510 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 0€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 0€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 1 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 2 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 3 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 5 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 1€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 1€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 3€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 3€/10bp | high | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | r2_expanding | n/a | 3€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | slope_expanding | n/a | 3€/10bp | close | 10 | 3* | 3 | 1.000 | 0.439 | 1.000 |
| idiosincratici | drop | >=7% | 0€/10bp | high | 10 | 224 | 206 | 0.920 | 0.877 | 0.949 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 3 | 35 | 32 | 0.914 | 0.776 | 0.970 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 5 | 35 | 32 | 0.914 | 0.776 | 0.970 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 10 | 35 | 32 | 0.914 | 0.776 | 0.970 |
| idiosincratici | drop | >=7% | 0€/10bp | high | 5 | 224 | 203 | 0.906 | 0.861 | 0.938 |
| idiosincratici | sector | utilities | 0€/10bp | high | 3 | 32 | 29 | 0.906 | 0.758 | 0.968 |
| idiosincratici | sector | utilities | 0€/10bp | high | 5 | 32 | 29 | 0.906 | 0.758 | 0.968 |

Top-10 per p con N ≥ 30 (x = +1.0 %), su 2760 celle con N ≥ 30:

| filtro | dim | segmento | costo | base | h | N | k | p | IC lo | IC hi |
|---|---|---|---|---|---|---|---|---|---|---|
| idiosincratici | drop | >=7% | 0€/10bp | high | 10 | 224 | 206 | 0.920 | 0.877 | 0.949 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 3 | 35 | 32 | 0.914 | 0.776 | 0.970 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 5 | 35 | 32 | 0.914 | 0.776 | 0.970 |
| idiosincratici | sector | consumer_discretionary | 0€/10bp | high | 10 | 35 | 32 | 0.914 | 0.776 | 0.970 |
| idiosincratici | drop | >=7% | 0€/10bp | high | 5 | 224 | 203 | 0.906 | 0.861 | 0.938 |
| idiosincratici | sector | utilities | 0€/10bp | high | 3 | 32 | 29 | 0.906 | 0.758 | 0.968 |
| idiosincratici | sector | utilities | 0€/10bp | high | 5 | 32 | 29 | 0.906 | 0.758 | 0.968 |
| idiosincratici | sector | utilities | 0€/10bp | high | 10 | 32 | 29 | 0.906 | 0.758 | 0.968 |
| idiosincratici | sector | small_cap | 0€/10bp | high | 10 | 80 | 72 | 0.900 | 0.815 | 0.948 |
| idiosincratici | drop | >=7% | 0€/10bp | high | 3 | 224 | 200 | 0.893 | 0.846 | 0.927 |

### Quadro d'insieme (tutti i segnali operabili, c = 1 €, s = 10 bp)

| cell | x=+0.5% | x=+1.0% |
|---|---|---|
| close h=1 | 0.377 | 0.283 |
| close h=10 | 0.719 | 0.682 |
| close h=2 | 0.522 | 0.431 |
| close h=3 | 0.605 | 0.530 |
| close h=5 | 0.674 | 0.616 |
| high h=1 | 0.634 | 0.494 |
| high h=10 | 0.827 | 0.773 |
| high h=2 | 0.735 | 0.629 |
| high h=3 | 0.775 | 0.685 |
| high h=5 | 0.807 | 0.733 |

## 2. Parte 2 — policy di uscita, al netto dei costi

Policy: `P0` (TP a `P_peak (1−0,5 %)`, stop −3 % close, timeout H), `P_scalp(x)` (TP a `L(x)`), `P1` (pavimento a lock `a`, `f`), `P2` (cricchetto a gradini, varianti A/B, stop su close o minimo intraday), `P3` (trailing sulla chiusura). L1 = per trade (R9), L2 = portafoglio a una posizione, 700 € fissi. Metriche complete per ogni configurazione in `part2_metrics.csv`.

### L1 — costi c = 0 €, s = 10 bp

Riferimenti (`P_scalp`, `P0`), filtro `tutti`:

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 8259 | 87.80% | -0.181% | 0.500% | -3.493% | 0.500% | -1.223 | 0.71 | 1.5 | -21.155% |
| P_scalp|x1|H20 | tutti | 8112 | 83.49% | 0.015% | 1.000% | -4.117% | 1.000% | 0.090 | 1.02 | 1.9 | -28.679% |
| P0|H20 | tutti | 6917 | 54.00% | 0.404% | 2.811% | -5.642% | 5.770% | 2.660 | 1.18 | 8.4 | -28.679% |

Prime 5 per tasso netto r ≥ +0,5 % (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | idiosincratici | 2021 | 88.32% | -0.089% | 0.500% | -3.397% | 0.500% | -0.602 | 0.83 | 1.6 | -10.161% |
| P_scalp|x0.5|H20 | tutti | 8259 | 87.80% | -0.181% | 0.500% | -3.493% | 0.500% | -1.223 | 0.71 | 1.5 | -21.155% |
| P_scalp|x1|H20 | tutti | 8112 | 83.49% | 0.015% | 1.000% | -4.117% | 1.000% | 0.090 | 1.02 | 1.9 | -28.679% |
| P_scalp|x1|H20 | idiosincratici | 2002 | 83.17% | 0.083% | 1.000% | -4.005% | 1.000% | 0.551 | 1.11 | 2.1 | -10.161% |
| P2|a1|step0.5|B|intraday_low|H20 | idiosincratici | 1932 | 67.13% | 0.735% | 1.250% | -4.239% | 4.750% | 4.934 | 1.67 | 4.3 | -9.943% |

Prime 5 per EV netto € su 700 € (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P2|a1|step1|A|intraday_low|H20 | idiosincratici | 1923 | 54.39% | 0.854% | 1.000% | -4.239% | 6.000% | 5.719 | 1.77 | 6.0 | -9.943% |
| P2|a0.5|step0.5|A|intraday_low|H20 | idiosincratici | 1937 | 61.38% | 0.833% | 1.000% | -4.106% | 4.892% | 5.577 | 1.89 | 4.1 | -9.943% |
| P2|a1|step1|A|intraday_low|H15 | idiosincratici | 1924 | 54.26% | 0.833% | 1.000% | -4.239% | 5.627% | 5.574 | 1.75 | 5.8 | -9.943% |
| P2|a0.5|step0.5|A|intraday_low|H15 | idiosincratici | 1937 | 61.28% | 0.830% | 1.000% | -4.106% | 4.924% | 5.557 | 1.89 | 4.1 | -9.943% |
| P3|a0.5|trail1.5|H20 | idiosincratici | 1919 | 46.22% | 0.817% | 0.115% | -4.207% | 6.763% | 5.484 | 1.64 | 7.0 | -9.943% |

### L1 — costi c = 1 €, s = 10 bp

Riferimenti (`P_scalp`, `P0`), filtro `tutti`:

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 8175 | 85.15% | -0.364% | 0.500% | -4.256% | 0.500% | -2.454 | 0.54 | 1.7 | -28.967% |
| P_scalp|x1|H20 | tutti | 7984 | 80.31% | -0.224% | 1.000% | -4.691% | 1.000% | -1.514 | 0.78 | 2.2 | -28.967% |
| P0|H20 | tutti | 6917 | 53.51% | 0.105% | 2.519% | -5.944% | 5.474% | 0.660 | 1.04 | 8.4 | -28.967% |

Prime 5 per tasso netto r ≥ +0,5 % (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | idiosincratici | 2012 | 85.59% | -0.264% | 0.500% | -4.031% | 0.500% | -1.777 | 0.62 | 1.8 | -10.454% |
| P_scalp|x0.5|H20 | tutti | 8175 | 85.15% | -0.364% | 0.500% | -4.256% | 0.500% | -2.454 | 0.54 | 1.7 | -28.967% |
| P_scalp|x1|H20 | tutti | 7984 | 80.31% | -0.224% | 1.000% | -4.691% | 1.000% | -1.514 | 0.78 | 2.2 | -28.967% |
| P_scalp|x1|H20 | idiosincratici | 1984 | 79.33% | -0.177% | 1.000% | -4.425% | 1.000% | -1.164 | 0.82 | 2.4 | -10.454% |
| P2|a1|step0.5|B|intraday_low|H20 | idiosincratici | 1927 | 64.87% | 0.409% | 1.160% | -4.620% | 4.645% | 2.761 | 1.32 | 4.6 | -10.247% |

Prime 5 per EV netto € su 700 € (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P3|a0.5|trail1.5|H20 | idiosincratici | 1917 | 44.18% | 0.511% | -0.085% | -4.547% | 6.478% | 3.438 | 1.35 | 7.2 | -10.247% |
| P3|a0.5|trail1.5|H15 | idiosincratici | 1918 | 44.63% | 0.511% | -0.069% | -4.547% | 6.335% | 3.430 | 1.35 | 6.8 | -10.247% |
| P2|a1|step1|A|intraday_low|H20 | idiosincratici | 1923 | 51.38% | 0.491% | 0.792% | -4.616% | 5.240% | 3.313 | 1.38 | 6.0 | -10.247% |
| P3|a1|trail1.5|H15 | idiosincratici | 1910 | 45.81% | 0.488% | 0.038% | -4.651% | 6.473% | 3.278 | 1.32 | 7.1 | -10.247% |
| P3|a0.5|trail1|H20 | idiosincratici | 1928 | 45.64% | 0.481% | 0.073% | -4.536% | 5.733% | 3.254 | 1.35 | 6.1 | -10.247% |

### L1 — costi c = 3 €, s = 10 bp

Riferimenti (`P_scalp`, `P0`), filtro `tutti`:

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 7948 | 79.34% | -0.802% | 0.500% | -5.368% | 0.500% | -5.382 | 0.33 | 2.3 | -29.544% |
| P_scalp|x1|H20 | tutti | 7764 | 74.19% | -0.744% | 1.000% | -5.697% | 1.000% | -5.010 | 0.50 | 3.0 | -29.544% |
| P0|H20 | tutti | 6917 | 52.70% | -0.493% | 1.938% | -6.548% | 4.870% | -3.340 | 0.81 | 8.4 | -29.544% |

Prime 5 per tasso netto r ≥ +0,5 % (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 7948 | 79.34% | -0.802% | 0.500% | -5.368% | 0.500% | -5.382 | 0.33 | 2.3 | -29.544% |
| P_scalp|x0.5|H20 | idiosincratici | 1978 | 78.21% | -0.760% | 0.500% | -5.085% | 0.500% | -5.070 | 0.34 | 2.6 | -11.040% |
| P_scalp|x1|H20 | tutti | 7764 | 74.19% | -0.744% | 1.000% | -5.697% | 1.000% | -5.010 | 0.50 | 3.0 | -29.544% |
| P_scalp|x1|H20 | idiosincratici | 1954 | 72.52% | -0.688% | 1.000% | -5.235% | 1.000% | -4.587 | 0.51 | 3.4 | -11.040% |
| P2|a1|step0.5|B|intraday_low|H20 | idiosincratici | 1910 | 58.12% | -0.291% | 0.750% | -5.416% | 4.250% | -1.928 | 0.84 | 5.5 | -10.854% |

Prime 5 per EV netto € su 700 € (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P3|a0.5|trail1.5|H15 | idiosincratici | 1905 | 39.69% | -0.102% | -0.472% | -5.255% | 5.882% | -0.667 | 0.95 | 7.2 | -10.854% |
| P3|a0.5|trail1.5|H20 | idiosincratici | 1904 | 39.29% | -0.108% | -0.518% | -5.255% | 5.944% | -0.701 | 0.94 | 7.6 | -10.854% |
| P2|a1|step1|A|intraday_low|H20 | idiosincratici | 1904 | 45.01% | -0.141% | 0.000% | -5.418% | 5.000% | -0.928 | 0.92 | 7.0 | -10.854% |
| P3|a0.5|trail1|H20 | idiosincratici | 1913 | 41.35% | -0.153% | -0.307% | -5.251% | 5.222% | -0.985 | 0.92 | 6.6 | -10.854% |
| P3|a1|trail1.5|H15 | idiosincratici | 1897 | 40.91% | -0.154% | -0.271% | -5.454% | 5.949% | -1.001 | 0.92 | 7.7 | -10.854% |


### L2 — costi c = 0 €, s = 10 bp

Riferimenti (`P_scalp`, `P0`), filtro `tutti`:

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 532 | 87.22% | -0.171% | 0.500% | -3.386% | 0.500% | -1.122 | 0.73 | 1.5 | -10.891% |
| P_scalp|x1|H20 | tutti | 480 | 80.62% | -0.084% | 1.000% | -3.995% | 1.000% | -0.522 | 0.91 | 2.0 | -10.891% |
| P0|H20 | tutti | 266 | 49.62% | 0.532% | 0.290% | -4.981% | 6.268% | 3.732 | 1.27 | 7.8 | -11.641% |

Prime 5 per tasso netto r ≥ +0,5 % (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 532 | 87.22% | -0.171% | 0.500% | -3.386% | 0.500% | -1.122 | 0.73 | 1.5 | -10.891% |
| P_scalp|x0.5|H20 | idiosincratici | 390 | 86.15% | -0.213% | 0.500% | -3.609% | 0.500% | -1.422 | 0.67 | 1.5 | -9.503% |
| P_scalp|x1|H20 | tutti | 480 | 80.62% | -0.084% | 1.000% | -3.995% | 1.000% | -0.522 | 0.91 | 2.0 | -10.891% |
| P_scalp|x1|H20 | idiosincratici | 360 | 79.17% | -0.158% | 1.000% | -4.046% | 1.000% | -1.064 | 0.83 | 2.0 | -9.503% |
| P2|a1|step0.5|B|intraday_low|H20 | tutti | 368 | 66.58% | 0.608% | 1.250% | -4.540% | 4.771% | 4.239 | 1.48 | 4.2 | -9.958% |

Prime 5 per EV netto € su 700 € (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P2|a1|step1|A|intraday_low|H20 | tutti | 341 | 54.84% | 0.871% | 1.000% | -4.468% | 6.000% | 6.042 | 1.74 | 5.4 | -9.958% |
| P2|a1|step1|A|intraday_low|H15 | tutti | 347 | 53.89% | 0.816% | 1.000% | -4.484% | 6.000% | 5.656 | 1.68 | 5.3 | -9.958% |
| P3|a1|trail0.75|H20 | tutti | 333 | 52.85% | 0.799% | 0.809% | -4.414% | 6.011% | 5.598 | 1.62 | 5.6 | -11.573% |
| P3|a1|trail0.75|H20 | idiosincratici | 260 | 50.38% | 0.757% | 0.569% | -4.357% | 6.175% | 5.272 | 1.59 | 5.7 | -9.117% |
| P2|a1|step0.5|A|close|H20 | idiosincratici | 265 | 50.19% | 0.750% | 0.567% | -4.280% | 5.907% | 5.240 | 1.59 | 5.6 | -9.117% |

### L2 — costi c = 1 €, s = 10 bp

Riferimenti (`P_scalp`, `P0`), filtro `tutti`:

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 507 | 84.22% | -0.372% | 0.500% | -4.160% | 0.500% | -2.482 | 0.53 | 1.8 | -11.185% |
| P_scalp|x1|H20 | tutti | 454 | 78.19% | -0.286% | 1.000% | -4.501% | 1.000% | -1.883 | 0.74 | 2.3 | -11.185% |
| P0|H20 | tutti | 266 | 49.25% | 0.236% | 0.001% | -5.275% | 5.980% | 1.732 | 1.12 | 7.8 | -11.933% |

Prime 5 per tasso netto r ≥ +0,5 % (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 507 | 84.22% | -0.372% | 0.500% | -4.160% | 0.500% | -2.482 | 0.53 | 1.8 | -11.185% |
| P_scalp|x0.5|H20 | idiosincratici | 374 | 83.16% | -0.427% | 0.500% | -4.260% | 0.500% | -2.885 | 0.49 | 1.7 | -9.830% |
| P_scalp|x1|H20 | tutti | 454 | 78.19% | -0.286% | 1.000% | -4.501% | 1.000% | -1.883 | 0.74 | 2.3 | -11.185% |
| P_scalp|x1|H20 | idiosincratici | 341 | 77.13% | -0.339% | 1.000% | -4.459% | 1.000% | -2.278 | 0.70 | 2.3 | -9.830% |
| P2|a1|step0.5|A|intraday_low|H20 | tutti | 344 | 66.28% | 0.409% | 1.000% | -4.813% | 4.859% | 2.887 | 1.31 | 4.9 | -10.273% |

Prime 5 per EV netto € su 700 € (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P2|a1|step0.5|B|close|H20 | tutti | 334 | 56.29% | 0.520% | 0.908% | -4.862% | 5.573% | 3.717 | 1.37 | 5.5 | -11.863% |
| P2|a1|step0.5|A|close|H20 | tutti | 325 | 53.85% | 0.519% | 0.736% | -4.849% | 5.570% | 3.685 | 1.37 | 5.8 | -11.863% |
| P2|a0.5|step0.5|A|close|H20 | tutti | 346 | 48.84% | 0.504% | 0.329% | -4.661% | 5.683% | 3.590 | 1.38 | 5.3 | -11.863% |
| P3|a1|trail0.75|H20 | tutti | 322 | 53.42% | 0.484% | 0.709% | -4.849% | 5.577% | 3.453 | 1.34 | 5.9 | -11.863% |
| P3|a0.5|trail0.75|H20 | tutti | 340 | 47.94% | 0.477% | 0.280% | -4.681% | 5.645% | 3.412 | 1.35 | 5.4 | -11.863% |

### L2 — costi c = 3 €, s = 10 bp

Riferimenti (`P_scalp`, `P0`), filtro `tutti`:

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 445 | 77.53% | -0.846% | 0.500% | -5.129% | 0.500% | -5.665 | 0.32 | 2.4 | -11.773% |
| P_scalp|x1|H20 | tutti | 408 | 72.30% | -0.785% | 1.000% | -5.277% | 1.000% | -5.232 | 0.48 | 3.0 | -22.034% |
| P0|H20 | tutti | 266 | 48.50% | -0.357% | -0.575% | -5.901% | 5.403% | -2.268 | 0.87 | 7.8 | -12.518% |

Prime 5 per tasso netto r ≥ +0,5 % (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P_scalp|x0.5|H20 | tutti | 445 | 77.53% | -0.846% | 0.500% | -5.129% | 0.500% | -5.665 | 0.32 | 2.4 | -11.773% |
| P_scalp|x0.5|H20 | idiosincratici | 337 | 76.85% | -0.875% | 0.500% | -5.079% | 0.500% | -5.893 | 0.31 | 2.4 | -10.485% |
| P_scalp|x1|H20 | tutti | 408 | 72.30% | -0.785% | 1.000% | -5.277% | 1.000% | -5.232 | 0.48 | 3.0 | -22.034% |
| P_scalp|x1|H20 | idiosincratici | 306 | 68.63% | -0.911% | 1.000% | -5.242% | 1.000% | -6.112 | 0.43 | 3.2 | -10.485% |
| P2|a1|step0.5|B|intraday_low|H20 | tutti | 331 | 59.52% | -0.182% | 0.750% | -5.668% | 4.722% | -1.060 | 0.91 | 5.3 | -10.485% |

Prime 5 per EV netto € su 700 € (N ≥ 30; configurazioni con N ≥ 30 su 86):

| policy | filtro | N | %r≥0,5% | r medio | r mediano | P10 | P90 | EV € | PF | giorni | peggiore |
|---|---|---|---|---|---|---|---|---|---|---|---|
| P3|a1|trail1.5|H20 | idiosincratici | 231 | 38.96% | -0.085% | -0.425% | -5.515% | 7.036% | -0.434 | 0.97 | 7.7 | -8.613% |
| P3|a1|trail1.5|H15 | idiosincratici | 237 | 39.66% | -0.084% | -0.412% | -5.539% | 7.051% | -0.503 | 0.96 | 7.3 | -10.025% |
| P3|a0.5|trail1.5|H15 | idiosincratici | 244 | 38.52% | -0.088% | -0.550% | -5.451% | 6.894% | -0.542 | 0.96 | 6.9 | -10.025% |
| P2|a1|step1|A|close|H15 | idiosincratici | 235 | 41.70% | -0.100% | -0.292% | -5.499% | 6.750% | -0.611 | 0.95 | 7.2 | -8.613% |
| P3|a0.5|trail1.5|H20 | idiosincratici | 237 | 37.55% | -0.109% | -0.646% | -5.433% | 6.898% | -0.635 | 0.95 | 7.3 | -8.613% |


### Confronti appaiati con `P_scalp(x)` (stessi segnali, bootstrap a blocchi per mese)

Per ciascun filtro, le prime 5 policy per EV € a L1 (costo 1 €, 10 bp) contro `P_scalp(x)` di pari x. L1: differenza media di EV per trade € e della frequenza r ≥ x sui segnali comuni (IC 95 % bootstrap, blocchi = mese del segnale). L2: differenza del totale € e dell'EV per trade del portafoglio a un posto, e media mensile della differenza con IC bootstrap sui mesi di calendario. Tabella completa: `part2_paired.csv`.

**Filtro `tutti` — L1**

| policy | vs P_scalp(x) | N | blocchi | ΔEV € | lo | hi | Δ%≥x | lo | hi |
|---|---|---|---|---|---|---|---|---|---|
| P0|H20 | +0.5% | 6797 | 163 | 3.307 | -2.840 | 8.484 | -0.309 | -0.372 | -0.248 |
| P0|H20 | +1.0% | 6791 | 163 | 2.391 | -3.484 | 7.280 | -0.266 | -0.326 | -0.211 |
| P2|a1|step1|A|close|H20 | +0.5% | 7331 | 163 | 2.715 | -1.556 | 6.871 | -0.404 | -0.460 | -0.350 |
| P2|a1|step1|A|close|H20 | +1.0% | 7339 | 163 | 1.788 | -2.006 | 5.503 | -0.421 | -0.488 | -0.352 |
| P3|a1|trail0.75|H20 | +0.5% | 7382 | 163 | 2.416 | -1.435 | 6.055 | -0.368 | -0.420 | -0.318 |
| P3|a1|trail0.75|H20 | +1.0% | 7388 | 163 | 1.491 | -1.952 | 4.707 | -0.386 | -0.444 | -0.326 |
| P3|a1|trail1|H20 | +0.5% | 7365 | 163 | 2.615 | -1.396 | 6.443 | -0.382 | -0.434 | -0.331 |
| P3|a1|trail1|H20 | +1.0% | 7374 | 163 | 1.689 | -1.880 | 5.066 | -0.393 | -0.454 | -0.330 |
| P3|a1|trail1.5|H20 | +0.5% | 7311 | 163 | 2.770 | -1.501 | 7.043 | -0.410 | -0.469 | -0.354 |
| P3|a1|trail1.5|H20 | +1.0% | 7318 | 163 | 1.838 | -2.028 | 5.702 | -0.416 | -0.484 | -0.346 |

**Filtro `tutti` — L2**

| policy | vs P_scalp(x) | N policy | N scalp | Δ totale € | Δ EV/trade € | Δ €/mese | lo | hi |
|---|---|---|---|---|---|---|---|---|
| P0|H20 | +0.5% | 266 | 507 | 1718.926 | 4.214 | 7.640 | 3.479 | 11.593 |
| P0|H20 | +1.0% | 266 | 454 | 1315.552 | 3.615 | 5.847 | 1.839 | 9.814 |
| P2|a1|step1|A|close|H20 | +0.5% | 306 | 507 | 1710.693 | 3.960 | 7.603 | 3.016 | 12.328 |
| P2|a1|step1|A|close|H20 | +1.0% | 306 | 454 | 1307.320 | 3.362 | 5.810 | 1.166 | 10.476 |
| P3|a1|trail0.75|H20 | +0.5% | 322 | 507 | 2369.986 | 5.934 | 10.533 | 6.607 | 14.690 |
| P3|a1|trail0.75|H20 | +1.0% | 322 | 454 | 1966.612 | 5.336 | 8.740 | 4.851 | 12.595 |
| P3|a1|trail1|H20 | +0.5% | 316 | 507 | 2266.845 | 5.673 | 10.075 | 5.833 | 14.327 |
| P3|a1|trail1|H20 | +1.0% | 316 | 454 | 1863.471 | 5.075 | 8.282 | 3.945 | 12.683 |
| P3|a1|trail1.5|H20 | +0.5% | 301 | 507 | 1852.054 | 4.454 | 8.231 | 3.758 | 12.844 |
| P3|a1|trail1.5|H20 | +1.0% | 301 | 454 | 1448.680 | 3.856 | 6.439 | 1.918 | 10.842 |

**Filtro `idiosincratici` — L1**

| policy | vs P_scalp(x) | N | blocchi | ΔEV € | lo | hi | Δ%≥x | lo | hi |
|---|---|---|---|---|---|---|---|---|---|
| P2|a1|step1|A|intraday_low|H20 | +0.5% | 1905 | 148 | 4.937 | 2.086 | 7.839 | -0.345 | -0.397 | -0.296 |
| P2|a1|step1|A|intraday_low|H20 | +1.0% | 1906 | 148 | 4.239 | 1.685 | 6.869 | -0.311 | -0.357 | -0.267 |
| P3|a0.5|trail1|H20 | +0.5% | 1909 | 148 | 4.890 | 1.833 | 8.070 | -0.404 | -0.462 | -0.346 |
| P3|a0.5|trail1|H20 | +1.0% | 1906 | 148 | 4.213 | 1.378 | 7.123 | -0.388 | -0.441 | -0.337 |
| P3|a0.5|trail1.5|H15 | +0.5% | 1898 | 148 | 5.106 | 1.874 | 8.490 | -0.413 | -0.472 | -0.354 |
| P3|a0.5|trail1.5|H15 | +1.0% | 1895 | 148 | 4.431 | 1.320 | 7.568 | -0.396 | -0.454 | -0.343 |
| P3|a0.5|trail1.5|H20 | +0.5% | 1897 | 148 | 5.100 | 1.721 | 8.676 | -0.418 | -0.477 | -0.360 |
| P3|a0.5|trail1.5|H20 | +1.0% | 1894 | 148 | 4.425 | 1.317 | 7.699 | -0.401 | -0.458 | -0.348 |
| P3|a1|trail1.5|H15 | +0.5% | 1888 | 148 | 4.896 | 1.443 | 8.436 | -0.401 | -0.462 | -0.342 |
| P3|a1|trail1.5|H15 | +1.0% | 1889 | 148 | 4.197 | 0.954 | 7.550 | -0.388 | -0.447 | -0.336 |

**Filtro `idiosincratici` — L2**

| policy | vs P_scalp(x) | N policy | N scalp | Δ totale € | Δ EV/trade € | Δ €/mese | lo | hi |
|---|---|---|---|---|---|---|---|---|
| P2|a1|step1|A|intraday_low|H20 | +0.5% | 254 | 374 | 1428.463 | 4.261 | 6.349 | 3.037 | 9.635 |
| P2|a1|step1|A|intraday_low|H20 | +1.0% | 254 | 341 | 1126.284 | 3.654 | 5.006 | 1.808 | 8.088 |
| P3|a0.5|trail1|H20 | +0.5% | 258 | 374 | 1533.506 | 4.647 | 6.816 | 3.414 | 10.358 |
| P3|a0.5|trail1|H20 | +1.0% | 258 | 341 | 1231.326 | 4.040 | 5.473 | 2.267 | 8.726 |
| P3|a0.5|trail1.5|H15 | +0.5% | 253 | 374 | 1500.976 | 4.553 | 6.671 | 3.099 | 10.215 |
| P3|a0.5|trail1.5|H15 | +1.0% | 253 | 341 | 1198.796 | 3.946 | 5.328 | 1.936 | 8.673 |
| P3|a0.5|trail1.5|H20 | +0.5% | 246 | 374 | 1566.539 | 4.867 | 6.962 | 3.056 | 10.763 |
| P3|a0.5|trail1.5|H20 | +1.0% | 246 | 341 | 1264.360 | 4.260 | 5.619 | 1.937 | 9.437 |
| P3|a1|trail1.5|H15 | +0.5% | 244 | 374 | 1798.796 | 5.835 | 7.995 | 4.327 | 11.470 |
| P3|a1|trail1.5|H15 | +1.0% | 244 | 341 | 1496.616 | 5.228 | 6.652 | 2.988 | 10.039 |

### Stabilità: due metà cronologiche (confine = mediana delle date dei segnali operabili: 2020-03-10)

L1, costo 1 €, 10 bp; per filtro le prime 5 policy per EV € più `P0` e `P_scalp(0,5 %)`. EV € per trade e % r ≥ +0,5 % in ciascuna metà.

Filtro `tutti`:

| policy | n_H1 | n_H2 | ev_eur_H1 | ev_eur_H2 | ev_eur_full | mean_r_H1 | mean_r_H2 | pct_r_ge_05_H1 | pct_r_ge_05_H2 |
|---|---|---|---|---|---|---|---|---|---|
| P0|H20 | 3251 | 3666 | -5.636 | 6.244 | 0.660 | -0.008 | 0.009 | 0.470 | 0.592 |
| P2|a1|step1|A|close|H20 | 3568 | 3890 | -4.331 | 4.742 | 0.401 | -0.006 | 0.007 | 0.374 | 0.516 |
| P3|a1|trail0.75|H20 | 3596 | 3906 | -3.324 | 3.290 | 0.120 | -0.005 | 0.005 | 0.417 | 0.546 |
| P3|a1|trail1.5|H20 | 3555 | 3888 | -4.447 | 4.906 | 0.439 | -0.007 | 0.007 | 0.366 | 0.511 |
| P3|a1|trail1|H20 | 3585 | 3903 | -3.565 | 3.920 | 0.337 | -0.005 | 0.006 | 0.401 | 0.535 |
| P_scalp|x0.5|H20 | 4024 | 4151 | -2.860 | -2.061 | -2.454 | -0.004 | -0.003 | 0.840 | 0.862 |

Filtro `idiosincratici`:

| policy | n_H1 | n_H2 | ev_eur_H1 | ev_eur_H2 | ev_eur_full | mean_r_H1 | mean_r_H2 | pct_r_ge_05_H1 | pct_r_ge_05_H2 |
|---|---|---|---|---|---|---|---|---|---|
| P0|H20 | 592 | 1254 | 0.409 | 0.713 | 0.616 | 0.001 | 0.001 | 0.512 | 0.518 |
| P2|a1|step1|A|intraday_low|H20 | 619 | 1304 | 3.133 | 3.399 | 3.313 | 0.005 | 0.005 | 0.489 | 0.525 |
| P3|a0.5|trail1.5|H15 | 615 | 1303 | 3.432 | 3.429 | 3.430 | 0.005 | 0.005 | 0.442 | 0.448 |
| P3|a0.5|trail1.5|H20 | 614 | 1303 | 3.579 | 3.372 | 3.438 | 0.005 | 0.005 | 0.436 | 0.444 |
| P3|a0.5|trail1|H20 | 618 | 1310 | 3.427 | 3.173 | 3.254 | 0.005 | 0.005 | 0.448 | 0.460 |
| P3|a1|trail1.5|H15 | 614 | 1296 | 3.374 | 3.232 | 3.278 | 0.005 | 0.005 | 0.466 | 0.454 |
| P_scalp|x0.5|H20 | 644 | 1368 | -1.714 | -1.806 | -1.777 | -0.003 | -0.003 | 0.852 | 0.857 |

### Segmenti (Parte 1; tutti i segnali operabili, c = 1 €, 10 bp, base High, h = 5)

x = +0.5 % netto (`*` = N < 30):

| dim | segmento | N | k | p | IC lo | IC hi |
|---|---|---|---|---|---|---|
| overall | all | 10100 | 8147 | 0.807 | 0.799 | 0.814 |
| currency | EUR | 3135 | 2290 | 0.730 | 0.715 | 0.746 |
| currency | USD | 6878 | 5794 | 0.842 | 0.834 | 0.851 |
| currency | GBP/GBX | 87 | 63 | 0.724 | 0.622 | 0.807 |
| drop | [4,5)% | 4626 | 3698 | 0.799 | 0.788 | 0.811 |
| drop | [5,7)% | 3476 | 2711 | 0.780 | 0.766 | 0.793 |
| drop | >=7% | 1998 | 1738 | 0.870 | 0.854 | 0.884 |
| idiosyncratic | yes | 2290 | 1923 | 0.840 | 0.824 | 0.854 |
| idiosyncratic | no | 7675 | 6129 | 0.799 | 0.789 | 0.807 |
| idiosyncratic | unknown | 135 | 95 | 0.704 | 0.622 | 0.774 |
| r2_full | Q1 | 2528 | 2027 | 0.802 | 0.786 | 0.817 |
| r2_full | Q2 | 2523 | 2022 | 0.801 | 0.785 | 0.817 |
| r2_full | Q3 | 2525 | 1972 | 0.781 | 0.764 | 0.797 |
| r2_full | Q4 | 2524 | 2126 | 0.842 | 0.828 | 0.856 |
| r2_expanding | n/a | 128 | 103 | 0.805 | 0.728 | 0.864 |
| r2_expanding | Q1 | 2605 | 2096 | 0.805 | 0.789 | 0.819 |
| r2_expanding | Q2 | 2338 | 1877 | 0.803 | 0.786 | 0.818 |
| r2_expanding | Q3 | 2271 | 1750 | 0.771 | 0.753 | 0.787 |
| r2_expanding | Q4 | 2758 | 2321 | 0.842 | 0.827 | 0.855 |
| slope_full | Q1 | 2529 | 1838 | 0.727 | 0.709 | 0.744 |
| slope_full | Q2 | 2523 | 2054 | 0.814 | 0.798 | 0.829 |
| slope_full | Q3 | 2523 | 2118 | 0.839 | 0.825 | 0.853 |
| slope_full | Q4 | 2525 | 2137 | 0.846 | 0.832 | 0.860 |
| slope_expanding | n/a | 128 | 103 | 0.805 | 0.728 | 0.864 |
| slope_expanding | Q1 | 3423 | 2624 | 0.767 | 0.752 | 0.780 |
| slope_expanding | Q2 | 2249 | 1802 | 0.801 | 0.784 | 0.817 |
| slope_expanding | Q3 | 1998 | 1663 | 0.832 | 0.815 | 0.848 |
| slope_expanding | Q4 | 2302 | 1955 | 0.849 | 0.834 | 0.863 |
| sector | bond | 66 | 43 | 0.652 | 0.531 | 0.755 |
| sector | broad | 4538 | 3568 | 0.786 | 0.774 | 0.798 |
| sector | communication_services | 48 | 43 | 0.896 | 0.778 | 0.955 |
| sector | consumer_discretionary | 173 | 143 | 0.827 | 0.763 | 0.876 |
| sector | consumer_staples | 60 | 47 | 0.783 | 0.664 | 0.869 |
| sector | corporate_bond | 139 | 104 | 0.748 | 0.670 | 0.813 |
| sector | defense | 114 | 91 | 0.798 | 0.715 | 0.862 |
| sector | emerging_markets | 633 | 546 | 0.863 | 0.834 | 0.887 |
| sector | energy | 435 | 349 | 0.802 | 0.762 | 0.837 |
| sector | financials | 383 | 302 | 0.789 | 0.745 | 0.826 |
| sector | government | 41 | 33 | 0.805 | 0.660 | 0.898 |
| sector | healthcare | 358 | 284 | 0.793 | 0.748 | 0.832 |
| sector | high_yield | 22* | 18 | 0.818 | 0.615 | 0.927 |
| sector | industrials | 290 | 243 | 0.838 | 0.791 | 0.876 |
| sector | inflation_linked | 14* | 12 | 0.857 | 0.601 | 0.960 |
| sector | materials | 388 | 299 | 0.771 | 0.726 | 0.810 |
| sector | real_estate | 251 | 189 | 0.753 | 0.696 | 0.802 |
| sector | semiconductors | 364 | 319 | 0.876 | 0.839 | 0.906 |
| sector | small_cap | 446 | 388 | 0.870 | 0.836 | 0.898 |
| sector | technology | 1029 | 886 | 0.861 | 0.839 | 0.881 |
| sector | thematic | 192 | 148 | 0.771 | 0.706 | 0.825 |
| sector | utilities | 116 | 92 | 0.793 | 0.711 | 0.857 |
| asset_class | bond | 282 | 210 | 0.745 | 0.691 | 0.792 |
| asset_class | equity | 9818 | 7937 | 0.808 | 0.801 | 0.816 |
| declustered | overall | 5869 | 4780 | 0.814 | 0.804 | 0.824 |

x = +1.0 % netto (`*` = N < 30):

| dim | segmento | N | k | p | IC lo | IC hi |
|---|---|---|---|---|---|---|
| overall | all | 10100 | 7399 | 0.733 | 0.724 | 0.741 |
| currency | EUR | 3135 | 2104 | 0.671 | 0.654 | 0.687 |
| currency | USD | 6878 | 5235 | 0.761 | 0.751 | 0.771 |
| currency | GBP/GBX | 87 | 60 | 0.690 | 0.586 | 0.777 |
| drop | [4,5)% | 4626 | 3257 | 0.704 | 0.691 | 0.717 |
| drop | [5,7)% | 3476 | 2482 | 0.714 | 0.699 | 0.729 |
| drop | >=7% | 1998 | 1660 | 0.831 | 0.814 | 0.847 |
| idiosyncratic | yes | 2290 | 1738 | 0.759 | 0.741 | 0.776 |
| idiosyncratic | no | 7675 | 5573 | 0.726 | 0.716 | 0.736 |
| idiosyncratic | unknown | 135 | 88 | 0.652 | 0.568 | 0.727 |
| r2_full | Q1 | 2528 | 1836 | 0.726 | 0.709 | 0.743 |
| r2_full | Q2 | 2523 | 1827 | 0.724 | 0.706 | 0.741 |
| r2_full | Q3 | 2525 | 1790 | 0.709 | 0.691 | 0.726 |
| r2_full | Q4 | 2524 | 1946 | 0.771 | 0.754 | 0.787 |
| r2_expanding | n/a | 128 | 85 | 0.664 | 0.579 | 0.740 |
| r2_expanding | Q1 | 2605 | 1893 | 0.727 | 0.709 | 0.743 |
| r2_expanding | Q2 | 2338 | 1716 | 0.734 | 0.716 | 0.751 |
| r2_expanding | Q3 | 2271 | 1581 | 0.696 | 0.677 | 0.715 |
| r2_expanding | Q4 | 2758 | 2124 | 0.770 | 0.754 | 0.785 |
| slope_full | Q1 | 2529 | 1658 | 0.656 | 0.637 | 0.674 |
| slope_full | Q2 | 2523 | 1857 | 0.736 | 0.718 | 0.753 |
| slope_full | Q3 | 2523 | 1904 | 0.755 | 0.737 | 0.771 |
| slope_full | Q4 | 2525 | 1980 | 0.784 | 0.768 | 0.800 |
| slope_expanding | n/a | 128 | 85 | 0.664 | 0.579 | 0.740 |
| slope_expanding | Q1 | 3423 | 2343 | 0.684 | 0.669 | 0.700 |
| slope_expanding | Q2 | 2249 | 1636 | 0.727 | 0.709 | 0.745 |
| slope_expanding | Q3 | 1998 | 1512 | 0.757 | 0.737 | 0.775 |
| slope_expanding | Q4 | 2302 | 1823 | 0.792 | 0.775 | 0.808 |
| sector | bond | 66 | 40 | 0.606 | 0.485 | 0.715 |
| sector | broad | 4538 | 3267 | 0.720 | 0.707 | 0.733 |
| sector | communication_services | 48 | 39 | 0.812 | 0.681 | 0.898 |
| sector | consumer_discretionary | 173 | 130 | 0.751 | 0.682 | 0.810 |
| sector | consumer_staples | 60 | 39 | 0.650 | 0.524 | 0.758 |
| sector | corporate_bond | 139 | 98 | 0.705 | 0.625 | 0.775 |
| sector | defense | 114 | 77 | 0.675 | 0.585 | 0.754 |
| sector | emerging_markets | 633 | 517 | 0.817 | 0.785 | 0.845 |
| sector | energy | 435 | 325 | 0.747 | 0.704 | 0.786 |
| sector | financials | 383 | 266 | 0.695 | 0.647 | 0.739 |
| sector | government | 41 | 28 | 0.683 | 0.530 | 0.804 |
| sector | healthcare | 358 | 255 | 0.712 | 0.663 | 0.757 |
| sector | high_yield | 22* | 13 | 0.591 | 0.387 | 0.767 |
| sector | industrials | 290 | 222 | 0.766 | 0.713 | 0.811 |
| sector | inflation_linked | 14* | 11 | 0.786 | 0.524 | 0.924 |
| sector | materials | 388 | 276 | 0.711 | 0.664 | 0.754 |
| sector | real_estate | 251 | 156 | 0.622 | 0.560 | 0.679 |
| sector | semiconductors | 364 | 283 | 0.777 | 0.732 | 0.817 |
| sector | small_cap | 446 | 344 | 0.771 | 0.730 | 0.808 |
| sector | technology | 1029 | 804 | 0.781 | 0.755 | 0.806 |
| sector | thematic | 192 | 138 | 0.719 | 0.651 | 0.778 |
| sector | utilities | 116 | 71 | 0.612 | 0.521 | 0.696 |
| asset_class | bond | 282 | 190 | 0.674 | 0.617 | 0.726 |
| asset_class | equity | 9818 | 7209 | 0.734 | 0.725 | 0.743 |
| declustered | overall | 5869 | 4267 | 0.727 | 0.715 | 0.738 |

### Sensibilità

FX costante (ultimo tasso, c = 1 €, filtro `tutti`, L1) contro FX point-in-time:

| policy | fx | n | mean_r | ev_eur | pct_r_ge_05 |
|---|---|---|---|---|---|
| P0|H20 | history | 10100 | 0.001% | -0.010 | 52.72% |
| P0|H20 | constant | 10097 | 0.002% | 0.003 | 52.73% |
| P_scalp|x0.5|H20 | history | 10100 | -0.478% | -3.222 | 82.89% |
| P_scalp|x0.5|H20 | constant | 10097 | -0.479% | -3.235 | 82.89% |
| P_scalp|x1|H20 | history | 10100 | -0.352% | -2.371 | 78.04% |
| P_scalp|x1|H20 | constant | 10097 | -0.352% | -2.377 | 78.04% |
| P1|a0.5|f0|H20 | history | 10100 | -0.225% | -1.524 | 36.04% |
| P1|a0.5|f0|H20 | constant | 10097 | -0.224% | -1.530 | 36.04% |
| P2|a0.5|step0.5|A|close|H15 | history | 10100 | -0.185% | -1.245 | 43.89% |
| P2|a0.5|step0.5|A|close|H15 | constant | 10097 | -0.185% | -1.260 | 43.88% |
| P3|a0.5|trail0.75|H15 | history | 10100 | -0.172% | -1.165 | 44.06% |
| P3|a0.5|trail0.75|H15 | constant | 10097 | -0.173% | -1.182 | 44.05% |

Dividendi accreditati all'uscita (`r div`) e conversione FX alla data di uscita (`EV € FX uscita`) per le prime 5 policy per EV € di ciascun filtro (L1, 1 €, 10 bp):

Filtro `tutti`:

| policy | N | r medio | r div | EV € | EV € FX uscita | timeout su barra mancante |
|---|---|---|---|---|---|---|
| P0|H20 | 6917 | 0.105% | 0.148% | 0.660 | 1.608 | 1 |
| P3|a1|trail1.5|H20 | 7443 | 0.068% | 0.116% | 0.439 | 0.855 | 3 |
| P2|a1|step1|A|close|H20 | 7458 | 0.062% | 0.108% | 0.401 | 0.770 | 2 |
| P3|a1|trail1|H20 | 7488 | 0.052% | 0.092% | 0.337 | 0.536 | 1 |
| P3|a1|trail0.75|H20 | 7502 | 0.020% | 0.058% | 0.120 | 0.251 | 1 |

Filtro `idiosincratici`:

| policy | N | r medio | r div | EV € | EV € FX uscita | timeout su barra mancante |
|---|---|---|---|---|---|---|
| P3|a0.5|trail1.5|H20 | 1917 | 0.511% | 0.568% | 3.438 | 3.718 | 1 |
| P3|a0.5|trail1.5|H15 | 1918 | 0.511% | 0.564% | 3.430 | 3.775 | 0 |
| P2|a1|step1|A|intraday_low|H20 | 1923 | 0.491% | 0.543% | 3.313 | 3.784 | 0 |
| P3|a1|trail1.5|H15 | 1910 | 0.488% | 0.543% | 3.278 | 3.639 | 0 |
| P3|a0.5|trail1|H20 | 1928 | 0.481% | 0.527% | 3.254 | 3.542 | 1 |

## 3. Lettura descrittiva

Solo descrizione dei numeri sopra; nessun verdetto e nessuna indicazione operativa. Tutte le cifre sono in-sample, su un
universo con survivorship bias, e ogni «prime 5» è il massimo su 86 configurazioni per filtro e costo (più dei 6.498
trial totali): i valori massimi sono distorti verso l'alto per costruzione.

**Parte 1 — raggiungibilità.** Su tutti i 10.100 segnali operabili (c = 1 €, 10 bp), la soglia netta +0,5 % è toccata
dall'High prima dello stop −3 % sulla chiusura nel 63,4 % [62,5; 64,4] dei casi entro 1 seduta, 73,5 % entro 2, 77,5 %
entro 3, 80,7 % entro 5, 82,7 % entro 10 (base Close: 37,7 %, 52,2 %, 60,5 %, 67,4 %, 71,9 %); per +1,0 % netto, base
High: 49,4 %, 62,9 %, 68,5 %, 73,3 %, 77,3 %. Per i soli idiosincratici (N = 2.290) a h = 5: 84,0 % [82,4; 85,4] per +0,5 %
e 75,9 % [74,1; 77,6] per +1,0 %. Gli IC sono Wilson e trattano i segnali come indipendenti: sono stretti rispetto
alla dipendenza reale fra segnali della stessa data. Celle con p ≥ 0,90 a +0,5 %: 96 su 3.120, di cui 48 con N ≥ 30;
celle con p ≥ 0,75 a +1,0 %: 482 su 3.120, di cui 382 con N ≥ 30. «Raggiungere» una soglia non è «uscire in quella
soglia»: la frequenza di raggiungimento ignora la distribuzione delle uscite perdenti (vedi `P_scalp`).

**Parte 2 — policy.** `P_scalp(x)` ha r ≥ x nell'85 % (x = 0,5 %) e 80 % (x = 1,0 %) dei trade L1 (filtro `tutti`,
1 €, 10 bp) ma EV netto negativo a 1 € e a 3 € in tutte e quattro le combinazioni filtro × x (a 1 €: −2,5; −1,8; −1,5;
−1,2 €; a 3 €: da −5,4 a −4,6 € per trade su 700 €); a 0 € l'EV è −1,2 e −0,6 € per x = 0,5 % e +0,09 e +0,55 € per
x = 1,0 % (`tutti`, idiosincratici): le uscite perdenti (stop −3 % sulla chiusura, con gap fino a −29 % in marzo 2020)
pesano più dei 0,5–1,0 % guadagnati. `P0` ha EV +0,66 € per trade a 1 € (N = 6.917, r medio +0,105 %, mediano +2,52 %,
frequenza r ≥ 0,5 % 53,5 %, PF 1,04), +2,66 € a 0 €. Le policy P1/P2/P3 hanno, a 1 €, 51 su 86 configurazioni L1 con EV
medio positivo (N ≥ 30) e a 0 € 84 su 86; **a 3 € nessuna configurazione ha EV positivo, né a L1 né a L2 (0/86)**. A 1 €, il
massimo EV L1 è +3,44 € per trade (`P3|a0,5|trail1,5|H20`, filtro idiosincratici, N = 1.917, r medio +0,511 %,
frequenza r ≥ 0,5 % 44,2 %, mediano −0,09 %: la distribuzione è asimmetrica, pochi trade grandi); nel filtro `tutti`
il massimo L1 è `P0` (+0,66 €).

**Confronto con `P_scalp`.** Nel filtro `tutti`, nessuno dei 82 confronti appaiati L1 (1 €) ha l'IC 95 % della
differenza di EV per trade che esclude 0 (differenza puntuale +0,5…+3,3 € per trade); nel filtro idiosincratici l'IC
esclude 0 (lo > 0) in 76 su 82 (differenza puntuale +1,5…+5,1 € per trade). In entrambi i filtri la frequenza di r ≥ x
è più bassa di 21–53 punti percentuali rispetto a `P_scalp(x)`. A L2 (portafoglio a un posto,
700 € fissi) la differenza mensile media rispetto a `P_scalp` ha IC bootstrap per mese con estremo inferiore > 0 in 82 su 82 confronti
(1 €), perché `P_scalp` è negativo; 82 confronti per filtro, non corretti per molteplicità.

**Stabilità.** Nel filtro `tutti` nessuna delle 43 policy ha EV L1 positivo in entrambe le metà cronologiche (confine
2020-03-10): metà 1 negativa (−5,6 € per `P0`), metà 2 positiva (+6,2 € per `P0`); 41 su 43 positive nella seconda
metà, 0 nella prima. Nel filtro idiosincratici 41 su 43 hanno EV positivo in entrambe le metà (es. `P3|a0,5|trail1,5|H20`:
+3,58 € e +3,37 €); il campione idiosincratico della prima metà è più piccolo (≈ 614 contro ≈ 1.303 trade); non è stato analizzato
il perché.

**L2 (700 € fissi, un posto).** Tutte le policy fanno 1,2–2,3 trade/mese (mediana 1,5; 228–507 trade totali per le
policy con N ≥ 30 a 1 €: da 228 a 507); i segnali saltati per slot occupato sono ≈ 9.800 su 10.100 per `P0`. Il drawdown massimo sequenziale
in € (somma cumulata dei P&L, senza ricomporre il capitale) è 395 € (56 % di 700 €) per `P2|a1|step0,5|B|close|H20`, 523 €
(75 %) per `P0`, 1.262 € (180 %) per `P_scalp(0,5 %)` (che nei 18 anni perde in totale 1.258 € a 1 €).

**Sensibilità.** FX costante (ultimo tasso) invece del point-in-time all'ingresso: variazioni di EV ≤ 0,02 € per
trade sulle sei policy confrontate. **Conversione FX alla data di uscita** (invece che al tasso di `t0`): lo scarto di
EV per trade (L1, ambito intero) va da +0,03 a +0,95 € (media +0,38 €, tutte e 258 le configurazioni con scarto
positivo), cioè è dello stesso ordine di grandezza dell'EV delle policy migliori (0,4–3,4 €); sull'insieme di tutti i 10.100
segnali (senza R9) lo scarto per `P0` è −0,01 € e sui 3.183 segnali scartati da R9 è −2,1 €: lo scarto dipende da
quali segnali sono trattenuti (segnali raggruppati nel tempo, ripartizione per anno non analizzata), non è stato
verificato che sia una deriva sistematica del cambio né che sia rumore.
L'accredito dei dividendi sposta il rendimento medio al più di +0,06 punti percentuali (≈ 0,44 € su 700 €).
Il rischio di cambio durante la detenzione **non è nei numeri principali** e non è trascurabile a questa scala.

**Cosa non è in questi numeri.** Nessuna correzione per molteplicità; nessun hold-out (i dati dal 2026-08-01 non sono
stati letti); nessuna stima di slippage oltre i 10 bp dichiarati; il prezzo di ingresso è la chiusura di `t0`, non il
prezzo pre-close live; l'ordine intrabarra è ignoto (stop prevale); le policy P1/P2/P3 non sono pre-registrate come
ipotesi di direzione: sono il minimo di un campo di 43.
