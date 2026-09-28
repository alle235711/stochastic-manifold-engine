# Fase 0 — report del GATE 0

Snapshot dei dati: sessione del 2026-09-25. Script riproducibili in
`backend/agent/diagnostics/`, eseguiti con `cd backend && ../venv/bin/python -m agent.diagnostics.<nome>`:

| Script | Contenuto | Output |
|---|---|---|
| `dump_contract` | 0.2 | `phase0/*_keys.json`, `contract_checks.json` |
| `gap_test` | 0.3 | `phase0/gap_test.json` |
| `descriptive` | 0.4 | `phase0/descriptive.json` |
| `llm_probe` | 0.5 | `phase0/llm_probe.json` |

I dati passano da una cache locale in `agent/diagnostics/.cache/`, ignorata da git. Nessun modulo esistente è stato modificato.

## 1. Stato git e base scelta

- **Working tree.** Contiene due soli file tracciati modificati: `.logs/backend.log` e `backend/journal/metric_ranges.json`. Sono artefatti che il backend scrive quando gira (log e journal delle metriche con timestamp al minuto), non lavoro in corso. Non li ho toccati né committati. Vedi D11.
- **Branch.** Tutti i branch locali sono allineati a `origin`, quindi non c'è stato niente da pubblicare:

  | Branch | Commit |
  |---|---|
  | `main` | 4ba2f9e |
  | `claude/metric-graph-spectrum` | 4ba2f9e |
  | `claude/behavioral-sentiment-parameter-field` | d1ce6f3 |
  | `claude/wavelet-cwt` | 2d73b60 |
  | `claude/quantum-dynamics` | c2b3f4f |
  | `claude/rough-volatility` | 70a55b1 |

- **Moduli per ref.** Nessun ref li contiene tutti e quattro:

  | Ref | metric_graph | wavelet | quantum_dynamics | rough_volatility |
  |---|---|---|---|---|
  | `origin/main` | sì | — | — | — |
  | `claude/wavelet-cwt` | sì | sì | — | — |
  | `claude/quantum-dynamics` | sì | — | sì | — |
  | `claude/rough-volatility` | sì | sì | — | sì |

  `origin/main` e `claude/wavelet-cwt` sono antenati di `claude/rough-volatility`; `claude/quantum-dynamics` no.
- **Base.** `claude/execution-agent` nasce da `claude/rough-volatility` (70a55b1). Poi c'è un merge `--no-ff` di `claude/quantum-dynamics` (92b320e) senza conflitti: quel branch aggiunge solo 12 file nuovi.

## 2. Baseline dei test (sulla base 92b320e)

- **Backend** (`python -m pytest tests/`, in 5 min 02 s): **458 superati, 5 falliti, 1 errore di raccolta.**
  - Fallimenti noti: 4 in `test_dislocation_hunter`, 1 in `test_markov_backtest`.
  - Differenza rispetto all'elenco della specifica: `test_screener_tier_c` **passa** (8/8).
  - `test_quant_api.py` va in errore di raccolta: legge `os.environ["REACT_APP_BACKEND_URL"]` a livello di modulo (è un test d'integrazione verso un backend vivo). Problema d'ambiente preesistente. Vedi D10.
  - Il comando di CLAUDE.md (`../venv/bin/pytest tests/`) non trova il package `models` perché `backend/` non è in `sys.path`; con `python -m pytest` funziona.
- **Frontend** (`CI=true yarn test --watchAll=false`): **9 suite, 40 test, tutti verdi.**

## 3. Contratto di output

Dettaglio in `docs/agent/model_output_contract.md`. In sintesi:

- **FOUND**: Ĥ_ret e SE trailing, Ĥ_vol / identificabilità / SNR trailing, stato degli allarmi; s_j, dj, ω₀, C_δ, COI, α̂; banda 2–8 su |r|; attraversamenti (0,1), etichette vertice↔ticker, fedeltà adiabatica, opzione `sensitivity=False`; E_0…E_5, etichette, lunghezze degli archi; OHLCV ed EURUSD.
- **DERIVABLE** con funzioni pure esistenti:
  - identificabilità di H_ret (SE ≤ 0,10) e storia di ν̂ (SNR·σ_ε);
  - W complesso e σ² via `wavelet_transform.cwt.cwt`; quota di energia 2–8;
  - v, P_LZ e P̂ degli attraversamenti, autovettori u_k e u_{k+1} ai vertici, ricostruiti con `h0_from_returns`, `build_potential_series`, `ZOHProvider` e `track_levels`;
  - valori ai vertici delle autofunzioni del grafo (`n_sample_modes = 6`, estremi degli archi; coerenza verificata, scarto 0);
  - correlazione clippata (`build_metric_graph_topology`) e spread di Corwin–Schultz giornaliero (`corwin_schultz_daily`: NaN se la coppia non è valida, negativi → 0).
- **MISSING**, un solo punto e non bloccante: gli attraversamenti per le coppie di livelli (k, k+1) con k ≥ 1. Il modello li cerca solo su (0,1). Estensione additiva proposta: `adiabatic.near_crossings_by_pair` più `return_crossing_vectors` opzionale. Vedi D5.
- **φ₀ strettamente positivo su tutti i vertici: sì** (minimo 3,5·10⁻⁵). Però è localizzato su MARA e RIOT. Vedi D3.
- **Runtime con le opzioni del daemon:**

  | Modello | Tempo |
  |---|---|
  | Rough vol (W = 252, 1260 sedute) | mediana 6,4–8,8 s per ticker, p95 9,5 s |
  | Wavelet | 0,16 s |
  | Dinamica quantistica, solo ZOH | 0,15 s (p95 0,24 s) |
  | Dinamica quantistica con Magnus-4 | 0,73 s |
  | Grafo metrico con 6 modi campionati | 2,6 s |

## 4. Test pre-registrato 0.3: gap spettrale e integrazione — **ENABLE**

| Analisi | Campioni | ρ_s | IC 95% (MBB, blocco 12, 5000 repliche, seed 20260928) | Esito |
|---|---|---|---|---|
| **Primaria**: 14 simboli, dal 2017-04-18 al 2026-09-25 | 114 | **0,728** | **[0,375; 0,845]** | **ENABLE** |
| Secondaria: 16 simboli, dal 2022-01-18 | 57 | 0,433 | [0,009; 0,609] | (descrittiva) |
| Secondaria: ρ̄ sulle ultime 63 sedute | 114 | 0,503 | [0,153; 0,642] | (descrittiva) |

Decisione secondo la regola pre-registrata: **ENABLE di GAP_Z** (ρ_s ≥ 0,3 e limite inferiore > 0). Un gap più ampio va con una correlazione media più alta, coerentemente con la lettura "high = asset che si muovono insieme".

Diagnostica degli archi (primaria):
- **Lunghezze degli archi:** min 0,50; mediana 0,72; p95 1,05; max 1,36.
- **Coppie con |ρ| > 0,95:**
  - QQQ/TQQQ è presente in 114 finestre su 114 (ρ ≈ 0,9995);
  - SPY/QQQ e SPY/TQQQ in 36 su 114;
  - MSFT/QQQ in 6 su 114.
- **Nessuna contrazione di archi.** Dopo il clipping MP la distanza QQQ/TQQQ non scende sotto δ = 0,02: l'arco più corto dell'intero campione è 0,50.
- **Le coppie duplicate non dominano lo spettro basso.** Quota mediana della massa dei vertici duplicati nei modi 0, 1 e 2: 0,0001, 0,093 e 0,033, contro una quota di vertici pari a 0,125.

## 5. Diagnostiche descrittive 0.4

**Storia dei dati**
- Prima data comune dei 16 simboli: 2021-01-04 (SOFI).
- Il vincolo per i 14 simboli a storia lunga è RIOT: 2016-03-31.
- **Finestra di replay**: dal 2023-01-04 al 2026-09-25, **935 sedute**. L'inizio è la data comune più 252 sedute più 252 di riscaldamento per la rough vol con W = 252.
- **Con GAP_Z abilitata**, il riferimento completo (36 gap su 756 sedute, più la finestra di 252) è disponibile dal **2025-01-07**; prima GAP_Z vale `None`.
- **Sedute successive al cutoff 2024-09-19: 505**, dal 2024-09-20.

**Rough volatility sulla finestra di replay**
- **H_ret** identificabile nel 100% delle coppie (ticker, data), con SE mediano 0,054.
- **H_vol** identificabile nel 61%.
- **Allarme H_vol** attivo nel 12% delle coppie.
- **τ̂² > 0 solo nel 40% delle date**, con mediana τ̂² = 0. Il fattore di contrazione mediano è 0 nel complesso e 0,26 quando τ̂² > 0. La dispersione cross-sezionale di Ĥ_ret (0,047) è pari all'SE, quindi **ŝ_H sarà esattamente 0 in circa il 60% delle date** e fortemente contratto nelle altre.

**Core inverse-vol**
- Pesi correnti: SPY 18,3%, IWM 17,4% e QQQ 10,7% sono sopra w_max (**3 vincolati**). SOXL è il più basso con 1,6%.
- La vol ex-ante del core ha mediana 22% dopo il box (Σ con clipping MP, cadenza mensile), con un picco del 43% ad aprile 2025.
- **σ* = 15% è vincolante nel 100% dei mesi**; gross medio risultante 0,59.
- Esposizione nozionale media 0,67, con TQQQ e SOXL contati ×3.

**Dinamica quantistica (12 date mensili, ottobre 2025 – settembre 2026)**
- **S_QD ≤ 0,004 in tutte le date** (zero in 9 su 12).
- Fra 0 e 34 attraversamenti per data di calcolo; la fedeltà adiabatica va da 0,06 a 0,86.
- **P̂/P_LZ** su 181 attraversamenti: mediana 0,007, **fuori da [0,5; 2] nel 99%**. P_LZ vale 0,2–0,5, mentre P̂ ≈ 10⁻³: i minimi giornalieri del gap non si comportano come attraversamenti di Landau–Zener. Vedi D4.

**Runtime e costo del replay**
- Un ciclo completo sul basket costa circa **148 s**, quasi tutti di rough vol (16 × 8,8 s).
- Ricalcolare ogni modello per ogni data del replay costerebbe circa **38,5 ore**.
- Con la rough vol calcolata una sola volta sull'intera storia (le stime trailing sono causali) il costo scende a circa **2,4 min più 2,1 ore** per gli altri modelli per data. Vedi D8.

## 6. Sonda LLM 0.5 (non bloccante)

- **Questa macchina non è l'hardware di riferimento:** GPU Intel Iris Plus integrata, **nessuna NVIDIA** (`nvidia-smi` assente), **7 GB di RAM**, 8 core.
- **Ollama non è installato.** `qwen2.5:14b` in Q4 (circa 9 GB) qui non entrerebbe nemmeno in RAM.
- Smoke test non eseguito. Comandi da eseguire sulla macchina con la GPU da 16 GB:

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:14b
cd backend && ../venv/bin/python -m agent.diagnostics.llm_probe   # smoke test json_schema
```

## 7. Domande aperte

- **D1 — RV_ALARM.** Propongo lo stato dell'allarme su H_vol (`regimes.H_vol.state[-1] ≠ 0`), coerente con il dizionario del prompt ("volatility-regime alarm"). Serve una conferma, o l'OR con l'allarme H_ret.
- **D2 — Soglie degli allarmi con W = 252.** I default (z_in 2,0, m 10, z_out 1,0) sono calibrati per W = 126. Propongo di eseguire una volta `calibrate_alarm(window=252)` in Fase 2 e passare le soglie via `params` dall'agent config, senza toccare `models/`.
- **D3 — φ₀ localizzato con Λ = 1.** Lo stato fondamentale è concentrato su MARA e RIOT, i più illiquidi; altrove φ₀ va da 10⁻⁴ a 10⁻². L'embedding y = u_k/φ₀ è mal condizionato e i cluster rifletterebbero la localizzazione del potenziale, non la struttura di correlazione. Proposta: calcolare i cluster sul grafo con Λ = 0, dove φ₀ è costante e l'embedding spettrale è quello classico, e tenere GAP_Z sui default del servizio (Λ = 1) come pre-registrato. Serve un'approvazione.
- **D4 — S_QD praticamente nullo.** Con b = 0,5, S_QD sposterebbe g al massimo di 0,002. Il flag `non_isolated` scatterebbe sul 99% degli attraversamenti. Mantengo la feature così com'è (solo rischio, innocua) o la rivediamo?
- **D5 — Coppie k ≥ 1.** Limitare S_QD ed e_i agli attraversamenti (0,1) oppure approvare l'estensione additiva `near_crossings_by_pair`? Nelle 12 date mensili la fedeltà sul livello 0 varia fra 0,06 e 0,86.
- **D6 — ŝ_H spesso nullo.** Con τ̂² = 0 nel 60% delle date, il segnale direzionale della rough vol tace spesso. È solo informativo, nessuna azione proposta.
- **D7 — σ* sempre vincolante.** Il gross del core resta intorno a 0,6. I book C, A e B saranno quindi strutturalmente con circa il 40% di cassa. Confermi σ* = 15%?
- **D8 — Costo della rough vol.**
  - Per il replay propongo di calcolare le serie trailing una sola volta per ticker: sono identiche, perché causali.
  - Per la coerenza fra live e replay, propongo di ancorare l'inizio della storia della rough vol (riferimento di H_vol e isteresi degli allarmi) alla data comune, invece di un lookback mobile di 1260 sedute.
- **D9 — Hardware LLM.** Su quale macchina gireranno daemon ed Elfo? Qui le parti della Fase 3 che richiedono il modello reale non possono girare.
- **D10 — Fallimenti noti.** Conteggio `test_quant_api` (errore di raccolta per una variabile d'ambiente mancante) come preesistente, al posto di `test_screener_tier_c`, che qui passa?
- **D11 — Artefatti di runtime.** Posso considerare il working tree "pulito" nonostante i due file di runtime, oppure preferisci che li gestisca in altro modo (ad esempio `git update-index --skip-worktree` o `.gitignore`)?
- **D12 — Cambio EURUSD.** Le barre yfinance di `EURUSD=X` includono la domenica e la giornata in corso. Per il giorno del fill userò l'ultima barra con data non successiva al fill, come da specifica.
