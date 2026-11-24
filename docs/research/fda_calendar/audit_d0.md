# Audit del codice D0 (fda_calendar) - sola lettura

Pacchetto: `backend/research/fda_calendar/`. Nessun file del pacchetto modificato. Test eseguiti: `tests/test_fda_calendar.py` 31 passed. Nessun accesso alla rete; `backend/data/` solo conteggio righe. I riferimenti sono `file:riga` del file sorgente.

Esito in breve: nessun percorso trovato che faccia entrare in una tabella documenti/righe FDA/fatti XBRL datati >= 2026-08-01. Trovati invece: 1 clausola `except Exception` che potrebbe inghiottire `HoldoutViolation` (latente), 1 uso di informazione successiva nel collegamento di rinvio (calendar.py), 1 scostamento dalla pre-registrazione (frames), e alcuni punti DUBBIO.

## 1. Cut-off

| Parser | Riga | Verdetto |
|---|---|---|
| `parse_efts`: `cutoff.keep(file_date)` dentro il loop prima dell'append | parse.py:30 | OK |
| `_filings_block`: `keep(filingDate)` poi controllo su data UTC di `acceptanceDateTime`, prima dell'append (vale per recent e pagine `files`) | parse.py:76, 79 | OK |
| `parse_frame`: `keep(end)` nel loop | parse.py:131 | OK (ma vedi 6.d: filtra sulla data fine periodo, non sulla data di deposito) |
| `parse_drugsfda`: `keep(SubmissionStatusDate)` nel loop su Submissions.txt, riga senza data scartata (`undated`) | fda.py:85 | OK. Applications/Products non hanno date e sono uniti solo alle submission tenute |
| `harvest.stage_hits`: finestre trimestrali con `assert_window` (fine < cut) + `assert_clean` | harvest.py:42-54, 82 | OK |
| `harvest.stage_filings` / `stage_outcome`: `assert_clean`, `assert_window`, finestre troncate a cut-1 | harvest.py:138, 148-158 | OK |
| `build.mentions_from`: `keep(acceptance_utc[:10])` per documento + `assert_clean` finale | build.py:38, 82 | OK |
| `outcome.pick_outcome` | outcome.py | OK per costruzione: lavora solo su documenti gia' passati da parse (nessun parser proprio) |
| `parse_header_acceptance` (solo V0) | parse.py:121 | OK: non crea righe, campiona accession gia' tagliate |

UTC contro ET. `cutoff.as_date` converte i datetime con tz in UTC; per le stringhe usa i primi 10 caratteri. Per `acceptance_utc` e' quindi la data UTC; per `filingDate`/`file_date` e' la data ET di EDGAR.
- Un documento accettato il 2026-07-31 dopo le 20:00 ET (= 2026-08-01 UTC) viene SCARTATO (provato: `keep("2026-08-01T00:30:00+00:00")` = False). Non entra mai nulla di troppo: il taglio e' piu' severo di quello ET. OK sul piano del leak.
- In pratica dopo le 17:30 ET EDGAR assegna `filingDate` al giorno lavorativo successivo (2026-08-03 per un venerdi' 07-31), quindi `keep(filingDate)` lo scarta gia' prima: i due controlli sono coerenti. Perdita residua: documenti dei moduli con scadenza 22:00 ET accettati 07-31 20:00-22:00. Trascurabile per 8-K/10-Q/10-K/S-1. DUBBIO solo come perdita, non come leak.
- `cutoff_date()` = min(rules.CUTOFF, holdout_start()); verificato = 2026-08-01.

`except` e HoldoutViolation (`HoldoutViolation` deriva da `RuntimeError`, `crypto/holdout.py:39`):
- `__main__.py:108` `except Exception`: PROBLEMA latente. Cattura anche `HoldoutViolation`, contro la promessa di `__init__.py:6` e `cutoff.py:5`. Oggi dentro il `try` ci sono solo `c.frame()` e `parse_frame()`, che non sollevano `HoldoutViolation` (usano `keep`, che conta), quindi nessun leak effettivo; ma se si aggiungesse un `assert_clean`/`assert_window` li' dentro verrebbe silenziato (conta `frame_error`). Va stretto a `edgar.EdgarError`.
- `harvest.py:90, 124, 130` `except edgar.EdgarError`: OK (`EdgarError` e' `RuntimeError` separata, non genitore di HoldoutViolation). Inoltre `_fetch_doc` (riga 90) trasforma ogni errore di rete in riga `error` senza stopparsi: non riguarda il cut.
- `edgar.py:86` `except httpx.HTTPError`, `extract.py:143/192` `ValueError/KeyError`, `parse.py:65` `ValueError`: OK.

## 2. Fusi orari

- `parse._utc` (parse.py:59-67): "Z" -> "+00:00", se naive assume UTC. Coerente con la regola (V0 verificato dalla pre-registrazione). OK.
- `validate.et_to_utc` (validate.py:36): `replace(tzinfo=ZoneInfo)` + `astimezone(utc)`, fold=0. Provati: 2026-07-31 20:30 ET -> 2026-08-01 00:30 UTC; 2026-03-08 01:59 -> 06:59 UTC (EST), 03:00 -> 07:00 (EDT); gap DST primaverile e' saltato correttamente. Unico caso ambiguo: 01:00-02:00 della domenica di novembre (fold=0 = EDT, prima occorrenza): EDGAR e' chiuso la domenica, quindi nessun effetto. OK.
- `v0_compare` confronto al secondo (`< 1 s`) e `pass` richiede n == 30 (validate.py:41-52). OK. Il campione V0 e' tratto solo dalle accession presenti nella storia degli eventi (`__main__.py` cmd_v0), non da tutti i filing: DUBBIO minore sulla rappresentativita'.
- Stringhe ISO: i confronti `<=`/`>`/min fra `instant_utc` sono lessicografici (calendar.py:60, 91, 156). Valido perche' tutte hanno formato `isoformat()` UTC `+00:00`; il caso con frazioni di secondo ordina comunque correttamente. OK, ma dipende dall'uniformita' del formato (nessun controllo).

## 3. Point in time (calendar.py)

a) Istante informativo di una data (`announced_dates`, righe 33-69): minimo `instant_utc` tra i documenti che la rivelano. Non puo' essere anteriore all'accettazione del documento rivelatore. OK. Puo' essere solo piu' tardi del vero (forme 8-K/A, 10-K/A, 424B, 6-K non cercate): conservativo.

b) Collegamento di rinvio (`build_events`, righe 72-): PROBLEMA (moderato). La condizione di timing e' causale (A noto prima di B, riga 91; A non gia' scaduta alla data UTC di B, riga 96; `extension_revealed`/`old_dates` calcolati solo sulle fonti all'istante di B, righe 71-76). Ma la scelta del candidato usa `drug_keys` di A e B accumulati da TUTTE le fonti, anche documenti accettati dopo l'istante di B (righe 57-59, usate a 98-103). Quindi un collegamento A->B, attribuito all'istante di B, puo' dipendere da un nome di farmaco comparso solo in un documento successivo (e dal fatto che `drug_keys` sia vuoto, regola rank 2, o ambiguo, riga 106). `operative_date` (riga 156) e `history` presuppongono che a ogni istante t la catena sia quella conosciuta a t: non e' garantito.

c) Campi a livello di evento: `T` e' la data FINALE della catena (riga 128) mentre `first_instant_utc` e' quello della PRIMA data (riga 131). Chi legge `T` insieme a `first_instant_utc` usa informazione futura (la data del rinvio). I campi corretti sono `T_instant_utc`/`history`/`operative_date`. `lead_days` (riga 162) usa `T_instant_utc` (istante della data finale): corretto. `known_before_T` (riga 148) usa la prima data. DUBBIO di interfaccia: va documentato che `T` da solo non e' point in time.

d) `operative_date` (riga 156): causale se `at_utc` ha lo stesso formato ISO UTC; ritorna l'ultimo link con `known_from_utc <= at`. Monotonia garantita dal filtro riga 91. OK.

e) `lead_days` (riga 162): `T - data UTC dell'istante`. Un documento accettato dopo le 20:00 ET ha data UTC +1, quindi il lead e' sottostimato di 1 giorno al piu': conservativo, OK. Stesso scostamento di un giorno in riga 96 (`b_inst` e' data UTC).

f) Eventi con T gia' passato: `extract.mentions` accetta date fino a `accepted - 400 giorni` (extract.py:268): lo storico (es. 10-K che cita un PDUFA di sei mesi prima) genera eventi con istante > T. Non e' un leak (`known_before_T` False, esclusi da V4 con lead >= 30), ma gonfiano il campione V1 (pool = tutti gli eventi, validate.py:78-80) con eventi non prospettici. DUBBIO.

## 4. extract.py

- La data viene presa solo dalla frase (`mentions(sentence, prev, accepted)`), `prev` non fornisce date. OK in generale. Scostamenti:
  - DUBBIO: `_FDA_CTX` e' soddisfatto anche dalla frase precedente (extract.py:257) e per le parole chiave "target action date" non e' richiesto nella frase (riga 274 lo richiede solo per goal/action); rules.py:41-42 prescrive il contesto FDA "within the sentence".
  - DUBBIO: `text.keyword_sentences` (text.py:74-76) per "frasi" > 1500 caratteri (tabelle appiattite) prende una finestra [k0-600, k0+900] non allineata a frasi: la data entro 220 caratteri dopo la parola chiave puo' venire da una cella/riga adiacente. Contrario a "same sentence".
  - DUBBIO: il tetto `accepted + 3 anni` (extract.py:268) non e' nella pre-registrazione (rules.py cita solo -400 giorni).
- Anno inferito (`day_md`, extract.py:41, 137-147): `_infer_year` usa solo il mese/giorno e `accepted`; sceglie il primo anno in {Y, Y+1} con data >= accepted-7 giorni. Nessuna informazione successiva al documento, tranne il fatto che `accepted` e' `file_date` (data di deposito ET, build.py:40), che puo' essere fino a 3 giorni dopo l'accettazione (venerdi' sera -> lunedi'): lieve anticipo di alcuni giorni nella soglia -7. DUBBIO minore. Piu' rilevante: la data inferita viene marcata `year_inferred` ma non esclusa dal calendario (nessun filtro su `confidence`/`notes` in build.py:34-46 o calendar.py): una data riferita al passato ("il 5 dicembre" in un documento di gennaio) viene spostata in avanti di quasi un anno. DUBBIO (precisione, non look-ahead).
- Il 400-day lower bound usa `file_date`, non l'istante di accettazione: stesso scostamento di pochi giorni.

## 5. validate.py v2_v3

- Criterio hit causale (validate.py:108-111): scarta ogni data con `known_from_utc[:10] >= action_date`, cioe' richiede istante UTC strettamente anteriore al giorno di approvazione. Causale; per documenti accettati il giorno prima dopo le 20:00 ET la data UTC coincide col giorno di approvazione e vengono scartati (conservativo, perdita di 1 giorno). OK.
- Finestre: `gap = approvazione - T`; V2 `-90 <= gap <= 7` e V3 `-30 <= gap <= 3` (validate.py:109-110, 133). Coincidono con rules.py (RECALL_EARLY=90, LATE=7, V3_EARLY=30, V3_LATE=3): nessun off-by-one. Il filtro approvazioni `RECALL_FROM <= action_date < CUTOFF` (riga 90) e' corretto.
- DUBBIO (indulgenza): il match considera QUALSIASI data della storia (anche una data gia' sostituita da un rinvio noto prima dell'approvazione) e sceglie quella con |gap| minimo fra tutti gli eventi del CIK (righe 104-112): non richiede che sia la data operativa a quell'istante, e la selezione del minimo gap migliora V3 (accuratezza) in modo non causale rispetto a "T operativo". La pre-registrazione ("T = nearest qualifying date") lo consente, ma e' un bias ottimistico da dichiarare.
- PROBLEMA (scostamento dalla pre-registrazione): `fda.frames_for_year` (fda.py:117) usa i frame CY(anno-2) e CY(anno-1); rules.py:28-29 e il dict `prereg_d0` dicono solo CY(anno-1)Q1I..Q4I. Il docstring di fda.py:115 descrive anno-2..anno-1, quindi e' l'implementazione ad essere cambiata, non la regola scritta.
- DUBBIO (denominatore, non calendario): il float "ultimo valore per CIK" proviene da frame il cui valore e' quello depositato piu' di recente (anche anni dopo il periodo); filtro `accn` solo per anno < 2026 (fda.py:121). Per approvazioni del 2017 il float puo' derivare da deposito successivo all'approvazione: selezione del denominatore con informazione non disponibile all'epoca. Riduce la purezza di V2 ma non tocca il calendario. Inoltre il filtro `accn` anno >= 2026 elimina anche depositi legittimi di gen-lug 2026 (conservativo).
- Il filtro `end` in `parse_frame` (parse.py:131) lavora sulla data di fine periodo (<= 2026-07-31) e non sulla data di deposito: un fatto con `end` < cut e deposito >= cut non esiste per i periodi annuali a causa del filtro `accn` anno, ma e' protezione indiretta. DUBBIO: affidarsi al solo anno dell'accession.

## 6. Altro

a) `registrants.csv`/`meta` da `parse_submissions` (parse.py:99-110) contengono nome e ticker CORRENTI (dopo il cut-off) e `formerNames`; `survival.py` dichiara di non usare i ticker correnti. Nessun uso nel calendario trovato, ma sono dati con data > cut-off nel store: DUBBIO.
b) `efts_ticker` (parse.py:38-44, usato in build.py:42-43 come `ticker_at_time` di ripiego): il `display_names` di EFTS puo' riflettere il ticker corrente e non quello al deposito. E' marcato `ticker_source`; non entra nell'istante. DUBBIO per D1 (non usare come ticker at-time senza verifica).
c) `by_doc` in `events_from` (build.py:105-106) tiene l'ultima mention per (adsh, goal_date): solo metadati (azienda/ticker), nessun effetto sul calendario.
d) `T >= 2026-08-01` e' ammesso in `events.jsonl` (e' la data prevista rivelata da un documento precedente al cut); `assert_clean` controlla solo l'istante, non T (build.py:82). Coerente con "documento accettato < cut" ma da dichiarare: nessuna riga "datata" dopo il cut e' un documento, ma T lo e'. V4 conta solo T < CUTOFF (validate.py:62-63). DUBBIO di definizione.
e) `outcome.pick_outcome` (outcome.py:49-56): la finestra [T-120, T+45] usa la T finale (nota solo dopo): accettabile perche' e' una etichetta di esito, non un'informazione del calendario; resta da non usarla come feature.
f) `stage_hits`: quando i risultati EFTS toccano il tetto >= 10000 viene sollevato `RuntimeError` (harvest.py:67) invece di troncare: OK (niente righe perse in silenzio). `_fetch_doc` invece perde in silenzio gli errori di documento (conteggiati come `doc:missing_or_error`, build.py:34-35): copertura, non leak.

## Riepilogo verdetti

1 Cut-off nei parser: OK. Taglio UTC/ET: OK (piu' severo, nessun leak). `HoldoutViolation` mai catturata oggi, ma `__main__.py:108` (`except Exception`) la catturerebbe: PROBLEMA latente.
2 Fusi orari / DST: OK.
3 Point in time: OK per gli istanti delle date; PROBLEMA moderato nel collegamento di rinvio (`drug_keys` da documenti successivi, calendar.py:57-59, 98-103); DUBBIO per `T` finale accanto a `first_instant_utc`.
4 extract.py: nessuna data fuori frase tranne il caso delle tabelle appiattite (DUBBIO) e il contesto FDA dalla frase precedente (DUBBIO); anno inferito senza informazione successiva (OK, scarto di pochi giorni per `file_date`).
5 v2_v3: criterio causale e finestre OK; PROBLEMA di scostamento dalla pre-registrazione (frames anno-2 e anno-1); DUBBIO per selezione "qualsiasi data della storia / minimo gap".
6 Altro: dati correnti post-cut in metadati (DUBBIO), T >= cut ammesso (DUBBIO).
