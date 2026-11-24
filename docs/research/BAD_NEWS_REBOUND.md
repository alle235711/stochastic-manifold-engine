# Rimbalzi dopo crolli da notizie che non toccano i fondamentali: eventi causali, classificatore EDGAR, verifica rapida

Data: 2026-11-24. Ramo `research/bad-news-rebound` (da `main` @ `dc741e5`) in `stochastic-manifold-engine` e in
`quantdesk-data`. Nessun ordine, nessuna chiave, nessun endpoint di conto; nessuna modifica a `CLAUDE.md`, a
`backend/agent/`, ai pacchetti esistenti (riusati in sola lettura: `research.fda_calendar.edgar`, `research.registry`,
`crypto.holdout`) o ai protocolli congelati. **Nessun dato datato dal 2026-08-01 è entrato in una tabella**: il taglio è
nel ciclo di ogni parser (`research/bad_news/cutoff.py`, test a riga sentinella) e `HoldoutViolation` non è mai
catturata. L'esempio dell'utente (Nvidia, 12 novembre 2026) è successivo al taglio: è citato solo come motivazione, non
è mai stato cercato né letto.

Materiali:

- `docs/research/bad_news/registry.jsonl` — registro dello studio (formato `research/registry.py`, catena di hash,
  8 righe): 1 pre-registrazione (`backend/research/bad_news/rules.py`, sha256 `3a61bc22…`, commit `7ee0f0f` spinto
  **prima** di leggere un prezzo); 2 congelamento del codice e delle classi con gli emendamenti A1–A3 (prima di qualunque
  rendimento); 3 V0; 4 V1; 5 verifica rapida (colpo unico); 6 decisione; 7–8 diagnosi POST HOC del richiamo della
  classe "scandalo" (nessun rendimento).
- Codice `backend/research/bad_news/` (puri: `rules`, `amend`, `events`, `filings`, `text`, `classify`, `stats`,
  `cutoff`; I/O: `prices`, `study`, `export`, `__main__`), test `backend/tests/test_bad_news.py` (14, dati sintetici).
- Risultati `docs/research/bad_news/results/` (`freeze_counts.json`, `v0_timestamps.json`, `v1_validation.json`,
  `v1_labels.csv`, `quick_check.json`, `survivorship_membership.{json,csv}`); prompt e risposte del secondo lettore in
  `docs/research/bad_news/v1/`; note di fonte in `docs/research/bad_news/sources/` (letteratura, dati e accessi:
  scritte da subagenti Sonnet, rilette da me).
- Dati nuovi: `quantdesk-data/bad_news_rebound_v1/` (ramo `research/bad-news-rebound`): filing EDGAR e testi degli 8-K
  (pubblico dominio), eventi e classi, appartenenza storica all'S&P 500 (fja05680/sp500, MIT). Le barre Yahoo **non**
  sono ridistribuite (termini d'uso): solo lo sha256.

Etichette: **MISURATO** (numero di questo studio, con il file), **LETTERATURA** (con lo stato della lettura),
**DERIVATO** (aritmetica dichiarata), **IPOTESI**, **POST HOC** (guardato dopo i numeri, non può cambiare un verdetto).

## 0. Esito in breve

| Domanda | Risposta |
|---|---|
| Eventi | **1616** crolli idiosincratici (−5 % e −4σ sul mercato, −5 % sul settore) di 382 emittenti dell'S&P 500, 2006–2015, visti alla chiusura; 1539 con l'emittente riconosciuto su EDGAR |
| Classe all'istante d'entrata (8-K/10-Q/10-K accettati entro le 09:00 ET di $t{+}1$) | STRUCT **1012**, nessun documento (NONE) **452**, altro 8-K (OTHER) **53**, partenza di un dirigente senza causa (GOV) **18**, **non fondamentale (NF) 4** |
| V0 orari EDGAR | 10/10 — passa |
| V1 secondo lettore (62 eventi, cieco) | STRUCT 16/20 = **0,80** — passa al limite; **NF 2/4** — fallisce (e $n<5$): tutto ciò che poggia su NF è **descrittivo** |
| Rimbalzo, apertura $t{+}1$ → chiusura $t{+}5$, contro SPY, lordo [IC 90 %] | tutti **+0,15 %** [−0,15; +0,44]; STRUCT **+0,02 %** [−0,24; +0,29]; NONE **+0,35 %** [−0,35; +1,07]; NF+GOV **−1,15 %** [−3,55; +0,88] ($n=22$); NF −0,29 % ($n=4$) |
| La distinzione scandalo/strutturale cambia il risultato? | **No** (non misurabile con potenza): NF+GOV − STRUCT = **−1,18 %** [−3,49; +0,97], **segno opposto** all'ipotesi; con l'entrata tardiva ($t{+}3$) NF+GOV −2,10 % [−4,81; +0,07]. Coerente con l'unica classe "scandalo personale" misurata in letteratura (Cline–Walkling–Yore: nessun rimbalzo) |
| Verdetto pre-registrato | **non promettente** (classi non fondamentali sotto i 30 eventi richiesti; $a$–$d$ non valutabili) |
| Aritmetica verso +0,5 %/giorno | **esclusa per frequenza**, qualunque sia il segno: con $\nu$ eventi per seduta e leva $\le L$ serve un netto per evento $e\ge g^\dagger k/(\nu L)$: **11,5 %** per NF+GOV a leva 5, **1,25 %** per tutti i crolli a leva 2 (1,5–1,7 % con varianza e costi; misurato: +0,03 % netto). I dati a 20 €/mese costano da soli **0,095 %/giorno** su 1000 € |
| Sopravvivenza | il pannello copre il **53,2 %** dei giorni-membro dell'S&P 500 storico 2006–2015 (419 dei 743 ticker membri mancano). Nessuna fonte gratuita senza chiave ha i delistati ⇒ **conferma non eseguita** (regola d'arresto) |
| Conferma | **non eseguita**: la verifica rapida non promette e la sopravvivenza non è risolvibile senza un abbonamento |
| Gli scandali noti producono crolli? (POST HOC, senza rendimenti) | **quasi mai**: di 29 episodi noti 2006–2015 (scandali di dirigenti, polemiche d'immagine, smentite), 21 nel pannello, **1** solo crollo secondo la regola (HP 2010, con i risultati preliminari nello stesso 8-K ⇒ STRUCT) |
| Unica traccia POST HOC | OTHER (8-K senza item strutturali né parole chiave, che il lettore giudica strutturali in 17 casi su 20): +2,23 % netto a 10 sedute ($t=2{,}16$, $n=53$, i 5 eventi migliori fanno l'88 % del totale). Dopo Bonferroni su 41 celle ($z$ richiesto 3,03) o sulle 178 prove del progetto (3,45): **niente** |

**Le quattro risposte.**

1. **Rimbalzo per classe.** Sulle grandi capitalizzazioni 2006–2015 un crollo idiosincratico non rimbalza in media
   contro il mercato: +0,15 % lordo a 5 sedute, +0,03 % netto (12 pb), cioè la stessa cosa misurata da QC-D1 su un
   universo e una regola diversi (+15,6 pb). I crolli con notizia strutturale su EDGAR proseguono di poco il giorno dopo
   (−0,16 % [−0,30; −0,03] a una seduta, lordo) e poi non si muovono in modo distinguibile da zero; quelli senza documento (NONE, la versione EDGAR del
   "no-news" di Chan e di Savor) rientrano di +0,35 % con un intervallo che contiene lo zero.
2. **La distinzione scandalo/strutturale** non si può misurare con le informazioni disponibili all'entrata: in dieci
   anni di crolli dell'S&P 500 gli 8-K pubblicati prima dell'apertura successiva danno una causa "non fondamentale" in
   **4** casi (e il lettore ne conferma 2, entrambi "la società smentisce le voci di una vendita", cioè la perdita di un
   premio d'acquisizione, non uno scandalo). Allargando alle partenze di dirigenti senza causa dichiarata (GOV) si
   arriva a 22: il loro esito è **negativo** (−1,15 % a 5 sedute, −2,10 % con l'entrata tardiva), non un rimbalzo.
3. **Aritmetica.** No: una classe rara non può portare +0,5 % al giorno con leva $\le5$ anche con un effetto enorme
   (§6), e la classe frequente (tutti i crolli) ha un netto di 0,03 % per evento contro 1,0–1,7 % necessari.
4. **Passo successivo** (§11): nessuna conferma e nessun abbonamento per questa ipotesi. Se l'utente vuole misurare il
   proprio giudizio sugli scandali, l'avvisatore del §8 lo fa in avanti, ma servono anni di eventi.

## 1. L'ipotesi, che cosa sapevano già il progetto e la letteratura

**Ipotesi dell'utente** (da mettere alla prova): crollo per una notizia che non tocca la capacità di produrre utili
(scandalo personale, polemica d'immagine, notizia poi smentita) ⇒ rimbalzo nei giorni seguenti; crollo per un problema
strutturale (utili, debito, frode contabile, regolazione) ⇒ prosecuzione.

**Progetto** (dalle fonti): QC-D1 (`SCENARIOS_PROBABILITY.md` §4) ha misurato sulla stessa finestra e sullo stesso
pannello la reversione incondizionata dopo $z\le-3$: +15,6 pb a 5 sedute [−3,6; +35,6], +90 pb solo con VIX $\ge25$.
L'aritmetica dello stesso documento (§2.2) esclude le operazioni di più sedute con leva 2 salvo 1,5–2,2 % netti per
evento. Lo scenario S1 RL citava già Da–Liu–Schaumburg (la reversione sta negli shock *non* spiegati da notizie).

**Letteratura** (`sources/letteratura.md`, stato di ogni lettura):

| Lavoro | Che cosa dice | Stato |
|---|---|---|
| Chan (2003, JFE) | dopo una cattiva notizia deriva, senza notizia inversione | cifre NON VERIFICATE (testo bloccato; direzione citata da Boudoukh et al.) |
| Savor (2012, JFE) | shock con report di analisti: deriva; senza: inversione | SOLO ABSTRACT |
| Tetlock (2010, RFS) | le inversioni a 10 giorni sono il 38 % più piccole nei giorni con notizia; più forte sui titoli piccoli | VERIFICATO (working paper) |
| Boudoukh–Feldman–Kogan–Richardson (RFS 2019) | S&P 500 2000–2009: continuazione dopo notizie identificate, inversione senza; orizzonte 1 giorno | VERIFICATO (working paper NBER) |
| **Cline–Walkling–Yore (2018, JFE)** | **indiscrezioni personali dei dirigenti: CAR a 3 giorni −1,79 % (−3,8 % se c'è di mezzo il CEO), circa −1,4 % a 20 giorni, sottorendimento nell'anno dopo: nessun rimbalzo** | VERIFICATO (working paper 2013); cifre pubblicate NON VERIFICATE |
| Lerman–Livnat (2010, RAST) | deriva fino a 90 giorni dopo alcuni item dell'8-K; item 5.02 −0,28/−0,36/−0,45 % a 30/60/90 giorni | VERIFICATO (working paper) |
| Karpoff–Lee–Martin (2008, JFQA) | frode contabile: −25 % al giorno della scoperta | SOLO ABSTRACT |

Lettura: la letteratura sostiene la versione "notizia ⇒ deriva, nessuna notizia ⇒ inversione", soprattutto nei titoli
piccoli; **l'unica misura diretta della classe "scandalo personale" dà il segno opposto all'ipotesi**, e nessun lavoro
isola le notizie smentite sulle grandi capitalizzazioni.

## 2. Eventi (regola causale, `rules.EVENTS`, `events.py`)

- Universo: i 464 titoli del pannello QC-D1 (Yahoo, membri dell'S&P 500 del 2026-11-18 con dati: §7), idonei a $t$ se
  la chiusura di $t{-}1\ge5$ USD e il controvalore mediano di $t{-}60..t{-}1$ $\ge20$ milioni USD; più i nove Select
  Sector SPDR (classe ETF, solo riportata). Sedute = giorni in cui tratta SPY.
- $r_{i,t}$ dalle chiusure aggiustate; $\beta,\sigma$ dall'OLS su SPY nelle 250 sedute $t{-}250..t{-}1$ ($\ge200$
  osservazioni), $\beta\in[0,3]$; $e_{i,t}=r_{i,t}-\beta r_{{\rm SPY},t}$; $s_{i,t}=r_{i,t}$ meno la media degli altri
  membri idonei dello stesso settore GICS ($\ge5$).
- **Crollo**: $e_{i,t}\le-\max(5\,\%,4\sigma)$ **e** $s_{i,t}\le-5\,\%$; un evento per emittente (CIK) e seduta; dopo
  un evento, nessun altro dello stesso emittente per 20 sedute.
- **Visto alla chiusura di $t$**; nulla di $t{+}1$ entra nella decisione (solo l'esistenza dell'apertura). Test:
  invarianza al troncamento e alla modifica di ogni prezzo dopo $t{+}1$ (`test_detect_is_truncation_invariant`).
- **Operazione**: acquisto all'**apertura** di $t{+}1$ (ordine MOO deciso nella notte: eseguibile, mai il minimo);
  uscita alla chiusura di $t{+}5$ (primaria), $t{+}1$, $t{+}10$, $t{+}20$; entrata tardiva all'apertura di $t{+}3$ con
  le informazioni fino alle 09:00 di $t{+}3$, uscita alla chiusura di $t{+}7$. Misura: $X=R-R_{\rm SPY}$ sullo stesso
  intervallo (sovrapposizione rispetto al buy-and-hold del mercato) e $R$ (rispetto alla liquidità); costo 12 pb per
  giro (30 pb di stress).

MISURATO (`freeze_counts.json`): 1616 eventi (mediana di $r$ −8,4 %, di $z$ −5,8), 382 emittenti; per anno 80, 152,
**387** (2008), 101, 114, 173, 146, 139, 120, 204. ETF: 13 eventi (quasi tutti nel 2008).

## 3. Classificatore e sua validazione

**Finestra d'informazione**: documenti dell'emittente accettati da EDGAR in (16:00 ET di $t{-}1$, 09:00 ET di $t{+}1$]
(`acceptanceDateTime`, UTC, convertito con l'ora legale di New York; test sui bordi). Fonte unica EDGAR: **nessuna fonte
gratuita di notizie con orario certo per il 2006–2015** è stata trovata (`sources/dati_e_accesso.md` §C): un crollo la
cui causa arriva solo dai giornali è NONE all'entrata.

**Regole** (`rules.CLASS_RULE`, congelate; nessun LLM come classificatore, perché un modello addestrato dopo il 2015 sa
come sono finiti questi crolli):

1. **STRUCT** se nella finestra c'è un 10-K/10-Q/NT, un 8-K con item 1.02, 1.03, 2.02, 2.04, 2.05, 2.06, 3.01, 4.01,
   4.02, o il testo (8-K + EX-99, senza le frasi di rito) contiene un'espressione strutturale (guidance ridotta,
   risultati preliminari, riesposizione, svalutazione, debito, dividendo, autorità, richiamo, M&A, incidenti…);
2. altrimenti **NF** se il testo contiene un'espressione non fondamentale (misconduct, codice etico, relazione personale,
   molestie, motivi personali, congedo, arresto, smentita di notizie o voci, rapporto di short seller, boicottaggio…);
3. altrimenti **GOV** se c'è un item 5.02 (partenza di un dirigente senza causa dichiarata);
4. altrimenti **OTHER** se c'è un 8-K; 5. altrimenti **NONE**.

**Emendamenti** (riga 2 del registro, prima di V1 e di qualunque rendimento): **A1** — un emittente il cui CIK non ha
depositi nei 400 giorni prima di $t$ è UNMAPPED (77 eventi: CIK delle holding successive come Alphabet, la nuova
Cigna, Medtronic plc, ed emittenti esteri); **A2** — il secondo lettore riceve i primi 9000 caratteri del testo;
**A3** — tre errori evidenti dei regex visti a secco sui testi: "amended and restated" (statuti) non è una
riesposizione, i "covenants" dei contratti di lavoro non sono debito, "outlook … table below" non è una guidance
ridotta (`amend.py`, test dedicato). Dopo il congelamento è cambiato solo `__main__.py` (V0 legge l'intestazione SGML
dal testo completo già scaricato invece della pagina `-index-headers`, che per un deposito dava 404).

**Classi** (MISURATO, entrata $t{+}1$ / entrata tardiva $t{+}3$): STRUCT 1012 / 1077 (922 per item o modulo, 90 per
testo), NONE 452 / 361, OTHER 53 / 71, GOV 18 / 25, **NF 4 / 5**, UNMAPPED 77.

**V0** (`v0_timestamps.json`): 10 su 10 depositi, `acceptanceDateTime` del JSON = `<ACCEPTANCE-DATETIME>` dell'intestazione
in ET al secondo. Passa.

**V1** (`v1_validation.json`, `v1/labels_*.csv`): 62 eventi (NF tutti 4, GOV 18, OTHER 20, STRUCT 10 per testo + 10 per
item), mescolati, divisi in 4 pacchetti ciechi (niente classe, niente prezzi), letti da quattro subagenti Claude
Sonnet con il prompt `v1/reader_prompt.md` (sha256 `eab88d85…`).

| Classe del classificatore | il lettore dice STRUCTURAL | NON_FUNDAMENTAL | UNCLEAR | Precisione [Wilson 90 %] | Soglia |
|---|---|---|---|---|---|
| STRUCT (20) | 16 | 0 | 4 | **0,80** [0,62; 0,91] | 0,80 — passa |
| NF (4) | 2 | **2** | 0 | **0,50** [0,18; 0,82] | 0,60 e $n\ge5$ — **fallisce** |
| GOV (18) | 4 | 0 | 14 | — | — |
| OTHER (20) | **17** | 0 | 3 | — | — |

Lettura: il classificatore dice bene "strutturale" quando lo dice (soprattutto per item: utili, 8-K 2.02); **non sa
trovare lo scandalo** perché lo scandalo, all'istante d'entrata, su EDGAR quasi non c'è. I due NF confermati sono
smentite di voci di vendita della società (RVTY 2011, LHX 2008); i due falsi NF parlano di guidance (il codice etico
compariva in un comunicato sugli utili). GOV è per lo più UNCLEAR (partenze senza motivo, nomine, statuti) e OTHER è in
gran parte notizia strutturale sfuggita ai regex.

## 4. Verifica rapida (riga 5 del registro, colpo unico, esplorativa)

Rendimento in eccesso su SPY, apertura $t{+}1$ → chiusura $t{+}h$, **lordo**, media [IC 90 %, bootstrap a grappoli per
settimana ISO, B = 4000, seme 20261124]; netto = lordo − 12 pb. MISURATO, `results/quick_check.json`.

| Classe | $n$ | $h=1$ | $h=5$ (primaria) | $h=10$ | $h=20$ | mediana $h=5$ | quota > 0 |
|---|---|---|---|---|---|---|---|
| tutti | 1539 | −0,02 [−0,15; +0,11] | **+0,15** [−0,15; +0,44] | +0,28 [−0,12; +0,68] | +0,47 [−0,08; +1,04] | +0,03 | 0,50 |
| STRUCT | 1012 | **−0,16** [−0,30; −0,03] | +0,02 [−0,24; +0,29] | +0,19 [−0,13; +0,52] | +0,36 [−0,10; +0,84] | −0,08 | 0,49 |
| NONE | 452 | +0,28 [−0,09; +0,63] | +0,35 [−0,35; +1,07] | +0,29 [−0,61; +1,28] | +0,47 [−0,70; +1,73] | +0,38 | 0,53 |
| OTHER | 53 | +0,10 [−0,72; +0,94] | +1,33 [+0,27; +2,50] | +2,35 [+0,68; +4,09] | +3,45 [+0,45; +6,76] | +0,12 | 0,51 |
| GOV | 18 | +0,04 [−0,57; +0,67] | −1,34 [−4,25; +0,98] | −1,19 [−5,25; +1,79] | −0,94 [−5,24; +2,51] | −0,69 | 0,44 |
| NF (non validato) | 4 | −1,42 [−2,35; −0,61] | −0,29 [−4,00; +3,54] | −0,60 [−4,66; +3,47] | −3,30 [−8,72; +0,55] | −0,17 | 0,50 |
| NF+GOV | 22 | −0,22 [−0,76; +0,36] | −1,15 [−3,55; +0,88] | −1,08 [−4,31; +1,52] | −1,37 [−4,94; +1,58] | −0,69 | 0,45 |

Rispetto alla liquidità (rendimento grezzo, $h=5$): tutti −0,02 % [−0,57; +0,50], STRUCT +0,14 %, NONE −0,39 %,
NF+GOV −1,72 %. Per anno ($h=5$, tutti, lordo): 2006 −0,32, 2007 −0,40, **2008 +1,01**, 2009 −0,97, 2010 −0,57, 2011
−0,10, 2012 +0,58, 2013 −0,42, 2014 +0,29, 2015 +0,26 (%): come in QC-D1 la media positiva viene dal 2008.

**Contrasti a 5 sedute** (le due classi ricampionate insieme per settimana):

| Contrasto | differenza [IC 90 %] |
|---|---|
| NF − STRUCT | −0,32 [−4,82; +4,17] ($n=4$) |
| **NF+GOV − STRUCT** | **−1,18 [−3,49; +0,97]** |
| GOV − STRUCT | −1,37 [−4,28; +1,09] |
| NONE − STRUCT | +0,32 [−0,40; +1,10] |
| OTHER − STRUCT | +1,31 [+0,17; +2,47] |

**Entrata tardiva** (apertura $t{+}3$ → chiusura $t{+}7$, classe con i documenti fino alle 09:00 di $t{+}3$, **netto**):
tutti +0,13 [−0,14; +0,41], STRUCT +0,13 [−0,10; +0,38], NONE +0,09 [−0,62; +0,82], OTHER +1,34 [−0,01; +2,69],
GOV −2,19 [−5,56; +0,50], NF −1,61 [−2,95; −0,44] ($n=5$), NF+GOV −2,10 [−4,81; +0,07] ($n=30$).
**ETF** (13 eventi): +0,47 [−1,16; +2,42] netto.

**Verdetto pre-registrato** (`rules.QUICK_CHECK`): la classe primaria è NF se $n\ge30$, altrimenti NF+GOV se
$n\ge30$, altrimenti "insufficiente" — regola sui **conteggi**, fissata prima dei rendimenti: NF+GOV = 22 ⇒
**insufficiente ⇒ non promettente**. In ogni caso il criterio (c) (V1 superato per NF) era già fallito, e (a) e (b)
avrebbero dato esito negativo con i numeri della tabella.

## 5. La distinzione scandalo/strutturale cambia il risultato?

**No, nei limiti di ciò che si può vedere all'entrata.** (i) La classe non fondamentale è quasi vuota: 4 eventi su
1539 (0,26 %), 22 allargando alle partenze senza causa, cioè **circa 2 l'anno** fra 500 grandi società. Il motivo è
meccanico: la causa di uno scandalo arriva al mercato dai giornali; l'8-K item 5.02 arriva fino a quattro giorni
lavorativi dopo, e spesso non dice il perché. (ii) Dove si misura, il segno è opposto all'ipotesi: NF+GOV −1,15 % a 5
sedute e −2,10 % con l'entrata tardiva, contro +0,02 % / +0,13 % di STRUCT; nessun intervallo esclude lo zero, ma
nessuno è compatibile con un rimbalzo grande. (iii) È ciò che trova l'unica misura diretta della letteratura (Cline,
Walkling, Yore: dopo le indiscrezioni personali dei dirigenti il titolo continua a sottorendere). (iv) La distinzione
che la letteratura sostiene davvero — notizia contro nessuna notizia — qui è piccola: NONE − STRUCT +0,32 %
[−0,40; +1,10] a 5 sedute, sotto i costi di qualunque uso con leva consentita.

**Diagnosi del richiamo (POST HOC, righe 7–8 del registro, nessun rendimento).** Un subagente Sonnet ha compilato da
fonti pubbliche una lista indipendente di 29 episodi 2006–2015 di grandi società: 11 scandali personali di dirigenti,
16 polemiche d'immagine, 2 smentite (`sources/scandal_episodes.{csv,md}`; 24 con data letta sulla fonte; lista
sbilanciata verso i casi famosi, date spesso "entro il giorno", appartenenza all'indice non verificata per tutti). Regola
d'abbinamento scritta e spinta prima di leggere la lista: un evento dello stesso ticker con $t$ fra $D-1$ e $D+3$
sedute (`recall.py`). MISURATO (`results/recall_scandals.csv`):

| | episodi | nel pannello | crollo secondo la regola | classe all'entrata |
|---|---|---|---|---|
| scandalo personale (a) | 11 | 7 | **1** (HP, Hurd, 2010-08-09) | STRUCT (lo stesso 8-K porta i risultati preliminari, item 2.02; il testo ha anche "sexual harassment") |
| immagine (b) | 16 | 13 | 0 | — |
| smentita (c) | 2 | 1 | 0 | — |

Lettura: fra le grandi società gli scandali noti **quasi mai** producono un crollo idiosincratico di −5 % e −4σ alla
chiusura (1 su 21 nel pannello); quando lo producono, la notizia arriva insieme a quella sugli utili. Il caso descritto
dall'utente (−14 % in giornata per uno scandalo personale) è, nei dati 2006–2015, un evento di frequenza quasi nulla
per l'S&P 500, e il suo esito non si può stimare da un solo caso. Limiti: la regola guarda la chiusura (un crollo
intraday recuperato in giornata non è un evento), le date degli episodi possono essere in ritardo di qualche giorno, e
otto episodi riguardano società assenti dal pannello (sopravvivenza).

## 6. Aritmetica verso +0,5 % al giorno (DERIVATO, `stats.growth`, `rules.ARITHMETIC`)

Obiettivo $g^\dagger=\ln1{,}005=0{,}00499$ nat per seduta, netto, sopra il buy-and-hold. Con $\nu$ eventi per
seduta, netto $e$ e deviazione $s$ per evento, frazione $f\le L/k$ ($k$ posizioni aperte in media):
$g(f)=\nu(fe-\tfrac12f^2s^2)-d$, $d$ = costo dei dati per seduta = 20 € / (21 · capitale).

**Limite di frequenza (DIMOSTRATO, una riga).** $g\le\nu f e\le\nu(L/k)e$, quindi serve $e\ge g^\dagger k/(\nu L)$
**qualunque sia la distribuzione**. Per le classi rare ($k=1$):

| Classe | eventi/seduta $\nu$ | $s$ | netto misurato | netto minimo per $g^\dagger$, $L=2$ / $L=5$ | crescita al limite sup. 90 % (miglior caso: $L=5$, 10 000 €) |
|---|---|---|---|---|---|
| tutti | 0,611 ($k=3{,}1$) | 6,5 % | +0,03 % | 1,25 % / 0,50 % (con varianza e costi, a 10 000 €: 1,53 % / 0,97 % lordi) | +0,067 %/giorno |
| STRUCT | 0,402 ($k=2{,}0$) | 5,1 % | −0,10 % | 1,25 % / 0,50 % | +0,013 %/giorno |
| NONE | 0,180 | 8,8 % | +0,23 % | 1,39 % / 0,56 % (con varianza e costi: 2,30 % / 2,20 %) | +0,096 %/giorno |
| OTHER (POST HOC) | 0,021 | 6,0 % | +1,21 % | 11,8 % / 4,7 % (con varianza e costi: 12,5 % / 5,8 %) | +0,147 %/giorno |
| NF+GOV | 0,0087 | 6,5 % | −1,27 % | 28,7 % / 11,5 % | < 0 |
| NF | 0,0016 | 5,1 % | −0,41 % | 157 % / 63 % | +0,013 %/giorno |

**Costo dei dati**: 20 €/mese su 1000 € sono 0,095 %/giorno (il 19 % dell'obiettivo prima di qualunque operazione), su
10 000 € 0,0095 %. Con 1000 € la crescita al valore puntuale è negativa in **ogni** classe (da −0,05 a −0,095 %/giorno).

Conclusione: per la classe dell'ipotesi l'obiettivo è escluso per frequenza anche se il segno fosse quello sperato e
l'effetto fosse cinque volte il più grande crollo medio di un titolo dell'S&P 500 in una settimana; per la classe
frequente è escluso perché il netto per evento è due ordini di grandezza sotto il necessario. Lo stesso vale con la
leva 5 dei CFD su azioni.

## 7. Sopravvivenza e perché la conferma non è stata eseguita

**Peso** (MISURATO, `survivorship_membership.py`, fonti fja05680/sp500 MIT + Wikipedia CC BY-SA; righe dal 2026-08-01
scartate al parsing: 9 + 8): il pannello copre il **53,2 %** dei giorni-membro dell'S&P 500 2006–2015 (dal 43,9 % del
2006 al 61,2 % del 2015); dei 743 ticker membri ne mancano 419: 228 usciti nel periodo (64 acquisiti, 36 retrocessi, 18
scissioni/altro, 1 fallimento esplicito — Lehman — e 109 senza motivo nella fonte), 188 usciti dopo il 2015, 3
semplicemente assenti. Fallimenti e delisting per crisi di membri del periodo nella fonte: Lehman, Washington Mutual,
Circuit City, CIT, la vecchia GM, Dana, Maxim (delisting dal Nasdaq). Ambac, Fannie Mae, Freddie Mac, MBIA, Kodak,
Countrywide, RadioShack sono etichettati "market capitalization changes": i loro crolli mancano tutti. Il confronto per
stringa sottostima la copertura (un cambio di ticker conta come mancante) e 7 ticker del pannello potrebbero essere
riusati (AMD, CIEN, JBL, LDOS, PTC, TER, TMUS; per i primi quattro è la stessa società rientrata).

**Direzione della distorsione.** Mancano soprattutto (a) le società acquisite, i cui crolli prima dell'acquisizione
sono spesso seguiti da un'offerta (gonfierebbe il rimbalzo se ci fossero: la loro assenza lo *abbassa*), e (b) le
società fallite o crollate fuori dall'indice, i cui crolli proseguono (la loro assenza lo *alza*). Il limite
pessimistico pre-registrato (eventi mancanti attesi in proporzione ai giorni-membro mancanti, al 5° percentile della
classe) porta la media a 5 sedute a −3,9 % per tutti, −3,3 % STRUCT, −5,4 % NONE, −3,5 % NF+GOV: è un caso estremo,
non una stima, ma mostra che un effetto della taglia misurata è più piccolo dell'incertezza dovuta alla sopravvivenza.

**Regola d'arresto** (`rules.SURVIVORSHIP`): senza una fonte di prezzi con i delistati la conferma non si esegue. Fonte
più economica che li dichiara: **EODHD Historian, 19,99 USD/mese** (VERIFICATO sulla pagina del fornitore, valuta
indicata solo con "$"; storia "mostly from Jan 2000"; termini: uso privato non commerciale, nessuna ridistribuzione;
copertura reale dei delistati e dei ticker riusati NON VERIFICATA). L'appartenenza storica all'indice si può prendere
dalle liste gratuite (fja05680 + Wikipedia, incomplete) invece che dall'add-on EODHD (29,99 USD/mese, fuori budget).
**Non ne raccomando l'acquisto per questa ipotesi** (§11): non c'è nulla da confermare.

## 8. Disegno dell'avvisatore (solo disegno: nessuna esecuzione, nessun ordine)

Scopo: misurare **in avanti** (dati mai visti, dopo la data di attivazione) se il segnale automatico ha un netto
positivo e se il **veto dell'utente** aggiunge valore. L'avvisatore propone, l'utente decide, tutto è registrato prima
che l'esito sia noto.

**Flusso per seduta $t$ (America/New_York).**

1. 16:10 — *rilevazione*: stessa regola degli eventi (§2) sulle chiusure di $t$ (fonte prezzi con i delistati:
   condizione per attivarlo). Un evento = un messaggio con ticker, $r_t$, $e_t$, $s_t$, $z$.
2. 16:10 → 09:00 di $t{+}1$ — *classificazione congelata*: interrogazione EDGAR (submissions JSON, ogni 5 minuti)
   dei soli emittenti in evento; classe con `research.bad_news.classify` **senza modifiche** (hash del registro).
   Alle 09:00 la classe è definitiva e viene scritta con l'elenco dei documenti visti (adsh, `acceptanceDateTime`).
3. 09:00 — *proposta*: l'avvisatore manda (notifica) la proposta "compra all'apertura, esci alla chiusura di
   $t{+}5$", con la classe, le frasi che hanno fatto scattare la regola, il netto atteso e l'intervallo della
   classe **dalla verifica che lo ha confermato** (mai dall'esplorazione).
4. 09:00 → 09:25 — *decisione dell'utente*: ACCETTA / VETO / NON VISTO, con un campo libero facoltativo (motivo).
   Il registro scrive decisione e istante; dopo le 09:25 la decisione è chiusa e l'eventuale ordine (dell'utente,
   fuori dal sistema) è MOO.
5. Chiusura di $t{+}5$ — *esito*: rendimento dell'evento (apertura $t{+}1$ → chiusura $t{+}5$) contro SPY, scritto
   per **tutti** gli eventi, accettati e non.

**Tabelle (SQLite WAL, append-only con trigger che rifiutano UPDATE/DELETE, come `reader/`).**

| tabella | righe | campi chiave |
|---|---|---|
| `events` | una per evento | ticker, cik, $t$, $r,e,s,z,\beta,\sigma$, hash della regola |
| `evidence` | una per documento EDGAR visto | adsh, form, items, accepted_utc, frasi che hanno colpito |
| `proposals` | una per evento | classe, testo inviato, istante d'invio, hash del codice |
| `decisions` | una per proposta | ACCEPT / VETO / UNSEEN, istante, motivo |
| `outcomes` | una per evento | $R_5$, $R^{SPY}_5$, $X_5$, prezzi usati, fonte |

**Misure pre-registrate (in avanti).**

- **M1 segnale**: media di $X_5$ netto su tutte le proposte della classe primaria, con IC a grappoli per settimana.
- **M2 valore del veto**: $\Delta=\overline{X}_{\rm ACCEPT}-\overline{X}_{\rm tutte}$ (equivalente: le accettate contro le
  vetate). Il veto aggiunge valore se $\Delta>0$ con IC al 90 % sopra zero. Poiché ogni proposta ha un esito (anche
  le vetate), il confronto è appaiato e senza selezione: è un esperimento naturale sul giudizio dell'utente.
- **M3 non visto**: le UNSEEN entrano in M1 e non in M2 (si riporta quante sono: se molte, l'avvisatore non è usabile).
- **Potenza**: l'errore su $\Delta$ è $\approx s\sqrt{1/n_A+1/n_V}$; con $s=6{,}5\,\%$ (§4) e metà vetate, un MDE di
  1 % per evento (unilaterale 5 %, potenza 0,80) vuole circa 1050 eventi: 3,6–6,8 anni (§11). Va scritto prima
  dell'attivazione.
- **Regole fisse**: nessuna modifica della regola o del classificatore durante la misura; una modifica apre una nuova
  versione e azzera il conteggio.

**Costi.** EDGAR gratuito (User-Agent dichiarato dall'utente); prezzi di fine giornata con i delistati e le aperture
ufficiali: fino a 20 €/mese (0,095 %/giorno su 1000 €: la voce che pesa nell'aritmetica del §6). Nessuna chiave di conto,
nessuna API d'ordine: l'avvisatore non può eseguire nulla.

**Quando NON attivarlo.** Se la verifica rapida non è promettente, l'avvisatore non va costruito per
guadagnare; resta utile solo come strumento di misura del giudizio dell'utente (M2), che è una domanda diversa e più
lenta (anni di eventi).

## 9. Deflazione e difetti di misura

**Prove.** Questo studio ha 41 celle riportate (7 classi × 4 orizzonti, 5 contrasti, 7 celle d'entrata tardiva, ETF);
il progetto ha 178 righe nei registri di `docs/research/**` e `docs/crypto/**` al momento della verifica
($\log K=5{,}2$ nat, DISCOVERY_FRONTIER Cor. 3.3). $z$ bilaterale al 10 % dopo Bonferroni: 3,03 sullo studio, 3,45
sul progetto. Nessuna cella ci arriva: la più grande è OTHER a 10 sedute, $t=2{,}16$ ($p=0{,}031$, Bonferroni 1,0); la
continuazione STRUCT a una seduta ha $t\approx-2$ sul lordo.

**Difetti che potrebbero gonfiare un risultato positivo** (qui nessun risultato positivo è dichiarato, ma valgono per
la traccia OTHER e per NONE): sopravvivenza (§7); il pannello è dei membri di oggi, quindi di società che sono andate
bene dopo il 2015; l'apertura di Yahoo non è garantita come prezzo d'asta d'apertura; GICS del 2026; tutto il totale
di OTHER dipende da pochi eventi (i 5 migliori fanno l'88–93 %), quasi tutti nel 2007–2008. **Difetti che potrebbero
abbassarlo**: il classificatore manda in STRUCT anche notizie non strutturali (precisione 0,80) e confonde le classi;
la soglia sul settore toglie i crolli di più società dello stesso settore nello stesso giorno.

**Audit a codice fermo** (subagente Sonnet, sola lettura, dopo la verifica rapida; `bad_news/audit_code.md`): nessun
difetto di codice che sposti le medie. Ricalcolati a mano $\beta,\sigma$ (8 eventi), l'eccesso sul settore (4), il
troncamento a $t{+}2$ (6 date) e tre operazioni (LULU 2015-09-10, COF 2012-01-20, HPQ 2012-08-23: $R$, $R_{\rm SPY}$, $X$
identici a 6 decimali); fuso orario e ora legale corretti; bootstrap e aritmetica conformi alle regole. Quattro limiti di
disegno che contano per la lettura:

- **STRUCT è quasi tutto utili**: 895 dei 1012 eventi hanno l'item 2.02. Il confronto NF − STRUCT è di fatto "scandalo
  contro crollo sugli utili".
- **NONE non vuol dire "nessuna notizia"**: in 167 dei 452 eventi (37 %) un 8-K o un 10-Q arriva dopo l'entrata. È
  "nessun documento EDGAR prima dell'apertura", che è ciò che una regola automatica può sapere.
- **$X=R-R_{\rm SPY}$ non è aggiustato per il beta**: nel 2008–2009 (circa il 30 % degli eventi) i titoli ad alto beta
  muovono $X$ con il mercato; l'intervallo a grappoli per settimana è probabilmente troppo stretto per la stessa
  ragione (gli eventi si concentrano in poche settimane).
- **Richiesta dell'apertura di $t{+}1$**: `events.py` richiede che esista (nessun evento cambia qui, il pannello non ha
  buchi); con una fonte con i delistati favorirebbe i sopravvissuti, e va tolta prima di una conferma (un titolo senza
  apertura conta come perdita).

## 10. Che cosa non è verificato

- **Letteratura**: le cifre di Chan (2003) non sono state lette (testo bloccato); Savor, Larson–Madura, Karpoff–Lee–
  Martin, Jiang–Zhu solo abstract o riassunti; le cifre pubblicate di Cline–Walkling–Yore (lette sul working paper).
- **Classificatore**: la precisione NF non è stimabile (4 eventi); il richiamo della classe "scandalo" non è misurato
  (servirebbe una lista indipendente di scandali con data, fuori da EDGAR); il secondo lettore è un LLM che conosce il
  periodo (gli era chiesto di non usarlo, non è verificabile) e ha letto i primi 9000 caratteri.
- **Dati**: universo dei membri del 2026 (sopravvivenza, §7); 7 ticker forse riusati; i CIK vengono dalla lista del
  2026 (77 eventi UNMAPPED tolti); le aperture Yahoo non sono le aste ufficiali; nessuna notizia di stampa.
- **Fonti a pagamento**: prezzo, copertura dei delistati e termini di EODHD letti sulle pagine del fornitore da un
  subagente; nessun dato EODHD visto.
- **Incidente dichiarato**: nella prima prova di accesso a EDGAR (prima del parser con il taglio) ho stampato due righe
  di metadati di 8-K di 3M, una del 2026-10-20 e una del 2026-11-04 (moduli e item, nessun prezzo): dati successivi al
  taglio, visti per errore, non usati e senza relazione con lo studio. Da lì in poi ogni lettura passa da
  `filings.parse_block` che li scarta e li conta (39 739 righe scartate).
- **Universo stabilito da una lista pubblicata dopo il taglio**: il pannello QC-D1 è definito dai membri del
  2026-11-18 (precedente del progetto); l'informazione che porta è "sopravvissuto fino a oggi", cioè la distorsione del
  §7.

## 11. Passo successivo e modello consigliato

1. **Nessuna conferma e nessun abbonamento per questa ipotesi.** La classe che l'utente ha in mente non è visibile
   all'istante d'entrata da una fonte con orario certo, dove è visibile non rimbalza, e anche se rimbalzasse sarebbe
   troppo rara per +0,5 % al giorno. La finestra 2016-01-01 → 2026-07-31 resta intatta.
2. **Se l'utente vuole comunque mettere alla prova il proprio giudizio** sugli scandali (la sua vera ipotesi è "io so
   distinguere"), l'avvisatore del §8 lo misura in avanti (M2). È una misura lenta: con $s\approx6{,}5\,\%$ e metà
   delle proposte vetate, un valore del veto di 1 % per evento (unilaterale al 5 %, potenza 0,80) richiede circa 1050
   eventi, cioè 3,6–6,8 anni con 150–290 crolli l'anno (pannello / universo storico completo); sugli scandali veri e
   propri (circa 2 l'anno) non è misurabile. Modello: **Sonnet** per il codice (le scelte sono fissate nel §8), nessuna sessione
   Opus finché non ci sono esiti da leggere.
3. **Traccia OTHER** (POST HOC): non è un'ipotesi promettente dopo la deflazione e il lettore dice che sono notizie
   strutturali; la registro solo per completezza. Riprenderla richiederebbe una nuova pre-registrazione, i prezzi con i
   delistati e la finestra di conferma: non lo consiglio.
4. In linea con `DIRECTION_NEXT.md` §8: l'evidenza accumulata indica di fermare la ricerca di +0,5 % al giorno finché
   non cambia una risorsa (capitale, accesso, dati).

## Appendice — riprodurre

Da `backend/`, con il pannello di `quantdesk-data/scenarios_probability_qc_d1_v1` estratto in `/home/user/bnr_data/qc_d1`
(percorso in `study.QC_D1`) e `BAD_NEWS_DATA` puntato a una cartella di lavoro:

```bash
python -m research.registry verify ../docs/research/bad_news/registry.jsonl
```

```bash
python -m pytest tests/test_bad_news.py -q
```

```bash
python -c "from research.bad_news import prices, study; prices.fetch_etfs(study.data_dir()/'etf')"
```

Poi `events`/`edgar`/`texts` (funzioni `study.build_events`, `study.fetch_filings`, `study.fetch_texts`; i file sono
anche in `quantdesk-data/bad_news_rebound_v1`) e i passi `python -m research.bad_news freeze | v0 | v1-sample |
v1-score | quick`. `freeze` e `quick` rifiutano di girare una seconda volta sullo stesso registro.

| Riga | Studio | Che cosa |
|---|---|---|
| 1 | `bad_news_rebound.prereg` | regole, spinte prima di ogni prezzo |
| 2 | `bad_news_rebound.freeze` | codice, emendamenti A1–A3, classi (nessun rendimento) |
| 3 | `bad_news_rebound.v0` | orari EDGAR 10/10 |
| 4 | `bad_news_rebound.v1` | secondo lettore: STRUCT 0,80, NF 2/4 |
| 5 | `bad_news_rebound.quick` | verifica rapida, colpo unico |
| 6 | `bad_news_rebound.decision` | nessuna conferma, regola d'arresto |
| 7 | `bad_news_rebound.recall_prereg` | regola d'abbinamento della diagnosi del richiamo, prima della lista |
| 8 | `bad_news_rebound.recall` | 29 episodi noti: 21 nel pannello, 1 crollo secondo la regola (STRUCT) |
