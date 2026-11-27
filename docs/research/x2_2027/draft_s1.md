## 1. La formula: verifica, limiti, correzione

Notazione: $W_0=1$; obiettivo $b$ (multiplo lordo del capitale a fine anno); orizzonte $T=1$ anno; $r$ = rendimento
del collaterale; $s$ = Sharpe annuo (aritmetico) del rendimento in eccesso negoziato; $x$ = volatilità del
log-capitale ($x=k\sigma$ a leva $k$ su un sottostante di volatilità $\sigma$). **Obiettivo netto d'imposta**: con
aliquota $t$ sul guadagno netto dell'anno serve $W_T\ge b=1+1/(1-t)$, cioè $b=2{,}351$ al 26 % (derivati, certificati,
perpetual su venue regolata: gli ultimi due NON VERIFICATI, `sources/tax_2027.md`) e $b=2{,}493$ al 33 % (cripto-attività
dal 2026, VERIFICATO in `advantages/sources/regulation_tax.md`). Codice: `backend/models/x2/goal.py`; numeri:
`results/theory.json`.

### 1.1 La formula dell'utente è giusta, ma solo per la leva costante giudicata a fine anno

**Proposizione 1 (DIMOSTRATO; moto browniano geometrico, ribilanciamento continuo, volatilità costante $x$).**
$\log W_T\sim\mathcal N\big((r+sx-x^2/2)T,\;x^2T\big)$, quindi
$$P(W_T\ge b)=\Phi\!\Big(s\sqrt T-\tfrac{x\sqrt T}{2}-\tfrac{\ln b-rT}{x\sqrt T}\Big),$$
massima in $x^\ast=\sqrt{2(\ln b-rT)/T}$ con valore $\Phi\big(s\sqrt T-\sqrt{2(\ln b-rT)}\big)$. Con $b=2$, $r=0$, $T=1$:
$\Phi(s-x/2-\ln2/x)$, $x^\ast=\sqrt{2\ln2}=1{,}1774$, massimo $\Phi(s-1{,}1774)$. *Dim.* La derivata dell'argomento in
$x$ è $-\sqrt T/2+(\ln b-rT)/(x^2\sqrt T)$, nulla in $x^\ast$; l'argomento è concavo in $x>0$. $\square$

La derivazione dell'utente e di Claude è quindi corretta **dentro la sua classe**. Netto d'imposta al 26 %:
$x^\ast=1{,}308$ e servono $s\ge1{,}31$ per il 50 %. Ma la conclusione "il 50 % richiede $s\ge1{,}18$ con qualunque leva"
è falsa appena si esce dalla classe: la leva costante non è la strategia che massimizza la probabilità di arrivare a
un obiettivo entro una scadenza.

**Limiti dichiarati della Prop. 1** (ognuno misurato più avanti):

1. *Classe di strategie*: leva costante, mai fermata. Fermarsi al bersaglio (§1.2) e soprattutto una leva che dipende
   dal capitale e dal tempo residuo (§1.3) fanno molto meglio.
2. *Percorso*: la formula guarda solo $W_T$; non dice nulla di drawdown, margini o chiusure forzate. A $x^\ast$ la
   mediana di $W_T$ è $e^{sx^\ast-x^{\ast2}/2}$: 0,72 con $s=0{,}4$, e $P(W_T<\tfrac12)=0{,}39$.
3. *Ribilanciamento discreto, salti, tetti di leva, costi*: assenti dalla formula (§3, M1/M2).
4. *Incertezza su $s$*: la formula prende $s$ come noto; qui $s$ entra come distribuzione (§2.3).
5. *Kelly non è la leva giusta per questo obiettivo*: a $x=s$ (Kelly) $P(W_T\ge2{,}351)$ è 0,03 con $s=0{,}4$ e 0,36
   con $s=1$ (tab. 1.1). Kelly massimizza la crescita mediana, non la probabilità di una soglia a un anno.

### 1.2 Fermarsi al bersaglio

**Proposizione 2 (DIMOSTRATO; primo passaggio di un moto browniano con deriva).** Con volatilità costante $x$ e
uscita in liquidità appena $W_t=b$, posto $g=r+sx-x^2/2$ e $a=\ln b$,
$$P\big(\max_{t\le T}W_t\ge b\big)=\Phi\!\Big(\tfrac{gT-a}{x\sqrt T}\Big)+e^{2ga/x^2}\,\Phi\!\Big(\tfrac{-gT-a}{x\sqrt T}\Big).$$
Per $x\to\infty$ tende a $1/b$ **per ogni $s$** (in un istante la deriva non conta). Vale con monitoraggio continuo; a
passo giornaliero lo stop scatta in ritardo o mai (per esempio 0,492 simulato contro 0,507 con $s=0{,}4$, $x=2{,}85$). *Dim.* Legge del massimo di un
moto browniano con deriva (riflessione più Girsanov), come in PREMIA_X2 Prop. 2. $\square$

### 1.3 Il tetto su tutte le strategie: Neyman–Pearson

**Proposizione 3 (DIMOSTRATO per un mercato di Itô con Sharpe massimo costante $s$; LETTERATURA VERIFICATA: Browne
1999, Teor. 3.1 ed eq. 3.3–3.5, letto sul testo completo, `sources/literature_goal.md`).** Per ogni strategia
autofinanziata ammissibile ($W_t\ge0$)
$$P(W_T\ge b)\ \le\ P^\ast(s)=\Phi\!\big(\Phi^{-1}(e^{rT}/b)+|s|\sqrt T\big),$$
e l'uguaglianza si ottiene replicando la digitale che paga $b$ quando il moto browniano del prezzo supera una soglia.
La politica ottima, in unità di volatilità, è
$$x^\ast(t,W)=\frac{\varphi(\eta)}{\Phi(\eta)\sqrt{T-t}},\qquad \eta=\Phi^{-1}\!\Big(\frac{W\,e^{r(T-t)}}{b}\Big),$$
e **non dipende da $s$** (Browne eq. 3.5). Sul complementare dell'evento di successo $W_T=0$: la strategia è tutto o
niente, quindi $P(W_T<\tfrac12)=1-P^\ast$.

*Dim.* Sia $Q$ con $dQ/dP=\exp(-sB_T-s^2T/2)$. Il capitale scontato $e^{-rt}W_t$ è una $Q$-martingala locale limitata
dal basso, quindi una supermartingala: $E_Q[W_T]\le e^{rT}$. Sull'evento $A=\{W_T\ge b\}$ la disuguaglianza di Markov
dà $Q(A)\le e^{rT}/b=:\alpha$. Fra gli eventi con $Q(A)\le\alpha$, il lemma di Neyman–Pearson massimizza $P(A)$ con
$A=\{dP/dQ\ge k\}=\{B_T\ge c\}$ (per $s>0$; $\{B_T\le c\}$ per $s<0$). Sotto $Q$, $B_T\sim\mathcal N(-sT,T)$, quindi
$c=-sT-\sqrt T\,\Phi^{-1}(\alpha)$ e $P(B_T\ge c)=\Phi(\Phi^{-1}(\alpha)+|s|\sqrt T)$. In un mercato completo la
variabile $b\,\mathbf 1_A$ si replica con capitale $e^{-rT}bQ(A)=1$; la sua volatilità relativa è $x^\ast(t,W)$ per Itô.
$\square$

**Ipotesi** (tutte necessarie per l'uguaglianza): mercato completo guidato da un moto browniano, Sharpe $s$ costante,
$b>e^{rT}$, leva illimitata ($x^\ast\sim1/\sqrt{T-t}$ vicino alla scadenza quando si è indietro), ribilanciamento
continuo, nessun costo. Per $s<0$ la politica è corta: $x^\ast$ va moltiplicato per $\operatorname{sgn}(s)$; "non
dipende da $s$" vale per il modulo. **Come limite superiore** il tetto resta valido con un tetto di leva, costi o
ribilanciamento discreto (restringono l'insieme delle strategie in quello stesso mercato). **Non** vale così com'è con
i salti: il mercato è incompleto, quella densità non definisce una misura martingala e il limite diventa un estremo
inferiore su tutte le misure martingala (non calcolato qui); i salti entrano solo nelle misure del §3. Con più titoli
e coefficienti *deterministici*, $|s|\sqrt T$ diventa $\big(\int_0^T\theta_t^\top\theta_t\,dt\big)^{1/2}$ (Browne
Teor. 3.1): conta lo Sharpe del portafoglio di tangenza. Un segnale di *timing* rende $\theta_t$ aleatorio e non è
coperto dal teorema (CONGETTURA: entra come $\big(E\int\theta_t^2dt\big)^{1/2}$ al primo ordine).

**Corollario 3.1 (DIMOSTRATO).** $P^\ast\ge\tfrac12$ se e solo se $|s|\ge-\Phi^{-1}(e^{rT}/b)$: con $r=0$
$$s\ge0\ (\times2\ \text{lordo}),\qquad s\ge0{,}188\ (\text{netto al 26 %}),\qquad s\ge0{,}250\ (\text{netto al 33 %}).$$
La soglia di 1,18 (1,31 netta) della Prop. 1 è la soglia *della leva costante*, non del problema.

**Corollario 3.2 (DIMOSTRATO; arresto opzionale).** Con $s=0$, $P^\ast=e^{rT}/b$: un gioco equo non moltiplica il
capitale per $b$ con probabilità maggiore di $1/b$, e lo raggiunge puntando tutto (Dubins–Savage, NON VERIFICATO sul
testo; il caso $r=0$ di Browne cita Kulldorff 1993). **La parte "gratuita" della probabilità, 42,5 % al 26 %, viene
dall'accettare la rovina, non dal premio.** Lo Sharpe aggiunge al primo ordine
$\varphi(\Phi^{-1}(1/b))\,s=0{,}392\,s$: 3,9 punti ogni 0,1 di Sharpe.

### 1.4 La frontiera fra $P(\times2)$ e $P(\text{sotto la metà})$

**Proposizione 4 (DERIVATO FORMALMENTE: Neyman–Pearson con due vincoli; l'ottimalità congiunta non è dimostrata
qui; richiede $0<h<b$, vincolo attivo $\beta<1-P^\ast$ e $Q(A)+Q(C)\le1$).** Fissata la probabilità $\beta=P(W_T<h)$, il tetto è dato dalla variabile a tre livelli $W_T\in\{0,h,b\}$:
$0$ sull'insieme $C$ a rapporto di verosimiglianza più basso con $P(C)=\beta$, $b$ su quello più alto, $h$ in mezzo.
Con $Q(C)=\Phi(\Phi^{-1}(\beta)+|s|\sqrt T)$ e il vincolo di budget
$Q(A)=\big(e^{rT}-h(1-Q(C))\big)/(b-h)$, si ha $P(A)=\Phi(\Phi^{-1}(Q(A))+|s|\sqrt T)$
(`goal.three_level`, `frontier_given_loss`).

### 1.5 Tabella 1.1 — il valore delle quattro classi, $b=2{,}351$ (netto al 26 %), $r=0$

| $s$ | leva costante a $x^\ast=1{,}31$ (Prop. 1) | leva costante a Kelly $x=s$ | leva costante + stop al bersaglio, $x$ ottimo (Prop. 2) | tetto $P^\ast$ (Prop. 3) | tetto con $P(W_T<\tfrac12)\le0{,}2$ (Prop. 4) |
|---|---|---|---|---|---|
| 0 | 0,095 | — | 0,425 ($x\to\infty$) | **0,425** | 0,324 |
| 0,2 | 0,134 | 0,000 | 0,460 ($x=3{,}4$) | **0,505** | 0,416 |
| 0,4 | 0,182 | 0,026 | 0,507 ($x=2{,}9$) | **0,584** | 0,516 |
| 0,6 | 0,240 | 0,130 | 0,559 ($x=2{,}5$) | **0,660** | 0,615 |
| 0,8 | 0,306 | 0,252 | 0,614 ($x=2{,}3$) | **0,730** | 0,708 |
| 1,0 | 0,379 | 0,361 | 0,670 ($x=2{,}2$) | **0,791** | 0,789 |
| 1,2 | 0,457 | 0,455 | 0,725 ($x=2{,}1$) | **0,844** | 0,844 |

$P(W_T<\tfrac12)$ vale 0,39 alla leva costante $x^\ast$ con $s=0{,}4$, 0,03 a Kelly, e $1-P^\ast$ (0,42 con $s=0{,}4$) al
tetto. Lordo ($b=2$): tetto 0,500 / 0,655 / 0,841 con $s=0$ / 0,4 / 1,0. Al 33 % ($b=2{,}493$): 0,401 / 0,560 / 0,773.

### 1.6 Comprare la digitale invece di replicarla

La politica di Browne equivale a comprare all'istante 0 una call digitale europea (Browne Prop. 4.1, VERIFICATO): in
pratica uno *spread* stretto di call a un anno (per esempio OESX dicembre 2027 su Euro Stoxx 50, 10 € per punto,
VERIFICATO; la scadenza dicembre 2027 NON VERIFICATA). Con prezzi Black–Scholes equi la probabilità è esattamente
$P^\ast$; ma il market maker vende la digitale con il *volatility skew* e il premio di volatilità, che sono il costo
della copertura che noi faremmo da soli (`goal.digital_call_probability`, IPOTESI sui parametri: volatilità fisica
0,17; implicita 0,17 o 0,19):

| $s$ | equa | skew $-0{,}15$ | vol. implicita +2 punti, skew $-0{,}15$, costo 5 % | idem, skew $-0{,}25$ |
|---|---|---|---|---|
| 0 | 0,425 | 0,371 | 0,344 | 0,314 |
| 0,4 | 0,584 | 0,528 | 0,499 | 0,466 |

Lo *skew* è la pendenza della volatilità implicita in funzione di $\ln(K/F)$; con $-0{,}15$ la digitale "sopra" costa
5–6 punti di probabilità. È un limite superiore del costo: tratta tutto lo skew come premio, mentre una parte riflette
l'asimmetria vera della distribuzione fisica. La letteratura sul segno dei rendimenti delle call fuori dal denaro sull'S&P 500 è discorde
(Bakshi–Madan–Panayotov 2010: negativi, VERIFICATO SULL'ABSTRACT; Coval–Shumway 2001: positivi e crescenti con lo
strike, NON VERIFICATO); nel repository non ci sono prezzi d'opzione, quindi questa via **non è misurata** e resta una
variante su carta del protocollo (§4).

### 1.7 Il carry come rendimento del collaterale

Il carry coperto BTC/ETH ha Sharpe alto (5,1 ± 0,8 in campione, PREMIA_X2) ma è **vincolato dal capitale** (PREMIA_X2
Prop. 4: nozionale $\le L/(L+1)$ del capitale, perché la gamba spot si paga per intero). Nel tetto della Prop. 3 non
entra come $s$ ma come $r$ sul capitale che non serve da margine:

| $r$ (carry netto sul capitale libero) | $s=0$ | $s=0{,}2$ | $s=0{,}4$ |
|---|---|---|---|
| 0 | 0,425 | 0,505 | 0,584 |
| 0,03 | 0,438 | 0,518 | 0,597 |
| 0,06 | 0,452 | 0,531 | 0,610 |
| 0,10 | 0,470 | 0,550 | 0,627 |

Con la strategia di Browne la maggior parte del capitale *non* è impegnata come margine per gran parte dell'anno
(con un turbo a leva 20 un nozionale di 3 volte il capitale impegna il 15 %), quindi il carry su quel capitale vale
fino a +2,6 punti con $r=6\,\%$. È un'approssimazione (DERIVATO FORMALMENTE): nel teorema $r$ rende su tutto il
capitale, il carry solo su quello libero; le righe 6 % e 10 % sono IPOTESI sul funding 2027. Ma richiede una seconda venue, una gamba spot pagata per intero e un funding 2027
sconosciuto (nel 2022 era quasi zero, PREMIA_X2 §0).
