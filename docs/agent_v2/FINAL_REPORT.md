# Elfo DSS v2 — report finale

> Sistema di ricerca e supporto decisionale su portafogli simulati. Non esegue ordini reali e non fornisce raccomandazioni personalizzate.

Tutti i numeri di questo documento sono generati dallo script `backend/agent/diagnostics/v2/final_metrics.py` a partire dagli archivi del trial replay rieseguito dopo la correzione del book H e dagli output dei test; nessun numero è scritto a mano.

- Comando: `../venv/bin/python -m agent.diagnostics.v2.final_metrics report --run data/replay_v2/trial-5d00d41f2b65-60 --previous data/replay_v2/trial-5d00d41f2b65-60.pre_hfix --superseded data/replay_v2/trial-5d00d41f2b65-60.run1_superseded --replay-log data/replay_v2/trial-5d00d41f2b65-60.rerun.log --pytest data/replay_v2/closure/final_pytest.txt --jest data/replay_v2/closure/final_jest.txt --flake8 data/replay_v2/closure/final_flake8.txt --out ../docs/agent_v2/FINAL_REPORT.md --json data/replay_v2/closure/final_metrics.json` (da `backend/`)
- SHA-256 dello script: `6319c68d7cb4f37349a79d2845e63e4f5e9eb9107aa603f7be83d9bb3c98450f`
- Generato: 2026-09-29T11:27:34+00:00
- Report delle fasi 0–7: `docs/agent_v2/phase*_report.md`; versione precedente di questo report (sintesi delle fasi) al commit `cd9ef72`

## 1. Identificazione

| Voce | Valore |
|---|---|
| Epoca | `d0fa196e7c14ebd2` (aperta il 2026-07-06; epoche nel ledger: 1) |
| Protocollo v2 | `ffc74339adbf0e161296a32b0d9440a6012c5c1db13c21cb00c5d266867bb061` (coincide con l'epoca) |
| Config (hash d'epoca) | `4ee0f80b8598b3e12207ac3c950184a06c7add1e00c013a3d3c0e1a5cdde8b70` (coincide con epoca e manifest) |
| Universo | `310cc841711dfc05cbb0f5b3e289bdeeb8cb29e7e12eb7cf6dba6afbc90686bf`, 107 ticker (coincide) |
| Prompt globale | `a8b9f4562bb90e2a3062ad170ff23eefd733274051b6ae1aebea15e36ad27112` (coincide) |
| Prompt asset | `5051587b10223ea137f779c4e829f97fd6cde6ae282fd6d5204ca9e5271a2f9c` (coincide) |
| Fingerprint del modello LLM | `None` nell'epoca; backend del replay `mock-rules-v2|mock` (Elfo simulato a regole) |
| Commit | `cd9ef72` (Record the Phase 7 commit in the v2 progress log and final report) più la correzione del book H in `backend/agent/cycle_v2.py` (SHA-256 `41f18ed27509f3d970653bd2af9354667f3eed0c21975a4c1e9cbcefbebe2aea`) e il filtro del glossario in `backend/services/elfo_context.py`, inclusi nel commit di chiusura con tag `elfo-dss-v2.0` |
| Finestra del replay | 2026-07-06 – 2026-09-28, 60 sedute (esiti: done 60) |
| Snapshot di mercato | `5d00d41f2b657b5f` (SHA-256 `d878073f0a8931b4d309b5a7f2395661c6ca0ef92ab58c59b640f5e3c78131fe`) |
| Seed | epoca 3506051438 (anonimizzazione); LLM 20260928 |

*Sorgente: tabella `epochs` e `llm_calls` del ledger del run, `manifest.json`, SHA-256 dei file del repository, `git`.*

## 2. Book

| Book | Sedute | NAV finale (NAV₀ = 1) | Rendimento cumulato | Volatilità annualizzata | Max drawdown | Turnover medio one-way per ciclo | Ordini (eseguiti) | Costi totali (bps del NAV₀) | Uscite protettive | Uscite su obiettivo | Slippage medio da gap, uscite protettive |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C | 60 | 0,983927 | -1,61% | 6,31% | 3,72% | 2,56% | 2541 (2527) | 179,7 | 0 | 0 | — (n = 0) |
| A | 60 | 0,978382 | -2,16% | 5,30% | 3,31% | 3,92% | 2722 (2671) | 232,0 | 96 | 12 | -1,03% (n = 96) |
| B | 60 | 0,976156 | -2,38% | 3,47% | 2,47% | 3,71% | 2291 (2217) | 199,4 | 94 | 11 | -1,08% (n = 94) |
| A0 | 60 | 0,980482 | -1,95% | 6,01% | 3,90% | 3,21% | 3115 (3063) | 223,8 | 0 | 0 | — (n = 0) |
| X | 60 | 0,973663 | -2,63% | 3,42% | 2,63% | 3,84% | 2328 (2235) | 193,2 | 119 (di cui 93 intraday) | 11 | -0,37% (n = 26); intraday -1,42% (n = 93) |
| H | 60 | 0,976156 | -2,38% | 3,47% | 2,47% | 3,71% | 2291 (2217) | 199,4 | 94 | 11 | -1,08% (n = 94) |

*Sorgente: `nav_snapshots`, `fills`, `orders`, `exit_fills` e `books` del ledger del run. Unità: NAV normalizzato al NAV iniziale (1.000.000 USD); rendimenti, volatilità (√252 × deviazione standard dei rendimenti giornalieri), drawdown e turnover in % del NAV; turnover one-way = ½ Σ|quantità × prezzo di fill| della seduta / NAV della seduta precedente, media sulle sedute; costi = commissioni + slippage dei fill, in bps del NAV iniziale; slippage delle uscite relativo al livello di uscita (negativo = eseguito sotto il livello). Gli ordini includono quelli dell'ultimo ciclo, validi per la seduta successiva alla finestra.*

## 3. Differenze fra book

**Queste cifre sono operative e non inferenziali**: la finestra di prova è breve, l'Elfo è simulato a regole e l'endpoint primario si valuta solo sulla finestra pre-registrata del protocollo v2.

| Differenza | T | media di d_t (bps/seduta) | SE HAC Newey–West (bps) | lag | t | max |d_t| | sedute con d_t ≠ 0 |
|---|---|---|---|---|---|---|---|
| B − A (Elfo, endpoint primario) | 59 | -0,417 | 1,634 | 3 | -0,26 | 3,85e-03 | 59 |
| A − C (segnali deterministici) | 59 | -0,980 | 1,458 | 3 | -0,67 | 3,17e-03 | 59 |
| A − A0 (regole di uscita) | 59 | -0,379 | 1,242 | 3 | -0,31 | 2,32e-03 | 53 |
| X − B (esecuzione intraday, ombra) | 59 | -0,434 | 0,204 | 3 | -2,13 | 7,89e-04 | 54 |
| H − B (analista) | 59 | +0,000 | 0,000 | 3 | non definita (d_t ≡ 0) | 0 | 0 |

H − B è **esattamente 0**: 0 sedute su 59 con d_t ≠ 0, max |d_t| = 0.

*Sorgente: `agent.report.book_returns` e `hac_mean_test` (lag ⌊4 (T/100)^(2/9)⌋) sui NAV del ledger del run. d_t = r_x,t − r_y,t giornaliero.*

## 4. Risk Gate e cascata decisionale

| Vincolo attivo | C | A | B | A0 | X | H |
|---|---|---|---|---|---|---|
| clip (w_max, liquidità) | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% |
| cluster | 94,5% | 83,1% | 4,4% | 83,1% | 4,4% | 4,4% |
| gross | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% |
| volatilità | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% |
| turnover | 3,3% | 3,3% | 8,3% | 3,3% | 8,3% | 8,3% |
| de-risk (portafoglio corrente fuori da K) | 43,3% | 13,3% | 0,0% | 31,7% | 0,0% | 0,0% |
| uscite o cooldown | 0,0% | 8,8% | 8,6% | 0,0% | 8,7% | 8,6% |
| trade minimo | 61,0% | 46,9% | 52,4% | 52,1% | 52,0% | 52,4% |
| partecipazione | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% |
| arrotondamento | 8,1% | 0,0% | 0,0% | 7,0% | 0,0% | 0,0% |
| perdita giornaliera | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% |
| kill switch | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% | 0,0% |
| nessun vincolo | 1,2% | 6,7% | 31,1% | 5,2% | 31,1% | 31,1% |
| record (book × asset × ciclo) | 6420 | 6420 | 6420 | 6420 | 6420 | 6420 |

Residuo massimo dell'invariante F1 (|w_core + Σ δ − w_final|) su 38520 record: 1,73e-18 (tolleranza 1e-12); coerenza passo per passo della cascata: 8,67e-19.

*Sorgente: colonna `binding` di `decisions` e `waterfall` del ledger del run; frequenza = record con il vincolo attivo / record del book. Più vincoli possono essere attivi sullo stesso record.*

## 5. Elfo v2

| Misura | Valore |
|---|---|
| Chiamate globali | 60 |
| Chiamate a chunk | 330 |
| Tentativi totali (chiamate + riparazioni) | 390 |
| Riparazioni | 0 |
| Validità al primo tentativo | 100,0% |
| Validità finale | 100,0% |
| Cicli con fallback globale | 0 su 60 |
| Stance in fallback HOLD | 0 |
| Latenza per chiamata p50 / p95 (s) | 0,000 / 0,000 |
| Latenza per ciclo p50 / p95 (s) | 0,000 / 0,000 |

Distribuzione delle stance (asset × ciclo del book B):

| Origine | Stance | N | Quota |
|---|---|---|---|
| elfo | ACCEPT | 189 | 2,9% |
| elfo | ADD | 2 | 0,0% |
| elfo | EXIT | 63 | 1,0% |
| elfo | REDUCE | 5623 | 87,6% |
| override | OVERRIDE | 543 | 8,5% |

Stance dell'Elfo alterate dal Gate (peso dopo il Gate, prima dell'arrotondamento ad azioni intere, diverso dal target della stance oltre 1e-12):

| Stance | N | alterate | quota |
|---|---|---|---|
| ACCEPT | 189 | 94 | 49,7% |
| ADD | 2 | 0 | 0,0% |
| EXIT | 63 | 1 | 1,6% |
| REDUCE | 5623 | 3788 | 67,4% |
| **totale** | 5877 | 3883 | 66,1% |

*Sorgente: `llm_calls` (telemetria, tentativi, validità), `cycles` (dettaglio del book B: stance, fallback) e `waterfall` del book B del ledger del run. Latenze in secondi: con il backend simulato sono nulle per costruzione e non misurano un modello reale.*

## 6. Calcolo

| Misura | Valore |
|---|---|
| Durata totale del run | 1.641 s |
| Prefill con P worker (rough completa per ticker, gap del grafo) | 955 s (calcoli: rough 107, gaps 795; serie rough: rough_full 107, rough_truncated 6420) |
| Tempo per seduta (EOD + pulse, T1 in-process), p50 / p95 / max | 10 / 17 / 17 s su 59 intervalli |
| P del run | cfg.compute.workers() al lancio (non registrato nel manifest): al più min(CPU 8 − 2, max 8) = 6, ridotto se la RAM libera non basta; i risultati non dipendono da P (N4) |
| Cache di calcolo T1 | 6420 richieste, 6420 voci scritte, hit rate 0,0% (primo passaggio: la chiave dipende dalla seduta) |
| Timeout dei worker | 0 |
| Crash dei worker | 0 |
| Altri ticker senza feature | 0 |
| Errori dei modelli | 0 |
| Benchmark Fase 1, T_EOD a cache fredda, P = 2 (2026-09-28) | 651 s (T1 567 s, T2 84 s); timeout 0, crash 0 |
| Benchmark Fase 1, T_EOD a cache fredda, P = 4 (2026-09-28) | 557 s (T1 472 s, T2 85 s); timeout 0, crash 0 |

*Sorgente: `manifest.json` e log del run (durate), `created_utc` delle voci EOD della coda di revisione (orologio reale a fine seduta: differenze fra sedute consecutive), `compute.db` (voci T1), diagnostica `engine` dei record compilati di `features.db`, `docs/agent_v2/phase1_bench.jsonl` (benchmark committato, universo reale di 107 ticker). Nel replay il T_EOD per ciclo con P worker non è registrato: il pool lavora nel prefill e la T1 di seduta gira in-process.*

## 7. Fast-Pulse

| Misura | Valore |
|---|---|
| Run (barre elaborate) | 354 su 59 sedute; stato: done 354 |
| Calibrazioni settimanali | 13 |
| Eventi | 719: breakout_up 51, protective_breach_intraday 493, shock_down 56, systemic_pulse 2, target_reached_intraday 117 |
| Allarmi per ticker-giorno (shock_down o breakout_up) | 24 su 6313 = 0,380%; IC 95% Clopper–Pearson [0,244%, 0,565%]; α_td = 0,500% (dentro l'IC) |
| Sedute con evento sistemico | 2 su 59; IC 95% [0,4%, 11,7%]; α_sys = 2,0% |
| Tempo di calcolo di una barra (score_bar, 107 ticker) p50 / p95 / max | 0,71 / 1,61 / 7,01 ms su 354 barre; eventi rigenerati identici ai persistiti in 354 barre su 354 |
| Ritardo dei dati (fine barra → elaborazione) | min 180 s, p50 9.180 s, max 18.180 s; ultima barra della seduta p50 180 s |

*Sorgente: `pulse_runs`, `pulse_events` e `pulse_calibration` dell'intraday store del run; configurazione `pulse` (α_td, α_sys). Il tempo di calcolo è misurato dallo script rieseguendo la funzione pura `score_bar` sugli input persistiti di ogni run (riferimenti EOD, calibrazione, barre dello snapshot). Nel replay tutte le barre della seduta sono elaborate insieme alle 15:33 New York: il ritardo della prima barra è un recupero, quello dell'ultima è il ritardo di progetto; il ritardo live non è osservato (daemon non avviato).*

## 8. Coda di revisione

| Tipo | Voci | EOD | Pulse | su asset detenuti | Priorità min / mediana / max |
|---|---|---|---|---|---|
| breakout_up | 51 | 0 | 51 | 44 | 3,12 / 11,45 / 14,44 |
| elfo_divergence | 4154 | 4154 | 0 | 4074 | 2,02 / 11,43 / 18,00 |
| protective_breach_intraday | 493 | 0 | 493 | 493 | 12,00 / 12,00 / 12,00 |
| protective_exit | 123 | 123 | 0 | 123 | 12,00 / 12,00 / 12,00 |
| shock_down | 56 | 0 | 56 | 48 | 3,31 / 10,79 / 18,01 |
| systemic_pulse | 2 | 0 | 2 | 0 | 3,47 / 3,84 / 4,22 |
| target_exit | 13 | 13 | 0 | 13 | 6,00 / 6,00 / 6,00 |
| target_reached_intraday | 117 | 0 | 117 | 117 | 6,00 / 6,00 / 6,00 |
| **totale** | 5009 | 4290 | 719 | 4912 |  |

Stati finali: new 5009. Azioni dell'analista: N/A nel replay (0 azioni registrate).

*Sorgente: `review_items` e `review_actions` della coda del run; priorità = s_tipo · (1 + 2·detenuto) · min(3, m).*

## 9. Test e invarianti

- Suite backend: 5 failed, 850 passed, 3 skipped, 2 xfailed, 2 xpassed, 3 warnings, 1 error in 742.60s (0:12:22).
- Fallimenti: 5 (`tests/test_dislocation_hunter.py` ×4, `tests/test_markov_backtest.py` ×1): tutti nell'elenco dei fallimenti noti, invariati; errori di raccolta: tests/test_quant_api.py (preesistente).
- Elenco dei 6 fallimenti noti: `test_dislocation_hunter` ×4, `test_markov_backtest` ×1, `test_screener_tier_c` ×1; `test_screener_tier_c` su questa macchina: passa (come al baseline della Fase 0). L'errore di raccolta di `test_quant_api` è fuori da quell'elenco ed è presente dal baseline.
- Conteggi: failed 5, passed 850, skipped 3, xfailed 2, xpassed 2, errors 1.
- Frontend: test 68 passed, 68 total; suite 13 passed, 13 total.
- flake8 sui file toccati: pulito.

| Invariante | Test | Criterio | Esito |
|---|---|---|---|
| N1, neutralità del pulse | `tests/test_agent_v2_pulse.py::test_n1_protocol_books_are_byte_identical` | C, A, B, A0 e feature store byte-identici con e senza pulse | superato |
| N2, neutralità dell'Advisor | `tests/test_agent_v2_advisor.py::test_n2_fifty_explanations_leave_the_databases_unchanged` | 50 spiegazioni: hash di ledger, coda, intraday, cache, feature store e journal invariati | superato |
| N3, neutralità dell'analista | `tests/test_agent_v2_review.py::test_n3_analyst_actions_change_only_h`<br>`tests/test_agent_v2_book_h.py::test_h4_n3_protocol_books_are_unchanged_by_actions` | C, A, B, A0 e X byte-identici con e senza azioni; cambia solo H | superato |
| N4, parallelismo | `tests/test_agent_v2_engine.py::test_n4_parallelism_does_not_change_the_feature_store` | P = 0, 1 e 4 danno lo stesso hash del feature store | superato |
| N5, identità di H: senza override, H ≡ B bit per bit | `tests/test_agent_v2_book_h.py::test_h1_identity_without_actions`<br>`tests/test_agent_v2_book_h.py::test_h2_non_override_actions_keep_the_identity`<br>`tests/test_agent_v2_book_h.py::test_h3_a_valid_reject_changes_only_h_from_the_next_fill` | ogni record di H uguale a quello di B (id del book escluso), rendimenti uguali con ==; replay: H − B = 0 su 60 sedute su 60, record di H identici a quelli di B | superato |
| F1, somme della cascata | `tests/test_agent_v2_cycle.py::test_waterfall_is_persisted_and_adds_up`<br>`tests/test_allocation_exits_v2.py::test_gate_with_exits_is_admissible_and_the_waterfall_adds_up`<br>`tests/test_allocation_exits_v2.py::test_waterfall_f1_on_book_stages` | residuo ≤ 1e-12 per record; replay: residuo massimo 1,73e-18 | superato |
| F2, fedeltà della spiegazione | `tests/test_agent_v2_advisor.py::test_f2_context_equals_the_persisted_records` | contesto dell'Advisor = record persistiti, campo per campo | superato |

Test del book H (closure task, Step 2):

| Id | Test | Esito |
|---|---|---|
| T-H1 | `tests/test_agent_v2_book_h.py::test_h1_identity_without_actions` | PASSED |
| T-H2 | `tests/test_agent_v2_book_h.py::test_h2_non_override_actions_keep_the_identity` | PASSED |
| T-H3 | `tests/test_agent_v2_book_h.py::test_h3_a_valid_reject_changes_only_h_from_the_next_fill` | PASSED |
| T-H4 | `tests/test_agent_v2_book_h.py::test_h4_n3_protocol_books_are_unchanged_by_actions` | PASSED |

*Sorgente: output di `pytest -rA` e di `yarn test` salvati (percorsi nel comando), output di flake8.*

## 10. Erratum del book H

**Prima divergenza (primo trial replay, poi superato).** Ciclo 2026-07-14, asset `AMGN`, fase `gate_output`: al passo `min_trade` B passa 0,006035, H resta a 0,005697. EURUSD dei fill: 2026-07-14 → 1,1384, seduta successiva → 1,1425. Causa **(h)**: la commissione della decisione di H era convertita con l'EURUSD della seduta successiva, quindi la regola del trade minimo vedeva una soglia diversa. Corretta nel commit `f7a9767 Elfo DSS v2 Phase 7: v2 daemon, trial replay, protocol v2 report and documentation` prima del trial pubblicato.

**Difetto strutturale residuo (trial pubblicato, codice precedente al fix).** 499 differenze, tutte nei cicli 2026-09-28, fasi target_before_gate, gate_output, binding, orders, exit_state: H decideva al ciclo successivo, ricalcolando il proprio target (stance applicate ai pesi correnti di H) invece di ricevere il vettore di B prima del Gate, e valutava le uscite con un ciclo di ritardo. Nell'ultimo ciclo del run i record di H mancavano; con un ciclo no-op (barra mancante), il record no-op di H nascondeva la decisione sospesa della seduta precedente, che non veniva mai eseguita (test T-H1 sul codice precedente: primo scarto nella seduta che precede il no-op). Classificazione: nessuna delle cause (a)–(h) in senso stretto. La più vicina è la **(g)** per il percorso diverso (target ricalcolato in un passaggio differito invece del vettore di B), ma il meccanismo non è un arrotondamento da 1e-16: è la decisione differita, assente nell'ultimo ciclo e persa dopo un no-op. (a), (b), (c), (d), (e) e (f) verificate ed escluse; la (h) era la causa del primo run, già corretta.

**Correzione.** H riceve a ogni EOD il target di B prima del Gate, invariato, e segue la stessa funzione di Gate e lo stesso percorso di fill con il proprio stato (uscite comprese). L'override è solo un `reject` di una voce `elfo_divergence` entro le 09:00 New York della seduta successiva: al ciclo seguente, prima del fill, gli asset rifiutati ricevono w^A di quel ciclo, gli altri il target di B, e gli ordini ancora pendenti di H vengono sostituiti (quelli superati restano nel record del ciclo). Commit: quello di chiusura, tag `elfo-dss-v2.0`.

**Effetto collaterale corretto (perimetro esteso con l'approvazione dell'utente).** Con i record di H presenti anche nell'ultimo ciclo, il contesto dell'Advisor supera più spesso il limite di token e perde la cascata o le uscite di alcuni book; l'estratto del glossario, calcolato prima del taglio, citava ancora quei nomi (`test_glossary_excerpt_cites_the_asset_features`). `cap_context` in `services/elfo_context.py` ora tiene nel glossario solo i nomi citati dal contesto tagliato; F2 e N2 invariati.

**Esito del nuovo trial replay (2.5).** Stessi comandi, seed e snapshot. H − B = 0 esattamente su 60 sedute su 60; confronto record per record H/B: identici (30231 record di B). Hash dei record per book, run rieseguito contro run precedente al fix:

| Book | nuovo run | run precedente | uguale | fasi diverse |
|---|---|---|---|---|
| C | `0f447406fe825bc5` | `0f447406fe825bc5` | sì | — |
| A | `71c32098afbd0649` | `71c32098afbd0649` | sì | — |
| B | `a5ede3e3ca26accd` | `a5ede3e3ca26accd` | sì | — |
| A0 | `404e0bbcd54cf0d8` | `404e0bbcd54cf0d8` | sì | — |
| X | `31e7098a2678277f` | `31e7098a2678277f` | sì | — |
| H | `d4be44f3ca448219` | `fc11a7cd576b3d88` | no | target_before_gate, gate_output, binding, orders, exit_state, cycle_status |

Altri archivi del run (colonne con l'orologio reale escluse):

| Archivio | righe (nuovo) | righe (precedente) | uguale |
|---|---|---|---|
| features | 7236 | 7236 | sì |
| compiled | 60 | 60 | sì |
| t1 | 6420 | 6420 | sì |
| ledger.features | 60 | 60 | sì |
| ledger.epochs | 1 | 1 | sì |
| pulse_events | 719 | 719 | sì |
| pulse_runs | 354 | 354 | no (252 righe; campi ['n_events']) |
| pulse_calibration | 13 | 13 | sì |
| review_items | 5009 | 5009 | no (564 righe; campi {'detail': 564, 'input_hash': 564}; tipi {'protective_breach_intraday': 467, 'target_reached_intraday': 97}) |
| llm_calls | 390 | 390 | sì |

Book di protocollo C, A, B, A0 e X: hash dei record **identici** al run precedente al fix: la correzione è locale al book H.

Archivi diversi: pulse_runs, review_items. I livelli di uscita di H esistono ora già all'EOD, quindi il pulse (che sorveglia A, B, X e H) conta anche gli eventi di prossimità di H, duplicati di quelli di B (conteggio `n_events` dei run), e li unisce nelle voci della coda (elenco `books` del dettaglio). Book di protocollo, eventi persistiti, feature, cache di calcolo e chiamate all'Elfo non cambiano.

**Ledger live (2.6).** `backend/data/agent_ledger_v2.db`: epoche ['d0fa196e7c14ebd2']; righe del book H books 1, control 1, cycles 0, orders 0, fills 0, nav_snapshots 0, waterfall 0, decisions 0, exit_levels 0, positions 0; stato iniziale di H uguale a quello di B. Coda di revisione live `backend/data/agent_review.db`: assente, 0 azioni, 0 override su H. Nessun ciclo registrato per H e nessun override: non c'è storia da correggere, nessun evento `erratum` da aggiungere e nessun riallineamento necessario; il primo ciclo live userà il codice corretto.

*Sorgente: `compare_books` e `book_records` di questo script sui ledger del run rieseguito, del run pubblicato con il codice precedente e del primo run; tabelle dei DB dei run; ledger e coda live aperti in sola lettura.*

## 11. Limiti e passi non implementati

- **Replay completo e endpoint primario** (da `backend/`):
  1. `../venv/bin/python -m agent.replay_v2 snapshot`
  2. `../venv/bin/python -m agent.replay_v2 run --snapshot SHA --from 2023-01-04 --backend ollama --intraday`
  3. `../venv/bin/python -m agent.report_v2 --ledger data/replay_v2/<RUN_ID>/ledger.db` (primario: media di d_t = r_B − r_A sulle sedute successive al cutoff dell'LLM, test HAC unilaterale al 5%).
- Il trial usa l'Elfo simulato a regole: non misura il modello reale (`agent.eval.runner_v2 --backend ollama` è pronto).
- Validazione walk-forward ancora da eseguire.
- M-SSA non integrato.
- Finestra di prova di 60 sedute: statistiche operative, non inferenziali.

## 12. Dichiarazione di chiusura

> Con questo report l'architettura Elfo DSS v2 è formalmente chiusa. Sistema di ricerca e supporto decisionale su portafogli simulati. Non esegue ordini reali e non fornisce raccomandazioni personalizzate.
