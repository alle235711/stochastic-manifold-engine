# Terza direzione di ricerca: i primi secondi dopo un annuncio di quotazione

Data: 2026-11-16. Ramo `research/direction-3`. Sessione di sola scelta: nessun ordine, nessuna chiave, nessuna modifica
a `backend/agent/`, `backend/crypto/thinbook/`, `backend/crypto/forcedflow/`, ai protocolli congelati o alle cartelle
esistenti di `quantdesk-data`. Ogni numero di mercato viene da dati reali precedenti al 2026-08-01. Script, uscite e
registro (catena di hash, 15 righe) sono in `docs/research/direction_3/`.

## 0. Decisione in breve

1. **Otto verifiche rapide, tutte pre-registrate prima di scaricare i loro dati (§2). Sette dicono zero.** Sui
   perpetual di azioni ed ETF (che dal 2026 esistono su Kraken, Hyperliquid, OKX e Binance) non c'è nulla: gli scarti
   fra venue valgono meno del costo, il prezzo fuori orario prevede l'apertura senza distorsione, chi fa il prezzo su
   Kraken guadagna zero contro il prezzo esterno, la chiusura non prosegue i movimenti della seduta. Un libro
   trasversale orario ha Sharpe 1,6 **a costo zero**. Il lancio di un nuovo perpetual, come evento a orario noto, non
   lascia nulla dopo il primo minuto.
2. **Un solo numero non è zero, ed è una questione di secondi.** Quando Binance annuncia un nuovo perpetual per una
   moneta che ha già lo spot, il prezzo sale in media del 5,9 % in cinque minuti (7,9 % nel 2023, positivo nell'85 %
   dei casi). Il salto avviene **fra 1 e 3 secondi dopo l'orario di pubblicazione**. Un programma che compra nel
   secondo che comincia 2–3 secondi dopo l'annuncio, al prezzo **massimo** di quel secondo, e rivende dopo cinque
   minuti al prezzo **minimo**, incassa $+0{,}99\,\%$ lordo per evento (IC 90 % $[+0{,}21;+1{,}77]$, 92 eventi
   2020–2023; nel 2023 $+1{,}08\,\%$ $[+0{,}04;+2{,}11]$). Entrando 30 secondi dopo: $-0{,}08\,\%$. La regola
   dichiarata prima (KQ8) passa, di poco.
3. **Scelta: la reazione agli annunci di quotazione con un programma a latenza "retail" (pochi secondi).** È la
   direzione B di `DIRECTION_2.md`, là rinviata perché "i primi secondi sono una gara di velocità persa in partenza".
   Era un'ipotesi, non una misura: nei dati 2020–2023 la gara dura circa dieci secondi, non dieci millisecondi.
4. **Tre motivi per cui può essere un miraggio, tutti verificabili presto** (§5.4). (i) È una lotteria: il 74 % del
   totale viene da 5 giorni, e senza quei giorni la media scende a $+0{,}28\,\%$; è la stessa firma dei crolli da
   liquidazione, che non sono stati confermati. (ii) Il 2024–2026 non è stato guardato: i programmi concorrenti
   diventano più veloci ogni anno. (iii) L'elenco pubblico degli annunci passa da una cache che oggi serve risposte
   vecchie anche di 44 secondi: senza un modo di sapere dell'annuncio entro 5–10 secondi il guadagno non esiste.
5. **Onestà sul bersaglio** (§5.3). Con i soli annunci di Binance gli eventi utili sono 0,1–0,25 al giorno: se tutto
   fosse confermato, l'ordine di grandezza è **0,1–0,3 % al giorno**, non 1 %. L'1 % richiede più sorgenti di annunci
   (Upbit, Bithumb, Coinbase, OKX: non misurabili da qui) e leva 2–3 su monete appena salite. Stime soggettive: 30 %
   che la conferma sui dati 2024–2026 passi; 5–6 % di un netto $\ge0{,}1\,\%$ al giorno eseguibile da te; circa 1 %
   di arrivare all'1 %. La scelgo perché è l'unica candidata sostenuta da una regola dichiarata prima, il lordo per
   evento è dieci volte il costo, la conferma costa un'ora e i dati sono pubblici.
6. **Se la conferma fallisce, la mia raccomandazione è cambiare domanda, non cercare una sesta direzione** (§9).
   Cinque direzioni e otto verifiche rapide hanno coperto lo spazio accessibile a un conto da 1000 USDT: ogni reddito
   era il prezzo di un costo e ogni informazione pubblica è nei prezzi entro una decina di secondi.

## 1. Che cosa insegnano le direzioni chiuse

| Direzione | Che cosa c'era di lordo | Che cosa lo ha annullato | Fonte |
|---|---|---|---|
| C1 — market making passivo su SKLUSDT | mezza forchetta | selezione avversa (markout $-3{,}5$/$-5$ bp, forchetta pari alla commissione) | `C1_THEORY.md` |
| F1 — funding estremo | carry $+0{,}5$…$+2{,}8\,\%$ in 24 h | il prezzo scende uno a uno con il carry | `DIRECTION.md` §2.3 |
| Libri sottili di Kraken, funding coperto | funding $+0{,}59\,\%$ per giro | selezione avversa $-0{,}50\,\%$, copertura $-0{,}19\,\%$ | `THINBOOK.md` §5.4 |
| Crolli da liquidazione (A′) | $+0{,}90\,\%$ per cascata, in campione | non confermato: $-0{,}04\,\%$ $[-0{,}92;+0{,}79]$ sui dati nuovi | `FORCED_FLOW.md` §5 |

Due lezioni distinte. **La prima** (tre casi): un reddito lordo che chiunque può incassare è il prezzo di un costo, e
il netto è zero; lo dice in generale `CEILING_THEORY.md` (senza informazione, $g=g_0-cT$). **La seconda** (A′): una
cella isolata dopo aver guardato i dati, con il totale concentrato in pochi giorni, vale poco. `FORCED_FLOW.md` §8
ne ricava il criterio che ho usato oggi: cercare un meccanismo con lordo atteso *a priori* molto sopra i costi,
misurabile con centinaia di eventi, e dichiarare la regola prima di guardare.

L'aritmetica resta quella di `DIRECTION.md` §1 e `DIRECTION_2.md` §3: $+1\,\%$ al giorno composto chiede uno Sharpe
annuo di 2,7 a leva di Kelly piena (14 % di oscillazione al giorno) e di 5–10 a rischio sopportabile. Per una
strategia a eventi con netto $e$ per evento, $\nu$ eventi al giorno e frazione di capitale $f$ per evento, la
crescita per evento è $f\,e-\tfrac12f^2\sigma^2$ e serve $\nu\,(f\,e-\tfrac12f^2\sigma^2)\approx1\,\%$.

## 2. Le verifiche di oggi

Tutte in `docs/research/direction_3/`, registro `registry_direction3.jsonl` (`python -m research.registry verify`).
Ogni studio ha una riga di pre-registrazione, pubblicata con un commit **prima** di scaricare i dati, e una riga di
risultati. Le soglie (KQ1…KQ8) sono nell'intestazione degli script e non sono state spostate.

| # | Domanda | Regola dichiarata prima | Esito |
|---|---|---|---|
| KQ1 | Lo scarto fra il perpetual di un'azione su Kraken e lo stesso su un'altra venue si chiude abbastanza da pagare quattro gambe da taker? | cella primaria (scarto $\ge0{,}30\,\%$): $\ge100$ operazioni, lordo $\ge0{,}40\,\%$, limite inferiore $>0{,}20\,\%$ | **fallisce**: 875 operazioni in 132 giorni, lordo $+0{,}085\,\%$ $[+0{,}042;+0{,}133]$ contro $0{,}20\,\%$ di costo |
| KQ2 | Il perpetual fuori orario sbaglia l'apertura in modo prevedibile? | "si può andare contro" solo se la pendenza è $<0{,}8$ con IC che esclude 1 | **efficiente**: pendenza $1{,}03$ $[0{,}92;1{,}14]$ un'ora prima dell'apertura, $R^2=0{,}50$ (854 aperture, 117 sedute) |
| KQ3 | Dopo un grande movimento intraday l'ultima mezz'ora prosegue (ribilanciamenti)? | $\ge0{,}25\,\%$ con limite inferiore $>0{,}10\,\%$ | **nulla**: $-0{,}02\,\%$ $[-0{,}10;+0{,}07]$, 467 eventi in 112 sedute |
| KQ4 | Chi fa il prezzo sui perpetual di azioni di Kraken guadagna, misurato contro il prezzo esterno? | candidato se markout a 5 minuti $\ge+8$ bp; chiuso se $\le+2$ bp | **chiuso**: $+0{,}0$ bp $[-1{,}9;+2{,}3]$ (92 867 stampe, 202 milioni di USD) |
| KQ5 | Un libro trasversale di segnali orari regge a costi bassi (venue a commissione zero)? | Sharpe netto $\ge4$ a 2 bp di costo, $\ge2$ ogni anno | **no**: Sharpe $1{,}6$ a costo **zero**, $-0{,}7$ a 1 bp |
| KQ6 | Quotazioni profonde che solo liquidazioni e ordini a mercato raggiungono (famiglia di una direzione chiusa: misurata solo per sapere) | $\ge3$ USD al giorno su nove simboli, 5 mesi su 6 | **no**: i fill reali valgono meno di 1 USD al giorno |
| KQ7 | Annuncio e lancio di un nuovo perpetual Binance, **senza** velocità (entrata 1–2 minuti dopo; corto dopo il lancio) | $\pm1\,\%$ con IC che esclude lo zero | **non sostenuta**: $-0{,}78\,\%$ $[-2{,}59;+1{,}04]$ dall'annuncio al lancio; $-0{,}32\,\%$ nelle 4 ore dopo il lancio |
| **KQ8** | **Lo stesso annuncio, entrando 3 secondi dopo** | scelta solo se nel 2023 la media è $\ge+1{,}0\,\%$ con limite inferiore $>0$; chiusa se $<+0{,}3\,\%$ | **passa di poco**: $+1{,}08\,\%$ $[+0{,}04;+2{,}11]$ |

### 2.1 Perpetual di azioni ed ETF (KQ1–KQ4, KQ6)

*Che cosa sono.* Contratti perpetui su azioni ed ETF americani, scambiati sempre, anche a borsa chiusa. Prima del
2026-08-01 Kraken Futures ne aveva undici (SPY, QQQ, oro dal 2025-12-17; TSLA, NVDA, MSTR, HOOD, GOOGL, CRCL, AAPL
dal 2026-02-06), tutti con `mtf: true` ed `europa` fra le piattaforme ammesse. Binance ne ha una ventina
(dal 2026-01-28): non è una venue operativa, ma il suo archivio pubblico dà klines a 1 minuto, prezzo indice, premio
e stampe. Hyperliquid ne ha più di cento su mercati costruiti da terzi (`xyz` e altri); OKX ha X-Perps su azioni dal
2026-06-09. Era la direzione D di `DIRECTION.md` e di `DIRECTION_2.md`, rinviata per mancanza di dati: i dati ora
ci sono. Nove sottostanti comuni a Kraken e Binance, febbraio–luglio 2026.

*Descrittivo.* I perpetual di azioni di Kraken scambiano 55–390 mila USD al giorno ciascuno, con stampe nell'1–9 %
dei minuti. Lo scarto fra il prezzo mark di Kraken e il prezzo Binance ha deviazione robusta di 5–13 punti base in
settimana e 9–26 nel fine settimana, e si dimezza in 10–30 minuti. Il funding di Kraken vale in valore assoluto
0,09–0,33 % al giorno (Hyperliquid 0,02–0,06 %), è quasi scorrelato da quello delle altre venue e nei fine
settimana di alcuni mesi arriva a $-0{,}3$/$-1{,}3\,\%$ al giorno su SPY, QQQ e CRCL; ma cambia segno da un mese
all'altro, e incassarlo coprendosi altrove è la direzione chiusa dei libri sottili con altri strumenti.

*KQ1.* Regola R0: quando una stampa di Kraken sta ad almeno $\theta$ dal prezzo Binance, fuori orario, si vende la
venue cara e si compra l'altra con un minuto di ritardo, e si chiude alla convergenza o mezz'ora dopo la riapertura.

| soglia $\theta$ | operazioni | giorni | lordo medio [IC 90 %] | netto a 0,20 % di costo |
|---|---|---|---|---|
| 0,20 % | 1413 | 140 | $+0{,}069\,\%$ $[+0{,}041;+0{,}102]$ | $-0{,}13\,\%$ |
| **0,30 %** | 875 | 132 | $+0{,}085\,\%$ $[+0{,}042;+0{,}133]$ | $-0{,}11\,\%$ |
| 0,50 % | 404 | 114 | $+0{,}157\,\%$ $[+0{,}080;+0{,}235]$ | $-0{,}04\,\%$ |
| 1,00 % | 102 | 53 | $+0{,}461\,\%$ $[+0{,}266;+0{,}661]$ | $+0{,}26\,\%$ |

L'ultima riga non è un risultato: la regola entra "al prezzo della stampa successiva" senza guardare da che lato è
stata eseguita, e nel 27–36 % dei casi esce al prezzo mark perché non c'è una stampa. È lo stesso errore che l'audit
di `FORCED_FLOW.md` (§4, rilievo 1) aveva trovato: una stampa in lettera non è un prezzo a cui si può vendere.
Tutti i numeri della tabella sono quindi limiti superiori, e tre su quattro sono già negativi.

*KQ4* è la misura che decide per l'intera famiglia. Per ogni stampa, $s$ il lato del taker, $p$ il prezzo, $B$ il
prezzo Binance: il margine quotato dal maker è $s\,(p-B_{m-1})/B_{m-1}$, e ciò che gli resta dopo $k$ minuti è
$s\,(p-B_{m+k})/B_{m+k}$. Pesato per controvalore, in punti base:

| ordine del taker | controvalore (milioni di USD) | margine quotato | resta dopo 5 minuti [IC 90 %] |
|---|---|---|---|
| tutti | 202,3 | $+3{,}2$ | $+0{,}0$ $[-1{,}9;+2{,}3]$ |
| a mercato | 24,3 | $+23{,}2$ | $+20{,}9$ $[+18{,}1;+24{,}1]$ |
| liquidazione parziale | 1,2 | $+53{,}1$ | $+49{,}3$ $[+38{,}5;+58{,}1]$ |
| immediato o annullato (IoC) | 50,5 | $+2{,}6$ | $-7{,}7$ $[-12{,}5;-4{,}1]$ |
| limite | 124,2 | $-1{,}3$ | $-1{,}6$ $[-4{,}0;+1{,}2]$ |

Gli ordini a mercato e le liquidazioni pagano 21–49 punti base a chi fa il prezzo: è flusso non informato, quello
che `DIRECTION_2.md` §1.1 cercava. Ma chi fa il prezzo non sceglie la controparte, e gli ordini IoC (arbitraggisti
che colpiscono le quotazioni rimaste indietro) si riprendono tutto. Il totale è zero prima delle commissioni. Questo
chiude anche "C2 su una venue operativa" (quotare attorno a un valore equo esterno): chi lo fa già guadagna zero.
*KQ6* ha provato l'unica via d'uscita, quotare così lontano che solo le liquidazioni arrivano: a 1 % dal prezzo
esterno i fill reali rendono $+16$ bp l'uno ma sono 518 USD al giorno su nove simboli, cioè meno di 1 USD al giorno.

### 2.2 Ampiezza a costo basso (KQ5)

`DIRECTION.md` e `DIRECTION_2.md` avevano escluso la previsione trasversale "per aritmetica", con uno Sharpe
*supposto* di 1–2. Oggi è misurato, in funzione del costo, perché il costo è la sola variabile che un utente al
dettaglio può cambiare scegliendo la venue. `explore_v1`, periodo discovery, 50 perpetual più liquidi, inversione
del rendimento dell'ultima ora, pesi neutrali, un'ora di ritardo fra segnale ed esecuzione: lordo 1,0 punti base
l'ora con una rotazione del 145 % l'ora. Sharpe annuo $1{,}6$ a costo zero, $-0{,}7$ a 1 punto base, $-3{,}0$ a 2.
Senza il ritardo (cella contaminata: la stessa stampa entra nel segnale e nel prezzo d'ingresso) $3{,}5$ a costo
zero. Le finestre di 4 e 24 ore fanno peggio. La famiglia è chiusa anche su una venue a commissione zero.

### 2.3 Annunci di quotazione (KQ7, KQ8)

*Dati.* L'elenco pubblico degli annunci di Binance (`announcements.py`): 2221 annunci di quotazione e 419 di ritiro
con orario di pubblicazione al millisecondo, più 73 e 27 successivi al 2026-07-31 scartati nel parser e solo
contati. 545 titoli contengono "Futures Will Launch". **Finestra guardata: solo gli annunci precedenti al
2023-12-20.** Evento: il primo annuncio di ogni perpetual la cui moneta aveva già lo spot su Binance il giorno
prima; $t_0$ = orario di pubblicazione; $t_1$ = primo minuto di scambi del perpetual (mediana 22 ore dopo). 135
simboli riconosciuti dai titoli, 103 eventi utili (32 nel 2020, 4 nel 2022, 67 nel 2023), 28 senza spot, 4 con
$t_1$ fuori intervallo. Prezzi: spot Binance a 1 minuto (KQ7) e a 1 secondo (KQ8).

*KQ7, senza velocità* (rendimenti logaritmici al netto di BTC, percento):

| tratto | media [IC 90 %] | mediana | positivi |
|---|---|---|---|
| l'ora **prima** dell'annuncio | $+1{,}07$ $[+0{,}70;+1{,}48]$ | $+0{,}28$ | 59 % |
| dal minuto prima alla chiusura del minuto dopo (non eseguibile) | $+5{,}24$ $[+4{,}36;+6{,}12]$ | $+3{,}89$ | 87 % |
| da lì al lancio del perpetual | $-0{,}78$ $[-2{,}59;+1{,}04]$ | $-1{,}77$ | 36 % |
| 1 ora / 4 ore / 24 ore dopo il lancio | $+0{,}66$ / $-0{,}32$ / $-1{,}58$ | $+0{,}04$ / $-0{,}50$ / $-1{,}01$ | 50 / 47 / 41 % |

Dopo il primo minuto non resta nulla di distinguibile da zero. La prima riga dice che una parte dell'informazione
esce prima dell'annuncio: non è utilizzabile, ma ricorda chi sta dall'altra parte.

*KQ8, al secondo.* $s_0$ = il secondo intero che contiene $t_0$. Reazione cumulata rispetto a un minuto prima:

| secondi da $s_0$ | $-1$ | 0 | 1 | 2 | 3 | 5 | 10 | 30 | 60 | 300 | 900 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| media, tutti (%) | 0,10 | 0,17 | 0,67 | 2,85 | 3,99 | 4,05 | 4,38 | 5,22 | 5,31 | 5,86 | 6,07 |
| media, 2023 (%) | 0,11 | 0,11 | 0,79 | 4,01 | 5,71 | 5,78 | 6,26 | 7,34 | 7,52 | 7,85 | 8,15 |
| quota già fatta del movimento a 5 minuti (mediana) | 1 % | 1 % | 2 % | 46 % | 67 % | 71 % | 70 % | 83 % | 85 % | 100 % | — |

Due letture. L'orario di pubblicazione è genuino: il prezzo non si muove prima e reagisce da 1 a 3 secondi dopo.
E due terzi del movimento sono fatti entro 3 secondi, ma il resto arriva in un quarto d'ora.

*Cattura pessimistica.* Si compra al **massimo** della prima barra da un secondo con scambi che si apre in
$[s_0+D,\,s_0+D+5)$ e si vende al **minimo** della prima barra con scambi in $[s_0+X,\,s_0+X+5)$; senza barra, nessuna
operazione (11–14 eventi su 103). $G(D,X)=\ln(\text{vendita}/\text{acquisto})$, lordo, percento:

| ritardo $D$ | uscita a 60 s | **uscita a 300 s** | uscita a 900 s | solo 2023, uscita a 300 s |
|---|---|---|---|---|
| 1 s | $+1{,}21$ $[+0{,}38;+2{,}07]$ | $+1{,}55$ $[+0{,}55;+2{,}62]$ | $+2{,}08$ $[+0{,}67;+3{,}62]$ | $+1{,}80$ $[+0{,}45;+3{,}19]$ |
| 2 s | $+0{,}45$ $[-0{,}08;+0{,}99]$ | $+0{,}87$ $[+0{,}10;+1{,}58]$ | $+1{,}28$ $[+0{,}30;+2{,}31]$ | $+0{,}88$ $[-0{,}11;+1{,}89]$ |
| **3 s** | $+0{,}57$ $[+0{,}06;+1{,}09]$ | $\mathbf{+0{,}99}$ $[+0{,}21;+1{,}77]$ | $+1{,}41$ $[+0{,}38;+2{,}48]$ | $\mathbf{+1{,}08}$ $[+0{,}04;+2{,}11]$ |
| 5 s | $+0{,}56$ $[+0{,}02;+1{,}09]$ | $+0{,}98$ $[+0{,}14;+1{,}78]$ | $+1{,}52$ $[+0{,}42;+2{,}66]$ | $+1{,}09$ $[+0{,}02;+2{,}13]$ |
| 10 s | $+0{,}53$ $[-0{,}07;+1{,}11]$ | $+0{,}90$ $[+0{,}04;+1{,}73]$ | $+1{,}51$ $[+0{,}38;+2{,}68]$ | $+1{,}00$ $[-0{,}14;+2{,}12]$ |
| 30 s | $-0{,}47$ $[-0{,}78;-0{,}15]$ | $-0{,}08$ $[-0{,}75;+0{,}63]$ | $+0{,}46$ $[-0{,}44;+1{,}42]$ | $+0{,}00$ $[-0{,}89;+0{,}87]$ |

Poiché $t_0$ cade dentro il secondo $s_0$, "$D=3$" vuol dire un ordine eseguito fra 2 e 4 secondi dopo la
pubblicazione. Il profilo è coerente: massimo a 1 secondo, piatto fra 2 e 10, nullo a 30; cresce con l'orizzonte
d'uscita fino a un quarto d'ora.

*Dispersione della cella primaria* (calcolata dopo, sulle stesse celle; riga 15 del registro):

| | tutti (92 eventi, 82 giorni) | 2023 (67 eventi, 58 giorni) |
|---|---|---|
| media / deviazione standard | $+0{,}99\,\%$ / $4{,}5\,\%$ | $+1{,}08\,\%$ / $5{,}2\,\%$ |
| quantile 5 % / minimo / massimo | $-5{,}8$ / $-8{,}5$ / $+19{,}2\,\%$ | $-5{,}8$ / $-8{,}5$ / $+19{,}2\,\%$ |
| quota del totale fatta dai 5 giorni migliori | 74 % | 93 % |
| media senza i 5 giorni migliori | $+0{,}28\,\%$ | $+0{,}08\,\%$ |
| $t$ (grappoli per giorno) | 2,1 | 1,7 |

Controvalore scambiato su Binance fra 3 e 8 secondi dopo l'annuncio: mediana 73 mila USD, primo quartile 1700 USD,
primo decile 55 USD. Un ordine da 1000 USDT trova controparte nell'evento tipico, non in tutti.

### 2.4 Occhiate spese e contatti con il periodo riservato

Occhiate ai rendimenti di oggi: KQ1 (4 celle), KQ2 (3), KQ3 (6), KQ4 (markout: 5 orizzonti, descrittivo con una
regola), KQ5 (12), KQ6 (21), KQ7 (4), KQ8 (18), più la dispersione di KQ8. In una famiglia di otto verifiche una
che passa con $t\approx2$ non supera una correzione per molteplicità: KQ8 è un'ipotesi con una regola dichiarata
prima, non una scoperta.

Finestre consumate: perpetual di azioni, tutta la finestra febbraio–luglio 2026 (non resta un sottoperiodo mai
guardato: come per i libri sottili, l'unica conferma possibile sarebbe quella finale); `explore_v1`, solo discovery;
annunci, solo $t_0<2023$-$12$-$20$. **Gli annunci dal 2024-01-01 al 2026-07-31 non sono stati guardati**: ne ho
contato i titoli e verificato l'esistenza dei file dell'archivio (`count_confirmation_events.py`), senza leggere un
prezzo.

Contatti con dati dal 2026-08-01, nessuno usato in un calcolo: elenchi strumenti di oggi di Kraken, OKX e
Hyperliquid (metadati, con date di apertura successive); indice dei nomi dei file dell'archivio Binance; 2579 righe
di funding per simbolo restituite dall'endpoint di Kraken, 73 + 27 annunci Binance e una pagina di annunci OKX,
tutti scartati nel parser e solo contati; intestazioni HTTP dell'elenco annunci. Nessuna candela, stampa, funding
o libro successivo al 2026-07-31 è entrato in un array.

## 3. Direzioni considerate

"Variante" vuol dire variante diretta di una direzione chiusa, esclusa per richiesta dell'utente.

| # | Direzione | Esito | Motivo |
|---|---|---|---|
| A | Scarti fra venue sui perpetual di azioni (Kraken contro Binance o Hyperliquid) | scartata | KQ1: lordo $0{,}085\,\%$ contro $0{,}20\,\%$ di costo |
| B | Andare contro (o seguire) il perpetual fuori orario fino alla riapertura | scartata | KQ2: previsione senza distorsione |
| C | Quotare i perpetual di azioni di Kraken attorno a un valore equo esterno (C2 su una venue operativa) | scartata | KQ4: chi lo fa guadagna zero; KQ6: le quotazioni profonde valgono meno di 1 USD al giorno |
| D | Funding del fine settimana dei perpetual di azioni di Kraken, coperto altrove | esclusa | variante dei libri sottili; segno instabile da un mese all'altro |
| E | Flussi di fine seduta (ribilanciamento di ETF a leva, copertura delle opzioni) | scartata | KQ3: nulla |
| F | Ampiezza a costo basso: libro trasversale orario su venue a commissione zero | scartata | KQ5: Sharpe 1,6 a costo zero |
| G | Segnali a pochi secondi su venue a commissione zero (libro, flusso, anticipo fra venue) | non scelta | non misurabile dalla storia (né Hyperliquid né le venue a commissione zero danno il passato); i conti gratuiti hanno un ritardo imposto che annulla i segnali veloci; resta la sola riga che `CEILING_THEORY.md` Cor. 5.4 non esclude, ma è la gara dei più veloci |
| H | Lancio di un nuovo perpetual come evento a orario noto (salita fino al lancio; corto dopo) | scartata | KQ7: nulla dopo il primo minuto |
| **I** | **Reazione agli annunci di quotazione entro pochi secondi** | **scelta**, da confermare | KQ8 passa di poco; lordo per evento dieci volte il costo; dati pubblici; conferma in un'ora |
| J | Ritiri dalla quotazione: corto dopo l'annuncio | dentro I, secondaria | 94 eventi in 23 giorni nella finestra di conferma; eseguibile solo dove esiste un perpetual |
| K | Minuti attorno alla liquidazione del funding estremo | esclusa | variante di F1 |
| L | Flussi on-chain verso gli exchange | non scelta | dati etichettati non accessibili da qui; nessuna misura possibile in una sessione |
| M | Opzioni, sblocchi di token, mercati di previsione, notizie sulle small cap | scartate | come in `DIRECTION_2.md` §5 (Sharpe da fattore, accesso oscurato, chiavi mancanti) |
| N | Fermarsi: cambiare la domanda | raccomandata **se I fallisce** | §9 |

## 4. Che cosa riuso

| Da dove | Che cosa | Per che cosa |
|---|---|---|
| `research/registry.py` | registro a catena di hash, una riga per configurazione | pre-registrazione e risultati (già usato oggi) |
| `crypto/holdout.py`, `crypto/bulk.py` | taglio al 2026-08-01, `normalize_epoch_ms` (lo spot è in microsecondi dal 2025), lettura degli zip dell'archivio | ogni lettura dei prezzi |
| `crypto/forcedflow/kraken.py`, `parsers_kraken.py` | client GET con ritmo e ripresa, candele, **tutte le stampe pubbliche** con lato e tipo d'ordine | KQ1 e KQ4 oggi; replay sull'esecuzione di Kraken domani |
| `crypto/forcedflow/stats.py`, `study.py` | bootstrap a grappoli per giorno, media senza i giorni migliori, MDE; conferma a colpo unico con l'insieme di eventi fissato da un hash | cancello C1 |
| `crypto/mm/session_calendar.py` | calendario NYSE | KQ1–KQ3 |
| `research/datakit/loader.py`, `explore_v1` | klines orarie 2020–2024 | KQ5 |
| `models/frontier/evidence.py` | cancello a priori di un disegno (potenza prima di guardare) | §6, potenza della conferma |
| Lezioni | regola di fill solo su stampe dal lato giusto (`THINBOOK` §5.4, `FORCED_FLOW` §4); nessuna variante dopo un cancello fallito; "non confermato (potenza)" come etichetta | regole del §6 |
| `docs/research/direction_3/` | elenco annunci, eventi, profilo al secondo, conteggio degli eventi di conferma | punto di partenza e prova di equivalenza |

Non riuso: i moduli di market making (`crypto/mm`, `models/market_making`), il pacchetto F1, i modelli SDE/TDA.
I dataset `thinbook_v1`, `ffkraken_v1/v2` e `explore_v1` non servono alla direzione scelta.

## 5. La direzione scelta

### 5.1 Il meccanismo

Un exchange grande annuncia che quoterà una moneta, o che aprirà un nuovo mercato su di essa. L'annuncio è pubblico,
ha un orario al millisecondo e cambia chi può comprare: è informazione, non un servizio da vendere. I programmi più
veloci muovono il prezzo in 1–3 secondi; poi arrivano, per un quarto d'ora, quelli che leggono la notifica. Nei
dati 2020–2023 chi entra fra 2 e 10 secondi compra dai primi e rivende ai secondi.

Rispetto alle direzioni chiuse: non c'è una quotazione passiva (nessuna selezione avversa da sopportare), non c'è
un carry da incassare (niente da "prezzare"), e la controparte dei minuti successivi è lenta per costruzione. Il
rischio è un altro: essere io la controparte lenta di chi è entrato un secondo prima.

### 5.2 Che cosa è misurato e che cosa no

Misurato (2020–2023, prezzi spot di Binance): l'orario di pubblicazione precede il movimento; la curva della
cattura in funzione del ritardo (§2.3); dispersione e concentrazione. **Non misurato:** il 2024–2026; le altre
famiglie di annunci; i prezzi sulle venue dove puoi operare; il tempo che passa fra la pubblicazione e il momento
in cui un programma tuo la vede.

Eventi disponibili per la conferma, contati dai soli titoli e dai nomi dei file dell'archivio
(`confirmation_events_metadata.csv`, sha256 `a2e6fc50…19f67`), annunci dal 2024-01-01 al 2026-07-31:

| famiglia | definizione | eventi | giorni | 2024 / 2025 / 2026 | con un perpetual Kraken già aperto |
|---|---|---|---|---|---|
| FL | "Futures Will Launch", spot Binance il giorno prima (quella guardata oggi) | 56 | 49 | 40 / 16 / 0 | 3 |
| SL | "Binance Will List", perpetual Binance il giorno prima | 30 | 26 | 4 / 13 / 13 | 6 |
| AD | airdrop o Launchpool, perpetual (pre-mercato) il giorno prima | 36 | 36 | 2 / 26 / 8 | 2 |
| DL | "Binance Will Delist" (spot), lato corto | 94 | 23 | 31 / 27 / 36 | 1 |

La famiglia guardata oggi si sta esaurendo (nessun evento nel 2026): le monete con lo spot hanno ormai quasi
tutte il perpetual. Il suo analogo attuale è SL, il percorso inverso (prima il perpetual, poi lo spot).

### 5.3 Aritmetica verso l'1 % (ipotesi, non risultati)

Con i numeri in campione della cella primaria: $m=1{,}0\,\%$ lordo, $\sigma=4{,}5$–$5{,}2\,\%$ per evento, costo di
giro $c=0{,}10\,\%$ su una venue da 5 punti base per lato. Crescita per evento a frazione $f$:
$f(m-c)-\tfrac12f^2\sigma^2$.

| frazione $f$ del capitale per evento | crescita per evento | al giorno con $\nu=0{,}10$ (FL+SL) | con $\nu=0{,}24$ (tutte le famiglie Binance) | $\nu$ necessario per l'1 % |
|---|---|---|---|---|
| 1 | $0{,}80\,\%$ | $0{,}08\,\%$ | $0{,}19\,\%$ | 1,2 |
| 2 | $1{,}40\,\%$ | $0{,}14\,\%$ | $0{,}34\,\%$ | 0,7 |
| 4,4 (Kelly pieno; il capitale oscilla del 20–80 % per evento) | $2{,}0\,\%$ | $0{,}20\,\%$ | $0{,}48\,\%$ | 0,5 |

Tre letture. (i) Con i soli annunci di Binance il tetto è 0,1–0,3 % al giorno a rischio sopportabile. (ii) L'1 %
chiede 0,7–1,2 eventi utili al giorno: è l'ordine di grandezza di tutti gli annunci di quotazione dei grandi
exchange messi insieme (Upbit, Bithumb, Coinbase, OKX, Bybit), che da qui non si misurano. (iii) Su una venue spot
da 40 punti base per lato ($c=0{,}80\,\%$) non resta nulla: servono perpetual o spot a commissioni basse.

### 5.4 Perché può essere un miraggio

1. **È una lotteria.** Il 74 % del totale viene da 5 giorni (il 93 % nel 2023); l'evento tipico rende zero
   (mediana $+0{,}5\,\%$ lordo, 57–63 % di positivi). È la firma di A′. Due differenze: qui la regola è stata
   scritta prima di guardare, e l'effetto alla fonte (il salto del 5,9 %) non è in discussione. Ma la media di una
   lotteria si conferma male con 86 eventi.
2. **Affollamento.** Ogni anno i programmi concorrenti sono più veloci; la quota del movimento fatta entro 3
   secondi può essere passata dal 67 % al 90 %.
3. **Sapere dell'annuncio.** L'elenco pubblico è servito da una cache: oggi ho visto risposte vecchie fino a 44
   secondi, e i parametri sconosciuti danno errore 400 (non si aggira con un parametro casuale). A 30 secondi il
   guadagno è zero. Esistono altri canali (il flusso ufficiale di annunci per chi ha una chiave, Telegram, fornitori
   a pagamento): nessuno è stato misurato.
4. **Dove eseguire.** Binance non è una venue operativa. Solo 11 eventi su 122 (FL, SL, AD) hanno un perpetual su
   Kraken. Restano lo spot di Kraken (40 punti base per lato), Hyperliquid, OKX e Bybit per clienti SEE: copertura
   e liquidità nei secondi che contano non sono note, e solo Kraken dà la storia delle stampe.
5. **Chi sta dall'altra parte.** Nell'ora prima dell'annuncio il prezzo sale già dell'1,1 %: qualcuno sa. E fra 1 e
   3 secondi qualcuno compra prima di me.
6. **Molteplicità.** Otto verifiche oggi; questa passa con $t\approx2$.

## 6. Piano per la sessione successiva

**Domanda.** Nei dati 2024–2026 mai guardati, un programma che compra pochi secondi dopo un annuncio di quotazione
di Binance e rivende dopo cinque minuti guadagna ancora? E su una venue dove l'utente può operare?

**Regola congelata $R_{\rm ann}$** (identica a quella di oggi; nessun parametro nuovo):

| Voce | Regola |
|---|---|
| Orario | $t_0$ = `releaseDate` dell'annuncio (ms); $s_0=\lfloor t_0/1000\rfloor\cdot1000$ |
| Barre | da 1 secondo, etichettate dall'apertura, solo con volume $>0$: massimo, minimo, chiusura. Spot: klines `1s` dell'archivio. Perpetual: dalle `aggTrades` (massimo e minimo dei prezzi del secondo) |
| Entrata | prima barra con apertura in $[s_0+D,\,s_0+D+5)$ secondi, al **massimo**; nessuna barra → nessuna operazione (contata) |
| Uscita | prima barra con apertura in $[s_0+X,\,s_0+X+5)$, al **minimo**; nessuna barra → evento senza esito (contato) |
| Esito | $G(D,X)=\ln(\text{uscita}/\text{entrata})$, lordo. Per il lato corto (DL): vendita al minimo, riacquisto al massimo |
| Primaria | $D=3$, $X=300$. Secondarie: $D\in\{1,2,5,10,30\}$, $X\in\{60,900\}$ |
| Statistica | media per evento; intervallo dal bootstrap a grappoli per giorno UTC di $t_0$, 2000 estrazioni, seme 20261116; MDE $=2{,}486\cdot$SE |
| Eventi | quelli di `confirmation_events_metadata.csv`: FL con `spot_before`, SL e AD con `perp_before`, DL con `spot_before`; un evento per (annuncio, moneta) |

**Finestre.**

| Uso | Annunci |
|---|---|
| esplorazione (già guardata per FL; altre occhiate ammesse, ognuna registrata) | $t_0<2023$-$12$-$20$ |
| **conferma** (mai guardata) | $2024$-$01$-$01\le t_0<2026$-$07$-$31$ 23:30 UTC; nessun prezzo oltre $t_0+20$ minuti |
| verifica finale (mai in quella sessione) | dal 2026-08-01 |

**Fasi e cancelli** (soglie dichiarate qui; non si spostano dopo aver visto i numeri).

| Fase | Tempo | Che cosa | Cancello |
|---|---|---|---|
| 0 | 0:00–0:20 | lettura; **pre-registrazione** nel registro del nuovo studio (regola, famiglie, hash dell'elenco eventi, cancelli), commit e push **prima** di scaricare un prezzo della finestra di conferma | — |
| 1 | 0:20–1:10 | strato dati (Sonnet): annunci, eventi, barre da 1 secondo da spot e da `aggTrades`, verifica dei `.CHECKSUM`, taglio alla lettura | **E0, equivalenza**: sugli eventi di esplorazione il codice nuovo ridà i numeri di `quickcheck_futlaunch_seconds.json` (cella primaria: 92 eventi, media $0{,}0099$; 2023: 67 eventi, $0{,}010764$). Se non torna, si corregge prima di tutto |
| 2 | 1:10–1:30 | facoltativa, solo esplorazione: filtro causale d'entrata "il prezzo è già salito di almeno $z$ a $s_0+D$", $z\in\{1,2,3\,\%\}$; se ne tiene al più uno, e solo se ha $\ge30$ eventi e limite inferiore $>0$ | — (diventa l'ipotesi secondaria H2) |
| 3 | 1:30–2:00 | **C1, conferma, un colpo**: FL ∪ SL, cella primaria | **passa** se la media è $\ge+0{,}50\,\%$ **e** il limite inferiore unilaterale al 95 % è $>+0{,}10\,\%$ **e** la media è $>0$ in ciascuna delle due famiglie con almeno 20 eventi. **Se fallisce, la direzione è chiusa.** Sempre riportati: AD, DL, H2, tutte le celle secondarie, media senza i 5 giorni migliori, per anno, MDE |
| 4 | 2:00–3:00 | **G1, esecuzione su Kraken**: per gli eventi con un mercato Kraken (perpetual o spot) aperto prima di $t_0$, replay sulle stampe: acquisto al prezzo più alto fra le stampe con taker **compratore** in $[t_0+D,\,t_0+D+5]$ s, vendita al più basso fra quelle con taker **venditore** in $[t_0+X,\,t_0+X+5]$ s; commissioni 0,05 % (perpetual) o 0,40 % (spot) per lato | con meno di 30 eventi: "non determinabile dalla storia" (atteso). Con almeno 30: passa se il netto medio è $>0$ con limite inferiore al 90 % $>0$ |
| 5 | 3:00–3:40 | **G2, portafoglio** su 1000 USDT ai prezzi della fase 3: $f\in\{0{,}5;1;2\}$, una posizione per volta, costo di giro 0,10 / 0,20 / 0,80 %; NAV giornaliero, Newey–West, drawdown, confronto con la cassa | fallisce se il netto è $<0{,}10\,\%$ al giorno a $f\le1$ e costo 0,20 % |
| 6 | 3:40–4:30 | **registratore della latenza** `annwatch` (Sonnet): interroga l'elenco pubblico e annota quando vede ogni annuncio nuovo; **nessun prezzo**. Audit del codice (Sonnet, lista di controllo) | — |
| 7 | 4:30–5:00 | rapporto `docs/crypto/ANNOUNCEMENTS.md`, CLAUDE.md, PR in bozza; solo se C1 passa: **bozza** del protocollo per la verifica finale | — |

**Potenza.** Con $\sigma\approx5\,\%$ e 86 eventi in 74 giorni l'errore standard è circa $0{,}54\,\%$ e l'MDE
$1{,}34\,\%$: un effetto vero dell'1 % passa C1 circa 6 volte su 10, uno dello 0,5 % 1 volta su 4. Non si può fare
meglio con i soli annunci di Binance. Un C1 fallito con stima positiva e MDE sopra l'1 % va scritto come "non
confermato (potenza)"; la direzione resta chiusa lo stesso.

**Deleghe a Sonnet** (in parallelo dall'inizio): (a) annunci e costruzione degli eventi con prova di equivalenza
sull'elenco di oggi; (b) barre da 1 secondo da spot e da `aggTrades`, con test a riga sentinella e di invarianza al
troncamento; (c) stampe di Kraken attorno agli eventi (perpetual: codice esistente; spot:
`api.kraken.com/0/public/Trades`); (d) `annwatch` con un server finto nei test; (e) a codice fermo e prima di C1,
audit su quattro punti: unità degli orari (microsecondi nello spot dal 2025), nessun dato successivo all'istante di
decisione, insieme di eventi fissato dall'hash, C1 non ripetibile. *Opus*: pre-registrazione, statistica, lettura dei
risultati, rapporto.

**Criteri di abbandono.** E0 non riproducibile dopo un'ora: fermarsi e scrivere perché. C1 fallito: direzione
chiusa, nessuna variante (né altre soglie, né altri ritardi, né altre famiglie promosse a primarie). G2 fallito:
chiusa come strada verso l'1 %, riportata come "edge = X ± errore". G1 non determinabile non chiude nulla: sposta
la misura dell'esecuzione sul periodo riservato, con un protocollo scritto prima.
