# Seconda direzione di ricerca: dare immediatezza al flusso forzato, non al flusso informato

Data: 2026-11-14. Ramo `research/direction-2`. Sessione di sola scelta: nessun ordine, nessuna chiave, nessuna
modifica a `backend/agent/`, a `backend/crypto/thinbook/`, ai protocolli congelati o a `quantdesk-data`. Ogni numero di
mercato viene da dati reali precedenti al 2026-08-01; script, uscite e registro sono in `docs/research/direction_2/`.

> **Esito della sessione successiva (2026-11-14, `docs/crypto/FORCED_FLOW.md`):** il test confermativo C1 su dati mai guardati **fallisce** (media per barra-evento $-0{,}04\,\%$, IC 90 % $[-0{,}92;+0{,}79]$, 87 barre-evento): A′ è chiusa.

## 0. Decisione in breve

1. **La lezione delle tre direzioni chiuse** (C1, F1, libri sottili di Kraken): ogni volta il reddito lordo era il
   prezzo di un servizio venduto in un mercato competitivo (immediatezza contro controparti informate, assicurazione
   contro una discesa attesa), e il netto era zero (§1.1). La via d'uscita che non richiede vantaggi che 1000 USDT
   non hanno è una **controparte non informata per costruzione**: il **flusso forzato** (liquidazioni, richiami di
   margine), il cui impatto di prezzo è transitorio (Grossman–Miller).
2. **Identificatore pubblico e causale:** su un perpetual, un grande movimento accompagnato da un **crollo
   dell'open interest** è fatto di posizioni chiuse (deleveraging, liquidazioni); uno accompagnato da un **aumento**
   è fatto di posizioni nuove (§4.2). Previsione: i primi rientrano, i secondi proseguono.
3. **Verifica V1, pre-registrata, Binance USDⓈ-M, 40 perpetual liquidi quotati anche su Kraken, 2022–2024**
   (§4.3). Il meccanismo **c'è**: nella cella primaria il rientro dopo i movimenti "forzati" supera quello dopo i
   movimenti "speculativi" di $+0{,}090\,\%$ (IC 90 % $[+0{,}026;+0{,}156]$; F > S in **64 celle su 64**, il gruppo
   speculativo prosegue in 61 su 64; stabile nei tre anni). **Ma è piccolo:** $+0{,}057\,\%$ per evento, contro un
   giro da taker che costa 0,1–0,3 %. Per la regola dichiarata prima (K1) la forma pre-registrata ("ogni movimento
   da 4σ, rientro in un'ora") **non è tradabile**, ed è respinta.
4. **Diagnosi *post hoc*** (dichiarata e registrata come tale, §4.4): l'effetto è tutto nei **crolli grandi**. Dopo
   un ribasso di almeno il 4 % in 15 minuti con open interest in caduta, entrando 5 minuti dopo e uscendo dopo 4 ore,
   il rientro vale $+0{,}90\,\%$ per cascata (media per barra-evento, $t=3{,}4$; $+0{,}54\,\%$ togliendo i 5 giorni
   migliori), su 0,27 cascate al giorno; entrando alla chiusura della barra $+1{,}29\,\%$ ($t=5{,}0$). I rialzi
   forzati (squeeze dei corti) non rientrano.
5. **Scelta: A′ — "comprare i crolli da liquidazione" sui perpetual liquidi, eseguendo da taker su Kraken
   Futures.** Poiché la forma ristretta è nata *dopo* aver visto i dati, la sessione successiva comincia con un
   **test confermativo su dati mai guardati** (Binance 2021-06 → 2021-12 e 2025-01 → 2026-07, protocollo congelato
   prima di scaricarli): se non conferma, la direzione è chiusa senza ulteriori varianti (§6).
6. **Onestà sul bersaglio** (§3.1). Anche con i numeri *in campione*, a leva di Kelly piena la crescita è
   $0{,}2$–$0{,}6\,\%$ al giorno con oscillazioni del capitale del 10–20 % per cascata; l'1 % richiede che la
   frequenza delle cascate utili si moltiplichi allargando l'universo (da misurare). Stime soggettive: 35–45 % che
   il test confermativo passi, 15–20 % di un netto $\ge0{,}1\,\%$ al giorno dopo l'esecuzione reale su Kraken,
   $\le3\,\%$ di arrivare all'1 %. La scelgo perché è l'unica candidata con un meccanismo **verificato su dati
   reali** che non è il prezzo di un servizio, con lordo per evento **molto** superiore al costo nelle cascate
   grandi, eseguibile su una venue regolamentata, e chiudibile in un'ora.

## 1. Che cosa insegnano le tre direzioni chiuse, e che cosa cercare

### 1.1 La lezione

| Direzione | Reddito lordo trovato | Che cosa lo ha annullato | Fonte |
|---|---|---|---|
| C1 — market making passivo su SKLUSDT | mezza forchetta | selezione avversa (markout $-3{,}5$/$-5$ bp contro una forchetta pari alla commissione) | `C1_THEORY.md`, `CRYPTO_PLAN.md` §8 |
| F1 — long sul perpetual dopo funding estremo negativo | carry $+0{,}49$…$+2{,}80\,\%$ in 24 h | il prezzo scende quasi uno a uno con il carry (pendenza $\approx-1$): carry **prezzato** | `DIRECTION.md` §2.3 |
| Libri sottili di Kraken, funding incassato quotando e coprendo | funding $+0{,}59\,\%$ per giro | selezione avversa $-0{,}50\,\%$ + copertura $-0{,}19\,\%$: netto $+0{,}03\,\%$ $[-0{,}07;+0{,}15]$ negli stati ordinari | `THINBOOK.md` §5.4 |

In tutti e tre i casi il reddito era **il prezzo di un servizio** (immediatezza, assicurazione contro una discesa
attesa) che la strategia vendeva in un mercato dove altri lo vendono già: in equilibrio competitivo il prezzo del
servizio eguaglia il suo costo atteso, e il netto è zero. `CEILING_THEORY.md` lo dice in forma generale (senza
informazione, $g=g_0-cT$); `THINBOOK.md` §8.4 lo dice in una riga: per superare lo zero servono un vantaggio di costo,
un vantaggio d'informazione, o un'anomalia di regole.

Un quarto caso è aperto e non è una delle tre vie: **la controparte non informata per costruzione**. La selezione
avversa esiste perché chi colpisce una quotazione sa qualcosa; il carry di F1 era prezzato perché i corti pagavano per
una discesa che si realizzava. Se invece chi vende lo fa **perché deve** (liquidazione, richiamo di margine, chiusura
forzata), il suo ordine non porta informazione sul valore, e la parte del movimento di prezzo che produce è un
**impatto transitorio**, non una revisione del valore. Fornire immediatezza a quel flusso è remunerato come
assunzione di rischio d'inventario (Grossman–Miller), non come compenso di una perdita informativa. Il premio sale
proprio quando i fornitori d'immediatezza scarseggiano: nelle spirali di margine (Brunnermeier–Pedersen) gli stessi
market maker sono vincolati.

### 1.2 Criteri di scelta (fissati prima di valutare le direzioni)

| # | Criterio | Perché |
|---|---|---|
| K-a | lordo per evento **molto** maggiore del costo di un giro da taker (0,1–0,3 %) | in C1 e THINBOOK lordo e costi erano dello stesso ordine: ogni errore di modello decideva il segno |
| K-b | controparte non informata per costruzione, riconoscibile con un dato **pubblico e causale** | è l'unica via d'uscita dalla lezione del §1.1 che non richiede un vantaggio che 1000 USDT non hanno |
| K-c | frequenza × capacità compatibili con 10 USD al giorno su 1000 USDT (§3) | il bersaglio in dollari è piccolo: conta il rendimento per dollaro, non la scala |
| K-d | misurabile su dati reali precedenti al 2026-08-01, con **anni** di storia | potenza statistica; il periodo riservato resta intatto |
| K-e | eseguibile da un residente italiano su una venue regolamentata (Kraken Futures), con l'eventuale copertura su Hyperliquid | vincolo dell'utente |
| K-f | non è una variante diretta della direzione chiusa (liquidità sui perpetual sottili di Kraken, funding) | vincolo dell'utente |
| K-g | si può chiudere presto con un cancello semplice | le sessioni costano; THINBOOK ha richiesto 5 ore per un "no" |

## 2. Accessi e dati (verificati oggi)

### 2.1 Accessi

Restano validi i fatti di `DIRECTION.md` §2.1 (fonti secondarie, da confermare sul conto): Binance non è una venue
operativa per un residente italiano; Kraken offre perpetual regolamentati MiFID ai clienti al dettaglio SEE (maker
0,02 %, taker 0,05 %, leva fino a 10x, rischio ESMA 2:1 aperto); Hyperliquid è accettata come venue di copertura.
Fatto nuovo di questa sessione:

| Fatto | Fonte | Grado |
|---|---|---|
| **Polymarket e Kalshi sono nella lista nera ADM** dei siti di gioco non autorizzati (provvedimento n. 427985 del 10 luglio 2026, oscuramento dal 27 luglio 2026); il TAR del Lazio ha respinto la sospensiva; un primo oscuramento risaliva a fine 2025 | [Il Sole 24 Ore](https://en.ilsole24ore.com/art/online-game-from-27-july-polymarket-will-no-longer-be-accessible-in-italia-AJdNZLT), [Punto Informatico](https://www.punto-informatico.it/italia-blocca-kalshi-polymarket/), [Milano Finanza](https://www.milanofinanza.it/news/polymarket-il-tar-del-lazio-respinge-il-ricorso-d-urgenza-il-sito-resta-oscurato-in-italia-202608051324451066), [SBC News](https://sbcnews.co.uk/sportsbook/2026/07/10/polymarket-blocked-in-italy/) | più testate concordi; provvedimento non letto |

I mercati di previsione, che per struttura (controparti al dettaglio, vincoli logici fra contratti, convergenza
certa alla risoluzione, commissioni nulle) sarebbero stati il candidato più naturale dopo THINBOOK, sono quindi
**esclusi per accesso**, non per merito.

### 2.2 Sorgenti raggiungibili dal sandbox (provate oggi)

| Sorgente | Che cosa dà | Storia | Limite |
|---|---|---|---|
| `data.binance.vision`, `futures/um/daily/metrics/<S>/` | **open interest a 5 minuti** (in monete e in USD), rapporti long/short, rapporto di volume taker | almeno dal 2021-06 | Binance è solo una sorgente di misura, non una venue operativa |
| `data.binance.vision`, klines 1 m / 5 m, `aggTrades` | prezzi e stampe aggregate al millisecondo | 2020 → 2026-07 | idem |
| Kraken Futures, `GET /api/charts/v1/analytics/<S>/{open-interest, liquidation-volume, aggressor-differential, long-short-ratio}?since=&to=&interval=300` | **open interest a 5 minuti (apertura, massimo, minimo, chiusura) e volume delle liquidazioni a 5 minuti della venue di esecuzione** | righe presenti già nel 2022 (PF_XBTUSD, PF_SOLUSD); il filtro `to` è rispettato | **verificato su un giorno** (§4.2): liquidazioni = somma delle quantità in monete delle stampe `Liquidation` + `PartialLiquidation`, secchiello etichettato dall'apertura; apertura dell'open interest = chiusura del secchiello precedente nel 100 % dei casi |
| Kraken Futures, `GET /api/charts/v1/{trade,mark,spot}/<S>/1m` | candele a 1 minuto di scambi, mark e indice | presenti nel 2022 per PF_SOLUSD | 2000 candele per chiamata |
| Kraken Futures, `GET /api/history/v3/market/<S>/executions` | ogni stampa pubblica, con tipo d'ordine del taker (`Liquidation` compreso) | stampe presenti nel 2023 e nel 2024 per PF_SOLUSD | paginazione; volumi grandi sui simboli liquidi |
| Binance, `bapi/composite/v1/public/cms/article/list/query` | annunci con orario al millisecondo: 2294 di quotazione, 446 di ritiro | data del primo annuncio non verificata | nessun filtro di data: tagliare alla lettura |
| Coinbase Exchange, OKX, Bitvavo, Deribit, Upbit (`market/all`) | API pubbliche | — | non esplorate oltre la raggiungibilità |
| Yahoo Finance (429), Stooq (irraggiungibile), avvisi Upbit (403), Hyperliquid oltre 5000 barre | — | — | Hyperliquid: la microstruttura della finestra pre-agosto non è più recuperabile |

## 3. Aritmetica del bersaglio per una strategia a eventi

L'obiettivo è $+1\,\%$ al giorno composto ($g^\dagger=\ln1{,}01=0{,}00995$ nat), cioè **10 USD al giorno** sul capitale
iniziale. Per una strategia che apre una posizione solo in occasione di eventi rari, con nozionale $L_e W$ per evento
($L_e$ = leva per evento), rendimento netto atteso $e$ per evento (frazione del nozionale) e $N$ eventi al giorno
utilizzabili,
$$\mathbb E[\text{rendimento giornaliero}]\;=\;N\,L_e\,e ,\qquad N\,L_e\,e\;\ge\;1\,\% .$$

| netto per evento $e$ | eventi utili al giorno $N$ | leva per evento $L_e$ necessaria |
|---|---|---|
| 0,50 % | 2 | 1,0 |
| 0,30 % | 2 | 1,7 |
| 0,30 % | 1 | 3,3 |
| 0,10 % | 3 | 3,3 |
| 0,10 % | 1 | 10 (oltre la leva retail prudente) |

Tre osservazioni.

1. **I segnali concentrati sono l'unico caso in cui il tetto con costi non chiude la porta.** `CEILING_THEORY.md`
   Cor. 5.5: se l'informazione è concentrata in eventi di frequenza $q$ per periodo, la crescita è limitata da
   $n_hI_h(1-c\sqrt{q/(2v_hI_h)})^+$: a parità d'informazione, più gli eventi sono rari e grandi, meno il costo morde.
   Le strategie previsionali continue su barre orarie hanno Sharpe 1–2 (`DIRECTION.md` §1) e sono escluse per
   aritmetica; una strategia a eventi con lordo di diversi decimi di punto per evento non lo è.
2. **La capacità non è il problema.** Su un perpetual liquido di Kraken un ordine taker da 1000–3000 USD non sposta il
   prezzo di più di qualche punto base in condizioni normali; in una cascata di liquidazioni il costo d'esecuzione
   sale, ed è esattamente ciò che la sessione successiva deve misurare sulle stampe reali.
3. **Il rischio è nella coda sinistra.** Comprare durante una cascata che non si arresta (LUNA, FTX) costa più di
   molti eventi buoni. L'aritmetica sopra vale solo con una regola d'uscita e un tetto di esposizione per evento e
   per giorno dichiarati prima.

### 3.1 La stessa aritmetica con i numeri della diagnosi (in campione, quindi un tetto ottimistico)

Sia $R$ il rientro per **barra-evento** (una cascata che colpisce più monete nella stessa barra conta una volta, con
peso uguale fra le monete), con media lorda $m$ e deviazione $\sigma$, $c$ il costo di un giro, $\nu$ il numero di
barre-evento al giorno. Investendo una frazione $f$ del capitale (leva per cascata) la crescita logaritmica per
barra è $\approx f(m-c)-\tfrac12f^2\sigma^2$, massima in $f^*=(m-c)/\sigma^2$ dove vale $(m-c)^2/(2\sigma^2)$; al
giorno, $\nu$ volte tanto. Con i numeri del §4.4 (crolli $\ge4\,\%$ in 15 minuti, classe F, uscita a 4 ore,
$\nu=0{,}267$):

| entrata | $m$ | $\sigma$ | $c$ | $f^*$ | crescita a Kelly pieno | a mezzo Kelly | $\nu$ necessario per l'1 % (Kelly pieno) |
|---|---|---|---|---|---|---|---|
| 5 minuti dopo ($d=1$) | 0,90 % | 4,8 % | 0,30 % | 2,6 | **0,21 %/giorno** | 0,15 % | 1,3 (cinque volte l'osservato) |
| 5 minuti dopo ($d=1$) | 0,90 % | 4,8 % | 0,10 % | 3,4 | 0,37 %/giorno | 0,27 % | 0,7 |
| alla chiusura della barra ($d=0$) | 1,29 % | 4,6 % | 0,30 % | 4,6 | 0,61 %/giorno | 0,46 % | 0,44 |
| alla chiusura della barra ($d=0$) | 1,29 % | 4,6 % | 0,10 % | 5,5 | 0,88 %/giorno | 0,66 % | 0,30 |
| $d=1$, senza i 5 giorni migliori | 0,54 % | 4,8 % | 0,30 % | 1,0 | 0,03 %/giorno | 0,02 % | 8 |

Tre letture. (i) È la prima candidata del progetto il cui tetto in campione è dello stesso ordine del bersaglio,
non dieci volte sotto (F1: 0,14 % al giorno *a costo zero*). (ii) Il tetto dipende per un fattore 2–3 dalla
**velocità d'entrata** e dal **costo nelle cascate**, le due grandezze che solo le stampe reali di Kraken possono
misurare. (iii) La forma gaussiana sopravvaluta Kelly: la cascata peggiore vale $-18{,}5\,\%$ per unità di nozionale,
cioè quasi metà del capitale a $f=2{,}6$; servono un tetto d'esposizione e una regola d'arresto, e la crescita
realistica sta più vicino alla colonna "mezzo Kelly". La quinta riga ricorda che tutto è in campione e concentrato:
il test confermativo può ridurre questi numeri di molto.

## 4. La direzione scelta: ipotesi, identificazione, verifica rapida

### 4.1 Modello minimo

Su un intervallo di 5 minuti indicizzato da $t$, sia $x_t=u_t+f_t$ il flusso taker netto (acquisti meno vendite), con
$u_t$ flusso **informato o speculativo** e $f_t$ flusso **forzato** (liquidazioni, stop, richiami di margine). Il
prezzo è $p_t=v_t+s_t$, con $v$ valore efficiente (martingala) e $s$ componente transitoria (pressione d'inventario):
$$\Delta v_t=\lambda_u u_t+\varepsilon_t,\qquad s_t=\rho\,s_{t-1}+\lambda_f f_t,\qquad \rho=e^{-\kappa\cdot5\,\mathrm{min}}\in(0,1).$$
Per un'entrata da taker $d$ barre dopo l'evento e un'uscita $h$ barre dopo l'entrata, con $s_{t-1}\approx0$,
$$\mathbb E\big[-\operatorname{sign}(r_t)\,(p_{t+d+h}-p_{t+d})\,\big|\,\mathcal F_t\big]\;=\;\rho^{d}(1-\rho^{h})\,\operatorname{sign}(r_t)\,\lambda_f f_t ,$$
che vale $\rho^{d}(1-\rho^{h})\lambda_f\lvert f_t\rvert>0$ quando il flusso forzato spinge nel verso del movimento,
mentre la componente informata non rientra. Il reddito atteso di chi compra (vende) dopo un crollo (un'impennata) è
quindi la **parte transitoria ancora presente al momento dell'entrata** che si dissolve entro l'uscita, meno il costo.
Il modello è la versione a due tipi di flusso di Grossman–Miller; Campbell–Grossman–Wang (1993) e
Llorente–Michaely–Saar–Wang (2002) ne hanno misurato la firma sulle azioni (i movimenti accompagnati da volume non
informativo rientrano, quelli speculativi proseguono) usando il **volume** come proxy, che però non distingue chi apre
da chi chiude.

### 4.2 Perché l'open interest identifica (in parte) il tipo di flusso

Su un perpetual ogni contratto scambiato fra un compratore e un venditore cambia l'open interest di $+q$ se entrambi
aprono, di $-q$ se entrambi chiudono, di $0$ se uno apre e l'altro chiude. Una liquidazione **chiude** sempre la
posizione del liquidato. Dunque, in un intervallo dominato da vendite aggressive:

- $\Delta OI\ll0$ richiede che i venditori aggressivi stiano **chiudendo** posizioni lunghe (e che una parte della
  controparte passiva stia chiudendo posizioni corte): è la firma del deleveraging forzato;
- $\Delta OI\gg0$ richiede che i venditori aggressivi stiano **aprendo** posizioni corte: è la firma di una
  scommessa nuova, più probabilmente informata.

L'identificazione è parziale (un venditore che chiude contro un compratore che apre lascia $\Delta OI=0$), ma la
direzione dell'errore è nota: la classe "forzata" ($\Delta OI\ll0$) è contaminata da chiusure volontarie, la classe
"speculativa" ($\Delta OI\gg0$) lo è poco. **Previsione falsificabile:** a parità di ampiezza del movimento,
$\mathbb E[R\mid\Delta OI\ll0]>\mathbb E[R\mid\Delta OI\gg0]$, con $R$ il rendimento di rientro. Se la differenza è
nulla, il meccanismo non è sostenuto dai dati e la direzione non ha un motivo per battere la lezione del §1.1.

**Verificato oggi su Kraken** (`direction_2/outputs/kraken_liq_units_PF_SOLUSD_2026-07-01.txt`, nessun rendimento
letto): il campo `liquidation-volume` delle `analytics` di Kraken a 5 minuti è **esattamente** la somma delle
quantità (in monete) delle stampe con taker `Liquidation` o `PartialLiquidation`, con il secchiello etichettato dalla
sua **apertura** (289 secchielli su 289 coincidono, 41 su 41 fra i non nulli; con l'etichetta alla chiusura 0 su 41).
Quindi il valore con orario $T$ si conosce solo in $T+5$ minuti. Lo stesso giorno, su PF_SOLUSD, le liquidazioni
valgono 83 mila USD contro 75,6 milioni scambiati (0,11 %): **il flusso forzato di Kraken è piccolo**; le cascate che
muovono il prezzo globale avvengono soprattutto altrove, e Kraken le riceve attraverso l'indice. Per la decisione in
tempo reale l'identificatore naturale è quindi l'open interest delle venue dove il flusso forzato nasce (Binance,
Bybit, Hyperliquid: dati pubblici in tempo reale), e Kraken è la venue d'esecuzione.

### 4.3 Verifica rapida V1 (Binance USDⓈ-M, 2022–2024): il meccanismo c'è, ma è piccolo

Script `direction_2/quickcheck_forced_flow.py`, uscita `quickcheck_forced_flow.json`, registro
`direction_2/registry_direction2.jsonl` (catena di hash; riga 1 = pre-registrazione, pubblicata con il commit
`3b48ab7` **prima** di scaricare un solo prezzo; riga 2 = risultati). Tutte le celle, le soglie e le due regole di
decisione sono nell'intestazione dello script.

*Disegno.* 40 perpetual USDT di Binance (i più liquidi del 2022–2024 fra quelli con un perpetual cripto
`PF_<BASE>USD` su Kraken: `outputs/universe_rank_discovery.csv`), barre di 5 minuti, $2022$-$01$-$01\le t<2025$-$01$-$01$
(dentro il periodo discovery di `explore_v1`; il 2025–2026 non è stato toccato). Evento: $\lvert z_t\rvert\ge Z$ con
$z_t=r_t/\hat\sigma_t$ ($\hat\sigma$ sulle 288 barre precedenti), declustering di un'ora per simbolo. Classe dal
$\Delta OI$ della stessa barra, standardizzato sulle 288 barre precedenti: **F** (forzata) $z_{OI}\le-2$, **S**
(speculativa) $z_{OI}\ge+2$, **N** il resto; variante assoluta $\pm1\,\%$. Rientro
$R=-\operatorname{sign}(r_t)(C_{t+d+h}/C_{t+d}-1)$, lordo, ai prezzi di chiusura. Cella primaria: $Z=4$, evento a
5 minuti, classe standardizzata, $d=1$ (entrata 5 minuti dopo), $h=12$ (uscita dopo un'ora). Intervalli: bootstrap
a grappoli per giorno UTC, 2000 estrazioni, seme 20261114. Regole: **K1** — se il rientro medio di F nella cella
primaria è $\le0{,}30\,\%$ la direzione non è scelta come "taker dopo il flusso forzato"; **K2** — se l'IC 90 % di
F − S contiene lo zero il meccanismo non è sostenuto.

*Cella primaria* (percento del nozionale):

| classe | eventi | rientro medio [IC 90 %] | mediana | quota positiva | prosecuzione nella barra di ritardo |
|---|---|---|---|---|---|
| F ($\Delta OI\ll0$) | 17 806 | **+0,057** [−0,005; +0,119] | +0,130 | 56,1 % | +0,004 |
| N | 23 914 | +0,018 | +0,094 | 54,2 % | −0,053 |
| S ($\Delta OI\gg0$) | 9 260 | −0,032 [−0,081; +0,016] | +0,117 | 54,7 % | +0,054 |
| **F − S** | | **+0,090 [+0,026; +0,156]** | | | |

**Esito delle regole: K1 fallisce** ($0{,}057<0{,}30$): eseguita da taker, la forma pre-registrata perde; il libro di
tutti gli eventi F, un'unità di nozionale per barra-evento, perde lo $0{,}47\,\%$ al giorno già a un costo di giro
dello $0{,}10\,\%$. **K2 passa**: la divisione per open interest distingue due popolazioni.

*La famiglia intera* (64 celle: $Z\in\{4,6\}$ × finestra 5/15 minuti × classe standardizzata/assoluta ×
$d\in\{0,1\}$ × $h\in\{5\,\mathrm{min},15\,\mathrm{min},1\,\mathrm h,4\,\mathrm h\}$; tabella completa nel JSON):

- F > S in **64 celle su 64**; F ha media positiva in 61, S in 3: dopo un movimento con open interest in aumento il
  prezzo, in media, **prosegue**. È la previsione del §4.2 in entrambe le metà.
- L'IC 90 % di F − S esclude lo zero in 12 delle 16 celle in cui è calcolato; le 4 eccezioni sono le celle con
  $Z=6$, $d=1$ (le meno numerose).
- Il rientro di F cresce con l'ampiezza dell'evento e con l'orizzonte; supera lo $0{,}30\,\%$ in 9 celle, tutte con
  $Z=6$, quasi tutte sulla finestra di 15 minuti (massimo $+0{,}65\,\%$: $Z=6$, 15 minuti, classe assoluta, $d=0$, 4 ore).
- Stabile negli anni (F primaria: $+0{,}062$, $+0{,}052$, $+0{,}061\,\%$ nel 2022, 2023, 2024).
- **Asimmetria:** nella cella primaria F rende $+0{,}112\,\%$ sui ribassi (12 886 eventi) e $-0{,}085\,\%$ sui rialzi
  (4920): rientrano le **liquidazioni dei lunghi**, non gli *squeeze* dei corti, coerente con una leva di mercato
  sbilanciata sul lato lungo.

*Allineamento dell'open interest* (controllo dichiarato; la prima versione restituiva NaN per gli infiniti di
$\Delta OI$ ed è stata corretta nella diagnosi): la correlazione fra $\lvert r_t\rvert$ e $\lvert\Delta OI_{t+k}\rvert$ è massima a
$k=0$ (0,30–0,47 su BTC, ETH, SOL, DOGE, LINK) e **simmetrica** a $k=\pm1$ (0,18–0,28). Se la riga con orario $T$
misurasse l'open interest di $T+5$ minuti il massimo starebbe a $k=-1$: il dato è coerente con un open interest
fotografato alla chiusura della barra. Non è una prova a livello di secondi (§8).

### 4.4 Diagnosi *post hoc*: l'effetto sta nei crolli grandi

Scritta e calcolata **dopo** aver letto la V1, dichiarata come tale e registrata (righe 3 e 4 del registro;
`diagnosis_v1_posthoc.py`, `posthoc_power.py`); non sposta K1 né K2. Stessi eventi ($Z=4$), classe standardizzata,
divisi per ampiezza assoluta del movimento.

*Ribassi, classe F, finestra di 15 minuti* (percento; media per evento salvo l'ultima colonna):

| ribasso in 15 min | eventi | barre-evento al giorno | $d=0$, 4 h | $d=1$, 1 h | $d=1$, 4 h | mediana $d=1$, 4 h | media per barra-evento $d=1$, 4 h |
|---|---|---|---|---|---|---|---|
| 1–2 % | 4273 | 1,46 | −0,020 | +0,047 | +0,050 | +0,239 | +0,037 |
| 2–4 % | 3758 | 1,08 | +0,167 | +0,180 | +0,232 | +0,398 | +0,066 ($t=0{,}65$) |
| **≥ 4 %** | **942** | **0,267** | **+1,819** | +0,531 | **+1,220** | +0,897 | **+0,898** ($t=3{,}4$) |
| ≥ 4 %, classe S (confronto) | 162 | 0,10 | +0,683 | +0,674 | +1,071 | +1,101 | +0,449 |

*La cella ≥ 4 %, classe F, a livello di barra-evento* (293 barre in 203 giorni, in media 3,2 monete per barra:
sono cascate di mercato):

| | $d=1$, 4 h | $d=0$, 4 h | $d=1$, 1 h |
|---|---|---|---|
| media per barra-evento | +0,90 % | +1,29 % | +0,57 % |
| deviazione standard | 4,8 % | 4,6 % | 3,3 % |
| errore standard (grappoli per giorno) | 0,27 % ($t=3{,}4$) | 0,26 % ($t=5{,}0$) | 0,22 % ($t=2{,}6$) |
| quantile 5 % / minimo | −5,9 % / −18,5 % | −5,7 % / −17,7 % | −4,4 % / −11,1 % |
| quota del totale fatta dai 5 giorni migliori | 42 % | 25 % | 66 % |
| media senza i 5 giorni migliori | +0,54 % | +0,99 % | +0,21 % |
| per anno (media per evento, 2022 / 2023 / 2024) | +0,35 / +1,53 / +1,95 | — | — |
| MDE su 577 giorni nuovi (unilaterale 5 %, potenza 80 %) | 0,91 % | 0,89 % | 0,74 % |

Lettura, con le cautele che una selezione *post hoc* impone.

1. **La parte grande dell'effetto è nei crolli $\ge4\,\%$ in 15 minuti**, cioè nelle cascate di liquidazione vere.
   Sotto il 4 % l'effetto per barra-evento è indistinguibile da zero. Fra i crolli grandi l'85 % è comunque in classe
   F; la classe S, rara (162 eventi) e rumorosissima ($-3{,}7\,\%$ nel 2023), rientra anch'essa in media: **per i crolli
   più grandi l'informazione sta soprattutto nell'ampiezza**, e la divisione per open interest discrimina meglio sui
   movimenti medi. La regola della sessione successiva tiene entrambe le condizioni.
2. **Il primo quarto d'ora conta:** entrare alla chiusura della barra ($d=0$) invece di 5 minuti dopo vale $+0{,}4$
   punti per cascata e rende il risultato meno dipendente da pochi giorni. Richiede però che l'open interest sia noto
   alla chiusura della barra (G0 del §6).
3. **Selezione e concentrazione.** La cella è stata scelta fra circa 40 × 4 numeri guardati: il vincitore di una
   selezione è distorto verso l'alto. Il 42 % del totale viene da 5 giorni (fine 2022, fine 2023, inizio 2024); il
   2022, anno di LUNA e FTX, è il più debole. Con la potenza disponibile (MDE ≈ 0,9 % su 577 giorni nuovi) un effetto
   vero della metà di quello stimato **sarebbe mancato** due volte su tre: il test confermativo va disegnato per
   massimizzare i dati nuovi (§6, fase 2).

## 5. Direzioni considerate

Giudicate con i criteri K-a…K-g del §1.2. "Lezione §1.1" vuol dire: il reddito lordo è, per costruzione, il prezzo di
un servizio venduto in un mercato competitivo.

| # | Direzione | Esito | Motivo principale |
|---|---|---|---|
| A | Flusso forzato, forma pre-registrata: entrare contro ogni movimento da 4σ a 5 minuti quando l'open interest crolla, uscita dopo un'ora | **respinta** (K1) | il meccanismo c'è (K2 passa, F > S in 64 celle su 64) ma vale $+0{,}057\,\%$ per evento contro 0,1–0,3 % di costo (§4.3) |
| **A′** | **Flusso forzato, forma ristretta: comprare i crolli da liquidazione ($\ge4\,\%$ in 15 minuti con open interest in caduta) sui perpetual liquidi, da taker su Kraken, uscita a orizzonte fisso** | **scelta** (§4.4, §6), da confermare su dati nuovi prima di tutto | K-a: $+0{,}9$/$+1{,}3\,\%$ per cascata contro 0,1–0,3 % (in campione); K-b: meccanismo verificato; K-d: storia 2021–2026; K-e: Kraken regolamentata; K-f: nessun libro sottile, nessun funding, nessuna quotazione passiva; K-g: un test confermativo da un'ora |
| B | Annunci di quotazione e ritiro (Binance, Upbit, Coinbase): attenzione e flussi lenti dopo l'annuncio | seconda scelta, rinviata | dati raggiungibili (2294 + 446 annunci con orario al ms); ma i primi secondi sono una gara di velocità persa in partenza, la versione "contro il rialzo" passa per perpetual il cui funding prezza la discesa (lezione F1), e il token spesso non è quotato sulla venue operativa. I ritiri sono un caso particolare di A (vendite forzate) e vi rientrano |
| C | Mercati di previsione (Polymarket, Kalshi): favoriti sottoprezzati, vincoli logici fra contratti, premi di liquidità | **esclusa per accesso** | oscurati dall'ADM dal 2026-07-27 (§2.1) |
| D | Perpetual su azioni fuori orario (xStocks di Kraken, X-Perps di OKX): convergenza alla riapertura del mercato di riferimento | rinviata | meccanismo pulito (convergenza certa), ma storia corta: su Kraken 3 strumenti dal 2025-12-17 e 7 dal 2026-02-06, su OKX dal 2026-03-30, cioè 20–30 fine settimana prima del 2026-08-01; frequenza al più giornaliera. Buon candidato per i registratori dell'utente (§9) |
| E | Ordini passivi profondi sui perpetual **sottili** di Kraken durante le liquidazioni, coperti su Hyperliquid | esclusa (K-f) | stessa venue, stessi libri, stessa copertura e stessa uscita della direzione chiusa: variante diretta |
| F | Stati "degeneri" del funding di Kraken (`THINBOOK.md` §8.2) | esclusa (K-f) | variante diretta; capacità minuscola per costruzione |
| G | Prendere le quotazioni ferme dei perpetual sottili di Kraken quando l'indice si muove (l'altra metà della selezione avversa di THINBOOK) | esclusa (K-f) | stessi strumenti e stessa base fra venue; gara di latenza |
| H | Premio di volatilità sulle opzioni (Deribit, CME via IBKR) | scartata | Sharpe annuo 1–2: escluso dall'aritmetica di `DIRECTION.md` §1 a qualunque leva sostenibile; Deribit probabilmente non autorizzata in UE (non verificato) |
| I | Corto sulle nuove quotazioni di perpetual (offerta futura, sblocchi) | scartata | il funding molto negativo delle nuove quotazioni prezza la discesa (lezione F1, pendenza $\approx-1$) |
| J | Sblocchi di token (corto prima dei grandi sblocchi) | scartata | deriva lenta (decimi di punto al giorno), Sharpe da fattore; calendari affidabili solo a pagamento |
| K | Previsione continua a orizzonte orario o giornaliero (fattori, mappa del tetto sui dati reali) | scartata per aritmetica | Sharpe 1–2 (`DIRECTION.md` §3, F); la mappa misura l'informazione media, non quella concentrata negli eventi |
| L | Notizie sulle small cap USA, intraday, via IBKR (estensione del Reader) | terza scelta, non ora | grandi movimenti per evento e capacità sufficiente, ma la storia richiede una chiave Alpaca, la gara con i lettori automatici di notizie è persa nei primi secondi, forchette e sospensioni (LULD) sono costose; regola PDT da chiarire |
| M | Fornitura di liquidità su DEX (Uniswap v3) coperta | scartata | lezione §1.1 in forma esatta: LP = commissioni − LVR (Milionis et al.); venue primaria non regolamentata |
| N | Airdrop e punti dei DEX di perpetual | scartata | rendimento non misurabile prima, non sistematico |
| O | Apertura delle nuove coppie spot di Kraken (libro vuoto) | scartata | commissioni retail spot 0,25/0,40 %, capacità di pochi dollari per evento, liquidità coperta (variante concettuale della direzione chiusa) |
| P | Scommesse sportive, exchange di scommesse | fuori perimetro | non sono attività finanziarie; i conti vincenti vengono limitati |
| Q | Ritorno alla parità degli stablecoin dopo un *depeg* | scartata | pochi eventi l'anno; quelli che non rientrano (UST) dominano |

## 6. Piano per la sessione successiva

**Domanda.** Dopo un crollo da liquidazione (ribasso $\ge4\,\%$ in 15 minuti con open interest in caduta) su un
perpetual liquido, un taker che compra su Kraken Futures e rivende dopo un orizzonte fisso guadagna, al netto di
tutto e nel caso pessimistico? Quanto al giorno sul capitale (1000 USDT)?

**La regola R★ da congelare** (è la cella del §4.4; nessun parametro nuovo):

| Voce | Regola |
|---|---|
| Barre | 5 minuti, chiusura $C_T$ all'istante $T$ = apertura + 5 min; $\hat\sigma_T$ = deviazione dei rendimenti logaritmici a 5 minuti sulle 288 barre precedenti ($\ge250$ valide) |
| Evento | $r^{(15)}_T=\ln(C_T/C_{T-15\,\mathrm{min}})\le-4\,\%$ **e** $r^{(15)}_T/(\hat\sigma_T\sqrt3)\le-4$ **e** $z^{(15)}_{OI,T}\le-2$ ($\Delta OI$ in monete su 15 minuti, standardizzato con la deviazione dei $\Delta OI$ a 5 minuti delle 288 barre precedenti $\times\sqrt3$). **Declustering esattamente come nella V1** (`events_for_symbol` di `quickcheck_forced_flow.py` con finestra di 15 minuti e $Z=4$): i candidati sono tutte le barre con $\lvert z^{(15)}\rvert\ge4$, di **entrambi i segni**; un candidato a meno di 12 barre dal precedente candidato tenuto è scartato; solo dopo si applicano i filtri di segno, ampiezza e open interest |
| Cascata | tutti i simboli che scattano allo stesso $T$, peso uguale (la statistica è per **barra-evento**) |
| Entrata / uscita | primaria $d=1$ (5 minuti dopo $T$), uscita dopo $h=48$ barre (4 ore); secondarie $d=0$, $h=12$ |
| Statistica | media per barra-evento del rientro; limite inferiore unilaterale al 95 % dal bootstrap a grappoli per giorno UTC (2000 estrazioni, seme 20261114); sempre riportati anche la media senza i 5 giorni migliori e il 2025-10-10 da solo |
| Universo | primario: i 40 della V1; secondario: tutti i perpetual USDT di Binance con un perpetual cripto `PF_<BASE>USD` su Kraken, quotati da almeno 90 giorni |

**Finestre** (decise ora):

| Uso | Binance (identificatore e prezzi) | Kraken (esecuzione) |
|---|---|---|
| ipotesi generata (già guardata: non serve più come prova) | 2022-01-01 → 2024-12-31 | — |
| **conferma** (mai guardata con questa ipotesi) | **2021-06-01 → 2021-12-31** (primo mese con `metrics`; verificare la copertura) **e 2025-01-01 → 2026-07-31** | 2025-01-01 → 2026-07-31 |
| verifica finale (mai in quella sessione) | dal 2026-08-01 | dal 2026-08-01 |

**Fasi e cancelli** (soglie dichiarate qui; non si spostano dopo aver visto i numeri):

| Fase | Tempo | Che cosa | Cancello (abbandono se fallisce) |
|---|---|---|---|
| 0 | 0:00–0:20 | lettura; **pre-registrazione** nel registro del nuovo studio: R★, finestre, cancelli, regole d'esecuzione e di portafoglio, **prima** di scaricare qualunque dato delle finestre di conferma | — |
| 1 | 0:20–1:10 | strato dati (delegato a Sonnet): `metrics` e klines 5 m di Binance per le finestre di conferma; `analytics` (open interest, liquidazioni), candele 1 m di scambi/mark/indice e stampe di Kraken **solo nelle finestre degli eventi**; taglio alla lettura e test con riga sentinella | integrità (nessuna riga fuori finestra negli array) |
| 2 | 1:10–1:40 | **C1 — conferma su Binance**, un solo colpo, universo primario | **fallisce** se la media per barra-evento ($d=1$, 4 h) nelle due finestre unite è $\le0$ o il suo limite inferiore unilaterale al 95 % è $\le0$, **oppure** se è $\le0$ in una delle due finestre prese da sola, **oppure** se è $\le0$ senza i 5 giorni migliori. **Se C1 fallisce la direzione è chiusa**: si scrive il rapporto e ci si ferma (nessuna variante) |
| 3 | 1:40–2:20 | **G1 — trasferimento a Kraken** (2025-01 → 2026-07): gli stessi eventi, rientro misurato sulle candele 1 m degli scambi di Kraken con lo stesso $d,h$; secondaria: identificatore costruito con l'open interest e le liquidazioni di Kraken | fallisce se la media per barra-evento su Kraken è $\le0$ o inferiore alla metà di quella di Binance sugli stessi eventi |
| 4 | 2:20–3:10 | **G2 — esecuzione sulle stampe reali di Kraken**: compra al prezzo **peggiore** stampato fra $T_{\rm dec}+L$ e $T_{\rm dec}+L+60$ s ($L=2$ s; sensibilità 10 s), rivende allo stesso modo all'orizzonte; commissione taker 0,05 % per lato; nessuna stampa nella finestra → nessun ingresso (contato); stampe con maker `Assignment`/`Unwind` escluse; mai la chiusura della candela come prezzo eseguito | fallisce se il netto medio per barra-evento è $\le+0{,}10\,\%$ o il suo limite inferiore unilaterale al 90 % è $\le0$, o se meno del 90 % degli eventi ha stampe eseguibili |
| 5 | 3:10–3:50 | **G3 — portafoglio** su 1000 USDT su Kraken: nozionale per cascata $f\times$NAV diviso fra le monete che scattano (al più 3, le più ampie), $f\in\{1,2,3\}$, esposizione totale $\le5\times$NAV; margine e liquidazione simulati con i `retailMarginLevels` ai prezzi peggiori del minuto; nessuno stop nella regola primaria (stop a −8 % per posizione come sensibilità); NAV a mezzanotte UTC; Newey–West, MDE, drawdown; confronto con il buy-and-hold equipesato delle stesse monete e con la cassa | fallisce se il netto è $<0{,}10\,\%$ al giorno a $f\le3$, se c'è una liquidazione a $f\le2$, o se togliendo i 5 giorni migliori il netto diventa $\le0$ |
| 6 | 3:50–4:30 | audit avversario (Opus) a codice fermo; sensibilità: $d=0$, $h=12$, latenza 10 s, costo × 1,5, universo largo, senza il 2025-10-10, ESMA 2:1 ($f\le2$) | il segno deve reggere |
| 7 | 4:30–5:00 | rapporto (`docs/crypto/FORCED_FLOW.md`), CLAUDE.md, PR in bozza; solo se C1–G3 passano: **bozza** di protocollo per la verifica finale sui dati dal 2026-08-01 (archivio Binance e API Kraken sono pubblici: non serve un registratore), mai eseguita in quella sessione | — |

**Potenza** (dal §4.4). Con la dispersione osservata, la sola finestra 2025–2026 dà un MDE di circa 0,9 % per
barra-evento: un effetto vero pari alla metà di quello stimato passerebbe C1 solo una volta su tre. La finestra 2021
(sette mesi di mercato rialzista con cascate frequenti) serve a recuperare potenza senza riusare dati già guardati;
l'universo largo è riportato ma non entra nel cancello. Un C1 fallito per mancanza di potenza va scritto come tale
("non confermato", con l'MDE), non come "smentito".

**Deleghe.**
- *Sonnet* (dall'inizio, in parallelo): scaricatori con ripresa, cache, checksum e taglio alla lettura (Binance
  `metrics`/klines; Kraken `analytics`, candele, stampe a finestre); parser puri; test (riga sentinella, invarianza al
  troncamento: sostituire i dati da un istante in poi non cambia nessuna decisione precedente; contabilità di un giro
  costruito a mano al centesimo); esportazione del dataset congelato Kraken `ffkraken_v1/` in `quantdesk-data`
  (l'archivio Binance è permanente, quello di Kraken non si sa).
- *Opus* (una volta, a codice fermo, prima di leggere C1): audit di (i) causalità dell'evento (orario dell'open
  interest, finestre di 15 minuti, istante di decisione), (ii) pessimismo dell'esecuzione nelle cascate (dove il
  replay è più generoso della realtà: è la lezione dell'arbitraggista fantasma di THINBOOK §5.4), (iii) indipendenza
  dei dati di conferma da quelli che hanno generato l'ipotesi, (iv) contabilità.
- *Modello principale*: pre-registrazione, lettura dei risultati, rapporto.

**Criteri di abbandono, riassunti.** Uno basta: C1 fallito (direzione chiusa); G1, G2 o G3 falliti (chiusa come
strada verso l'1 %, con il termine responsabile: rientro, trasferimento, costo d'esecuzione o coda). Un risultato fra
0,1 e 1 % al giorno che supera tutti i cancelli è un risultato parziale, riportato come "edge = X ± errore" con la
leva che servirebbe e il suo rischio.

## 7. Prompt per la sessione successiva

```text
Modello: Opus 5.5, effort Extra. Sessione su `alle235711/stochastic-manifold-engine`, con anche
`alle235711/quantdesk-data`. Ramo `research/forced-flow` da `main` (se la PR "direction-2" non è
ancora unita, parti da `research/direction-2`). Limite: circa 5 ore. Sonnet e Opus disponibili
come subagenti.

# Crolli da liquidazione: conferma su dati nuovi, poi esecuzione pessimistica su Kraken

## Obiettivo generale (invariato)
+1 % al giorno netto su 1000 USDT, nel caso pessimistico (costi reali, nessun look-ahead), rispetto
al buy-and-hold delle stesse monete nello stesso periodo, poi automatizzato con dati reali. Non
esiste una soglia di successo da raggiungere a ogni costo: "edge = X ± errore", "non confermato" e
"direzione chiusa" sono risultati validi.

## Leggi prima (fonti, non riassunti)
1. docs/research/DIRECTION_2.md, tutto: la lezione delle direzioni chiuse (§1), accessi e sorgenti
   (§2), aritmetica (§3, §3.1), modello e identificazione (§4.1–4.2), verifica V1 e diagnosi post hoc
   (§4.3–4.4), piano e cancelli (§6), limiti (§8).
2. docs/research/direction_2/: script (quickcheck_forced_flow.py contiene il codice degli eventi da
   riusare), uscite JSON e registro registry_direction2.jsonl (4 righe: pre-registrazione, risultati,
   diagnosi post hoc, potenza).
3. docs/crypto/THINBOOK.md §5.4 e §6 (come una regola scritta per essere pessimistica diventò
   generosa; che cosa ha trovato l'audit), docs/research/CEILING_THEORY.md §5 (Cor. 5.5), CLAUDE.md
   per i confini dei pacchetti.

## Domanda
Dopo un crollo da liquidazione su un perpetual liquido, un taker che compra su Kraken Futures e
rivende dopo un orizzonte fisso guadagna, al netto di tutto e nel caso pessimistico? Quanto al giorno
sul capitale?

## Regola R★ (da congelare nel registro PRIMA di scaricare i dati delle finestre di conferma)
Barre di 5 minuti; C_T chiusura all'istante T (apertura + 5 min); sigma_T = deviazione dei rendimenti
logaritmici a 5 minuti sulle 288 barre precedenti (>= 250 valide).
Evento al simbolo s e all'istante T se TUTTE:
  r15 = ln(C_T / C_{T-15min}) <= -4 %;
  r15 / (sigma_T * sqrt(3)) <= -4;
  zOI15 <= -2, con dOI15 = OI_T / OI_{T-15min} - 1 (open interest in monete, Binance metrics
  sum_open_interest con create_time == T) standardizzato con la deviazione dei dOI a 5 minuti delle
  288 barre precedenti * sqrt(3);
  declustering ESATTAMENTE come events_for_symbol di quickcheck_forced_flow.py (w = 3, Z = 4): i
  candidati sono tutte le barre con |z15| >= 4 di entrambi i segni; un candidato a meno di 12 barre
  dal precedente candidato tenuto è scartato; solo dopo si applicano segno, ampiezza e open interest
  (porta quella funzione nel pacchetto con un test di equivalenza su un mese del 2022: stessi
  eventi, stessi orari).
Cascata = tutti i simboli che scattano allo stesso T, peso uguale; statistica per barra-evento.
Primaria: entrata d = 1 barra dopo T, uscita dopo h = 48 barre (4 ore). Secondarie: d = 0, h = 12.
Universo primario: i 40 simboli di docs/research/direction_2/quickcheck_forced_flow.py (UNIVERSE);
secondario: tutti i perpetual USDT di Binance con un perpetual cripto PF_<BASE>USD su Kraken.
Intervalli: bootstrap a grappoli per giorno UTC, 2000 estrazioni, seme 20261114.

## Dati (tutti pubblici; nessuna chiave; nessun ordine)
Finestre di conferma, MAI guardate con questa ipotesi: Binance 2021-06-01 <= t < 2022-01-01 e
2025-01-01 <= t < 2026-08-01; Kraken 2025-01-01 <= t < 2026-08-01. Il 2022–2024 di Binance ha
generato l'ipotesi: non è una prova (il solo giorno che precede ogni finestra si legge come
riscaldamento delle 288 barre, mai per un rendimento). Dal 2026-08-01: MAI letto (riusa crypto/holdout.py;
HoldoutViolation non va mai catturata). Il taglio va applicato ALLA LETTURA, nel parser, con un
test a riga sentinella, anche dove l'endpoint ha un filtro di data.
- data.binance.vision: futures/um/daily/metrics/<S>/<S>-metrics-<D>.zip (open interest a 5 minuti;
  righe con create_time) e futures/um/monthly/klines/<S>/5m/; verifica i .CHECKSUM; timestamp solo
  con crypto.bulk.normalize_epoch_ms.
- Kraken Futures (host futures.kraken.com, solo GET):
  /api/charts/v1/analytics/<S>/{open-interest,liquidation-volume}?since=<s>&to=<s>&interval=300
  (open interest: [apertura, massimo, minimo, chiusura]; liquidation-volume = somma delle quantità,
  in monete, delle stampe con taker Liquidation o PartialLiquidation; secchiello etichettato dalla
  sua APERTURA, quindi noto solo 5 minuti dopo: verificato su un giorno in DIRECTION_2.md §4.2,
  ricontrollalo su 5 giorni a caso);
  /api/charts/v1/{trade|mark|spot}/<S>/1m?from=<s>&to=<s> (2000 candele per chiamata);
  /api/history/v3/market/<S>/executions?since=<ms>&before=<ms>&sort=asc (+ continuation_token):
  scarica SOLO le finestre [T - 10 min, T + h + 10 min] degli eventi (un giorno di PF_SOLUSD sono
  ~80 mila stampe).
- Non usare libri ordini o ticker correnti (sono dati del periodo riservato).
Congela i dati Kraken usati in un dataset `ffkraken_v1/` nel repo quantdesk-data (parquet zstd,
MANIFEST.json con sha256, righe, primo e ultimo orario; file < 90 MB; mai sovrascritto).

## Codice
Pacchetto nuovo backend/crypto/forcedflow/ con gli stessi confini di crypto/f1 e crypto/thinbook
(dati pubblici; nessun import da agent/, services/, execution/, reader/, crypto/thinbook/; models/
solo se puro); moduli puri (eventi, statistica, esecuzione, portafoglio) separati dall'I/O; CLI
`python -m crypto.forcedflow fetch|confirm|transfer|replay|portfolio|all`. tests/test_crypto_no_orders.py
deve continuare a passare (nessun verbo HTTP di scrittura, nessuna stringa di ordine, conto o
chiave). Registro dello studio: docs/crypto/forcedflow/registry_forcedflow.jsonl con
research/registry.py (riga 1 = pre-registrazione; ogni configurazione valutata una riga; label
exploratory salvo la riga di C1, label confirmatory).

## Ordine e cancelli (da DIRECTION_2.md §6; non spostarli dopo aver visto i numeri)
0. Pre-registrazione (R★, finestre, cancelli, regole di esecuzione e portafoglio) con commit e push
   PRIMA di scaricare i dati di conferma.
1. Dati (delegato).
2. C1 — conferma su Binance, un colpo, universo primario: fallisce se la media per barra-evento
   (d = 1, 4 h) nelle due finestre unite è <= 0 o il limite inferiore unilaterale al 95 % è <= 0,
   oppure se è <= 0 in una delle due finestre, oppure se è <= 0 senza i 5 giorni migliori. Riporta
   sempre MDE, d = 0, h = 12, universo largo, il 2025-10-10 da solo. SE C1 FALLISCE: rapporto e stop.
3. G1 — trasferimento: stessi eventi, rientro sulle candele 1 m degli scambi di Kraken; fallisce se
   la media per barra-evento è <= 0 o meno della metà di quella di Binance sugli stessi eventi.
4. G2 — esecuzione sulle stampe reali di Kraken: compra al prezzo PEGGIORE stampato fra T_dec + L e
   T_dec + L + 60 s (L = 2 s; sensibilità 10 s), rivende allo stesso modo all'orizzonte, commissione
   taker 0,05 % per lato; niente stampe → niente ingresso (contato); maker Assignment/Unwind esclusi;
   mai la chiusura della candela come prezzo eseguito. Fallisce se il netto medio per barra-evento è
   <= +0,10 % o il limite inferiore unilaterale al 90 % è <= 0, o se meno del 90 % degli eventi ha
   stampe eseguibili.
5. G3 — portafoglio su 1000 USDT su Kraken: nozionale per cascata f × NAV diviso fra al più 3 monete
   (le più ampie), f in {1, 2, 3}, esposizione totale <= 5 × NAV, margini e liquidazione dai
   retailMarginLevels ai prezzi peggiori del minuto, nessuno stop (stop −8 % come sensibilità), NAV a
   mezzanotte UTC, Newey–West, MDE, drawdown, confronto con il buy-and-hold equipesato e con la cassa.
   Fallisce se < 0,10 % al giorno a f <= 3, se c'è una liquidazione a f <= 2, o se senza i 5 giorni
   migliori il netto è <= 0.
6. Audit (Opus) a codice fermo, prima di leggere C1; sensibilità: d = 0, h = 12, latenza 10 s,
   costo × 1,5, universo largo, senza il 2025-10-10, f <= 2 (scenario ESMA 2:1).
7. Rapporto. Solo se C1–G3 passano: bozza del protocollo per la verifica finale sui dati dal
   2026-08-01 (un colpo, registrato, mai eseguito in questa sessione).
Se un cancello fallisce, fermati lì: scrivi quale termine ha chiuso la direzione e consegna. Non
cercare varianti per salvarla; una variante nuova è una prova nuova e va dichiarata come tale.

## Deleghe
- Sonnet, dall'inizio e in parallelo: scaricatori e parser (Binance metrics e klines; Kraken
  analytics, candele, stampe a finestre), cache, checksum, taglio alla lettura, export ffkraken_v1,
  test (sentinella, invarianza al troncamento, contabilità di un giro costruito a mano al centesimo).
- Opus, una volta, a codice fermo e prima di C1: audit avversario di causalità dell'evento, pessimismo
  dell'esecuzione nelle cascate, indipendenza dei dati di conferma, contabilità. Correggi ciò che
  trova prima di leggere i risultati.
- Tu: pre-registrazione, lettura dei risultati, rapporto.

## Vincoli
Nessun ordine reale, nessuna chiave, nessun endpoint di conto. Non toccare backend/agent/,
backend/crypto/thinbook/ né i protocolli congelati. Dati reali per ogni evidenza di mercato; i dati
sintetici servono solo a verificare il codice. Nessuna lettura dal 2026-08-01. Le sessioni web a
volte si congelano: committa e fai push presto e spesso (la pre-registrazione per prima).

## Consegna
docs/crypto/FORCED_FLOW.md (metodo, R★, risultati con intervalli, esito di ogni cancello,
sensibilità, cosa non è verificato), codice e test, dataset ffkraken_v1 su quantdesk-data,
aggiornamento di CLAUDE.md, commit, push, PR in bozza. Report finale breve in italiano: C1 confermato
o no (con MDE), il numero netto % al giorno con errore se si arriva a G3, quale cancello ha deciso,
che cosa faresti dopo.
```

## 8. Che cosa non è verificato, e contatti con il periodo riservato

- **La scelta finale (A′) è nata *dopo* aver visto i dati.** La cella "crolli $\ge4\,\%$" è la migliore di circa
  40 × 4 numeri guardati nella diagnosi; il 42 % del suo totale viene da 5 giorni. Tutti i numeri del §3.1 e del
  §4.4 sono in campione e vanno letti come tetti ottimistici. Per questo la sessione successiva comincia con C1.
- **Allineamento temporale dell'open interest.** Che la riga `metrics` di Binance con `create_time` $=T$ sia l'open
  interest *a* $T$ non è documentato in ciò che ho letto; la correlazione fra $\lvert r_t\rvert$ e $\lvert\Delta OI_{t+k}\rvert$, massima
  a $k=0$ e simmetrica, è coerente con l'allineamento alla chiusura della barra ma non esclude scarti di qualche
  secondo o minuto dentro la barra. Per questo $d=1$ resta la cella primaria e $d=0$ è secondaria. Per Kraken
  l'unità e l'etichetta del secchiello delle liquidazioni sono verificate su **un** giorno di un simbolo.
- **Esecuzione nelle cascate.** Nessun numero di questa sessione include forchetta, scivolamento o la possibilità di
  non trovare controparte; nelle cascate sono proprio questi a crescere.
- **Trasferimento Binance → Kraken.** V1 misura su Binance, che non è una venue operativa. Che lo stesso effetto
  esista sui prezzi di Kraken (con l'open interest di Kraken o di Binance come identificatore) è da misurare (G1).
- **Sopravvivenza.** L'universo è scelto con l'elenco strumenti di Kraken di oggi e la liquidità mediana dell'intera
  finestra; i perpetual ritirati mancano.
- **Accessi** (Kraken per residenti italiani, ESMA 2:1, Hyperliquid, oscuramento di Polymarket): fonti secondarie,
  come in `DIRECTION.md` §7.
- **Letteratura** (Grossman–Miller 1988; Campbell–Grossman–Wang 1993; Llorente–Michaely–Saar–Wang 2002;
  Brunnermeier–Pedersen 2009; Nagel 2012; Coval–Stafford 2007; Milionis et al. sul LVR): citata a memoria, non riletta
  in questa sessione.

**Contatti con dati dal 2026-08-01**, tutti di soli metadati e nessuno usato in un calcolo: (a) la prima pagina degli
annunci Binance (prova di raggiungibilità) ha mostrato titoli e date di annunci di settembre–novembre 2026; (b)
l'elenco strumenti di Kraken di oggi contiene le date di apertura di tre perpetual su azioni aperti il 2026-08-05; (c)
nessuna candela, stampa, funding o open interest successivo al 2026-07-31 è stato richiesto: tutte le richieste di
`analytics`, candele e stampe di Kraken avevano `to`/`before` $\le$ 2026-07-02, e quelle di Binance si fermano al
2024-12-31.

## 9. Azioni per te, fuori dalle sessioni

1. **Accessi** (come in `DIRECTION.md` §8): idoneità ai derivati su Kraken Pro, elenco dei contratti visibili, leva
   offerta. A′ usa **una sola venue** (Kraken, posizioni lunghe, nessuna copertura): Hyperliquid non serve.
2. **Fonte dell'open interest in tempo reale.** Per eseguire A′ dal vivo serve l'open interest a 5 minuti nel momento
   in cui la barra si chiude. Verifica dal tuo computer se l'API pubblica dei futures di Binance (dati di mercato,
   senza conto) risponde dall'Italia; in alternativa Bybit, OKX o Hyperliquid espongono l'open interest pubblicamente.
   Dal sandbox cloud non si può provare (Binance risponde 451 agli indirizzi USA).
3. **Nessun registratore nuovo è necessario per la verifica finale**: l'archivio di Binance e le API storiche di
   Kraken coprono anche il periodo dal 2026-08-01. I registratori sul portatile restano utili per una cosa sola che le
   API non danno: **il libro ordini di Kraken durante le cascate** (quanto costa davvero comprare 1000–3000 USD nel
   momento peggiore), da puntare sui perpetual liquidi.
4. **Rischio regolamentare**: con la leva ESMA 2:1 ($f\le2$) il tetto del §3.1 cambia poco nella riga $d=1$
   ($f^*=2{,}6$: il 95 % della crescita massima) e scende di circa un terzo nelle righe $d=0$ ($f^*\approx5$); la
   sessione successiva riporta lo scenario $f\le2$.

## Appendice — riprodurre la verifica V1

```bash
cd backend
python ../docs/research/direction_2/quickcheck_forced_flow.py prereg        # solo per un registro nuovo
python ../docs/research/direction_2/quickcheck_forced_flow.py fetch /percorso/ff_data   # ~45 mila file, ~1 GB, 20-40 min
python ../docs/research/direction_2/quickcheck_forced_flow.py run /percorso/ff_data
python ../docs/research/direction_2/diagnosis_v1_posthoc.py /percorso/ff_data
python ../docs/research/direction_2/posthoc_power.py /percorso/ff_data
python -m research.registry verify ../docs/research/direction_2/registry_direction2.jsonl
```

Universo: `universe_rank.py <elenco strumenti Kraken JSON> <radice explore_v1> <uscita.csv>` (lettura solo con
`research.datakit.loader`, periodo discovery). Controllo delle liquidazioni di Kraken:
`scripts/kraken_fetch_executions.py` e `scripts/kraken_liq_units.py` (istruzioni nell'intestazione). Ambiente usato:
Python 3.13, numpy 2.5, pandas 3.0, scipy 1.18, pyarrow 26.0.1, httpx 0.28. Tempi: scarico ~40 minuti dal sandbox,
analisi ~9 minuti su un core.

| Riga del registro | Studio | Che cosa |
|---|---|---|
| 1 | `direction2.quickcheck_forced_flow.prereg` | celle e regole K1/K2, prima di ogni scarico |
| 2 | `direction2.quickcheck_forced_flow` | risultati della V1 (K1 fallisce, K2 passa) |
| 3 | `direction2.quickcheck_forced_flow.posthoc_diagnosis` | *post hoc*: allineamento, dipendenza dall'ampiezza, frequenza |
| 4 | `direction2.quickcheck_forced_flow.posthoc_power` | *post hoc*: dispersione, concentrazione e MDE della cella scelta |
