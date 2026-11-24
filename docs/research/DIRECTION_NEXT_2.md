# Nuova direzione (seconda sessione "direction next"): la piccolezza protetta da una regola — offerte di riacquisto USA con priorità ai lotti dispari

Data: 2026-11-24. Ramo `research/direction-next` (ricreato da `main` @ `dc741e5`, dopo l'unione del lavoro della
prima sessione, `DIRECTION_NEXT.md`). Nessun ordine, nessuna chiave, nessun conto. Nessuna modifica a `CLAUDE.md`, a
`backend/agent/`, ai pacchetti esistenti o ai protocolli congelati.

*(Bozza: questa sezione è scritta e spinta prima di leggere qualunque prezzo. Il resto del documento segue le
verifiche.)*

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
