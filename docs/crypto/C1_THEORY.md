# C1 — Market making passivo non stazionario: teoria

Stato: C1 (teoria e strumenti, validati su dati sintetici con verità nota). Nessun ordine reale, nessuna chiave,
nessuna API privata. Sui dati veri gli strumenti li esegue l'utente.
Codice: `backend/models/market_making/` (matematica pura), `backend/crypto/mm/` (replay, CLI).
Test: `backend/tests/test_crypto_mm_*.py`. Le sezioni qui sotto sono citate nei docstring del codice.

Domanda del percorso B: su coppie poco liquide lo spread catturato con ordini passivi paga selezione avversa,
commissioni e rischio d'inventario? Questo documento costruisce le grandezze che rispondono (identità del P&L,
modello di fill sotto la regola rigida, quotazione ottimale non stazionaria, markout, limite di fattibilità,
protocollo statistico). Uno zero ben misurato è un risultato valido.

## 0. Legenda, fonti, notazione, ipotesi

**Etichette.**
- **DIMOSTRATO**: dimostrazione completa in questo documento, oppure rimando puntuale a un enunciato letto sulla
  fonte primaria con le ipotesi controllate.
- **DERIVATO FORMALMENTE**: calcolo corretto, con un passaggio non rigoroso dichiarato (asintotica formale, scambio
  di limiti, teorema citato senza ricontrollarne tutte le ipotesi).
- **VERIFICATO NUMERICAMENTE**: controllato dai test indicati (seed fissi); nessuna dimostrazione.
- **CONGETTURA**: plausibile, né dimostrato né verificato.

**Fonti.** Ho verificato le formule sulla fonte primaria quando era raggiungibile dal sandbox (arXiv sì; siti di
università ed editori no).

| Fonte | Stato della verifica |
|---|---|
| Guéant, Lehalle, Fernandez-Tapia, *Dealing with the inventory risk*, Math. Financ. Econ. 7 (2013); arXiv:1105.3115v5 | **Letta per intero.** Modello (§2), HJB, Prop. 1 (cambio di variabili), Prop. 2 (soluzione $v=e^{-M(T-t)}\mathbf 1$), Teo. 1 (quote ottimali), Teo. 2 (asintotica, autovettore di $M$), Prop. 3 (approssimazione gaussiana), Prop. 4 (drift), Prop. 5 (impatto/selezione avversa), nota 8 (approssimazioni di Avellaneda–Stoikov). Le formule del codice coincidono con queste. |
| Bacry, Mastromatteo, Muzy, *Hawkes processes in finance*, Market Microstructure and Liquidity 1 (2015); arXiv:1502.04592 | **Letta** nelle parti usate: Prop. 1 (stazionarietà, raggio spettrale di $\lVert\Phi\rVert<1$), Prop. 4 (momenti del primo e secondo ordine, eq. 21–23), Esempio 3 (bivariato esponenziale), eq. (64). |
| Avellaneda, Stoikov, *High-frequency trading in a limit order book*, Quant. Finance 8 (2008) | **Non letta** (non è su arXiv; host dell'editore e delle università bloccati dal proxy). Uso solo il modello come riformulato in GLFT §2 e le approssimazioni AS riportate nella nota 8 di GLFT. |
| Cartea, Jaimungal, Ricci, *Buy low, sell high: a high frequency trading perspective*, SIAM J. Financial Math. 5 (2014) | **Non letta** (stesso motivo; non è su arXiv). L'unico contenuto usato è la descrizione che ne dà GLFT §1 (dinamica più ricca degli ordini a mercato, impatto, selezione avversa, $\alpha$ prevedibile, approssimazioni al primo ordine di Taylor). **Nessuna formula di CJR è usata nel codice.** |
| Cartea, Jaimungal (e Penalva), *Algorithmic and High-Frequency Trading* (CUP 2015) e articoli collegati | **Non letti.** Citati solo come contesto; nessuna formula usata. |

**Notazione.** Tempo in secondi. $b_t,a_t$ migliori prezzi, $m_t=(b_t+a_t)/2$ mid (costante a tratti, càdlàg,
dagli aggiornamenti `bookTicker`); $m_{t-}$ è il mid dell'ultimo aggiornamento con timestamp **strettamente**
minore di $t$. Lato di un nostro fill $s=+1$ (compriamo: il nostro bid è stato colpito), $s=-1$ (vendiamo).
Aggressore di un trade: $+1$ taker compratore, $-1$ taker venditore. Profondità relativa al mid.

**Ipotesi globali** (richiamate per nome).
- **(H1) Dati.** Sequenze di trade $(t,p,q,\text{aggressore})$ e di aggiornamenti top-of-book $(t,b,a)$ su un
  orologio comune (§6.1); nessun trade mancante nei periodi osservati (i *gap* del registratore sono esclusi).
- **(H2) Priorità prezzo-tempo.** Un ordine taker consuma i livelli dal prezzo migliore; a parità di prezzo
  nell'ordine d'arrivo.
- **(H3) Piccolezza / controfattuale.** I nostri ordini non cambiano né gli ordini taker (dimensione, prezzo
  limite, tempo) né le quote degli altri.
- **(H4) Martingala.** Oltre l'orizzonte $\tau$ del markout il mid è una martingala rispetto alla filtrazione che
  contiene i nostri fill.

## 1. Identità esatta del P&L

Siano $X_t$ la cassa, $Q_t$ l'inventario, fill $j=1,\dots,J$ ai tempi $t_j\in(0,T]$ con lato $s_j$, quantità
$q_j>0$, prezzo $p_j$, commissione $\varphi_j$ (in valuta di quotazione; negativa se rebate), funding pagato $F$
(perpetual; $0$ sullo spot). Valore marcato al mid: $V_t=X_t+Q_tm_t$; P&L $\Pi_T:=V_T-V_0$.

**Proposizione 1.1 (DIMOSTRATO).** Per qualunque scelta di riferimenti reali $\tilde m_j$ (mid al fill) e
$\tilde\mu_j$ (mid all'orizzonte)
$$
\Pi_T=\underbrace{Q_0(m_T-m_0)}_{\text{inventario iniziale}}
+\underbrace{\sum_j s_jq_j(\tilde m_j-p_j)}_{\text{spread catturato}}
+\underbrace{\sum_j s_jq_j(\tilde\mu_j-\tilde m_j)}_{\text{markout}}
+\underbrace{\sum_j s_jq_j(m_T-\tilde\mu_j)}_{\text{inventario residuo}}
-\sum_j\varphi_j-F .
$$
*Dimostrazione.* $X_T=X_0-\sum_j s_jq_jp_j-\sum_j\varphi_j-F$ e $Q_T=Q_0+\sum_j s_jq_j$. Quindi
$\Pi_T=Q_0(m_T-m_0)+\sum_j s_jq_j(m_T-p_j)-\sum_j\varphi_j-F$, e
$m_T-p_j=(\tilde m_j-p_j)+(\tilde\mu_j-\tilde m_j)+(m_T-\tilde\mu_j)$ (somma telescopica). $\square$

L'identità è algebrica: vale per ogni scelta dei riferimenti; l'interpretazione richiede quelle canoniche
$\tilde m_j=m_{t_j-}$ (mid pre-trade, osservabile) e $\tilde\mu_j=m_{u_j}$ con $u_j=\min(t_j+\tau,T)$. Con
$Q_0=0$ e $F=0$ si ritrova la formula del brief. Il termine "markout" include l'impatto immediato del trade che ci
ha colpito (perché $\tilde m_j$ è pre-trade). *Verifica numerica:* 200 sequenze casuali (lati, quantità lognormali,
rebate, $Q_0\neq0$, funding), errore relativo $\le10^{-12}$ (`test_crypto_mm_pnl.py`).

**Corollario 1.2 (affettatura giornaliera, DIMOSTRATO).** Se il giorno $d$ è $[T_{d-1},T_d)$, $Q^{(d)}_0=Q_{T_{d-1}}$
e gli orizzonti sono troncati alla fine del giorno ($u_j=\min(t_j+\tau,T_d)$), allora
$\Pi_{[0,T]}=\sum_d\Pi_d$, con ogni $\Pi_d$ decomposto dalla Prop. 1.1. *Dim.:* $\Pi_d=V_{T_d}-V_{T_{d-1}}$, somma
telescopica dei $V$; ogni addendo soddisfa la Prop. 1.1 con l'inventario iniziale del giorno. $\square$

**Funding (perpetual).** $F=\sum_k Q_{\tau_k}P^{\text{mark}}_{\tau_k}r_k$ sugli istanti di regolamento $\tau_k$
(convenzione $r>0$: i long pagano gli short — convenzione standard, **non** riletta sui documenti ufficiali in
questo lavoro). Se il replay non riceve i dati di funding, $F$ non è incluso e il report lo dichiara.

**1.3 Rendimento giornaliero e confronto con il buy-and-hold.** Con capitale $C$:
$$R_d=\Pi_d/C,\qquad R^{BH}_d=m_{e_d}/m_{s_d}-1,\qquad D_d=R_d-R^{BH}_d,$$
dove $R^{BH}_d$ è il rendimento del capitale interamente investito nell'asset al mid d'inizio giorno $s_d$, senza
costi. $D_d$ è la metrica d'edge dell'utente; $R_d$ (lordo) e $R_d^{\text{net}}$ (solo se le fee sono note).

**Osservazione 1.3 (potenza, aritmetica DIMOSTRATA, numeri illustrativi).** Un market maker con
$|Q_tm_t|\ll C$ ha $\operatorname{Cov}(R_d,R^{BH}_d)\approx0$, quindi
$\operatorname{Var}D_d\approx\operatorname{Var}R_d+\sigma_d^2$ con $\sigma_d$ volatilità giornaliera dell'asset.
L'effetto minimo rilevabile (test bilaterale al 5 %, potenza 80 %) su $T$ giorni è almeno
$(z_{0.975}+z_{0.80})\,\sigma_d/\sqrt T\approx2{,}8\,\sigma_d/\sqrt T$: con $\sigma_d=3\%$ e $T=60$ vale circa
$1{,}1\%$ al giorno. **Il confronto con il buy-and-hold non ha potenza per edge sotto ~1 %/giorno su campioni di
sviluppo**; per questo il protocollo (§6) usa come endpoint primario $\overline{R}$ contro la policy nulla
("non quotare", $R\equiv0$), la cui varianza è solo quella della strategia, e riporta $D$ con il suo MDE.

## 2. Modello di fill sotto la regola rigida

**2.1 Eventi osservabili.**

**Definizione 2.1 (sweep).** Uno *sweep* è una sequenza massimale di trade consecutivi con lo stesso timestamp
di borsa e lo stesso aggressore (un ordine taker che attraversa più livelli è stampato come più trade/aggTrade
allo stesso istante). La sua profondità relativa è
$D=(m_{t-}-p_{\min})/m_{t-}$ se l'aggressore vende, $D=(p_{\max}-m_{t-})/m_{t-}$ se compra; il volume *attraverso*
un prezzo $b$ è $V_<(b)=\sum_{p_i<b}q_i$ (lato bid). Due taker distinti nello stesso millisecondo vengono fusi:
l'aggregazione è conservativa per il conteggio (sottostima il numero di eventi).

**Definizione 2.2 (trade-through a distanza $\delta$).** Un nostro bid al prezzo $b=m(1-\delta)$, *vivo* da $\ell$
(decisione $+$ latenza), subisce un trade-through al tempo $t>\ell$ se in $t$ c'è uno sweep venditore con
$p_{\min}<b$; simmetrico per l'ask ($p_{\max}>a$, aggressore compratore). Il *tocco* è $p_{\min}=b$.

**Proposizione 2.3 (limiti inferiore e superiore, DIMOSTRATO sotto H1–H3).** Sia un nostro bid di quantità $q$ al
prezzo $b$, vivo su $(\ell,c]$ ($c$ = istante in cui la cancellazione diventa effettiva). Allora
$$\{\exists\text{ sweep venditore in }(\ell,c]\text{ con }p_{\min}<b\}\subseteq\{\text{il nostro ordine è eseguito, almeno in parte}\}\subseteq\{\exists\text{ sweep venditore con }p_{\min}\le b\},$$
e nel primo caso la quantità eseguita è almeno $\min(q,V_<(b))$.

*Dimostrazione.* (Superiore) un'esecuzione del nostro bid avviene al suo prezzo $b$ contro un taker venditore con
limite $\le b$. Per (H3) quel taker esiste anche nei dati osservati (senza il nostro ordine) e, per (H2), nei dati
osservati ha stampato al prezzo $b$ (su altri ordini a $b$) o più in basso (se a $b$ non c'era altro): quindi c'è
una stampa $\le b$. (Inferiore) se nei dati osservati uno sweep stampa a prezzi $<b$, per (H2) ha consumato
**tutta** la coda a $b$ (visibile e nascosta) prima di scendere; aggiungendo il nostro ordine in fondo alla coda a
$b$ (caso peggiore), lo stesso taker (H3) consuma la coda originale e poi, invece di stampare $V_<(b)$ sotto $b$,
esegue prima il nostro ordine fino a $\min(q,V_<(b))$. $\square$

Conseguenze per il simulatore: la regola principale (fill solo attraverso, mai al tocco, mai entro la latenza) è un
**limite inferiore** della probabilità di fill; "fill dell'intero ordine al prezzo limite" è esatto se
$V_<(b)\ge q$, altrimenti sovrastima la quantità (non il P&L per unità). La variante `volume_through`
(quantità $\min(q,V_<)$) è più severa; `touch` (fill anche al tocco, cioè davanti a tutta la coda) è il limite
superiore e appare solo come analisi di sensibilità etichettata. La regola ignora la concorrenza di altri market
maker per le stesse stampe solo nella direzione conservativa: se lo sweep passa sotto $b$, tutti a $b$ sono eseguiti.

**Osservazione 2.3-bis (print aggregati: `aggTrade` sui futures USDⓈ-M; aggiunta 2026-11-11).** Sui futures USDⓈ-M
non esiste lo stream del trade grezzo (`@trade`): il registratore usa `<sym>@aggTrade` e il bulk offre `aggTrades`.
Secondo la descrizione ufficiale dello stream (SDK Binance, letta il 2026-11-11) un aggTrade "aggrega i fill con
stesso prezzo e stesso lato del taker, ogni 100 ms". Sia $\mathcal R=\{(t_i,p_i,q_i,g_i)\}$ l'insieme dei fill grezzi
e sia un print aggregato $(T,p,Q,g)$ l'unione di fill $i\in I$ con $p_i=p$ e $g_i=g$ per ogni $i\in I$, con
$Q=\sum_{i\in I}q_i$ e $T\in\{t_i\}_{i\in I}$ (il tempo di *un* costituente, primo o ultimo: quale dei due è **non
verificato**).

1. *(DIMOSTRATO)* **Prezzi e volumi sono invarianti.** I prezzi stampati sono esattamente quelli dei fill, quindi
   $p_{\min},p_{\max}$ di ogni insieme di print che copre gli stessi fill sono invariati, e
   $\sum_{p<b}Q=\sum_{p_i<b}q_i=V_<(b)$. La variante `volume_through` (sottrazione sequenziale di $\min(\text{residuo},Q)$
   per print attraverso) esegue la stessa quantità totale $\min(q,V_<(b))$ che con i fill grezzi.
2. *(DIMOSTRATO sotto l'ipotesi su $T$)* **Il limite inferiore resta tale.** Ogni punto $(T,p,g)$ di un print
   aggregato appartiene all'insieme dei punti $(t_i,p_i,g_i)$ dei fill grezzi: è un fill reale. La regola attraverso
   decide il fill solo da punti $(t,p,g)$ e dalla finestra $(\ell,c]$; quindi
   $\{\text{fill con aggTrade}\}\subseteq\{\text{fill con trade grezzi}\}\subseteq\{\text{fill reale}\}$
   (Prop. 2.3). Il simulatore con aggTrade è **al più** conservativo quanto quello con i grezzi: un fill grezzo
   intermedio dello stesso aggregato che cade in $(\ell,c]$ non è visibile se il print ha $T$ fuori dalla finestra;
   la perdita è confinata ai bordi $\ell$ e $c$, entro la finestra di aggregazione (100 ms), e se la finestra
   $(\ell,c]$ contiene tutti i print dell'evento l'insieme dei fill coincide con quello dei grezzi.
3. *(DERIVATO FORMALMENTE, non un teorema)* **Orologio `rx`.** Con il tempo di ricezione (§6.1(v)) il print è emesso
   a fine finestra, quindi $rx\ge t_i$ per ogni costituente: un aggTrade non è mai anticipato rispetto al suo fill
   reale. Rispetto al book (`bookTicker`, in tempo reale) i trade subiscono però un ritardo *aggiuntivo* di al più 100 ms:
   è l'unica asimmetria nuova. Con latenze simulate $L\ge200$ ms (la griglia è 50 / 200 / 1000 ms) è di secondo
   ordine; con $L=50$ ms la garanzia del punto 2 vale a meno di una finestra di 100 ms e il risultato a 50 ms su dati
   `rec` usdm va letto con questa riserva.
4. **Cosa cambia davvero: i conteggi per l'intensità, non il regolamento dei fill.** Il simulatore regola i fill sui
   print; il conteggio degli sweep serve solo alla calibrazione di $\hat A,\hat k$ (quindi alle quote di P1/P2).
   Con aggTrade (i) più taker distinti allo stesso prezzo nella stessa finestra sono fusi $\Rightarrow$ sottostima; (ii) un taker
   che attraversa più livelli produce un aggTrade per livello e, con tempo `rx` (messaggi distinti), ogni livello è
   contato come un evento a sé $\Rightarrow$ sovrastima, come già accade per i trade grezzi dello spot. Il segno netto non è
   determinato. **Calibrazione e replay devono usare la stessa sorgente** (`--source rec`: aggTrade per usdm;
   bulk: `--trades-dataset aggTrades`), mai mischiata con i `trades` grezzi del bulk.
5. *(VERIFICATO NUMERICAMENTE)* `tests/test_crypto_mm_fill_model.py::test_aggtrade_prints_keep_the_strict_rule_a_lower_bound`
   (seed fisso; aggregazione per prezzo e lato entro 100 ms; $T$ = primo e ultimo costituente): in ogni caso
   $\{\text{fill aggTrade}\}\subseteq\{\text{fill grezzi}\}$, $V_<(b)$ coincide, e con la finestra che copre tutto
   l'evento i due insiemi coincidono.

**2.2 Forma dell'intensità.** Sia $N^b(\delta,t)$ il numero di sweep venditori con $D>\delta$ fino a $t$ e
$\lambda^b(\delta,t)$ la sua intensità (lato ask analogo). Ipotesi di lavoro, come in Avellaneda–Stoikov/GLFT:
$$\text{(I)}\qquad\lambda(\delta,t)=A(t)\,e^{-k(t)\delta},\qquad\delta\ge\delta_0 .$$

**Lemma 2.4 (DIMOSTRATO).** (I) con arrivi di Poisson equivale a: gli sweep con $D>\delta_0$ formano un processo di
Poisson di intensità $\Lambda_0(t)=A(t)e^{-k(t)\delta_0}$ con marche $D-\delta_0$ indipendenti, $\sim\mathrm{Exp}(k(t))$.
*Dim.:* $\lambda(\delta,t)/\lambda(\delta_0,t)=e^{-k(t)(\delta-\delta_0)}=P(D>\delta\mid D>\delta_0)$ è la funzione
di sopravvivenza della marca; il thinning indipendente di un processo di Poisson marcato è di Poisson. $\square$

*Limiti della forma (I).* Ogni colpo al miglior bid ha $D\approx s/2$ (mezzo spread): la massa della distribuzione
delle profondità sta sulla griglia dei tick e (I) non può valere sotto il mezzo spread tipico, dove $\lambda$ è
piatta. Quindi $\delta_0\ge$ mezzo spread tipico e sotto $\delta_0$ si usa il tasso empirico. Alternative: (a) legge
di potenza $\lambda=A(1+\delta/\delta_\ast)^{-\alpha}$ (code pesanti delle dimensioni degli ordini — CONGETTURA per
queste coppie); (b) tasso non parametrico $\hat\lambda(\delta)=\#\{D>\delta\}/W$. La forma esponenziale serve solo
alla linearizzazione di §3; la forma $\theta$ (Prop. 3.1) e il risolutore alle differenze finite accettano
qualunque $\lambda(\delta)$. Diagnostica in `fill_model.py`: KS delle marche ($\mathrm{Exp}(\hat k)$, p-value
conservativo perché $k$ è stimato) e teorema del cambio di tempo.

**2.3 Stimatore causale a verosimiglianza locale.** Con un nucleo $w\ge0$ e i soli eventi osservati
$$\ell_w(\Lambda_0,k)=\sum_iw_i\big[\log\Lambda_0+\log k-k(d_i-\delta_0)\big]-\Lambda_0W,\qquad W=\int w(s)\,ds\ (\text{solo tempo osservato}).$$

**Proposizione 2.5 (DIMOSTRATO).** Se $n_w=\sum w_i>0$ e $s_w=\sum w_i(d_i-\delta_0)>0$, l'unico massimo è
$\hat k=n_w/s_w$, $\hat\Lambda_0=n_w/W$, $\hat A=\hat\Lambda_0e^{\hat k\delta_0}$. Con il nucleo causale
$w(s)=e^{-(t-s)/h}\mathbf 1_{s<t}$ le statistiche si aggiornano in $O(1)$:
$n_w\leftarrow e^{-\Delta/h}n_w+1$, $s_w\leftarrow e^{-\Delta/h}s_w+(d-\delta_0)$,
$W\leftarrow e^{-\Delta/h}W+h(1-e^{-\Delta/h})$ (solo se l'intervallo è osservato).
*Dim.:* $\partial_{\Lambda_0}\ell=n_w/\Lambda_0-W$, $\partial_k\ell=n_w/k-s_w$; l'Hessiano è
$\operatorname{diag}(-n_w/\Lambda_0^2,-n_w/k^2)\prec0$; le ricorsioni seguono da $w(t+\Delta-s)=e^{-\Delta/h}w(t-s)$. $\square$

**Fit degenere (regola, DEFINITO — non è un teorema).** $\hat k=n_w/s_w$ con $s_w=\sum w_i(d_i-\delta_0)$ esplode quando
le profondità si addensano appena sopra $\delta_0$ (tipico delle coppie a spread largo: i colpi al migliore prezzo
stanno sulla griglia dei tick, quindi $d_i-\delta_0\approx$ frazioni di tick) o quando $s_w\to0$ (blocchi con pochi
eventi o con pesi decaduti); allora $\hat A=\hat\Lambda_0e^{\hat k\delta_0}$ supera il range di float64
($k\delta_0>709{,}78$). Un fit con $k\delta_0>700$, $\log\hat A>700$, $s_w\le0$ o somme non finite è dichiarato
*degenere*: `ExpFit.degenerate=True`, $A,k$ e gli intervalli NaN, motivo e somme $(n,s,W)$ nel risultato; nessuna
eccezione e nessun valore di ripiego. `select_bandwidth` esclude dalla classifica le bande con un blocco degenere e le
elenca in `skipped`; se lo sono tutte, o se il fit globale di un lato lo è, `calibrate` si ferma con
`CalibrationError` (simbolo, finestra, $n$, $\delta_0$, $(n,s,W)$). Gli estremi di un intervallo oltre il range sono
`inf` espliciti, non errori. (La causa sui dati reali di SKLUSDT è la diagnosi più plausibile, non verificata: i dati
non sono accessibili da qui.)

**Proposizione 2.6 (bersaglio dello stimatore; DIMOSTRATO per $\Lambda_0$, DERIVATO per $k$).** Se gli sweep sono
di Poisson con $\Lambda_0(s)$ e $k(s)$ deterministici: $E[n_w]=\int w\Lambda_0$ (formula di Campbell), quindi
$E\hat\Lambda_0=\bar\Lambda_0:=\int w\Lambda_0/\int w$ **esattamente**; $\hat k\to\bar k:=\int w\Lambda_0/\int w\Lambda_0k^{-1}$
(media armonica pesata da $\Lambda_0$) per legge dei grandi numeri sul rapporto di due somme pesate quando
$\Lambda_0h\to\infty$ (passaggio non rigoroso dichiarato). Con nucleo unilaterale la distorsione rispetto al valore
istantaneo è $O(h\,\dot\Lambda_0/\Lambda_0)$, del **primo** ordine (con un nucleo simmetrico sarebbe del secondo):
è il prezzo della causalità.

**Intervalli.** Finestra (pesi unitari, $N$ eventi, esposizione $W$): esatti (DIMOSTRATO) —
$\Lambda_0\in\big[\chi^2_{2N,\alpha/2}/2W,\ \chi^2_{2N+2,1-\alpha/2}/2W\big]$ (Garwood) e, poiché
$2kS\mid N\sim\chi^2_{2N}$ con $S=\sum(d_i-\delta_0)$, $k\in\big[\chi^2_{2N,\alpha/2}/2S,\ \chi^2_{2N,1-\alpha/2}/2S\big]$.
Nucleo: stesse formule con la dimensione di Kish $n_{\text{eff}}=n_w^2/\sum w_i^2$ (approssimazione ai primi due
momenti, DERIVATO). $A$: metodo delta su $\log A=\log\Lambda_0+k\delta_0$ (approssimato).
*Copertura nominale 95 %, VERIFICATO NUMERICAMENTE:* finestra, 6000 repliche: $k$ 0,950, $\Lambda_0$ 0,953;
nucleo con parametri costanti, 1000 repliche: $k$ 0,938 (leggermente anti-conservativo), $\Lambda_0$ 0,959;
$A(t)$ sinusoidale (ampiezza 60 %), 1000 repliche: copertura 0,950 del bersaglio $\bar\Lambda_0$ (1,958) — il valore
istantaneo è 1,874, a conferma che il bersaglio è la media pesata; distorsione relativa media di $\hat k$ 0,24 %.

**2.4 Scelta della banda (solo su dev).** Per ogni $h$ di una griglia: verosimiglianza predittiva a un passo,
blocchi di durata fissa, stima causale all'inizio di ogni blocco, punteggio
$\sum_i[\log\hat\Lambda_0+\log\hat k-\hat k(d_i-\delta_0)]-\hat\Lambda_0\cdot\text{blocco}$ sugli stessi blocchi per
tutte le bande; si sceglie l'argmax e lo si congela (`select_bandwidth`).

**2.5 Probabilità di fill.** Sotto Poisson, per una quota a distanza fissa per una durata $\Delta$:
$P_{\text{inf}}=1-\exp(-\int\lambda^{>}(\delta))$ e $P_{\text{sup}}=1-\exp(-\int\lambda^{\ge}(\delta))$ con
$\lambda^{>}(\delta)$ tasso degli sweep con $D>\delta$ e $\lambda^{\ge}$ con $D\ge\delta$ (DIMOSTRATO data la
Prop. 2.3 e l'ipotesi di Poisson). Sulla griglia dei tick la differenza $\lambda^{\ge}-\lambda^{>}$ è la massa di
sweep che si fermano **esattamente** al nostro prezzo: grande a $\delta=s/2$, per questo il limite superiore è
spesso molto lontano da quello inferiore.

**2.6 Clustering.** Quando serve Hawkes: se il teorema del cambio di tempo rifiuta il modello di Poisson (incrementi
del compensatore non $\mathrm{Exp}(1)$, KS; autocorrelazione), o il fattore di Fano dei conteggi è $>1$. È un
risultato classico (Papangelou–Meyer), qui usato senza riverificarne la fonte. Il fit univariato a nucleo
esponenziale è in `fit_hawkes_exp` (verosimiglianza ricorsiva esatta).

**Proposizione 2.7 (inventario sotto Hawkes; DERIVATO FORMALMENTE da BMM Prop. 4).** Siano $N^b,N^a$ i fill
bid/ask, Hawkes bivariato simmetrico con matrice dei rapporti di ramificazione $K=\begin{pmatrix}a&c\\c&a\end{pmatrix}$,
$a+c<1$, base $\mu$. Allora $\Lambda=\mu/(1-a-c)$ e
$$\lim_{T\to\infty}\frac{\operatorname{Var}(N^b_T-N^a_T)}{T}=\frac{2\Lambda}{(1-a+c)^2}.$$
*Derivazione.* BMM eq. (23) in $z=0$: $\hat c(0)=(I-K)^{-1}\Sigma(I-K^\top)^{-1}$, $\Sigma=\Lambda I$; $e=(1,-1)$ è
autovettore di $K$ con autovalore $a-c$, quindi $e^\top\hat c(0)e=2\Lambda/(1-a+c)^2$. Passaggio formale:
$\hat c(0)=\lim T^{-1}\operatorname{Var}N_T$ (BMM §3.2, testo attorno all'eq. 64; non ridimostrato).
*Verifica:* simulazione di Ogata con $a=0{,}45$, $c=0{,}15$ (`test_inventory_variance_factor_matches_simulation`).
Conseguenza: l'auto-eccitazione aumenta la varianza dello squilibrio dei fill di un fattore $(1-a+c)^{-2}$; la
mutua eccitazione la riduce. GLFT assume fill di Poisson, quindi **sottostima il rischio d'inventario** quando
$a>c$. La quotazione ottimale sotto Hawkes non è risolta qui (CJR la tratta; non verificata): il replay misura il
rischio d'inventario direttamente (inventario massimo, termine residuo della Prop. 1.1).

## 3. Quotazione ottimale con parametri non stazionari

**3.1 Modello (GLFT §2, verificato).** $dS_t=\mu\,dt+\sigma\,dW_t$ (più salti $\mp\xi$ ai nostri fill nella
variante di GLFT §5.2), fill bid/ask di Poisson con intensità $\lambda^{b,a}(\delta)$, inventario
$q\in\{-Q,\dots,Q\}$ in unità d'ordine (a $q=Q$ niente bid, a $q=-Q$ niente ask), obiettivo
$\sup E[-\exp(-\gamma(X_T+q_TS_T))]$ (più eventuale penalità terminale $-\ell q_T^2$).

**Proposizione 3.1 (forma $\theta$; DIMOSTRATO, qualunque $\lambda$).** Con $u=-\exp(-\gamma(x+qs+\theta_q(t)))$
l'HJB di GLFT è equivalente al sistema
$$\dot\theta_q=\tfrac12\gamma\sigma^2q^2-\mu q-H^b\big(\theta_{q+1}-\theta_q-(q+1)\xi\big)-H^a\big(\theta_{q-1}-\theta_q-(1-q)\xi\big),\qquad\theta_q(T)=-\ell q^2,$$
$$H(p)=\sup_\delta\frac{\lambda(\delta)}{\gamma}\big(1-e^{-\gamma(\delta+p)}\big),\qquad\delta^{b*}_q=\arg\max\text{ in }p=\theta_{q+1}-\theta_q-(q+1)\xi$$
(termini $H^b$ assente a $q=Q$, $H^a$ a $q=-Q$). *Dim.:* $\partial_tu=\gamma\dot\theta_q|u|$,
$\tfrac12\sigma^2\partial_{ss}u+\mu\partial_su=(-\tfrac12\gamma^2\sigma^2q^2+\gamma\mu q)|u|$; dopo un fill bid lo
stato passa a $(x-s+\delta,\ q+1,\ s-\xi)$ e l'esponente cambia di $\delta-(q+1)\xi+\theta_{q+1}-\theta_q$, quindi
$\lambda(u'-u)=|u|\lambda(1-e^{-\gamma(\delta+p)})$; analogo per l'ask. Si divide per $\gamma|u|>0$. $\square$

Per $\lambda=Ae^{-k\delta}$: $H(p)=\frac{\eta}{k}e^{kp}$, $H'(p)=\eta e^{kp}$,
$\delta^*=\frac1\gamma\ln(1+\frac\gamma k)-p$, con $\eta=A(1+\gamma/k)^{-(1+k/\gamma)}$. Ponendo
$\tilde\theta=\theta-\tfrac12\xi q^2$ e $v=e^{k\tilde\theta}$ (k costante) si ottiene il sistema **lineare**
$$\dot v=M v,\qquad M=\operatorname{diag}(\alpha q^2-\beta q)-\eta_b'S_+-\eta_a'S_-,\quad\alpha=\tfrac k2\gamma\sigma^2,\ \beta=k\mu,\ \eta'=\eta e^{-k\xi/2},$$
$v_q(T)=e^{-k(\ell+\xi/2)q^2}$, e le quote $\delta^b_q=\frac1k\ln\frac{v_q}{v_{q+1}}+\frac1\gamma\ln(1+\frac\gamma k)+\frac\xi2$
(ask con $v_{q-1}$): con $\xi=\ell=0$ sono GLFT Prop. 1–2 e Teo. 1, con $\mu\neq0$ Prop. 4, con $\xi\ne0$ Prop. 5,
lette sul testo. $S_\pm$ sono gli shift ($(S_+v)_q=v_{q+1}$).

**3.2 (a) $\sigma(t),A(t)$ variabili, $k,\gamma$ costanti.**

**Proposizione 3.2 (DIMOSTRATO per l'HJB; verifica DERIVATA).** Se $\sigma,A,\mu:[0,T]\to\mathbb R$ sono continue e
deterministiche e $k,\gamma,\xi$ costanti, il calcolo della Prop. 3.1 è puntuale in $t$, quindi
$$\dot v(t)=M(t)v(t),\qquad M(t)=\operatorname{diag}\big(\alpha(t)q^2-\beta(t)q\big)-\eta_b'(t)S_+-\eta_a'(t)S_-,$$
tridiagonale, con diagonale $\propto\sigma(t)^2q^2$ e fuori diagonale $\propto-A(t)$; **simmetrica** se
$A_b=A_a$ (se $A_b\ne A_a$ è simmetrizzabile con $\Lambda=\operatorname{diag}(\rho^i)$, $\rho=\sqrt{\eta_b/\eta_a}$, se
il rapporto è costante). L'equazione è lineare non autonoma e si risolve con un integratore ODE (DOP853 in
`solve_v_ode`, con rinormalizzazione tra segmenti perché le quote dipendono solo da rapporti).

**Lemma 3.3 (positività, DIMOSTRATO).** $-M(t)$ ha elementi fuori diagonale $\ge0$ (Metzler) e $\eta>0$ la rende
irriducibile; allora la soluzione all'indietro da $v(T)>0$ resta $>0$ su $[0,T]$. *Dim.:* sia $c\ge\sup_t\max_q|M_{qq}(t)|$;
$y(\tau)=e^{c\tau}v(T-\tau)$ risolve $y'=(cI-M)y$ con $cI-M\ge0$ elemento per elemento; la serie di Peano–Baker ha
tutti i termini $\ge0$ e il primo è $y(0)>0$, quindi $y\ge y(0)>0$. $\square$

Positività e continuità su $[0,T]$ danno quote limitate; la dimostrazione di verifica di GLFT (Teo. 1, appendice) è
puntuale in $t$ e usa solo la limitatezza delle quote: l'estensione è DERIVATA, non riscritta per intero.

*Causalità.* $v(t)$ dipende da $\sigma,A,\mu$ su $[t,T]$, cioè **dal futuro**: la soluzione esatta è un oracolo
(o richiede previsioni). Con parametri stocastici il problema ha variabili di stato in più e la soluzione con i
cammini previsti è un'approssimazione di equivalenza certa (qualità: CONGETTURA).

**3.3 (b) Tempo immaginario e teorema adiabatico.** Con $\tau=T-t$: $\partial_\tau v=-Mv$. Poiché $S_++S_-=\Delta_D+2I$
($\Delta_D$ laplaciano discreto con pareti di Dirichlet in $\pm(Q+1)$), per $\eta_b=\eta_a=\eta$
$$M=-\eta\Delta_D+\alpha q^2-\beta q-2\eta I :$$
è l'evoluzione in tempo immaginario di un **oscillatore armonico discreto** in una scatola.

**Lemma 3.4 (DIMOSTRATO).** $M$ (simmetrizzata) è una matrice di Jacobi con fuori diagonale non nulla: spettro reale
**semplice** $E_0<E_1<\dots<E_{2Q}$ (ogni autovettore è determinato dalla prima componente tramite la ricorrenza a
tre termini) e stato fondamentale $\varphi_0>0$ (Perron–Frobenius su $cI-M$, irriducibile e $\ge0$).

**Proposizione 3.5 (asintotica, DIMOSTRATO).** Per parametri costanti,
$v(\tau)=\sum_ne^{-E_n\tau}\langle\varphi_n,v_T\rangle\varphi_n$ (coordinate simmetrizzate). Sia $n_\ast$ il primo
$n\ge1$ con $\langle\varphi_n,v_T\rangle\ne0$. Le quote convergono a quelle di $\varphi_0$ (GLFT Teo. 2) con errore
$O(e^{-(E_{n_\ast}-E_0)\tau})$. Se $\mu=0$, $\eta_b=\eta_a$ e $v_T$ è pari, $M$ commuta con la parità
$q\mapsto-q$, gli autovettori dispari sono ortogonali a $v_T$ e $n_\ast\ge2$ ($=2$ genericamente): **il tasso è
$E_2-E_0$, non $E_1-E_0$**. *Dim.:* espansione spettrale e $\ln(1+x)=O(x)$ sui rapporti; parità: con spettro
semplice ogni autovettore è pari o dispari, e per il teorema di oscillazione di Sturm (matrici di Jacobi: $\varphi_n$
ha esattamente $n$ cambi di segno) $\varphi_n(-q)=(-1)^n\varphi_n(q)$. $\square$ *Verifica:* pendenza dell'errore log-lineare $=-(E_2-E_0)$ nel caso simmetrico e
$=-(E_1-E_0)$ con drift, entro il 5 % (`test_long_horizon_converges_to_the_ground_state_at_the_gap_rate`).

*Limite del continuo (DERIVATO FORMALMENTE).* Se $\omega=\sqrt{\alpha/\eta}\ll1$ e $Q\gg\omega^{-1/2}$, il problema
approssima $-\eta f''+\alpha x^2f=Ef$ con autovalori $\sqrt{\alpha\eta}(2n+1)$ (GLFT Prop. 3 dà l'autofunzione
$e^{-\omega x^2/2}$), quindi $E_1-E_0\approx2\sqrt{\alpha\eta}$ e il **tempo di rilassamento** è
$\tau_{\text{rel}}\approx1/(2\sqrt{\alpha\eta})$ (metà nel settore pari). Numeri (unità tick, $A=0{,}9$, $k=0{,}3$,
$\gamma=0{,}01$): $\sigma=0{,}3$, $Q=40$: $E_1-E_0=0{,}01323$ contro $2\sqrt{\alpha\eta}=0{,}01326$; $\sigma=1{,}2$:
$0{,}05250$ contro $0{,}05305$; con $Q=6$ (larghezza gaussiana $\omega^{-1/2}=7>Q$, regime "scatola") il gap è
$0{,}0492$. L'approssimazione chiusa di GLFT a $q=0$: $3{,}3130$ contro $3{,}3129$ ($Q=40$), $3{,}3681$ contro
$3{,}3129$ ($Q=6$): valida solo nel regime armonico.

**Teorema 3.6 (adiabatico in tempo immaginario, DIMOSTRATO).** Sia $S(t)$ simmetrica (caso $\eta_b=\eta_a$; $\mu$
qualsiasi), $C^1$ su $[t_0,T]$, con gap $g(t)=E_1(t)-E_0(t)\ge g_{\min}>0$ e $\lVert\dot S(t)\rVert_2\le K$. Siano
$\varphi_0(t)$ lo stato fondamentale normalizzato, $P=\varphi_0\varphi_0^\top$,
$\rho(t)=\lVert(I-P)v(t)\rVert/\langle\varphi_0(t),v(t)\rangle$ e
$$\varepsilon:=K/g_{\min}^2 .$$
Se $\varepsilon<\tfrac12$ e $\rho(T)<r_+$, allora per ogni $t\in[t_0,T]$
$$\rho(t)\le r_-+(\rho(T)-r_-)^+\exp\!\big(-\kappa(r_+-\rho(T))(T-t)\big),\qquad r_\pm=\frac{g_{\min}\pm\sqrt{g_{\min}^2-4\kappa^2}}{2\kappa},\ \kappa=K/g_{\min},$$
e $r_-\le2\varepsilon$: **lontano dal tempo terminale l'errore relativo dell'approssimazione adiabatica è $O(\varepsilon)$**.

*Dimostrazione.* Si lavora in $\tau=T-t$, $\partial_\tau v=-Sv$. Siano $a=\langle\varphi_0,v\rangle$ ($>0$ per il
Lemma 3.3 e $\varphi_0>0$) e $b=(I-P)v$. Da $\langle\varphi_0,\varphi_0'\rangle=0$:
$a'=-E_0a+\langle\varphi_0',b\rangle$ e $b'=-Sb-(a\varphi_0'+\varphi_0\langle\varphi_0',b\rangle)$. Poiché
$b\perp\varphi_0$ e $\langle b,Sb\rangle\ge(E_0+g)\lVert b\rVert^2$,
$\tfrac{d}{d\tau}\lVert b\rVert^2\le-2(E_0+g)\lVert b\rVert^2+2a\lVert\varphi_0'\rVert\lVert b\rVert$. La teoria delle
perturbazioni per un autovalore semplice dà $\varphi_0'=-(S-E_0)^+S'\varphi_0$, quindi
$\lVert\varphi_0'\rVert\le K/g_{\min}=\kappa$. Per $\rho=\lVert b\rVert/a$ (derivata di Dini superiore):
$\rho'\le-g_{\min}\rho+\kappa(1+\rho^2)=\kappa(\rho-r_-)(\rho-r_+)$. Per il teorema di confronto scalare $\rho\le R$
con $R'=\kappa(R-r_-)(R-r_+)$, $R(0)=\rho(T)$; finché $R\in[r_-,R(0)]$ vale
$R'\le-\kappa(r_+-R(0))(R-r_-)$, da cui la stima; se $R(0)\le r_-$, $R\le r_-$ sempre. Infine
$r_-=2\kappa/(g_{\min}+\sqrt{g_{\min}^2-4\kappa^2})\le2\kappa/g_{\min}=2\varepsilon$. $\square$

**Corollario 3.7 (errore sulle quote, DIMOSTRATO).** Con $m=\min_q\varphi_0(q)$ ($\lVert\varphi_0\rVert_2=1$) e
$\rho<m$: $|\delta^{b,a}_{\text{esatta}}-\delta^{b,a}_{\text{adiab}}|\le\frac{2}{k}\frac{\rho}{m-\rho}$, quindi $O(\varepsilon)$.
*Dim.:* $v=a(\varphi_0+r)$, $\lVert r\rVert=\rho$; $|\ln(1+r_q/\varphi_0(q))|\le\rho/(m-\rho)$ su ciascuno dei due
termini del log-rapporto. $\square$ La costante peggiora agli inventari estremi ($m$ è piccolo dove la gaussiana è
piccola): la stima è uniforme ma lasca a $|q|\approx Q$.

Note. (i) Se vale la simmetria di parità, il gap rilevante è $E_2-E_0$ (Prop. 3.5) e $\varepsilon$ è più piccolo.
(ii) La quota adiabatica di ordine zero usa solo i parametri correnti: è **causale** con parametri stimati
(policy P2, §6). (iii) $\varepsilon$ misura (variazione di $S$ per tempo di rilassamento)/(gap):
$\varepsilon\approx\tau_{\text{rel}}/T_{\text{var}}\times$(variazione relativa dei parametri).

**Proposizione 3.8 (termine del primo ordine, DERIVATO FORMALMENTE).** Nella dimostrazione, il punto fisso
quasi-statico di $b/a$ è $r\approx-(S-E_0)^+\varphi_0'=(S-E_0)^{+2}\,\partial_\tau S\,\varphi_0$: l'errore
dell'ordine zero è *esattamente* del primo ordine (in generale $\ne o(\varepsilon)$) e la correzione lo porta a
$O(\varepsilon^2)$. In forma generale (valida anche per $k(t)$, §3.4) si usa la trasformata di Doob:
$G=\Phi^{-1}(E_0I-M)\Phi$, $\Phi=\operatorname{diag}\varphi_0$, è il generatore di una catena di Markov su $q$ con
tassi $\pi_{q,q\pm1}=\eta'\varphi_0(q\pm1)/\varphi_0(q)$, distribuzione stazionaria $\mu$ ($\propto\varphi_0^2$ nel
caso simmetrico) e gap uguale a $E_1-E_0$. Con $h^\ast=\frac1k\ln\varphi_0$ (valore relativo istantaneo),
linearizzando la forma $\theta$ attorno a $h^\ast$ ($\delta F=-G\zeta$):
$$h=h^\ast+\zeta,\qquad G\zeta=-\Pi_\mu\,\dot h^\ast,\quad\langle\mu,\zeta\rangle=0,\qquad\Pi_\mu=I-\mathbf 1\mu^\top,$$
e le quote $\delta^b_q=h_q-h_{q+1}+\frac1\gamma\ln(1+\frac\gamma k)+\frac\xi2$ (`first_order_correction`). La
correzione richiede $\dot h^\ast$, cioè la **derivata dei parametri** (una previsione): nel codice è usata come
diagnostica ($\varepsilon_h=k\lVert\zeta\rVert_\infty$), non nella policy.

*Verifica numerica (VERIFICATO NUMERICAMENTE).* $\sigma(t)=\sigma_0(1+0{,}3\sin2\pi t/P)$,
$A(t)=A_0(1+0{,}3\cos2\pi t/P)$, $Q=6$, oracolo = ODE non autonoma con $T=t+40/g$. Errore massimo sulle quote
($|q|\le Q-1$):

| $P$ (s) | $\varepsilon_{\text{lin}}$ | ordine 0 | ordine 1 |
|---|---|---|---|
| 3200 | 0,173 | 1,196e-4 | 4,79e-6 |
| 6400 | 0,087 | 6,10e-5 | 1,17e-6 |
| 12800 | 0,043 | 3,08e-5 | 2,90e-7 |
| 25600 | 0,022 | 1,55e-5 | 7,2e-8 |

Pendenze log-log $-1{,}0$ e $-2{,}0$ (rapporti successivi 1,96–1,99 e 4,02–4,08). Per $P\le800$
($\varepsilon_{\text{lin}}\ge0{,}7$) si è fuori dal regime asintotico (pendenza misurata $-0{,}78$): il dominio di
validità del teorema non è decorativo.

**3.4 (c) $k(t)$ variabile.** Con $v=e^{k(t)\tilde\theta}$: $\dot v_q=(Mv)_q+\frac{\dot k}{k}v_q\ln v_q$
(DIMOSTRATO, derivata del prodotto): il termine $v\ln v$ **rompe la linearità**. La forma $\theta$ (Prop. 3.1) resta
esatta e si risolve alle differenze finite (`theta_fd`: RK4 esplicito all'indietro, passo limitato da
$\text{cfl}/\max H'$, **senza** usare la linearizzazione; con $\lambda$ generica l'estremo superiore è calcolato
numericamente — scansione su griglia e sezione aurea). L'approssimazione adiabatica di ordine zero è lo stato
fondamentale istantaneo con $k(t)$; quella del primo ordine è la Prop. 3.8 con
$\dot h^\ast=\partial_\sigma h^\ast\dot\sigma+\partial_Ah^\ast\dot A+\partial_kh^\ast\dot k$ (DERIVATO FORMALMENTE).

*Dominio di validità.* (i) $\varepsilon_h=k\lVert\zeta\rVert_\infty\ll1$ (linearizzazione di $e^{k\zeta}$);
(ii) $|\dot k/k|,|\dot\sigma/\sigma|,|\dot A/A|\ll g$ (variazione relativa per tempo di rilassamento piccola);
(iii) $T-t\gg\tau_{\text{rel}}\ln(1/\varepsilon)$ (lontano dal terminale); (iv) gap lontano da zero (con $Q$ grande
e $\alpha\to0$ il gap tende al valore di scatola $\sim\eta\pi^2/(Q+1)^2$, piccolo: allora $\varepsilon$ esplode).
*Verifica:* $k(t)=k_0(1+0{,}3\sin2\pi t/P)$, oracolo = FD (convergenza controllata: passo 0,25 e 0,1 danno lo stesso
risultato alle cifre riportate): $P=3200\to25600$, ordine 0 7,97e-4 → 9,62e-5 (rapporti 2,04–2,01), ordine 1
3,23e-5 → 5,04e-7 (rapporti 4,00): pendenze $-1$ e $-2$.

*Ordini di grandezza (illustrativi).* In punti base e secondi, $\sigma\approx1{,}4$ bp/$\sqrt{\rm s}$ (80 % annuo),
$k=0{,}5$/bp, $A=0{,}2$/s, $\gamma=0{,}01$: $\alpha\approx4{,}9\cdot10^{-3}$, $\eta\approx0{,}073$,
$\tau_{\text{rel}}\approx26$ s. La stagionalità intragiornaliera ($T_{\text{var}}\sim$ ore) dà $\varepsilon\sim10^{-2}$:
regime adiabatico. Un salto di volatilità in pochi secondi dà $\varepsilon\gtrsim1$: lì l'approssimazione adiabatica
(e la stima causale stessa, §2.3) non valgono — CONGETTURA sul peso pratico di questi episodi.

**3.5 Confronto numerico con l'HJB alle differenze finite (VERIFICATO NUMERICAMENTE,
`test_crypto_mm_quoting.py`).**

| Confronto | Esito |
|---|---|
| $v=e^{-M\tau}\mathbf 1$ (autodecomposizione) contro `scipy.linalg.expm` | rel. $<10^{-10}$ |
| ODE non autonoma (DOP853) con parametri costanti contro forma chiusa | $\max|\Delta\delta|<10^{-8}$ |
| FD della forma $\theta$, $H$ in forma chiusa, contro ODE | $<10^{-8}$ |
| FD della forma $\theta$, $H$ con **sup numerico** (nessuna formula chiusa), contro ODE | $<10^{-6}$ |
| impatto $\xi=0{,}7$: FD contro GLFT Prop. 5 | $<10^{-7}$ |
| drift: struttura di GLFT Prop. 4; bid più stretto e ask più largo a $q=0$ con $\mu>0$ | ok |
| tasso di convergenza al fondamentale | $E_2-E_0$ (simmetrico), $E_1-E_0$ (drift), ±5 % |
| approssimazione adiabatica, $\sigma(t),A(t)$ e $k(t)$ | pendenze $-1$ e $-2$ (tabelle sopra) |

## 4. Selezione avversa

**4.1 Curva di markout.** Per il fill $j$ e orizzonte $\tau$, con segno tale che *positivo = favorevole*:
$mk_j(\tau)=s_j(m(t_j+\tau)-\tilde m_j)/\tilde m_j$, $m(\cdot)$ ultimo mid $\le$ dell'istante; $NaN$ se
$t_j+\tau$ supera la fine dei dati (finestra incompleta, mai riempita). $\mu(\tau)=E[mk(\tau)]$; selezione avversa
$\Leftrightarrow\mu(\tau)<0$. Stimatore: media; errori **HAC** (Newey–West in tempo d'evento, lag
$\lfloor4(n/100)^{2/9}\rfloor$) e **bootstrap a blocchi circolare** (blocco $n^{1/3}$): gli orizzonti di fill
vicini si sovrappongono e i markout sono autocorrelati (nel test con AR(1) l'errore HAC è $>1{,}5\times$ quello
i.i.d.). Inferenza più pulita quando i giorni sono molti: aggregare per giorno e usare i giorni come unità.

**Proposizione 4.1 (markout condizionato alla profondità; DIMOSTRATO sotto H3 a latenza nulla).** I fill di una
policy che tiene sempre un bid a profondità $\delta$ dal mid corrente sono esattamente gli sweep venditori con
$D>\delta$ (Prop. 2.3 e Def. 2.2), quindi
$$\mu(\delta,\tau)=E\big[(m(t+\tau)-m_{t-})/m_{t-}\cdot s\mid\text{sweep},\ D>\delta\big]$$
si stima **dalla storia senza simulare ordini** (`depth_conditional_markout`). Con latenza $L>0$ la quota è
riferita a un mid vecchio di $\approx2L$ e l'uguaglianza diventa approssimata. Il guadagno atteso per fill è
$$e(\delta,\tau)=\delta+\mu(\delta,\tau)-f$$
(lordo se $f$ è ignota: allora **nessun** netto). Una policy che condiziona le quote su informazione (quota solo in
certi momenti) seleziona un sottoinsieme degli sweep: per essa servono i fill simulati, non questa formula.

**4.2 Come entra nelle quote.** (a) *Salto permanente ai nostri fill* (GLFT §5.2, Prop. 5, letta): se dopo ogni
nostro fill il mid si sposta di $\xi$ contro di noi (markout $\mu(\infty)=-\xi$ per ogni fill), le quote ottimali si
allargano di $\xi/2$, $\eta\to\eta e^{-k\xi/2}$ e $v(T)=e^{-k\xi q^2/2}$. L'ho ricavato indipendentemente dalla
forma $\theta$ (Prop. 3.1, con la sostituzione $\tilde\theta=\theta-\frac12\xi q^2$; DIMOSTRATO) e verificato
numericamente ($<10^{-7}$). Calibrazione (`calibrate.py`): $\hat\xi=\max(0,-\hat\mu(\delta_0,\tau_{\max}))$ all'orizzonte
più lungo (il più completo ma il più rumoroso: orizzonti sovrapposti; sul mercato sintetico l'SE HAC a 60 s è
$\approx0{,}4$ bp contro $0{,}01$ bp a 1 s, e il file di calibrazione riporta entrambe).
Con markout dipendente dalla profondità, $\xi(\delta)$ entra nella forma $\theta$ e si risolve con il sup numerico
(estensione non implementata nel simulatore). (b) *Drift/alpha* (GLFT Prop. 4, letta): $\mu$ entra nella diagonale
come $-k\mu q$; nel limite del continuo l'inventario obiettivo è $\mu/(\gamma\sigma^2)$. Un alpha deterministico
$\mu(t)$ rientra nella Prop. 3.2; un alpha stocastico (CJR) richiede una variabile di stato in più e non è trattato.

**Proposizione 4.2 (condizione di non quotazione, modello; DIMOSTRATO).** Nella forma $\theta$ con costo avverso per
fill deterministico $c(\delta)=-\mu(\delta,\infty)+f$ (si trascura l'effetto del salto sull'inventario già in
portafoglio), $H^b(p)=\sup_{\delta\in\operatorname{supp}\lambda}\frac{\lambda(\delta)}\gamma(1-e^{-\gamma(\delta-c(\delta)+p)})$
è nullo se e solo se $e(\delta)\le-p=\theta_q-\theta_{q+1}$ per ogni $\delta$ con $\lambda(\delta)>0$; allora ogni
quota ha valore marginale $\le0$ e **non quotare il bid è ottimale** a inventario $q$ (ask: $\theta_q-\theta_{q-1}$).
*Dim.:* il termine fra parentesi ha il segno di $\delta-c(\delta)+p$. $\square$ Nel problema simmetrico
$\theta_0\ge\theta_{\pm1}$, quindi "$e(\delta)\le0$ su tutto il supporto" è **sufficiente** a non quotare a
inventario nullo (`no_quote_condition`). Con un supporto illimitato e $\lambda$ esponenziale, $e(\delta)\to+\infty$:
nel modello di GLFT si quota sempre, a una distanza che può rendere i fill trascurabili; la condizione è
informativa con il supporto empirico (finito) delle profondità.

**Proposizione 4.3 (senza modello; DIMOSTRATO sotto H3–H4).** Sia una policy con quote prevedibili, inventario
limitato, numero atteso di fill finito, $Q_0=0$, $F=0$. Se per ogni fill
$E[s_jq_j(m_{u_j}-p_j)-\varphi_j\mid\mathcal F_{t_j-},\ \delta_j]\le0$, allora $E[\Pi_T]\le0$ e, per Jensen, la sua
utilità CARA non supera quella della policy nulla. *Dim.:* Prop. 1.1 con $\tilde\mu_j=m_{u_j}$; per (H4) e
campionamento opzionale (inventario limitato, $m$ integrabile) $E[s_jq_j(m_T-m_{u_j})]=0$; l'altra parte è
$\le0$ per la proprietà della torre; infine $E[-e^{-\gamma\Pi}]\le-e^{-\gamma E\Pi}\le-1$. $\square$ Uso empirico: se
il limite superiore di confidenza di $e(\delta,\tau^\ast)$ è $\le0$ su tutto il supporto, i dati indicano che non
quotare è ottimale. Con fee ignota la conclusione vale ancora se il **lordo** è $\le0$ e la maker fee è $\ge0$
(attenzione: i rebate esistono per alcuni livelli VIP).

## 5. Limite di fattibilità

Dividendo la Prop. 1.1 per $C$ con $N_j=q_jp_j$ (nozionale eseguito), $h_j=s_j(\tilde m_j-p_j)/p_j$ (mezzo spread
catturato), $mk_j=s_j(\tilde\mu_j-\tilde m_j)/p_j$, $\varphi_j=fN_j$ (DIMOSTRATO, identità esatta):
$$R=\frac1C\sum_jN_j\,(h_j+mk_j-f)\;+\;\frac1C\Big[Q_0(m_T-m_0)+\sum_js_jq_j(m_T-\tilde\mu_j)\Big]-\frac FC .$$
Il secondo termine ha media nulla sotto (H4) ma varianza no. Per quote stazionarie a profondità $\delta$ su entrambi
i lati, nozionale per ordine $N$, tassi di trade-through $\lambda^{>}_{b,a}(\delta)$ (formula di Campbell,
DIMOSTRATO sotto Poisson):
$$E[R_d]\approx\frac{86400\,(\lambda^{>}_b+\lambda^{>}_a)\,N}{C}\;\big(\delta+\mu(\delta,\tau)-f\big),\qquad\text{soggetto a }86400(\lambda^{>}_b+\lambda^{>}_a)N\le\pi V_d ,$$
con $V_d$ volume giornaliero in valuta di quotazione e $\pi$ limite di partecipazione ($\approx$: un fill al prezzo
limite $p=m(1-\delta)$ ha $h_j=\delta/(1-\delta)$, e il markout qui è normalizzato su $p_j$; differenze $O(\delta^2)$); inoltre la Prop. 2.3 chiede
$N\lesssim V_<$ tipico (altrimenti il fill intero è ottimistico). Rotazione $T_\times=$ turnover$/C$; cattura netta
necessaria per un obiettivo $r$: $c_{\text{req}}=r/T_\times$ (in bp: $10^4r/T_\times$).

| obiettivo/giorno | $T_\times=1$ | 2 | 5 | 10 | 20 | 50 | 100 |
|---|---|---|---|---|---|---|---|
| 0,1 % | 10 bp | 5 | 2 | 1 | 0,5 | 0,2 | 0,1 |
| 0,5 % | 50 bp | 25 | 10 | 5 | 2,5 | 1 | 0,5 |
| 1 % | 100 bp | 50 | 20 | 10 | 5 | 2 | 1 |

Due tetti indipendenti: (i) partecipazione, $T_\times\le\pi V_d/C$; (ii) flusso, $T_\times\le86400\sum\lambda^{>}N/C$.
Esempio illustrativo (numeri **ipotetici**): $C=1000$ USDT, $N=20$, $\lambda^{>}=0{,}01$/s per lato: 1728 fill/giorno,
$T_\times\approx34{,}6$, quindi per l'1 %/giorno serve $\delta+\mu(\delta)-f\ge2{,}9$ bp **per unità di turnover**,
dopo la selezione avversa. Il replay misura $\lambda^{>}(\delta)$, $\mu(\delta,\tau)$ e la cattura realizzata; la fee
la fornisce `fees.json` (oggi `null` ⇒ solo lordo).

## 6. Protocollo statistico

**6.1 Causalità (implementata e testata).** (i) Ogni stima usata da una policy al tempo $t$ usa solo eventi con
timestamp $<t-L$: gli stimatori hanno un `CausalClock` che solleva `LookAheadError` (eccezione, non `assert`) se è
stato ingerito un evento con $ts\ge t-L$ o fuori ordine; il simulatore consegna gli eventi alle stime solo dopo
$ts+L$. (ii) Un ordine deciso in $t$ è vivo da $t+L$; una cancellazione decisa in $t$ è effettiva in $t+L$ e
l'ordine vecchio può ancora essere eseguito nel frattempo. (iii) Fill solo da trade con $ts>$ istante di vita, regola
attraverso (Prop. 2.3). (iv) I mid futuri servono solo alla valutazione (markout, inventario residuo), mai alle
decisioni. (v) Orologio: per i file registrati si usa il tempo di ricezione `rx` per tutto (decisioni, fill,
markout); la latenza di rete è già dentro `rx` per entrambi i flussi, il report riporta la mediana di `rx`−`ex` sui
trade come diagnostica di skew+latenza. Per lo storico bulk si usano i tempi di borsa (`transaction_time` del book,
`time` del trade). Ogni risultato a tre latenze (50 / 200 / 1000 ms; CRYPTO_PLAN §3).

**6.2 Storico (bulk).** Solo date anteriori all'holdout (2026-08-01) tramite `crypto/holdout.py`: filtro sulle date
prima di ogni download, `assert_window` sulla finestra richiesta, ricontrollo di ogni timestamp letto. Si
congelano su **dev** (prime date): $\delta_0$, banda $h$ (§2.4), parametri di P1 ($\hat A,\hat k,\hat\sigma$),
$\hat\xi$, griglie; `calibration.json` con il suo sha256, che il replay registra. Il replay rifiuta una calibrazione
la cui finestra si sovrappone a quella di valutazione. Tutto è esplorativo.

**6.3 Dati registrati dal vivo (PROPOSTA, non attiva: decide l'utente).** Tutto ciò che il registratore scrive cade
dopo il 2026-08-01, quindi per la regola di C0 è holdout. Regola proposta "split congelato prima di guardare":
1. prima del primo replay su dati registrati si scrive `crypto/mm/rec_split.json`
   (`{"dev_start": "...", "dev_end": "...", "frozen_at": "...", "note": "..."}`) e lo si committa;
2. dev $=$ record con `rx` in $[\text{dev\_start},\text{dev\_end})$; tutto ciò che segue `dev_end` è holdout dei dati
   registrati e il codice esplorativo non lo legge (stesso stile di `holdout.py`: filtro sui file orari prima della
   lettura e ricontrollo di ogni `rx`);
3. il replay rifiuta lo split se `frozen_at` è nel futuro, o se nel registro esiste una prova su sorgente `rec`
   con timestamp anteriore a `frozen_at` (cioè se lo split è stato fissato dopo aver guardato i dati), e registra lo
   sha256 del file in ogni prova;
4. proposta di default: dev = prime due settimane di registrazione continua, holdout = il resto.
Implementazione: parametro esplicito `--rec-split PATH` (`crypto/mm/rec_split.py`); senza, `--source rec` si rifiuta
di girare. Questo ramo **non** crea il file. Per lo storico bulk l'intera finestra richiesta è controllata prima del
primo download: una finestra che finisce nell'holdout è rifiutata per intero.

**6.4 Endpoint e test.** Unità: giorno UTC completo. Per policy $P\in\{\text{P0},\text{P1},\text{P2}\}$ e latenza
$L$: primario $\overline R$ lordo (netto solo con fee note) contro la policy nulla ($R\equiv0$); contrasti P2−P1
(serve la non stazionarietà?) e P1−P0; metrica dell'utente $\overline D$ con il suo MDE (Oss. 1.3); decomposizione
di Prop. 1.1 per giorno; numero di fill, inventario massimo, markout. Errori: Newey–West con lag
$\lfloor4(T/100)^{2/9}\rfloor$ e bootstrap a blocchi circolare; MDE $=(z_{0.975}+z_{0.80})\,SE$. Molteplicità: una
famiglia di Benjamini–Hochberg a $q=0{,}10$ su tutti i contrasti (policy × latenza × endpoint) dichiarati nella prova;
ogni prova è una riga del registro (`research/registry.py`), così il numero di tentativi dietro ogni cifra è noto.
**Solo descrittivo:** $T<60$ giorni, modalità `touch`/`volume_through`, qualunque giorno usato per calibrare, ogni
cifra netta con fee ignota (non esiste). Nessuna regola d'arresto sui risultati intermedi.

## 7. Cosa non è verificato

- Avellaneda–Stoikov 2008, Cartea–Jaimungal–Ricci 2014, Cartea–Jaimungal(–Penalva): non lette sulla fonte primaria
  (non raggiungibili); nessuna loro formula è usata.
- Teorema del cambio di tempo e limite $\hat c(0)=\lim T^{-1}\operatorname{Var}N_T$ per Hawkes: risultati classici
  usati senza riverificarne la fonte.
- Verifica di GLFT esteso a parametri dipendenti dal tempo (Prop. 3.2): solo derivata.
- Ordine due della correzione adiabatica e tutto il caso $k(t)$: verificati numericamente, non dimostrati.
- Formato CSV dei file bulk USDⓈ-M `bookTicker` e `trades` (nomi e ordine delle colonne): **non verificato**
  sui documenti ufficiali; il parser usa l'intestazione se c'è, altrimenti l'ordine documentato in `crypto/mm/sources.py`,
  e fallisce in modo esplicito se il numero di colonne non torna.
- Convenzione di segno del funding e dimensione minima d'ordine USDⓈ-M: non verificate.
- Semantica del timestamp $T$ di un aggTrade (tempo del primo o dell'ultimo fill dell'aggregato) e la regola esatta
  di aggregazione dei 100 ms: letti solo nella descrizione dello stream dell'SDK, non nella pagina della
  documentazione (irraggiungibile); l'Osservazione 2.3-bis vale per qualunque costituente.
- Regola di fill: limite inferiore sotto (H3); la reazione degli altri partecipanti alla nostra presenza non è
  modellabile con dati storici: l'unico test reale è una piccola sonda dal vivo, decisione fuori da C1.
