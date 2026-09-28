# Fase 1 — report del GATE 1

## Contenuto della fase

| Passo | File | Contenuto |
|---|---|---|
| 1.1 | `backend/agent/agent_config.json`, `backend/agent/config.py` | Config con `"enabled": false`. Validazione pydantic con tutti i campi obbligatori e campi extra vietati; hash SHA-256 del JSON canonico; URL LLM ammessi solo su `127.0.0.1`. |
| 1.2 | `backend/execution/accounting.py` | `apply_fill` puro, estratto alla lettera. `PaperBroker.py` lo reimporta come `_apply_fill`. Il resto del file è solo riformattato per flake8 (22 righe E501 preesistenti), con SQL e messaggi identici carattere per carattere. |
| 1.3 | `backend/models/allocation/costs.py` | Modello dei costi puro: `fill_price`, `commission_usd`, `fx_rate_on`, `min_trade_value`, `trade_allowed`, `round_trip_cost_bps`, `effective_spread`, `impact`. |
| 1.4 | `backend/agent/ledger.py` | Ledger SQLite (WAL, `synchronous=NORMAL`, `threading.RLock`, transazioni `BEGIN IMMEDIATE`) con più book nello stesso DB. |
| Infrastruttura | `backend/pytest.ini`, `backend/tests/conftest.py`, `.gitignore` | `pytest.ini` registra il marker `ollama` e aggiunge `pythonpath = .`, così funziona anche il comando `pytest` di CLAUDE.md. `conftest.py` salta i test `ollama` salvo `RUN_OLLAMA=1`. `.gitignore` copre `agent_ledger.db*`, `agent_features.db*` e `data/replay/`. |

Decisioni del GATE 0 registrate in config (`features.gate0_decisions`): D1, D2, D3, D4, D5, D7, D8, D10, D11.
- **D5:** l'ho interpretata come approvazione dell'estensione additiva `near_crossings_by_pair`, da implementare in Fase 2. Se invece volevi limitarti alla coppia (0,1), basta impostare `features.qd_crossing_pairs = "ground_pair"`.
- **D9:** resta aperta (macchina con la GPU per l'Elfo).

## Schema del DB (`backend/data/agent_ledger.db`, env `AGENT_LEDGER_DB`)

Le tabelle contabili non contengono timestamp d'orologio: l'hash dello stato è deterministico. Il path di PaperBroker (default ed env `PAPER_BROKER_DB`) viene rifiutato all'apertura.

| Tabella | Chiave | Colonne |
|---|---|---|
| `books` | `book` | initial_nav, currency, created_session, description, cash |
| `positions` | `(book, ticker)` | qty, avg_cost, last_mark |
| `orders` | `order_key` = `book:as_of:ticker` | book, as_of, ticker, qty (azioni con segno), target_weight, valid_for_session, status (PENDING / FILLED / EXPIRED / REJECTED), filled_qty, reason, note |
| `fills` | `order_key` | book, ticker, session, qty, open_price, fill_price, commission_usd, slippage_usd, realized_usd, eurusd |
| `nav_snapshots` | `(book, as_of)` | cash, positions_value, nav, peak_nav, drawdown |
| `cycles` | `(as_of, book)` | epoch_id, status, config_hash, prompt_hash, compiler_version, model_fingerprint, detail |
| `epochs` | `epoch_id` | model_fingerprint, prompt_hash, compiler_version, config_hash, seed, anonymization (JSON), opened_as_of |
| `features` | `(as_of, epoch_id)` | payload (JSON) |
| `llm_calls` | `(as_of, book, attempt)` | epoch_id, prompt_hash, raw_text, parsed, valid, violations, telemetry |
| `decisions` | `(as_of, book, ticker)` | w_cur, w_a, w_b, w_final, stance, reason_code, evidence, binding, action |
| `risk_events` | `(as_of, book, kind, subject)` | detail |
| `control` | `book` | halted, reason, as_of |
| `heartbeat` | `id = 1` | ts (orologio, escluso dall'hash), pid, as_of, note |

Regole di esecuzione in `settle_session`:
1. Un ordine PENDING di una sessione passata diventa EXPIRED e non viene mai eseguito in ritardo.
2. Se manca la barra del giorno, l'ordine diventa EXPIRED (`no_bar`). Se manca il cambio EURUSD, gli ordini della sessione diventano REJECTED (`no_fx_rate`).
3. Le vendite si eseguono prima degli acquisti. Una vendita oltre la posizione è REJECTED (`exceeds_position`).
4. Se la cassa non basta, tutti gli acquisti si scalano dello stesso fattore e si arrotondano per difetto ad azioni intere. Poi, se serve, si tolgono singole azioni partendo dal nozionale più grande: il ciclo è deterministico e ha un assert di terminazione. Un acquisto scalato a 0 è REJECTED (`insufficient_cash`); uno parzialmente eseguito è FILLED con `reason = scaled_to_cash`.

## Test

| File | Test | Esito |
|---|---|---|
| `test_agent_accounting.py` | 10 casi nominali, valori attesi, 5000 casi casuali contro la copia verbatim, reimport verificato con `ast`, PaperBroker su DB temporaneo | 14 superati |
| `test_allocation_costs.py` | Simmetria buy/sell, monotonia in Q, fill = Open con costi nulli, formula, floor dello spread, fallback del cambio e fill fallito, trade minimo, round-trip, input invalidi | 9 superati |
| `test_agent_config.py` | Caricamento e dump = file, hash canonico (indipendente da ordine e spaziature) e sensibile ai valori, 5 URL non locali rifiutati, 20 violazioni di dominio, chiavi extra rifiutate, elenco dei pending | 30 superati |
| `test_agent_ledger.py` | I criteri 1–8 della sezione 1.5, dettagliati sotto | 15 superati (32 s) |

Dettaglio dei criteri di `test_agent_ledger.py`:
1. NAV = cassa + Σ q·mark.
2. ΔNAV = Σ realizzato + Δ non realizzato − Σ commissioni, a tolleranza relativa 1e-9.
3. Round-trip: con costi nulli il NAV non cambia; con i costi la perdita è esattamente Σ commissioni + Σ slippage.
4. Idempotenza: rieseguire lo stesso batch lascia invariato l'hash di tutte le tabelle, e una chiave uguale con contenuto diverso solleva `LedgerConflict`.
5. Determinismo: due ledger nuovi sono identici bit per bit.
6. **2000 sequenze casuali** (4 passi, 5 titoli, target fino a 1,6× il NAV, 5% di tentativi di vendita allo scoperto): q ≥ 0 e cassa ≥ −1e-9 sempre. Sia il rifiuto delle vendite oltre la posizione sia lo scaling di cassa vengono esercitati.
7. Vendite che finanziano gli acquisti nello stesso batch, scaling proporzionale, rifiuto delle vendite eccessive, scadenza (mai eseguita in ritardo), barra mancante, cambio mancante, halt e riarmo, WAL attivo.
8. Guardia sul path di PaperBroker (default ed env), override di `AGENT_LEDGER_DB`. Test sul sorgente: `agent/` non importa `execution.PaperBroker` né `ib_insync` e non contiene `placeOrder`.

**Totale Fase 1: 68 test verdi.**

**Suite backend completa** (`python -m pytest tests/`, 5 min 27 s): **526 superati** (458 della baseline + 68 nuovi), 5 falliti preesistenti (4 in `test_dislocation_hunter`, 1 in `test_markov_backtest`), 1 errore di raccolta preesistente (`test_quant_api`, D10). Nessun fallimento nuovo. Il frontend non è stato toccato.

## Esempio numerico: acquisto del 10% del NAV di un titolo a 400 USD

Parametri reali di MSFT al 2026-09-25 (snapshot della Fase 0):

| Parametro | Valore |
|---|---|
| EURUSD | 1,13748 |
| CS medio a 21 sedute | 43,5 bps → spread 43,5 bps |
| σ̂₁ | 0,0240 |
| ADV | 11,1 miliardi di USD |
| NAV | 50.000 USD |

| Voce | Valore |
|---|---|
| Azioni | ⌊5.000/400⌋ = **12**, nozionale 4.800 USD |
| Commissione | 2,95 EUR × 1,13748 = **3,3556 USD** = 6,99 bps |
| Semi-spread | 21,75 bps |
| Impatto | 0,0240·√(4800/1,11·10¹⁰) = 0,16 bps |
| Prezzo di fill | 400 × (1 + 0,002175 + 0,0000158) = **400,8764 USD**; slippage 10,52 USD = 21,91 bps |
| **Costo one-way** | **28,90 bps**; uscita di cassa 4.813,87 USD |
| Round-trip (`{{COST_BPS}}`) | 57,80 bps |
| Trade minimo | commissione/20 bps = **1.677,78 USD = 3,36% del NAV** |

Sul trade minimo: ogni variazione di peso sotto il 3,4% del NAV non si esegue, uscite complete escluse. Con 16 titoli e pesi del core intorno al 6% il book risulterà molto inerziale. È una conseguenza della regola approvata, non una scelta nuova: la segnalo perché sia visibile.

## Nessuna regressione su PaperBroker

`apply_fill` è identica alla versione precedente su 5000 casi casuali e sui 10 casi nominali (apertura, incremento, riduzione, chiusura e flip, lunghi e corti). `PaperBroker` la reimporta (`_apply_fill is apply_fill`), e un buy/sell su DB temporaneo produce PnL realizzato, cassa e posizioni attesi. Nel repository non esistono altri test di PaperBroker. La suite completa resta invariata: 526 superati, soli fallimenti preesistenti.

## `agent_config.json` e hash

**SHA-256 (JSON canonico): `a8f15756ff160ca0f6316fb975a2b862605f5ce64bda96d9f8d53c163a1b2057`**

Il contenuto completo è nel file `backend/agent/agent_config.json` (commit di questa fase). Sezioni:

| Sezione | Contenuto |
|---|---|
| `storage` | DB, variabili d'ambiente, WAL |
| `llm` | 127.0.0.1, `qwen2.5:14b` Q4 → `elfo-qwen2.5-14b`, num_ctx 8192, T = 0, seed 20260928, k = 1, 1500 token, timeout 2/180 s, `pinned_fingerprint = null` fino alla Fase 3 |
| `authority` | Stance e griglia del gross |
| `universe` | 16 simboli, leva di TQQQ e SOXL |
| `costs`, `limits`, `parameters` | Valori della sezione C |
| `schedule` | 17:30 America/New_York, lun–ven, coalesce, grace 6 h, un'istanza, heartbeat 60 s, niente sentinella |
| `anonymization`, `prompt_memory`, `protocol` | Come da blueprint |
| `features` | GAP_Z abilitata; RV_ALARM = H_vol; W = 252; ancora della storia 2021-01-04; soglie d'allarme W = 252 da calibrare (`null`); cluster con Λ = 0; tutte le coppie di livelli per gli attraversamenti; Magnus-4 disattivato |

## Parametri `pending_approval` (valori proposti)

| Percorso | Valori |
|---|---|
| `protocol.llm_training_cutoff` | 2024-09-19 (rilascio di Qwen2.5) |
| `exposure` | a = 0,25; b = 0,5 |
| `haircuts` | RV_ALARM ×0,5; ν̂ nel decile superiore (quantile 0,9 su 252 sedute) ×0,75; LZ_EXP > 2 ×0,75; z > 2 dell'energia CWT su \|r\| in banda [2, 8] (storia a 252 sedute) ×0,75 |
| `liquidity` | ℓ_i = w_max·min(1, 30 bps/ŝp_i); partecipazione ≤ 1% dell'ADV |
| `operations` | DD_WARN = 10%; ℓ_QD = 21; riferimento di GAP_Z ogni 21 sedute su 756 (36 punti, corrente escluso) |
| `labels` | MODE_STRESS 0,2 / 0,5; ILLIQ 10 / 30 bps; LZ_EXP 2; GAP_Z 2 |
| `computation` | k ∈ {2,…,5} con eigengap; annualizzazione √252; σ̂₁ su 63 sedute con ddof 1; ADV = media di Close·Volume su 21 sedute |
