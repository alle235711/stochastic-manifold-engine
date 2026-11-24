# Calendario delle decisioni FDA da EDGAR (scenario D, stadio D0)

Data: 2026-11-23/24. Ramo `research/fda-calendar` (da `main` @ `88685d0`). Nessun prezzo, nessun rendimento, nessun
ordine, nessuna chiave. Nessun documento accettato da EDGAR, nessuna riga FDA e nessun fatto XBRL datati dal
2026-08-01 in poi sono entrati in una tabella: il taglio è nel ciclo di ogni parser (`cutoff.keep`), con test a riga
sentinella, e `HoldoutViolation` non è mai catturata. Non ho letto il ramo `research/index-close`.

## 0. Esito in breve

| Domanda | Risposta |
|---|---|
| Eventi nel calendario | **1257** cicli di decisione (366 società), da 10 750 documenti EDGAR 2016-01 → 2026-07 (6171 menzioni, 5412 al giorno); 1207 annunciati prima della data, ritardo mediano istante → $T$ di 140 giorni, 50 rinvii collegati |
| V0 istanti d'accettazione | **30/30** (JSON UTC = intestazione ET al secondo) — passa |
| V1 precisione (secondo lettore + aggiudicazione, 100 eventi) | **0,90** [0,83; 0,94] contro la soglia 0,95 — **fallisce**. 8 errori su 10 sono date di *concorrenti* citate nelle sezioni "Competition" di 10-K/10-Q |
| V2 richiamo contro Drugs@FDA (119 approvazioni originali di società con flottante < 5 mld) | **78/119 = 0,655** [0,57; 0,73] contro 0,70 — **fallisce** |
| V3 accuratezza della data (approvazione in $[T-30, T+3]$) | **68/78 = 0,87** [0,78; 0,93] contro 0,80 — passa; 22 approvazioni esattamente il giorno $T$ |
| V4 eventi utilizzabili da D1 (2021 → 2026-07, noti ≥ 30 giorni prima) | **673** contro 300 — passa |
| **Cancello D0** | **non superato** (V1 e V2). Mi sono fermato: nessun prezzo letto, D1 non eseguito (registro, riga 6) |
| C1 | non eseguita |
| Netto % al giorno | non misurato: nessun prezzo e nessun rendimento sono stati letti |

Due fatti che contano oltre al cancello:

- **Il vincolo che decide è il richiamo, non la precisione.** Gli errori di precisione si tolgono quasi tutti
  chiedendo che l'evento abbia almeno una fonte 8-K (nel campione V1: 1 errore su 82), ma allora il richiamo scende a
  70/119. Delle 41 approvazioni mancate, 32 non hanno alcuna data al giorno nei documenti EDGAR della società
  nell'anno precedente: la data non è stata **scritta** su EDGAR con le parole cercate, soprattutto per le
  riformulazioni 505(b)(2) (richiamo 17/38, contro 56/75 per le nuove molecole e i nuovi biologici). Diagnosi post hoc,
  registrata come esplorativa (riga 7), che non cambia il verdetto.
- **Anche con D0 superato, D1 si sarebbe fermato al passo 1.** Nessuna fonte gratuita e senza chiave con i titoli
  ritirati è verificata (rassegna in `fda_calendar/sources/price_sources.md`), e i ritirati pesano: il **22 %** degli
  eventi 2021 → 2026-07 e il **39 %** di quelli 2016–2020 sono di società che hanno depositato un Form 15 (fine della
  registrazione) prima del 2026-08-01 (solo metadati EDGAR).

## 1. Lettura del compito e scelte prese senza poter chiedere

L'utente è assente: queste sono le letture che ho preso, scritte prima dei risultati.

1. **Che cosa è un evento.** Una *data obiettivo* FDA (PDUFA goal date / target action date) annunciata da una
   società che deposita su EDGAR, per una sua domanda (NDA, BLA, sNDA, sBLA, 505(b)(2)), con la catena dei rinvii: un
   rinvio (estensione di tre mesi dopo un "major amendment") non è un evento nuovo ma un anello dello stesso ciclo, con
   il suo istante d'informazione; una nuova domanda dopo una lettera di risposta completa (CRL) è un ciclo nuovo. Le
   date dei comitati consultivi non sono incluse: per la regola di D1 conta la data della decisione, e un comitato è
   un secondo evento binario dentro la finestra che la bozza non tratta.
2. **Istante d'informazione** = l'istante di accettazione EDGAR (`acceptanceDateTime`, UTC; verificato contro
   l'intestazione SGML in ET, V0) del primo documento che rivela la data. È una lettura tardiva, quindi prudente: il
   comunicato stampa esce di solito prima su un'agenzia, l'8-K lo segue.
3. **Moduli.** 8-K con allegati (EX-99.1 ecc.), 10-Q, 10-K, S-1, come chiesto. Non 6-K/20-F/F-1 (emittenti esteri):
   il calendario e il denominatore del richiamo sono entrambi ristretti a chi deposita 10-K/10-Q/8-K.
4. **Estrazione deterministica**, senza LLM: espressioni regolari versionate dall'hash del codice nel registro. Un LLM
   (un subagente Claude Sonnet) è usato solo come **secondo lettore** di V1, con prompt fissato da sha256 e risposte
   salvate: l'estrazione è riproducibile bit per bit, la lettura di controllo è conservata.
5. **"Società piccole" senza prezzi**: il denominatore del richiamo usa il flottante pubblico dichiarato nella
   copertina del 10-K (`dei:EntityPublicFloat`, frame XBRL di EDGAR) < 5 miliardi USD. È un fatto di un documento,
   non una serie di prezzi; è dichiarato.
6. **Il controllo dell'utente su 20 eventi** (bozza §7.2) non si può fare stanotte: i 20 sono preparati in
   `fda_calendar/v1/user_check.csv` e il controllo resta **in sospeso**.
7. **User-Agent.** La SEC rifiuta i client senza un contatto nel User-Agent (verificato: 403 "Undeclared
   Automated Tool"). Non ho usato dati dell'utente: il client dichiara un nome generico e un indirizzo segnaposto su un
   dominio `.invalid`; la variabile `FDA_CAL_EDGAR_USER_AGENT` lo sostituisce. Per un uso regolare l'utente dovrebbe
   mettere il proprio contatto.

## 2. Fonti e metodo

| Passo | Fonte (pubblica, GET, nessuna chiave) | Che cosa si legge | Taglio |
|---|---|---|---|
| ricerca | EDGAR full-text search `efts.sec.gov/LATEST/search-index` | i documenti che contengono "PDUFA", "target action date" o "goal date", per modulo e trimestre, 2016-01-01 → 2026-07-31 | `file_date` nel parser; finestre richieste verificate prima |
| testi | `www.sec.gov/Archives/edgar/data/<CIK>/<adsh>/<file>` | il documento; si conservano solo le frasi con una parola chiave, con la frase prima e dopo | — (documenti già filtrati) |
| istanti | `data.sec.gov/submissions/CIK*.json` (+ pagine storiche) | `acceptanceDateTime` di ogni deposito, moduli 15/25 | `filingDate` e accettazione nel parser |
| V0 | intestazione SGML `…-index-headers.html` | `<ACCEPTANCE-DATETIME>` (ET) | — |
| esiti | EDGAR full-text search per CIK, solo 8-K, finestre [T−120, T+45] g | frasi con "complete response" / approvazione | finestre e `file_date` |
| V2–V3 | Drugs@FDA (`fda.gov/media/89850/download`, istantanea del 2026-11-20) | approvazioni (data d'azione) delle domande NDA/BLA originali | `SubmissionStatusDate` nel parser |
| V2 | frame XBRL `dei:EntityPublicFloat` (`data.sec.gov/api/xbrl/frames`) | flottante pubblico per CIK | `end` nel parser; righe di depositi del 2026 scartate |

Codice: `backend/research/fda_calendar/` (puro: `rules`, `cutoff`, `parse`, `text`, `extract`, `calendar`, `build`,
`outcome`, `fda`, `validate`, `survival`, `rules_d1`; I/O: `edgar`, `harvest`, `export`, `__main__`). Test:
`backend/tests/test_fda_calendar.py` (dati sintetici, righe sentinella, nessuna rete). Registro:
`docs/research/fda_calendar/registry.jsonl`.

**Estrazione (regole del registro, riga 1; codice congelato alla riga 2).** Una *menzione* è una coppia
(documento, data) trovata così:
- la frase contiene una parola chiave (PDUFA seguito entro 60 caratteri da "date", "PDUFA:", "target action date",
  "goal date", "action date") e un contesto FDA (FDA, PDUFA, NDA/BLA, Food and Drug Administration, 505(b)(2));
- la data è la prima espressione di data che comincia entro 220 caratteri **dopo** la parola chiave, oppure una data
  **adiacente prima** di essa ("the March 15, 2019 PDUFA date", solo articoli o aggettivi in mezzo);
- formati: giorno ("March 15, 2019", "15 March 2019", "03/15/2019", "March 15" con l'anno dedotto dalla data del
  documento, annotato), mese, trimestre, semestre; solo le date al giorno diventano un $T$;
- linguaggio di rinvio (extend, extension, three-month, major amendment, new/revised date…) con due date ⇒ la
  seconda è la nuova data, la prima `old_date`;
- scartate le date anteriori al documento di più di 400 giorni (storia) o posteriori di più di tre anni;
- farmaco: il nome in codice, il marchio con ®/™, il nome comune con un suffisso INN o la parola in maiuscolo più
  vicina; tipo di domanda: il primo fra sNDA, sBLA, NDA, BLA, 505(b)(2), MAA; ticker al momento: "(Nasdaq: XXXX)"
  nel testo del documento, altrimenti quello mostrato dalla ricerca EDGAR (colonna `ticker_source`).

**Calendario (`calendar.py`).** Le menzioni al giorno di uno stesso CIK con la stessa data sono una *data annunciata*,
nota dal primo istante d'accettazione. Una data B sostituisce una data A dello stesso CIK (rinvio) se un documento
che rivela B ha linguaggio di rinvio, $B-A\in[28,100]$ giorni, A non è ancora passata e (A è la `old_date` della
frase, oppure hanno lo stesso farmaco, oppure A è l'unica data aperta senza farmaco). Un evento è la catena
A → B → …; il suo $T$ è l'ultima data; `history` conserva ogni anello con il suo istante, e
`calendar.operative_date(evento, istante)` restituisce la data in vigore a quell'istante (punto nel tempo).

## 3. Il calendario

**Registro** (`docs/research/fda_calendar/registry.jsonl`, catena di hash intatta): riga 1 pre-registrazione di D0
(spinta in `4474155` prima di qualunque statistica); riga 2 congelamento del codice (sha256 di ogni modulo) e del
file degli eventi (`events_sha256 = 0898b024…`) con gli emendamenti A1–A5, decisi sul solo testo EDGAR
prima di calcolare qualunque statistica FDA o XBRL; righe 3–6 V0, V2–V4, V1, cancello; riga 7 diagnosi post hoc
(esplorativa); riga 8 consegna del dataset.

**Emendamenti prima della validazione** (riga 2): A1 date senza anno ("October 12", anno dedotto dalla data del
documento), la forma "PDUFA: Nov 16, 2017" delle slide e la data prima della parola chiave solo se adiacente; A2 il
linguaggio di rinvio conta solo entro 150 caratteri dalla parola chiave e non accanto a esclusiva, brevetto,
prestito, licenza (un'"exclusivity extension" era stata letta come un rinvio); A3 le frasi che attribuiscono il
prodotto a un altro ("developed by", "competitor"…) non creano eventi; A4 i frame XBRL di due anni, scartate le righe
di depositi del 2026 (il frame non dà la data del deposito); A5 la ricerca degli esiti per frasi composte.

| | |
|---|---|
| documenti trovati (frasi cercate × moduli × trimestri) | 10 750 (8-K e allegati 3707, 10-K 3494, 10-Q 1931, S-1 1618), 0 errori di scarico |
| documenti con almeno una menzione | 5038 |
| menzioni (documento, data) | 6171: giorno 5412, mese 483, trimestre 212, semestre 64; 46 segnate `third_party` |
| eventi (cicli) | **1257**, di 366 CIK; primo documento rivelatore: 8-K 915, 10-K 182, 10-Q 142, S-1 18 |
| rinvii collegati | 50 eventi con un'estensione |
| confidenza | alta 1018, media 226, bassa 13 |
| tipo di domanda | NDA 581, BLA 234, sNDA 113, sBLA 95, misto 55, non detto 168 |
| farmaco trovato | 1068 eventi; ticker al momento dal testo del documento 758, dalla ricerca EDGAR 400, assente 99 |
| annunciati prima di $T$ | 1207; ritardo mediano 140 giorni; 92 % con almeno 30 giorni |
| fonti per evento | mediana 3 documenti |

**Copertura per anno** (anno di $T$; "≥ 30 g" = data nota almeno 30 giorni prima, la condizione di V4):

| anno | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | 2027 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| eventi | 57 | 80 | 121 | 93 | 131 | 137 | 122 | 138 | 144 | 115 | 104 | 9 |
| di cui ≥ 30 g | 48 | 73 | 109 | 89 | 116 | 132 | 111 | 132 | 133 | 111 | 96 | 9 |
| richiamo V2 (colpiti / approvazioni) | — | 2/9 | 13/22 | 2/3 | 13/16 | 5/8 | 8/11 | 8/16 | 11/12 | 9/13 | 7/9 | — |

(Le $T$ del 2026 dopo luglio e del 2027 sono date annunciate prima del 2026-08-01; il loro esito non è nel
calendario.) Il calendario per anno è stabile dal 2018 (≈ 120–145 eventi), più sottile nel 2016–2017, che sono anche
gli anni con il richiamo peggiore.

**Esiti annunciati** (`events_outcome.jsonl`, file separato: quello congelato non è riscritto;
`results/outcome_summary.json`). Dagli 8-K della società accettati in $[T-120,\,T+45]$ giorni (4295 documenti, 790
finestre): **APPROVED 610, CRL 129, sconosciuto 518** (di cui 56 con $T$ dopo il 2026-06-16, la cui finestra è
tagliata al 2026-07-31). Data dell'annuncio meno $T$: mediana −5 giorni, decimo percentile −99, novantesimo +11; 403
annunci cadono più di due giorni prima di $T$, troppi per essere tutti approvazioni anticipate: il campo **non è
validato** e confonde in parte approvazioni di altre indicazioni dello stesso farmaco. Controllo descrittivo sulle 78
approvazioni colpite da V2: il campo dice APPROVED in 65, CRL in 6 (una CRL di un ciclo precedente nella finestra),
sconosciuto in 7. Per D1 l'uscita anticipata andrebbe presa da Drugs@FDA o da un esito validato, non da questo campo.

## 4. Validazione

Tutte le soglie sono quelle della riga 1; gli intervalli sono di Wilson al 95 %.

**V0 — istanti** (`results/v0_acceptance.json`). Trenta depositi a caso (seme 20261123) fra quelli che rivelano una
data: l'`acceptanceDateTime` del JSON di EDGAR coincide al secondo con l'`ACCEPTANCE-DATETIME` dell'intestazione SGML
letta come ora di New York, in inverno (UTC−5) e in estate (UTC−4). **30/30.** Il campo del JSON è quindi davvero UTC
(una domanda aperta in `SCENARIOS_INFORMATION.md` §9).

**V1 — precisione** (`results/v1_raw.json`, `results/v1_adjudicated.json`, `fda_calendar/v1/`). Cento eventi a caso;
per gli eventi con un rinvio si controllano sia la prima sia l'ultima data (107 voci). Due subagenti Claude Sonnet
hanno letto **solo** gli estratti (frase prima, frase, frase dopo; non l'estrazione) con il prompt fissato
(`v1_second_reader_prompt.md`, sha256 `e38c2f26…`) e hanno risposto in `v1/answers_{A,B}.jsonl`. Accordo grezzo
88/100. Ho aggiudicato i 12 disaccordi sul testo:

| voce | tipo | verdetto |
|---|---|---|
| 8 eventi (Solid Biosciences, Brainstorm, MediciNova, Geron, Catabasis, Aura, Alnylam, Edgewise) | la data è quella di un **concorrente** (PTC, Amylyx, Braeburn, BMS, Sarepta, ImmunityBio, BridgeBio, Santhera) citata nella sezione sulla concorrenza di un 10-K/10-Q | errore: la data è giusta, la società no |
| Phathom, 8-K 2022-09 | la data dopo "PDUFA target action date" è la scadenza di una tranche di un prestito | errore |
| BioMarin, 10-K 2018-02 | "extended… to May 28, 2018, which was changed to May 25, 2018 due to the Memorial Day holiday" | errore (3 giorni) |
| Durect, BMS | più prodotti datati nell'estratto; il lettore ha preso il primo, noi un altro, entrambi date di prodotti della società o di partner | corretti |

**Precisione aggiudicata 90/100 = 0,90 [0,83; 0,94] < 0,95: fallisce.** Contando solo la data (ignorando a chi
appartiene) sarebbe 0,98. Il controllo dell'utente su 20 eventi (`v1/user_check.csv`, con i link ai documenti) è in
sospeso; il primo dei 20 è proprio l'errore Phathom.

**V2 — richiamo** (`results/d0_validation.json`, `results/v2_rows.json`). Denominatore: le approvazioni originali
NDA/BLA di Drugs@FDA con data d'azione in [2017-01-01, 2026-08-01) il cui sponsor, normalizzato
(`fda.normalize_name`: PHARMS → PHARM, THERAP, LABS…, suffissi societari tolti), corrisponde a **un solo**
registrante dei frame XBRL del flottante, con flottante < 5 miliardi USD. Sui 1329 sponsor-approvazione nella
finestra: 255 abbinati in modo univoco, 1074 senza abbinamento (società private, estere, controllate con altro nome),
136 esclusi per flottante ≥ 5 miliardi: **119** approvazioni. Colpita = un evento della stessa società, noto prima
del giorno dell'approvazione, con approvazione in $[T-90,\,T+7]$. **78/119 = 0,655 [0,57; 0,73] < 0,70: fallisce.**

**V3 — accuratezza della data.** Fra le 78 colpite, l'approvazione cade in $[T-30,\,T+3]$ in **68** casi (0,87
[0,78; 0,93], passa). Distribuzione di approvazione − $T$: 0 giorni 22, −1 12, −3 8, −4 5, −2 3, −7 3; 10 casi fra
−31 e −90 (approvazioni anticipate o una data intermedia non aggiornata).

**V4 — dimensione per D1.** Eventi con $T$ in [2021-01-01, 2026-08-01) noti almeno 30 giorni prima: **673**
(2021: 132, 2022: 111, 2023: 132, 2024: 133, 2025: 111, 2026: 54). Passa, prima di qualunque filtro di universo
(capitalizzazione, prezzo, volume) che in D1 ne toglierebbe una parte.

**Cancello (riga 6): V0 sì, V1 no, V2 no, V3 sì, V4 sì ⇒ D0 non superato.** Per la pre-registrazione ci si ferma: il
calendario non è abbastanza preciso (8 % di date attribuite alla società sbagliata) né abbastanza completo (un terzo
delle approvazioni delle società piccole manca) per essere la base di una conferma a colpo unico.

## 5. Errori tipici

1. **Date di concorrenti** (8 dei 10 errori di V1, tutti in 10-K/10-Q). Le sezioni "Competition" citano le date PDUFA
   dei rivali con frasi che il filtro A3 non riconosce ("Sarepta… has submitted an NDA… with a PDUFA date of",
   "BridgeBio announced… a PDUFA action date of"). Fra gli eventi rivelati da un 8-K l'errore è 1 su 74.
2. **Date che non sono date obiettivo** ma stanno accanto alle parole chiave: scadenze di prestiti legate alla data
   PDUFA (Phathom), date di licenze o di esclusiva (corrette da A2 prima del congelamento).
3. **Date spostate** da una festività o da un rinvio che i documenti trovati non riportano (BioMarin; Tzield: il
   calendario ha il 17 agosto 2022 e nessun documento con le frasi cercate dà la nuova data di novembre, quindi
   l'approvazione cade 92 giorni dopo la $T$ in calendario).
4. **Date mai scritte su EDGAR** (la causa principale dei mancati di V2): 15 approvazioni senza alcun documento della
   società con le frasi cercate nei 400 giorni precedenti, 17 con documenti ma senza una data al giorno (per esempio
   "PDUFA date in the second half of 2018"), 3 solo con mese o semestre. Sono soprattutto riformulazioni 505(b)(2)
   (Eagle, Sagent, Amphastar, Supernus, Paratek nel 2017–2018): per queste la società spesso non annuncia la data.
5. **Fonti dell'abbinamento** (limite della misura, non del calendario): lo sponsor di Drugs@FDA è quello
   dell'istantanea attuale (una cessione successiva cambia il nome), e "Horizon" è stato abbinato a "Horizon Global
   Corp" (un'altra società: l'abbinamento univoco per nome normalizzato non è infallibile). Un caso su 119.

## 6. Diagnosi post hoc (riga 7, esplorativa, non cambia il verdetto)

| variante guardata **dopo** il cancello | eventi | V1 (campione) | V2 |
|---|---|---|---|
| calendario congelato | 1257 | 10 errori su 100 | 78/119 |
| solo eventi con almeno una fonte 8-K | 1007 | 1 errore su 82 | 70/119 |
| richiamo per classe (calendario congelato) | — | — | nuove molecole e nuovi BLA 56/75 = 0,75; riformulazioni TYPE 3/5 17/38 = 0,45 |

Lettura: la precisione si ripara (8-K), il richiamo no con EDGAR soltanto. Una versione 2 del calendario dovrebbe
cercare la data anche nei comunicati non depositati (agenzie di stampa) o accettare che il calendario copra le nuove
molecole e non le riformulazioni; in entrambi i casi è un disegno nuovo, con una validazione nuova su un campione e un
periodo non ancora guardati, e il conteggio dei tentativi ($K=2$).

## 6-bis. Audit a codice fermo (subagente Sonnet, dopo la validazione)

Testo completo, con file e righe: `fda_calendar/audit_d0.md`. Sintesi e risposta:

| punto | verdetto dell'audit | che cosa ho fatto |
|---|---|---|
| taglio al 2026-08-01 in ogni parser | OK; il controllo in UTC è più severo di quello in ET (un 8-K accettato il 31 luglio dopo le 20:00 ET è scartato) | — |
| `except Exception` attorno al download dei frame XBRL (`__main__.py`) | PROBLEMA latente: inghiottirebbe una `HoldoutViolation` (oggi nessuna può nascerci) | corretto in `except edgar.EdgarError`; nessun frame era fallito, nessun risultato cambia |
| fusi orari (UTC del JSON, ET dell'intestazione, ora legale) | OK | — |
| collegamento dei rinvii (`calendar.py`) | PROBLEMA moderato: per scegliere quale data A è sostituita da B usa i nomi di farmaco di **tutte** le fonti di A e B, comprese quelle accettate dopo l'istante di B | **non corretto** nel calendario congelato (cambierebbe il file validato); riguarda solo la scelta del collegamento in 50 eventi con un rinvio; da correggere in una versione 2 (nomi di farmaco noti all'istante di B) e prima di qualunque D1 che usi `operative_date` |
| frame XBRL di due anni invece di uno | segnalato come differenza dalla riga 1 | è l'emendamento A4, registrato nella riga 2 prima della validazione |
| V3 accetta la data della storia più vicina all'approvazione, anche se superata | DUBBIO: è indulgente | dichiarato; V3 passa comunque, e il cancello cade su V1 e V2 |
| contesto FDA preso anche dalla frase precedente; tabelle lunghe lette per finestra; date oltre 3 anni scartate | DUBBI: piccole differenze dal testo della riga 1 | dichiarate qui; non toccano il verdetto |
| nomi e ticker correnti (dopo il taglio) nei metadati | DUBBIO | dichiarato al §9; il ticker preferito è quello scritto nel documento |

## 7. Che cosa sarebbe servito per D1 (non eseguito)

D1 non è stato avviato. Tre cose preparate durante l'attesa dei download, prima del cancello, e lasciate come bozza:

- **Fonti di prezzi** (`fda_calendar/sources/price_sources.md`, rassegna di un subagente Sonnet: solo documentazione,
  nessun prezzo letto; una richiesta per errore a una pagina di quotazioni di Stooq è tornata vuota ed è dichiarata).
  Nessuna fonte **gratuita e senza chiave** è verificata per i titoli ritirati: Yahoo non li garantisce, Stooq non è
  leggibile. A pagamento: EODHD Historian 19,99 USD per un mese ("Delisted tickers are available in any of our
  packages", VERIFICATO), Tiingo Power 30 USD (delistati NON VERIFICATI), Sharadar SEP circa 9–39 USD/mese (NON
  VERIFICATO), Norgate Platinum 346,50 USD per sei mesi (VERIFICATO), Polygon/Massive Advanced 199 USD (VERIFICATO),
  CRSP tramite un accesso universitario WRDS.
- **Quanto pesano i ritirati** (`results/survivorship_metadata.json`, solo metadati EDGAR anteriori al taglio):
  eventi di società che hanno depositato un Form 15 dopo l'evento e prima del 2026-08-01: **147 su 673 (22 %)** nel
  2021 → 2026-07, **171 su 435 (39 %)** nel 2016–2020. Con una fonte senza ritirati la misura sarebbe distorta in modo
  grave proprio dove la bozza teme il bias.
- **Bozza della regola D1** in `backend/research/fda_calendar/rules_d1.py` (ingresso 20 sedute prima, uscita 2 sedute
  prima, uscita anticipata su esito o rinvio, universo, costi, statistica a grappoli per data, cancello a quattro
  condizioni, portafoglio su 1000 €). **Non è registrata**: una pre-registrazione su un calendario che non ha passato la
  validazione non avrebbe senso.

## 8. Il dataset `fda_calendar_v1` (quantdesk-data)

Cartella nuova `fda_calendar_v1/` di `quantdesk-data` (ramo `research/fda-calendar`, commit `c2daf5b`; mai
sovrascritta: una versione nuova sarà una cartella nuova). `MANIFEST.json` (sha256 `fc218c17…`) elenca per ogni file
sha256, byte e righe, le righe del registro e lo sha256 di ogni modulo del codice; `README.md` descrive i campi e
ripete in testa che **il cancello D0 non è superato**.

| file | righe | contenuto |
|---|---|---|
| `events.jsonl` | 1257 | gli eventi congelati (sha256 `0898b024…`, riga 2 del registro), con la storia punto nel tempo |
| `events_outcome.jsonl` | 1257 | gli stessi eventi + esito annunciato (non validato, non congelato) |
| `events.csv` | 1257 | gli eventi in tabella (la storia come testo JSON) |
| `mentions.jsonl` | 6171 | ogni coppia (documento, data) con la frase d'origine e le note |
| `imprecise.csv` | 759 | menzioni al mese, trimestre o semestre |
| `registrants.csv` | 864 | CIK, nome, SIC, categoria del dichiarante |
| `validation/` | — | V0–V4, sopravvivenza, campione V1 (estratti, risposte, aggiudicazione, controllo dell'utente) |

Il registro ha 8 righe: 1 pre-registrazione, 2 congelamento, 3 V0, 4 V2–V4, 5 V1, 6 cancello, 7 diagnosi post hoc,
8 consegna. Dopo il congelamento sono cambiati solo `__main__.py` (esiti in un file separato, `except` ristretto,
tabella dei comandi), `export.py` e `rules_d1.py` (bozza); i moduli che costruiscono e validano il calendario sono
byte per byte quelli della riga 2 (la nota della riga 8 cita per errore anche `survival`, cambiato prima del
congelamento: fa fede il campo `code_changed_after_freeze`).

## 9. Che cosa non è verificato

- L'istante di diffusione pubblica degli 8-K accettati dopo le 17:30 ET (V0 verifica l'accettazione, non la
  diffusione); il comunicato stampa d'agenzia, che di solito precede l'8-K, non è nel calendario.
- Il richiamo per i titoli esteri (6-K, 20-F) e per le società senza flottante nei frame XBRL: non misurato.
- Lo sponsor attuale contro lo sponsor all'epoca dell'approvazione in Drugs@FDA; i BLA di CBER (vaccini, terapie
  geniche e cellulari) non sono in Drugs@FDA, quindi non sono nel denominatore di V2.
- I nomi dei frame XBRL (`entityName`) sono quelli correnti dell'API: un cambio di nome dopo il taglio può togliere
  un'approvazione dal denominatore (nessuna informazione di mercato entra così, ma il denominatore cambia).
- Il campo `outcome` (approvazione / CRL annunciata) è estratto con regole semplici dai soli 8-K e non è validato.
- Il ticker "al momento" è quello scritto nel documento quando c'è; altrimenti è quello della ricerca EDGAR, che può
  essere quello attuale.
- Il controllo dell'utente su 20 eventi.
- Il User-Agent: un nome generico con un indirizzo segnaposto; la SEC chiede un contatto reale.

## 10. Passo successivo e modello consigliato

Lo scenario D, nella forma della bozza, si ferma qui: il calendario costruibile da EDGAR con regole deterministiche
copre due terzi delle decisioni delle società piccole e, nei 10-K, confonde le date dei concorrenti. Le alternative,
in ordine di costo:

1. **Nessuna sessione:** l'utente fa il controllo dei 20 eventi (`v1/user_check.csv`, mezz'ora) e decide se vuole
   proseguire con D; senza una fonte di prezzi con i ritirati (EODHD 19,99 USD per un mese è la più economica
   verificata) D1 non si può fare comunque.
2. **Se sì:** una sessione **Opus 5.5** (Sonnet per lo scarico) per un calendario v2 limitato agli eventi con una fonte
   8-K e alle nuove molecole, validato **su un campione nuovo** con un nuovo seme e con $K=2$ dichiarato, poi la
   pre-registrazione di D1 con la fonte prezzi scelta; costo atteso: 3–4 ore e un mese di abbonamento.
3. **Altrimenti** lo scenario B (8-K delle small cap senza agenzie) riusa tutto il codice EDGAR di qui
   (`edgar.py`, `parse.py`, `text.py`, il taglio) e non ha bisogno di un calendario: richiede però la stessa fonte di
   prezzi con i ritirati.

## Appendice — riprodurre

Dalla cartella `backend/` (Python 3.13, `httpx`, `numpy`, `pandas`; circa 70 minuti di download a 8 richieste/s, poi
tutto dalla cache in `backend/data/fda_calendar/http`):

```bash
python -m research.fda_calendar hits
```

```bash
python -m research.fda_calendar docs --workers 10
```

```bash
python -m research.fda_calendar filings
```

```bash
python -m research.fda_calendar fda
```

```bash
python -m research.fda_calendar build
```

```bash
python -m research.fda_calendar v0 --offline
```

```bash
python -m research.fda_calendar validate
```

```bash
python -m research.fda_calendar outcome
```

```bash
python -m research.registry verify ../docs/research/fda_calendar/registry.jsonl
```

```bash
python -m pytest tests/test_fda_calendar.py -q
```

`prereg`, `freeze` e `validate --register` scrivono nel registro e non vanno ripetuti sullo stesso file. Il file degli
eventi ricostruito deve avere lo sha256 della riga 2.
