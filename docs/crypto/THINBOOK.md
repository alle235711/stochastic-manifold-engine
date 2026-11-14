# Funding da libro sottile: misura nel caso pessimistico

Data: 2026-11-14. Ramo `research/thinbook`. Studio esplorativo sulla finestra $2025$-$11$-$11\le t<2026$-$08$-$01$;
i dati dal 2026-08-01 non sono mai stati letti (taglio alla lettura, nel parser). Nessun ordine, nessuna chiave,
nessun endpoint di conto. Codice: `backend/crypto/thinbook/`; registro: `docs/crypto/thinbook/registry_thinbook.jsonl`
(catena di hash; `python -m research.registry verify docs/crypto/thinbook/registry_thinbook.jsonl`); dataset congelato:
`thinbook_v1/` nel repository `quantdesk-data`.

## 0. Esito in breve

1. **Il numero.** Netto **+0,095 % al giorno** sul capitale (errore standard di Newey–West 0,016; IC 90 %
   $[0{,}069;0{,}124]$; MDE 0,045), con la cella scelta dalla regola pre-registrata ($\delta=0{,}05\,\%$, taglia 100 USD),
   leva per gamba 5, 263 giorni, **nessuna liquidazione**, drawdown massimo 1,1 %. Il buy-and-hold equipesato delle
   stesse 65 monete ha fatto $-0{,}265\pm0{,}191\,\%$ al giorno ($-57\,\%$ nella finestra): l'eccesso è
   $+0{,}36\pm0{,}19$, la correlazione 0,11. Con taglia 250 USD (riportata, non è il cancello): $+0{,}20\pm0{,}03\,\%$.
2. **Cancelli.** G1 passa ($+0{,}44\,\%$ per giorno in posizione, 13 monete con almeno 20 giorni di segnale). G2 passa
   formalmente in tutte le 6 celle (netto per giro $+0{,}34$…$+0{,}42\,\%$ del nozionale, limite inferiore Bonferroni
   $>0$, probabilità di fill $\approx1$). **G3 fallisce**: $0{,}095<0{,}10\,\%$ al giorno a leva 5. Per la regola
   dichiarata la direzione è **chiusa** come strada verso l'$1\,\%$, e il lavoro si è fermato lì (nessuna fase 5).
3. **La lettura che conta più del cancello** (diagnosi fatta *dopo* aver letto i risultati, dichiarata come tale, §5.4).
   Il passaggio di G2 non è robusto. Negli stati ordinari il carry è **esattamente il prezzo dell'esecuzione**: sui 534
   giri che non attraversano ore "degeneri" il netto è $+0{,}03\,\%$ per giro, IC 90 % $[-0{,}07;+0{,}15]$; il funding
   differenziale ($+0{,}59\,\%$) e il margine quotato ($+0{,}12\,\%$) sono mangiati dalla **selezione avversa**
   ($-0{,}50\,\%$) e dal costo fisso della copertura ($-0{,}19\,\%$). Tutto il margine misurato ($+270$ USD su $+287$)
   viene da 159 giri su otto monete sottili, in ore in cui il tasso di Kraken è $\ge2{,}4\,\%$ al giorno **con segno
   opposto al premio del mark** e il libro è quasi fermo (18 stampe l'ora): lì il replay entra con fill
   dell'*arbitraggista fantasma* (l'87 % del nozionale d'ingresso), cioè con una liquidità che le stampe non mostrano.
   Gli ingressi avvenuti su stampe reali (89 giri) rendono $+0{,}02\,\%$.
4. **Che cosa resta.** Un fatto nuovo, non una strategia: quegli stati degeneri esistono (1311 ore-simbolo, lo
   $0{,}32\,\%$, 27 monete, più di metà su BRETT) e ripagati al prezzo *mark* di Kraken da taker i 159 giri renderebbero
   ancora $+1{,}3\,\%$ l'uno; ma in un quarto di quelle ore il mark è fermo al tetto dell'$1\,\%$ (prezzo censurato) e le
   poche stampe sono $0{,}3$–$1{,}5\,\%$ peggiori del mark per lato. Se lì si possa davvero aprire e chiudere una posizione
   da 100 USD **non è determinabile senza il libro ordini**. È un'ipotesi da pre-registrare e misurare sul periodo
   riservato, non un risultato di questa sessione (§8).

## 1. Domanda, ipotesi, cancelli

**Domanda.** Un operatore che quota passivamente sui perpetual sottili di Kraken Futures dal lato che incassa il
funding e si copre sulla stessa moneta su Hyperliquid, quanto guadagna al giorno sul capitale (1000 USDT), al netto di
tutto, nel caso pessimistico? Il riferimento è il buy-and-hold equipesato delle stesse monete nello stesso periodo.

| | Ipotesi | Dove si decide |
|---|---|---|
| H1 | il differenziale di funding Kraken − Hyperliquid è grande, persistente e specifico di Kraken su tutto l'universo | fase 2, cancello G1 |
| H2 | la gamba di prezzo fra le due venue non compensa il differenziale | descrittiva ai prezzi mark in fase 2; decisa dai margini dell'identità in G2 |
| H3 | un ordine passivo da 100–250 USD è eseguito in tempi utili da stampe reali, e il suo margine contro il prezzo esterno, al netto della selezione avversa, non mangia il funding | fase 3, cancello G2 |
| H4 | a leva per gamba $\le5$ nessuna liquidazione simulata | fase 4, cancello G3 |

Cancelli (da `DIRECTION.md` §5, resi operativi in `rules.py` **prima** di scaricare le stampe; nessuno è stato
spostato dopo):

- **G1** — mappa del carry, solo funding, ingresso e uscita istantanei all'ora: fallisce se
  $(\sum\text{differenziale}-0{,}15\,\%\times\text{operazioni})/\sum\text{giorni in posizione}<0{,}10\,\%$ al giorno
  sull'intero universo, o se meno di 10 monete hanno almeno 20 "giorni di segnale" (mezzanotti UTC con $|s_T|\ge\theta_{in}$).
- **G2** — replay sulle stampe reali, 6 celle ($\delta\in\{0{,}05;0{,}10;0{,}20\}\,\%$ × taglia $\in\{100,250\}$ USD):
  passa se almeno una cella ha netto per giro $>0$, limite inferiore unilaterale al livello $1-0{,}10/6$
  (Bonferroni; bootstrap a blocchi di 7 giorni) $>0$, e probabilità di esecuzione completa entro 12 ore
  (Kaplan–Meier) $\ge50\,\%$.
- **G3** — portafoglio: fallisce se il netto medio giornaliero a leva 5 è $<0{,}10\,\%$ o se c'è una liquidazione
  simulata a leva $\le3$.
- **Fase 5** — il segno deve reggere con latenza 30 s, soglia dell'arbitraggista dimezzata, mezza forchetta della
  copertura raddoppiata, funding spostato di un'ora (e, emendamento 1, commissione taker su ogni fill Kraken).

## 2. Il meccanismo, in formule

### 2.1 Le due formule di funding

Sia $F$ l'indice (prezzo esterno), $P^K,P^H$ i prezzi dei perpetual sulle due venue e
$\pi^K=P^K/F-1$, $\pi^H=P^H/F-1$ i premi. Per l'ora con orario $T$:

$$f^K_T=\operatorname{clip}\Big(\tfrac18\,\overline{\pi^K}_{[T-1\mathrm h,\,T)},\ \pm f_{\max}\Big),\qquad
f^H_T=\tfrac18\Big(\overline{\pi^H}+\operatorname{clip}\big(\iota-\overline{\pi^H},\ \pm0{,}05\,\%\big)\Big),\quad \iota=0{,}01\,\% .$$

La formula di Hyperliquid è **verificata sui dati**: sul seme (32 monete, 200 348 ore) vale con errore $<10^{-9}$ nel
$98{,}95\,\%$ delle righe (le altre sono ai tetti). Quella di Kraken è verificata in `DIRECTION.md` §4.1 (correlazione
$0{,}83$–$0{,}93$, pendenza $0{,}105$–$0{,}125$ contro $1/8$).

Chi è corto su Kraken e lungo su Hyperliquid per un nozionale unitario incassa quindi, all'ora,
$$d_T=f^K_T-f^H_T\;\approx\;\tfrac18\big(\overline{\pi^K}-\overline{\pi^H}\big)-\tfrac18\operatorname{clip}(\iota-\overline{\pi^H}),$$
cioè **un ottavo della base fra i due perpetual** $b=\pi^K-\pi^H$, più un termine d'interesse limitato a
$\pm0{,}15\,\%$ al giorno. In unità giornaliere: $d\approx3\,b$. Questa è la lettura che conta: il "reddito da funding"
non è un rendimento dal nulla, è il **canone che la formula fa pagare a chi tiene aperta una base** che il libro
sottile non richiude. Se la base valesse $b$ per sempre, chi la vende incasserebbe $3b$ al giorno; se si richiude,
incassa una volta sola $b$ (la gamba di prezzo) e il canone si spegne. In entrambi i casi il segno è favorevole a chi
vende la base — **purché riesca a venderla al suo prezzo**. Il replay non lo concede: quota a $F(1\pm\delta)$,
attorno all'indice, e cede così la differenza $b-\delta$ a chi lo colpisce (§2.3).

*Digressione: perché una base può sopravvivere.* Con un processo di Ornstein–Uhlenbeck $\mathrm db=-\kappa(b-\mu)\,\mathrm dt+\sigma\,\mathrm dW$
il valore atteso di una vendita della base tenuta per $\tau$ è
$$\mathbb E[\Pi_\tau]=\underbrace{(b_0-\mu)(1-e^{-\kappa\tau})}_{\text{chiusura}}+\underbrace{\tfrac{1}{8\,\mathrm h}\Big(\mu\tau+(b_0-\mu)\tfrac{1-e^{-\kappa\tau}}{\kappa}\Big)}_{\text{canone}} ,$$
e per $\tau\to\infty$ con $\mu\ne0$ il canone diverge linearmente: una base *stazionaria attorno a un livello non nullo*
è una rendita. L'arbitraggio la elimina solo se il costo di entrare (mezza forchetta $h$ per lato, più il rischio)
è inferiore al canone atteso; con capacità per simbolo di qualche migliaio di dollari (l'`impactMidSize` di Kraken
vale, nell'universo dello studio, 2,7 mila USD in mediana, fra 1,5 e 6,8 mila ai quantili 10 % e 90 %) il costo fisso di presidiare il libro supera la rendita per chiunque non sia
piccolo. È un limite all'arbitraggio nel senso di Shleifer–Vishny, non un'inefficienza informativa: il tetto di
`CEILING_THEORY.md` non si applica (l'informazione non c'entra), si applica invece l'identità costi–turnover.

### 2.2 Identità del risultato di un giro coperto

Indichiamo con $q_i$ la quantità con segno (in monete) dell'$i$-esimo fill su Kraken (vendita $<0$), $p_i$ il suo
prezzo, $F^0_i$ l'indice a cui la quotazione era ancorata (chiusura del minuto precedente quello dell'ordine),
$F^*_i$ l'indice **peggiore** del minuto del fill (massimo se vendiamo, minimo se compriamo) e
$h_i=F^*_i(1+\pi_i)(1\pm c)$ il prezzo della copertura ($-q_i$ monete su Hyperliquid; $c$ = commissione taker + mezza
forchetta; segno $+$ se la copertura compra). Per un giro chiuso ($\sum_iq_i=0$) il risultato di prezzo delle due
gambe è $\sum_iq_i(h_i-p_i)$, e scrivendo $h_i-p_i=(F^0_i-p_i)+(F^*_i-F^0_i)+(h_i-F^*_i)$:

$$\boxed{\;\Pi=\underbrace{\sum_iq_i\,(F^0_i-p_i)}_{\text{margine quotato (ingresso + uscita)}}
+\underbrace{\sum_iq_i\,(F^*_i-F^0_i)}_{\text{selezione avversa}}
+\underbrace{\sum_iq_i\,F^*_i\,\pi_i}_{\text{base della copertura}}
+\underbrace{\sum_iq_i\,F^*_i(1+\pi_i)(\pm c)}_{\text{costo della copertura}}
-\underbrace{\sum_i|q_i|\,p_i\,\varphi_i}_{\text{commissioni Kraken}}
+\Phi^K-\Phi^H\;}$$

con $\Phi^K=-\int Q^K_t\,a_t\,\mathrm dt$ (tasso assoluto $a$ in USD per moneta per ora, pro rata) e
$\Phi^H=\sum_\tau(-Q^K_{\tau^-})\,F_{\tau}\,f^H_\tau$ (pagato a ogni ora intera sulla posizione di copertura).
È un'identità algebrica, non un modello: il codice calcola $\Pi$ sia dai termini sia dalla cassa delle due venue e
verifica che lo scarto sia nullo a meno dell'arrotondamento (campo `residual`; test). Nei termini di `DIRECTION.md`
§4.2: "margine all'ingresso/uscita" contro il prezzo esterno al momento del fill = margine quotato + selezione
avversa; "errore di copertura" = base della copertura.

Tre osservazioni che orientano la lettura dei risultati.

1. *Il margine quotato è deterministico.* Per un fill passivo $q_i(F^0_i-p_i)=|q_i|F^0_i\,\delta$ (a meno del tick):
   quotando attorno all'indice si incassa esattamente $\delta$ per lato. Tutta l'incertezza del lato Kraken è
   spostata nel termine di selezione avversa, cioè in quanto l'indice si è mosso, nel minuto del fill, nel verso che
   danneggia. È la scomposizione di Glosten–Milgrom letta al contrario: la forchetta che chiediamo è nota, il costo
   informativo è la variabile.
2. *L'arbitraggista fantasma è un limite inferiore alla selezione avversa che le stampe non mostrano.* Le stampe
   storiche sono state generate contro il libro del market maker esistente, largo $0{,}3$–$1\,\%$; contro una
   quotazione a $\delta=0{,}1\,\%$ un movimento dell'indice di $0{,}2\,\%$ è un arbitraggio che allora non conveniva.
   La regola lo aggiunge: se nel minuto l'indice supera la quotazione di oltre $\varphi=0{,}10\,\%$, siamo eseguiti
   per intero e coperti al prezzo peggiore, cioè perdiamo almeno $\varphi+c$ su quel fill.
3. *Il break-even.* Con $\delta$ per lato, costo di copertura $c=0{,}095\,\%$ per lato e commissione maker
   $0{,}02\,\%$ per lato, un giro tutto passivo rende, prima di selezione avversa, base e funding,
   $2\delta-2c-2\varphi_m=2\delta-0{,}23\,\%$: negativo per $\delta\le0{,}10\,\%$, $+0{,}17\,\%$ per $\delta=0{,}20\,\%$.
   Il funding deve coprire il resto: selezione avversa e, quando l'uscita passiva non riesce, un'uscita da taker.

### 2.3 Che cosa vuol dire quotare attorno all'indice quando la base è positiva

Se $\overline{\pi^K}=b>0$ il centro del libro Kraken sta a $F(1+b)$ e la lettera del market maker a
$F(1+b+h)$. La nostra lettera a $F(1+\delta)$ è più bassa: ogni acquisto da taker stampa a un prezzo
*strettamente* superiore al nostro e ci esegue (per il volume della stampa). L'ingresso è quindi facile esattamente
quando il segnale è acceso; il prezzo che otteniamo ($\delta$ sopra l'indice) è però peggiore del centro del libro di
$b-\delta$. All'uscita il segnale è spento ($b\approx0$): il nostro denaro a $F(1-\delta)$ è eseguito solo da vendite
taker stampate sotto di esso, cioè solo se il denaro del libro sta sotto $F(1-\delta)$, il che richiede
$h>\delta+b$. Sui simboli con forchetta stretta l'uscita passiva non avviene e si esce da taker dopo 12 ore.
Se $b>h$ la nostra lettera sta addirittura sotto il denaro del libro: un ordine reale *post-only* sarebbe rifiutato
e un ordine limite sarebbe eseguito subito da taker, a un prezzo migliore del nostro ma con commissione taker. Il
replay registra il prezzo peggiore (il nostro) e la commissione maker: da qui la sensibilità dell'emendamento 1.

## 3. Dati

Tutti pubblici, senza chiavi. Finestra $2025$-$11$-$11\,00{:}00\le t<2026$-$08$-$01\,00{:}00$ UTC. Gli endpoint non hanno
un filtro di data affidabile (il funding di Kraken restituisce l'ultimo anno: 501 421 righe successive al taglio sono
state **scartate dentro il parser**, contate e mai memorizzate o stampate). Ogni parser (`parsers.py`, puro) elimina le
righe con orario $\ge$ taglio prima che entrino in un array; per le candele serve apertura + durata $\le$ taglio; ogni
lettura dal disco ricontrolla (`HoldoutViolation`, mai catturata); i test lo dimostrano con una riga sentinella che non
deve comparire né nei file né nell'output. Nessun libro ordini e nessun ticker corrente è stato richiesto.

| Sorgente | Contenuto | File | Righe | MB |
|---|---|---|---|---|
| Kraken `instruments` | metadati dei 209 perpetual vivi il 2026-11-14 | 1 | — | 1,0 |
| Kraken `historicalfundingrates` | funding orario assoluto e relativo, tutti i perpetual (unione con il seme `thinbook_seed_v0`, sha256 verificati, 0 conflitti) | 209 | 1 095 652 | 20,8 |
| Kraken `charts/trade/1d` | candele giornaliere degli scambi, tutti i perpetual (per la liquidità) | 209 | 46 041 | 1,9 |
| Kraken `charts/spot/1h` | indice orario dei 66 candidati (identità della copertura) | 66 | 415 595 | 11,5 |
| Kraken `charts/spot/1m` | indice a 1 minuto dei 66 candidati | 66 | 24 935 658 | 354,0 |
| Kraken `charts/mark/1m` | mark a 1 minuto dei 66 candidati | 66 | 24 935 658 | 686,4 |
| Kraken `history/executions` | **ogni stampa pubblica** dei 66 candidati, a fette mensili | 594 | 23 714 762 | 641,1 |
| Hyperliquid `fundingHistory` | funding orario e premio, 66 monete | 66 | 414 956 | 6,8 |
| Hyperliquid `candleSnapshot` | candele a 4 ore (finestra intera) e a 1 ora (dal 2026-04-19) | 132 | 267 314 | 8,7 |

Totale 1414 file, 1,73 GB: dataset **`thinbook_v1/`** nel repository `quantdesk-data` (ramo
`claude/exciting-volta-75nbfl`; parquet zstd, `MANIFEST.json` con sha256, righe, primo e ultimo orario, colonne; file
più grande 10,8 MB; mai sovrascritto). Contiene anche `universe.csv`/`universe.json` e l'ordine pre-registrato di
scarico delle stampe.

**Convenzioni verificate sui dati** (prima di leggere qualunque risultato; emendamento 2):

- *L'orario di una candela è l'apertura.* Su PF_ALGOUSD, 2026-07-01, il volume della candela `trade` a 1 minuto con
  orario $t$ coincide con il volume delle stampe in $[t,t+60\,\mathrm s)$ nel 100 % dei casi (1,2 % per
  $[t-60\,\mathrm s,t)$) e la chiusura in 429 casi su 429; la candela oraria dell'indice coincide con l'aggregato delle
  candele a 1 minuto su $[t,t+1\,\mathrm h)$ in 1000 ore su 1000. Senza questa verifica "l'indice del minuto
  precedente" poteva essere, in realtà, quello del minuto in corso.
- *Il tasso con orario $T$ è noto in $T$*: su 8 monete è più correlato con il premio medio (mark/indice $-1$) di
  $[T-1\mathrm h,T)$ ($0{,}47$–$0{,}90$) che con quello di $[T,T+1\mathrm h)$ ($0{,}32$–$0{,}73$).
- *Tasso assoluto = relativo × indice*: mediana del rapporto $1{,}0000$.
- *Non tutte le stampe sono stampe di libro.* 183 255 esecuzioni (lo 0,8 %) hanno come ordine maker un'`Assignment` o
  un `Unwind` (assegnazioni di liquidazioni a un prezzo deciso dal motore): non riempiono nessuna nostra quotazione e
  sono escluse anche dalle "ultime stampe" e dal $q_{75}$. Le esecuzioni con taker `Liquidation` contro ordini a
  riposo (176 mila) sono invece stampe vere.
- *Nessuna fetta troncata*: gli intervalli vuoti sospetti sono stati ricontrollati sull'API (zero stampe, e volume
  giornaliero nullo nelle candele).

**Universo.** 65 perpetual (su 209): esclusi 73 non quotati su Hyperliquid, 42 fuori dalla fascia di liquidità, 14
azioni tokenizzate (tutte `category = xStocks`: la regola del suffisso `X` coincide con la categoria), 7 senza `europa`,
6 stablecoin/valute/materie prime, 1 senza candele, 1 (AXS) con funding Hyperliquid sul 74 % delle ore. 29 monete nella
fascia $10^4$–$10^5$ USD al giorno, 36 in $10^5$–$10^6$. Identità della copertura: correlazione dei rendimenti a 4 ore
fra indice Kraken e Hyperliquid minima $0{,}985$, mediana $0{,}998$. L'appartenenza usa la mediana di liquidità
dell'intera finestra e l'elenco strumenti di oggi: universo fissato ex post (sopravvivenza), come dichiarato.

## 4. Regole del replay (pre-registrate)

Fonte unica: `backend/crypto/thinbook/rules.py`; la stessa mappa è la prima riga del registro, scritta e pubblicata
(commit `a2e9bb4`) prima di scaricare una sola stampa della finestra. L'emendamento 1 (seconda riga) precede ogni
risultato.

| Voce | Regola |
|---|---|
| Universo | perpetual `PF_*USD` con `europa` fra le `platformsPermitted`, non `tradfi`, base non stablecoin/valuta/materia prima, base che non finisce in `X` salvo una lista bianca di 10 cripto (le 14 escluse hanno tutte `category = xStocks`), quotato e non ritirato su Hyperliquid come `<base>` o `k<base>`, controvalore mediano giornaliero in $[10^4,10^6)$ USD, $\ge720$ ore di funding, funding Hyperliquid su $\ge90\,\%$ di quelle ore, correlazione dei rendimenti a 4 ore fra indice Kraken e candele Hyperliquid $\ge0{,}70$ (identità della moneta di copertura) |
| Segnale | $d_T=f^K_T-f^H_T$; $s_T=24\times$ media di $d$ sulle 24 ore fino a $T$ (almeno 20 valide); solo orari $\le T$ |
| Ingresso | $\lvert s_T\rvert\ge\theta_{in}=0{,}30\,\%$/giorno: corto su Kraken se $s_T>0$, lungo se $<0$ |
| Uscita | carry nel nostro verso $<\theta_{out}=0{,}10\,\%$/giorno, oppure 14 giorni dal primo fill |
| Quotazione | un ordine per simbolo a $\operatorname{tick}(F^c_{m-1}(1\pm\delta))$, lettera arrotondata in su, denaro in giù; attivo su $[t_m+L,\,t_{m+1}+L)$, $L=5$ s (l'ordine vecchio resta eseguibile per $L$ secondi dopo ogni aggiornamento); niente candela dell'indice → niente ordine |
| Fill | solo stampe reali con prezzo **strettamente** oltre il nostro (acquisto taker $>$ lettera; vendita taker $<$ denaro), per il volume della stampa, al nostro prezzo; mai al tocco |
| Arbitraggista fantasma | massimo (minimo) dell'indice del minuto oltre la quotazione di più di $\varphi=0{,}10\,\%$ → fill intero al nostro prezzo |
| Copertura | nello stesso minuto, stesse monete, al prezzo peggiore dell'indice del minuto × $(1+\pi^H)$ × $(1\pm c)$, $c=0{,}045\,\%+0{,}05\,\%$; $\pi^H$ = premio medio Hyperliquid dell'ora che contiene il fill |
| Funding | Kraken: $-Q\,a_T$ pro rata, il tasso con orario $T$ vale per $[T,T+1\mathrm h)$ (A; sensibilità B: per $[T-1\mathrm h,T)$); aumenti di posizione dal **termine** del minuto del fill, riduzioni dall'**inizio**. Hyperliquid: a ogni ora intera sulla posizione tenuta subito prima |
| Commissioni Kraken | maker $0{,}02\,\%$, taker $0{,}05\,\%$ |
| Uscita passiva e ripiego | uscita quotata con la stessa regola; il residuo dopo 12 ore esce da taker a $\max(\text{ultima stampa taker-buy},\text{mark})\times(1+q_{75})$ (speculare per le vendite), $q_{75}$ = quantile 75 % della distanza taker–mark del simbolo |
| Portafoglio | 1000 USDT, metà per venue, conversione $0{,}10\,\%$ (USDT→USD su Kraken, dove per i clienti SEE USDT ha valore di collaterale nullo; USDT→USDC su Hyperliquid); leva per gamba 2, 3, 5 sul capitale corrente di ciascuna venue; margini iniziale e di mantenimento del primo scaglione `retailMarginLevels` (Kraken) e $1/\text{maxLeverage}$, $1/(2\,\text{maxLeverage})$ (Hyperliquid); liquidazione controllata ogni ora con i prezzi peggiori dell'ora applicati a tutte le posizioni; trasferimento a mezzanotte UTC se una venue scende sotto il 40 % del totale, accreditato dopo 24 ore al netto di $0{,}10\,\%+1$ USD; NAV a mezzanotte UTC |
| Statistica | netto per giro = $\sum$ netto USD / $\sum$ nozionale d'ingresso; bootstrap a blocchi di 7 giorni di calendario, 2000 estrazioni, seme 20261114; rendimento giornaliero con errore standard di Newey–West (ritardo $\lfloor4(T/100)^{2/9}\rfloor$), MDE $=(z_{0,975}+z_{0,80})\,SE$ |

Verifica documentale richiesta (a quale ora si applica il tasso con orario $T$): il riassunto della documentazione
MTF di Kraken ottenuto dal motore di ricerca dice che *il tasso del periodo 12–13 UTC è calcolato fra le 11 e le 12*
e che il funding maturato è regolato a fine ora; la pagina stessa ha risposto 403 dal sandbox. Coerente con
l'ipotesi A (il tasso con orario $T$, che nasce dal premio di $[T-1\mathrm h,T)$, vale per l'ora che comincia in
$T$), ma la convenzione dell'orario nell'endpoint storico non è documentata: resta la sensibilità B.

## 5. Risultati

Percentuali del nozionale (mappa e replay) o del capitale (portafoglio). Intervalli: bootstrap a blocchi di 7 giorni di
calendario, 2000 estrazioni, seme 20261114. I file JSON completi sono in `docs/crypto/thinbook/results/`; le tabelle
si rigenerano con `docs/crypto/thinbook/make_tables.py`.

### 5.1 Fase 2 — mappa del carry (solo funding, ingresso e uscita istantanei): **G1 passa**

| insieme | monete | operazioni | giorni in posizione | differenziale per operazione | netto per giorno in posizione (costo 0,15 %) [IC 90 %] | lordo per giorno | differenziale < 0 | durata media (giorni) | gamba di prezzo ai mark per operazione [IC 90 %] | differenziale + prezzo |
|---|---|---|---|---|---|---|---|---|---|---|
| universo | 65 | 695 | 1390 | +1,027 ± 0,101 | **+0,438** [+0,371; +0,519] | +0,513 | 13 % | 2,00 | +0,266 [+0,217; +0,309] | +1,293 ± 0,102 |
| $10^4$–$10^5$ USD/giorno | 29 | 613 | 1250 | +1,088 ± 0,117 | +0,460 [+0,387; +0,547] | +0,534 | 13 % | 2,04 | +0,263 [+0,203; +0,313] | +1,351 ± 0,113 |
| $10^5$–$10^6$ USD/giorno | 36 | 82 | 140 | +0,567 ± 0,118 | +0,244 [+0,154; +0,330] | +0,331 | 12 % | 1,71 | +0,291 [+0,148; +0,453] | +0,858 ± 0,176 |

Soglie: netto $\ge0{,}10\,\%$ al giorno (misurato $+0{,}438$); almeno 10 monete con 20 giorni di segnale (misurate 13).

**H1** è confermata nella forma dichiarata, con una precisazione che il seguito rende decisiva: il differenziale è
grande e persistente **dove c'è**, cioè in poche monete. Mediane sull'universo: $\lvert f^K\rvert=0{,}079\,\%$ al giorno,
$\lvert f^H\rvert=0{,}043\,\%$, correlazione oraria fra i due $0{,}20$, autocorrelazione della media giornaliera del
differenziale $0{,}46$ / $0{,}18$ / $0{,}11$ a 1 / 3 / 7 giorni. Ma solo 44 monete su 65 generano almeno un'operazione
e cinque ne fanno il 43 %: BRETT (91 operazioni, $\lvert f^K\rvert$ medio $1{,}16\,\%$ al giorno), MELANIA (72), GOAT
(56), ZK (42), BOME (40). Il segnale occupa l'8 % dei giorni-moneta.

**H2** (descrittiva, ai prezzi mark, che non sono eseguibili): la gamba di prezzo fra le venue non compensa il
differenziale, lo **aumenta** di $+0{,}27\,\%$ per operazione — si vende la base quando è larga e la si ricompra
quando si è richiusa, come nel modello del §2.1.

*Controllo del modello del prezzo di copertura* (65 monete, 2026-04-19 → 2026-07-31): la chiusura della candela oraria
di Hyperliquid contro indice Kraken × (1 + premio medio dell'ora) ha distorsione mediana $+0{,}004\,\%$, errore assoluto
medio $0{,}077\,\%$, quantile 90 % $0{,}157\,\%$, 99 % $0{,}270\,\%$ (senza il premio: $0{,}088\,\%$). L'ordine di
grandezza dell'errore istantaneo della copertura è dunque quello di una mezza forchetta: da tenere presente, non
è nel conto economico.

### 5.2 Fase 3 — replay dell'esecuzione sulle stampe reali: **G2 passa (formalmente)**

65 monete, tutte le stampe scaricate (l'ordine pre-registrato è stato completato). Sei celle, ipotesi A sul funding;
le stesse sei con l'ipotesi B sono riportate accanto (emendamento 2) e non entrano nel cancello.

| cella ($\delta$, taglia) | giri | monete | netto per giro [IC 90 %] | limite inferiore (livello $1-0{,}10/6$) | P(fill completo ≤ 12 h) | giorni per giro | giri positivi | uscita da taker | fill fantasma, ingresso / uscita | quotazione oltre il libro | con ipotesi B |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0,05 %, 100 | 693 | 44 | **+0,415** [+0,257; +0,602] | +0,215 | 1,00 | 2,01 | 40 % | 1 % | 87 / 84 % | 9 % | +0,268 (inf. +0,070) |
| 0,05 %, 250 | 693 | 44 | +0,410 [+0,253; +0,597] | +0,210 | 1,00 | 2,01 | — | 1 % | 89 / 86 % | 9 % | +0,264 (+0,066) |
| 0,10 %, 100 | 687 | 44 | +0,404 [+0,238; +0,602] | +0,193 | 1,00 | 2,03 | — | 1 % | 80 / 76 % | 8 % | +0,270 (+0,063) |
| 0,10 %, 250 | 687 | 44 | +0,397 [+0,231; +0,597] | +0,185 | 1,00 | 2,03 | — | 1 % | 83 / 78 % | 8 % | +0,265 (+0,057) |
| 0,20 %, 100 | 669 | 44 | +0,354 [+0,187; +0,563] | +0,144 | 0,99 | 2,06 | — | 2 % | 71 / 63 % | 7 % | +0,254 (+0,051) |
| 0,20 %, 250 | 669 | 44 | +0,338 [+0,169; +0,549] | +0,124 | 0,98 | 2,07 | — | 2 % | 74 / 66 % | 7 % | +0,239 (+0,033) |

Tutte e sei passano; la regola dichiarata (massimo netto totale per dollaro di taglia) sceglie **$\delta=0{,}05\,\%$,
taglia 100 USD**. Scomposizione nei termini dell'identità del §2.2, in percento del nozionale d'ingresso:

| termine | 0,05 % / 100 | 0,05 % / 250 | 0,10 % / 100 | 0,10 % / 250 | 0,20 % / 100 | 0,20 % / 250 |
|---|---|---|---|---|---|---|
| margine quotato, ingresso | +0,062 | +0,062 | +0,111 | +0,111 | +0,212 | +0,212 |
| margine quotato, uscita | +0,056 | +0,056 | +0,104 | +0,104 | +0,198 | +0,196 |
| selezione avversa, ingresso | −0,275 | −0,277 | −0,316 | −0,320 | −0,418 | −0,426 |
| selezione avversa, uscita | −0,242 | −0,244 | −0,292 | −0,295 | −0,377 | −0,383 |
| base della copertura | +0,058 | +0,058 | +0,060 | +0,060 | +0,062 | +0,062 |
| costo della copertura | −0,190 | −0,190 | −0,190 | −0,190 | −0,190 | −0,190 |
| commissioni Kraken | −0,040 | −0,040 | −0,040 | −0,040 | −0,041 | −0,041 |
| funding Kraken | +0,881 | +0,880 | +0,861 | +0,861 | +0,801 | +0,800 |
| funding Hyperliquid (incassato) | +0,104 | +0,104 | +0,105 | +0,105 | +0,107 | +0,107 |
| **netto** | **+0,415** | **+0,410** | **+0,404** | **+0,397** | **+0,354** | **+0,338** |

Lo scarto fra somma dei termini e cassa è al più $3{,}6\cdot10^{-15}$ USD per giro. Quattro osservazioni.

1. *Allargare $\delta$ non paga.* Passando da 0,05 a 0,20 % il margine quotato sale di $+0{,}29$ ma la selezione
   avversa peggiora di $-0{,}28$: quasi esattamente uno a uno. È la firma di fill che non dipendono dal nostro prezzo ma
   dal movimento dell'indice: siamo eseguiti quando l'indice è già oltre la quotazione, e allora ogni punto base di
   $\delta$ in più è un punto base in più di movimento già avvenuto. Il margine "contro il prezzo esterno al fill" è
   $-0{,}40\,\%$ per giro in tutte le celle.
2. *I fill sono quasi tutti dell'arbitraggista fantasma*: 87 % del nozionale d'ingresso e 84 % di quello d'uscita a
   $\delta=0{,}05\,\%$. Con indici la cui deviazione standard a un minuto è dell'ordine di $0{,}1\,\%$, un massimo oltre
   $F(1+\delta)(1+\varphi)$ arriva entro pochi minuti, prima di qualunque stampa reale. Perciò la probabilità di fill è
   1 — ma è una proprietà della regola, non del mercato (§5.4).
3. *Distribuzione asimmetrica.* Il 40 % dei giri è positivo, la mediana è $-0{,}19\,\%$, i quantili 5 % e 95 % sono
   $-0{,}90\,\%$ e $+3{,}64\,\%$, i cinque giri migliori rendono dal $+13$ al $+34\,\%$ del nozionale. I primi 12 giri
   fanno il 55 % del netto, i primi 30 l'88 %; tre monete (BRETT, MELANIA, BOME) il 67 %; 26 monete su 44 chiudono in
   positivo. Per mese il netto per giro va da $-0{,}08\,\%$ (luglio 2026, 182 giri) a $+1{,}2\,\%$ (dicembre 2025).
4. *Ipotesi B sul funding.* Se il tasso con orario $T$ valesse per l'ora che finisce in $T$, il netto scenderebbe a
   $+0{,}24$…$+0{,}27\,\%$ con limiti inferiori ancora positivi ($+0{,}03$…$+0{,}07$): un'ora di funding in meno all'inizio
   di ogni giro vale $0{,}15\,\%$, perché il segnale scatta sui picchi.

### 5.3 Fase 4 — portafoglio su 1000 USDT: **G3 fallisce**

Cella scelta in G2 ($\delta=0{,}05\,\%$, 100 USD), 263 giorni (2025-11-11 → 2026-07-31), NAV a mezzanotte UTC.

| leva per gamba | netto % al giorno | ES Newey–West | $t$ | MDE | IC 90 % (blocchi di 7 giorni) | crescita geometrica | drawdown massimo | giorni investiti | lordo medio / NAV | liquidazioni | giri | buy-and-hold | eccesso |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 | +0,0937 | 0,0161 | 5,83 | 0,0450 | [+0,0690; +0,1222] | +0,0934 | 1,18 % | 94 % | 0,42 | 0 | 652 | −0,265 ± 0,191 | +0,359 ± 0,191 |
| 3 | +0,0951 | 0,0161 | 5,91 | 0,0451 | [+0,0702; +0,1241] | +0,0949 | 1,11 % | 94 % | 0,44 | 0 | 692 | −0,265 ± 0,191 | +0,360 ± 0,191 |
| **5** | **+0,0947** | 0,0161 | 5,90 | 0,0450 | [+0,0694; +0,1237] | +0,0945 | 1,06 % | 94 % | 0,44 | 0 | 693 | −0,265 ± 0,191 | +0,360 ± 0,191 |

Soglia di G3: netto $\ge0{,}10\,\%$ al giorno a leva 5 e nessuna liquidazione a leva $\le3$. Misurato $+0{,}0947$:
**fallisce** per mezzo centesimo di punto, con la seconda condizione rispettata (**H4**: nessuna liquidazione a
nessuna leva, 4 trasferimenti fra venue, nessun ingresso rifiutato per capacità). NAV finale 1281,9 USDT.

Scomposizione, in percento del capitale iniziale al giorno (leva 5): margine quotato $+0{,}031$; selezione avversa
$-0{,}136$; base della copertura $+0{,}015$; costo della copertura $-0{,}050$; commissioni Kraken $-0{,}011$; funding
Kraken $+0{,}232$; funding Hyperliquid $+0{,}027$; conversione iniziale $-0{,}0004$; trasferimenti $-0{,}0017$; penali
$0$; totale $+0{,}107$ (la media dei rendimenti giornalieri è più bassa, $0{,}095$, perché è riferita a un NAV che
cresce). Lo scarto fra NAV e somma dei termini è nullo ($10^{-17}$).

Due cose da non leggere male.

- *La leva non è vincolante.* Con 100 USD per moneta e in media 5,3 posizioni aperte il lordo è il 44 % del NAV:
  leva 2, 3 e 5 danno lo stesso numero. Il mancato superamento di G3 dipende quindi anche dalla taglia, e la taglia è
  uscita da una regola di scelta (netto per dollaro di taglia) che non guarda all'uso del capitale. Per trasparenza,
  come dichiarato nell'emendamento 2, il portafoglio a leva 5 delle altre celle passate in G2 (**riportate, non sono
  il cancello**):

  | cella | netto % al giorno | ES | IC 90 % | drawdown massimo | lordo / NAV | liquidazioni |
  |---|---|---|---|---|---|---|
  | 0,05 %, 250 | +0,1975 | 0,0337 | [+0,148; +0,257] | 1,63 % | 0,86 | 0 |
  | 0,10 %, 100 | +0,0916 | 0,0163 | [+0,066; +0,121] | 1,61 % | 0,44 | 0 |
  | 0,10 %, 250 | +0,1898 | 0,0349 | [+0,136; +0,253] | 3,57 % | 0,85 | 0 |
  | 0,20 %, 100 | +0,0789 | 0,0167 | [+0,053; +0,109] | 2,28 % | 0,44 | 0 |
  | 0,20 %, 250 | +0,1616 | 0,0358 | [+0,103; +0,226] | 4,12 % | 0,87 | 0 |

  Con 250 USD il numero raddoppia ($+0{,}20\,\%$) e supererebbe la soglia di G3; resta cinque volte sotto il bersaglio,
  e resta fatto della stessa materia (§5.4). Non lo uso per riaprire il cancello: sarebbe una scelta fatta dopo aver
  visto il numero.
- *Il confronto con il buy-and-hold è largo ma poco informativo*: le monete hanno perso il 57 % nella finestra; una
  posizione coperta batte un mercato in discesa per costruzione. Il dato utile è la correlazione ($0{,}11$): il
  risultato non è beta mascherato.

### 5.4 Da dove viene il risultato (diagnosi *post hoc*, dichiarata come tale)

Questa sezione è stata calcolata **dopo** aver letto G2 e G3, sui giri della cella scelta; è descrittiva, non sposta
alcun cancello e non è una variante di salvataggio (va nella direzione pessimistica). È nel registro come
`crypto.thinbook.diagnosis`.

Chiamo **ora degenere** un'ora in cui il tasso relativo di Kraken con orario $T$ supera in modulo lo $0{,}1\,\%$ l'ora
($2{,}4\,\%$ al giorno) e ha **segno opposto** al premio medio del mark nell'ora $[T-1\mathrm h,T)$ che dovrebbe
generarlo. Nel funzionamento ordinario la formula del §2.1 lo esclude.

| | giri | giorni per giro | funding (K + H) | margine quotato | selezione avversa | base | costo copertura | commissioni | **netto** [IC 90 %] | giri positivi |
|---|---|---|---|---|---|---|---|---|---|---|
| giri senza ore degeneri | 534 | 1,92 | +0,586 | +0,117 | −0,503 | +0,061 | −0,189 | −0,040 | **+0,031** [−0,065; +0,147] | 32 % |
| giri con almeno un'ora degenere | 159 | 2,31 | +2,327 | +0,123 | −0,568 | +0,051 | −0,191 | −0,040 | **+1,702** [+1,228; +2,204] | 69 % |
| tutti | 693 | 2,01 | +0,985 | +0,118 | −0,517 | +0,058 | −0,190 | −0,040 | +0,415 | 40 % |

In dollari: $+16{,}8$ dai primi, $+270{,}6$ dai secondi, su $+287{,}4$. Tradotto sul capitale: $0{,}006\,\%$ al giorno
contro $0{,}103\,\%$.

**Negli stati ordinari il carry è il prezzo dell'esecuzione.** $0{,}586+0{,}117+0{,}061=0{,}764$ di incassi contro
$0{,}503+0{,}189+0{,}040=0{,}732$ di costi: pareggio, con intervallo che contiene lo zero. È l'equilibrio che
`DIRECTION.md` §2.6 aveva intravisto sui maker esistenti ("netto vicino a zero"), ritrovato qui con la copertura
esterna e le regole pessimistiche: **il funding dei libri sottili è, in media, il compenso di chi sopporta la
selezione avversa per fornire liquidità**, non un reddito in più. Il termine dell'identità che chiude la direzione è
la **selezione avversa** ($-0{,}50\,\%$ per giro), con il costo fisso della copertura ($-0{,}19\,\%$) a completare.
**H3** è respinta nella parte che conta: i fill arrivano, ma il margine contro il prezzo esterno, al netto della
selezione avversa, mangia il funding.

**Gli stati degeneri.** Sull'universo sono 1311 ore-simbolo su 407 552 (lo $0{,}32\,\%$; il 51 % delle ore con tasso
$\ge0{,}1\,\%$ l'ora), in 27 monete, 701 su BRETT, poi ZK 113, BOME 103, MELANIA 90, GRASS 60, GOAT 43. Il replay vi
passa 1059 ore su 32 656 in posizione (il 3,2 %) e vi incassa il 43 % del funding di Kraken. L'episodio più grande
(BRETT, 28 marzo – 4 aprile 2026, $+34\,\%$ del nozionale su un solo giro): tasso fermo a $+0{,}25\,\%$ l'ora, cioè
$+6\,\%$ al giorno *pagato dai long*, mentre il mark è fermo all'**1 % sotto l'indice** (il tetto della deviazione del
mark) e le poche stampe avvengono fra lo $0{,}9$ e il $2{,}5\,\%$ sotto l'indice. Un funding positivo con il prezzo
sotto l'indice è incompatibile con "tasso = premio / 8" letto sul mark. La spiegazione più semplice — **non
verificata** — è che la formula usi l'*impact mid* (prezzo medio per eseguire una quantità di riferimento sui due
lati) e che un lato del libro sia vuoto o lontanissimo: l'impact mid finisce dal lato opposto a quello dove si scambia.

Che cosa fa lì il replay: quota la lettera a $F(1+\delta)$, cioè un punto percentuale **sopra** il mercato di Kraken, e
viene eseguito lo stesso, perché la regola dell'arbitraggista fantasma guarda solo l'indice. In quello stato un
arbitraggista non comprerebbe da noi: sul libro c'è chi vende più in basso, e chi compra il perpetual diventa long e
paga il $6\,\%$ al giorno. La regola, pensata per aggiungere fill sfavorevoli, qui **regala liquidità che non esiste**.
Tre misure dello stesso fatto:

- ingressi avvenuti con il fantasma: 604 giri, netto $+0{,}47\,\%$; ingressi su **stampe reali**: 89 giri, netto
  $+0{,}02\,\%$;
- giri in cui la quotazione d'ingresso era oltre il libro di Kraken (più lontana dal mark del $q_{75}$ del simbolo,
  dal lato sbagliato): 158, il 92 % con ingresso fantasma, netto $+0{,}74\,\%$; gli altri 535: $+0{,}32\,\%$;
- togliendo dal netto il solo funding maturato nelle ore degeneri restano $46$ USD su $287$ ($+0{,}07\,\%$ per giro).

**E se si entrasse al prezzo di Kraken?** Ricalcolando *gli stessi giri* con la gamba Kraken eseguita da taker al mark
$\mp q_{75}$ all'ingresso e all'uscita (niente fantasma, niente fill passivi; stessa copertura e stesso funding):

| | giri | netto del replay | netto "taker al mark" [IC 90 %] |
|---|---|---|---|
| senza ore degeneri | 534 | +0,031 | +0,025 [−0,073; +0,132] |
| con ore degeneri | 159 | +1,702 | +1,340 [+0,879; +1,833] |
| tutti | 693 | +0,415 | +0,327 [+0,182; +0,487] |

Negli stati ordinari nulla cambia (zero in entrambi i modi: la versione taker è, come previsto, un pareggio). Negli
stati degeneri il numero resta grande, ma **non è una misura di ciò che si può eseguire**: nel 25 % di quelle ore il
mark è al tetto dell'$1\,\%$, quindi è un prezzo censurato e il libro vero può stare più lontano; nell'episodio BRETT
le stampe sono fra $0{,}3$ e $1{,}5\,\%$ peggiori del mark per lato, il che porterebbe quei giri fra $+0{,}7$ e
$-1{,}7\,\%$; e con 18 stampe l'ora non si sa se un ordine da 100 USD trovi una controparte. Le stampe in quelle ore
non mostrano restrizioni evidenti (ordini *reduce-only*: 12 % dei taker e 14 % dei maker, contro 17 % e 7 % altrove).
Chi paga quel funding, e perché non chiude, questa sessione non lo sa.

### 5.5 Esito

| | Esito | Misura |
|---|---|---|
| H1 | confermata, ma concentrata | differenziale $+1{,}03\,\%$ per operazione di 2 giorni; 13 monete con segnale frequente; mediana dell'universo $\lvert f^K\rvert=0{,}08\,\%$ al giorno |
| H2 | confermata (descrittiva) | gamba di prezzo ai mark $+0{,}27\,\%$ per operazione, a favore |
| H3 | **respinta** negli stati ordinari; indeterminata in quelli degeneri | netto per giro $+0{,}03\,\%$ $[-0{,}07;+0{,}15]$ senza ore degeneri; selezione avversa $-0{,}50\,\%$ |
| H4 | confermata | nessuna liquidazione a leva 2, 3, 5; drawdown massimo 1,1 % |
| G1 | passa | $+0{,}438\,\%$ per giorno in posizione (soglia 0,10); 13 monete (soglia 10) |
| G2 | passa formalmente; non robusto | 6 celle su 6; ma l'87 % degli ingressi è fantasma e il 94 % del netto viene dagli stati degeneri |
| G3 | **fallisce** | $+0{,}0947\,\%$ al giorno a leva 5 (soglia 0,10); nessuna liquidazione |
| Fase 5 | non eseguita | un cancello è fallito; le sensibilità già calcolate (ipotesi B) sono nel §5.2 |

**Esito dichiarato in anticipo: sotto $0{,}1\,\%$ al giorno o un cancello fallito → direzione chiusa.** Il termine
dell'identità che la chiude è la selezione avversa: il funding dei perpetual sottili di Kraken, incassato quotando
attorno all'indice e coprendosi fuori, vale quanto costa farsi eseguire. Nessuna bozza di protocollo per la verifica
finale: non c'è un risultato da confermare.

## 6. Audit e test

**Audit avversario (Opus, a codice fermo, su dati sintetici, prima di qualunque risultato).** Nessun look-ahead trovato
nelle decisioni e nelle quotazioni; contabilità riprodotta a mano a $10^{-14}$ nei due versi (due fill nello stesso
minuto, fill nella finestra dell'ordine vecchio, ore di funding mancanti, uscita mista passiva e da taker). Corretto
prima di leggere i risultati (emendamento 2 del registro):

| Rilievo | Correzione |
|---|---|
| una liquidazione chiudeva ai prezzi dell'ora successiva: un picco rientrato costava quasi nulla | chiusura ai prezzi **peggiori dell'ora che l'ha fatta scattare** su entrambe le gambe, più la perdita del margine di mantenimento; controllo anche nell'ultima ora |
| la capacità era verificata solo all'apertura, non per chi continua a quotare | richiesta di nuovo a ogni ora ("start (or continue)") |
| dopo una liquidazione un simbolo poteva rientrare nella stessa ora; episodi d'ingresso non chiusi | corretti |
| direzione del taker sconosciuta trattata come vendita | vale 0 e non riempie nulla (nei dati: mai successo) |
| stampe non di libro (`Assignment`, `Unwind`) | escluse (183 255) |
| senza candela dell'indice il riferimento della copertura era il nostro prezzo | è il prezzo della stampa |
| convenzioni non verificate (orario delle candele, orario e unità del funding) | verificate sui dati (§3) |

Aggiunte dall'audit come avvertenze o sensibilità: modello del prezzo di copertura (sensibilità $+10$ punti base per
gamba), ipotesi B riportata accanto ad A, portafoglio per ogni cella passata, lotti minimi non modellati (massimo
lotto × prezzo nell'universo: 4,6 USD, BCH), minimo di 10 USD su Hyperliquid, riconversione finale in USDT
($0{,}10\,\%$ una volta), effetto della nostra quotazione sul premio.

**Che cosa l'audit non ha visto, e io nemmeno, prima dei risultati:** che la regola dell'arbitraggista fantasma, scritta
per essere pessimistica, diventa *generosa* quando il perpetual scambia lontano dall'indice dal lato opposto alla
nostra quotazione (§5.4). È la falla più importante dello studio ed è emersa solo guardando da dove veniva il netto.

**Test** (`backend/tests/test_crypto_thinbook_{data,replay,boundaries}.py`, 118 con `test_crypto_no_orders.py`; nessuna
rete): parser con taglio alla lettura e riga sentinella; paginazione, ripresa, unione con il seme; un giro costruito a
mano che torna a $10^{-9}$ in ogni termine, nei due versi; regola di fill stretta (una stampa *al* nostro prezzo non
esegue), latenza a 4,999 e 5,000 s, ordine vecchio; **invarianza al troncamento**: sostituendo tutti i dati dall'ora
$K$ in poi, decisioni e fill precedenti non cambiano (un look-ahead di un'ora iniettato nel segnale viene preso);
funding A/B e convenzione del minuto; capacità, liquidazione (anche su un picco rientrato), trasferimenti con ritardo;
purezza dei moduli per AST. L'unica chiamata POST ammessa nell'albero `crypto` è `net.hyperliquid_info`, con lista
bianca `{meta, fundingHistory, candleSnapshot}` fissata nel test.

## 7. Che cosa non è verificato

- **L'eseguibilità negli stati degeneri**, cioè la sola parte del risultato diversa da zero: servirebbe il libro
  ordini. Non è verificata nemmeno la causa di quegli stati (lettura della formula sull'impact mid: congettura).
- **Il modello del prezzo di copertura**: indice Kraken × (1 + premio medio orario di Hyperliquid), al prezzo peggiore
  del minuto. Errore istantaneo misurato su candele orarie: $0{,}08\,\%$ in media, $0{,}27\,\%$ al 99 %; il libro di
  Hyperliquid nei movimenti rapidi non è osservato. Il minimo d'ordine di 10 USD non è modellato.
- **Ordini oltre il libro.** Il 9 % del nozionale è eseguito a una quotazione che, stando all'ultima stampa del lato
  opposto, stava oltre il libro di Kraken: un ordine reale sarebbe stato eseguito subito da taker. La sensibilità
  "commissione taker su ogni fill" dell'emendamento 1 non è stata eseguita (fase 5 non raggiunta); varrebbe
  $-0{,}06\,\%$ per giro.
- **L'effetto del nostro ordine** sul premio e sul funding, la coda, i lotti minimi, la riconversione finale.
- **A quale ora si applica il tasso**: documentazione letta solo nel riassunto di un motore di ricerca (pagina 403);
  ipotesi A coerente, ipotesi B riportata.
- **Collaterale.** Il valore nullo di USDT come collaterale per i clienti SEE viene da una fonte secondaria
  (CryptoSlate); modellato con un costo di conversione dello $0{,}10\,\%$, non verificato sul conto.
- **Universo ex post**: elenco strumenti e margini di oggi, mediana di liquidità sull'intera finestra; i perpetual
  ritirati mancano. Una sola fase di mercato (monete $-57\,\%$ in 263 giorni).
- **Selezione in campione**: cella scelta fra sei sugli stessi dati; tutta la finestra era già stata guardata in
  `DIRECTION.md`. Nessun dato dal 2026-08-01 è stato letto, e nessuna verifica confermativa è stata fatta.
- **Accessi, fiscalità, regole** (Kraken per residenti italiani, ESMA 2:1, Hyperliquid): come in `DIRECTION.md` §7.

## 8. Che cosa farei dopo

1. **Non spendere la verifica finale su questa strategia.** Il colpo unico sui dati dal 2026-08-01 va tenuto per
   un'ipotesi che abbia superato i cancelli; questa non li ha superati.
2. **Lo stato degenere è un'ipotesi nuova**, da trattare come tale: *quando il tasso di Kraken è al tetto con segno
   opposto al premio del mark, a che prezzo si apre e si chiude davvero una posizione da 100 USD, e il funding incassato
   lo supera?* Ha una scala naturalmente piccola (qualche moneta, qualche settimana l'anno: sui 263 giorni, $0{,}10\,\%$
   al giorno su 1000 USDT nel caso migliore), quindi non è la strada per l'$1\,\%$; ma è l'unico punto in cui i dati non
   dicono "zero". Si misura solo con il **libro ordini**: i registratori sul portatile vanno puntati su Kraken Futures
   (libro, ticker con `fundingRate` e `fundingRatePrediction`, stampe) per i perpetual sottili, più il libro di
   Hyperliquid per le stesse monete. Tutto ciò che registrano è periodo riservato: prima si scrive il protocollo
   (definizione di ora degenere, regola d'ingresso al libro, soglie), poi si legge una volta sola.
3. **Leggere la documentazione di Kraken sull'impact mid** con il libro a un solo lato, e capire chi paga in quegli
   stati: se sono posizioni residue minuscole, il reddito non esiste oltre qualche decina di dollari.
4. Sul bersaglio generale: questa è la terza direzione (dopo F1 e C1) in cui un reddito lordo dell'ordine giusto si
   rivela **il prezzo di un costo** — del rischio di prezzo in F1, della selezione avversa qui. È coerente con
   `CEILING_THEORY.md`: dove non c'è informazione, il rendimento atteso netto di chi fornisce un servizio è il costo di
   quel servizio. L'$1\,\%$ al giorno richiederebbe un vantaggio di costo (latenza, commissioni, capitale) che un conto
   da 1000 USDT non ha, oppure un'anomalia di regole come quella del punto 2, piccola per natura.

## Appendice — riprodurre

```bash
cd backend
../venv/bin/pip install -r requirements-datakit.txt        # pyarrow
../venv/bin/python -m crypto.thinbook fetch --stage all     # oppure copiare thinbook_v1/ in data/crypto/thinbook/v1
../venv/bin/python -m crypto.thinbook map
../venv/bin/python -m crypto.thinbook replay
../venv/bin/python -m crypto.thinbook portfolio --delta 0.0005 --size 100
../venv/bin/pytest tests/test_crypto_thinbook_data.py tests/test_crypto_thinbook_replay.py tests/test_crypto_thinbook_boundaries.py tests/test_crypto_no_orders.py -q
../venv/bin/python -m research.registry verify ../docs/crypto/thinbook/registry_thinbook.jsonl
```

Registro dello studio (27 righe): pre-registrazione, emendamenti 1 e 2 (prima di ogni risultato), mappa, 12 celle del
replay, G2, 3 portafogli, G3, diagnosi *post hoc*, 5 portafogli riportati. Tempi: scarico circa 80 minuti (la gamba
lenta sono le 23,7 milioni di stampe), mappa 20 s, replay delle 12 celle 30 s, un portafoglio 10 s, su 4 core.
Ambiente: Python 3.13, numpy 2.5, pandas 3.0, pyarrow 26.0.1, scipy 1.18, httpx 0.28.

