# Funding da libro sottile: misura nel caso pessimistico

Data: 2026-11-14. Ramo `research/thinbook`. Studio esplorativo sulla finestra $2025$-$11$-$11\le t<2026$-$08$-$01$;
i dati dal 2026-08-01 non sono mai stati letti (taglio alla lettura, nel parser). Nessun ordine, nessuna chiave,
nessun endpoint di conto. Codice: `backend/crypto/thinbook/`; registro: `docs/crypto/thinbook/registry_thinbook.jsonl`
(catena di hash; `python -m research.registry verify docs/crypto/thinbook/registry_thinbook.jsonl`); dataset congelato:
`thinbook_v1/` nel repository `quantdesk-data`.

<!-- RESULTS:SUMMARY -->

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
vale tipicamente $10^3$–$10^4$ USD) il costo fisso di presidiare il libro supera la rendita per chiunque non sia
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

<!-- RESULTS:DATA -->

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

<!-- RESULTS:BODY -->
