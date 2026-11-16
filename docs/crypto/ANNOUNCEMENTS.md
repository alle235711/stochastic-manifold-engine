# Reazione agli annunci di quotazione di Binance: conferma a colpo unico (C1)

Sessione del 2026-11-16 (ultima con Fable), ramo `research/fable-final`. Segue `docs/research/DIRECTION_3.md` §6.
Solo misura: dati pubblici, nessun ordine, nessuna chiave. Codice `backend/crypto/annreact/`, registro
`docs/crypto/annreact/registry_annreact.jsonl` (11 righe, catena di hash), risultati in `docs/crypto/annreact/results/`.

## 0. Esito in breve

| Voce | Esito |
|---|---|
| Che cosa ho scelto | la sola prova confermativa ancora aperta del programma: C1 della reazione agli annunci, su annunci 2024-01-01 … 2026-07-31 mai guardati, regola $R_{\rm ann}$ congelata, elenco eventi fissato da hash |
| Cancello E0 (equivalenza) | **passa**: 92 eventi, media $0{,}00985783848441233$; 2023: 67 eventi, $0{,}01076400620424481$ (identici al riferimento, intervallo bootstrap compreso) |
| **C1, colpo unico** (FL ∪ SL, entrata 3 s, uscita 300 s, massimo/minimo del secondo) | **passa**: media $+3{,}74\,\%$ per evento, 85 eventi in 73 giorni, limite inferiore unilaterale al 95 % $+1{,}62\,\%$ (IC 90 % $[+1{,}62;\,+5{,}87]$, ES $1{,}28\,\%$, $t=2{,}92$); FL $+3{,}39\,\%$, SL $+4{,}39\,\%$ |
| Forma del risultato | lotteria: mediana $-0{,}80\,\%$, 47 % di positivi; 10 eventi fanno il 96 % del totale; senza i 5 giorni migliori $+1{,}26\,\%$ |
| Per anno | 2024 $+2{,}26\,\%$ $[-0{,}16;\,+4{,}83]$; 2025 $+8{,}30\,\%$ $[+3{,}74;\,+12{,}59]$; **2026 $-1{,}06\,\%$** $[-3{,}70;\,+1{,}62]$ (13 eventi) |
| G2, portafoglio ai prezzi di C1 | passa sulla carta: $+0{,}25\,\%$ al giorno composto a $f=1$ e costo 0,20 % (IC 90 % $[+0{,}08;\,+0{,}44]$, drawdown massimo 28 %) |
| Verifica post hoc più severa (regola G1: peggior stampa dal lato giusto in 5 s) | media $+1{,}21\,\%$ $[-0{,}76;\,+3{,}20]$: **non distinguibile da zero**; 2026 $-2{,}93\,\%$ $[-5{,}98;\,-0{,}09]$ |
| Lettura | il fatto statistico è confermato sui prezzi di Binance; come strategia per l'utente **non è dimostrato**: vale solo per chi agisce 2–3 s dopo la pubblicazione (ogni secondo in più costa circa 0,5 %; a 30 s è zero), su una venue che l'utente non può usare, e l'ultimo anno è negativo |
| Rispetto all'obiettivo (+1 % al giorno) | non raggiunto in nessuna lettura: 0,25–0,4 % al giorno nel caso più favorevole, circa zero in quello severo |

## 1. Perché questa scelta

Tempo disponibile: 80 minuti. Tutte le altre direzioni del programma sono chiuse (market making, F1, libri sottili,
liquidazioni, TradFi); questa era l'unica con una regola già scritta, un elenco eventi fissato da soli metadati e una
finestra mai guardata. Un colpo unico non ammette errori di codice: è il punto in cui un modello più forte serve di
più. Una teoria nuova scritta in 80 minuti sarebbe stata sottile; una misura pre-registrata no.

## 2. Regola, eventi, finestre (pre-registrati prima di ogni prezzo)

La pre-registrazione è `backend/crypto/annreact/rules.py::PREREG`, riga 1 del registro, commit `35ef594`, spinta sul
remoto **prima** di scaricare un prezzo della finestra di conferma. Nessun parametro nuovo rispetto a DIRECTION_3 §6.

- $t_0$ = `releaseDate` (ms); $s_0=\lfloor t_0/1000\rfloor\cdot1000$. Barre da 1 secondo etichettate dall'apertura, solo
  con scambi. Spot: klines `1s` dell'archivio; perpetual: massimo e minimo delle `aggTrades` del secondo.
- Entrata: prima barra con apertura in $[s_0+D,\,s_0+D+5)$ s, al **massimo**. Uscita: prima barra in
  $[s_0+X,\,s_0+X+5)$ s, al **minimo**. $G(D,X)=\ln(\text{uscita}/\text{entrata})$, lordo. Primaria $D=3$, $X=300$.
  Poiché $t_0-s_0$ vale in media 0,50 s, l'entrata primaria avviene **2–3 secondi dopo** l'istante di pubblicazione.
- Eventi: `docs/research/direction_3/confirmation_events_metadata.csv` (sha256 `a2e6fc50…19f67`, verificato dal codice
  a ogni lettura): FL 56 (spot), SL 30 (perpetual), AD 36 (perpetual), DL 94 (spot, lato corto).
- Statistica: media per evento; bootstrap a grappoli per giorno UTC, 2000 estrazioni, seme 20261116; limite inferiore
  unilaterale al 95 % = quantile 5 % delle medie bootstrap; MDE $=2{,}486\cdot$ES.
- **Cancello C1**: media $\ge+0{,}50\,\%$ **e** limite inferiore $>+0{,}10\,\%$ **e** media $>0$ in ciascuna famiglia
  primaria con almeno 20 eventi. Un colpo: `confirm` rifiuta se `C1.start` è già nel registro.
- Periodo riservato: nessun file dal 2026-08-01 è mai richiesto (controllo sul giorno prima di ogni richiesta, controllo
  sulle righe lette, `HoldoutViolation` mai catturata; test a riga sentinella). Nessun prezzo oltre $t_0+20$ minuti.

**Tagli dichiarati nella pre-registrazione** (per il tempo): non eseguiti il filtro H2 (fase 2), l'esecuzione su
Kraken G1 (fase 4), il registratore `annwatch` (fase 6), l'audit di un secondo modello (sostituito dai test).
AD e DL sono stati scaricati e sono riportati. Non calcolato: il buy-and-hold equipesato delle stesse monete
sull'intera finestra (la posizione dura cinque minuti; il confronto è con la cassa).

Dopo C1, con il tempo rimasto, il registratore `annwatch` è stato **scritto e provato con un server finto**
(`backend/crypto/annreact/annwatch.py`, `tests/test_crypto_annwatch.py`), ma **non eseguito** contro l'endpoint reale:
nessuna latenza è stata misurata in questa sessione.

## 3. Cancello E0 ed emendamento 1

Sugli eventi di esplorazione ($t_0<2023$-$12$-$20$) il codice nuovo ridà i numeri di
`quickcheck_futlaunch_seconds.json` a tutte le cifre: 92 eventi, media $0{,}00985783848441233$; 2023: 67 eventi,
$0{,}01076400620424481$. Il percorso intero di C1 (tabella per evento, bootstrap, cancello), fatto girare
sull'esplorazione prima del colpo, ridà anche l'intervallo $[0{,}00206;\,0{,}01773]$.

E0b (controllo del costruttore di barre dalle `aggTrades`, usato per i perpetual): su un evento di esplorazione le
barre costruite dalle `aggTrades` spot devono coincidere con le klines `1s`. Primo passaggio: 1099 barre contro 1098.
La barra in più era il secondo parziale al bordo iniziale della finestra ($t_0-180{,}774$ s): il taglio era fatto
sull'orario della stampa anziché sull'etichetta del secondo; massimo, minimo e chiusura identici sulle 1098 barre
comuni. **Emendamento 1** (registrato prima di `C1.start`): taglio per etichetta; eventi dei perpetual riscaricati;
E0b passa (1098 = 1098). Nessuna cella della regola legge barre prima di $s_0-60$ s.

Dati della conferma, controllati senza leggere un prezzo: 216 eventi su 216 con file, tutti con `.CHECKSUM`
verificato; orari normalizzati da `crypto.bulk` (microsecondi nello spot dal 2025); finestre entro
$[-180\text{ s},\,+1200\text{ s})$.

## 4. C1: il risultato

Cella primaria $G(3,300)$, FL ∪ SL: 85 eventi con esito su 86 (un evento FL senza barra d'uscita), 73 giorni.

| | eventi | media | mediana | positivi | IC 90 % | ES | MDE |
|---|---|---|---|---|---|---|---|
| **FL ∪ SL** | 85 | $+3{,}74\,\%$ | $-0{,}80\,\%$ | 47 % | $[+1{,}62;\,+5{,}87]$ | $1{,}28\,\%$ | $3{,}18\,\%$ |
| FL (spot) | 55 | $+3{,}39\,\%$ | $-0{,}80\,\%$ | 45 % | $[+1{,}06;\,+6{,}09]$ | $1{,}53\,\%$ | $3{,}80\,\%$ |
| SL (perpetual) | 30 | $+4{,}39\,\%$ | $-0{,}30\,\%$ | 50 % | $[+0{,}41;\,+8{,}57]$ | $2{,}48\,\%$ | $6{,}17\,\%$ |
| 2024 | 44 | $+2{,}26\,\%$ | $-1{,}14\,\%$ | 41 % | $[-0{,}16;\,+4{,}83]$ | $1{,}52\,\%$ | |
| 2025 | 28 | $+8{,}30\,\%$ | $+1{,}28\,\%$ | 61 % | $[+3{,}74;\,+12{,}59]$ | $2{,}70\,\%$ | |
| 2026 (solo SL) | 13 | $-1{,}06\,\%$ | $-2{,}31\,\%$ | 38 % | $[-3{,}70;\,+1{,}62]$ | $1{,}63\,\%$ | |
| senza i 5 giorni migliori | 75 | $+1{,}26\,\%$ | | | (i 5 giorni fanno il 70 % del totale) | | |

Le tre condizioni del cancello: media $3{,}74\,\%\ge0{,}50\,\%$ ✓; limite inferiore $1{,}62\,\%>0{,}10\,\%$ ✓; FL e SL
positive ✓. **C1 passa.** Per famiglia e anno: FL 2024 $+2{,}72\,\%$ (40), FL 2025 $+5{,}19\,\%$ (15), SL 2024
$-2{,}29\,\%$ (4), SL 2025 $+11{,}89\,\%$ (13), SL 2026 $-1{,}06\,\%$ (13).

**Curva del ritardo** (celle secondarie pre-registrate, FL ∪ SL, media e IC 90 %):

| entrata $D$ | uscita 60 s | uscita 300 s | uscita 900 s |
|---|---|---|---|
| 1 s | $+5{,}41$ $[+3{,}56;+7{,}39]$ | $+6{,}41$ $[+4{,}01;+8{,}82]$ | $+7{,}11$ $[+4{,}35;+10{,}11]$ |
| 2 s | $+3{,}74$ $[+2{,}20;+5{,}29]$ | $+4{,}74$ $[+2{,}61;+6{,}88]$ | $+5{,}43$ $[+2{,}94;+8{,}01]$ |
| **3 s** | $+2{,}75$ $[+1{,}15;+4{,}34]$ | $\mathbf{+3{,}74}$ $[+1{,}62;+5{,}87]$ | $+4{,}42$ $[+1{,}88;+7{,}08]$ |
| 5 s | $+2{,}04$ $[+0{,}56;+3{,}56]$ | $+3{,}04$ $[+1{,}00;+5{,}09]$ | $+3{,}69$ $[+1{,}26;+6{,}33]$ |
| 10 s | $+1{,}64$ $[+0{,}41;+2{,}83]$ | $+2{,}64$ $[+0{,}79;+4{,}47]$ | $+3{,}30$ $[+1{,}13;+5{,}71]$ |
| 30 s | $-0{,}23$ $[-0{,}93;+0{,}47]$ | $+0{,}76$ $[-0{,}51;+2{,}07]$ | $+1{,}43$ $[-0{,}31;+3{,}36]$ |

A 30 secondi nessuna cella è distinguibile da zero, come nell'esplorazione.

**Profilo descrittivo** (non pre-registrato; codice scritto prima del colpo): il prezzo è fermo fino a $s_0+1$ s; alla
fine del secondo $s_0+2$ è già a $+7{,}2\,\%$ in media; a 300 s a $+15{,}2\,\%$ (FL $+15{,}4\,\%$, SL $+14{,}2\,\%$;
$\ge2\,\%$ nell'85 % degli eventi, $\ge10\,\%$ nel 50 %). Nell'esplorazione 2020–2023 il salto medio era $+5{,}9\,\%$:
gli eventi 2024–2025 riguardano monete più piccole e reagiscono di più.

**Famiglie solo riportate** (prima occhiata, nessun valore confermativo):

- AD (airdrop / Launchpool, perpetual): $G(3,300)=-0{,}30\,\%$ $[-3{,}22;+2{,}60]$, 36 eventi; a 10 s $-4{,}18\,\%$
  $[-6{,}45;-1{,}92]$. Nulla da prendere dal lato lungo.
- DL (ritiri dal listino, **lato corto**, spot): $G(3,300)=+9{,}77\,\%$ $[+6{,}98;+12{,}21]$, mediana $+7{,}62\,\%$,
  86 % di positivi, 78 eventi con esito su 94 (12 senza barra d'entrata, 4 senza uscita) in **22 giorni**. La discesa è
  lenta (mediana $-1{,}8\,\%$ a 10 s, $-13{,}8\,\%$ a 300 s), quindi regge il ritardo: $G(30,300)=+6{,}56\,\%$
  $[+4{,}05;+8{,}64]$ (81 eventi, 23 giorni); per anno $+13{,}3\,\%$ / $+4{,}2\,\%$ / $+10{,}9\,\%$. Limiti: serve uno
  strumento vendibile allo scoperto su monete in via di ritiro (un solo evento su 94 ha un perpetual Kraken); i giorni
  indipendenti sono 22–23; è una prima occhiata su una famiglia mai guardata. È una pista, non un risultato.

## 5. G2: portafoglio su 1000 USDT ai prezzi di C1

Una posizione per volta (75 eventi eseguiti, 10 saltati perché una posizione era aperta), cassa a rendimento zero,
943 giorni di calendario. Crescita composta per giorno, IC 90 % dal bootstrap sui giorni:

| $f$ | costo di giro 0,10 % | 0,20 % | 0,80 % | drawdown massimo (0,20 %) |
|---|---|---|---|---|
| 0,5 | $+0{,}144\,\%$ | $+0{,}140\,\%$ $[+0{,}05;+0{,}25]$ | $+0{,}117\,\%$ | 15 % |
| 1 | $+0{,}259\,\%$ | $+0{,}251\,\%$ $[+0{,}08;+0{,}44]$ | $+0{,}204\,\%$ | 28 % |
| 2 | $+0{,}424\,\%$ | $+0{,}408\,\%$ $[+0{,}11;+0{,}75]$ | $+0{,}315\,\%$ | 50 % |

Cancello G2 (netto $\ge0{,}10\,\%$ al giorno a $f\le1$, costo 0,20 %): **passa** ($+0{,}25\,\%$; ES di Newey–West
$0{,}13\,\%$). Sono prezzi di Binance agli orari dell'exchange: non una venue su cui l'utente può operare.

## 6. Verifiche di deflazione (post hoc, dichiarate tali; non decidono nulla)

Un risultato quasi quattro volte quello in campione va attaccato prima di essere creduto. Tre verifiche, ognuna
registrata (`annreact.posthoc*`), tutte nella direzione di sgonfiare.

**(a) L'entrata precede la reazione del mercato?** Se a $s_0+3$ il mercato non si è ancora mosso, comprare lì vuol
dire essere più veloci dei programmi più veloci: irraggiungibile. Definisco l'inizio della reazione come la prima
barra da $s_0$ con massimo $\ge+2\,\%$ sul prezzo precedente. Inizio al secondo 0: 5 eventi; 1: 30; 2: 30; 3: 15; dopo: 5.
L'entrata pre-registrata cade **dopo** l'inizio in 65 eventi (media $+4{,}47\,\%$ $[+1{,}77;+7{,}20]$), nella stessa
barra in 16 ($+0{,}50\,\%$), **prima** in 4 soli (6 % del totale). Al momento dell'entrata il prezzo ha già fatto in
media $+11{,}5\,\%$. Un inseguitore che entra 1, 2 o 3 secondi dopo la prima reazione del mercato ottiene
$+3{,}21\,\%$ $[+1{,}04;+5{,}31]$, $+3{,}38\,\%$, $+3{,}24\,\%$. **Il risultato non dipende dall'arrivare prima degli
altri**: è una continuazione dopo il primo salto.

**(b) Il lato delle stampe.** Molti perpetual saltano a $+14{,}6$–$15{,}1\,\%$ nei primi secondi (limite di banda):
lì le stampe potrebbero essere vendite contro una coda di acquisti. Con i soli prezzi stampati da un taker
**compratore** all'entrata e **venditore** all'uscita, stessa scansione temporale di C1: $+3{,}58\,\%$
$[+1{,}39;+5{,}85]$ (81 eventi). **Il lato non è il problema.** Nei 5 secondi d'entrata i taker compratori scambiano
in mediana 102 000 USD (5° percentile 12 900 USD; 2 eventi sotto 10 000): 1000 USDT sono piccoli. All'uscita la
mediana è 9900 USD in 5 s, ma il 5° percentile è 24 USD: in qualche evento l'uscita a mercato non è garantita.

**(c) L'istante esatto dell'entrata.** La regola G1 di DIRECTION_3 (peggior stampa dal lato giusto in **5 secondi**,
$[t_0+3,\,t_0+8]$) è più severa di C1 (massimo del **primo** secondo scambiato):

| prezzo d'entrata | media | IC 90 % |
|---|---|---|
| primo secondo scambiato, lato giusto (≈ C1) | $+3{,}58\,\%$ | $[+1{,}39;+5{,}85]$ |
| peggiore di 1 s | $+3{,}62\,\%$ | $[+1{,}33;+5{,}97]$ |
| peggiore di 2 s | $+2{,}67\,\%$ | $[+0{,}40;+4{,}95]$ |
| peggiore di 3 s | $+2{,}16\,\%$ | $[+0{,}05;+4{,}34]$ |
| peggiore di 5 s | $+1{,}32\,\%$ | $[-0{,}71;+3{,}46]$ |
| regola G1 completa (anche uscita peggiore di 5 s, $t_0$ non arrotondato) | $+1{,}21\,\%$ | $[-0{,}76;+3{,}20]$ |

Con la regola G1: 2024 $-0{,}15\,\%$, 2025 $+5{,}52\,\%$ $[+1{,}77;+9{,}56]$, 2026 $-2{,}93\,\%$ $[-5{,}98;-0{,}09]$;
senza i 5 giorni migliori $-0{,}94\,\%$; a 30 s $-0{,}13\,\%$. **Ogni secondo di incertezza sull'istante d'entrata
costa circa mezzo punto**; con 5 secondi l'edge non è più distinguibile da zero. Riportato al portafoglio:
$75\times(1{,}2\,\%-0{,}2\,\%)/943\approx+0{,}08\,\%$ al giorno a $f=1$, non distinguibile da zero.

## 7. Quanto vale dopo la correzione per le molte prove, e che cosa può averlo gonfiato

**Molteplicità.** C1 è la sola prova confermativa di questa direzione e la seconda del programma (la prima,
liquidazioni, è fallita). Ipotesi, cella e soglie erano scelte su dati disgiunti (annunci prima del 2023-12-20), quindi
la stima non è distorta dalla selezione. Quota di medie bootstrap $\le0$: 1 su 2000; $t=2{,}92$ (p unilaterale normale
$\approx0{,}002$). Con Bonferroni su venti decisioni a cancello dell'intero programma resta $p\approx0{,}035$.
**L'affermazione "sui prezzi di Binance la media di $G(3,300)$ è positiva nel 2024–2026" regge la correzione.**

**Ciò che la correzione non copre** (difetti che possono averlo gonfiato rispetto a ciò che l'utente incasserebbe):

1. **Code pesanti.** Dieci eventi fanno il 96 % del totale; senza di essi la media è $+0{,}17\,\%$. Il bootstrap su 73
   giorni non vede gli eventi estremi che non sono capitati; il campione efficace è dell'ordine di dieci eventi.
2. **Secondi.** La cifra confermata vale per chi entra 2–3 s dopo `releaseDate`. Con 5 s di incertezza scende a
   $+1{,}3\,\%$ (non significativo), a 30 s è zero. Il tempo fra pubblicazione e visibilità per un programma al dettaglio
   **non è misurato** (unica misura nota: elenco pubblico servito da una cache con risposte vecchie fino a 44 s).
3. **Venue.** Sono prezzi di Binance, dove l'utente non può operare con API. Solo 8 degli 85 eventi avevano un
   perpetual Kraken (su quegli 8 la media ai prezzi di Binance è $-0{,}79\,\%$). La fase G1 non è stata eseguita.
4. **Deriva.** Il 2026 è negativo (13 eventi, tutti SL): $-1{,}06\,\%$ con la regola di C1, $-2{,}93\,\%$ con la regola
   G1 (intervallo sotto zero). La famiglia FL è esaurita (nessun evento nel 2026). Non si distingue l'affollamento dal
   rumore (MDE 4 %), ma l'ultima evidenza disponibile è contro.
5. **`releaseDate`.** Letto dall'elenco pubblico nel novembre 2026; che coincida con l'istante di visibilità è dedotto
   dai prezzi (reazione 1–3 s dopo), non da documentazione.
6. **Uscita.** In qualche evento i venditori a mercato nei 5 s d'uscita scambiano poche decine di dollari.

**Stima onesta in una riga.** Fatto statistico: $+3{,}7\,\%\pm1{,}3\,\%$ per evento ai prezzi peggiori del secondo,
entrata a 2–3 s. Per un esecutore con qualche secondo d'incertezza: $+1{,}2\,\%\pm1{,}2\,\%$, cioè non distinguibile da
zero, con l'ultimo anno negativo. Sul capitale: fra circa zero e $+0{,}25\,\%$ al giorno a $f=1$, con drawdown del 28 %;
l'obiettivo dell'1 % al giorno non è raggiunto in nessuna lettura.

## 8. Che cosa non è verificato

- La latenza con cui un programma dell'utente vede un annuncio (nessun canale misurato).
- I prezzi e la liquidità nei primi secondi su una venue utilizzabile (Kraken, Hyperliquid, OKX, Bybit per clienti SEE).
- Se la continuazione del 2025 esista ancora (2026 negativo su 13 eventi).
- La famiglia DL come strategia: prima occhiata, 22 giorni, strumento per vendere allo scoperto non individuato.
- Nessun audit di un secondo modello; i controlli sono i test (`tests/test_crypto_annreact.py`, 17 test;
  `tests/test_crypto_annwatch.py`, 5 test).
- `annwatch` non è mai stato eseguito contro l'endpoint reale: formato della risposta e intestazioni sono quelli
  osservati dalla sessione precedente (`docs/research/direction_3/announcements.py`), non riletti oggi.
- Il buy-and-hold equipesato delle stesse monete sull'intera finestra non è calcolato.
- Nulla dal 2026-08-01 è stato letto: la verifica finale non è stata toccata.

## 9. Che cosa fare dopo (con Opus o Sonnet)

In ordine; il primo passo decide se gli altri hanno senso.

1. **Misurare la latenza con `annwatch` (già scritto; lo avvia l'utente).** Interroga l'elenco pubblico degli annunci
   (una richiesta per catalogo ogni 2 s, `pageSize` ruotato da 1 a 50), annota l'orario locale in cui vede ogni
   annuncio nuovo, `releaseDate`, le intestazioni `age` e `x-cache`; nessun prezzo, nessun titolo salvato; si ferma
   dopo tre rifiuti consecutivi (403/418/429). Dal proprio computer, con l'orologio sincronizzato:
   `cd backend && python -m crypto.annreact.annwatch run`, poi `... annwatch summary`. Va tenuto acceso 4–8 settimane
   (servono almeno 20 annunci). Compito per Sonnet: aggiungere un secondo canale se disponibile (canale Telegram
   ufficiale, flusso annunci con chiave) e confrontare le due latenze. **Regola di decisione da scrivere prima:** se il 90° percentile
   della latenza supera 5 s la strada è chiusa come operazione al dettaglio (tabella §6c); se supera 30 s è chiusa
   senza appello (tabella §4).
2. **Copertura delle venue (Sonnet).** Per gli 86 eventi: su quale venue utilizzabile la moneta era quotata a $t_0$, e
   le stampe pubbliche di Kraken attorno a $t_0$ (fase G1 mai eseguita). Con 8 eventi l'esito atteso resta "non
   determinabile dalla storia".
3. **Verifica finale: non sul periodo riservato a breve.** Con 0,09 eventi al giorno e una deviazione standard
   dell'11,97 % per evento, per rivedere un effetto del 3,7 % con potenza 80 % servono circa
   $(2{,}486\cdot11{,}97/3{,}7)^2\approx65$ eventi: due anni di annunci. Il periodo dal 2026-08-01 a oggi ne contiene una
   decina. La verifica sensata è **in avanti, su carta**: `annwatch` più le stampe della venue scelta, regola congelata
   in `docs/crypto/annreact/FINAL_PROTOCOL.draft.json` (bozza, non eseguita), entrata al ritardo misurato.
4. **Pista DL (Opus, solo se esiste uno strumento per vendere allo scoperto).** La discesa dopo un annuncio di ritiro
   è lenta e regge 30 s di ritardo. Gli eventi 2024–2026 ora sono stati guardati: una conferma richiede eventi nuovi
   (in avanti) e una regola scritta prima. Prima domanda, a costo zero: su quale venue accessibile all'utente quelle
   monete si possono vendere allo scoperto.
5. **Che cosa non fare.** Nessuna variante su questa finestra (altri ritardi, altre uscite, filtri sul salto,
   famiglie promosse): ogni numero di §4–§6 è ormai stato visto. Non alzare $f$ per avvicinare l'1 %: a $f=2$ il
   drawdown è del 50 % su una lotteria di dieci eventi.

## 10. Riprodurre

```bash
cd backend
python -m crypto.annreact fetch explore      # eventi di esplorazione + evento E0b
python -m crypto.annreact equiv              # cancello E0 (scrive una riga nel registro)
python -m crypto.annreact fetch primary      # FL e SL; poi: fetch AD,DL
python -m crypto.annreact confirm            # C1: rifiuta, è a colpo unico (già nel registro)
python -m crypto.annreact report             # ristampa c1_confirm.json
python -m pytest tests/test_crypto_annreact.py tests/test_crypto_annwatch.py -q
python -m crypto.annreact.annwatch run       # registratore di latenza (sul computer dell'utente; nessun prezzo)
python -m crypto.annreact.annwatch summary
python -m research.registry verify ../docs/crypto/annreact/registry_annreact.jsonl
```

Dipendenze nel sandbox: `pip install scipy httpx pyarrow pytest`. I dati per evento stanno in
`backend/data/crypto/annreact/` (ignorata da git; riscaricabili dall'archivio, con `.CHECKSUM`). Registro: riga 1
pre-registrazione; 2 E0 (E0b fallito su una barra di bordo); 3 emendamento 1; 4 E0 (passa); 5–6 `C1.start` e `C1`
(confermative); 7 G2; 8–11 diagnosi post hoc. Nessuna cartella aggiunta a `quantdesk-data`.
