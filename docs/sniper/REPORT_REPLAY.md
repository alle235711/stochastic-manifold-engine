# Intraday Sniper — replay AAPL `--backend none` (Fase 3)

Replay causale su **tutto lo storico a 15m disponibile da Yahoo** (60 sedute,
2026-07-08 → 2026-09-30), generato il 2026-10-01. Book BH, S0 e S0_opt.
Il book S non c'è, perché in questa sessione nessun modello LLM era
raggiungibile (`--backend none`). Portafogli simulati, nessun ordine reale.

```bash
cd backend
../venv/bin/python -m agent.sniper.replay --ticker AAPL --from 2026-07-01 --to 2026-09-30 --backend none
../venv/bin/python -m agent.sniper.report --db data/sniper_replay/AAPL_2026-07-01_2026-09-30_none.db
```

Report automatico completo: `backend/data/sniper_replay/AAPL_2026-07-01_2026-09-30_none_report/report.md`
(ignorato da git, come il database).

## 1. Dati, split e taratura

| Voce | Valore |
|---|---|
| Barre | 15m per AAPL più 10 peers (MSFT, GOOGL, AMZN, META, NVDA, TSM, AVGO, QCOM, MU, SOXX: tabella statica `TICKER_PEERS`, nessuna selezione a posteriori), 1.560 barre per ticker; 5m solo per AAPL (fill causale), 4.680 barre; EURUSD giornaliero |
| Hash dati (bars + fx) | `a93ab046cf120143…` |
| Hash configurazione | `1fad82b5fd2a6d5f…` (`sniper_config.json` invariato) |
| Riscaldamento | 10 sedute, 2026-07-08 → 07-21 (solo finestra delle feature) |
| **Taratura S0** | 15 sedute, 2026-07-22 → 08-11, 360 barre decisionali; nessun book opera |
| **Valutazione** | **35 sedute**, 2026-08-12 → 09-30, 840 barre decisionali, 910 passi |
| θ_shock | 0,4766 = q90 di `wv_shock_pctile`, con in più almeno una scala significativa al 95% |
| θ_gap | 0,0723 = q10 di `qd_gap_pctile` |
| **Spread congelato** | **5,42 bps** = mediana Corwin–Schultz di 375 coppie di barre della finestra di taratura (pavimento di 1 bp non attivo) |

Nelle 840 barre di valutazione il flag SHOCK scatta nel 10,8% dei casi, il
flag GAP nell'11,2% e almeno uno dei due nel 20,5%. Le motivazioni di S0
nelle barre decisionali sono:

| Motivo | Barre |
|---|---|
| `RISK_CLEAR` | 626 |
| `RISK_GAP` | 81 |
| `RISK_SHOCK` | 78 |
| `AWAIT_CONFIRM` | 42 |
| `RISK_SHOCK_GAP` | 13 |

Entrambi i modelli risultano `ok` su tutti i 1.200 payload. Nessun evento
`stale_bar`, `late_step` o `daily_stop`.

## 2. Risultati al netto dei costi (35 sedute di valutazione)

| Book | media (bps/seduta) | dev. std (bps) | rendimento totale | Sharpe ann. | max DD | ordini/seduta | costi (bps/seduta) | andate e ritorno | hit rate | esposizione |
|---|---|---|---|---|---|---|---|---|---|---|
| BH | +1,49 | 120,0 | +0,28% | 0,20 | 3,49% | 2,00 | 12,1 | 35 | 40% | 100% (09:30–15:45) |
| **S0** | **−10,42** | 80,8 | −3,69% | −2,05 | 5,03% | 3,60 | 22,1 | 63 | 32% | 75% delle barre |
| S0_opt (fill ottimistico) | −9,12 | 81,9 | −3,25% | −1,77 | 6,27% | 3,60 | 22,1 | 63 | 33% | — |

| Contrasto (HAC unilaterale, H1 E[d] > 0) | T | media (bps) | SE HAC (bps) | t | p | rifiuto H0 |
|---|---|---|---|---|---|---|
| **S0 − BH** (endpoint primario 1) | 35 | **−11,91** | 14,48 | −0,82 | 0,795 | no |
| S − S0 (endpoint primario 2) | 0 | — | — | — | — | non stimabile senza LLM |
| S0_opt − BH (sensibilità) | 35 | −10,60 | 17,11 | −0,62 | 0,732 | no |

**Lettura.**
- **Nessuna evidenza che il filtro di rischio deterministico aggiunga valore.**
  Al netto dei costi S0 rende 11,9 bps per seduta meno di BH; il segno è
  negativo e lontano dalla significatività.
- **La differenza è quasi tutta costo.** Al lordo, BH fa +13,7 bps per
  seduta e S0 +11,2 (−2,5 bps, rumore). S0 paga 1,8 andate e ritorno per
  seduta contro 1 di BH, cioè 10 bps di costi in più al giorno.
- **S0 si comporta da riduttore di rischio**, senza alpha. La deviazione
  standard scende da 120 a 81 bps per seduta. Rispetto a BH, S0 guadagna
  26,9 bps nelle 21 sedute in cui BH perde e ne perde 70,1 nelle 14 in cui
  BH guadagna. Correlazione S0–BH 0,58; S0 batte BH in 16 sedute su 35.
- **Latenza.** Il fill causale (prima barra da 5m dopo la decisione) costa
  in media 1,3 bps per seduta rispetto all'Open(t+1) ottimistico
  (deviazione standard 31,5 bps): un effetto piccolo rispetto ai costi.

## 3. Costi e soglia di pareggio (parametri correnti)

| Parametro | Valore |
|---|---|
| NAV | 10.000 USD, `position_frac` 1 |
| Commissione | 2,95 EUR × 1,1373 = 3,35 USD per ordine (3,35 bps) |
| σ di barra da 15m | 23,9 bps |
| \|r\| mediano di barra | 11,3 bps |

| Spread | Pareggio per andata e ritorno | in σ di barra | in \|r\| mediani |
|---|---|---|---|
| congelato, 5,42 bps | **12,1 bps** | 0,51 | 1,08 |
| 1 bp | 7,7 bps | 0,32 | 0,68 |
| 2 bps | 8,7 bps | 0,36 | 0,77 |

- **Ogni operazione deve catturare più di una barra mediana intera solo per
  andare in pari.**
- **GPU in modalità piena:** 1,69 $ per seduta, cioè 1,69 bps del NAV e
  circa 425 $ l'anno. Il book S deve battere S0 di almeno 1,7 bps per seduta
  solo per ripagare il pod, oltre ai propri costi di negoziazione.

## 4. Potenza statistica (dal protocollo congelato)

Deviazione standard di riferimento di S0 − BH: **98,3 bps per seduta**
(usata anche per S − S0 finché non ci sono dati LLM). Effetto minimo
rilevabile con α = 5% unilaterale e potenza 80%:

| Sedute | 20 | 35 | 60 | 120 | 250 | 500 |
|---|---|---|---|---|---|---|
| MDE (bps/seduta) | 54,6 | 41,3 | 31,5 | 22,3 | 15,5 | 10,9 |

**Il replay è descrittivo, non confermativo.** Con 35 sedute si vedrebbe
solo un effetto di oltre 41 bps per seduta, più del triplo dei costi totali
di S0. Il protocollo pianifica l'analisi primaria a 120 sedute live (MDE
22 bps); i report intermedi sono descrittivi.

## 5. Tempi di calcolo (portatile i5-1035G1, 8 GB)

| Voce | Valore |
|---|---|
| Payload (CWT più quantum dynamics con 11 asset, N = 260) | mediana 167 ms, p95 316 ms, max 621 ms, su 1.200 payload: sotto lo 0,1% della barra da 900 s |
| Replay completo (taratura + 35 sedute, 910 passi) | 236 s |
| Passo live `--once` con download (11 ticker a 15m + AAPL a 5m) | circa 7 s di rete |
| Prima esecuzione live (taratura automatica di 360 payload) | circa 85 s |

## 6. Protocollo e riproducibilità

- **Protocollo congelato.** `backend/agent/protocol/sniper_protocol_v1.json`
  è generato da questo replay e contiene:
  - endpoint primari S0 − BH e S − S0 (HAC unilaterale al 5%);
  - hash di `sniper_config.json` (`ee05f118…`) e del prompt (`6259b615…`);
  - lo split delle sedute;
  - la tabella MDE;
  - gli hash dei moduli decisionali.
- **Applicazione.** Il daemon live rifiuta una configurazione o un prompt
  diversi; `python -m agent.sniper.protocol --check` verifica lo stato.
- **Determinismo.** Lo stesso replay rieseguito `--offline` sulle stesse
  barre produce lo stesso `state_hash` del ledger.
- **Una modifica emersa nel replay.** La regola S0 richiede almeno una scala
  significativa per lo SHOCK. Al bordo circa il 94% delle intensità è nullo
  e il q90 cadeva dentro quella massa: senza il vincolo, il 39% dei flag di
  taratura scattava senza alcuna scala significativa (DESIGN §18). La
  correzione è avvenuta prima del congelamento del protocollo e prima di
  qualsiasi esecuzione live.

## 7. Neutralità EOD e suite dei test

**Neutralità.**
- `epoch_config_hash(load_config_v2())` = `4a1ace25692e…`, identico prima e
  dopo tutto il lavoro.
- Nessuna differenza rispetto al commit di partenza `4a7403a` in
  `agent_config_v2.json`, `elfo_protocol_v3.json`, `cycle_v2.py`,
  `governor.py`, nei prompt v2, in `server.py` e in `models/`. L'unico
  file `agent/` esistente modificato è `daemon.py` (tre argomenti e un
  dispatch anticipato).
- `test_frozen_protocol_matches_the_artefacts` passa.
- `test_sniper_neutrality.py` esegue un replay sintetico con
  `sqlite3.connect` sotto spia (solo path temporanei aperti, hash d'epoca
  e file v2 invariati) e verifica che lo store rifiuti i database v1/v2 e
  PaperBroker.

**Suite backend completa** (`pytest tests/ --continue-on-collection-errors`):

| | passed | failed | errori di collection | skipped | xfailed / xpassed | durata |
|---|---|---|---|---|---|---|
| Baseline (`4a7403a`, prima del lavoro) | 865 | 5 | 1 | 3 | 2 / 2 | 15 min 17 s |
| Finale (`feature/intraday-sniper`) | **965** | 5 | 1 | 3 | 2 / 2 | 13 min 58 s |

- **Fallimenti.** L'elenco è **identico** (i 6 problemi noti):
  `test_dislocation_hunter` ×4, `test_markov_backtest` ×1 e l'errore di
  collection di `test_quant_api`.
- **I 100 test in più** sono 86 test sniper nuovi (`test_sniper_*.py`) più
  14 casi del test esistente `test_structural_paper_trading_only`, che è
  parametrizzato su ogni modulo di `agent/` e ora verifica anche i moduli
  sniper (nessun import di API d'ordine né di PaperBroker).

## 8. Limiti

1. **Un solo ticker e 35 sedute,** in un periodo in cui AAPL in
   intraday è salito poco (+1,5 bps per seduta per BH): i risultati non si
   generalizzano.
2. **Il book S non è stato valutato.** Serve il tunnel verso il pod GPU:
   `--backend ollama`, circa 840 chiamate e circa 1 h di pod.
3. **Spread Corwin–Schultz da barre da 15m** (5,4 bps), probabilmente
   conservativo per AAPL. Con 1–2 bps il pareggio scende a 7,7–8,7 bps, ma
   S0 resterebbe comunque sotto BH: il suo divario lordo è −2,5 bps.
4. **Le feature wavelet hanno 3–34 barre di età** per costruzione
   (trasformata bilaterale): la CWT descrive il regime recente, non l'ultima
   barra.
5. **Peers statici per AAPL.** Per altri ticker la risoluzione dinamica
   introduce un look-ahead lieve di selezione.
6. **Impatto di mercato nullo,** per un nozionale di 10.000 USD; nessuna
   simulazione della coda del book d'ordini.
