# Nuova direzione (seconda sessione "direction next"): la piccolezza protetta da una regola — offerte di riacquisto USA con priorità ai lotti dispari

Data: 2026-11-24. Ramo `research/direction-next` (ricreato da `main` @ `dc741e5`, dopo l'unione del lavoro della
prima sessione, `DIRECTION_NEXT.md`). Nessun ordine, nessuna chiave, nessun conto. Nessuna modifica a `CLAUDE.md`, a
`backend/agent/`, ai pacchetti esistenti o ai protocolli congelati.

*(La sezione "La scelta, in dieci righe" è stata scritta e spinta, commit `9bad984`, prima di leggere qualunque prezzo;
il resto è stato scritto dopo le verifiche.)*

## La scelta, in dieci righe (scritta prima delle verifiche)

1. **Mercato e strumento**: azioni USA (NYSE, Nasdaq) di società operative che lanciano un'**offerta pubblica di
   riacquisto di azioni proprie in contanti** (modulo SEC SC TO-I, "Dutch auction" o prezzo fisso).
2. **Metodo**: comprare **al più 99 azioni** qualche seduta prima della scadenza e aderire all'offerta. La regola SEC
   13e-4(f)(3) permette all'emittente di accettare **per primi, senza riparto**, i possessori di meno di 100 azioni che
   le offrono tutte; quasi ogni offerta usa questa facoltà.
3. **Perché questa**: è la forma più netta dell'ipotesi dell'utente. La Prop. A di `DIRECTION_NEXT.md` dice che la
   piccolezza rende solo se una **barriera** tiene fuori gli altri. Qui la barriera è una **regola**: chi ha 100 azioni o
   più viene ripartito e non può usarla, qualunque sia la sua velocità o il suo capitale.
4. **Perché la rendita non si azzera con molti piccoli** (argomento, da misurare): il prezzo di mercato lo fanno i grandi
   possessori ripartiti, $P\approx\pi T+(1-\pi)P_{\rm dopo}$; il lotto dispari incassa $T$ pieno; i piccoli arbitraggisti
   comprano dai grandi e restano una frazione minima dell'offerta.
5. **Non è una gara di velocità**: l'offerta dura almeno 20 giorni lavorativi (13e-4(f)(1)); si entra giorni prima.
6. **Chi perde a favore dell'utente**: nessuno in senso stretto; l'emittente paga un premio a chi aderisce e la regola
   dei lotti dispari ne assegna una parte senza riparto ai piccoli.
7. **Dati**: termini e esiti da EDGAR (pubblico, senza chiave); prezzi giornalieri da Yahoo (senza chiave; termini
   d'uso: vedi §8). Esplorazione 2016–2022; **2023-01 → 2026-07 resta intatto** per una conferma a colpo unico.
8. **Rischi noti prima**: accesso (IBKR oggi non usabile; Fineco: adesione a OPA USA non verificata), **ritenuta USA sul
   lordo** pagato ai non residenti, eventi pochi (≈ 30–40 l'anno), offerte ritirate, sopravvivenza dei ticker su Yahoo.
9. **Verifica rapida QO1** pre-registrata (riga del registro prima di ogni prezzo): netto per evento con entrata al
   **massimo** della seduta, uscita al prezzo minimo dell'intervallo, costi fissi da conto piccolo.
10. **Probabilità a priori** (registrate con la riga di pre-registrazione, quindi prima dei dati): QO1 passa 0,40;
    superare una conferma 0,25; arrivare a +0,5 % al giorno netto **0,01** (servirebbe ≈ 5 % netto medio per evento
    con tutto il capitale in ogni offerta; gli scarti plausibili sono 1–3 %).

## 0. Esito in breve

| Voce | Esito |
|---|---|
| Direzione scelta | offerte di riacquisto in contanti di emittenti USA (SC TO-I) con **priorità ai lotti dispari**: comprare ≤ 99 azioni prima della scadenza e aderire. È l'ipotesi dell'utente nella forma più forte: la piccolezza protetta da una **regola** (17 CFR 240.13e-4(f)(3), VERIFICATO) |
| Eventi (EDGAR, depositi 2016–2022) | 316 offerte con la clausola; 143 di fondi esclusi; **166 idonee** (offerte in contanti per azioni ordinarie di società operative); 117 con ticker, 81 con prezzi ed esito |
| **QO1, colpo unico pre-registrato** (riga 10 → 11) | **INDETERMINATE**: il 51 % delle offerte idonee è escluso (43 società oggi senza ticker, 30 senza prezzi Yahoo, 6 senza termini, 5 per integrità, 2 altre), sopra la soglia del 40 %. Stima puntuale: netto **−8,9 % per evento** [−11,9; −5,9], mediana −11,3 %, 12 % positivi |
| Perché negativa | la regola comprava **sempre**, anche quando il titolo valeva già più di quanto il lotto dispari avrebbe incassato, e incassava il **minimo** dell'intervallo delle aste olandesi: tre sedute prima della scadenza il prezzo sta di solito sopra quel minimo (aste olandesi −10,1 %, n = 64; prezzo fisso −4,5 %, n = 17). È un difetto di disegno visto dopo, non un risultato sul meccanismo |
| **QO1b, diagnostica post hoc dichiarata** (riga 12 → 13, registrata prima del calcolo) | stesso campione, si compra solo se la chiusura del giorno prima è sotto il prezzo d'offerta al netto dei costi: **12 eventi su 81** (15 %); netto **+12,3 %** per evento [−0,8; +23,5], mediana +6,2 %, 10 su 12 positivi; senza i 3 migliori −0,4 % ⇒ **NO_LEAD** (n < 20, limite inferiore < 0). Quattro dei 12 sono **artefatti di dati** (prezzo d'offerta in CAD contro quotazione in USD, frazionamento, ticker riusato): senza di essi 8 eventi, media +2,3 %, mediana +4,2 %, uno a −49 % (offerta ritirata a marzo 2020) |
| Rispetto a +0,5 %/giorno | **escluso dall'aritmetica della frequenza misurata**: le occasioni con il prezzo sotto l'offerta sono ≈ 2–4 l'anno; anche a +4 % netti ciascuna fanno ≈ 0,02–0,04 %/giorno. Per +0,5 %/giorno servirebbe ≈ +50 % per occasione. In più, la ritenuta USA sul lordo (§6) limiterebbe un non residente a 3–6 adesioni l'anno |
| Ipotesi dell'utente (piccolezza) | **terza verifica**: qui la barriera esiste davvero (una regola), ma il mercato la prezza: nella maggior parte delle offerte il prezzo prima della scadenza sta già sopra ciò che il lotto dispari incassa. Dove non lo fa, le occasioni sono poche e piccole: la regola protegge una rendita, ma una rendita di **decine di dollari, poche volte l'anno** |
| Probabilità dopo le verifiche | superare una conferma della forma corretta (con il filtro di QO1b) ≈ 0,10; arrivare a +0,5 %/giorno **< 0,1 %** |
| Passo successivo | nessuna conferma necessaria per l'obiettivo. Opzionale (per sapere se la piccolezza protetta da una regola rende *qualcosa*): una conferma a colpo unico sul 2023-01 → 2026-07 con dati licenziati, prompt nel §9 (**Sonnet**). Per l'obiettivo: fermarsi finché non cambia una risorsa (§8) |

## 1. Che cosa il progetto ha misurato e chiuso, e perché (dalle fonti)

Letti nelle sezioni d'esito, di scelta e di piano (e, dove serviva, nei dettagli): `DIRECTION.md`, `DIRECTION_2.md`,
`DIRECTION_3.md`, `DIRECTION_NEXT.md` (la prima sessione con questo stesso compito, chiusa oggi alla verifica
rapida), `DISCOVERY_FRONTIER.md`, `ADVANTAGES.md`, `PREMIA_X2.md`, `EXPLORE_X2.md`, `SCENARIOS_INFORMATION.md`,
`SCENARIOS_PROBABILITY.md`, `INDEX_CLOSE.md`, `FDA_CALENDAR.md`; `docs/crypto/THINBOOK.md`, `FORCED_FLOW.md`,
`ANNOUNCEMENTS.md`, `DELIST_SHORT.md`. La cartella `docs/research/lean/` non esiste: il Lean sta in
`research/lean/Ceiling/` (descritto in `CEILING_THEORY.md` e `DISCOVERY_FRONTIER.md`).

| Direzione | Esito | Perché, in una riga | Fonte |
|---|---|---|---|
| Modelli del progetto (SDE, Fokker–Planck, HJB, TDA, olomorfi) | rumore in undici backtest | — | `SCENARIOS_PROBABILITY.md` §1 |
| F1, funding estremo (Binance) | chiusa | il carry è prezzato (pendenza ≈ −1) | `DIRECTION.md` §2.3 |
| Libri sottili di Kraken, quotazione passiva coperta | chiusa a G3 | il funding paga la selezione avversa | `THINBOOK.md` |
| Crolli da liquidazione (A′) | non confermata (C1 −0,04 %) | cella scelta dopo aver guardato | `FORCED_FLOW.md` |
| Annunci di quotazione | C1 passa ai prezzi Binance, non eseguibile | serve un canale ≤ 3 s | `ANNOUNCEMENTS.md` |
| Ritiri dal listino, corto | C-DL passa su Binance, G-DL1 fallisce su Kraken | le monete vendibili dall'utente non scendono | `DELIST_SHORT.md` |
| Corto sulle nuove quotazioni | E1 fallisce ($t=0{,}33$) | premio per rischio di coda | `EXPLORE_X2.md` |
| Premi noti (trend, carry, future) | ×2/anno non raggiungibile | Sharpe netto accessibile 0,3–1,0 | `PREMIA_X2.md` |
| Velocità, costo, informazione | non costruibili | rendita = distanza dal concorrente marginale (Prop. 1) | `ADVANTAGES.md` |
| Perpetual su azioni, libro trasversale orario, lanci (KQ1–KQ7) | sette nulli | sotto i costi o senza distorsione | `DIRECTION_3.md` §2 |
| Ultima mezz'ora dell'indice (S3) | G0 fallito | +1,7 pb lordi al giorno contro un giro da 3,8–6,7 pb | `INDEX_CLOSE.md` |
| Calendario FDA (D) | D0 fallito | richiamo 0,655 < 0,70 | `FDA_CALENDAR.md` |
| **Funding all'istante di pagamento** (prima sessione di oggi) | **chiusa alla verifica rapida** | entro un minuto il prezzo sconta più del funding ($\lambda\approx1{,}3$); la piccolezza senza barriera non rende | `DIRECTION_NEXT.md` §3, §7 |

Lezioni usate come criteri, dalle fonti: **(a)** un reddito che chiunque può incassare è il prezzo di un costo o di un
rischio (ADVANTAGES Prop. 1); **(b)** celle scelte dopo aver guardato, con il totale in pochi giorni, non si
confermano; **(c)** per un conto piccolo mordono costi per ordine, leva e accesso; **(d)** (nuova, dalla prima sessione
di oggi) la piccolezza è necessaria ma non sufficiente: serve una barriera che tenga fuori **gli altri piccoli**
(Prop. A di `DIRECTION_NEXT.md`), e i mercati cripto dell'utente non ne hanno mostrata nessuna.

**Aritmetica dell'obiettivo** (come in `DIRECTION_NEXT.md` §1, DERIVATO FORMALMENTE): $+0{,}5\,\%$ al giorno composto è
$g^\dagger=\ln1{,}005=0{,}00499$ nat al giorno, cioè $1{,}82$ nat (×6,17) in un anno di 365 giorni. Il budget di
20 €/mese, se speso, vale $0{,}066\,\%$ al giorno sul capitale. La direzione di questa sessione non richiede dati a
pagamento per l'esplorazione (EDGAR e Yahoo sono gratuiti); una conferma con dati licenziati costerebbe un mese di un
fornitore (§8).

## 2. Candidate considerate e scelta

Criterio, dalla lezione (d): cercare una **regola esterna** che escluda chi è grande o veloce, in un mercato
accessibile legalmente dall'Italia.

| # | Candidata | Barriera che tiene fuori gli altri? | Esito | Motivo |
|---|---|---|---|---|
| **A** | **Offerte di riacquisto USA con priorità ai lotti dispari** (SC TO-I, < 100 azioni) | **sì: una regola SEC** (13e-4(f)(3)) dà la priorità solo a chi possiede meno di 100 azioni; i grandi sono ripartiti | **scelta** | §3; l'unica candidata in cui la piccolezza è un diritto, non una condizione di fatto |
| B | Sblocchi di token (corto prima dei grandi sblocchi), calendario gratuito da DefiLlama | no: il calendario è pubblico per tutti | esclusa | già scartata (`DIRECTION_2.md` riga J): deriva lenta, Sharpe da fattore; e il funding dei corti la prezza (lezione F1) |
| C | Mercati pre-lancio di Hyperliquid (*hyperps*) | no | esclusa | storia gratuita solo 5000 candele; è una variante del corto sulle nuove quotazioni (E1 fallito) |
| D | Leva per conti piccoli (scaglioni di margine di Hyperliquid) applicata al carry coperto | no: chiunque può aprire un conto piccolo | esclusa dall'aritmetica | 0,03 %/giorno per unità di nozionale; la gamba coperta su una venue SEE è limitata a 2:1 (ESMA, VERIFICATO in `DIRECTION_NEXT.md`): $\le0{,}06\,\%$/giorno sul capitale |
| E | Quote minime garantite nei collocamenti italiani (IPO con "lotto minimo") | sì (per persona) | esclusa dall'aritmetica | pochi collocamenti l'anno con tranche retail; Fineco senza API; orizzonte di settimane |
| F | Diritto di recesso, *sell-out* e *squeeze-out* italiani | sì (per prezzo di legge) | esclusa dall'aritmetica | pochi eventi, mesi d'orizzonte (`DIRECTION_NEXT.md` riga F) |
| G | Offerte di scambio *split-off* USA (sconto del 7 % e priorità ai lotti dispari) | sì | dentro A, esclusa dal campione | rarissime (1–3 l'anno) e l'adesione a uno scambio di titoli da parte di un retail UE è dubbia (prospetto); il filtro di QO1 esclude le offerte di scambio |
| H | Fondi chiusi USA che si ricomprano quote a 98 % del NAV | sì (lotti dispari) | esclusa per accesso | un retail UE non può comprare fondi USA senza KID (PRIIPs) |
| I | Exchange di scommesse autorizzati ADM | sì (segmentazione per legge) | fuori perimetro | come in `DIRECTION_2.md` riga P |

## 3. Il meccanismo e che cosa prevede la teoria

**La regola** (VERIFICATO, 17 CFR 240.13e-4(f)(3)(i), `direction_next/sources/oddlot_sources.md` §1): l'emittente
può accettare "all securities tendered by persons who own, beneficially or of record, an aggregate of not more than a
specified number which is less than one hundred shares of such security and who tender all their securities, before
prorating securities tendered by others". È una **facoltà** dell'emittente; per questo QO1 richiede la clausola nel
testo dell'offerta. L'offerta resta aperta almeno 20 giorni lavorativi ((f)(1)), il pagamento è "promptly" ((f)(5)),
un cambio di prezzo la prolunga di 10 giorni lavorativi (14e-1(b)).

**Proposizione B (rendita del lotto dispari; DERIVATO FORMALMENTE: neutralità al rischio dichiarata, costi del
grande possessore ignorati).** Un'offerta compra $Q$ azioni a $T$ (in un'asta olandese $T$ è il prezzo di chiusura,
$\ge$ il minimo dell'intervallo $T_{\min}$). Siano $S$ le azioni offerte e $O$ quelle dei lotti dispari, accettate per
prime. Se $S>Q$, il fattore di riparto dei grandi è $\pi=(Q-O)/(S-O)$. Un grande possessore è indifferente fra vendere
sul mercato e aderire se il prezzo prima della scadenza è
$$P_m=\hat\pi\,T+(1-\hat\pi)\,\mathbb E[P_{\rm dopo}]-\rho ,$$
con $\hat\pi$ il riparto atteso, $P_{\rm dopo}$ il prezzo dopo l'offerta e $\rho$ il premio per tempo e rischio. Il
lotto dispari incassa $T$ su tutte le azioni, quindi guadagna
$$s=T-P_m=(1-\hat\pi)\big(T-\mathbb E[P_{\rm dopo}]\big)+\rho .$$
(i) $s>0$ se l'offerta è sovrasottoscritta e paga un premio sul prezzo successivo. (ii) **L'ingresso di altri piccoli
non riduce $s$**: ogni arbitraggista aggiunge al più 99 azioni a $O$, e $\partial\pi/\partial O=(Q-S)/(S-O)^2<0$:
abbassa il riparto dei grandi e quindi $P_m$, cioè allarga lo scarto invece di chiuderlo, finché $n\cdot99$ resta
piccolo rispetto a $Q$. A differenza della Prop. A di `DIRECTION_NEXT.md`, il monte non è fisso: ogni nuovo piccolo
porta con sé la propria quota, pagata dai grandi ripartiti. (iii) La capacità per persona è $99\,T$ dollari per
offerta, il che esclude chiunque abbia più di qualche migliaio di dollari da investire **per evento**.
*Dim.* (i)–(ii) seguono dalla formula di $P_m$ e dalla derivata di $\pi$; (iii) dalla regola. $\square$

**Previsione falsificabile, scritta prima dei dati:** se la Prop. B descrive il mercato, comprando tre sedute prima
della scadenza al **massimo** della seduta e incassando il **minimo** dell'intervallo, il netto per evento è positivo
nella media e nella mediana; se il prezzo di mercato sale fino a $T$ (per esempio perché le offerte sono di solito
sottosottoscritte, $\hat\pi=1$), il netto è negativo per i costi.

**Che cosa QO1 sottostima e sovrastima** (dichiarato prima): sottostima l'incasso delle aste olandesi chiuse sopra il
minimo dell'intervallo (usa sempre $T_{\min}$) e ignora i dividendi incassati nel frattempo; entra al massimo della
seduta (pessimistico); non vede la ritenuta USA (§6) né le scadenze interne del broker; i ticker spariti da Yahoo
(società poi acquisite o ritirate) mancano.

## 4. La verifica rapida QO1 (pre-registrata)

Registro `docs/research/direction_next/registry.jsonl`: le righe 1–9 sono della prima sessione; **riga 10** = questa
pre-registrazione (commit del codice `9bad984`, riga spinta in `13538f3`, **prima di qualunque prezzo** di qualunque
emittente; la riga ha `git_dirty: true` perché `.gitignore` era modificato in quel momento, e porta lo sha256 di ogni
modulo). Le regole sono `backend/research/oddlot/rules.py`; il comando `python -m research.oddlot qo1` rifiuta di
girare se il codice non coincide con gli sha256 della riga 10, e rifiuta una seconda esecuzione.

- **Eventi.** Ricerca a testo pieno di EDGAR, modulo SC TO-I (solo depositi iniziali), frasi "odd lot" o "odd lots",
  depositati 2016-01-01 → 2022-12-31; esclusi fondi (SIC 6722/6726 o assente); solo offerte in contanti per azioni
  ordinarie (esclusi gli scambi). Termini: $T_{\rm pess}$ = il minimo fra tutti i prezzi d'offerta trovati
  nell'offerta iniziale e in ogni suo emendamento (estremo basso dell'intervallo o prezzo fisso); $E_0$ = la prima
  scadenza programmata nel testo iniziale. Esito dagli emendamenti con lo stesso numero di file SEC: **completata**
  (un emendamento depositato dal giorno $E_0$ in poi con "final results"/"accepted for purchase", non di sola
  proroga), **ritirata**, o **ignota**.
- **Giro $R_{\rm OL}$.** Acquisto al **massimo** della seduta $D$ = 3 sedute NYSE prima di $E_0$ (prezzi Yahoo
  riportati alle unità nominali togliendo i frazionamenti successivi); azioni $=\min(99,\lfloor1080/P\rfloor)$
  (1000 € a 1,08). Uscita: $T_{\rm pess}$ in contanti 3 sedute dopo l'emendamento di completamento; se ritirata, il
  **minimo** della prima seduta dopo l'annuncio; se ignota, esclusa (sensibilità S_UNK: minimo della seduta $E_0+2$).
- **Costi.** Primario: 10 USD fissi per evento + 0,20 % del nozionale (commissione, costo dell'operazione societaria,
  cambio; tipo Fineco, NON VERIFICATO). Secondari: tipo IBKR 2 USD + 0,05 %; lordo.
- **Statistica.** Media per evento; bootstrap a grappoli per mese d'entrata (5000, seme 20261124); IC 90 %; limite
  inferiore unilaterale al 95 %.
- **Cancello QO1** (tutte): media netta primaria $\ge+0{,}50\,\%$ per evento; limite inferiore $>0$; media $>0$ senza
  i 3 eventi migliori; mediana $>0$. INDETERMINATE se meno di 30 eventi con esito o più del 40 % delle offerte idonee
  escluse. PASS ⇒ direzione tenuta, conferma a colpo unico sul 2023-01 → 2026-07; FAIL ⇒ chiusa.
- **Sviluppo del parser.** Solo sul testo EDGAR delle offerte del 2015 (finestra `dev`, mai prezzata): due correzioni
  (le scadenze scritte "5:00 P.M." e gli emendamenti precedenti alla scadenza che ripetono "accepted for purchase").

## 5. Risultati

### 5.1 QO1 (colpo unico, `results/qo1.json`, riga 11 del registro)

| Passo | Offerte |
|---|---|
| depositi SC TO-I con "odd lot(s)", 2016–2022 | 316 |
| esclusi: fondi (SIC 6722/6726 o assente) | 143 |
| esclusi: non offerte in contanti per azioni ordinarie | 7 |
| **idonee** | **166** |
| senza termini estraibili / senza ticker oggi (società poi acquisite o ritirate) | 6 / 43 |
| senza barre Yahoo / prezzo > capitale / esito ignoto / integrità ($T/P\notin[0{,}5;2]$) | 30 / 1 / 1 / 5 |
| **con esito, nella statistica** | **81** (80 completate, 1 ritirata), 45 mesi |

Esclusione 85/166 = **51 %** > 40 % ⇒ **INDETERMINATE**, come fissato nella riga 10. La stima che il cancello non
legge:

| Misura (netto per evento) | Media [IC 90 %] | Mediana | Quota > 0 |
|---|---|---|---|
| costi primari (10 USD + 0,20 %) | −8,91 % [−11,88; −5,86] | −11,34 % | 0,12 |
| costi tipo IBKR / lordo | −7,49 % / −7,12 % | −9,97 % / −9,74 % | 0,20 / 0,21 |
| aste olandesi (64) / prezzo fisso (17) | −10,09 % / −4,47 % | −11,78 % / −3,33 % | 0,09 / 0,24 |
| meno l'S&P 500 (SPY) sullo stesso intervallo | −9,30 % | −11,75 % | 0,15 |
| libro di 1080 USD, eventi in ordine finché c'è cassa | −0,13 % al giorno | | |

Negativa in ogni anno 2016–2022. **Lettura**: il numero misura soprattutto la regola, non il meccanismo. Tre sedute
prima della scadenza il titolo sta di solito **sopra** il minimo dell'intervallo (nelle aste olandesi il prezzo di
chiusura è spesso più alto del minimo, e le offerte non sovrasottoscritte non hanno riparto), quindi comprare sempre e
incassare il minimo perde per costruzione. Non dice quanto incassa chi compra solo quando conviene.

### 5.2 QO1b (diagnostica post hoc, dichiarata; `results/qo1b.json`, righe 12–13)

Regola aggiunta dopo QO1 e registrata prima di calcolarla: si compra (sempre al massimo della seduta $D$) solo se alla
chiusura della seduta precedente il netto al minimo dell'intervallo sarebbe positivo. Interpretazione fissata prima:
LEAD se $n\ge20$, media $>0$ e limite inferiore $>0$; altrimenti la direzione è chiusa alla verifica rapida.

| Misura | Valore |
|---|---|
| eventi che passano il filtro | **12 su 81** (15 %), in 7 anni |
| netto primario per evento | **+12,3 %** [−0,8; +23,5]; mediana +6,2 %; 10/12 positivi; senza i 3 migliori −0,4 % |
| lordo | +14,0 % [+0,9; +25,1] |
| verdetto dichiarato | **NO_LEAD** (n < 20, limite inferiore < 0) |
| libro di 1080 USD (7 presi) | +0,007 % al giorno |

**Difetti di misura nei 12** (controllo post hoc, non registrato, che non cambia il verdetto): MNST (+84 %: il
fattore di frazionamento 6 dopo il 2016 è applicato male, $T/P=1{,}85$ è impossibile per un'offerta vera); IMO due
volte (+34 % e +7 %: Imperial Oil offre in **dollari canadesi**, la quotazione Yahoo è in dollari USA, il rapporto
1,35 è il cambio); IVT 2018 (+5 %: InvenTrust è quotata solo dal 2021, la serie del 2018 è di un altro titolo con lo
stesso simbolo). Senza questi quattro: **8 eventi, media +2,3 %, mediana +4,2 %, 6 positivi, uno a −49 %** (MGM,
offerta ritirata a marzo 2020). Gli stessi difetti toccano anche QO1 (IVT 2016, HLF, CVLG, WHLR fuori dal filtro di
integrità o vicino al bordo), in entrambi i versi.

### 5.3 Che cosa significa

1. **Il meccanismo esiste ma è raro.** Solo nel 15 % delle offerte prezzate il titolo, tre sedute prima, valeva meno
   di quanto il lotto dispari avrebbe incassato al minimo. Nelle altre il mercato aveva già prezzato la priorità (o
   l'offerta non era sovrasottoscritta). È coerente con Bagwell (1992, abstract letto): i prezzi scendono verso la
   scadenza solo nelle offerte con riparto.
2. **La frequenza decide l'obiettivo.** Con la copertura di Yahoo (81 offerte su 166) le occasioni sono 12 in 7 anni;
   anche raddoppiandole per i titoli mancanti sono **≈ 3–4 l'anno**. A +4 % netti ciascuna:
   $3{,}5\times\ln1{,}04/365\approx0{,}04\,\%$ al giorno. Per $+0{,}5\,\%$ al giorno servirebbe $\approx+52\,\%$ per
   occasione. **Escluso dall'aritmetica**, prima ancora della ritenuta USA.
3. **La previsione della Prop. B** (scarto positivo nella media e nella mediana) è **falsificata nella forma "sempre"**
   e **non decisa** nella forma filtrata (troppi pochi eventi).

## 6. Accesso: broker, scadenze interne, ritenuta USA, imposte

Fonti in `docs/research/direction_next/sources/oddlot_sources.md` (subagente Sonnet, riletto da me).

- **Legalità.** Comprare azioni USA singole è consentito a un retail italiano (il KID PRIIPs riguarda i prodotti
  confezionati, non le azioni); aderire a un'offerta in contanti di un emittente USA è un'operazione societaria
  volontaria. L'offerta deve essere aperta a tutti i possessori ((f)(8)(i), VERIFICATO). Nessun blocco da aggirare.
- **IBKR** (oggi non usabile per il login a TWS): l'elezione si farebbe dal Client Portal web ("Corporate Action
  Manager"), quindi forse anche senza TWS; operazioni volontarie "Free"; scadenza interna anticipata (giorni, non
  precisata per gli USA). Tutto **NON VERIFICATO** (pagine IBKR in 403 dal sandbox).
- **Fineco**: commissione azioni USA 3,95–12,95 USD per ordine (VERIFICATO); **se accetti istruzioni di adesione a
  un'offerta USA, con quale scadenza e costo: NON VERIFICATO** (nulla nelle Condizioni Generali).
- **Ritenuta USA sul lordo (il punto che decide l'accesso).** Per 26 USC 302(b)(3) (VERIFICATO) chi cede **tutte** le
  azioni ha il trattamento di una vendita, non di un dividendo: per un non residente niente imposta USA. Ma i documenti
  d'offerta scrivono di regola che il depositario o l'agente "will withhold … 30% … from the gross proceeds paid to a
  Non-U.S. Holder", rimborsabile chiedendolo (citazioni da testi generici, NON VERIFICATO in una fonte primaria IRS).
  **Aritmetica** (DIMOSTRATO, contabilità): se a ogni adesione resta bloccata una frazione $w$ del lordo fino al
  rimborso (dichiarazione USA dell'anno dopo), con capitale $W$ e incasso per evento $\approx W$ si possono fare al
  più $\lfloor1/w\rfloor$ eventi prima di avere il conto vuoto: **3 l'anno con $w=0{,}30$, 6 con $w=0{,}15$**. Con uno
  scarto netto di qualche punto per evento la crescita annua resta sotto il 10–20 %, cioè $\le0{,}05\,\%$ al giorno,
  qualunque sia l'effetto. Il rimborso richiede una dichiarazione USA da non residente (1040-NR; probabilmente un
  ITIN), NON VERIFICATO. **Senza la certezza che il broker non trattenga nulla a chi cede tutto, la direzione non è
  eseguibile dall'utente con frequenza.**
- **Imposte italiane**: plusvalenza (26 %, redditi diversi) o reddito di capitale (art. 47 c.7 TUIR per il recesso
  tipico)? Nessuna fonte primaria per il riacquisto da parte di una società estera: NON VERIFICATO.
- **Dati.** EDGAR: 10 richieste/s e User-Agent dichiarato (VERIFICATO; client generico senza dati dell'utente). Yahoo:
  i termini letti **vietano l'accesso automatizzato senza permesso** (VERIFICATO sulla parte letta). Il progetto usa
  già Yahoo (`yfinance`, `SCENARIOS_PROBABILITY.md` QC-D1) e QO1 lo usa per una verifica esplorativa personale; per una
  conferma il dato giusto è un fornitore licenziato con i titoli ritirati (EODHD "Historian" 19,99 USD per un mese,
  VERIFICATO in `fda_calendar/sources/price_sources.md`: dentro il budget di 20 €/mese).

## 7. Probabilità, correzione per le prove del progetto, difetti di misura

**A priori** (riga 10, registrate prima dei dati): QO1 passa 0,40; superare una conferma 0,25; +0,5 %/giorno 0,01.

**Dopo le verifiche** (giudizi, con il ragionamento):

| Strada | P(superare una conferma) | P(+0,5 %/giorno) | Ragionamento |
|---|---|---|---|
| lotti dispari, forma "sempre" (QO1) | < 1 % | ≈ 0 | negativa in ogni anno; perde per costruzione quando il titolo sta sopra l'offerta |
| lotti dispari, forma filtrata (QO1b) | ≈ 0,10 | **< 0,1 %** | 12 eventi in 7 anni, quattro artefatti; senza di essi +2,3 % medio con una coda a −49 %; frequenza ≈ 3–4 l'anno; ritenuta USA sul lordo |
| (per confronto, da `DIRECTION_NEXT.md`) funding all'istante su Hyperliquid ai secondi | ≈ 3 % | ≈ 0,5 % | l'unica porta lasciata aperta dalla prima sessione |

**Correzione per tutte le prove del progetto.** Prima di questa sessione i registri contavano circa 173 righe e
qualche migliaio di celle; questa ne aggiunge 4 (QO1: una cella decisiva e una dozzina di secondarie; QO1b: tre). Con
Bonferroni su $K\approx1000$ celle la soglia unilaterale al 5 % è $z\approx3{,}9$. Nessun risultato positivo della
sessione la supera: il lordo di QO1b ha $t\approx1{,}9$ (+14,0 % con errore 7,4 %), il netto $t\approx1{,}65$, e
sono post hoc. **Nessun risultato positivo resta dopo la correzione.** Nella lingua di `DISCOVERY_FRONTIER.md`
(Cor. 3.3), QO1b ha 12 eventi con deviazione ≈ 31 % per evento: l'informazione che porta su una media di qualche punto
è $\approx n\,\mu^2/(2\sigma^2)\approx12\cdot0{,}04^2/(2\cdot0{,}1)\approx0{,}1$ nat, contro $\log K\approx4$–$5$ nat di
selezione già spesi dal progetto: nemmeno un effetto vero di quella taglia sarebbe dimostrabile con questi eventi.

**Difetti che potrebbero aver gonfiato QO1b**: i quattro artefatti del §5.2 (valuta, frazionamento, ticker riusato);
la selezione della regola dopo aver visto QO1; un solo anno di offerte ritirate (2020). **Difetti che potrebbero aver
sgonfiato entrambe**: l'incasso al **minimo** dell'intervallo (le aste olandesi chiudono spesso più in alto),
l'entrata al **massimo** della seduta, i dividendi ignorati, l'entrata fissa a tre sedute (un compratore paziente
compra quando lo scarto si apre, non in una seduta stabilita). **Difetti di copertura**: il 26 % delle offerte idonee
è di società oggi senza ticker (poi acquisite o ritirate), mancanti in Yahoo; non è noto se il loro scarto fosse
diverso.

## 8. Passo successivo e modello consigliato

1. **Per l'obiettivo +0,5 % al giorno: nessuna conferma da eseguire.** La direzione è esclusa dall'aritmetica della
   frequenza misurata (≈ 3–4 occasioni l'anno) prima ancora dell'accesso. Con questa sessione salgono a tre le
   verifiche dell'ipotesi della piccolezza (libri sottili di Kraken, funding all'istante, lotti dispari): due volte
   la barriera non c'era, la terza c'era ma proteggeva una rendita minuscola. **L'indicazione è la stessa di
   `DIRECTION_NEXT.md` §8: fermare la ricerca di +0,5 % al giorno finché non cambia una risorsa** (più capitale, un
   accesso nuovo, un canale veloce). Non è un abbassamento dell'obiettivo: con queste risorse nessuna strada misurata
   lo raggiunge.
2. **Opzionale, per la conoscenza** (vale la pena solo se l'utente vuole sapere se la piccolezza protetta da una
   regola rende *qualcosa* al netto): una conferma a colpo unico della forma filtrata sul **2023-01 → 2026-07**, mai
   toccato, con i quattro difetti di dati corretti **prima** di guardare i prezzi e un fornitore licenziato con i
   titoli ritirati. Prompt nel §9. Modello: **Sonnet 5.5** (lavoro meccanico: la regola è scritta qui; Opus solo per
   rileggere la pre-registrazione prima del congelamento, se disponibile). Probabilità di passare ≈ 0,10; anche se
   passasse, vale qualche decina di dollari l'anno su 1000 €.
3. **Azioni per l'utente** (nessuna richiede di guardare prezzi):
   - chiedere per iscritto a **Fineco** e a **IBKR**: (a) se accettano l'adesione di un cliente italiano a
     un'offerta in contanti di un emittente USA, con la scelta "odd lot"; (b) la scadenza interna; (c) il costo;
     (d) **se trattengono una ritenuta USA sul lordo** a chi cede tutte le azioni, e come si recupera;
   - risolvere il login di TWS (IBKR); verificare se il Client Portal web funziona già;
   - se si vuole il punto 2: un mese di un fornitore con i titoli ritirati (EODHD "Historian" 19,99 USD, dentro il
     budget di 20 €/mese) e la chiave messa in una variabile d'ambiente sul proprio computer, non nella chat.

## 9. Prompt per la sessione successiva (opzionale, §8 punto 2)

---

Modello: Sonnet 5.5 (Opus solo per rileggere la pre-registrazione prima di congelarla, se disponibile). Sessione su
`alle235711/stochastic-manifold-engine` e `alle235711/quantdesk-data`, ramo nuovo `research/oddlot-confirm` da `main`
(o da `research/direction-next` se non ancora unito). Limite: circa 4 ore.

# Lotti dispari nelle offerte di riacquisto USA: conferma a colpo unico della forma filtrata (2023-01 → 2026-07)

## Obiettivo dell'utente (invariato)
+0,5 % al giorno netto su 1000 €, misurato in modo pessimistico, poi automatizzato. Questa conferma **non** può
raggiungerlo (≈ 3–4 occasioni l'anno, `DIRECTION_NEXT_2.md` §5.3): misura soltanto se la piccolezza protetta da una
regola dà un netto positivo eseguibile. "Non confermato" e "direzione chiusa" sono risultati validi.

## Leggi prima (fonti, non riassunti)
`docs/research/DIRECTION_NEXT_2.md` per intero; `backend/research/oddlot/` (`rules.py`, `terms.py`,
`edgar_events.py`, `prices.py`, `study.py`, `qo1b.py`); `docs/research/direction_next/sources/oddlot_sources.md`; il
registro `docs/research/direction_next/registry.jsonl` (verificalo: 13 righe); `CLAUDE.md`.

## Prima di qualunque prezzo (pre-registrazione, riga nuova di un registro nuovo `docs/research/oddlot_confirm/registry.jsonl`)
1. Pacchetto nuovo `backend/research/oddlot_confirm/` che **importa** `research.oddlot` senza modificarlo e aggiunge:
   - finestra di conferma: depositi SC TO-I iniziali dal 2023-01-01, con ogni data (emendamenti, pagamento, barre)
     **prima del 2026-08-01** (le offerte il cui esito o pagamento cade dopo sono escluse e contate);
   - **valuta**: esclusi gli emittenti il cui prezzo d'offerta non è in USD (cercare "Cdn$", "C$", "Canadian dollars"
     nel testo) e le offerte su borse non USA;
   - **frazionamenti e ticker**: esclusa ogni offerta con un frazionamento fra $D$ e oggi (invece di correggerlo) e
     ogni ticker la cui prima barra Yahoo (o del fornitore) è successiva al deposito SEC più vecchio della società;
   - prezzi: fornitore licenziato con i titoli ritirati se l'utente lo fornisce (chiave da variabile d'ambiente, mai
     in chiaro), altrimenti Yahoo come in QO1, dichiarando i termini d'uso; **una sola fonte** per tutta la misura.
2. Regola (identica a QO1b): acquisto al **massimo** della seduta $D=E_0-3$ sedute solo se alla chiusura di $D-1$ il
   netto al **minimo** dell'intervallo è positivo con i costi primari (10 USD + 0,20 %); incasso $T_{\rm pess}$ 3
   sedute dopo l'emendamento di completamento; se ritirata, il minimo della prima seduta dopo; esito ignoto escluso e
   contato.
3. Cancello (tutte): $n\ge15$ eventi con esito; media netta $>0$; limite inferiore unilaterale al 95 % $>0$ (bootstrap
   per mese); mediana $>0$; positiva senza l'evento migliore. Se $n<15$: "non determinabile (potenza)" ⇒ chiusa.
   Potenza da scrivere prima: con deviazione per evento ≈ 15–30 % e 15 eventi l'errore è ≈ 4–8 %: si rileva solo un
   effetto ≥ 7–13 % per evento.
4. Committa, spingi, scrivi la riga; **solo dopo** chiedi i prezzi.

## Vincoli
Nessun ordine, nessuna chiave in chiaro, nessun conto. Nessun dato dal 2026-08-01 (taglio nel ciclo di ogni parser,
test a riga sentinella, `HoldoutViolation` mai catturata). Non toccare `backend/agent/`, i pacchetti esistenti
(compreso `research/oddlot`), i protocolli congelati, `CLAUDE.md`. Dati nuovi solo in una cartella nuova di
`quantdesk-data` (niente prezzi Yahoo ridistribuiti). Un colpo solo.

## Consegna
`docs/research/ODDLOT_CONFIRM.md` (regola, eventi, esito con errore, aritmetica dell'obiettivo, accesso: le risposte
di Fineco/IBKR sulla ritenuta se l'utente le ha), codice, test, commit, push, PR in bozza; report breve in italiano.

---

## 10. Che cosa non è verificato

- **Accesso**: se Fineco accetta l'adesione a un'offerta USA; scadenze interne, costi e ritenuta di IBKR e Fineco
  (pagine IBKR in 403 dal sandbox); la prassi della ritenuta del 30 % sul lordo per i non residenti è citata da testi
  generici d'offerta, non da una fonte IRS primaria; il trattamento fiscale italiano dell'incasso.
- **Dati**: le barre Yahoo sono prezzi di scambio aggiustati per i frazionamenti (riportati alle unità nominali
  togliendo i frazionamenti noti fino al 2026-07-30; quelli successivi non sono noti per costruzione); 4 artefatti
  identificati a mano nei 12 eventi di QO1b, altri possibili negli 81 di QO1; il 26 % delle offerte idonee non ha un
  ticker oggi; i termini d'uso di Yahoo vietano l'accesso automatizzato senza permesso (VERIFICATO sulla parte letta):
  le risposte non sono ridistribuite in `quantdesk-data`.
- **Estrazione**: le espressioni regolari di `terms.py` sono state sviluppate sui testi del 2015 e non validate con
  un secondo lettore; prezzo finale delle aste olandesi non estratto (si usa il minimo dell'intervallo).
- **Procedura**: la riga 10 ha `git_dirty: true` (era modificato `.gitignore`, non il codice, i cui sha256 sono
  nella riga); il download di EDGAR è stato accelerato con uno script di riscaldamento della cache che chiama lo
  stesso codice pre-registrato (risultati scartati) prima del comando ufficiale `events`; i moduli congelati hanno
  avvisi di stile `flake8` (righe lunghe, due import inutilizzati) lasciati per non cambiare gli sha256.
- **Contatto involontario con dati recenti**: la prima sonda di raggiungibilità di Yahoo ha chiesto 5 giorni recenti
  di MSFT (novembre 2026) e li ha scaricati in `/dev/null` senza leggerli. Nessun altro dato dal 2026-08-01 è stato
  richiesto; le richieste dei frazionamenti terminano il 2026-07-30.
- **Le probabilità** del §7 e della scelta sono giudizi, non misure (quelle a priori sono registrate nella riga 10).

## Appendice — riprodurre

Dati: `quantdesk-data/oddlot_tender_v1/` (ramo `research/direction-next`): tabella degli eventi da EDGAR, MANIFEST
con sha256; i prezzi non sono inclusi (si richiedono di nuovo con gli URL di `prices.chart_url`). Da `backend/`
(dipendenze: `pip install httpx numpy pandas scipy pytest`):

```bash
python -m research.registry verify ../docs/research/direction_next/registry.jsonl
```

```bash
python -m pytest tests/test_oddlot.py -q
```

`python -m research.oddlot events --window discovery` ricostruisce la tabella da EDGAR; `qo1` e `qo1b run`
rifiutano una seconda esecuzione sullo stesso registro (per rifare i conti: copiare il registro fino alla riga 10 in
un file nuovo e puntare lì `REGISTRY`).
