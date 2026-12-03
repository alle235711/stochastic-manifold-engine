# ETF — livelli di uscita "peak recovery": mappa esplorativa

**Etichetta: esplorazione in-sample pre-registrazione.** Questa pagina descrive una mappa, non un test: nessuna
riga "passa" o "non passa", e nessuna configurazione è promossa. Tutti i numeri vengono da pannelli già letti da due
studi precedenti (etf_rebound, etf_hitting_time, entrambi nulli). Niente è stato letto dal 2026-08-01 in poi.

- Codice: `backend/etf_scanner/explore_rebound_drivers.py` (+ `hitting.double_barrier`), test
  `backend/tests/test_etf_scanner_explore.py`, `test_etf_scanner_barrier.py`.
- Registro: `docs/research/etf_peak_recovery/registry.jsonl` (catena di hash `research.registry`):
  - riga 1 `etf_peak_recovery.plan` `5da48c35bc02…` (commit `4d9c4e6`): griglia, hash del codice e dei pannelli, K = 1728.
    È stata pushata prima del calcolo;
  - riga 2 `etf_peak_recovery.map` `d880f94b5fed…` (commit `8af8476`): sha256 dei file di risultato.
- Risultati: `docs/research/etf_peak_recovery/results/`:
  - `grid.csv`: le 1728 righe complete;
  - `per_year.csv`;
  - `trades_base.csv`: le operazioni della configurazione base;
  - `summary.json`.

  Le tabelle qui sotto sono generate da `make_tables.py`, che legge solo `results/`.
- Riproduzione: dopo la mappa il catalogo e `universe.py` sono cambiati (commit `25722a2`, ampliamento
  dell'universo). Gli sha256 della riga 1 si verificano sul commit `f106ce3`; su un commit successivo `run` si
  rifiuta (codice cambiato), come previsto. La mappa copre solo i listing dei pannelli congelati `etf_rebound_v1`:
  i settori aggiunti dopo (difesa, small cap, mercati emergenti, ITA/XBI/KRE/XOP/IJR/VWO/FXI/IGV) **non** sono
  in questa esplorazione.

## 0. In breve

### Livelli e regola base

- **Livelli.**
  - $P_{tp} = P_{peak}\,(1-0{,}005)$ e $P_{sl} = P_{entry}\,(1-0{,}01)$. Esempio: picco 100 e ingresso 96 danno
    TP 99,50 (+3,65 %) e SL 95,04.
  - Dopo un calo ≥ 4 % il guadagno atteso fino al TP è in media del +5,5 % (UCITS) e del +5,8 % (US).
- **Regola base** (k = 3, stop intrabar 1 %, TP al picco −0,5 %, H = 20 sedute, nessun filtro):

  | | UCITS | US |
  |---|---|---|
  | TP raggiunto | 24,8 % | 20,4 % |
  | Stop | 73,7 % | 78,7 % |
  | Rendimento lordo medio | +0,19 % [−0,11; +0,51] | +0,02 % [−0,25; +0,31] |
  | Netto 10 pb | +0,09 % | −0,08 % |
  | Netto 50 pb | −0,31 % | −0,48 % |

  - Lo stop all'1 % scatta in tre operazioni su quattro, di solito nei primi giorni: dopo un calo del 4 % la volatilità
    giornaliera dell'ETF è dello stesso ordine dello stop.
  - Quando il TP arriva, arriva presto (mediana 3–4 sedute).

### I driver della mappa

Confronti a parità degli altri parametri, sulle 1728 righe.

- **Dimensione dello stop (il driver principale).**
  - Passare dall'1 % al 3 % migliora il lordo nel 95 % dei confronti (mediana +0,31 punti).
  - Con k = 3, H = 20, stop intrabar al 3 %:
    - UCITS: TP 42 %, lordo +0,67 % [+0,23; +1,14], netto 50 pb +0,17 %;
    - US: lordo +0,38 % [−0,04; +0,83].
- **Stop sulla chiusura vs intrabar.**
  - Lo stop valutato sulla chiusura (vendita in chiusura se Close ≤ P_sl) è migliore nell'89 % dei confronti
    (mediana +0,15 punti).
  - Il motivo: ignora i minimi intraday che poi rientrano.
  - Il prezzo da pagare: l'uscita a volte avviene sotto P_sl (rischio di gap).
- **Distanza dal picco.** TP al picco −1 % invece di −0,5 %: più TP raggiunti, ma il lordo peggiora nell'88 % dei
  confronti (mediana −0,05 punti).
- **Filtri.**
  - **idiosyncratic** (mercato largo non in calo ≥ 2 % sulla stessa finestra): migliore di "all" nell'88 % dei
    confronti (mediana +0,32 punti). Le righe migliori della mappa sono tutte qui o in sma200_above US (tabella F).
  - **scanner** (trend regolare a t−k + chiusura nel quarto basso del range, cioè la definizione dello scanner live):
    non aiuta. È migliore di "all" solo nel 40 % dei confronti, e riduce gli eventi a ~330 UCITS e ~190 US in 18 anni.
  - **SMA200:** l'esito è misto e di segno opposto tra UCITS e US.
- **Orizzonte.**
  - Con lo stop all'1 % quasi tutto si risolve entro 20 sedute (scaduti < 2 %).
  - Con lo stop al 3 % il 4–11 % delle posizioni è ancora aperto a 20 sedute.
  - Passare da 20 a 40 sedute cambia poco.
- **Ambiguità (stesso bar).**
  - I bar che toccano sia TP sia SL sono rari: al massimo l'1,4 % delle operazioni di una riga.
  - Tra lettura conservativa e ottimistica ci sono al massimo +0,09 punti.

### Riferimento e molteplicità

- **Riferimento "hold".** Tenere le stesse posizioni per H sedute senza livelli rende +2,0…+2,7 % a H = 20. Il drift
  incondizionato degli stessi ETF a 20 sedute è +0,97 % (UCITS) e +0,87 % (US).
  - In-sample, il rendimento lordo con i livelli è sotto l'hold nel 95 % delle righe: la cattura è limitata dallo stop
    stretto.
  - L'hold ha code pesanti: il 5 % migliore delle operazioni base fa il 50 % (UCITS) e il 58 % (US) della somma (calcolo
    post hoc su `trades_base.csv`). Non è un risultato e non ha intervalli.
- **Molteplicità.**
  - Le 1728 righe si sommano alle 87 di etf_rebound e alle 20 di etf_hitting_time, per un totale di **K = 1835** sugli
    stessi pannelli.
  - 481 righe hanno l'estremo inferiore dell'IC > 0 e 426 hanno il netto a 50 pb > 0. Le righe però sono fortemente
    dipendenti (stessi eventi), e le migliori sono state scelte guardando: sono **candidati** per una pre-registrazione,
    non risultati.

## 1. Domanda e definizioni

Dopo un calo $dd_k \ge 4\,\%$ dal massimo locale delle k sedute prima di $t_0$, come si comportano TP e SL a
seconda del parametro? I parametri esplorati sono:

- popolazione (35 UCITS negoziabili e 10 benchmark USA del pannello congelato);
- k ∈ {2, 3, 5};
- modalità di stop (intrabar | chiusura);
- stop 1,0 / 1,5 / 2,0 / 3,0 %;
- distanza dal picco 0,5 / 1,0 %;
- filtro (all, scanner, sma200_above, sma200_below, systemic, idiosyncratic);
- H ∈ {10, 20, 40}.

Totale: 2 × 3 × 2 × 4 × 2 × 6 × 3 = 1728 righe.

- **Picco.** $P_{peak} = ref_k(t_0)$ = massimo delle k chiusure prima di $t_0$, corrette per i dividendi
  (`signals.reference_high`): è lo stesso picco dello scanner live.
- **Ingresso.** Chiusura grezza di $t_0$, usata come proxy del prezzo pre-close (§5).
- **Uscite** (`hitting.double_barrier`, sui bar $t_0+1 … t_0+H$):
  - **Gap in apertura.** Un'apertura valida ≥ P_tp chiude al prezzo di apertura (TP), così come un'apertura ≤ P_sl
    (SL, solo con lo stop intrabar).
  - **Bar che tocca entrambi i livelli** con lo stop intrabar. La lettura **conservativa** è SL a P_sl; quella
    **ottimistica** (colonna separata) è TP a P_tp.
  - **Stop sulla chiusura.** Il TP è a riposo durante la seduta, quindi viene prima; lo stop scatta se Close ≤ P_sl
    ed esce alla chiusura.
  - **Bar non valido prima dell'uscita.** La posizione è censurata, contata e mai stimata.
  - **Nessuna uscita entro H.** Valutazione mark-to-market alla chiusura di $t_0+H$, con i dividendi incassati.
- **Operazioni.** Per listing e configurazione, una posizione alla volta. Un nuovo ingresso è ammesso solo in una
  seduta successiva all'uscita; una posizione scaduta o censurata blocca fino a $t_0+H$.
- **Filtri.**
  - **scanner:** trend regolare a 12 mesi a $t_0-k$ (`signals.is_regular_trend`) e posizione nel range giornaliero
    ≤ 0,25.
  - **sma200:** chiusura rettificata contro la sua media a 200 sedute a $t_0-k$, cioè il regime prima del calo.
  - **systemic / idiosyncratic:** mediana del $dd_k$ dei listing azionari "broad" dell'universo nella stessa data,
    con almeno 5 valori: ≥ 2 % è systemic, altrimenti idiosyncratic.
- **Costi.** 10 e 50 pb per andata e ritorno, sottratti a ogni operazione.
- **Metriche.**
  - profit factor = somma dei guadagni / somma delle perdite;
  - expectancy = rendimento medio netto per operazione;
  - IC 90 % = bootstrap a cluster per mese di $t_0$ (B = 2000).

## 2. Dati e protocollo

- **Dati.** Pannelli `quantdesk-data/etf_rebound_v1`. Lo sha256 viene verificato prima della lettura; si applica il
  data-quality guard (bar piatti o a volume zero oscurati, coerenza tra listing dello stesso ISIN).
- **Finestra.** $t_0$ dal 2008-01-02 all'ultima seduta per cui $t_0+40 \le$ 2026-07-31 sul calendario della venue.
  L'ultimo $t_0$ è il 2026-06-05 e l'ultima uscita il 2026-07-31; il controllo passa per
  `research.holdout_guard` e `HoldoutViolation`.
- **Ordine delle operazioni.**
  1. Codice testato su pannelli sintetici.
  2. Commit.
  3. Riga di piano (griglia + hash) committata e pushata.
  4. Un solo `run`, rifiutato se gli hash cambiano o se la riga 2 esiste già.
- **Nota di trasparenza.** Prima della riga 1 i pannelli sono stati aperti una volta, solo per elencare colonne e
  numero di serie; nessuna statistica di questa mappa è stata calcolata prima della riga 1.
- **Governance.**
  - La mappa non riapre filoni chiusi: il trigger è un calo di prezzo su ETF diversificati, non una notizia.
  - Non tocca Track A, i file congelati di `sme-frozen-protocol` né `auto_screener.py`.
  - Promuovere una configurazione richiede, in quest'ordine: una nuova pre-registrazione, la conferma a colpo unico
    su dati dal 2026-08-01 e l'audit di un secondo modello.

## 3. Lettura delle tabelle

- **Colonne.**
  - n = operazioni (censurate incluse);
  - TP / SL / scaduti % = quote sulle operazioni valutabili;
  - "gg→TP" = mediana delle sedute fino al TP;
  - "lordo" = rendimento medio conservativo per operazione, dividendi inclusi;
  - "hold H" = rendimento medio delle stesse operazioni tenute fino a $t_0+H$ senza livelli.
- **Valori.** Sono in %, tranne n, PF e le sedute.
- **Drift incondizionato** (media dei rendimenti a H sedute su tutte le sedute valide della finestra):

  | | H = 10 | H = 20 | H = 40 |
  |---|---|---|---|
  | UCITS | +0,48 % | +0,97 % | +1,92 % |
  | US | +0,43 % | +0,87 % | +1,72 % |

### A. Regola base, UCITS (filtro all, SL 1 %, TP picco −0,5 %)

| k | stop | H | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H | ambigui % | lordo ottim. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | close | 10 | 1539 | 31.5 | 59.7 | 8.9 | 3 | +0.22 | [-0.18; +0.71] | +0.12 | -0.28 | 1.14 | +1.08 | 0.00 | +0.22 |
| 2 | close | 20 | 1524 | 35.8 | 62.0 | 2.2 | 4 | +0.25 | [-0.17; +0.74] | +0.15 | -0.25 | 1.15 | +2.72 | 0.00 | +0.25 |
| 2 | close | 40 | 1505 | 37.0 | 62.9 | 0.1 | 4 | +0.25 | [-0.18; +0.74] | +0.15 | -0.25 | 1.14 | +5.37 | 0.00 | +0.25 |
| 2 | intrabar | 10 | 1584 | 21.8 | 74.0 | 4.2 | 3 | -0.01 | [-0.33; +0.37] | -0.11 | -0.51 | 0.99 | +0.97 | 0.13 | -0.00 |
| 2 | intrabar | 20 | 1577 | 24.1 | 75.0 | 0.9 | 3 | +0.01 | [-0.31; +0.39] | -0.09 | -0.49 | 1.01 | +2.60 | 0.13 | +0.02 |
| 2 | intrabar | 40 | 1567 | 24.4 | 75.6 | 0.0 | 3 | +0.00 | [-0.32; +0.37] | -0.10 | -0.50 | 1.00 | +5.30 | 0.13 | +0.01 |
| 3 | close | 10 | 2311 | 30.3 | 59.3 | 10.3 | 4 | +0.31 | [-0.09; +0.75] | +0.21 | -0.19 | 1.20 | +1.07 | 0.00 | +0.31 |
| 3 | close | 20 | 2279 | 35.1 | 61.6 | 3.3 | 5 | +0.35 | [-0.07; +0.77] | +0.25 | -0.15 | 1.22 | +2.24 | 0.00 | +0.35 |
| 3 | close | 40 | 2245 | 37.2 | 62.6 | 0.2 | 5 | +0.37 | [-0.03; +0.82] | +0.27 | -0.13 | 1.23 | +4.60 | 0.00 | +0.37 |
| 3 | intrabar | 10 | 2441 | 22.4 | 72.5 | 5.0 | 4 | +0.17 | [-0.11; +0.50] | +0.07 | -0.33 | 1.16 | +1.09 | 0.04 | +0.18 |
| 3 | intrabar | 20 | 2416 | 24.8 | 73.7 | 1.5 | 4 | +0.19 | [-0.11; +0.51] | +0.09 | -0.31 | 1.17 | +2.30 | 0.04 | +0.19 |
| 3 | intrabar | 40 | 2394 | 25.7 | 74.2 | 0.2 | 4 | +0.20 | [-0.09; +0.52] | +0.10 | -0.30 | 1.17 | +4.74 | 0.04 | +0.20 |
| 5 | close | 10 | 3406 | 26.0 | 59.8 | 14.3 | 5 | +0.32 | [-0.05; +0.68] | +0.22 | -0.18 | 1.22 | +1.15 | 0.00 | +0.32 |
| 5 | close | 20 | 3319 | 32.2 | 63.4 | 4.3 | 6 | +0.34 | [-0.04; +0.71] | +0.24 | -0.16 | 1.22 | +2.15 | 0.00 | +0.34 |
| 5 | close | 40 | 3252 | 34.8 | 64.8 | 0.4 | 6 | +0.35 | [-0.01; +0.74] | +0.25 | -0.15 | 1.23 | +4.14 | 0.00 | +0.35 |
| 5 | intrabar | 10 | 3764 | 19.8 | 72.6 | 7.7 | 4 | +0.23 | [-0.01; +0.49] | +0.13 | -0.27 | 1.22 | +1.14 | 0.00 | +0.23 |
| 5 | intrabar | 20 | 3704 | 23.5 | 74.5 | 2.0 | 5 | +0.25 | [+0.01; +0.51] | +0.15 | -0.25 | 1.24 | +2.24 | 0.00 | +0.25 |
| 5 | intrabar | 40 | 3650 | 24.5 | 75.3 | 0.2 | 5 | +0.25 | [-0.00; +0.51] | +0.15 | -0.25 | 1.23 | +4.23 | 0.00 | +0.25 |

### B. Stop e distanza dal picco, UCITS (k = 3, H = 20, filtro all)

| stop | TP gap | SL | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H | guad. atteso |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| close | 0.5 | 1.0 | 2279 | 35.1 | 61.6 | 3.3 | 5 | +0.35 | [-0.07; +0.77] | +0.25 | -0.15 | 1.22 | +2.24 | +5.52 |
| close | 0.5 | 1.5 | 2203 | 38.6 | 56.5 | 4.9 | 5 | +0.45 | [+0.00; +0.98] | +0.35 | -0.05 | 1.26 | +2.24 | +5.54 |
| close | 0.5 | 2.0 | 2113 | 43.0 | 50.0 | 7.1 | 5 | +0.66 | [+0.17; +1.20] | +0.56 | +0.16 | 1.37 | +2.33 | +5.53 |
| close | 0.5 | 3.0 | 1951 | 48.0 | 41.4 | 10.6 | 6 | +0.83 | [+0.23; +1.51] | +0.73 | +0.33 | 1.43 | +2.38 | +5.53 |
| close | 1.0 | 1.0 | 2291 | 37.5 | 60.4 | 2.0 | 4 | +0.25 | [-0.16; +0.66] | +0.15 | -0.25 | 1.16 | +2.25 | +4.98 |
| close | 1.0 | 1.5 | 2215 | 41.4 | 55.2 | 3.3 | 4 | +0.35 | [-0.08; +0.86] | +0.25 | -0.15 | 1.20 | +2.26 | +4.99 |
| close | 1.0 | 2.0 | 2138 | 46.4 | 48.5 | 5.1 | 5 | +0.57 | [+0.10; +1.08] | +0.47 | +0.07 | 1.33 | +2.39 | +4.99 |
| close | 1.0 | 3.0 | 1979 | 51.8 | 40.0 | 8.2 | 5 | +0.74 | [+0.16; +1.37] | +0.64 | +0.24 | 1.39 | +2.44 | +4.98 |
| intrabar | 0.5 | 1.0 | 2416 | 24.8 | 73.7 | 1.5 | 4 | +0.19 | [-0.11; +0.51] | +0.09 | -0.31 | 1.17 | +2.30 | +5.49 |
| intrabar | 0.5 | 1.5 | 2336 | 29.4 | 67.8 | 2.8 | 4 | +0.26 | [-0.09; +0.62] | +0.16 | -0.24 | 1.19 | +2.26 | +5.50 |
| intrabar | 0.5 | 2.0 | 2250 | 33.9 | 62.1 | 4.0 | 5 | +0.36 | [-0.03; +0.76] | +0.26 | -0.14 | 1.24 | +2.36 | +5.51 |
| intrabar | 0.5 | 3.0 | 2106 | 42.3 | 50.7 | 7.0 | 5 | +0.67 | [+0.23; +1.14] | +0.57 | +0.17 | 1.39 | +2.39 | +5.51 |
| intrabar | 1.0 | 1.0 | 2425 | 26.6 | 72.5 | 0.9 | 3 | +0.13 | [-0.17; +0.43] | +0.03 | -0.37 | 1.12 | +2.32 | +4.95 |
| intrabar | 1.0 | 1.5 | 2345 | 31.7 | 66.6 | 1.6 | 4 | +0.19 | [-0.15; +0.53] | +0.09 | -0.31 | 1.14 | +2.27 | +4.96 |
| intrabar | 1.0 | 2.0 | 2257 | 36.4 | 60.9 | 2.7 | 4 | +0.27 | [-0.10; +0.66] | +0.17 | -0.23 | 1.18 | +2.35 | +4.97 |
| intrabar | 1.0 | 3.0 | 2124 | 45.3 | 49.5 | 5.2 | 5 | +0.56 | [+0.14; +1.01] | +0.46 | +0.06 | 1.34 | +2.44 | +4.97 |

### C. Filtri di regime, UCITS (k = 3, H = 20, TP picco −0,5 %)

| SL | stop | filtro | mesi | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1.0 | close | all | 166 | 2279 | 35.1 | 61.6 | 3.3 | 5 | +0.35 | [-0.07; +0.77] | +0.25 | -0.15 | 1.22 | +2.24 |
| 1.0 | close | idiosyncratic | 122 | 523 | 39.2 | 57.9 | 2.9 | 4 | +0.64 | [+0.26; +1.02] | +0.54 | +0.14 | 1.48 | +3.33 |
| 1.0 | close | scanner | 67 | 326 | 37.5 | 59.7 | 2.8 | 5 | +0.34 | [-0.61; +1.28] | +0.24 | -0.16 | 1.21 | +0.83 |
| 1.0 | close | sma200_above | 123 | 847 | 35.2 | 59.9 | 4.9 | 6 | +0.44 | [-0.13; +1.05] | +0.34 | -0.06 | 1.30 | +0.67 |
| 1.0 | close | sma200_below | 80 | 791 | 36.7 | 61.7 | 1.6 | 4 | +0.23 | [-0.39; +0.95] | +0.13 | -0.27 | 1.13 | +3.69 |
| 1.0 | close | systemic | 123 | 1902 | 34.1 | 62.6 | 3.3 | 5 | +0.29 | [-0.18; +0.82] | +0.19 | -0.21 | 1.17 | +2.14 |
| 1.0 | intrabar | all | 166 | 2416 | 24.8 | 73.7 | 1.5 | 4 | +0.19 | [-0.11; +0.51] | +0.09 | -0.31 | 1.17 | +2.30 |
| 1.0 | intrabar | idiosyncratic | 122 | 536 | 30.6 | 68.1 | 1.3 | 3 | +0.60 | [+0.35; +0.85] | +0.50 | +0.10 | 1.68 | +3.30 |
| 1.0 | intrabar | scanner | 67 | 333 | 27.5 | 70.6 | 1.8 | 4 | +0.30 | [-0.47; +1.07] | +0.20 | -0.20 | 1.25 | +0.97 |
| 1.0 | intrabar | sma200_above | 123 | 881 | 25.5 | 72.7 | 1.8 | 5 | +0.27 | [-0.14; +0.70] | +0.17 | -0.23 | 1.26 | +0.73 |
| 1.0 | intrabar | sma200_below | 80 | 846 | 25.8 | 73.3 | 0.8 | 3 | +0.17 | [-0.22; +0.65] | +0.07 | -0.33 | 1.14 | +3.85 |
| 1.0 | intrabar | systemic | 123 | 2015 | 23.3 | 75.2 | 1.6 | 4 | +0.09 | [-0.24; +0.46] | -0.01 | -0.41 | 1.08 | +2.09 |
| 3.0 | close | all | 163 | 1951 | 48.0 | 41.4 | 10.6 | 6 | +0.83 | [+0.23; +1.51] | +0.73 | +0.33 | 1.43 | +2.38 |
| 3.0 | close | idiosyncratic | 120 | 482 | 53.7 | 38.7 | 7.6 | 5 | +1.02 | [+0.49; +1.57] | +0.92 | +0.52 | 1.61 | +3.30 |
| 3.0 | close | scanner | 65 | 309 | 52.1 | 38.0 | 9.9 | 7 | +0.85 | [-0.41; +2.14] | +0.75 | +0.35 | 1.43 | +0.82 |
| 3.0 | close | sma200_above | 120 | 750 | 44.5 | 40.6 | 15.0 | 7 | +0.68 | [-0.09; +1.45] | +0.58 | +0.18 | 1.36 | +1.12 |
| 3.0 | close | sma200_below | 80 | 683 | 48.9 | 44.5 | 6.6 | 5 | +0.68 | [-0.26; +1.70] | +0.58 | +0.18 | 1.31 | +3.51 |
| 3.0 | close | systemic | 122 | 1650 | 46.6 | 42.7 | 10.7 | 6 | +0.75 | [+0.06; +1.49] | +0.65 | +0.25 | 1.37 | +2.22 |
| 3.0 | intrabar | all | 163 | 2106 | 42.3 | 50.7 | 7.0 | 5 | +0.67 | [+0.23; +1.14] | +0.57 | +0.17 | 1.39 | +2.39 |
| 3.0 | intrabar | idiosyncratic | 121 | 500 | 46.2 | 49.1 | 4.7 | 4 | +0.71 | [+0.27; +1.15] | +0.61 | +0.21 | 1.45 | +3.29 |
| 3.0 | intrabar | scanner | 66 | 317 | 42.1 | 50.8 | 7.1 | 7 | +0.48 | [-0.49; +1.43] | +0.38 | -0.02 | 1.27 | +0.69 |
| 3.0 | intrabar | sma200_above | 121 | 792 | 39.3 | 50.9 | 9.8 | 6 | +0.51 | [-0.07; +1.15] | +0.41 | +0.01 | 1.30 | +0.78 |
| 3.0 | intrabar | sma200_below | 80 | 739 | 45.2 | 51.1 | 3.7 | 4 | +0.75 | [+0.15; +1.50] | +0.65 | +0.25 | 1.41 | +3.86 |
| 3.0 | intrabar | systemic | 122 | 1784 | 41.0 | 52.0 | 7.0 | 6 | +0.60 | [+0.11; +1.13] | +0.50 | +0.10 | 1.34 | +2.17 |

### D. Orizzonte, UCITS (k = 3, filtro all, TP picco −0,5 %)

| SL | stop | H | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1.0 | close | 10 | 2311 | 30.3 | 59.3 | 10.3 | 4 | +0.31 | [-0.09; +0.75] | +0.21 | -0.19 | 1.20 | +1.07 |
| 1.0 | close | 20 | 2279 | 35.1 | 61.6 | 3.3 | 5 | +0.35 | [-0.07; +0.77] | +0.25 | -0.15 | 1.22 | +2.24 |
| 1.0 | close | 40 | 2245 | 37.2 | 62.6 | 0.2 | 5 | +0.37 | [-0.03; +0.82] | +0.27 | -0.13 | 1.23 | +4.60 |
| 1.0 | intrabar | 10 | 2441 | 22.4 | 72.5 | 5.0 | 4 | +0.17 | [-0.11; +0.50] | +0.07 | -0.33 | 1.16 | +1.09 |
| 1.0 | intrabar | 20 | 2416 | 24.8 | 73.7 | 1.5 | 4 | +0.19 | [-0.11; +0.51] | +0.09 | -0.31 | 1.17 | +2.30 |
| 1.0 | intrabar | 40 | 2394 | 25.7 | 74.2 | 0.2 | 4 | +0.20 | [-0.09; +0.52] | +0.10 | -0.30 | 1.17 | +4.74 |
| 3.0 | close | 10 | 2026 | 36.8 | 36.6 | 26.6 | 5 | +0.65 | [+0.09; +1.24] | +0.55 | +0.15 | 1.36 | +1.13 |
| 3.0 | close | 20 | 1951 | 48.0 | 41.4 | 10.6 | 6 | +0.83 | [+0.23; +1.51] | +0.73 | +0.33 | 1.43 | +2.38 |
| 3.0 | close | 40 | 1897 | 53.8 | 44.5 | 1.6 | 6 | +0.86 | [+0.25; +1.55] | +0.76 | +0.36 | 1.42 | +4.58 |
| 3.0 | intrabar | 10 | 2166 | 33.7 | 46.5 | 19.8 | 4 | +0.55 | [+0.16; +1.01] | +0.45 | +0.05 | 1.34 | +0.98 |
| 3.0 | intrabar | 20 | 2106 | 42.3 | 50.7 | 7.0 | 5 | +0.67 | [+0.23; +1.14] | +0.57 | +0.17 | 1.39 | +2.39 |
| 3.0 | intrabar | 40 | 2062 | 45.8 | 53.1 | 1.1 | 6 | +0.68 | [+0.23; +1.17] | +0.58 | +0.18 | 1.38 | +4.77 |

### A. Regola base, US (filtro all, SL 1 %, TP picco −0,5 %)

| k | stop | H | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H | ambigui % | lordo ottim. |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | close | 10 | 870 | 32.3 | 63.6 | 4.1 | 3 | +0.01 | [-0.49; +0.56] | -0.09 | -0.49 | 1.01 | +0.50 | 0.00 | +0.01 |
| 2 | close | 20 | 866 | 34.1 | 64.7 | 1.3 | 3 | +0.04 | [-0.47; +0.59] | -0.06 | -0.46 | 1.02 | +1.88 | 0.00 | +0.04 |
| 2 | close | 40 | 864 | 34.5 | 65.4 | 0.1 | 3 | +0.01 | [-0.52; +0.57] | -0.09 | -0.49 | 1.01 | +3.92 | 0.00 | +0.01 |
| 2 | intrabar | 10 | 921 | 17.9 | 80.9 | 1.2 | 2 | -0.24 | [-0.54; +0.07] | -0.34 | -0.74 | 0.81 | +0.50 | 0.76 | -0.19 |
| 2 | intrabar | 20 | 921 | 18.3 | 81.3 | 0.3 | 2 | -0.25 | [-0.55; +0.06] | -0.35 | -0.75 | 0.80 | +1.61 | 0.76 | -0.20 |
| 2 | intrabar | 40 | 920 | 18.4 | 81.6 | 0.0 | 2 | -0.26 | [-0.56; +0.05] | -0.36 | -0.76 | 0.79 | +3.56 | 0.76 | -0.21 |
| 3 | close | 10 | 1296 | 31.8 | 61.2 | 7.0 | 4 | +0.28 | [-0.12; +0.71] | +0.18 | -0.22 | 1.16 | +0.87 | 0.00 | +0.28 |
| 3 | close | 20 | 1289 | 35.2 | 62.7 | 2.1 | 4 | +0.35 | [-0.06; +0.78] | +0.25 | -0.15 | 1.20 | +2.25 | 0.00 | +0.35 |
| 3 | close | 40 | 1278 | 36.3 | 63.5 | 0.2 | 4 | +0.35 | [-0.06; +0.80] | +0.25 | -0.15 | 1.20 | +4.18 | 0.00 | +0.35 |
| 3 | intrabar | 10 | 1444 | 19.0 | 77.6 | 3.5 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.01 | +0.82 | 0.28 | +0.04 |
| 3 | intrabar | 20 | 1438 | 20.4 | 78.7 | 1.0 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.02 | +2.04 | 0.28 | +0.04 |
| 3 | intrabar | 40 | 1431 | 20.9 | 79.1 | 0.0 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.02 | +3.96 | 0.28 | +0.04 |
| 5 | close | 10 | 1852 | 26.5 | 62.9 | 10.6 | 4 | +0.23 | [-0.06; +0.55] | +0.13 | -0.27 | 1.14 | +0.75 | 0.00 | +0.23 |
| 5 | close | 20 | 1822 | 31.1 | 65.5 | 3.4 | 5 | +0.30 | [+0.01; +0.62] | +0.20 | -0.20 | 1.18 | +1.73 | 0.00 | +0.30 |
| 5 | close | 40 | 1805 | 32.9 | 66.5 | 0.7 | 5 | +0.31 | [+0.02; +0.63] | +0.21 | -0.19 | 1.18 | +3.35 | 0.00 | +0.31 |
| 5 | intrabar | 10 | 2144 | 18.1 | 76.3 | 5.7 | 4 | +0.17 | [-0.01; +0.36] | +0.07 | -0.33 | 1.16 | +0.76 | 0.14 | +0.18 |
| 5 | intrabar | 20 | 2128 | 20.4 | 77.9 | 1.7 | 4 | +0.19 | [+0.01; +0.38] | +0.09 | -0.31 | 1.17 | +1.73 | 0.14 | +0.20 |
| 5 | intrabar | 40 | 2116 | 21.2 | 78.6 | 0.2 | 4 | +0.18 | [+0.01; +0.37] | +0.08 | -0.32 | 1.17 | +3.43 | 0.14 | +0.19 |

### B. Stop e distanza dal picco, US (k = 3, H = 20, filtro all)

| stop | TP gap | SL | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H | guad. atteso |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| close | 0.5 | 1.0 | 1289 | 35.2 | 62.7 | 2.1 | 4 | +0.35 | [-0.06; +0.78] | +0.25 | -0.15 | 1.20 | +2.25 | +5.75 |
| close | 0.5 | 1.5 | 1241 | 38.3 | 58.9 | 2.8 | 4 | +0.31 | [-0.15; +0.82] | +0.21 | -0.19 | 1.16 | +2.26 | +5.74 |
| close | 0.5 | 2.0 | 1182 | 41.9 | 54.2 | 3.9 | 4 | +0.41 | [-0.09; +0.96] | +0.31 | -0.09 | 1.20 | +2.23 | +5.75 |
| close | 0.5 | 3.0 | 1096 | 46.9 | 45.8 | 7.3 | 5 | +0.67 | [+0.15; +1.23] | +0.57 | +0.17 | 1.31 | +2.06 | +5.76 |
| close | 1.0 | 1.0 | 1306 | 37.3 | 60.9 | 1.8 | 4 | +0.26 | [-0.16; +0.72] | +0.16 | -0.24 | 1.15 | +2.22 | +5.19 |
| close | 1.0 | 1.5 | 1257 | 40.7 | 57.0 | 2.4 | 4 | +0.27 | [-0.18; +0.78] | +0.17 | -0.23 | 1.15 | +2.27 | +5.20 |
| close | 1.0 | 2.0 | 1203 | 44.6 | 52.2 | 3.2 | 4 | +0.37 | [-0.11; +0.91] | +0.27 | -0.13 | 1.19 | +2.22 | +5.21 |
| close | 1.0 | 3.0 | 1116 | 50.2 | 44.2 | 5.6 | 4 | +0.60 | [+0.06; +1.13] | +0.50 | +0.10 | 1.29 | +2.04 | +5.22 |
| intrabar | 0.5 | 1.0 | 1438 | 20.4 | 78.7 | 1.0 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.02 | +2.04 | +5.80 |
| intrabar | 0.5 | 1.5 | 1391 | 26.9 | 71.7 | 1.4 | 4 | +0.18 | [-0.12; +0.51] | +0.08 | -0.32 | 1.13 | +2.05 | +5.82 |
| intrabar | 0.5 | 2.0 | 1329 | 31.5 | 66.3 | 2.3 | 4 | +0.24 | [-0.08; +0.61] | +0.14 | -0.26 | 1.16 | +2.13 | +5.84 |
| intrabar | 0.5 | 3.0 | 1226 | 39.6 | 56.3 | 4.2 | 4 | +0.38 | [-0.04; +0.83] | +0.28 | -0.12 | 1.20 | +2.17 | +5.78 |
| intrabar | 1.0 | 1.0 | 1448 | 21.5 | 77.7 | 0.8 | 3 | -0.02 | [-0.29; +0.27] | -0.12 | -0.52 | 0.98 | +2.04 | +5.26 |
| intrabar | 1.0 | 1.5 | 1404 | 28.4 | 70.4 | 1.2 | 3 | +0.13 | [-0.16; +0.45] | +0.03 | -0.37 | 1.10 | +2.05 | +5.27 |
| intrabar | 1.0 | 2.0 | 1350 | 33.6 | 64.5 | 1.9 | 4 | +0.20 | [-0.11; +0.55] | +0.10 | -0.30 | 1.13 | +2.12 | +5.29 |
| intrabar | 1.0 | 3.0 | 1245 | 42.1 | 54.6 | 3.3 | 4 | +0.29 | [-0.10; +0.74] | +0.19 | -0.21 | 1.16 | +2.18 | +5.24 |

### C. Filtri di regime, US (k = 3, H = 20, TP picco −0,5 %)

| SL | stop | filtro | mesi | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1.0 | close | all | 173 | 1289 | 35.2 | 62.7 | 2.1 | 4 | +0.35 | [-0.06; +0.78] | +0.25 | -0.15 | 1.20 | +2.25 |
| 1.0 | close | idiosyncratic | 132 | 326 | 41.4 | 54.9 | 3.7 | 4 | +0.84 | [+0.41; +1.25] | +0.74 | +0.34 | 1.65 | +3.99 |
| 1.0 | close | scanner | 69 | 164 | 32.3 | 64.6 | 3.0 | 6 | +0.16 | [-0.43; +0.76] | +0.06 | -0.34 | 1.10 | +1.23 |
| 1.0 | close | sma200_above | 158 | 579 | 37.0 | 59.9 | 3.1 | 5 | +0.60 | [+0.23; +0.97] | +0.50 | +0.10 | 1.43 | +2.48 |
| 1.0 | close | sma200_below | 88 | 746 | 34.5 | 64.3 | 1.2 | 3 | +0.15 | [-0.44; +0.82] | +0.05 | -0.35 | 1.07 | +2.00 |
| 1.0 | close | systemic | 107 | 819 | 33.5 | 65.3 | 1.2 | 4 | +0.13 | [-0.40; +0.70] | +0.03 | -0.37 | 1.07 | +3.15 |
| 1.0 | intrabar | all | 173 | 1438 | 20.4 | 78.7 | 1.0 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.02 | +2.04 |
| 1.0 | intrabar | idiosyncratic | 132 | 341 | 24.9 | 73.6 | 1.5 | 3 | +0.31 | [+0.01; +0.62] | +0.21 | -0.19 | 1.34 | +4.14 |
| 1.0 | intrabar | scanner | 69 | 187 | 19.3 | 78.6 | 2.1 | 6 | -0.00 | [-0.50; +0.48] | -0.10 | -0.50 | 1.00 | +1.27 |
| 1.0 | intrabar | sma200_above | 158 | 631 | 22.2 | 76.4 | 1.4 | 4 | +0.18 | [-0.07; +0.44] | +0.08 | -0.32 | 1.18 | +2.27 |
| 1.0 | intrabar | sma200_below | 88 | 843 | 20.0 | 79.5 | 0.5 | 2 | -0.02 | [-0.38; +0.38] | -0.12 | -0.52 | 0.98 | +1.86 |
| 1.0 | intrabar | systemic | 107 | 893 | 20.7 | 78.6 | 0.7 | 4 | +0.03 | [-0.30; +0.39] | -0.07 | -0.47 | 1.02 | +3.17 |
| 3.0 | close | all | 173 | 1096 | 46.9 | 45.8 | 7.3 | 5 | +0.67 | [+0.15; +1.23] | +0.57 | +0.17 | 1.31 | +2.06 |
| 3.0 | close | idiosyncratic | 130 | 294 | 49.3 | 38.1 | 12.6 | 4 | +0.88 | [+0.39; +1.37] | +0.78 | +0.38 | 1.51 | +3.87 |
| 3.0 | close | scanner | 68 | 149 | 41.6 | 45.6 | 12.8 | 6 | +0.31 | [-0.54; +1.19] | +0.21 | -0.19 | 1.15 | +1.48 |
| 3.0 | close | sma200_above | 158 | 509 | 48.3 | 40.1 | 11.6 | 6 | +0.92 | [+0.42; +1.40] | +0.82 | +0.42 | 1.52 | +2.15 |
| 3.0 | close | sma200_below | 87 | 641 | 46.0 | 50.2 | 3.7 | 4 | +0.44 | [-0.28; +1.26] | +0.34 | -0.06 | 1.17 | +1.89 |
| 3.0 | close | systemic | 107 | 714 | 48.3 | 46.4 | 5.3 | 5 | +0.74 | [+0.07; +1.48] | +0.64 | +0.24 | 1.35 | +3.19 |
| 3.0 | intrabar | all | 173 | 1226 | 39.6 | 56.3 | 4.2 | 4 | +0.38 | [-0.04; +0.83] | +0.28 | -0.12 | 1.20 | +2.17 |
| 3.0 | intrabar | idiosyncratic | 131 | 313 | 44.1 | 47.3 | 8.6 | 4 | +0.79 | [+0.44; +1.15] | +0.69 | +0.29 | 1.53 | +4.10 |
| 3.0 | intrabar | scanner | 69 | 162 | 36.4 | 56.8 | 6.8 | 6 | +0.26 | [-0.40; +0.93] | +0.16 | -0.24 | 1.15 | +1.35 |
| 3.0 | intrabar | sma200_above | 158 | 555 | 42.7 | 50.8 | 6.5 | 5 | +0.64 | [+0.23; +1.06] | +0.54 | +0.14 | 1.39 | +2.40 |
| 3.0 | intrabar | sma200_below | 87 | 714 | 36.8 | 60.6 | 2.5 | 3 | +0.15 | [-0.40; +0.81] | +0.05 | -0.35 | 1.08 | +1.79 |
| 3.0 | intrabar | systemic | 107 | 775 | 40.9 | 56.0 | 3.1 | 5 | +0.49 | [-0.01; +1.06] | +0.39 | -0.01 | 1.26 | +3.24 |

### D. Orizzonte, US (k = 3, filtro all, TP picco −0,5 %)

| SL | stop | H | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1.0 | close | 10 | 1296 | 31.8 | 61.2 | 7.0 | 4 | +0.28 | [-0.12; +0.71] | +0.18 | -0.22 | 1.16 | +0.87 |
| 1.0 | close | 20 | 1289 | 35.2 | 62.7 | 2.1 | 4 | +0.35 | [-0.06; +0.78] | +0.25 | -0.15 | 1.20 | +2.25 |
| 1.0 | close | 40 | 1278 | 36.3 | 63.5 | 0.2 | 4 | +0.35 | [-0.06; +0.80] | +0.25 | -0.15 | 1.20 | +4.18 |
| 1.0 | intrabar | 10 | 1444 | 19.0 | 77.6 | 3.5 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.01 | +0.82 |
| 1.0 | intrabar | 20 | 1438 | 20.4 | 78.7 | 1.0 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.02 | +2.04 |
| 1.0 | intrabar | 40 | 1431 | 20.9 | 79.1 | 0.0 | 3 | +0.02 | [-0.25; +0.31] | -0.08 | -0.48 | 1.02 | +3.96 |
| 3.0 | close | 10 | 1126 | 38.5 | 42.1 | 19.4 | 4 | +0.46 | [-0.03; +0.98] | +0.36 | -0.04 | 1.22 | +0.80 |
| 3.0 | close | 20 | 1096 | 46.9 | 45.8 | 7.3 | 5 | +0.67 | [+0.15; +1.23] | +0.57 | +0.17 | 1.31 | +2.06 |
| 3.0 | close | 40 | 1083 | 51.2 | 47.9 | 0.9 | 5 | +0.73 | [+0.23; +1.29] | +0.63 | +0.23 | 1.33 | +3.86 |
| 3.0 | intrabar | 10 | 1242 | 34.0 | 53.5 | 12.5 | 4 | +0.25 | [-0.15; +0.69] | +0.15 | -0.25 | 1.14 | +0.92 |
| 3.0 | intrabar | 20 | 1226 | 39.6 | 56.3 | 4.2 | 4 | +0.38 | [-0.04; +0.83] | +0.28 | -0.12 | 1.20 | +2.17 |
| 3.0 | intrabar | 40 | 1211 | 41.9 | 57.9 | 0.2 | 5 | +0.39 | [-0.04; +0.85] | +0.29 | -0.11 | 1.20 | +3.99 |

### E. Regola base per anno (k = 3, intrabar, SL 1 %, TP picco −0,5 %, H = 20)

| pop. | anno | n | TP % | SL % | lordo | netto 10 pb |
|---|---|---|---|---|---|---|
| UCITS | 2009 | 117 | 21.4 | 78.6 | +0.14 | +0.04 |
| UCITS | 2010 | 75 | 29.3 | 69.3 | +0.72 | +0.62 |
| UCITS | 2011 | 123 | 16.3 | 83.7 | -0.34 | -0.44 |
| UCITS | 2012 | 48 | 31.2 | 68.8 | +0.73 | +0.63 |
| UCITS | 2013 | 23 | 34.8 | 60.9 | +1.08 | +0.98 |
| UCITS | 2014 | 48 | 20.8 | 79.2 | +0.04 | -0.06 |
| UCITS | 2015 | 112 | 20.5 | 74.1 | +0.25 | +0.15 |
| UCITS | 2016 | 148 | 19.6 | 79.1 | +0.29 | +0.19 |
| UCITS | 2017 | 12 | 16.7 | 58.3 | +0.60 | +0.50 |
| UCITS | 2018 | 168 | 22.6 | 72.6 | +0.33 | +0.23 |
| UCITS | 2019 | 66 | 28.8 | 71.2 | +0.49 | +0.39 |
| UCITS | 2020 | 476 | 25.2 | 74.6 | -0.31 | -0.41 |
| UCITS | 2021 | 88 | 38.6 | 60.2 | +1.08 | +0.98 |
| UCITS | 2022 | 410 | 22.7 | 76.1 | +0.36 | +0.26 |
| UCITS | 2023 | 81 | 29.6 | 67.9 | +0.56 | +0.46 |
| UCITS | 2024 | 117 | 31.6 | 64.1 | +0.54 | +0.44 |
| UCITS | 2025 | 192 | 26.0 | 73.4 | -0.12 | -0.22 |
| UCITS | 2026 | 70 | 28.6 | 71.4 | +0.26 | +0.16 |
| US | 2008 | 269 | 16.4 | 83.3 | -0.18 | -0.28 |
| US | 2009 | 206 | 23.8 | 75.7 | +0.32 | +0.22 |
| US | 2010 | 107 | 18.7 | 81.3 | +0.03 | -0.07 |
| US | 2011 | 128 | 24.2 | 73.4 | +0.46 | +0.36 |
| US | 2012 | 34 | 32.4 | 64.7 | +0.66 | +0.56 |
| US | 2013 | 24 | 20.8 | 70.8 | +0.28 | +0.18 |
| US | 2014 | 19 | 10.5 | 89.5 | -0.61 | -0.71 |
| US | 2015 | 33 | 18.2 | 81.8 | -0.24 | -0.34 |
| US | 2016 | 45 | 17.8 | 80.0 | +0.21 | +0.11 |
| US | 2017 | 5 | 40.0 | 60.0 | +0.95 | +0.85 |
| US | 2018 | 60 | 15.0 | 85.0 | -0.32 | -0.42 |
| US | 2019 | 16 | 12.5 | 81.2 | -0.17 | -0.27 |
| US | 2020 | 156 | 21.2 | 76.9 | -0.46 | -0.56 |
| US | 2021 | 32 | 34.4 | 65.6 | +0.99 | +0.89 |
| US | 2022 | 153 | 15.7 | 84.3 | -0.25 | -0.35 |
| US | 2023 | 30 | 13.3 | 86.7 | -0.36 | -0.46 |
| US | 2024 | 40 | 25.0 | 75.0 | +0.05 | -0.05 |
| US | 2025 | 52 | 17.3 | 80.8 | -0.30 | -0.40 |
| US | 2026 | 29 | 44.8 | 55.2 | +1.80 | +1.70 |

### F. Le 12 righe con il netto a 50 pb più alto (selezione in-sample: candidati, non risultati)

| pop. | k | stop | SL | TP gap | filtro | H | mesi | n | TP % | SL % | scad. % | gg→TP (med.) | lordo | IC 90 % | netto 10 pb | netto 50 pb | PF | hold H |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| UCITS | 2 | close | 3.0 | 0.5 | idiosyncratic | 20 | 108 | 327 | 56.1 | 37.4 | 6.5 | 4 | +1.20 | [+0.58; +1.81] | +1.10 | +0.70 | 1.75 | +3.38 |
| UCITS | 2 | close | 3.0 | 1.0 | idiosyncratic | 20 | 108 | 329 | 60.7 | 35.3 | 4.0 | 4 | +1.16 | [+0.56; +1.77] | +1.06 | +0.66 | 1.77 | +3.36 |
| US | 5 | close | 3.0 | 0.5 | idiosyncratic | 40 | 161 | 419 | 54.4 | 40.6 | 5.0 | 5 | +1.13 | [+0.73; +1.51] | +1.03 | +0.63 | 1.68 | +4.30 |
| UCITS | 2 | close | 3.0 | 1.0 | idiosyncratic | 40 | 108 | 326 | 62.8 | 37.2 | 0.0 | 4 | +1.11 | [+0.52; +1.70] | +1.01 | +0.61 | 1.71 | +4.61 |
| US | 5 | close | 3.0 | 0.5 | idiosyncratic | 20 | 161 | 425 | 47.8 | 35.5 | 16.7 | 5 | +1.10 | [+0.71; +1.48] | +1.00 | +0.60 | 1.72 | +2.68 |
| UCITS | 2 | close | 3.0 | 0.5 | idiosyncratic | 40 | 108 | 322 | 58.9 | 40.8 | 0.3 | 5 | +1.09 | [+0.50; +1.70] | +0.99 | +0.59 | 1.63 | +4.44 |
| US | 5 | close | 3.0 | 1.0 | idiosyncratic | 40 | 161 | 424 | 58.3 | 38.7 | 3.1 | 5 | +1.08 | [+0.70; +1.46] | +0.98 | +0.58 | 1.69 | +4.23 |
| UCITS | 2 | close | 3.0 | 1.0 | idiosyncratic | 10 | 109 | 330 | 52.6 | 32.0 | 15.4 | 3 | +1.05 | [+0.48; +1.63] | +0.95 | +0.55 | 1.74 | +2.16 |
| US | 5 | intrabar | 3.0 | 0.5 | idiosyncratic | 40 | 160 | 448 | 49.6 | 47.5 | 2.9 | 5 | +1.04 | [+0.67; +1.39] | +0.94 | +0.54 | 1.70 | +4.28 |
| UCITS | 2 | close | 3.0 | 0.5 | idiosyncratic | 10 | 109 | 329 | 45.4 | 34.0 | 20.7 | 4 | +1.02 | [+0.44; +1.62] | +0.92 | +0.52 | 1.67 | +2.14 |
| UCITS | 3 | close | 3.0 | 0.5 | idiosyncratic | 20 | 120 | 482 | 53.7 | 38.7 | 7.6 | 5 | +1.02 | [+0.49; +1.57] | +0.92 | +0.52 | 1.61 | +3.30 |
| US | 3 | close | 3.0 | 0.5 | sma200_above | 40 | 158 | 503 | 54.9 | 43.1 | 2.0 | 6 | +1.01 | [+0.49; +1.51] | +0.91 | +0.51 | 1.54 | +3.84 |

### G. Conteggi sulla griglia

| righe | IC inferiore > 0 | netto 10 pb > 0 | netto 50 pb > 0 | senza operazioni |
|---|---|---|---|---|
| 1728 | 481 | 1320 | 426 | 0 |


## 4. Cosa dice la mappa (e cosa no)

1. **Lo stop all'1 % è stretto rispetto al rumore dopo un calo.**
   - Con lo stop intrabar all'1 % il 74–79 % delle operazioni esce in perdita, di solito entro pochi giorni. Il TP
     vicino al picco (in media +5,5 %) compensa a malapena.
   - Ogni allargamento dello stop alza la quota di TP e il rendimento medio.
   - Lo stop sulla chiusura fa lo stesso, a parità di soglia.
2. **La cattura è una frazione del rimbalzo medio in-sample.**
   - Le stesse posizioni tenute H sedute rendono molto di più (colonna "hold") e più del drift incondizionato.
   - In-sample, dopo un calo ≥ 4 % c'è stato in media un recupero, concentrato in pochi episodi a V. I livelli ne
     tagliano gran parte.
   - Questo è descrittivo: l'hold non ha intervalli, le finestre si sovrappongono e la coda destra pesa per metà
     della somma.
3. **Il calo idiosincratico è il filtro più promettente.**
   - Quando il mercato largo non scende con l'ETF, i livelli funzionano meglio in entrambe le popolazioni.
   - È un'ipotesi da pre-registrare: in questa mappa è stata trovata guardando, ha circa 300–500 eventi in 18 anni ed
     è una delle 6 varianti di filtro.
4. **Il filtro dello scanner live (trend + minimo della seduta) non migliora i livelli.** Riduce molto gli eventi e
   lascia il rendimento al livello di "all" o sotto.
5. **I costi decidono.**
   - Con 10 pb per andata e ritorno la maggior parte delle righe resta positiva (1320 su 1728).
   - Con 50 pb ne restano 426, quasi tutte con stop 2–3 %, stop sulla chiusura o filtro idiosyncratic.

## 5. Limiti e cosa NON è verificato

- **Ingresso alla chiusura invece che pre-close.**
  - Lo scanner live entra a T−25…T−5 con un $dd_k$ provvisorio. Gli eventi in-sample includono quindi sedute in cui il
    calo è arrivato negli ultimi minuti, ed escludono quelle in cui il prezzo è risalito in chiusura.
  - Lo scarto tra prezzo pre-close e chiusura non è misurato.
- **Barre giornaliere.**
  - L'ordine dentro il bar è ignoto: l'ambiguità è rara ma reale.
  - Uno stop intrabar reale può eseguire sotto P_sl con slippage. Qui esegue a P_sl, oppure all'apertura se l'apertura
    è oltre il livello.
- **Costi.** 10 e 50 pb forfettari: spread per venue, cambio EUR/USD e tasse non sono modellati.
- **Universo.** È quello di oggi (survivorship).
- **Dipendenza tra operazioni.**
  - Le operazioni di listing diversi si sovrappongono nelle stesse crisi; il bootstrap per mese ne tiene conto solo in
    parte.
  - Dentro un listing le operazioni sono sequenziali, ma le finestre "hold" si sovrappongono.
- **Dipendenza tra righe.** Le 1728 righe non sono prove indipendenti; nessuna correzione per molteplicità è
  applicata, perché qui non si decide nulla.
- **Panieri US e UCITS diversi.**
  - US = 10 benchmark (small/mid cap, EAFE, semiconduttori, settori, REIT, Treasury lunghi, oro).
  - UCITS = 35 fondi negoziabili (broad, settoriali MSCI World / S&P 500 / STOXX 600, semiconduttori, Bund).
  - I nuovi listing del catalogo (`etf_catalogue.csv`, aggiornato dopo questa mappa) non sono nei pannelli: servirebbe
    un nuovo pannello congelato.

## 6. Se si vuole proseguire (decisione dell'utente)

- **Pre-registrazione.** Scrivere una pre-registrazione con UNA configurazione e una regola di decisione dichiarata;
  per esempio stop 3 % sulla chiusura, filtro idiosyncratic, k = 3, H = 20, costo 50 pb. Poi confermarla a colpo unico
  su dati dal 2026-08-01.
- **Il vincolo è la potenza.**
  - Con circa 2–3 eventi al mese (idiosyncratic, entrambe le popolazioni) servono anni di dati in avanti per
    distinguere +0,5 % da 0 con un IC stretto.
  - Il tracker live (`etf_scanner.runner track`) li accumula senza leggerli come studio.
- **Default dello scanner live.**
  - Resta quello richiesto: SL 1 % intrabar, TP picco −0,5 %, k = 3, filtro trend + minimo.
  - La mappa mostra che lo stop all'1 % scatta in circa 3 casi su 4.
  - `--sl-pct` e `--stop-mode` del runner permettono di cambiarlo. Ogni cambio è una scelta operativa, non un
    risultato.
