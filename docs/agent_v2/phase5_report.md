# Elfo DSS v2 — report della Fase 5 (coda di revisione, Context Provider, bridge verso l'Advisor)

## Moduli

**`agent/review.py`** (iniziato in Fase 3 e completato qui):
- **Priorità:** formula del §3.4 con i termini registrati nella voce, per il tooltip. A parità si ordina per ticker.
- **Ciclo di vita:** `new → acknowledged → accepted | rejected | noted`. Le transizioni non valide e le azioni su voci scadute vengono rifiutate.
- **Scadenze:** le voci intraday scadono all'EOD della seduta, quelle EOD all'EOD successivo.
- **Azioni:** `review_actions` registra timestamp, nota, stato prima e dopo, `in_h_window`.
- **Audit (ADR-10):** ogni voce porta epoca, hash della config, hash dell'input e versione del codice.
- **Book H:** `rejected_divergences(session, deadline)` restituisce le sole divergenze rifiutate entro le 09:00 di New York della seduta successiva. È l'unico input dell'analista che il ciclo legge.

**`agent/readonly_v2.py`:** viste in sola lettura (URI `mode=ro`) su ledger, feature store, archivio intraday, coda e cache di mercato.
- Panoramica: stato, epoca (senza la mappa anonima), ultimo EOD e ultimo pulse, freschezza dei dati, halt, regime globale, book.
- Universo, NAV, livelli di uscita e `meta`, cioè tutte le soglie mostrate nei tooltip, lette dalla config e dalla calibrazione attiva.
- **Attention Router** (ADR-02), deterministico: 4 se detenuto, 3 se in uscita o in cooldown, 2 per un flag di rischio, 1 per un segnale non nullo, 1 per un outlier topologico (z della distanza di correlazione media ≥ 2 sulla covarianza del ciclo). "Focus" = i 25 punteggi positivi più alti.

**`services/elfo_context.py`** (ADR-06):
- **Contesto:** si costruisce solo dai record persistiti. Per ogni ticker della domanda (al più 3) contiene: cascata dei book, stance, feature con etichette e motivi dei null, livelli di uscita, eventi pulse, ultime 10 decisioni su B, voci di revisione. Senza ticker contiene il contesto globale e le prime 5 voci aperte. A tutto si aggiunge l'estratto del glossario (`frontend/src/lib/agentGlossary.json`, Fase 6).
- **Estrazione dei ticker:** token maiuscoli dell'universo in ordine di apparizione. Un ticker di una sola lettera (C, T, V) conta solo con il `$` (`$C`), perché "C" è anche il nome di un book.
- **Limite di 6000 token stimati:** si eliminano voci intere, mai modificate, in quest'ordine: liste più corte, book facoltativi, uscite di A, liste ancora più corte, glossario, ultimi asset. Quello che è stato tolto viene elencato in `truncated`.
- **Validatore di grounding:** confronta ogni numero della risposta con quelli del contesto (uguaglianza ai decimali mostrati, oppure scarto ≤ 0,5%).
  - Le percentuali si confrontano anche divise per 100; un prezzo può corrispondere a un livello in log; si accettano i separatori decimali italiani e inglesi.
  - Non si controllano gli interi fino a 31 senza % (conteggi di sedute e giorni), date, ore e identificatori (A001, P3).
- **Protezioni:** token bucket da 10 richieste/min; cache da 10 minuti per (hash della domanda e della storia, hash del contesto).
- **Audit:** `backend/data/agent_advisor_audit.jsonl` registra solo metadati e hash, mai il testo. È un file e non un DB, quindi N2 vale sugli archivi.

**`services/quant_agent.py`** (solo aggiunte: 0 righe esistenti modificate, verificato con diff):
- `ELFO_EXPLAIN_SYSTEM_INSTRUCTION` alla lettera, `_elfo_explain_model()` ed `elfo_explain_stream(question, context, history)`;
- stesso client e stesso modello (`gemini-2.5-flash`), stesso formato SSE (`context`, `delta`…, `grounding` con `unverified`, `done`);
- nessuna scrittura in `journal/entries.json`.
- flake8: i 23 messaggi preesistenti restano (il file è additivo), le righe nuove sono pulite. La riga lunga del testo verbatim ha un `noqa` sulla stringa.

## Route (sottili, `routes/agent.py` e `routes/quant_agent.py`)

| Route | Contenuto |
|---|---|
| `GET /api/agent/review-queue?status=&since=` | voci ordinate per priorità, con lo stato effettivo (scadute comprese) |
| `POST /api/agent/review-queue/{id}/action` | `{action: acknowledge\|accept\|reject\|note, note}`. Risposte: 404 voce inesistente, 409 voce scaduta o transizione non valida, 422 azione sconosciuta |
| `GET /api/agent/assets/{ticker}/explain?as_of=&book=` | payload del drawer: gli stessi record del contesto dell'Advisor, più la storia dei livelli e le chiusure |
| `GET /api/agent/pulse?since=` | eventi, run, calibrazione attiva |
| `GET /api/agent/exits?book=` | livelli dell'ultimo ciclo con provenienza |
| `GET /api/agent/meta` | soglie e parametri per l'interfaccia |
| `GET /api/agent/v2/overview`, `/v2/universe`, `/v2/nav` | viste per l'interfaccia della Fase 6 |
| `POST /api/quant-agent/elfo-ask` | SSE. Risposte: 503 senza chiave Gemini, 429 oltre il rate limit |

Le route mutanti restano due: halt (v1) e azione di revisione. `elfo-ask` è un POST che non modifica gli archivi.

## Test

| File | Test | Contenuto |
|---|---|---|
| `test_agent_v2_review.py` | 4 | formula della priorità; ciclo di vita, scadenza, transizioni, audit delle azioni; **N3**; H applica solo i rifiuti dentro la finestra |
| `test_agent_v2_advisor.py` | 11 | **F2**; contesto senza ticker; estrazione dei ticker; limite di dimensione; grounding; streaming con Gemini mockato e nessuna scrittura nel journal; **N2**; rate limit e cache; token bucket; azioni via route; contratto JSON di tutte le route v2 |

- **N3:** due ambienti identici con 6 cicli ciascuno; nel secondo l'analista rifiuta una divergenza alle 18:05 (dentro la finestra) e un'altra alle 09:30 della seduta dopo (fuori finestra). C, A, B, A0 e X restano byte-identici, H cambia. Nella cascata di H l'asset rifiutato in finestra ha la causa `analyst: reject` e il peso di A; quello rifiutato in ritardo è identico al caso senza azioni.
- **F2:** per due ticker, ogni campo della cascata, delle uscite, delle feature, delle decisioni e degli eventi del contesto coincide con il record letto dal ledger e dagli archivi.
- **N2:** 50 richieste `elfo-ask` via route con Gemini mockato. Restano invariati gli hash di ledger (tutte le tabelle), coda, archivio intraday, cache di mercato e feature store, e anche `journal/entries.json`. L'audit ha 50 righe senza il testo.
- **Rate limit:** 3/min dà 200, 200, 200, 429, con una sola voce in cache.
- **Azioni via route:** voce scaduta → 409; voce viva → `accept` 200, poi `reject` 409; azione sconosciuta → 422; id inesistente → 404.
