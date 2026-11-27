# Nuova direzione: incassare il funding all'istante di pagamento (perpetual, Hyperliquid) — scelta, verifiche, esito

> **Seguito (2026-11-24, seconda sessione con lo stesso compito):** `DIRECTION_NEXT_2.md` — lotti dispari nelle offerte di
> riacquisto USA (QO1 INDETERMINATE, QO1b NO_LEAD; obiettivo escluso dall'aritmetica della frequenza). Il registro
> `direction_next/registry.jsonl` prosegue con le righe 10–13.

Data: 2026-11-24. Ramo `research/direction-next` (da `main` @ `88685d0`) in `stochastic-manifold-engine` e in
`quantdesk-data`. Nessun ordine, nessuna chiave, nessun endpoint di conto; nessuna modifica a `CLAUDE.md`, a
`backend/agent/`, ai pacchetti esistenti o ai protocolli congelati. **Nessun dato datato dal 2026-08-01 è stato
richiesto o letto, in nessuna forma**: ogni richiesta finisce prima, ogni parser taglia nel proprio ciclo (test a riga
sentinella), `HoldoutViolation` non è mai catturata.

## La scelta, in dieci righe (scritta prima delle verifiche)

1. **Mercato e strumento**: perpetual cripto, sulla venue dell'utente che paga il funding a istanti discreti,
   Hyperliquid (ogni ora); la prova d'esistenza si fa sulla storia lunga e pubblica di Binance USDⓈ-M.
2. **Metodo**: tenere la posizione **solo pochi minuti a cavallo dell'istante di pagamento**, dal lato che riceve, e
   solo quando |funding| è estremo; misura a eventi pre-registrata, con scomposizione del prezzo prima, a cavallo e
   dopo l'istante, costi pessimistici e capacità dal volume.
3. **Perché questa**: è l'unico flusso di cassa meccanico, a orario noto, rimasto **non misurato** nel progetto. F1
   entrava *dopo* l'istante (`F1_FUNDING.md`: "liquidazione all'ingresso esclusa"); `DIRECTION_3.md` (riga K) l'aveva
   esclusa *come variante* di F1, senza misurarla.
4. **È la forma precisa dell'ipotesi dell'utente**: negli stati di funding estremo i libri sono sottili, la capacità
   per evento è di qualche migliaio di dollari, troppo poco per un professionista e giusta per 1000 €.
5. Non è (sulla carta) una gara di velocità: l'istante è noto in anticipo e il pagamento arriva comunque.
6. Dati pubblici e gratuiti; tre verifiche in una sessione; eseguibile su Hyperliquid senza commissioni minime per
   ordine (taker 0,045 %, ordine minimo 10 USD, VERIFICATI).
7. La teoria fa una previsione netta (limite di Kalay sullo stacco del dividendo, §2.3): se ci sono arbitraggisti
   marginali, il prezzo sconta il pagamento all'istante e non resta nulla; la misura può dirlo in poche ore.
8. Le altre candidate (carry del termine d'interesse, mercati HIP-3, mappa delle liquidazioni, scommesse ADM,
   situazioni speciali italiane, opzioni via IBKR) sono escluse dall'aritmetica, dall'accesso o dal perimetro (§2.2).
9. Cancello della direzione fissato prima (riga 1 del registro): QN1 su Binance deve passare e QN2 su Hyperliquid
   avere stima puntuale positiva; altrimenti la direzione è chiusa alla verifica rapida.
10. Probabilità a priori (giudizio mio, **non registrato prima dei dati**: quindi da leggere con sospetto): superare
    una conferma ≈ 0,08–0,10; arrivare a +0,5 % al giorno ≈ 0,5–1 %.

## 0. Esito in breve

| Voce | Esito |
|---|---|
| Direzione scelta | cattura del funding all'istante di pagamento (perpetual; venue Hyperliquid; esistenza su Binance) |
| QN1 — Binance 2020–2024, barre orarie, $\lvert f\rvert\ge0{,}25\,\%$ (6459 eventi, 1079 giorni) | **PASS** secondo la regola: netto $+0{,}30\,\%$ per evento, IC 90 % $[+0{,}28;+0{,}34]$. **Artefatto di risoluzione**, mostrato da QN1b |
| QN1b — stessi eventi, barre da 1 minuto, prezzi peggiori del minuto (1500 eventi) | **NEGATIVE**: lordo $-0{,}69\,\%$ $[-0{,}75;-0{,}62]$, netto $-0{,}79\,\%$; anche chiusura su chiusura $-0{,}17\,\%$ $[-0{,}24;-0{,}10]$ |
| Dove va il prezzo | entro **il primo minuto** dopo l'istante il prezzo si muove contro chi riceve di $-0{,}70\,\%$, più del funding incassato ($0{,}53\,\%$): $\lambda_{1\,\min}\approx1{,}3$. Il limite di Kalay è rispettato; resta solo una gara di secondi |
| QN4 — deriva **prima** dell'istante con selettore causale (dichiarata post hoc; 1500 eventi) | **NEGATIVE**: netto $-0{,}54\,\%$ $[-0{,}85;-0{,}28]$; chiusura su chiusura $+0{,}07\,\%$ $[-0{,}23;+0{,}32]$. Il $+0{,}71\,\%$ visto in QN1 era futuro contenuto nel funding realizzato |
| QN2 — Hyperliquid 2026-04-29 → 06-14 (parte A), barre orarie, $\lvert f_h\rvert\ge0{,}10\,\%$/ora (300 eventi, 35 giorni) | **INDETERMINATE**: netto $+0{,}13\,\%$ $[-0{,}09;+0{,}35]$; senza i 5 giorni migliori il lordo scende a $+0{,}03\,\%$ (sotto il costo di $0{,}15\,\%$). Stessa risoluzione che su Binance ha mentito |
| QN3 — aritmetica di capacità su Hyperliquid | l'obiettivo **non è escluso dall'aritmetica**: 5,6 ore al giorno con almeno un evento, capacità mediana 2,7 mila USD (5 % del volume orario), leva massima 3 sulle monete coinvolte: a una cattura netta *vera* di $0{,}05\,\%$ per evento sarebbero $\approx0{,}58\,\%$/giorno. Il termine che decide è solo $\lambda$ a pochi secondi |
| **Verdetto** (riga 9 del registro) | **direzione chiusa alla verifica rapida** (QN1b NEGATIVE; l'interpretazione era fissata nella riga 3 prima dei dati). La parte B di Hyperliquid (2026-06-15 → 07-31) resta sigillata e non letta |
| Ipotesi dell'utente (piccolezza) | seconda smentita misurata: negli stati a capacità minuscola il pagamento è scontato in meno di un minuto da partecipanti veloci. La piccolezza senza una barriera che escluda gli altri piccoli non dà rendita (Prop. A, §2.1) |
| Probabilità dopo le verifiche | superare una conferma su Binance: $<1\,\%$ (misurata negativa al minuto). Sulla sola porta rimasta (Hyperliquid ai secondi, in avanti): superare il test $\approx3\,\%$, arrivare a +0,5 % al giorno $\approx0{,}5\,\%$ (§6) |
| Passo successivo | nessuna conferma da eseguire. Se l'utente vuole chiudere anche l'ultima porta sulla sua venue: un registratore pubblico di Hyperliquid attorno all'ora, in avanti, 8 settimane, protocollo congelato prima (Sonnet per il codice, Opus per la lettura unica; prompt nel §9). Altrimenti, per l'evidenza accumulata, fermarsi finché non cambia una risorsa (§8) |

## 1. Che cosa il progetto ha misurato e chiuso, e perché (dalle fonti)

Letti per intero o nelle sezioni d'esito e di piano: `DIRECTION.md`, `DIRECTION_2.md`, `DIRECTION_3.md`,
`DISCOVERY_FRONTIER.md` (qui "DF"), `CEILING_THEORY.md` ("CT"), `ADVANTAGES.md`, `PREMIA_X2.md`, `EXPLORE_X2.md`,
`SCENARIOS_INFORMATION.md`, `SCENARIOS_PROBABILITY.md`; `docs/crypto/THINBOOK.md`, `FORCED_FLOW.md`,
`ANNOUNCEMENTS.md`; dai rami non uniti `research/index-close` (`INDEX_CLOSE.md`), `research/fda-calendar`
(`FDA_CALENDAR.md`) e `research/delist-short` (`docs/crypto/DELIST_SHORT.md`). La cartella `docs/research/lean/` non
esiste: il lavoro in Lean sta in `research/lean/Ceiling/` (descritto in `CEILING_THEORY.md` e `DISCOVERY_FRONTIER.md`).

| Direzione | Esito | Perché, in una riga | Fonte |
|---|---|---|---|
| Modelli del progetto (SDE, Fokker–Planck, HJB, TDA, olomorfi) | rumore in undici backtest | — | riportato in `SCENARIOS_PROBABILITY.md` §1 |
| F1, funding estremo come portafoglio (Binance) | chiusa | il carry è prezzato: pendenza ≈ −1 fra funding e prezzo delle 24 h **dopo l'istante**; tetto del libro 0,14 %/giorno a costo zero | `DIRECTION.md` §2.3 |
| Libri sottili di Kraken, quotazione passiva coperta | chiusa a G3 | il funding vale la selezione avversa; il netto viene da stati degeneri non eseguibili | `THINBOOK.md` |
| Crolli da liquidazione (A′) | non confermata (C1 −0,04 %) | cella trovata dopo aver guardato, non replicata | `FORCED_FLOW.md` |
| Annunci di quotazione (reazione in secondi) | C1 passa ai prezzi Binance; non eseguibile dall'utente | serve un canale ≤ 3 s e una venue con la moneta: copertura ≈ 0,1 | `ANNOUNCEMENTS.md` |
| Ritiri dal listino, corto | C-DL passa su Binance; G-DL1 fallisce su Kraken | le monete vendibili allo scoperto dall'utente non scendono | `DELIST_SHORT.md` |
| Corto sulle nuove quotazioni (libro giornaliero) | E1 fallisce ($t=0{,}33$) | premio per un rischio di coda raggruppato | `EXPLORE_X2.md` |
| Premi noti (trend, carry, future) | ×2 l'anno non raggiungibile | lo Sharpe netto accessibile è 0,3–1,0; il carry coperto ha Sharpe ≈ 5 ma non si leva | `PREMIA_X2.md` |
| Velocità, costo, informazione | non costruibili | sotto libero accesso guadagna solo chi batte il concorrente marginale (Prop. 1) | `ADVANTAGES.md` |
| Perpetual su azioni ed ETF, libro trasversale orario, lanci di perpetual (KQ1–KQ7) | sette nulli | scarti sotto i costi, previsioni senza distorsione, Sharpe 1,6 solo a costo zero | `DIRECTION_3.md` §2 |
| Ultima mezz'ora dell'indice (S3) | G0 fallito, C1 non eseguita | l'effetto c'è (+1,7 pb lordi al giorno) ma il giro costa 3,8–6,7 pb | `INDEX_CLOSE.md` |
| Calendario FDA (D) | D0 fallito | richiamo 0,655 contro 0,70; i ritirati non hanno prezzi gratuiti | `FDA_CALENDAR.md` |

Tre lezioni ricorrenti, usate come criteri: **(a)** un reddito che chiunque può incassare è il prezzo di un costo o di
un rischio (ADVANTAGES Prop. 1); **(b)** le celle isolate dopo aver guardato, con il totale in pochi giorni, non si
confermano (FORCED_FLOW, ANNOUNCEMENTS); **(c)** per un conto piccolo mordono i costi per ordine, la leva consentita e
la venue, non il tetto informativo (`SCENARIOS_PROBABILITY.md` §2.2, `INDEX_CLOSE.md` §0).

**L'aritmetica dell'obiettivo (dalle fonti, DERIVATO FORMALMENTE).** $+0{,}5\,\%$ al giorno composto è
$g^\dagger=\ln1{,}005=0{,}00499$ nat al giorno. A leva di Kelly serve uno Sharpe giornaliero del flusso attivo
$\ge\sqrt{2g^\dagger}=0{,}0999$, cioè $1{,}59$ annuo su 252 sedute o $1{,}91$ su 365 giorni (le cripto non chiudono).
Il budget di 20 €/mese costa $0{,}066\,\%$ del capitale al giorno (Prop. 5 di ADVANTAGES): speso tutto, l'asticella
diventa $\ln1{,}00566$. Su Hyperliquid la leva vale fino a 40–50× sulle monete grandi e solo 3× sulle piccole dove il
funding è estremo (`universe.json` di `direction_next_hl_v1`): contano lo Sharpe per evento, la frequenza e la
profondità.

## 2. Le candidate e la scelta

### 2.1 L'ipotesi dell'utente, resa precisa

L'ipotesi ("le direzioni chiuse stavano dove competono professionisti; un conto piccolo potrebbe avere un vantaggio
dove i professionisti non vanno") è un'affermazione sull'equilibrio d'entrata. La scrivo come l'identità di
`ADVANTAGES.md` (Prop. 1), aggiungendo un costo fisso per partecipante.

**Proposizione A (rendita della piccolezza; DIMOSTRATO, statica comparata elementare).** Una classe di opportunità
produce un monte $\Pi$ (€/giorno, già netto dei costi variabili del partecipante marginale), che si divide in parti
uguali fra gli $n$ che entrano. I potenziali partecipanti hanno costi fissi $0\le B_{(1)}\le B_{(2)}\le\dots$
(infrastruttura, attenzione, rischio d'impresa). In equilibrio entra $n^*=\max\{n:\Pi/n\ge B_{(n)}\}$, e la rendita
del partecipante $j\le n^*$ è $\Pi/n^*-B_{(j)}$. Allora:
(i) se esistono infiniti potenziali entranti con $B=0$ (hobbisti con un bot e tempo non contato), $n^*=\infty$ e la
rendita di ciascuno è $0$ per ogni $\Pi$ finito;
(ii) la piccolezza di $\Pi$ esclude chi ha $B_{(j)}>\Pi$ (i professionisti), ma la rendita dell'utente resta positiva
solo se gli entranti con costo fisso non superiore al suo sono in numero finito, cioè se c'è una **barriera** che gli
altri piccoli non passano.
*Dim.* $\Pi/n$ decresce in $n$ e $B_{(n)}$ cresce, quindi l'insieme $\{n:\Pi/n\ge B_{(n)}\}$ è un segmento iniziale,
finito se e solo se i $B$ piccoli sono in numero finito (se infiniti $B_{(n)}=0$ hanno $\Pi/n\ge0$ per ogni $n$). $\square$

Lettura: la piccolezza è **necessaria ma non sufficiente**. Il progetto l'aveva già misurata dove la sola piccolezza
faceva da barriera: sui libri sottili di Kraken i market maker piccoli c'erano, e il funding valeva esattamente la
selezione avversa (`THINBOOK.md` §5.4, `ADVANTAGES.md` §7.2). Per darle una seconda possibilità serviva un mercato con,
oltre alla capacità minuscola, un secondo ingrediente che tenesse fuori gli altri piccoli: una regola poco capita, un
rischio che i bot evitano, una conoscenza. È il criterio con cui ho scelto.

*Digressione: dove l'ipotesi ha sostegno empirico.* Nelle scommesse sportive gli scommettitori professionisti vivono
su mercati piccoli (campionati minori) e, sugli exchange, nelle liquidità segmentate per legge (in Italia la
liquidità degli exchange autorizzati ADM è separata da quella internazionale). Lì la barriera è proprio la
segmentazione, che esclude i grandi sindacati. È fuori perimetro (non è un mercato finanziario, non ha un
buy-and-hold di riferimento, lo storico `.it` non è pubblico; `DIRECTION_2.md` riga P l'aveva già escluso), ma è il
caso che rende plausibile la Prop. A (ii): la piccolezza paga dove una regola esterna, non il mercato, tiene fuori gli
altri.

### 2.2 Candidate considerate

| # | Candidata | Piccolezza + barriera? | Esito | Motivo |
|---|---|---|---|---|
| **A** | **Cattura del funding all'istante di pagamento** | capacità per evento di qualche migliaio di USD; barriera supposta: regola dell'istante, rischio di tenere una moneta in *squeeze*, convinzione diffusa che "il funding è prezzato" | **scelta**; chiusa da QN1b | §3 |
| B | Carry del termine d'interesse (Hyperliquid e Binance aggiungono $0{,}01\,\%$ ogni 8 h a carico dei lunghi anche a premio nullo; su Kraken il tasso è il premio medio diviso 8, senza termine d'interesse, misurato in `DIRECTION.md` §4.1) con leva sulle due gambe | no: è il commercio di base di Ethena, miliardi di dollari | esclusa dall'aritmetica | $\approx0{,}03\,\%$/giorno per unità di nozionale coperto; con la gamba lunga a 2:1 (rischio ESMA) $\le0{,}06\,\%$/giorno sul capitale, con 10:1 su entrambe le gambe $\le0{,}15\,\%$, e le gambe si liquidano separatamente |
| C | Mercati HIP-3 di Hyperliquid in *growth mode* (taker $0{,}0045$–$0{,}009\,\%$, VERIFICATO in `sources/venues_funding.md`): strategie che rendono solo a costo quasi zero | in parte (mercati nuovi, tetti all'open interest) | esclusa dall'aritmetica | anche a costo zero lo Sharpe 1,6 di KQ5 è sotto l'1,91 che $+0{,}5\,\%$ chiede su 365 giorni; storia solo dal 2025-10 |
| D | Mappa delle liquidazioni di Hyperliquid (tutte le posizioni sono pubbliche) | no: la guardano tutti | esclusa | la storia delle posizioni sta solo nell'archivio S3 *requester pays* (credenziali AWS, VERIFICATO); è la forma "prevista" di A′, chiusa a C1 |
| E | Exchange di scommesse autorizzati ADM | **sì** | fuori perimetro | §2.1, digressione |
| F | Situazioni speciali italiane (recesso al prezzo di legge, OPA su Euronext Growth Milan, diritti d'opzione) | **sì** (capacità di qualche migliaio di euro, documenti in italiano) | esclusa dall'aritmetica | orizzonte di settimane o mesi: a leva $\le2$ servono $15$–$45\,\%$ netti per evento (`SCENARIOS_PROBABILITY.md` §2.2); Fineco senza API |
| G | Azioni e opzioni via IBKR (S8 EV, S4 con il gap) | no | rinviata | IBKR oggi non utilizzabile (vincolo dell'utente); S8 richiede un pannello d'opzioni a pagamento |

### 2.3 Il meccanismo e che cosa prevede la teoria

Un perpetual paga il funding a istanti discreti $T$. Binance paga solo a chi ha la posizione aperta all'istante, con
una tolleranza fino a 15 s (VERIFICATO). Hyperliquid paga ogni ora $1/8$ del tasso a 8 ore, con tetto $0{,}5\,\%$
l'ora e una componente d'interesse di $0{,}00125\,\%$ l'ora (VERIFICATO; che paghi solo chi è aperto all'istante la
documentazione non lo scrive, NON VERIFICATO; gli orari dei pagamenti cadono 2–45 ms dopo l'ora). Chi riceve
($\sigma=-\operatorname{sign}f$, lungo se $f<0$), entra in $t_0<T$ ed esce in $t_1>T$ incassa
$$R=\lvert f\rvert+\sigma\Big[\underbrace{\ln\tfrac{P_{T^-}}{P_{t_0}}}_{\text{prima}}+\underbrace{\ln\tfrac{P_{T^+}}{P_{T^-}}}_{\text{all'istante}}+\underbrace{\ln\tfrac{P_{t_1}}{P_{T^+}}}_{\text{dopo}}\Big]-c .$$

**L'analogia esatta è lo stacco del dividendo.** Con un arbitraggista senza attriti il prezzo scende all'istante di
esattamente $\lvert f\rvert$, come un'azione che va ex-dividendo. Con un arbitraggista marginale che paga $c_M$ per
giro, l'argomento di Kalay (1982, *J. Finance* 37, "The ex-dividend day behavior of stock prices: a re-examination of
the clientele effect"; citato a memoria, NON VERIFICATO in questa sessione) dice che la frazione scontata
$\lambda=-E[\sigma\,\Delta\ln P]/\lvert f\rvert$ sta in $[1-c_M/\lvert f\rvert,\;1+c_M/\lvert f\rvert]$: fuori, comprare
prima e vendere dopo (o il contrario) è un guadagno senza rischio di prezzo. Per $\lvert f\rvert=0{,}5\,\%$ e
$c_M=0{,}05\,\%$ si ha $\lambda\ge0{,}9$. (Elton e Gruber, 1970, misurarono sulle azioni USA un calo pari a circa il
78 % del dividendo e lo lessero come effetto delle imposte; Kalay mostrò che lo scarto stava dentro i costi degli
arbitraggisti. Entrambi citati a memoria.) Rispetto al dividendo il funding ha due differenze: è noto solo poco prima
(si fissa sulla media del premio dell'intervallo) e cambia segno da un intervallo all'altro; negli stati estremi però
è persistente (QN1: il selettore causale tiene due terzi della cattura apparente).

**Previsione falsificabile, scritta prima di QN1b:** se gli arbitraggisti marginali ci sono, $\lambda\approx1$ nella
finestra in cui un ordine dell'utente può uscire; resta una rendita solo se la profondità degli stati estremi è così
piccola da tenerli fuori (Prop. A con $\Pi$ piccolo) **e** gli altri piccoli non ci sono.

## 3. Le verifiche, nell'ordine in cui sono state registrate

Registro `docs/research/direction_next/registry.jsonl` (formato `research/registry.py`, catena di hash intatta, 9
righe; da `backend/`: `python -m research.registry verify ../docs/research/direction_next/registry.jsonl`). Ogni
pre-registrazione è stata committata e spinta **prima** di leggere i dati su cui decide.

| Riga | Passo | Commit di riferimento | Che cosa |
|---|---|---|---|
| 1 | pre-registrazione QN1–QN3 | codice `9a96d1d`, riga spinta in `a1764a8` | regole in `backend/research/direction_next/rules.py` (sha256 nella riga), codice di misura `exfunding.py`, `hl_data.py`, CLI |
| 2 | QN1 | eseguita su `a1764a8` | `results/q1.json` |
| 3 | pre-registrazione QN1b | codice `6e7ae1b`, riga spinta in `6fb6aff` | `q1b.py` (sha256 nella riga): diagnostica più severa, **aggiunta dopo aver visto QN1**; interpretazione fissata: NEGATIVE ⇒ direzione chiusa |
| 4 | QN1b | eseguita su `6fb6aff` | `results/q1b.json` |
| 5 | pre-registrazione QN4 | codice `101cd2f`, riga spinta in `0ae70b9` | `q4.py`: deriva prima dell'istante, **origine post hoc dichiarata** |
| 6 | QN4 | eseguita su `0ae70b9` | `results/q4.json` |
| 7 | scarico Hyperliquid | avviato dopo la riga 1 | 235 perpetual, 0 errori, 0 righe tagliate; parte B scritta sigillata |
| 8 | QN2 + QN3 | — | `results/q2.json` |
| 9 | verdetto | scritto con una chiamata diretta a `research.registry.append_trial` (`git_dirty` vero: i risultati di QN2 non erano ancora committati) | il comando `verdict` della CLI conosce solo il cancello di `rules.py`, non l'interpretazione di QN1b registrata dopo; dichiarato nella nota della riga |

### 3.1 QN1 — Binance, barre orarie (esplorativa, pre-registrata)

**Regola** (`rules.Q1`). `explore_v1`, solo periodo *discovery*, letto tramite `research.datakit.loader`
(2020-01-01 01:00 ≤ $T$ ≤ 2024-12-31 23:00); tutti i 651 simboli, delistati compresi (391 con dati nel periodo).
Istanti di regolamento normalizzati all'ora entro 60 s. $B^-=[T-1\,\mathrm h,T)$, $B^+=[T,T+1\,\mathrm h)$, entrambe
con almeno uno scambio. $k=\lvert f\rvert$, $x=-s\ln(O(B^+)/C(B^-))$, $G=k+x$, $a$ e $b$ le derive dell'ora prima e
dell'ora dopo nel segno di chi riceve, $\lambda=-\bar x/\bar k$. Cella primaria: $\lvert f\rvert\ge0{,}25\,\%$, i due
lati insieme, costo $0{,}20\,\%$ per giro (due taker $0{,}05\,\%$ e due mezze forchette $0{,}05\,\%$), bootstrap a
grappoli per giorno UTC (2000 estrazioni, seme 20261124), IC al 90 %.

**Esito (MISURATO, `results/q1.json`).** 990 080 regolamenti, 946 624 utilizzabili (35 538 con una barra senza
scambi, 4776 con una barra mancante, 3139 con $f$ nullo, tutti contati).

| $\lvert f\rvert\ge$ | eventi | giorni | $\bar k$ | $\bar x$ (all'istante) | $\bar G$ [IC 90 %] | $\bar a$ (ora prima) | $\bar b$ (ora dopo) | $\lambda$ |
|---|---|---|---|---|---|---|---|---|
| 0,10 % | 27 058 | 1686 | 0,240 % | −0,016 % | 0,224 % [0,215; 0,234] | +0,244 % | −0,247 % | 0,07 |
| **0,25 %** | **6459** | **1079** | **0,525 %** | **−0,021 %** | **0,504 % [0,475; 0,536]** | **+0,712 %** | **−0,553 %** | **0,04** |
| 0,50 % | 1952 | 641 | 0,971 % | −0,012 % | 0,959 % [0,915; 1,006] | +1,316 % | −1,007 % | 0,01 |
| 1,00 % | 547 | 235 | 1,682 % | +0,002 % | 1,684 % [1,634; 1,732] | +1,477 % | −1,894 % | 0,00 |

Primaria: netto $+0{,}30\,\%$ per evento, IC 90 % $[+0{,}28;+0{,}34]$, cioè **PASS** secondo la regola. Selettore
causale ($f$ del regolamento precedente): $+0{,}36\,\%$ lordo; positivo in ogni anno; il 99–100 % degli eventi ha
$G>0$.

**Lettura, scritta prima di QN1b.** Troppo bello: un 100 % di eventi positivi e $\lambda\approx0$ violano di un ordine
di grandezza il limite di Kalay. La scomposizione mostra dove sta il problema. Il prezzo va **a favore** di chi
riceve nell'ora prima ($a=+0{,}71\,\%$: chi paga chiude prima dell'istante) e **contro** nell'ora dopo
($b=-0{,}55\,\%$: chi pagava riapre), mentre fra l'ultimo scambio prima e il primo dopo l'istante non succede quasi
nulla. Una barra oraria non distingue "nel primo secondo" da "nella prima ora". Inoltre Binance regola con una
tolleranza fino a 15 s: un giro reale deve entrare prima di $T-15$ s e uscire dopo $T+15$ s. Da qui QN1b.

### 3.2 QN1b — Binance, barre da 1 minuto, prezzi peggiori (diagnostica pre-registrata dopo QN1)

**Regola** (`q1b.RULES_Q1B`). Gli eventi della cella primaria di QN1, campione di 1500 estratto con seme fisso. Barre
da 1 minuto dai file giornalieri di data.binance.vision (.CHECKSUM verificato; 1610 file, nessuno mancante). Entrata
al **massimo** (se si compra) o al **minimo** (se si vende) del minuto $[T-2,T-1)$; uscita al **minimo**/**massimo**
del minuto $[T+j,T+j+1)$, con $j=1$ primario. Costo: due taker, $0{,}10\,\%$ (il peggiore scambio del minuto contiene
già la forchetta). Interpretazione fissata prima: NEGATIVE ⇒ direzione chiusa, qualunque cosa dicano QN1 e QN2.

**Esito (MISURATO, `results/q1b.json`).**

| uscita nel minuto | prezzi peggiori: $\bar G_b$ [IC 90 %] | quota > 0 | chiusura su chiusura: $\bar G$ [IC 90 %] |
|---|---|---|---|
| $[T, T+1)$ | −0,736 % [−0,788; −0,683] | 0,11 | −0,171 % [−0,216; −0,116] |
| **$[T+1, T+2)$ (primaria)** | **−0,686 % [−0,754; −0,619]** | **0,19** | −0,169 % [−0,235; −0,099] |
| $[T+2, T+3)$ | −0,675 % | 0,22 | −0,211 % |
| $[T+5, T+6)$ | −0,686 % | 0,28 | −0,226 % |
| $[T+10, T+11)$ | −0,665 % | 0,33 | −0,234 % |

Primaria netta **−0,79 %** per evento: **NEGATIVE**. Negativa in ogni anno (2020 −0,48 %, 2021 −0,86 %, 2022
−0,63 %, 2023 −0,51 %, 2024 −0,54 %), e peggiore dove il funding è più alto ($\lvert f\rvert\ge1\,\%$: −1,00 %).

**Dove va il prezzo** (diagnostica post hoc, dichiarata; chiusure dei minuti, segno di chi riceve, riferimento la
chiusura di $[T-1,T)$). Media sui 1500 eventi: nell'ultimo minuto prima dell'istante $+0{,}08\,\%$; alla chiusura
del minuto $[T,T+1)$ **−0,70 %**, poi −0,70, −0,74, −0,76, −0,77 % a 1, 2, 5, 10 minuti; funding medio incassato
$0{,}53\,\%$. **Entro il primo minuto il prezzo sconta più del funding** ($\lambda_{1\,\min}\approx1{,}3$): il limite
di Kalay è rispettato, con un eccesso che è la pressione di chi riapre la posizione appena regolato il pagamento. Il
$+0{,}30\,\%$ di QN1 era un artefatto della definizione: il "primo scambio dopo l'istante" è una stampa al prezzo
vecchio, seguita in pochi secondi dalla discesa. L'escursione media (massimo/minimo) del minuto d'uscita è
$0{,}78\,\%$, più del funding: anche questo dice dove sta l'azione.

**Conseguenza.** Ciò che resta è una gara di secondi subito dopo l'istante, con una tolleranza di regolamento di 15 s
che rende incerto perfino se il pagamento arriva. È la categoria "velocità" che `ADVANTAGES.md` §4 dichiara non
costruibile per questo utente. **La direzione A è chiusa alla verifica rapida**, come stabilito prima di leggere
QN1b.

### 3.3 QN4 — la deriva prima dell'istante, con un selettore causale (esplorativa, origine post hoc)

**Perché** (dichiarato nella riga 5). Il $+0{,}71\,\%$ dell'ora prima ($a$, QN1) è un movimento che non richiede di
attraversare l'istante: si entra un'ora prima dal lato che riceverebbe e si esce prima dell'istante, senza incassare
né pagare il funding. Ma in QN1 era stato selezionato con il funding **realizzato**, che per un'entrata un'ora prima
contiene il futuro: il tasso di Binance è una media del premio dell'intervallo pesata linearmente verso la fine
(documentazione di Binance, NON VERIFICATA in questa sessione), e con questi pesi l'ultima ora di un intervallo di
8 ore ne vale $1-(7/8)^2\approx23\,\%$.

**Regola** (`q4.RULES_Q4`). Eventi con $\lvert f_{\rm prev}\rvert\ge0{,}25\,\%$ (regolamento precedente dello stesso
simbolo, noto prima di $T-1$ h) e intervallo di funding a $T$ di almeno 4 h, così che l'ora prima non sia l'ora dopo
l'istante precedente; lato da $\operatorname{sign}f_{\rm prev}$; campione di 1500 su 6353. Entrata al peggiore prezzo
del minuto $[T-60,T-59)$, uscita al peggiore del minuto $[T-3,T-2)$; costo $0{,}10\,\%$.

**Esito (MISURATO, `results/q4.json`).**

| Misura | Media [IC 90 %] | Nota |
|---|---|---|
| **primaria, prezzi peggiori, 1 minuto** | **−0,437 % [−0,749; −0,183]**, netto −0,537 % | **NEGATIVE**; negativa in 4 anni su 5 |
| chiusura su chiusura, 1 minuto | +0,073 % [−0,227; +0,323] | indistinguibile da zero |
| barre orarie, tutti i 6353 eventi causali | +0,084 % [−0,253; +0,350] | netto a 0,20 %: negativo |
| barre orarie, selettore **realizzato** (contrasto) | +0,714 % [+0,508; +0,964] | la differenza è il futuro contenuto nel selettore |

**Chiusa.** È un caso da manuale della lezione (b): una deriva vista con un selettore che contiene il futuro sparisce
quando il selettore è causale.

### 3.4 QN2 e QN3 — Hyperliquid, parte A, barre orarie (pre-registrate)

**Dati** (`quantdesk-data/direction_next_hl_v1/`, MANIFEST con sha256). Candele a 1 ora e funding orario di tutti i
235 perpetual elencati da `meta` (56 segnati come delistati), dal 2026-04-29 15:00 (la prima candela oraria ancora
servita: l'endpoint dà solo le ultime 5000) al 2026-07-31 23:00. Parte A, letta: istanti fino al 2026-06-14 23:00.
**Parte B, dal 2026-06-15: scritta sigillata, mai letta** (`hl_data.load_part("B")` la rifiuta senza una riga
confermativa congelata; test `test_part_b_is_sealed`).

**Regola** (`rules.Q2`). Come QN1, con il funding orario; cella primaria $\lvert f_h\rvert\ge0{,}10\,\%$/ora, costo
$0{,}15\,\%$ (due taker $0{,}045\,\%$ e due mezze forchette $0{,}03\,\%$).

**Esito (MISURATO, `results/q2.json`).** 191 monete con candele nella parte A, 201 331 istanti utilizzabili.

| $\lvert f_h\rvert\ge$ | lato | eventi | giorni | $\bar k$ | $\bar x$ | $\bar G$ [IC 90 %] | senza i 5 giorni migliori |
|---|---|---|---|---|---|---|---|
| 0,05 %/h | entrambi | 780 | 44 | 0,117 % | +0,137 % | 0,254 % [0,132; 0,383] | 0,105 % |
| **0,10 %/h** | **entrambi** | **300** | **35** | **0,189 %** | **+0,088 %** | **0,277 % [0,064; 0,498]** | **0,032 %** |
| 0,10 %/h | lungo ($f<0$) | 177 | 35 | 0,240 % | −0,116 % | 0,124 % [0,062; 0,180] | 0,059 % |
| 0,10 %/h | corto ($f>0$) | 123 | 7 | 0,116 % | +0,381 % | 0,497 % [−0,037; 0,987] | −1,129 % |

Primaria netta $+0{,}13\,\%$ $[-0{,}09;+0{,}35]$: **INDETERMINATE**. Tre motivi per non darle peso: (1) è la stessa
risoluzione oraria che su Binance ha prodotto un PASS falso; (2) il lato corto, che fa quasi tutto, vive in 7 giorni,
e senza i 5 migliori la cella intera vale $+0{,}03\,\%$ lordo, sotto il costo; (3) sul lato lungo una parte del
funding è già scontata al primo scambio dopo l'istante ($\lambda\approx0{,}5$), cioè la discesa comincia prima che la
barra oraria possa vederla. Il 16 % degli eventi viene da una sola moneta (ZEREBRO); 33 monete in tutto, con leva
massima 3.

**QN3 — aritmetica di capacità (solo un limite).** Gli eventi della cella primaria cadono in 261 ore distinte su
46,3 giorni (5,6 ore al giorno). La capacità per evento, al 5 % del volume nozionale dell'ora successiva, ha mediana
2,7 mila USD. Con il capitale condiviso fra gli eventi della stessa ora e la leva limitata a 3, una cattura netta
*vera* $m$ per evento darebbe:

| $m$ netto per evento | 0,05 % | 0,10 % | 0,20 % |
|---|---|---|---|
| crescita al giorno a leva 3 (prima dei 0,066 %/giorno del budget) | 0,58 % | 1,17 % | 2,33 % |

(Calcolo post hoc sugli stessi eventi, con la concorrenza nella stessa ora; la versione pre-registrata senza
concorrenza, a $m$ misurato, dà 0,90 %/giorno a leva 3.) **Su Hyperliquid l'obiettivo non è escluso dall'aritmetica.**
Serve una cattura netta di circa 5 punti base per evento, cioè una cattura lorda di circa 14 pb contro un funding
medio di 19 pb. Equivale a $\lambda\le0{,}25$ nei secondi in cui l'utente può uscire. Su Binance, a un minuto,
$\lambda\approx1{,}3$.

## 4. Che cosa è misurato e che cosa no

**Misurato (con errore, sui dati e alle risoluzioni dichiarate):**
- su Binance 2020–2024, a cavallo dell'istante: il prezzo sconta il funding entro il primo minuto, e più del funding
  ($\lambda_{1\,\min}\approx1{,}3$); la cattura netta con i prezzi peggiori del minuto è $-0{,}79\,\%$
  $[-0{,}85;-0{,}72]$ per evento;
- su Binance 2020–2024, prima dell'istante: con un selettore causale non c'è deriva sfruttabile ($+0{,}07\,\%$
  $[-0{,}23;+0{,}32]$ chiusura su chiusura, negativa con i prezzi peggiori);
- su Hyperliquid (2026-04-29 → 06-14), alla sola risoluzione oraria: frequenza (6,5 eventi al giorno con
  $\lvert f_h\rvert\ge0{,}10\,\%$, in 5,6 ore distinte), capacità al 5 % del volume (mediana 2,7 mila USD), leva
  massima 3; cattura oraria indeterminata e concentrata.

**Non misurato:**
- **Hyperliquid ai secondi**: la discesa dopo l'istante è veloce quanto su Binance? È l'unica domanda che potrebbe
  ancora cambiare il verdetto sulla venue dell'utente, e la storia gratuita non la contiene (candele a 1 minuto solo
  per gli ultimi 5000 minuti, tutti nel periodo riservato; archivio S3 a pagamento del richiedente);
- la regola esatta di Hyperliquid su chi riceve il funding (aperto all'istante? NON VERIFICATO nella documentazione);
- la profondità reale dei libri negli stati estremi (il 5 % del volume è un'ipotesi);
- uscite più rapide di un minuto su Binance (che però sarebbero la gara di velocità esclusa);
- la parte B di Hyperliquid e la finestra di validazione di Binance (2025-01 → 2026-07), intatte.

## 5. Difetti di misura e correzione per tutte le prove del progetto

**Che cosa ha gonfiato QN1** (tutti identificati prima o con QN1b):
1. *Risoluzione*: il "primo scambio dopo l'istante" è una stampa al prezzo vecchio; la discesa avviene nei secondi
   successivi. È il difetto decisivo.
2. *Selettore realizzato*: per entrate prima dell'istante il funding realizzato contiene il futuro (decisivo per $a$,
   QN4).
3. *Forchetta*: nessuna misura della forchetta negli stati estremi; il costo fisso di 0,20 % era un'ipotesi.
4. *Tolleranza di regolamento* di 15 s su Binance, ignorata dalle barre orarie.
5. *Sopravvivenza*: `explore_v1` scarta i perpetual vissuti meno di sei mesi; effetto secondario qui.

**Che cosa potrebbe aver sgonfiato QN1b**: i prezzi peggiori del minuto sono molto pessimistici (escursione media
0,78 %). La conclusione però non dipende da questo: chiusura su chiusura, senza alcun pessimismo, la cattura è
negativa ($-0{,}17\,\%$), e il prezzo a un minuto è già sotto di più del funding.

**Correzione per le prove del progetto.** I registri del progetto contano 164 righe (15 confermative) prima di questa
sessione, e qualche migliaio di celle; questa ne aggiunge 9 (QN1: 36 celle, QN2: 45, QN1b: 10, QN4: 4). Con
Bonferroni su $K\approx1000$ celle la soglia unilaterale al 5 % è $z\approx3{,}9$. **L'unico risultato positivo della
sessione, QN1 ($t\approx16$), sopravvive a qualunque correzione, ed è falso**: è un artefatto della risoluzione,
smentito sugli stessi eventi da QN1b. Le correzioni per molteplicità proteggono dalla varianza della ricerca, non
dagli errori sistematici di misura; qui il difetto era sistematico. QN2 non è significativa nemmeno senza correzione
($t\approx1{,}0$ sul netto). Nessun risultato positivo resta dopo la correzione. Nella lingua di DF (Cor. 3.3), la
sessione ha speso circa $\log K\approx4$–$5$ nat di selezione (quattro verifiche, quasi cento celle): una conferma
futura su questa famiglia dovrebbe portarne di più.

## 6. Probabilità

**A priori** (decalogo iniziale; giudizio non registrato prima dei dati): superare una conferma 0,08–0,10; arrivare a
$+0{,}5\,\%$ al giorno 0,5–1 %.

**Dopo le verifiche** (giudizi, con il ragionamento):

| Strada | P(superare una conferma) | P(arrivare a +0,5 %/giorno) | Ragionamento |
|---|---|---|---|
| A su Binance (a cavallo dell'istante) | $<1\,\%$ | $\approx0$ | misurata negativa al minuto su 1500 eventi; Binance non è comunque accessibile all'utente |
| QN4 (deriva prima dell'istante) | $<1\,\%$ | $\approx0$ | nulla con il selettore causale |
| **A su Hyperliquid, ai secondi** (l'unica porta aperta) | $\approx3\,\%$ (1–8 %) | $\approx0{,}5\,\%$ | l'aritmetica non la esclude (QN3), ma servirebbe $\lambda\le0{,}25$ entro pochi secondi, contro $\approx1{,}3$ su Binance; Hyperliquid è pieno di bot e i suoi market maker conoscono il funding; P(obiettivo \| passa) $\approx0{,}2$ (profondità, leva 3, concorrenza nella stessa ora, 0,066 %/giorno di budget se speso) |

Per confronto, le altre strade ancora aperte nel progetto, con stime fatte da altre sessioni prima di qualsiasi dato:
S8 EV (opzioni sugli utili via IBKR) 0,6 %, S4 con il gap 0,3 % (`SCENARIOS_PROBABILITY.md` §0).

## 7. Che cosa insegna sull'ipotesi dell'utente

La sessione ha cercato il caso più favorevole alla piccolezza: flussi di cassa programmati, in libri sottili, con una
capacità per evento di qualche migliaio di dollari. La risposta di Binance è netta. Il pagamento è scontato entro un
minuto, e con un eccesso. Chi lo sconta non è un grande assente, ma un insieme di partecipanti veloci che, su una
scala di secondi, arbitrano proprio questo pagamento: chi paga chiude prima dell'istante e riapre subito dopo, chi
riceve fa il contrario. Nella Prop. A sono gli "altri piccoli" con costo fisso nullo: la barriera supposta (la regola
dell'istante, il rischio della moneta in *squeeze*) non tiene fuori nessuno che abbia un programma. È la seconda
smentita misurata dell'ipotesi, dopo `THINBOOK.md`. Resta vera la sua forma debole: la piccolezza permette di usare
capacità che i grandi lasciano; ma la rendita va a chi è più veloce o più economico **fra i piccoli**, e l'utente non
lo è.

## 8. Passo successivo e modello consigliato

1. **Nessuna sessione di conferma della direzione A**: è chiusa alla verifica rapida. La finestra di validazione di
   Binance e la parte B di Hyperliquid restano intatte; non vanno spese a risoluzione oraria, che si è dimostrata
   cieca proprio sul punto che conta.
2. **L'unica misura che può ancora cambiare il verdetto sulla venue dell'utente** è un registratore pubblico di
   Hyperliquid (websocket `trades`, `l2Book`, `activeAssetCtx`; nessuna chiave) attivo da $T-3$ a $T+3$ minuti attorno
   alle ore con funding estremo, **in avanti**, per 8 settimane, sotto un protocollo congelato prima di accenderlo
   (prompt nel §9). Probabilità di passare ≈ 3 %; costo 0 € se gira sul computer dell'utente. Il valore sta nel
   chiudere l'ultima porta con un numero, o nell'aprirla. Modello: **Sonnet** per il codice del registratore e del
   protocollo (lavoro meccanico: le scelte sono fissate nel §9), **Opus** per la lettura unica dopo le 8 settimane.
3. **Se l'utente non vuole spendere 8 settimane su una probabilità del 3 %**, l'evidenza accumulata (più di quindici
   direzioni, scenari e verifiche rapide chiusi, due smentite misurate della piccolezza) indica di **fermare la ricerca di +0,5 % al
   giorno finché non cambia una risorsa**: IBKR funzionante (riapre S8 EV, che richiede anche un pannello d'opzioni
   a pagamento), più capitale (divide per dieci il peso dei costi fissi), o un canale veloce. Non è un abbassamento
   dell'obiettivo: è la constatazione che con queste risorse nessuna strada misurata lo raggiunge.
4. **Azioni per l'utente** (senza guardare prezzi): risolvere il login di TWS; leggere nel browser i Terms of Use di
   Hyperliquid (dal sandbox la pagina non si legge: restrizioni per Italia/UE NON VERIFICATE) e il quadro ESMA sui
   perpetual (comunicato del 2026-02-24, VERIFICATO: "likely" CFD); decidere se il registratore del punto 2 può
   girare sul portatile per 8 settimane.

## 9. Prompt per la sessione successiva

Il prompt sotto è per il punto 2 del §8 (registratore in avanti su Hyperliquid). Non è la conferma di un effetto già
trovato: è l'ultima misura aperta della direzione, con probabilità bassa, ed è scritto in modo che Sonnet lo possa
eseguire.

---

Modello: Sonnet 5.5 (Opus solo per rivedere il protocollo prima di congelarlo, se disponibile). Sessione su
`alle235711/stochastic-manifold-engine`, ramo nuovo `research/exfunding-hl-forward` da `research/direction-next` (o
da `main` se nel frattempo è unito). Limite: circa 4 ore.

# Hyperliquid: il funding orario è scontato entro pochi secondi? Registratore in avanti e protocollo congelato

## Obiettivo dell'utente (invariato)
+0,5 % al giorno netto su 1000 €, misurato in modo pessimistico (costi reali compresi quelli fissi, riempimenti
realistici, nessun look-ahead) rispetto al buy-and-hold e alla liquidità, poi automatizzato. "Non confermato" e
"direzione chiusa" sono risultati validi; nessun rendimento è garantito.

## Leggi prima (fonti, non riassunti)
`docs/research/DIRECTION_NEXT.md` per intero (soprattutto §3.2, §3.4, §6); `backend/research/direction_next/`
(`rules.py`, `exfunding.py`, `hl_data.py`); `docs/research/direction_next/sources/venues_funding.md`; il registro
`docs/research/direction_next/registry.jsonl` (verificalo); `backend/crypto/thinbook/net.py` (client in sola lettura
di Hyperliquid, da importare senza modificarlo); `CLAUDE.md`.

## Domanda (una sola)
Nelle ore in cui un perpetual di Hyperliquid ha funding estremo, un giro che entra dal lato che riceve prima
dell'istante di pagamento ed esce dopo, eseguito camminando il libro per la taglia di un conto da 1000 € a leva 3,
guadagna al netto delle commissioni taker? Equivalentemente: $\lambda$, la frazione del funding scontata dal prezzo
entro l'uscita, è $\le0{,}25$?

## Che cosa costruire (nessuna chiave, nessun ordine)
1. `backend/research/exfunding_hl/` (pacchetto nuovo): un registratore che usa solo il websocket pubblico
   `wss://api.hyperliquid.xyz/ws` (canali `trades`, `l2Book`, `activeAssetCtx`) e l'endpoint `info` in sola lettura
   (tipi `meta`, `metaAndAssetCtxs`, `userFunding`, `predictedFundings`: whitelist propria e test AST che vieta
   qualunque altro tipo e qualunque percorso `exchange`). Ogni ora, alle :55, sceglie le monete con funding corrente
   stimato $\lvert f_h\rvert\ge0{,}10\,\%$ (da `activeAssetCtx`, informazione nota prima dell'istante) e registra le
   loro stampe e i libri da :57 a :03, in NDJSON compresso con l'orologio di ricezione; registro dei buchi; tetto di
   disco.
2. Verifica della regola dell'istante senza conto: dalle stampe (che portano gli indirizzi degli utenti) si prendono
   indirizzi che hanno aperto o chiuso nei 60 s attorno all'istante, e se ne legge `userFunding` (pubblico per
   indirizzo): si conta chi ha ricevuto o pagato il funding pur essendo entrato dopo, o uscito prima. Solo conteggi,
   nessun indirizzo salvato in chiaro (hash).
3. Il protocollo, **congelato in una riga del registro prima di accendere il registratore**, con queste scelte
   (non cambiarle dopo):
   - eventi: ore con $\lvert f_h\rvert\ge0{,}10\,\%$ (funding effettivamente pagato all'istante, letto dopo; il
     selettore causale è la stima di :55, riportata a parte);
   - entrata: prezzo medio d'esecuzione camminando il libro registrato all'ultimo istantaneo prima di :59:30 per
     3000 USD di nozionale (cioè 1000 € a leva 3), dal lato che riceve;
   - uscita: lo stesso sul libro del primo istantaneo dopo :00:20 (e, come celle secondarie, dopo :00:05 e :01:00);
   - costo: due taker 0,045 %; nessun maker;
   - endpoint primario: media netta per evento > 0 con limite inferiore unilaterale al 95 % > 0 (bootstrap per giorno),
     positiva senza i 5 giorni migliori e senza la moneta con più eventi;
   - durata: 8 settimane dal congelamento o 300 eventi, il primo dei due; nessuna lettura intermedia dei risultati
     (solo conteggi di salute del registratore);
   - potenza, da calcolare e scrivere prima: con una deviazione per evento di circa 1 % (QN1b) e 300 eventi l'MDE è
     circa 0,15–0,33 % per evento, secondo il raggruppamento per giorno; la prova è quindi una prova dell'**obiettivo**
     (serve circa 0,05 % netto per +0,5 %/giorno, ma solo effetti grandi sono rilevabili) e un esito sotto l'MDE va
     scritto come "non determinabile (potenza)".
4. Test: riga sentinella e taglio dell'orologio (nessun dato prima del congelamento entra nella misura); cammino del
   libro fatto a mano al centesimo; whitelist; neutralità (il registratore non scrive nulla fuori dalla sua cartella).
5. `docs/research/EXFUNDING_HL_FORWARD.md`: protocollo, istruzioni per farlo girare sul portatile dell'utente
   (comando, servizio systemd utente, spazio disco atteso), che cosa riportare.

## Vincoli
Nessun ordine, nessuna chiave, nessun conto. Nessun dato storico dal 2026-08-01 (la registrazione in avanti è l'unica
eccezione, e solo dopo il congelamento). Non toccare `backend/agent/`, i pacchetti esistenti, i protocolli congelati,
`CLAUDE.md`; la parte B di `direction_next_hl_v1` resta sigillata. Dati nuovi solo in cartelle nuove di
`quantdesk-data`. Un colpo solo per la lettura finale, in una sessione Opus dopo le 8 settimane. Committa e spingi
presto e spesso.

## Consegna
Codice, test, protocollo congelato nel registro, documento, commit, push, PR in bozza; report breve in italiano con
il comando che l'utente deve lanciare e che cosa deve riportare.

---

## 10. Che cosa non è verificato

- **Fonti** (`direction_next/sources/venues_funding.md`, scritto da un subagente Sonnet, riletto da me): VERIFICATI sul
  sito ufficiale il funding orario di Hyperliquid, il tetto di 0,5 %/h, le commissioni base (0,045 / 0,015 %),
  l'ordine minimo di 10 USD, il limite di 5000 candele, l'archivio S3 *requester pays*; il regolamento di Binance solo
  per chi è aperto all'istante, con tolleranza di 15 s; le commissioni futures di Kraken (0,02 / 0,05 %); il comunicato
  ESMA del 2026-02-24. NON VERIFICATI: la regola dell'istante su Hyperliquid; i Terms of Use di Hyperliquid per
  l'Italia; lo stop dei servizi Binance nel SEE del 2026-07-01 (solo fonti secondarie); la meccanica del funding e la
  leva massima di Kraken per i clienti SEE.
- **Letteratura**: Kalay (1982) ed Elton–Gruber (1970) citati a memoria, non riletti.
- **Dati**: le candele di Binance e Hyperliquid sono prezzi di scambio, non quotazioni; la forchetta negli stati
  estremi non è misurata. Le stampe al minuto di Binance sono di un'altra venue rispetto a quella dell'utente.
- **Sonda dei metadati** di Hyperliquid prima della pre-registrazione (dichiarata nella riga 1): ho stampato per errore
  un valore di funding di BTC del 2026-05-01 (BTC non è mai fra gli eventi estremi).
- **Test esistente che fallisce già su `main`**: `tests/test_datakit.py::test_loader_is_the_only_reader_of_the_dataset_in_the_backend`
  elenca cinque file di `crypto/forcedflow` e `crypto/annreact` che leggono parquet; il mio `hl_data.py` si aggiunge
  all'elenco, ma legge solo il proprio dataset (`test_hl_store_never_names_explore_v1` lo garantisce). Non ho
  modificato il test esistente.
- **Le probabilità** del §6 e del decalogo iniziale sono giudizi miei, non misure.

## Appendice — riprodurre

Dati in `quantdesk-data` (ramo `research/direction-next`): `explore_v1/` (esistente), `direction_next_hl_v1/` (parte
A e parte B sigillata), `direction_next_binance_1m_v1/` (QN1b), `direction_next_binance_1m_v2/` (QN4), ciascuno con
`MANIFEST.json` e sha256. Da `backend/` (dipendenze: `pip install pandas numpy scipy pyarrow httpx pytest`):

```bash
python -m research.registry verify ../docs/research/direction_next/registry.jsonl
```

```bash
python -m pytest tests/test_direction_next.py -q
```

I comandi di misura (`python -m research.direction_next q1|q2`, `python -m research.direction_next.q1b run`,
`python -m research.direction_next.q4 run`) rifiutano di girare una seconda volta sullo stesso registro: per rifare i
conti, copiare il registro fino alla riga di pre-registrazione in un file nuovo e puntare `REGISTRY` lì (le funzioni
pure in `exfunding.py`, `q1b.py`, `q4.py` si possono anche chiamare direttamente sui dati di `quantdesk-data`).
