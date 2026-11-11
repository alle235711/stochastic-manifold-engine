# C2 — Market making sui perpetual TradFi con prezzo giusto esterno: teoria

Stato: C2 (teoria, stimatori, registratore del sottostante, simulatore; validati su dati sintetici con verità nota).
Nessun ordine reale, nessuna API di trading (Binance o Alpaca). Sui dati veri gli strumenti li esegue l'utente.
Codice: `backend/models/market_making/fairvalue.py` (matematica pura), `backend/crypto/record_equity/` (registratore
del sottostante), `backend/crypto/mm/{fv_calibrate,fv_cli,policies,session_calendar,synthetic_fv}.py`.
Test: `backend/tests/test_crypto_fairvalue.py`, `test_crypto_mm_fv.py`, `test_crypto_record_equity.py`,
benchmark `test_crypto_mm_fv_benchmark.py` (`RUN_SLOW=1`). Notazione e numerazione di C1 (`C1_THEORY.md`) richiamate
come "C1 Prop. x".

**Domanda.** In C1 (SKLUSDT, 2 giorni, maker 0,02 %) nessuna policy ha netto positivo, nemmeno al tocco: il markout è
−3,5…−5 bp subito e piatto da 1 s a 60 s, cioè selezione avversa; lo spread catturato ≈ la commissione. Ipotesi C2:
la selezione avversa è informazione che non abbiamo. Per un perpetual il cui sottostante quota fuori da Binance
(azioni/ETF USA) quell'informazione è osservabile durante la borsa USA: quotando attorno a un prezzo giusto esterno il
markout può diventare favorevole. Obiettivo dell'utente: +1 %/giorno su 1000 USDT con la regola di fill rigida, cioè
(netto per fill in bp) × (turnover giornaliero / capitale) ≥ 100 bp. Uno zero ben misurato resta un risultato valido.

## 0. Legenda, fonti, notazione, ipotesi

**Etichette** (come C1). **DIMOSTRATO**: dimostrazione completa qui, o rimando puntuale a un enunciato letto sulla
fonte con le ipotesi controllate. **DERIVATO FORMALMENTE**: calcolo corretto con un passaggio non rigoroso dichiarato
(limite formale, teorema classico citato senza ricontrollarne la fonte). **VERIFICATO NUMERICAMENTE**: controllato
dai test indicati (seed fissi). **CONGETTURA**: né dimostrato né verificato.

| Fonte | Stato |
|---|---|
| Hoffmann, Rosenbaum, Yoshida, *Estimation of the lead-lag parameter from non-synchronous data*, Bernoulli 19(2) (2013) 426–461; arXiv:1303.4871 | **Letta** (PDF da arXiv): modello §2 (eq. (1)–(3), Def. 1–2), schema di campionamento e Assunzione B (§3.1), costruzione del contrasto HY traslato e stimatore (§3.2, eq. (9)), Teorema 1, Proposizione 1 e regola dei pareggi (§3.3). Le formule del codice coincidono con queste. |
| Hayashi, Yoshida, *On covariance estimation of non-synchronously observed diffusion processes*, Bernoulli 11(2) (2005) | **Non letta** (non su arXiv; editore non raggiungibile). Uso lo stimatore HY solo nella forma ri-enunciata da HRY §3.2 (θ = 0). |
| Guéant, Lehalle, Fernandez-Tapia (2013), arXiv:1105.3115 | Letta in C1; qui riuso solo C1 Prop. 4.2 (condizione di non quotazione) e il ruolo del valore marginale dell'inventario. |
| Filtro di Kalman lineare gaussiano (tempi discreti arbitrari), teoria di Kalman–Bucy (equazione di Riccati algebrica) | Risultati classici; la ricorsione discreta è ri-dimostrata in §1.3 nel caso che serve, il limite continuo (§1.4) è citato senza ricontrollare la fonte. |
| Documentazione Binance dei perpetual "TradFi" (lista contratti, sottostante, moltiplicatore, indice, orari) | **Non raggiungibile** dal sandbox (developers.binance.com, binance.com e fapi.binance.com bloccati). La mappa perpetual → sottostante è un file compilato dall'utente (`backend/crypto/tradfi_map.json`, voci `confirmed: false` finché l'utente non le verifica). |
| Documentazione Alpaca market data (feed IEX nel piano gratuito, limiti, codici d'errore) | **Non raggiungibile** (docs.alpaca.markets bloccato). Letto il **sorgente ufficiale** dell'SDK `alpacahq/alpaca-py` su GitHub (URL dello stream, feed `v2/iex`, handshake auth/subscribe, chiavi dei messaggi trade/quote). Limiti del piano gratuito (IEX incluso, 30 simboli, una connessione) e codici d'errore: **da memoria, non verificati** (dettagli in `crypto/record_equity/alpaca.py`). |

**Orologio.** Un solo orologio: il tempo di ricezione `rx` (ns) della macchina che registra. I due registratori
(`crypto.record` per il perpetual, `crypto.record_equity` per il sottostante) **devono girare sulla stessa macchina**;
i tempi di borsa (`ex` in ms per Binance, `exn` in ns per Alpaca) sono solo diagnostica. Il ritardo stimato in §2 è
quindi il ritardo *come lo vediamo noi*, latenze dei due feed incluse: è quello rilevante per una policy.

**Notazione.** Tempo in secondi nelle formule (ns nel codice). Log-prezzi naturali. $r(t)\in\{0,1\}$ regime: $1$
dentro una seduta regolare NYSE (09:30–16:00 New York, chiusure anticipate alle 13:00; `session_calendar.py`), $0$
altrimenti. $f_t$ stima corrente del funding rate (stream `markPrice`, costante a tratti). $\mathcal I_t$ =
informazione con timestamp $<t-L$ ($L$ latenza, C1 §6.1). Lato di un nostro fill $s_j=+1$ (compriamo) o $-1$.

**Ipotesi globali.**
- **(G1) Modello lineare gaussiano** di §1.1, rumori indipendenti fra loro e dai processi.
- **(G2) Ritardo e parametri congelati**: $\theta\ge0$, $\sigma^2_r$, $(\kappa_r,\eta^2_r,\mu_r)$, $\beta$, varianze
  d'osservazione stimati su dev (§3 del codice: `fv_calibrate.py`) e fissati nel replay.
- **(G3) Campionamento esogeno**: gli istanti di osservazione sono indipendenti dai rumori e dagli incrementi futuri.
- **(H3) di C1**: i nostri ordini non cambiano il flusso degli altri.
- **(U) Taker non informati** (dove dichiarato): l'evento "fill al tempo $t$" è condizionatamente indipendente dagli
  incrementi futuri di $(X,B,e)$ dato $\mathcal I_t$. Il caso informato è §4.

## 1. Prezzo giusto latente: modello di stato e filtro esatto

### 1.1 Modello

$$
dX_t=\sigma_{r(t)}\,dW_t,\qquad dB_t=-\kappa_{r(t)}\big(B_t-\mu_{r(t)}-\beta f_t\big)dt+\eta_{r(t)}\,dV_t,\qquad W\perp V,
$$
$X$ log-prezzo giusto del sottostante, $B$ base perpetual−sottostante (log). Il prezzo efficiente del perpetual
**insegue** il sottostante con ritardo $\theta\ge0$:
$$Y^*_t=X_{t-\theta}+B_t .$$
Osservazioni: sottostante (solo in seduta, quote IEX) $z_i=X_{s_i}+\varepsilon_i$, $\varepsilon_i\sim N(0,\rho_i)$;
perpetual (sempre) $y_j=Y^*_{t_j}+e_j$, $e_j\sim N(0,r_y)$. Nel codice $\rho_i=r_z\cdot h_i^2/\overline{h^2}$
(troncato in $[\tfrac14,4]\,r_z$) con $h_i$ semi-spread della quota e $r_z,\overline{h^2}$ stimati su dev (§3.1): la
media è quella stimata, la forma eteroschedastica è una scelta di modello. Fuori seduta non c'è alcuna osservazione
del sottostante: l'unica informazione è il perpetual stesso.

*Cosa assorbe $B$.* In log, un moltiplicatore costante del contratto, il cambio USDT/USD e il premio del perpetual
sono costanti additive: finiscono in $\mu$. La dipendenza dal funding ($\beta f_t$) traduce il meccanismo del
premium index (premio e funding si muovono insieme). Che per i perpetual TradFi l'indice e il funding di Binance
seguano lo stesso meccanismo dei perpetual crypto **non è verificato**. Fuori seduta $B$ non è identificato
separatamente da $X$ (si osserva solo la somma): il codice usa per entrambi i regimi i parametri della base stimati
in seduta (§3.2). Se la base sia stazionaria a mercato chiuso è una **CONGETTURA**.

### 1.2 Rappresentazione nel "tempo di guida"

Sia $S_u:=(X_u,\,B_{u+\theta})$. **Lemma 1.1 (DIMOSTRATO).** $S$ è un processo di Markov gaussiano a componenti
indipendenti: $X_u$ passeggiata con varianza $\int\sigma^2_{r(v)}dv$ sull'orologio di $X$, $B_{u+\theta}$ OU con i
parametri del regime $r(u+\theta)$. Su un intervallo a regime costante di durata $\Delta$ la transizione esatta di
$B$ è $b'=\varphi b+c+w$, $\varphi=e^{-\kappa\Delta}$, $c=\mu_{\rm eff}(1-\varphi)$,
$\operatorname{Var}w=\eta^2(1-\varphi^2)/(2\kappa)$ (limite $\kappa\to0$: passeggiata); su un intervallo che
attraversa cambi di regime si **compongono** le trasformazioni affini-gaussiane
$(\varphi_2\varphi_1,\ \varphi_2c_1+c_2,\ \varphi_2^2q_1+q_2)$ (proprietà di Markov). Ogni osservazione è una misura
lineare di $S$ a un "tempo di guida" $u$: il sottostante osservato in $s$ è $(1,0)S_s+\varepsilon$, il perpetual
osservato in $t$ è $(1,1)S_{t-\theta}+e$. *Dim.* La traslazione temporale di un OU è un OU con lo stesso generatore;
l'indipendenza di $W,V$ dà l'indipendenza delle componenti; la composizione segue da $b_2=\varphi_2(\varphi_1b_0+c_1+w_1)+c_2+w_2$. $\square$
(`ou_step`, `compose`; test `test_ou_step_composition_is_exact_and_random_walk_limit`.)

### 1.3 Filtro di Kalman esatto con tempi irregolari

**Proposizione 1.1 (DIMOSTRATO sotto G1–G3; VERIFICATO NUMERICAMENTE).** Elaborando le misure in ordine non
decrescente di $u$ con le ricorsioni standard (predizione con la transizione esatta di Lemma 1.1, aggiornamento di
Joseph), lo stato $(\hat S_u,P_u)$ è media e covarianza della legge condizionata di $S_u$ date le misure elaborate.
L'implementazione (`FairValueFilter`) rispetta l'ordine in $u$ senza mai attendere:

1. all'istante reale $\tau$ (tutti gli eventi con timestamp $\le\tau$ consegnati) ogni misura futura ha $u\ge\tau-\theta$
   (perpetual: $u=t-\theta$ con $t\ge\tau$; sottostante: $u=s\ge\tau$);
2. quindi le misure del sottostante con $u\le\tau-\theta$ si fondono per sempre nello stato principale, in ordine;
   quelle con $u\in(\tau-\theta,\tau]$ restano in coda e si applicano a una **copia** (la "testa");
3. una misura del perpetual (tempo di guida $t-\theta$) svuota prima la coda fino a $t-\theta$, poi aggiorna lo stato
   principale.

*Dim.* Per (G1) il problema è lineare gaussiano su una griglia irregolare di tempi; il filtro di Kalman discreto
calcola esattamente la legge condizionata se le misure sono elaborate in ordine di tempo (la predizione va solo in
avanti). Il punto 1 garantisce che nessuna misura con $u$ già superato dallo stato principale possa più arrivare;
misure allo stesso $u$ sono indipendenti dato $S_u$ e i loro aggiornamenti commutano. La testa è lo stato principale
più la coda nello stesso ordine: svuotare la coda nello stato principale non la cambia. (G3) rende lecito
condizionare sui tempi d'osservazione. $\square$ Il test `test_filter_equals_batch_gaussian_conditioning` confronta
il filtro con il condizionamento gaussiano in blocco (matrice di covarianza congiunta di tutte le misure) per
$\theta\in\{0;\,0{,}7;\,2{,}5\}$ s con un cambio di regime: medie uguali a $10^{-11}$ (log), varianze a $10^{-6}$ relativo.

**Definizione (prezzo giusto del perpetual).** $F_t:=E[X_t+B_{t+\theta}\mid\mathcal I_t]=(1,1)\hat S_t$, con varianza
$V_F=(1,1)P_t(1,1)^\top$: la testa predetta a $u=t$. Il codice rifiuta (`LookAheadError`) una stima al tempo $t$ se
è stato ingerito un evento con timestamp $\ge t-L$.

**Corollario 1.2 (interpretazione; DIMOSTRATO, regime costante su $[t,t+\tau]$).** Per $\tau\ge\theta$
$$E[Y^*_{t+\tau}\mid\mathcal I_t]=F_t+\big(1-e^{-\kappa(\tau-\theta)}\big)\big(\mu_{\rm eff}-\hat b_{t+\theta}\big).$$
*Dim.* $X$ è martingala: $E[X_{t+\tau-\theta}\mid\mathcal I_t]=\hat x_t$; media condizionata dell'OU da $t+\theta$ a
$t+\tau$. $\square$ Quindi $F_t$ è il prezzo efficiente del perpetual atteso fra $\theta$ secondi, a meno di una
deriva $O(\kappa\tau)$ (mezza vita della base stimata su dati sintetici: minuti; su dati reali da misurare).

### 1.4 Varianza a posteriori in funzione del tempo dalla chiusura

**Proposizione 1.3 (DIMOSTRATO).** Se dopo la chiusura $t_c$ non arriva alcuna misura,
$P_{XX}(t)=P_{XX}(t_c)+\sigma_0^2\,(t-t_c)$: crescita lineare (solo passi di predizione). (Test
`test_posterior_variance_grows_linearly_after_the_close_without_observations`, uguaglianza a $10^{-9}$.)

**Proposizione 1.4 (DERIVATO FORMALMENTE; VERIFICATO NUMERICAMENTE).** Se fuori seduta si osserva solo il perpetual,
ogni $\Delta$ secondi con varianza $r_y$, nel limite $\Delta\to0$ con $R=r_y\Delta$ fisso la covarianza converge alla
soluzione stabilizzante dell'equazione algebrica di Riccati
$$0=AP+PA^\top+Q-PH^\top R^{-1}HP,\qquad A=\operatorname{diag}(0,-\kappa_0),\ Q=\operatorname{diag}(\sigma_0^2,\eta_0^2),\ H=(1,1).$$
$(A,H)$ è osservabile per $\kappa_0>0$ ($H$ e $HA=(0,-\kappa_0)$ hanno rango 2) e $(A,Q^{1/2})$ è controllabile:
esistenza, unicità e convergenza sono la teoria classica di Kalman–Bucy (citata, non ricontrollata: per questo
"derivato"). Il test `test_offsession_filter_converges_to_the_riccati_steady_state` trova $P_{XX}$ del filtro
discreto entro il 5 % di `offsession_steady_state`. Conseguenza: fuori orario l'incertezza su $X$ **satura**
(il perpetual lo osserva a meno della varianza stazionaria della base), invece di crescere come in Prop. 1.3; quanto
valga il vincolo dipende dall'ipotesi (non verificata) di base stazionaria a mercato chiuso. Ciò che decide se
quotare non è $P_{XX}$ ma il vantaggio informativo delle controparti (§4).

## 2. Lead-lag non sincrono: Hayashi–Yoshida traslato

### 2.1 Stimatore

Con i tempi di osservazione di $X$ (sottostante) e $Y$ (perpetual) si formano gli intervalli
$I=(s_i,s_{i+1}]$, $J=(t_j,t_{j+1}]$ e gli incrementi $X(I)$, $Y(J)$. Il contrasto HY traslato di HRY (2013, §3.2) è
$$U(\vartheta)=\mathbf 1_{\vartheta\ge0}\sum_{I,J:\,\bar I\le T}X(I)Y(J)\,\mathbf 1\{I\cap J_{-\vartheta}\ne\emptyset\}
+\mathbf 1_{\vartheta<0}\sum_{I,J:\,\bar J\le T}X(I)Y(J)\,\mathbf 1\{J\cap I_{\vartheta}\ne\emptyset\},$$
$H_\vartheta=H+\vartheta$; lo stimatore è $\hat\vartheta=\min\arg\max_{\vartheta\in\mathcal G}|U(\vartheta)|$ (eq. (9) e
regola dei pareggi di §3.3). Convenzione di HRY: $\vartheta>0$ ⇔ $X$ guida e $Y$ segue ($Y_t=\tilde Y_{t-\vartheta}$),
esattamente il $\theta$ di §1.1 con $X$ = sottostante, $Y$ = perpetual.

**Lemma 2.1 (DIMOSTRATO).** (i) I due casi coincidono con l'unica condizione $I\cap(J-\vartheta)\ne\emptyset$, perché
$J\cap(I+\vartheta)\ne\emptyset\iff(J-\vartheta)\cap I\ne\emptyset$ (traslazione). Le restrizioni $\bar I\le T$,
$\bar J\le T$ sono effetti di bordo e il codice non le applica. (ii) Per intervalli semiaperti
$(a,b]\cap(c-\vartheta,d-\vartheta]\ne\emptyset\iff a<d-\vartheta\ \wedge\ c-\vartheta<b$; poiché i $J$ formano una
partizione ordinata, gli indici $j$ ammessi sono contigui, $[\,\#\{d_j\le a+\vartheta\},\ \#\{c_j<b+\vartheta\})$, e
$U(\vartheta)=\sum_iX(I_i)\,(C_{hi}-C_{lo})$ con $C$ somme cumulate di $Y(J)$: calcolo **esatto** in
$O((n_x+n_y)\log n_y)$ per ogni $\vartheta$ (`hy_contrast`; test contro la somma doppia `hy_brute`). $\square$

**Teorema (HRY 2013, Teo. 1; letto sulla fonte).** Sotto l'Assunzione A (coppia di semimartingale regolari con
lead-lag, Def. 1–2) e B (esiste $v_n\to0$ con $v_n^{-1}\Delta_n\to0$ in probabilità, $\Delta_n$ massimo passo dei due
campionamenti; tempi di arresto opportuni; griglia $\mathcal G^n$ con $\#\mathcal G^n=O(v_n^{-\gamma})$ e maglia
$\rho_n$ con $\rho_n\min\{E\#\mathcal I,E\#\mathcal J\}\to0$), $v_n^{-1}(\hat\vartheta_n-\vartheta)\to0$ in probabilità
sull'evento $\{\langle X^c,\tau_{-\vartheta}(Y^c)\rangle_T\ne0\}$.

### 2.2 Identificabilità, rumore, diagnostica

**HRY Prop. 1 (letta; caso Bachelier sincrono).** Vicino al vero ritardo
$U(\tilde\vartheta)\approx\sigma_1\sigma_2\big(T\rho\,\varphi(\Delta_n^{-1}(\tilde\vartheta-\vartheta))+T^{1/2}\Delta_n^{1/2}\sqrt{1+\rho^2\varphi(\cdot)}\,\xi_n\big)$,
$\varphi$ funzione cappello: il picco emerge sul fondo $\propto\Delta_n^{1/2}|N(0,1)|$ se $\rho\,T^{1/2}\Delta_n^{-1/2}\gg1$.
Diagnostica nel codice: `peak_ratio` = $\max|U|/\operatorname{mediana}|U|$ sulla griglia (sotto 3 la calibrazione
scrive che il ritardo è debolmente identificato) e la correlazione HY $\rho(\vartheta)=U/\sqrt{RV_XRV_Y}$.

**Proposizione 2.2 (rumore di microstruttura; DIMOSTRATO).** Se si osservano $X+\varepsilon$ e $Y+e$ con rumori a
media nulla, indipendenti fra loro e da $(X,Y)$ e dai tempi, allora $E[U^{\rm rum}(\vartheta)\mid\text{tempi}]=E[U(\vartheta)\mid\text{tempi}]$.
*Dim.* Ogni termine aggiuntivo contiene almeno un fattore di rumore moltiplicato per un incremento dell'altro
processo o per il rumore dell'altro: valore atteso nullo per indipendenza. $\square$ Il rumore aumenta solo la
varianza (HRY non trattano il rumore); per contenerla il codice sfoltisce entrambe le serie al tick precedente su
100 ms (`previous_tick`) prima del contrasto. Che il rumore delle quote IEX sia indipendente da quello del book
Binance è plausibile (sedi diverse) ma è una **CONGETTURA**.

**Osservazione 2.3 (segno).** $\hat\theta<0$ significa che il perpetual **guida** il sottostante (fuori dalla seduta o
per sedi più veloci): allora l'informazione esterna arriva tardi e non c'è vantaggio; il filtro usa
$\theta=\max(\hat\theta,0)$ e la calibrazione lo annota. Il contrasto è additivo su finestre disgiunte: si somma
seduta per seduta.

## 3. Markout condizionato e policy

### 3.1 Identità del P&L rispetto a $F$

**Proposizione 3.1 (DIMOSTRATO).** C1 Prop. 1.1 vale per qualunque riferimento reale; con
$\tilde m_j:=e^{F_{d(j)}}$ ($F$ della decisione che ha piazzato l'ordine eseguito) e $\tilde\mu_j=m(u_j)$, dividendo per
$C$ con $N_j=q_jp_j$ come in C1 §5:
$$R=\frac1C\sum_jN_j\big(\underbrace{s_j(\tilde m_j-p_j)/p_j}_{\text{edge pianificato }e_j}+\underbrace{s_j(m(u_j)-\tilde m_j)/p_j}_{\text{markout rispetto a }F}-f\big)+\frac1C\Big[Q_0(m_T-m_0)+\sum_js_jq_j(m_T-m(u_j))\Big]-\frac{\mathcal F}C .$$
Il report di `fv-replay` mostra l'edge pianificato medio ai fill (`fair_edge_bps`) accanto al markout rispetto al mid.
Le due scomposizioni differiscono per $s_j(\tilde m_j-m_{t_j-})$: il markout rispetto al mid del perpetual è il
markout rispetto a $F$ **meno** lo scarto $s_j\cdot(m-F)$ al fill.

### 3.2 Markout atteso e prevedibilità

**Proposizione 3.2 (DIMOSTRATO sotto G1–G3, H3, (U), regime costante).** Per un ordine piazzato al tempo $d$ al prezzo
$p$ ed eseguito in $t\ge d$, e $\tau\ge\theta$,
$$E\big[s\,(e^{Y^*_{t+\tau}}-p)/p\ \big|\ \mathcal I_d,\ \text{fill}\big]=s\,(e^{F_d}-p)/p+O(\kappa\tau)+O(V_F).$$
*Dim.* Per (U) il fill non informa sugli incrementi successivi; $F$ è una martingala nella filtrazione
dell'informazione (proprietà della torre), quindi $E[F_t\mid\mathcal I_d]=F_d$; Cor. 1.2 dà il termine di deriva della
base; il passaggio dal log al prezzo costa $O(V_F)$ (convessità). $\square$ Con taker informati si aggiunge il termine
negativo di §4. Ne segue che il netto atteso per fill è l'edge pianificato meno la commissione meno la selezione
avversa residua: la condizione di quotazione di P3f (§3.4) è esattamente questa.

**Proposizione 3.3 (varianza prevedibile; DIMOSTRATO nel caso ideale, VERIFICATO NUMERICAMENTE con rumore).** Sia
$\Delta_\tau y_t=y_{t+\tau}-y_t$ e $s_t=y_t-F_t$ lo scarto (log). (a) Poiché $y_t\in\mathcal I$ e
$E[y_{t+\tau}\mid\mathcal I_t]=F_t+O(\kappa\tau)$ per $\tau\ge\theta$, la regressione di $\Delta_\tau y$ su $s$ ha
coefficiente $\beta=-1$ per **ogni** $\theta$ (anche $\theta=0$, dove $s$ è il solo rumore che rientra): $\beta$ non
distingue il ritardo. (b) Ciò che lo distingue è $R^2$. Nel caso ideale (sottostante osservato senza rumore e con
continuità, perpetual senza rumore, $\kappa\theta\ll1$) $s_t=-(X_t-X_{t-\theta})+O(\kappa\theta)$, quindi
$\operatorname{Var}s=\sigma^2\theta$ e
$$R^2(\tau)=\theta/\tau\quad(\tau\ge\theta),\qquad R^2(\tau)=1\quad(\tau<\theta).$$
Sul mercato sintetico ($\theta=2$ s, $\sigma=2{,}5$ bp/$\sqrt{\rm s}$, rumore IEX 0,5 bp, tick 1 bp) la calibrazione
misura $R^2(10\,{\rm s})=0{,}175$ e $R^2(60\,{\rm s})=0{,}030$ contro $0{,}2$ e $0{,}033$ teorici; $R^2(1\,{\rm s})=0{,}57$
(contro 1: rumore). Nel controllo negativo $\theta=0$: $R^2<0{,}01$ e $\beta\in[-0{,}4,-0{,}1]$ (l'errore
d'arrotondamento al tick del mid è persistente, non bianco: il modello è lì mal specificato, e lo dichiaro). (Test
`test_calibration_recovers_lag_volatility_noise_and_basis`, `test_calibration_negative_control_finds_no_lag_and_no_predictability`.)
**Ordine di grandezza dell'edge disponibile**: lo scarto tipico è $\sigma\sqrt\theta$, cioè
$\approx\sqrt{2/\pi}\,\sigma\sqrt\theta$ in media assoluta: con $\sigma=1{,}3$ bp/$\sqrt{\rm s}$ (2 %/giorno su 6,5 ore) e
$\theta=1$ s, circa 1 bp. È un numero piccolo rispetto agli spread osservati (20–45 bp): la teoria dice che il
guadagno non viene dal ritardo medio ma dagli istanti in cui il sottostante si è mosso molto e il perpetual non
ancora, cioè dalla coda di $|X_t-X_{t-\theta}|$ e dal fatto di non essere colpiti lì.

### 3.3 Policy

**P3** (quote attorno a $F$, larghezza dipendente dall'incertezza). Con $c=e^{F_t}$, $w_t=\delta_0+z\sqrt{V_F(t)}$ (bp) e
inventario $q$ in unità d'ordine:
$$b=\Big\lfloor c\,(1-(w_t+k_qq)10^{-4})/\text{tick}\Big\rfloor,\qquad a=\Big\lceil c\,(1+(w_t-k_qq)10^{-4})/\text{tick}\Big\rceil,$$
poi post-only (bid < ask visibile, ask > bid visibile) e limiti $|q|\le Q$ (regole comuni di C1). $k_q$ è uno
spostamento lineare per unità d'inventario (approssimazione al primo ordine del valore relativo GLFT in $q$;
**DERIVATO**). P3 quota anche fuori seduta, attorno al perpetual filtrato: è il confronto che misura quanto vale il
filtro di P3f.

**P3f** = P3 + filtro di non quotazione. Nessuna quota se (i) $r(t)=0$; (ii) l'ultima osservazione del sottostante è
più vecchia di $A_{\max}$ (default 5 s); (iii) $\sqrt{P_{XX}}>S_{\max}$ (default 10 bp). Per lato, con l'edge
pianificato $e_b=(c-p_b)/p_b$, $e_a=(p_a-c)/p_a$ calcolato **dopo** il post-only:
$$\text{bid se } e_b\ge f+c_{AS}+m+k_qq,\qquad\text{ask se } e_a\ge f+c_{AS}+m-k_qq .$$
**Giustificazione (DERIVATO).** C1 Prop. 4.2: quotare un lato è ottimale solo se il guadagno atteso per fill supera
il valore marginale dell'inventario ($\theta_q-\theta_{q\pm1}$ nella forma $\theta$); per Prop. 3.2 il guadagno atteso
è $e-f-c_{AS}$; il valore marginale è approssimato da $k_qq$. Il segno conta: il lato che **riduce** $|q|$ ha soglia
più bassa. (Senza questo termine, nel sintetico P3f restava bloccato a inventario $-Q$: l'unico lato ammesso
dall'inventario era escluso dal filtro. Test `test_p3f_edge_filter_keeps_the_inventory_reducing_side`.)
$c_{AS}$ è congelato su dev: $c_{AS}=\max(0,-\overline{mk^F})$, media del markout rispetto a $F$ (orizzonte mediano,
default 10 s) delle stampe taker con profondità del lato passivo rispetto a $F$ almeno $\delta_0$; è l'analogo di
C1 Prop. 4.1 (esatto a latenza nulla per una policy che quota *sempre* a quella profondità da $F$; P3f quota in modo
condizionato, quindi è un'approssimazione).

### 3.4 Condizione per l'1 % al giorno

**Proposizione 3.4 (DIMOSTRATO come identità; DERIVATO come approssimazione in media).** Da Prop. 3.1, con $n_f$ fill al
giorno di nozionale $N$ e netto medio per fill $\bar e$ (bp, dopo commissione e selezione avversa),
$E[R_d]\approx n_fN\bar e/C$ (il termine d'inventario ha media nulla sotto C1 (H4) ma varianza no). Per $R_d\ge100$ bp:
$$\bar e\cdot n_f\ \ge\ 100\,C/N\qquad(C=1000,\ N=20:\ \bar e\,n_f\ge5000\ \text{bp·fill/giorno}).$$

| netto per fill $\bar e$ | fill/giorno necessari | turnover/capitale | volume in seduta necessario al 5 % di partecipazione |
|---|---|---|---|
| 1 bp | 5000 | 100× | 2,0 M USDT |
| 2 bp | 2500 | 50× | 1,0 M USDT |
| 5 bp | 1000 | 20× | 400 k USDT |
| 10 bp | 500 | 10× | 200 k USDT |
| 20 bp | 250 | 5× | 100 k USDT |

(`required_net_per_fill_bps`; colonna di destra $=n_fN/0{,}05$.) P3f quota solo in seduta: 1000 fill in 6,5 ore sono
un fill ogni 23 s. Due tetti indipendenti, entrambi misurati dalla calibrazione: (i) partecipazione; (ii) flusso: sotto la
regola rigida e a latenza nulla un lato a profondità $\delta$ da $F$ può essere eseguito al più dalle stampe taker che
passano oltre quella profondità (C1 Prop. 2.3), e la tabella "Taker prints by depth of the passive side vs F" di
`calibration.md` le conta per seduta (le stampe di uno stesso sweep sono contate separatamente: è un limite superiore
largo). Se la colonna delle stampe oltre $f+c_{AS}$ non arriva a qualche migliaio per seduta, l'obiettivo è
**infattibile** su quel simbolo prima ancora del replay.

## 4. Fuori orario: quando non quotare è ottimale

### 4.1 Taker informati

Modello: dato il nostro $F$, un taker informato conosce $V$ con $V-F\sim N(0,\Sigma)$ ($\Sigma$ = il suo vantaggio
informativo, in bp²) e vende al nostro bid $F-\delta$ se e solo se $V<F-\delta$ (trading senza costi per lui).

**Proposizione 4.1 (DIMOSTRATO).** Il guadagno lordo atteso per fill è
$$g_1(\delta,\Sigma)=\delta-\sqrt\Sigma\,\lambda(\delta/\sqrt\Sigma)<0\quad\forall\delta,\qquad\lambda(x)=\frac{\phi(x)}{\Phi(-x)}.$$
*Dim.* Con $D=V-F$, il fill è $\{D<-\delta\}$ e il guadagno $V-(F-\delta)=D+\delta$; $E[D\mid D<-\delta]=-\sqrt\Sigma\lambda(\delta/\sqrt\Sigma)$
(momento della normale troncata). $\lambda(x)>x$ per ogni $x$: ovvio per $x\le0$; per $x>0$ è la disuguaglianza di
Gordon $\Phi(-x)<\phi(x)/x$, che segue da $\int_x^\infty\phi(u)du<\int_x^\infty\frac ux\phi(u)du=\phi(x)/x$. $\square$
(Test Monte Carlo `test_informed_gain_per_fill_is_negative_and_matches_monte_carlo`.)

**Proposizione 4.2 (DIMOSTRATO).** Con taker non informati di Poisson con intensità di profondità $Ae^{-k\delta}$
(C1 (I)) e informati che arrivano a tasso $\lambda_i$, il guadagno atteso per unità di tempo di un lato quotato a
profondità $\delta$ da $F$, commissione $f$, è
$$g(\delta,\Sigma)=Ae^{-k\delta}(\delta-f)+\lambda_i\big[(\delta-f)\Phi(-\delta/\sqrt\Sigma)-\sqrt\Sigma\,\phi(\delta/\sqrt\Sigma)\big].$$
*Dim.* Formula di Campbell per i non informati; per gli informati $E[(D+\delta-f)\mathbf 1\{D<-\delta\}]$ con
$E[D\mathbf 1\{D<-\delta\}]=-\sqrt\Sigma\phi(\delta/\sqrt\Sigma)$. $\square$ Sia $\psi(x)=\phi(x)-x\Phi(-x)=E[(Z-x)^+]>0$,
decrescente, $\psi(0)=1/\sqrt{2\pi}$. Per $f\ge0$ il termine informato è $\le-\sqrt\Sigma\,\psi(\delta/\sqrt\Sigma)$.

**Osservazione 4.3.** $\sup_\delta g>0$ per ogni $\Sigma$: per $\delta\to\infty$ la coda gaussiana degli informati
($e^{-\delta^2/2\Sigma}$) decade più in fretta di quella esponenziale dei non informati. Come in C1 Prop. 4.2, "si
quota sempre" ma a profondità dove i fill sono trascurabili. La domanda giusta è se esiste una profondità con
guadagno **almeno** $\rho>0$ per unità di tempo ($\rho$ = la quota oraria dell'obiettivo, o un costo opportunità).

**Proposizione 4.4 (soglia di non quotazione; DIMOSTRATO, $f\ge0$).** Siano $U^*=Ae^{-kf-1}/k$ (massimo del termine non
informato, in $\delta=f+1/k$) e $\delta_{\max}=\sup\{\delta\ge f+1/k:\,Ae^{-k\delta}(\delta-f)\ge\rho\}$. Se $U^*\le\rho$
nessuna profondità raggiunge $\rho$. Altrimenti, per ogni
$$\Sigma>\Sigma^*,\qquad\sqrt{\Sigma^*}=\max\Big(\delta_{\max},\ \frac{U^*-\rho}{\lambda_i\,\psi(1)}\Big),$$
si ha $\sup_\delta g(\delta,\Sigma)<\rho$: **non quotare** è ottimale rispetto alla soglia $\rho$.
*Dim.* Per $\delta>\delta_{\max}$: il termine non informato è $<\rho$ e quello informato $\le0$. Per
$\delta\le\delta_{\max}\le\sqrt\Sigma$: $\psi(\delta/\sqrt\Sigma)\ge\psi(1)$ (monotonia), quindi
$g\le U^*-\lambda_i\sqrt\Sigma\,\psi(1)<\rho$. $\square$ (`no_quote_sigma_threshold`; test: il massimo su una griglia di
profondità resta sotto $\rho$ per $\Sigma=1{,}01\,\Sigma^*,2\Sigma^*,10\Sigma^*$.)

### 4.2 Il vantaggio informativo in funzione dell'orario

$\Sigma$ non è la nostra varianza ma la **differenza** fra la nostra e quella delle controparti informate. Sotto
l'ipotesi che gli informati conoscano $X$ (feed SIP/diretti, after-hours, futures: **CONGETTURA** su chi siano):

- *In seduta* (DERIVATO): $\Sigma_{\rm in}\approx\sigma_1^2\,(L+a)+\rho_{\rm IEX}$, $a$ ritardo della nostra ultima
  quota IEX rispetto al prezzo consolidato. Con $\sigma_1=1{,}3$ bp/$\sqrt{\rm s}$, $L+a\approx1$ s: $\Sigma_{\rm in}\approx2$ bp².
  È piccolo rispetto a spread di 20–45 bp: è il caso in cui Prop. 4.4 permette di quotare.
- *Fuori seduta* (DERIVATO da Prop. 1.3–1.4): $\Sigma_{\rm off}(t)\approx\min\{P_{XX}(t_c)+\sigma_0^2(t-t_c),\ P^\infty_{XX}\}$
  (con il solo perpetual l'incertezza su $X$ satura a $P^\infty_{XX}$, ordine della varianza stazionaria della base).
  Il tempo dopo la chiusura oltre il quale non conviene quotare è $T^*=(\Sigma^*-P_{XX}(t_c))/\sigma_0^2$ se
  $\Sigma^*<P^\infty_{XX}$. Esempio **illustrativo** (numeri ipotetici): rendimento notturno con deviazione 1,5 %
  distribuito su 17,5 ore ⇒ $\sigma_0\approx0{,}6$ bp/$\sqrt{\rm s}$; $\Sigma^*=(3\ {\rm bp})^2$ ⇒ $T^*\approx25$ s. È la
  giustificazione quantitativa della regola (i) di P3f (fermarsi alla chiusura). Con informazione esterna ai mercati
  USA (Asia/Europa, notizie) la congettura che gli informati conoscano $X$ fuori orario è più debole: il dato che
  decide è il markout dei fill notturni di P3, che il replay misura.

## 5. Protocollo statistico e MDE

**5.1 Causalità** (come C1 §6.1, implementata e testata): stime al tempo $t$ solo da eventi con timestamp $<t-L$
(`CausalClock` nel filtro, `LookAheadError`); ordini vivi da $t+L$, cancellazioni effettive in $t+L$; fill solo per
stampe strettamente attraverso il prezzo; markout e inventario residuo solo per la valutazione. Le osservazioni del
sottostante non eseguono mai ordini e i buchi del registratore equity non cancellano gli ordini del perpetual: il
filtro di staleness di P3f reagisce alla mancanza di osservazioni.

**5.2 Dati e split (PROPOSTA, non attiva).** Tutti i dati registrati sono dopo l'holdout di C0 (2026-08-01): serve lo
split congelato di C1 §6.3 (`crypto/mm/rec_split.py`, `--rec-split FILE` obbligatorio per `fv-calibrate` e
`fv-replay`; il file è controllato su **ogni** record di **ogni** flusso, perpetual, sottostante e mark). Proposta
(file d'esempio `docs/crypto/c2_rec_split.PROPOSED.json`, non letto da alcun codice):

| periodo | finestra `rx` (UTC) | sedute NYSE | uso |
|---|---|---|---|
| rodaggio | fino al 2026-11-16 | — | avvio e verifica dei registratori, nessuna analisi |
| dev | [2026-11-16, 2026-12-01) | 10 (la 27/11 chiude alle 13:00; 26/11 chiuso) | calibrazione sulle prime 4 sedute [16/11, 20/11), replay esplorativo sulle altre 6 [20/11, 01/12) |
| holdout | da 2026-12-01 | ≥ 20 fino al 29/12 | non letto dal codice esplorativo; un test confermativo richiede un protocollo pre-registrato e una modifica deliberata (come C1) |

`frozen_at` va messo all'istante del commit del file, **prima** di qualunque esecuzione su dati registrati dopo il
16/11; `check_not_peeked` rifiuta lo split se nel registro c'è già una prova `crypto_mm*` su sorgente `rec` anteriore a
`frozen_at` (anche una prova C1: in tal caso l'utente decide se ripartire con un nuovo intervallo di dev).

**5.3 Endpoint.** Unità: giorno di borsa (la seduta NYSE cade dentro un giorno UTC, quindi coincide con il giorno UTC
del simulatore). Primario: $\bar R$ netto di P3f a 200 ms contro la policy nulla. Secondari: P3f−P0 e P3−P0 appaiati
per giorno, P3f−P3 (vale il filtro?), markout dei fill, edge pianificato; ogni latenza 50/200/1000 ms. Una sola
famiglia di Benjamini–Hochberg a $q=0{,}10$ (già nel report). Errori Newey–West con lag $\lfloor4(T/100)^{2/9}\rfloor$
e bootstrap a blocchi circolare; le statistiche per fill sono solo descrittive (i fill di uno stesso giorno non sono
indipendenti: l'unità d'inferenza è il giorno).

**5.4 MDE in funzione dei giorni di borsa (DIMOSTRATO per un test z a due code, $\alpha=0{,}05$, potenza 0,80).**
$\mathrm{MDE}=(z_{0,975}+z_{0,80})\,\sigma_R\sqrt{\mathrm{deff}/T}=2{,}80\,\sigma_R\sqrt{\mathrm{deff}/T}$
(`mde_in_sd`), $\sigma_R$ deviazione standard del rendimento giornaliero della policy, stimata su dev.

| $T$ (giorni di borsa) | 5 | 10 | 20 | 40 | 60 |
|---|---|---|---|---|---|
| MDE / $\sigma_R$ | 1,25 | 0,89 | 0,63 | 0,44 | 0,36 |
| $T$ minimo per MDE ≤ 1 %/giorno se $\sigma_R=1$ % | | | | | 8 |
| idem se $\sigma_R=2$ % | | | | | 32 |
| idem se $\sigma_R=3$ % | | | | | 71 |

Lettura: 20 sedute bastano a vedere l'1 %/giorno solo se il rendimento giornaliero della policy oscilla meno di
1,6 % circa. Sotto le 60 giornate il report è **descrittivo** (regola del repo); nessuna regola d'arresto sui risultati
intermedi; ogni prova è una riga del registro (`crypto_mm_c2_calibrate`, `crypto_mm_c2_replay`).

## 6. Verificato numericamente (mercato sintetico, `synthetic_fv.py`)

Mercato: $X$ con $\sigma=2{,}5$ bp/$\sqrt{\rm s}$; base OU (mezza vita 7 min, $\mu=10$ bp); perpetual = $X_{t-\theta}+B_t$ sul
tick (1 bp) ± 3 tick; sottostante osservato 5 volte al secondo con rumore 0,5 bp; taker non informati (sweep a
profondità esponenziale) e arbitraggisti che conoscono $X_t+B_t$ e colpiscono il tocco quando è oltre 1 bp dal valore
vero (la selezione avversa di C1). Controllo negativo: $\theta=0$ (gli arbitraggisti non trovano mai nulla).

| risultato | valore | test |
|---|---|---|
| filtro = condizionamento gaussiano in blocco | medie $10^{-11}$, varianze $10^{-6}$ rel. | `test_filter_equals_batch_gaussian_conditioning` |
| ritardo HY ritrovato | errore ≤ 100 ms (la maglia) su $\theta=2$ s, 1,5 s, 0; asincrono Poisson ±: $\theta=1{,}3$, $-0{,}8$, 0 s | `test_lead_lag_*`, `test_calibration_*` |
| $\sigma^2$, rumore IEX, base | 4 h: $\sigma^2$ entro 10 %, rumore entro 30 %, $\kappa$ entro 50 %. 12 seed × 2 h: errore su $\theta$ = 0 ms in tutti, $\hat\sigma^2/\sigma^2$ mediana 1,001 [0,92; 1,04], $\hat\kappa/\kappa$ mediana 1,33 [0,52; 2,37] (la base è il parametro meno preciso) | `test_calibration_recovers_*`, `test_calibration_spread_over_seeds` |
| stimatore OU con lag $m$ | lag 30 s: 10°–90° pct di $\hat\kappa/\kappa$ ≈ 0,8–1,7; lag 1: 0,4–2,4 | `test_ou_from_autocov_is_noise_immune_and_lag_m_beats_lag_1` |
| markout a 10 s, $\theta=2$ s | P3 **+1,4 bp** (IC HAC esclude 0), P0 **−1,7 bp** | `test_p3_markout_is_positive_with_a_lag_and_touch_quoting_is_adversely_selected` |
| markout a 10 s, $\theta=0$ | P3 e P0 ≈ 0 (IC contiene 0) | `test_negative_control_no_lag_no_markout` |
| markout a 10 s (bp) in funzione di $\theta$, P0 / P3 | 0 s: +0,01 / +0,01; 0,5 s: −0,01 / +0,19; 1 s: −0,59 / +0,49; 2 s: −1,46 / +1,56; 4 s: −2,38 / +2,08 | `test_p3_markout_grows_with_the_true_lag` |
| costo | una seduta (6,5 h, 397 k eventi di cui 104 k del sottostante): calibrazione 13 s (3 passate), replay 66 s con 12 agenti (4 policy × 3 latenze, ≈ 14 µs per evento e agente), picco di memoria 174 MB, 6,7 MB di gz per seduta | `test_one_full_session_calibrate_and_replay_throughput_and_memory` |

I numeri del sintetico verificano il codice e la teoria **sotto il modello**: non dicono nulla sul mercato vero (dove il
flusso non informato, gli spread e il ritardo sono da misurare).

## 7. Cosa non è verificato

- **Perpetual TradFi su Binance**: esistenza dei simboli (SONYUSDT, MDBUSDT, CRMUSDT, ANETUSDT, GDXUSDT), sottostante,
  moltiplicatore, composizione e orari dell'indice, meccanismo del funding: non verificati (siti Binance non
  raggiungibili). La mappa è dell'utente; le voci spedite sono **ipotesi dal nome** con `confirmed: false`, e
  `fv-calibrate`/`fv-replay` le rifiutano finché l'utente non le conferma. Il campo `ip` (index price) dello stream
  `markPrice`, già registrato, potrebbe essere un'altra osservazione esterna: composizione ignota, non usato.
- **Alpaca**: feed IEX nel piano gratuito, limite di 30 simboli, una connessione, codici d'errore: da memoria, non
  verificati; letto solo il sorgente dell'SDK ufficiale (URL, handshake, chiavi dei messaggi). Il registratore parla
  JSON (l'SDK usa msgpack; lo stream accetta entrambi secondo la documentazione nota, non riletta).
- **IEX come prezzo giusto**: IEX ha una piccola quota del volume USA; la sua quota migliore non è il NBBO e può essere
  più larga e più lenta. Il rumore e il ritardo sono misurati rispetto a IEX; il vantaggio degli arbitraggisti con
  feed SIP/diretti resta in $\Sigma_{\rm in}$ (§4.2), stimato solo a ordine di grandezza.
- Hayashi–Yoshida 2005 non letto in originale; teoria di Kalman–Bucy citata; indipendenza dei rumori fra sedi
  (Prop. 2.2) congetturata; stazionarietà della base a mercato chiuso congetturata; forma eteroschedastica del rumore
  IEX scelta, non stimata.
- Funding sui dati registrati: non contabilizzato nel P&L del replay (come C1 per la sorgente `rec`); l'effetto entra
  solo nella media della base tramite $\beta f_t$.
- Calendario NYSE: festività con le stesse regole di `agent/nyse.py` (test incrociato), chiusure anticipate secondo la
  regola pubblicata abitualmente, non riletta su nyse.com; chiusure straordinarie non modellate.
