# Calendario delle decisioni FDA da EDGAR (scenario D, stadio D0)

Data: 2026-11-23/24. Ramo `research/fda-calendar` (da `main` @ `88685d0`). Nessun prezzo, nessun rendimento, nessun
ordine, nessuna chiave. Nessun documento accettato da EDGAR, nessuna riga FDA e nessun fatto XBRL datati dal
2026-08-01 in poi sono entrati in una tabella: il taglio è nel ciclo di ogni parser (`cutoff.keep`), con test a riga
sentinella, e `HoldoutViolation` non è mai catturata. Non ho letto il ramo `research/index-close`.

⟨ESITO⟩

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

⟨RISULTATI⟩
