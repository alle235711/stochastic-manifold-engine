# Il tetto della crescita in mercati non stazionari con costi di transazione — teoria

Stato: ricerca (teoria, formalizzazione, stimatori e mappa; validati su dati sintetici con verità nota). Nessun ordine
reale, nessuna chiave, nessuna API privata. Sui dati veri gli strumenti li esegue l'utente.
Codice: `backend/models/ceiling/` (matematica pura), `backend/research/ceiling/` (mappa, CLI), `research/lean/Ceiling/`
(Lean 4 + Mathlib). Test: `backend/tests/test_ceiling_*.py`. Notazione e risultati di C1/C2 richiamati come
"C1 Prop. x" (`docs/crypto/C1_THEORY.md`, `C2_THEORY.md`).

**Domanda.** Dato un processo osservato $X_t$ e rendimenti futuri $Y_{t+h}$, con legge congiunta che varia lentamente,
e un costo proporzionale $c$ al turnover, qual è il massimo tasso di crescita del log-capitale di una strategia causale,
e quanto turnover è *necessario* per estrarre una data quantità d'informazione?

**Risposta in una riga.** Per ogni strategia, crescita netta $=$ crescita di base $+\,J-c\,T$ con $J\le I$ (informazione
estratta) e $T\ge\mathcal T(J)$ (funzione informazione–turnover, convessa); quindi
$g^*(c)=g_0+\max_J[J-c\,\mathcal T(J)]$, con $I-cT_K\le g^*(c)-g_0\le I-cT_K+c^2/8$ nel caso discreto ($T_K$ = turnover
della strategia di Kelly) e $g^*(c)=g_0$ (non scambiare) se e solo se $c\ge\bar\rho$ (oscillazione del rapporto di
verosimiglianza). La forma "$g^*\le I-c\,\mathcal T(I)$" **senza** correzione è falsa (Oss. 2.6).

## 0. Legenda, notazione, mappa

**Etichette.**
- **DIMOSTRATO**: dimostrazione completa in questo documento, oppure rimando puntuale a un enunciato letto sulla fonte
  primaria con le ipotesi controllate.
- **DIMOSTRATO IN LEAN**: come sopra, e in più verificato dal kernel di Lean 4 (file e nome del teorema in §2.9).
- **DERIVATO FORMALMENTE**: calcolo corretto con un passaggio non rigoroso dichiarato (limite formale, approssimazione
  quadratica, teorema classico citato senza ricontrollarne la fonte).
- **VERIFICATO NUMERICAMENTE**: controllato dai test indicati (seed fissi); nessuna dimostrazione.
- **CONGETTURA**: plausibile, né dimostrato né verificato.

**Notazione.** Logaritmi naturali (nat). $D(p\Vert q)=\sum_y p(y)\log\frac{p(y)}{q(y)}$ (con $0\log0=0$),
$\mathrm{TV}(p,q)=\tfrac12\lVert p-q\rVert_1$, $I(X;Y)$ informazione mutua, $H$ entropia, $\Delta(\mathcal Y)$ simplesso,
$u^+=\max(u,0)$, $\phi,\Phi$ densità e ripartizione normali standard.

**Mappa.** §1 ricognizione (A1). §2 caso base discreto (A2; formalizzato in Lean, §2.9). §3 estensione non stazionaria
(A3). §4 mercato con un'attività, dualità e esecuzione passiva (A4). §5 corollario operativo (A5). §6 stimatori
(Parte C). §7 cosa non è verificato. §8 la mappa (Parte D).

## 1. Ricognizione: cosa esiste già

Dal sandbox è raggiungibile **solo arXiv** (Stanford, IEEE, JSTOR, Springer, Project Euclid, INFORMS, Wiley, NBER,
SSRN sono rifiutati dal proxy, anche per lo strumento di fetch). I PDF di arXiv sono stati scaricati e letti come testo
(`pdftotext`); "letto" qui sotto significa che i passaggi citati sono stati controllati di persona su quel testo.

| Fonte | Stato della verifica | Cosa uso |
|---|---|---|
| Permuter, Kim, Weissman, *Interpretations of directed information in portfolio theory, data compression, and hypothesis testing*, IEEE Trans. IT 57 (2011); arXiv:0912.4872 | **Letto**: introduzione, Teo. 1 (scommessa causale ottima $b=p(x_i\mid x^{i-1},y^i)$, $W^*=E\log o-H(X^n\Vert Y^n)$), Cor. 1 ($\frac1n\Delta W=\frac1nI(Y^n\to X^n)$, che nel caso i.i.d. "coincide con il risultato di Kelly"), Teo. 2 (= Barron–Cover, Teo. 1: $E\log b_f^tX-E\log b_g^tX\le D(f\Vert g)$), Teo. 3 (mercato azionario: aumento di crescita $\le I(Y^n\to X^n)$, stretto per le corse) | enunciati di Kelly e di Barron–Cover come riportati; caso causale/non i.i.d. |
| Kelly, *A new interpretation of information rate*, Bell Syst. Tech. J. 35 (1956) | **Non letto** (non raggiungibile). Il risultato $\Delta W=I(X;Y)$ è ri-dimostrato in §2.2 e riportato da Permuter et al. | — |
| Cover, Thomas, *Elements of Information Theory*, cap. 6 (Teo. 6.1.2, 6.2.1) | **Non letto** (libro). Ri-dimostrato in §2.2 (Cor. 2.2) | — |
| Barron, Cover, *A bound on the financial value of information*, IEEE Trans. IT 34 (1988) | **Non letto**; enunciato letto in Permuter et al. (Teo. 2); ri-dimostrato in §4.1 (Lemma 4.1 con $c=0$) | $\Delta W\le I$ per mercati generali |
| Blum, Kalai, *Universal portfolios with and without transaction costs*, Machine Learning 35 (1999) | **Non letto**. Li–Hoi (arXiv:1212.2129, letto nei passaggi) lo descrive come il modello a costi proporzionali "alla ricchezza trasferita nel ribilanciamento" e un algoritmo universale che li gestisce. La forma esatta del loro limite non è verificata e **non è usata** | contesto |
| Iyengar, Cover, *Growth optimal investment in horse race markets with costs*, IEEE Trans. IT 46 (2000); Iyengar, *Universal investment in markets with transaction costs*, Math. Finance 15 (2005) | **Non letti** (solo titolo/riassunto da motore di ricerca; citati da Bahsoun–Evstigneev–Taksar come "modelli specializzati" di crescita con frizioni). È il lavoro più vicino al §2: **non posso escludere** che contenga la regola a rapporto di verosimiglianza tagliato (Teo. 2.8) o parti del Teo. 2.5 | dichiarato in §1.1 |
| Bahsoun, Evstigneev, Taksar, *Growth-optimal investments and numeraire portfolios under transaction costs*; arXiv:0909.4730 | **Letto**: riassunto e introduzione (teoria della crescita di Kelly–Breiman–Cover estesa a mercati con costi nel modello di von Neumann–Gale; portafogli numerario generalizzati) | contesto: esistenza di una teoria generale |
| Tunc, Donmez, Kozat, *Optimal investment under transaction costs*; arXiv:1203.4153 | **Letto**: riassunto (crescita ottima in mercati i.i.d. discreti a due attività con costi proporzionali tramite portafogli a soglia; catena di Markov dei portafogli) | contesto: regola a soglia in tempo discreto |
| Magill, Constantinides, JET 13 (1976); Davis, Norman, Math. OR 15 (1990); Taksar, Klass, Assaf, Math. OR 13 (1988) | **Non letti**. Descritti in Guasoni–Muhle-Karbe §2 (letto): i lavori seminali mostrano che "optimal portfolios entail a no-trade region"; Taksar–Klass–Assaf riducono la massimizzazione dell'utilità logaritmica di lungo periodo a una ODE non lineare con frontiere libere; Davis–Norman trattano l'utilità potenza con consumo | regione di non-scambio; nessuna formula loro è usata |
| Guasoni, Muhle-Karbe, *Portfolio choice with transaction costs: a user's guide*; arXiv:1207.7330 | **Letto**: §2 (rassegna), §3 fino al Lemma 3.2 | rassegna; ordini $\varepsilon^{1/3}$ (larghezza) e $\varepsilon^{2/3}$ (perdita) |
| Gerhold, Muhle-Karbe, Schachermayer, *The dual optimizer for the growth-optimal portfolio under transaction costs*, Finance Stoch. 17 (2013); arXiv:1005.5105 | **Letto**: riassunto, §1, Cor. 6.2 (frontiere $\theta\mp(\tfrac34\theta^2(1-\theta)^2)^{1/3}\lambda^{1/3}+\dots$), Prop. 6.3 ($\delta=\frac{\mu^2}{2\sigma^2}-(\frac{3\sigma^3}{\sqrt{128}}\theta^2(1-\theta)^2)^{2/3}\lambda^{2/3}+O(\lambda^{4/3})$); prezzo ombra = ottimizzatore duale | dualità con costi in tempo continuo; confronto in Oss. 2.10 |
| Gerhold, Guasoni, Muhle-Karbe, Schachermayer, *Transaction costs, trading volume, and the liquidity premium*, Finance Stoch. 18 (2014); arXiv:1108.1167 | **Letto**: riassunto, eq. (2.6)–(2.11) (tasso sicuro equivalente, frontiere, turnover di quote e di ricchezza) | controllo incrociato dell'identità d'inviluppo (Oss. 2.10) |
| Kallsen, Muhle-Karbe, *On using shadow prices in portfolio optimization with transaction costs*, AAP 20 (2010); arXiv:1010.4989. Guasoni, Rásonyi, Schachermayer, *Consistent price systems and face-lifting pricing under transaction costs*, AAP 18 (2008); arXiv:0803.4416 | **Letti**: riassunti e introduzioni (prezzo ombra dentro il bid–ask; sistema di prezzi consistente = "shadow frictionless asset which admits a martingale measure" dentro lo spread) | Teo. 4.9 è la versione elementare di questo principio |
| de Lataillade, Deremble, Potters, Bouchaud, *Optimal trading with linear costs*; arXiv:1203.5957. Martin, Schöneborn, *Mean reversion pays, but costs*; arXiv:1103.4934 | **Letti**: riassunti e risultati principali (posizione limitata, costi lineari, neutralità al rischio ⇒ politica a soglia; soglia $\propto$ costo$^{1/3}$ per costi piccoli) | contesto di §4; nessuna formula loro è usata |
| Gârleanu, Pedersen, *Dynamic trading with predictable returns and transaction costs*, J. Finance 68 (2013) | **Non letto** (solo riassunto da motore di ricerca: costi **quadratici**; "aim in front of the target", "trade partially towards the aim"). Costi quadratici ⇒ nessuna regione di non-scambio: modello diverso dal nostro (costi proporzionali) | contesto |
| Shannon (1959), Berger (1971): rate–distortion; Erkip, Cover, *The efficiency of investment information*, IEEE Trans. IT 44 (1998) | **Non letti**. L'analogia con la rate–distortion (§2.3) è strutturale (un problema convesso con una curva di scambio e la sua trasformata di Legendre) e non usa alcun loro teorema. Erkip–Cover (da memoria, non verificato) studiano l'aumento di crescita in funzione dei *bit di descrizione* dell'informazione laterale, non del turnover | analogia |
| Dahlhaus, *Locally stationary processes*, Handbook of Statistics 30 (2012); arXiv:1109.4174 | **Letto**: §2 (schema triangolare $X_{t,T}$, tempo riscalato $u=t/T$, eq. (4): $\lvert X_{t,T}-\tilde X_t(u_0)\rvert=O_p(\lvert t/T-u_0\rvert+1/T)$; Teo. 2.1 e Oss. 2.2: distorsione $O(b^2)$, varianza $O(1/(bT))$, MSE $T^{-4/5}$ per nucleo simmetrico e curve due volte derivabili). Dahlhaus (1997, Ann. Statist. 25) non letto | definizione; ordini di §3 |
| Besbes, Gur, Zeevi, *Non-stationary stochastic optimization*, Oper. Res. 63 (2015); arXiv:1307.5449 | **Letto**: riassunto, Tab. 1, Teo. 2 (rimpianto minimax $\asymp V_T^{\alpha}T^{1-\alpha}$, $\alpha\in\{1/3,1/2\}$) | confronto con il Teo. 3.2 (misura di variazione diversa) |
| Kraskov, Stögbauer, Grassberger, *Estimating mutual information*, PRE 69 (2004); arXiv:cond-mat/0305641. Gao, Oh, Viswanath, *Demystifying fixed k-nearest neighbor information estimators*, IEEE Trans. IT 64 (2018); arXiv:1604.03006 | **Letti**: KSG eq. (8), (9), (20), convenzioni ($\epsilon(i)/2$ = distanza dal $k$-esimo vicino in norma del massimo, conteggi *strettamente* minori per l'eq. (8)); GOV Teo. 1–2 nell'enunciato dell'introduzione (distorsione $\tilde O(N^{-1/(d_x+d_y)})$, varianza $\tilde O(1/N)$, campioni i.i.d.) | stimatori di §6 e del codice |
| Sharma, *Objective and subjective entropy measures of portfolio suboptimality*; arXiv:2607.09505 (2026). Hirono, Hidaka, *Jarzynski-type equalities in gambling*; arXiv:1505.06216 | **Letti**: riassunti (lo scarto di crescita rispetto a Kelly è una divergenza KL, in tempo continuo e senza costi; uguaglianze di tipo Jarzynski per le scommesse) | l'identità "perdita = KL" (Lemma 2.1) è nota |

### 1.1 Cosa è noto e cosa (forse) è nuovo — dichiarazione

**Noto** (e qui solo ri-dimostrato per completezza): (a) scommessa proporzionale e $\Delta W=I(X;Y)$ (Kelly; Cover–Thomas);
(b) $\Delta W\le I$ per mercati generali (Barron–Cover) e la versione causale con l'informazione diretta (Permuter et al.);
(c) la perdita di crescita di una strategia subottima è una divergenza KL; (d) con costi proporzionali la strategia
ottima ha una regione di non-scambio (Magill–Constantinides, Davis–Norman, Taksar–Klass–Assaf in tempo continuo;
portafogli a soglia in tempo discreto, Tunc et al.; corse dei cavalli con costi, Iyengar–Cover — **non letto**);
(e) la dualità: il problema con costi equivale a un problema senza costi per un prezzo ombra dentro il bid–ask
(Cvitanić–Karatzas 1996 — non letto; Kallsen–Muhle-Karbe; Gerhold et al.); (f) le leggi $\varepsilon^{1/3}$ /
$\varepsilon^{2/3}$ in tempo continuo; (g) il prezzo della non stazionarietà nell'ottimizzazione sequenziale (Besbes et al.).

**Non trovato nella letteratura consultata** (ricerche: "growth rate / transaction costs / mutual information / turnover /
rate-distortion / horse race"; l'assenza di risultati non è una prova di novità, e Iyengar–Cover non è stato letto):
(i) la *funzione informazione–turnover* $\mathcal T(J)$ e la caratterizzazione $g^*(c)-g_0=\max_J[J-c\,\mathcal T(J)]$ (Teo. 2.5);
(ii) i limiti espliciti $I_\beta-cT_K\le\Gamma(c)\le I_\beta-cT_K+c^2/8$ e la versione dinamica di Pinsker–Huber, valida
per processi arbitrari (Teo. 2.9(d)); (iii) la condizione di non-scambio $c\ge\bar\rho$ in termini del rapporto di
verosimiglianza e la soglia d'informazione (Cor. 2.7); (iv) le condizioni necessarie di §5 in termini di $(I,c,\sigma_h)$.
Sono risultati **elementari** (convessità, Pinsker, Donsker–Varadhan): il contributo è la sintesi e la forma operativa,
non una tecnica nuova. Il Teo. 3.2 è l'argomento minimax standard (Assouad a due punti) applicato alla perdita
logaritmica; il Teo. 4.9 è la forma elementare del principio del prezzo ombra.

## 2. Caso base discreto: corsa dei cavalli con informazione laterale e costo di ribilanciamento

### 2.1 Modello

$\mathcal X,\mathcal Y$ finiti; $p(x,y)$ legge congiunta con $p_X(x)>0$ per ogni $x$; $p(y\mid x)$, $p_Y$. Quote
$o(y)>0$ ("$o$ per 1"). I giri $(X_t,Y_t)$, $t=1,2,\dots$, sono i.i.d. $\sim p$ (il caso generale è in §2.6(d) e §3).

*Portafoglio di riferimento.* $\beta\in\Delta(\mathcal Y)$ con $\beta(y)>0$: le puntate che lo scommettitore ha **senza
scambiare** (in finanza: la posizione che si detiene se non si fa nulla; il caso $\beta=p_Y$ è lo scommettitore di Kelly
non informato). Una *strategia* è $b=(b_x)_{x\in\mathcal X}$, $b_x\in\Delta(\mathcal Y)$: dopo aver visto $x$ si passa
da $\beta$ a $b_x$.

*Turnover e costo.* Passare da $\beta$ a $b_x$ sposta la frazione di ricchezza
$\mathrm{TV}(b_x,\beta)=\sum_y(b_x(y)-\beta(y))^+$ e moltiplica la ricchezza per $e^{-c\,\mathrm{TV}(b_x,\beta)}$,
$c\ge0$ (costo in nat per unità di turnover). Il Lemma 2.11 mostra che una commissione $\varphi$ su acquisti e vendite
rientra in questo modello come *limite superiore* con $c=2\varphi/(1+\varphi)$.

*Due varianti.* **(S) base statica**: a ogni giro si riparte da $\beta$ (la corsa liquida le puntate; o si deve tornare
a un portafoglio prescritto). **(D) puntate trascinate**: le frazioni $b_{t-1}$ restano in piedi e si paga
$c\,\mathrm{TV}(b_t,b_{t-1})$ (§2.6). Fino a §2.5 la variante è (S).

*Tasso di crescita netto* della strategia $b$ (per la legge dei grandi numeri $\frac1n\log S_n\to g_c(b)$ q.c.):
$$g_c(b):=\sum_{x,y}p(x,y)\log\big(b_x(y)\,o(y)\big)-c\sum_xp_X(x)\,\mathrm{TV}(b_x,\beta)\qquad(=-\infty\text{ se }b_x(y)=0<p(x,y)).$$

### 2.2 Decomposizione

Definiamo
$$g_0(\beta):=\sum_yp_Y(y)\log(\beta(y)o(y)),\quad J(b):=\sum_{x,y}p(x,y)\log\frac{b_x(y)}{\beta(y)},\quad T(b):=\sum_xp_X(x)\mathrm{TV}(b_x,\beta),$$
$$I_\beta:=\sum_xp_X(x)\,D\big(p(\cdot\mid x)\,\Vert\,\beta\big)=I(X;Y)+D(p_Y\Vert\beta).$$
$g_0$ è la crescita di chi non scambia, $J$ l'**informazione estratta** (crescita lorda in più), $T$ il **turnover**.

**Lemma 2.1 (DIMOSTRATO IN LEAN).** Per ogni strategia con $J(b)>-\infty$:
$$g_c(b)=g_0(\beta)+J(b)-c\,T(b),\qquad J(b)=I_\beta-\sum_xp_X(x)\,D\big(p(\cdot\mid x)\,\Vert\,b_x\big).$$
*Dimostrazione.* $\log(b_xo)=\log(\beta o)+\log(b_x/\beta)$ e $\sum_xp(x,y)=p_Y(y)$ danno la prima. Per la seconda,
$\log\frac{b_x(y)}{\beta(y)}=\log\frac{p(y\mid x)}{\beta(y)}-\log\frac{p(y\mid x)}{b_x(y)}$ sui termini con $p(x,y)>0$.
Infine $\sum_{x,y}p\log\frac{p(y\mid x)}{\beta(y)}=\sum_{x,y}p\log\frac{p(y\mid x)}{p_Y(y)}+\sum_yp_Y\log\frac{p_Y}{\beta}$. $\square$

**Corollario 2.2 (Kelly; Cover–Thomas Teo. 6.1.2 e 6.2.1; DIMOSTRATO IN LEAN).** $J(b)\le I_\beta$, con uguaglianza
se e solo se $b_x=p(\cdot\mid x)$ per ogni $x$. Quindi senza costi
$\max_bg_0(b)=g_0(\beta)+I_\beta=\sum p(x,y)\log(p(y\mid x)o(y))=:W^*(Y\mid X)$ e, con $\beta=p_Y$,
$W^*(Y\mid X)-W^*(Y)=I(X;Y)$.
*Dim.* Disuguaglianza di Gibbs $D\ge0$ (da $\log u\le u-1$), con uguaglianza solo per leggi uguali. $\square$

La seconda identità del Lemma 2.1 dice che **l'informazione lasciata sul tavolo è una divergenza KL**: ogni strategia
perde, rispetto all'ottimo senza attriti, esattamente
$$W^*(Y\mid X)-g_c(b)=\underbrace{\sum_xp_X(x)D(p(\cdot\mid x)\Vert b_x)}_{\text{informazione non estratta}}+\;c\underbrace{\sum_xp_X(x)\mathrm{TV}(b_x,\beta)}_{\text{turnover}}.\tag{2.1}$$

### 2.3 La funzione informazione–turnover

**Definizione 2.3.** Per $J\le I_\beta$ e $T\ge0$:
$$\mathcal T(J):=\min\{T(b):\ J(b)\ge J\},\qquad\mathcal J(T):=\max\{J(b):\ T(b)\le T\}.$$
$\mathcal T(J)$ è il **turnover minimo compatibile con l'estrazione di informazione $J$**. I minimi esistono
($T$ continua, $\{J(b)\ge J\}$ chiuso in un compatto, non vuoto per $J\le I_\beta$). È l'analogo della funzione
rate–distortion: un problema convesso a due criteri, con $\mathcal J$ e $\mathcal T$ inverse generalizzate l'una
dell'altra e il costo $c$ nel ruolo del moltiplicatore di Lagrange (pendenza della curva), si veda il Teo. 2.5(i).

Siano $r_x(y):=p(y\mid x)/\beta(y)$ il rapporto di verosimiglianza, $\rho_x:=\max_yr_x(y)-\min_yr_x(y)$ la sua
oscillazione, $\bar\rho:=\max_x\rho_x$, e $T_K:=\sum_xp_X(x)\mathrm{TV}(p(\cdot\mid x),\beta)$ il **turnover di Kelly**.

**Proposizione 2.4 (DIMOSTRATO IN LEAN: (a)–(d); (e) DIMOSTRATO, e in Lean nella forma duale del Teo. 2.5(ii)).**
(a) $\mathcal T(J)=0$ per $J\le0$; $\mathcal T$ è non decrescente e **convessa** su $(-\infty,I_\beta]$;
$\mathcal T(I_\beta)=T_K$. Simmetricamente $\mathcal J$ è non decrescente e concava, $\mathcal J(0)=0$,
$\mathcal J(T)=I_\beta$ per $T\ge T_K$.
(b) $\mathcal T(J)>0$ per $J>0$.
(c) *(limite lineare)* per ogni $b$ e ogni $x$: $\sum_yp(y\mid x)\log\frac{b_x(y)}{\beta(y)}\le\rho_x\,\mathrm{TV}(b_x,\beta)$;
quindi $J(b)\le\bar\rho\,T(b)$ e $\mathcal T(J)\ge J/\bar\rho$: **un'unità di turnover compra al più $\bar\rho$ nat**.
(d) *(limite di Pinsker)* $\mathcal T(J)\ge T_K-\sqrt{(I_\beta-J)/2}$.
(e) *(pendenza nell'origine)* $\lim_{J\downarrow0}\mathcal T(J)/J=1/\bar\rho$: il limite (c) è stretto nell'origine.

*Dimostrazione.* (a) $J(\cdot)$ è concava ($\log$ concavo) e $T(\cdot)$ convessa (norma). Se $b^i$ realizza
$\mathcal T(J^i)$, $i=1,2$, e $b^\vartheta=\vartheta b^1+(1-\vartheta)b^2$, allora
$J(b^\vartheta)\ge\vartheta J^1+(1-\vartheta)J^2$ e $T(b^\vartheta)\le\vartheta\mathcal T(J^1)+(1-\vartheta)\mathcal T(J^2)$:
convessità. Monotonia: l'insieme ammissibile si restringe. $b\equiv\beta$ dà $J=T=0$. $\mathcal T(I_\beta)=T_K$
per l'unicità nel Cor. 2.2. (b) $J(b)>0$ richiede $b_x\ne\beta$ per qualche $x$.
(c) Da $\log u\le u-1$ e $\sum_yr_x(y)\beta(y)=1$:
$\sum_yp(y\mid x)\log\frac{b_x}{\beta}\le\sum_yr_x(y)(b_x(y)-\beta(y))=\sum_y(r_x(y)-m)(b_x(y)-\beta(y))$ per ogni
costante $m$ (le differenze sommano a zero); con $m=\frac12(\max r_x+\min r_x)$ si ha $\lvert r_x-m\rvert\le\rho_x/2$ e il
termine è $\le\frac{\rho_x}2\lVert b_x-\beta\rVert_1=\rho_x\mathrm{TV}(b_x,\beta)$.
(d) Se $J(b)\ge J$, per il Lemma 2.1 $\sum_xp_XD(p_x\Vert b_x)\le I_\beta-J$. Disuguaglianza triangolare e Pinsker
($\mathrm{TV}\le\sqrt{D/2}$): $\mathrm{TV}(b_x,\beta)\ge\mathrm{TV}(p_x,\beta)-\sqrt{D(p_x\Vert b_x)/2}$; si media su $x$ con Jensen
($\sqrt\cdot$ concava). (e) "$\ge$" è (c). Per "$\le$": siano $x^*$ con $\rho_{x^*}=\bar\rho$, $y^\pm$ dove $r_{x^*}$ è
massimo/minimo, e $b_{x^*}=\beta+t(e_{y^+}-e_{y^-})$, $b_x=\beta$ altrove. Allora $T=p_X(x^*)t$ e
$J=p_X(x^*)[t\bar\rho+O(t^2)]$. $\square$

### 2.4 Il tetto

**Teorema 2.5 (tetto; DIMOSTRATO IN LEAN: (i)–(iv), con il non-scambio di (ii) in entrambe le direzioni; (v)
DIMOSTRATO).** Sia
$\Gamma(c):=\max_b[J(b)-c\,T(b)]$, cosicché $g_c^*:=\max_bg_c(b)=g_0(\beta)+\Gamma(c)$. Per ogni $c\ge0$:

(i) *(dualità informazione–turnover)* per ogni strategia
$g_c(b)-g_0(\beta)=J(b)-cT(b)\le J(b)-c\,\mathcal T(J(b))$, e
$$\Gamma(c)=\max_{0\le J\le I_\beta}\big[J-c\,\mathcal T(J)\big]=\max_{T\ge0}\big[\mathcal J(T)-cT\big].$$
(ii) $\Gamma$ è convessa, non crescente, $\Gamma(0)=I_\beta$, $0\le\Gamma\le I_\beta$, e
$$\Gamma(c)=0\iff c\ge\bar\rho\qquad\text{(non scambiare è ottimale se e solo se il costo supera }\bar\rho).$$
(iii) *(stima bilaterale al primo ordine)*
$$I_\beta-c\,T_K\ \le\ \Gamma(c)\ \le\ I_\beta-\sum_xp_X(x)\,h_c\big(\mathrm{TV}(p(\cdot\mid x),\beta)\big)\ \le\ I_\beta-c\,T_K+\frac{c^2}8,$$
con la funzione di Huber $h_c(t):=\min_{e\ge0}[2e^2+c(t-e)^+]=2t^2$ se $t\le c/4$, $ct-c^2/8$ se $t\ge c/4$.
(iv) $\Gamma(c)\le I_\beta\,(1-c/\bar\rho)^+$.
(v) *(inviluppo)* dove la strategia ottima $b^*_c$ è unica, $\Gamma'(c)=-T(b^*_c)$; in particolare
$\Gamma'(0^+)=-T_K$ e $\Gamma(c)=I_\beta-\int_0^cT(b^*_s)\,ds$.

*Dimostrazione.* (i) Per definizione $T(b)\ge\mathcal T(J(b))$; il massimo su $b$ si spezza nel massimo su $J$ del
massimo a $J$ fissato. (ii) $\Gamma$ è un massimo di funzioni affini non crescenti di $c$. $\Gamma(0)=\max J=I_\beta$;
$\Gamma\ge0$ con $b\equiv\beta$. Se $c\ge\bar\rho$, Prop. 2.4(c) dà $J-cT\le(\bar\rho-c)T\le0$. Se $c<\bar\rho$, per
Prop. 2.4(e) esiste $b$ con $J(b)>cT(b)$. (iii) A sinistra: $b_x=p(\cdot\mid x)$. A destra: per (2.1)
$J-cT=I_\beta-\sum_xp_X[D(p_x\Vert b_x)+c\mathrm{TV}(b_x,\beta)]$; con $e_x:=\mathrm{TV}(p_x,b_x)$ e $t_x:=\mathrm{TV}(p_x,\beta)$,
Pinsker dà $D(p_x\Vert b_x)\ge2e_x^2$ e la disuguaglianza triangolare $\mathrm{TV}(b_x,\beta)\ge(t_x-e_x)^+$, quindi il
termine in $x$ è $\ge h_c(t_x)$. Infine $2e^2+c(t-e)^+\ge2e^2-ce+ct\ge ct-c^2/8$. (iv) Se $c\ge\bar\rho$ è (ii).
Altrimenti, con $J=J(b)$, $T=T(b)$: se $J\le0$ allora $J-cT\le0$; se $J>0$, $T\ge J/\bar\rho$ dà
$J-cT\le J(1-c/\bar\rho)\le I_\beta(1-c/\bar\rho)$. (v) Teorema dell'inviluppo (Danskin) per il massimo di funzioni affini in $c$:
il sottodifferenziale di $\Gamma$ in $c$ è l'involucro convesso di $\{-T(b):b\text{ ottima}\}$. $\square$

**Osservazione 2.6 (la forma ingenua è falsa).** "$g^*\le g_0+I-c\,\mathcal T(I)$" con $\mathcal T(I)=T_K$ non è un limite
superiore: $I_\beta-cT_K$ è la crescita netta di Kelly, e con costi conviene estrarre *meno* informazione. Esempio:
$\mathcal Y=\{1,2\}$, $\beta=(\frac12,\frac12)$, $p(\cdot\mid x)=(\frac12\pm\epsilon,\frac12\mp\epsilon)$ con probabilità
$\frac12$: $I\approx2\epsilon^2$, $T_K=\epsilon$, e per $\epsilon<c/2$ Kelly netto è negativo mentre non scambiare dà
$0$. La forma corretta è il Teo. 2.5: esatta in (i), con errore $\le c^2/8$ in (iii).

**Casi limite.** $c\to0$: $\Gamma(c)\to I_\beta$, cioè Cover–Thomas. $I\to0$: non scambiare, in forma quantitativa:

**Corollario 2.7 (soglia d'informazione; DIMOSTRATO).** Sia $\beta=p_Y$, $\pi_{\min}=\min_xp_X(x)$,
$p_{\min}=\min_yp_Y(y)>0$. Allora $\bar\rho\le\sqrt{2I(X;Y)/\pi_{\min}}\,/\,p_{\min}$; quindi
$$I(X;Y)<\tfrac12\,c^2\,\pi_{\min}\,p_{\min}^2\ \Longrightarrow\ \Gamma(c)=0\quad\text{(nessuna strategia batte il non scambiare).}$$
*Dim.* $\max_yr_x-1\le\max_y(p(y\mid x)-p_Y(y))^+/p_{\min}\le\mathrm{TV}(p_x,p_Y)/p_{\min}$ e lo stesso per $1-\min_yr_x$;
Pinsker: $\mathrm{TV}(p_x,p_Y)\le\sqrt{D(p_x\Vert p_Y)/2}$, e $p_X(x)D(p_x\Vert p_Y)\le I$. Poi il Teo. 2.5(ii). $\square$

### 2.5 La strategia ottima: rapporto di verosimiglianza tagliato

**Teorema 2.8 (DIMOSTRATO).** Per ogni $x$ il massimo di $F_x(b)=\sum_yp(y\mid x)\log b(y)-c\,\mathrm{TV}(b,\beta)$ su
$\Delta(\mathcal Y)$ è raggiunto da
$$b^*_x(y)=\operatorname{mediana}\Big\{\frac{p(y\mid x)}{\lambda_x+c/2},\ \beta(y),\ \frac{p(y\mid x)}{(\lambda_x-c/2)^+}\Big\}\qquad(\text{ultimo termine}=+\infty\text{ se }\lambda_x\le c/2),$$
con $\lambda_x$ soluzione di $\sum_yb^*_x(y)=1$. Equivalentemente
$p(y\mid x)/b^*_x(y)=\operatorname{clip}\big(r_x(y);\lambda_x-\tfrac c2,\lambda_x+\tfrac c2\big)$: i cavalli con rapporto
di verosimiglianza sopra la banda si **comprano** finché il rapporto scende a $\lambda_x+c/2$, quelli sotto si
**vendono** finché sale a $\lambda_x-c/2$, gli altri si **tengono**. Dopo lo scambio $\operatorname{osc}(p_x/b^*_x)\le c$:
la legge a posteriori sta nella regione di non-scambio del *nuovo* portafoglio.

*Dimostrazione.* (Esistenza di $\lambda_x$.) $S(\lambda)=\sum_yb_\lambda(y)$ è continua e non crescente su
$(-c/2,\infty)$, $S\to\infty$ per $\lambda\downarrow-c/2$ e $S(\lambda)=1/(\lambda-c/2)<1$ per $\lambda$ grande: teorema
degli zeri. (Ottimalità.) Sia $s(y)=\operatorname{sgn}(b^*(y)-\beta(y))$ dove $b^*\ne\beta$ e
$s(y)=\frac2c(\frac{p}{\beta}-\lambda)\in[-1,1]$ dove $b^*=\beta$: allora $p/b^*=\lambda+\frac c2s$ dove $b^*>0$, mentre
$b^*(y)=0$ accade solo se $p(y\mid x)=0$ e $\lambda>c/2$ (con $s=-1$). Per ogni $b\in\Delta$, concavità di $\log$ e
sottogradiente di $\lvert\cdot\rvert$:
$$F_x(b)-F_x(b^*)\le\sum_{y:b^*>0}\Big(\frac p{b^*}-\frac c2s\Big)(b-b^*)+\frac c2\sum_{y:b^*=0}b=\lambda\!\!\sum_{y:b^*>0}\!\!(b-b^*)+\frac c2\!\!\sum_{y:b^*=0}\!\!b=-\Big(\lambda-\frac c2\Big)\!\!\sum_{y:b^*=0}\!\!b\le0.\ \square$$

**Regione di non-scambio.** $N_c(\beta):=\{q\in\Delta:\ \max_yq(y)/\beta(y)-\min_yq(y)/\beta(y)\le c\}$ è un politopo
convesso attorno a $\beta$, che si riduce a $\{\beta\}$ per $c\to0$: è l'analogo, nello spazio delle *credenze*, del
cuneo di Davis–Norman. Caso binario: $N_c(\beta)=\{q:\lvert q_1-\beta_1\rvert\le c\,\beta_1(1-\beta_1)\}$, e fuori da esso
$b_1^*$ risolve $q_1-b_1=\pm c\,b_1(1-b_1)$: ci si ferma prima di Kelly di $\approx c\,b(1-b)$.

*Verifica numerica (VERIFICATO NUMERICAMENTE, `test_ceiling_discrete.py`).* 300 istanze casuali ($2\le\lvert\mathcal X\rvert,\lvert\mathcal Y\rvert\le4$,
$c\in[0,3]$): un ottimizzatore generico non supera mai la regola tagliata (scarto massimo $1{,}5\cdot10^{-13}$);
$\Gamma\le$ limite di Pinsker–Huber e $\le$ limite lineare, $\Gamma\ge$ Kelly netto, $\Gamma=0$ esattamente quando
$c\ge\bar\rho$ (violazioni: nessuna, a precisione di macchina). Esempio
$p=\begin{pmatrix}.30&.10&.05\\.05&.25&.25\end{pmatrix}$, $\beta=p_Y$ ($I=0{,}2000$, $T_K=0{,}2850$, $\bar\rho=1{,}534$):

| $c$ | $I-cT_K$ | $\Gamma(c)$ | Pinsker–Huber | $I(1-c/\bar\rho)^+$ | $J^*$ | $T^*$ |
|---|---|---|---|---|---|---|
| 0,01 | 0,197185 | 0,197193 | 0,197198 | 0,198732 | 0,20003 | 0,28354 |
| 0,10 | 0,171535 | 0,172287 | 0,172785 | 0,186999 | 0,19926 | 0,26973 |
| 0,30 | 0,114535 | 0,121746 | 0,125785 | 0,160925 | 0,19213 | 0,23461 |
| 1,00 | −0,084965 | 0,013657 | 0,040035 | 0,069667 | 0,08010 | 0,06644 |

### 2.6 Puntate trascinate (variante D) e processi arbitrari

Ora la base del giro $t$ è la puntata del giro precedente: $S_n=\prod_{t\le n}b_t(Y_t)o(Y_t)e^{-c\mathrm{TV}(b_t,b_{t-1})}$,
$b_0$ dato, $b_t$ funzione di $(X^t,Y^{t-1})$ ("causale"). Siano $L_\beta(c):=I_\beta-\Gamma(c;\beta)=\min_b\sum_xp_X[D(p_x\Vert b_x)+c\mathrm{TV}(b_x,\beta)]$
e
$$\Lambda(c):=\min_{\beta\in\Delta(\mathcal Y)}L_\beta(c),\qquad T_2:=\sum_{x,x'}p_X(x)p_X(x')\mathrm{TV}\big(p(\cdot\mid x),p(\cdot\mid x')\big),$$
$$H_c(T):=\max_{0\le\ell\le c}\big[\ell T-\ell^2/2\big]=\tfrac12T^2\ (T\le c),\quad cT-\tfrac12c^2\ (T\ge c).$$

**Teorema 2.9 (DIMOSTRATO; (d) IN LEAN nella forma deterministica lungo la traiettoria).**
(a) *(tetto, giri i.i.d.)* per ogni strategia causale $\frac1nE\log S_n\le W^*(Y\mid X)-\Lambda(c)$.
(b) *(raggiungibilità a meno di un fattore 2 nel costo)* esiste una strategia senza memoria $b_t=b(\cdot\mid X_t)$ con
$\frac1nE\log S_n\ge W^*(Y\mid X)-\Lambda(2c)-c/n$. Quindi $\Lambda(c)\le\text{perdita ottima}\le\Lambda(2c)$.
(c) $\Lambda$ è concava, non decrescente, $\Lambda(0)=0$, e
$H_c(T_2)\le\text{perdita ottima}\le c\,T_2$ (a meno di $O(c/n)$): **al primo ordine il costo è $c$ per il turnover di Kelly**.
(d) *(Pinsker–Huber universale)* per **qualunque** processo $(X_t,Y_t)_{t\ge1}$ su alfabeti finiti (nessuna
ipotesi d'indipendenza o stazionarietà) e qualunque strategia causale, con
$\pi_t:=P(Y_t=\cdot\mid X^t,Y^{t-1})$ (puntate di Kelly), $\pi_0:=b_0$, $S^*_n:=\prod_t\pi_t(Y_t)o(Y_t)$ e
$\bar T_n:=\frac1n\sum_{t=1}^n\mathrm{TV}(\pi_t,\pi_{t-1})$:
$$E\log S_n\ \le\ E\log S^*_n-n\,E\big[H_c(\bar T_n)\big]\ \le\ E\log S^*_n-n\,H_c\big(E\bar T_n\big),$$
mentre Kelly con costi realizza $E\log S^*_n-c\,n\,E\bar T_n$.

*Dimostrazione.* (a) Condizionatamente alla storia $\mathcal F_{t-1}$, $(X_t,Y_t)\sim p$ è indipendente dal passato e
$b_{t-1}$ è fissato: la mappa $x\mapsto b_t(\cdot\mid x,\text{storia})$ è una strategia del problema statico con base
$b_{t-1}$, quindi per (2.1) la crescita attesa del giro è $\le W^*(Y\mid X)-L_{b_{t-1}}(c)\le W^*(Y\mid X)-\Lambda(c)$.
(b) Siano $\beta^*,b$ i minimizzanti di $\Lambda(2c)$. Con $b_t=b_{X_t}$ il turnover del giro $t\ge2$ è
$\mathrm{TV}(b_{X_t},b_{X_{t-1}})\le\mathrm{TV}(b_{X_t},\beta^*)+\mathrm{TV}(\beta^*,b_{X_{t-1}})$, di media $\le2T_{\beta^*}(b)$: la perdita
per giro è $\le\sum_xp_X[D(p_x\Vert b_x)+2c\mathrm{TV}(b_x,\beta^*)]=\Lambda(2c)$; il primo giro costa al più $c$.
(c) Minimo di funzioni affini in $c$. Kelly senza memoria ha turnover medio $T_2$ (per $t\ge2$); il limite inferiore
segue da (d) con $E\bar T_n\to T_2$.
(d) Per la proprietà della torre $E\log(S_n/S_n^*)=-E\sum_t[D(\pi_t\Vert b_t)+c\mathrm{TV}(b_t,b_{t-1})]$. Su ogni
traiettoria, con $e_t:=\mathrm{TV}(\pi_t,b_t)$ ($e_0=0$), $\tau_t:=\mathrm{TV}(\pi_t,\pi_{t-1})$ e $\ell\in[0,c]$: Pinsker e la
disuguaglianza triangolare danno
$D(\pi_t\Vert b_t)+c\mathrm{TV}(b_t,b_{t-1})\ge2e_t^2+\ell(\tau_t-e_t-e_{t-1})$. Sommando,
$$\sum_{t=1}^n\big[2e_t^2-\ell e_t-\ell e_{t-1}\big]=\sum_{t=1}^{n-1}(2e_t^2-2\ell e_t)+(2e_n^2-\ell e_n)\ \ge\ -\tfrac{n-1}2\ell^2-\tfrac18\ell^2\ \ge\ -\tfrac n2\ell^2,$$
quindi $\sum_t[\dots]\ge n(\ell\bar T_n-\ell^2/2)$ per ogni $\ell\in[0,c]$ (anche dipendente dalla traiettoria), cioè
$\ge nH_c(\bar T_n)$. $H_c$ è convessa (massimo di affini): Jensen. $\square$

*Quando il tetto (a) è raggiunto.* Se la mappa $x\mapsto b_x$ ottima per $\Lambda(c)$ soddisfa
$E\,\mathrm{TV}(b_X,b_{X'})=E\,\mathrm{TV}(b_X,\beta^*)$ ($X'$ copia indipendente), la strategia senza memoria realizza (a): accade
per segnali binari simmetrici. Per segnali rari ("entra ed esci") la perdita ottima è vicina a $\Lambda(2c)$: nella
variante (D) con segnali i.i.d. un'unità di turnover statico costa quasi il doppio (andata **e** ritorno).

*Verifica numerica (VERIFICATO NUMERICAMENTE, `test_ceiling_discrete.py`).* Iterazione dei valori relativi sul problema
di controllo a media di lungo periodo (esito binario, griglia di 300 puntate; il valore calcolato è un limite
superiore della perdita ottima, per via della griglia):

| caso | $c$ | $\Lambda(c)$ | perdita ottima (D) | $\Lambda(2c)$ | $H_c(T_2)$ | $cT_2$ |
|---|---|---|---|---|---|---|
| binario simmetrico | 0,10 | 0,018922 | 0,018923 | 0,035583 | 0,015000 | 0,020000 |
| segnale raro ($p_X=0{,}1$) | 0,10 | 0,003939 | 0,006999 | 0,007743 | 0,002592 | 0,007200 |
| tre segnali | 0,10 | 0,016373 | 0,021456 | 0,031407 | 0,017780 | 0,022780 |
| tre segnali, asimmetrico | 0,30 | 0,039987 | 0,058488 | 0,072515 | 0,023762 | 0,065400 |

### 2.7 Quando il limite è raggiungibile — riepilogo

| Enunciato | Stretto? |
|---|---|
| $g_c(b)-g_0\le J-c\,\mathcal T(J)$, $\Gamma(c)=\max_J[J-c\mathcal T(J)]$ | **sì, sempre** (variante S): la regola tagliata del Teo. 2.8 lo realizza |
| $\Gamma(c)\ge I_\beta-cT_K$ | uguaglianza solo per $c=0$ (Kelly non è ottimo con costi) |
| $\Gamma(c)\le I_\beta-cT_K+c^2/8$ | stretto al primo ordine in $c$; lo scarto $c^2/8$ richiede l'uguaglianza in Pinsker e nella disuguaglianza triangolare (non simultanee in generale) |
| $\Gamma(c)\le I_\beta(1-c/\bar\rho)^+$ | stretto per $c\to\bar\rho$ e per $c\ge\bar\rho$ (entrambi $0$); lasco per $c$ piccolo |
| variante D: perdita $\ge\Lambda(c)$ | raggiunto per segnali binari simmetrici; in generale tra $\Lambda(c)$ e $\Lambda(2c)$ |
| processi arbitrari: perdita media $\ge H_c(\bar T)$ | stretto al primo ordine in $c$ (Kelly perde $c\bar T$) |

### 2.8 Costi reali e confronto con il tempo continuo

**Lemma 2.11 (commissioni su entrambe le gambe; DIMOSTRATO).** Se passare da $\beta$ a $b$ costa la frazione $\varphi\in[0,1)$
del nozionale comprato e di quello venduto, pagata dalla ricchezza, il fattore di ricchezza $\kappa\in(0,1]$
(soluzione di $\kappa=1-\varphi\sum_y\lvert\kappa b(y)-\beta(y)\rvert$) soddisfa
$$1-\frac{2\varphi}{1-\varphi}\mathrm{TV}(b,\beta)\ \le\ \kappa\ \le\ 1-\frac{2\varphi}{1+\varphi}\mathrm{TV}(b,\beta)\ \le\ \exp\Big(-\frac{2\varphi}{1+\varphi}\mathrm{TV}(b,\beta)\Big).$$
Quindi tutti i limiti superiori di §2 valgono per il modello a commissioni con $c=2\varphi/(1+\varphi)$.
*Dim.* Acquisti $U=\sum(\kappa b-\beta)^+$, vendite $V=\sum(\beta-\kappa b)^+$: $U-V=\kappa-1=-\varphi(U+V)$, da cui
$U=V\frac{1-\varphi}{1+\varphi}$ e $\kappa=1-\frac{2\varphi}{1+\varphi}V$. Poiché $\kappa\le1$,
$V\ge\sum(\beta-b)^+=\mathrm{TV}$; e $V\le\mathrm{TV}+(1-\kappa)$, che dà il limite inferiore. $\square$

**Osservazione 2.10 (tempo continuo: perché lì la perdita è $c^{2/3}$ e non $c$).** Nel modello di Black–Scholes la
strategia a proporzione costante ha variazione infinita: il "turnover di Kelly" per unità di tempo è infinito e lo
sviluppo $I-cT_K$ non ha senso; la strategia ottima ha una banda di larghezza $\propto c^{1/3}$ e perde
$\propto c^{2/3}$ (Gerhold et al., Cor. 6.2 e Prop. 6.3, letti). Non c'è contraddizione con il Teo. 2.5/2.9: per
passo $h\to0$ il turnover di Kelly per passo è $\sim\sqrt h$, più piccolo di $c$, e $H_c$ lavora nel regime quadratico.
L'**identità d'inviluppo** del Teo. 2.5(v), "derivata del tetto rispetto al costo $=-$turnover", vale invece anche lì:
da Gerhold–Guasoni–Muhle-Karbe–Schachermayer eq. (2.7) e (2.11), con spread $\varepsilon$ (costo per unità di turnover
$=\varepsilon/2$), $\frac{d\,\mathrm{ESR}}{d(\varepsilon/2)}=-\frac{2\gamma\sigma^2}3K^{2/3}\varepsilon^{-1/3}=-\mathrm{WeTu}$
con $K=\frac3{4\gamma}\pi_*^2(1-\pi_*)^2$ (controllo: aritmetica mia sulle due formule lette). Ne segue che la perdita di
tasso sicuro è una frazione **fissa** del costo pagato: $\frac{\gamma\sigma^2}2K^{2/3}\varepsilon^{2/3}=\frac32\cdot\frac\varepsilon2\cdot
\mathrm{WeTu}=\frac34\,\varepsilon\,\mathrm{WeTu}$ (la loro "costante universale" dell'abstract va letta in questo senso: non l'ho
verificata sul loro enunciato).

### 2.9 Formalizzazione in Lean 4

`research/lean/Ceiling/` (Lean 4.35.0, Mathlib v4.35.0, 8 file, ≈ 1700 righe; istruzioni e tabella completa
enunciato ↔ nome del teorema in `research/lean/Ceiling/README.md`). **Compila senza errori e senza alcun `sorry`**;
`Ceiling/Audit.lean` stampa per ogni teorema principale gli assiomi da cui dipende: solo `propext`,
`Classical.choice`, `Quot.sound`.

| Enunciato | In Lean | Teorema |
|---|---|---|
| Lemma 2.1 (decomposizione; $I_\beta=I(X;Y)+D(p_Y\Vert\beta)$) | sì | `Market.growth_eq`, `Market.info_eq`, `Market.infoMax_eq` |
| Cor. 2.2 (Kelly, con il caso di uguaglianza) | sì | `Market.info_le_infoMax`, `Market.info_eq_infoMax_iff`, `Market.growth_kelly` |
| Prop. 2.4 (a)–(d) ($\mathcal T$ monotona, convessa, $\mathcal T(I_\beta)=T_K$, positività, limite lineare, limite di Pinsker) | sì | `Market.minTurnover_mono`, `_convex`, `_infoMax`, `_pos`, `_ge_linear`, `_ge_pinsker_sq` |
| Teo. 2.5 (i) (tetto e dualità $\Gamma(c)=\sup_J[J-c\,\mathcal T(J)]$) | sì | `ceiling_theorem`, `Market.gamma_eq_sSup_dual` |
| Teo. 2.5 (ii) ($\Gamma$ convessa, non crescente; **non-scambio $\iff c\ge\bar\rho$**) | sì | `Market.gamma_convex`, `Market.gamma_antitone`, `Market.gamma_eq_zero_iff`, `no_trade_iff` |
| Teo. 2.5 (iii) ($I_\beta-cT_K\le\Gamma\le I_\beta-\sum p_Xh_c\le I_\beta-cT_K+c^2/8$), (iv) | sì | `ceiling_sharp`, `Market.gamma_le_huber`, `Market.gamma_le_pinsker`, `Market.gamma_le_linear` |
| Teo. 2.9 (d) (Pinsker–Huber lungo una traiettoria arbitraria) | sì | `path_pinsker_huber`, `path_pinsker_huber_avg` |
| Disuguaglianza di Pinsker (non presente in Mathlib v4.35.0) | sì | `pinsker`, `binary_pinsker` |
| Teo. 2.5 (v), Cor. 2.7, Teo. 2.8, Teo. 2.9 (a)–(c), Lemma 2.11, §3–§5 | no | solo sulla carta (e verifiche numeriche) |

*Differenze di modellazione.* (1) Strategie **strettamente positive**: una puntata nulla dove $p(x,y)>0$ dà crescita
$-\infty$, che in Lean diventerebbe $0$ per la convenzione $\log0=0$; quindi $\mathcal T$ e $\Gamma$ sono definiti
come estremo inferiore/superiore e gli enunciati che usano le puntate di Kelly assumono $p(y\mid x)>0$.
(2) $\bar\rho$ entra come ipotesi (un qualunque $\rho$ che maggiora l'oscillazione di ogni rapporto di
verosimiglianza). (3) Nel Teo. 2.9(d) è formalizzata la disuguaglianza deterministica (per ogni traiettoria di leggi
$\pi_t$ e puntate $b_t$); il passaggio al valore atteso con la proprietà della torre resta sulla carta.

## 3. Estensione non stazionaria

### 3.1 Modello e tetto oracolo

I giri sono indipendenti ma **non** identicamente distribuiti: $(X_t,Y_t)\sim p_t$ su $\mathcal X\times\mathcal Y$, con
$$\lVert p_{t+1}-p_t\rVert_1\le\varepsilon\qquad\text{per ogni }t\quad(\text{legge lentamente variabile, scala }\varepsilon).$$
In tempo riscalato (Dahlhaus): $p_t=p(t/n)$ con $u\mapsto p(u)$ lipschitziana di costante $L$, cioè $\varepsilon=L/n$;
è il caso più semplice (osservazioni indipendenti) dello schema triangolare localmente stazionario, la cui definizione
generale per processi dipendenti è l'eq. (4) di Dahlhaus (2012). Lo scommettitore **non conosce** il cammino
$(p_t)$: $b_t$ dipende solo da $X_t$ e dai dati passati. *Quantità locali:* $I_t:=I_{p_t}(X;Y)$ (informazione locale),
$W^*_t$, $\Gamma_t(c)$, $T_{K,t}$: le quantità di §2 calcolate con la legge $p_t$.

**Teorema 3.1 (tetto oracolo; DIMOSTRATO).** Per ogni strategia causale, nella variante (S) con base $\beta$:
$$\frac1nE\log S_n\ \le\ \frac1n\sum_{t=1}^n\big[g_{0,t}(\beta)+\Gamma_t(c)\big]\ \le\ \frac1n\sum_{t=1}^n\Big[g_{0,t}(\beta)+I_{\beta,t}-cT_{K,t}+\frac{c^2}8\Big],$$
e valgono giro per giro tutti i limiti del Teo. 2.5 con l'**informazione locale**. Nella variante (D):
$\frac1nE\log S_n\le\frac1n\sum_t[W_t^*-\Lambda_t(c)]$ e il limite di Pinsker–Huber del Teo. 2.9(d).
*Dim.* Data la storia, $(X_t,Y_t)\sim p_t$ è indipendente dal passato: il giro $t$ è il problema statico con legge
$p_t$ (Teo. 2.5; Teo. 2.9(a),(d), che non richiede stazionarietà). $\square$

Il tetto oracolo è quello di chi conosce $p_t$. Il costo dell'ignoranza ("inseguimento") ha due parti: **stima**
(non si conosce $p_t$) e **adattamento** (le puntate devono seguire la legge, e pagano turnover).

### 3.2 Il costo d'inseguimento è $\Theta(\varepsilon^{2/3})$

Classe di prova $\mathcal C(\varepsilon)$: esito binario, nessuna informazione laterale, $\theta_t:=P(Y_t=1)\in[\frac14,\frac34]$,
$\lvert\theta_{t+1}-\theta_t\rvert\le\varepsilon/2$. Rimpianto rispetto all'oracolo, senza costi:
$R_n(b,\theta):=\frac1n\sum_tE_\theta D(\theta_t\Vert b_t)$ (per (2.1) è la perdita di crescita). Ogni modello più ricco
contiene $\mathcal C(\varepsilon)$, quindi il limite inferiore vale in generale.

**Teorema 3.2 (limite inferiore minimax; DIMOSTRATO).** Per $\varepsilon\le1/8$ e $n\ge2\varepsilon^{-2/3}$,
$$\inf_{b\text{ causale}}\ \sup_{\theta\in\mathcal C(\varepsilon)}R_n(b,\theta)\ \ge\ \frac{\varepsilon^{2/3}}{384}.$$
*Dimostrazione.* Sia $m$ il più grande intero pari con $m^3\le\varepsilon^{-2}$ ($m\ge\frac12\varepsilon^{-2/3}\ge2$),
$B=\lfloor n/m\rfloor$, $a=\varepsilon m/4\le\frac14$, e $\varphi(u)=\frac2m\min(u,m-u)$ la "tenda" su $\{0,\dots,m\}$. Per
$s\in\{\pm1\}^B$ poniamo $\theta^s_t=\frac12+a\,s_j\varphi(u)$ per $t=(j-1)m+u$ nel blocco $j$, e $\frac12$ dopo l'ultimo
blocco: gli incrementi sono $\le2a/m=\varepsilon/2$, quindi $\theta^s\in\mathcal C(\varepsilon)$. Fissati $t$ nel blocco $j$ e
gli altri segni, siano $P^\pm$ le leggi di $Y^{t-1}$ con $s_j=\pm1$. Differiscono solo nei tempi del blocco $j$:
$D(P^+\Vert P^-)\le\sum_{u=1}^m16a^2\varphi(u)^2$ (per $x\le\frac14$:
$D(\frac12+x\Vert\frac12-x)=2x\log\frac{1+2x}{1-2x}\le\frac{8x^2}{1-2x}\le16x^2$) e $\sum_{u=1}^m\varphi(u)^2=\frac m3+\frac2{3m}$,
quindi $D(P^+\Vert P^-)\le\frac{16}3a^2(m+1)\le\frac{\varepsilon^2m^3}2\le\frac12$ e, per Pinsker, $\mathrm{TV}(P^+,P^-)\le\frac12$.
Per qualunque $b_t=b_t(Y^{t-1})$, da $(x-b)^2+(y-b)^2\ge\frac12(x-y)^2$:
$$\tfrac12E^+(\theta^+_t-b_t)^2+\tfrac12E^-(\theta^-_t-b_t)^2\ \ge\ \tfrac12\cdot\tfrac12(2a\varphi(u))^2\,(1-\mathrm{TV}(P^+,P^-))\ \ge\ \tfrac12a^2\varphi(u)^2.$$
Con $s$ uniforme e $D(\theta\Vert b)\ge2(\theta-b)^2$:
$E_sR_n\ge\frac2n\cdot B\cdot\frac{a^2}2\sum_u\varphi(u)^2\ge\frac{Bm}n\cdot\frac{a^2}3\ge\frac{a^2}6=\frac{\varepsilon^2m^2}{96}\ge\frac{\varepsilon^{2/3}}{384}$
($Bm\ge n-m\ge n/2$; $m^2\ge\frac14\varepsilon^{-4/3}$). Il massimo su $s$ è almeno la media. $\square$

**Teorema 3.3 (raggiungibilità; DIMOSTRATO per $\mathcal C(\varepsilon)$).** La puntata a finestra
$\hat\theta_t=\operatorname{clip}\big(\frac1m\sum_{u=t-m}^{t-1}Y_u;\frac18,\frac78\big)$ ($t>m$; $\frac12$ prima), con
$m=\lceil\varepsilon^{-2/3}\rceil$ e $\varepsilon\le2^{-3/2}$, soddisfa per ogni $\theta\in\mathcal C(\varepsilon)$
$$R_n(\hat\theta,\theta)\ \le\ \frac{32}7\,\varepsilon^{2/3}+\frac m{4n}.$$
*Dim.* Distorsione $\le\frac1m\sum_{k=1}^mk\frac\varepsilon2=\frac{\varepsilon(m+1)}4$, varianza $\le\frac1{4m}$; il taglio su
$[\frac18,\frac78]\ni\theta_t$ non aumenta l'errore; $D(\theta\Vert b)\le\chi^2=\frac{(\theta-b)^2}{b(1-b)}\le\frac{64}7(\theta-b)^2$.
Quindi $ED(\theta_t\Vert\hat\theta_t)\le\frac{64}7\big[\frac{\varepsilon^2(m+1)^2}{16}+\frac1{4m}\big]\le\frac{64}7\cdot\frac{\varepsilon^{2/3}}2$
(con $m+1\le2\varepsilon^{-2/3}$); i primi $m$ giri costano al più $\frac14$ ciascuno. $\square$

Quindi, senza costi, **il prezzo dell'ignoranza è $\Theta(\varepsilon^{2/3})$ per giro**, compreso tra
$\varepsilon^{2/3}/384$ e $4{,}6\,\varepsilon^{2/3}$: è la legge "distorsione$^2$ $+$ varianza" $(\varepsilon m)^2+1/m$ con
$m\sim\varepsilon^{-2/3}$. *Verifica (VERIFICATO NUMERICAMENTE, `test_ceiling_nonstationary.py`):* pendenza log–log del
rimpianto della finestra $0{,}67\pm0{,}05$ su $\varepsilon\in[3\cdot10^{-4},3\cdot10^{-2}]$, sempre fra i due limiti; sui
cammini a tenda della dimostrazione (costruiti perché i segni non si possano imparare) la migliore fra le strategie
provate è la puntata costante $\frac12$, che perde $\varepsilon^2m^2/24\approx\varepsilon^{2/3}/24$: la costante $384$ del
limite inferiore è larga di un fattore $\approx16$, l'ordine è quello giusto.

**Proposizione 3.4 (con costi e alfabeti generali; DERIVATO FORMALMENTE).** Per alfabeti finiti generali, leggi con
$p_t(x,y)\ge\eta>0$ e la strategia "stima a finestra + regola tagliata del Teo. 2.8":
$$\frac1n\sum_t\big[g_{0,t}+\Gamma_t(c)\big]-K(\eta,c,\lvert\mathcal X\rvert,\lvert\mathcal Y\rvert)\,\varepsilon^{2/3}\ \le\ \sup_{\text{causali}}\frac1nE\log S_n\ \le\ \frac1n\sum_t\big[g_{0,t}+\Gamma_t(c)\big].$$
*Argomento.* Sia $F_\theta(b)=-D(\theta\Vert b)-c\mathrm{TV}(b,\beta)$ e $b^*(\theta)$ il suo massimo. Per l'ottimalità di
$b^*(\theta')$ per $\theta'$:
$F_\theta(b^*(\theta))-F_\theta(b^*(\theta'))\le\langle\theta-\theta',\log b^*(\theta)-\log b^*(\theta')\rangle\le\lVert\theta-\theta'\rVert_1\lVert\log b^*(\theta)-\log b^*(\theta')\rVert_\infty$:
se $\theta\mapsto\log b^*(\theta)$ è lipschitziana (vera sui compatti dell'interno; **non dimostrato** qui con costanti)
la perdita è **quadratica** nell'errore di stima, anche attraverso lo spigolo della regione di non-scambio, e l'errore
quadratico medio della finestra è $O(\varepsilon^{2/3})$ come nel Teo. 3.3 (per ogni $x$ si usano i soli campioni con
$X_u=x$). Passaggi non rigorosi: la costante di Lipschitz e l'uniformità in $x$. Nella variante (D) si aggiunge il
turnover dovuto alla deriva delle puntate, $O(c\,\varepsilon)$ per giro (ordine superiore).

**Osservazione 3.5 (ordine dell'errore in $\varepsilon$).** (i) $\varepsilon^{2/3}$ è l'ordine per cammini *lipschitziani*.
(ii) Per cammini due volte derivabili Dahlhaus (Teo. 2.1, Oss. 2.2, letti) ottiene distorsione $O(b^2)$ e MSE
$T^{-4/5}$ con nucleo **simmetrico**; una stima *causale* ha un nucleo unilaterale e distorsione del primo ordine (è
il "prezzo della causalità" già visto in C1 Prop. 2.6), salvo usare una stima locale lineare: che così si arrivi a
$\varepsilon^{4/5}$ è una **CONGETTURA** (standard, non dimostrata qui). (iii) Besbes–Gur–Zeevi misurano la variazione
con $V_T=\sum_t\sup\lvert f_t-f_{t+1}\rvert$ e ottengono rimpianti $V_T^{1/3}T^{2/3}$ o $\sqrt{V_TT}$ (Tab. 1, letta): la
loro classe ammette salti, la nostra no; i due risultati non sono confrontabili termine a termine.

**Proposizione 3.6 (informazione locale e informazione "in blocco"; DIMOSTRATO).** Sia $\tau$ un indice di tempo
uniforme su $\{1,\dots,n\}$ e $(X,Y)\mid\tau=t\sim p_t$. L'informazione media locale è $I(X;Y\mid\tau)=\frac1n\sum_tI_t$, e
$$I(X;Y)\ (\text{campione in blocco})\ =\ I(X;Y\mid\tau)+I(X;\tau)-I(X;\tau\mid Y).$$
*Dim.* Regola della catena su $I(X;Y,\tau)$ nei due ordini. $\square$ La differenza può avere entrambi i segni:
stimare l'informazione su un campione in cui le marginali cambiano (per esempio la volatilità) **non** stima la media
dell'informazione locale. Per questo gli stimatori di §6 sono locali nel tempo e il bersaglio è standardizzato con
una volatilità causale.

## 4. Mercato con un'attività: dualità, soglia, esecuzione

### 4.1 Tetto con costi per una attività rischiosa

Un periodo di durata $h$. $r>-1$ rendimento semplice dell'attività nel periodo, $X$ osservazione (spazio qualsiasi),
$P_x$ legge condizionata di $r$ dato $X=x$, $P_r$ legge non condizionata, $\mu_x=E[r\mid x]$, $\sigma_x^2=\operatorname{Var}(r\mid x)$,
$\mu_0=Er$, $\sigma^2=\operatorname{Var}r$, $D_x:=D(P_x\Vert P_r)$ (**informazione puntuale**; $ED_X=I(X;r)$).
Posizione $\pi\in\mathbb R$ (frazione di capitale, lunga o corta), aperta e chiusa nel periodo (classe
$\mathfrak S_h$: **andata e ritorno per periodo**), con costo di andata e ritorno $c$ per unità di nozionale:
$$W(\pi;r)=1+\pi r-c\lvert\pi\rvert,\qquad G(\pi):=E\log W(\pi(X);r).$$
($c=2\times$(commissione $+$ mezzo spread) per esecuzione aggressiva; se la commissione d'uscita è sul nozionale
d'uscita cambia solo $r\to(1\mp c_1)r$.) Ammissibilità: $W>0$ su tutto il supporto di $P_r$. Sia
$$\mathcal M_c:=\{Q\ll P_r:\ -c\le E_Q[r]\le c\}$$
l'insieme delle leggi sotto le quali nessuna posizione ha guadagno atteso positivo dopo i costi.

**Lemma 4.1 (dualità debole; DIMOSTRATO).** Per ogni $Q\in\mathcal M_c$ e ogni posizione ammissibile,
$E_{P_x}\log W(\pi;r)\le D(P_x\Vert Q)$.
*Dim.* $E_Q[W]=1+\pi E_Qr-c\lvert\pi\rvert\le1$ e $W\ge0$ $Q$-q.c. Per Jensen:
$E_{P_x}\log W=E_{P_x}\log\big(W\frac{dQ}{dP_x}\big)+D(P_x\Vert Q)\le\log E_Q[W]+D(P_x\Vert Q)\le D(P_x\Vert Q)$. $\square$
Con $c=0$ e $Q$ = la misura del numerario non condizionato è il limite di Barron–Cover: crescita in più $\le I(X;r)$.

**Teorema 4.2 (tetto = informazione corretta per i costi; DIMOSTRATO; uguaglianza DIMOSTRATA per supporto finito).**
Sia $I_c(X;r):=E_X\big[\inf_{Q\in\mathcal M_c}D(P_X\Vert Q)\big]$. Allora:
(i) $G(\pi)\le I_c(X;r)$ per ogni strategia di $\mathfrak S_h$; se $r$ ha supporto finito vale l'uguaglianza
$\sup_\pi G=I_c$ (l'ottimo è $dQ^*/dP_x=1/W(\pi^*;r)$).
(ii) $c\mapsto I_c$ è non crescente; se $\lvert\mu_0\rvert\le c$ allora $I_c\le I(X;r)$.
(iii) *(non-scambio)* $I_c=0$ se e solo se $\lvert E[r\mid X]\rvert\le c$ q.c.: **nessuna strategia guadagna se nessuna media
condizionata esce dalla banda dei costi**.
(iv) se $\lvert\mu_0\rvert\le c$: $\ \inf_{Q\in\mathcal M_c}D(P_x\Vert Q)\le D_x\,\dfrac{(\lvert\mu_x\rvert-c)^+}{\lvert\mu_x-\mu_0\rvert}$.

*Dimostrazione.* (i) Lemma 4.1 e media su $X$. Supporto finito, $\mu_x>c$ (il caso corto è simmetrico; se
$\lvert\mu_x\rvert\le c$ entrambi i membri sono $0$): $\varphi(\pi)=E_x\log(1+\pi(r-c))$ è concava, $\varphi'(0)=\mu_x-c>0$ e
$\varphi\to-\infty$ al bordo dell'ammissibilità (se $r\ge c$ q.c. c'è arbitraggio e i due membri sono $+\infty$): il massimo
è interno, $E_x[\frac{r-c}{1+\pi^*(r-c)}]=0$. Allora $dQ^*=dP_x/(1+\pi^*(r-c))$ è una probabilità
($E_x\frac1{1+\pi^*(r-c)}=1-\pi^*\varphi'(\pi^*)=1$) con $E_{Q^*}r=c$, e $D(P_x\Vert Q^*)=\varphi(\pi^*)$. (ii) $\mathcal M_c$
cresce con $c$; $P_r\in\mathcal M_c$. (iii) "$\Leftarrow$": $Q=P_x$. "$\Rightarrow$": se $\mu_x>c$, per $\pi$ piccolo
$E_x\log W=\pi(\mu_x-c)+O(\pi^2)>0$. (iv) Per $\mu_x>c$ sia $Q_\alpha=(1-\alpha)P_r+\alpha P_x$ con
$\alpha=\frac{c-\mu_0}{\mu_x-\mu_0}\in[0,1]$: $E_{Q_\alpha}r=c$ e, per convessità di $Q\mapsto D(P\Vert Q)$,
$D(P_x\Vert Q_\alpha)\le(1-\alpha)D_x$. $\square$

**Proposizione 4.3 (l'informazione sulla scala non si monetizza; DIMOSTRATO).** Se $E[r\mid X]=0$ q.c. allora
$\sup_\pi G=0$ per ogni $c\ge0$, anche se $I(X;r)>0$ (esempio: $r=s(X)\varepsilon$, $\varepsilon$ simmetrico indipendente da $X$:
$X$ prevede la volatilità, non il segno). Il tetto giusto è $I_c\le I(X;r)$: $I(X;r)$ sopravvaluta il tetto quando $X$
informa su scala e forma. *Dim.* Teo. 4.2(iii) con $c=0$. $\square$ Conseguenza per gli stimatori (§6): il bersaglio è il
rendimento **standardizzato** con una volatilità causale, che toglie dall'informazione stimata la parte di scala.

**Proposizione 4.4 (media condizionata e informazione; DIMOSTRATO).** Se $P_r$ è sub-gaussiana,
$\log E\,e^{\lambda(r-\mu_0)}\le\lambda^2v/2$ per ogni $\lambda\in\mathbb R$, allora per ogni $x$
$$(\mu_x-\mu_0)^2\le2v\,D_x,\qquad\text{quindi}\qquad\operatorname{Var}(E[r\mid X])\le2v\,I(X;r).$$
*Dim.* Donsker–Varadhan ($E_Pf\le D(P\Vert Q)+\log E_Qe^f$, cioè Gibbs applicato a $dQ_f\propto e^fdQ$) con
$f=\lambda(r-\mu_0)$: $\lambda(\mu_x-\mu_0)\le D_x+\lambda^2v/2$; si ottimizza $\lambda=\pm\sqrt{2D_x/v}$. $\square$
*(Variante di Bernstein per $\lvert r-\mu_0\rvert\le M$: $\lvert\mu_x-\mu_0\rvert\le\sqrt{2\sigma^2D_x}+MD_x/3$ — risultato classico
citato, non ricontrollato sulla fonte: DERIVATO.)* Per coppie gaussiane $v=\sigma^2$ e $R^2=1-e^{-2I}\le2I$.

**Teorema 4.5 (soglia puntuale e tetto; DIMOSTRATO).** Sotto l'ipotesi della Prop. 4.4 con $\mu_0=0$, per ogni strategia
di $\mathfrak S_h$ e ogni $x$:
$$E_{P_x}\log W\ \le\ D_x\Big(1-\frac c{\sqrt{2v\,D_x}}\Big)^+,\qquad G\le E\Big[\big(D_X-c\sqrt{D_X/2v}\big)^+\Big]\le I(X;r)\Big(1-\frac c{\sqrt{2v\,D_{\max}}}\Big)^+ .$$
In particolare **in uno stato $x$ si può guadagnare solo se $D_x>c^2/(2v)$**: l'informazione puntuale deve superare
$c^2/(2\sigma_h^2)$. *Dim.* Teo. 4.2(iv), Prop. 4.4 e monotonia di $u\mapsto(1-c/u)^+$. $\square$

Il limite in funzione della sola media $I$ è $G\le I$ e **non è migliorabile senza ipotesi sulla distribuzione
dell'informazione fra gli stati**: se l'informazione è concentrata in eventi di frequenza $q$ ($D_x=I/q$ sull'evento),
il Teo. 4.5 dà $G\le I\,(1-c\sqrt{q/(2vI)})^+\to I$ per $q\to0$ (**segnali rari e forti eludono il costo**: è il caso
degli eventi di funding estremo). All'estremo opposto, informazione diffusa:

**Proposizione 4.6 (regime diffusivo; DIMOSTRATO come limite superiore).** Per le posizioni con guadagno netto per
periodo $\pi(r-c\operatorname{sgn}\pi)\le a$ q.c.,
$$E_{P_x}\log W\ \le\ (1+a)\,\frac{(\lvert\mu_x\rvert-c)^{+2}}{2\sigma_x^2}$$
(massimo in $\pi$ del maggiorante quadratico, raggiunto in $(1+a)$ volte la **soglia morbida**
$\pi^*_x=\operatorname{sgn}(\mu_x)(\lvert\mu_x\rvert-c)^+/\sigma_x^2$, che è il caso $a=0$).
*Dim.* Per $u>-1$: $\log(1+u)\le u-\frac{u^2}{2(1+u^+)}$ (uguaglianza in $0$; la derivata della differenza è
$\frac{u^2}{2(1+u)^2}\ge0$ per $u\ge0$, e per $u\le0$ è la serie di $\log$). Con $u=\pi z$, $z=r-c\operatorname{sgn}\pi$,
$u\le a$: $E_x\log W\le\pi E_xz-\frac{\pi^2E_xz^2}{2(1+a)}$ e $E_xz^2\ge\sigma_x^2$; si massimizza in $\pi$. $\square$
Che il limite sia raggiunto a meno di $O(a)$ è l'approssimazione quadratica usuale (DERIVATO FORMALMENTE).

**Corollario 4.7 (forma gaussiana; DIMOSTRATO sotto il modello H-G).** Ipotesi **(H-G)**: $\mu_X\sim N(0,\rho^2\sigma^2)$
e $\sigma_X^2\equiv\sigma^2(1-\rho^2)$ (per esempio $(X,r)$ gaussiani con correlazione $\rho$). Allora per le strategie
della Prop. 4.6
$$G\ \le\ (1+a)\,\frac{\rho^2}{2(1-\rho^2)}\,\Lambda\Big(\frac c{\rho\sigma}\Big),\qquad\Lambda(k):=E(\lvert Z\rvert-k)^{+2}=2\big[(1+k^2)\Phi(-k)-k\phi(k)\big]\le e^{-k^2/2},$$
e il turnover della soglia morbida è $E\lvert\pi^*\rvert=\frac{\rho}{\sigma(1-\rho^2)}\cdot2[\phi(k)-k\Phi(-k)]$. Con
$I=-\frac12\log(1-\rho^2)\approx\rho^2/2$: $G\lesssim I\,\Lambda\big(c/(\sigma\sqrt{2I})\big)\le I\,e^{-c^2/(4\sigma^2I)}$.
*Dim.* $\mu_X=\rho\sigma Z$; $E(\lvert Z\rvert-k)^{+2}=2\int_k^\infty(z-k)^2\phi=2[(1+k^2)\Phi(-k)-k\phi(k)]$;
$2\int_0^\infty u^2\phi(u+k)du\le e^{-k^2/2}$. $\square$ **La grandezza che decide è $k=c/(\rho\,\sigma_h)$, costo su
segnale**: $\Lambda(0{,}5)=0{,}42$, $\Lambda(1)=0{,}15$, $\Lambda(2)=0{,}012$, $\Lambda(3)=5\cdot10^{-4}$. La curva
informazione–turnover in forma parametrica (in $k$) è
$J/I=2[k\phi(k)+(1-k^2)\Phi(-k)]$, $T\sigma/\rho=2[\phi(k)-k\Phi(-k)]$, con pendenza $dJ/dT=c$ (controllo del Teo. 2.5(i)).

**Proposizione 4.8 (leva limitata; DIMOSTRATO).** Se $\lvert\pi\rvert\le L$:
$$G\ \le\ L\,E(\lvert\mu_X\rvert-c)^+\ \le\ \frac L{4c}E[\mu_X^2]\ \le\ \frac L{4c}\big(2v\,I(X;r)+\mu_0^2\big).$$
*Dim.* $\log(1+u)\le u$ dà $E_x\log W\le\lvert\pi\rvert(\lvert\mu_x\rvert-c)$; $(u-c)^+\le u^2/(4c)$; Prop. 4.4. $\square$

**Teorema 4.9 (posizioni trascinate: prezzo ombra; DIMOSTRATO).** Siano $S_t>0$ i prezzi, $q_t$ le unità detenute
dopo lo scambio al tempo $t$ ($q_t$ funzione dell'informazione $\mathcal F_t$, $q_{-1}=q_T=0$, $\lvert q_t\rvert\le\bar q$), costo
**di sola andata** $c_1$ per unità di nozionale: $\Pi=\sum_{t<T}q_t(S_{t+1}-S_t)-c_1\sum_{t\le T}S_t\lvert q_t-q_{t-1}\rvert$.
(a) Per ogni processo $\tilde S$ con $\lvert\tilde S_t-S_t\rvert\le c_1S_t$: $\ \Pi\le\sum_{t<T}q_t(\tilde S_{t+1}-\tilde S_t)$ su ogni
traiettoria. (b) Se $\tilde S$ è adattato: $E\Pi\le\bar q\,E\sum_t\lvert E[\tilde S_{t+1}-\tilde S_t\mid\mathcal F_t]\rvert$; se è una
martingala, $E\Pi\le0$. (c) Con $A_t:=E[S_T-S_t\mid\mathcal F_t]$ (alfa fino all'orizzonte) e
$e_t:=\operatorname{sgn}(A_t)(\lvert A_t\rvert-c_1S_t)^+$ (alfa in eccesso):
$$E\Pi\ \le\ \bar q\ E\sum_{t<T}\big\lvert e_t-E[e_{t+1}\mid\mathcal F_t]\big\rvert .$$
In particolare **se $\lvert E[S_T-S_t\mid\mathcal F_t]\rvert\le c_1S_t$ per ogni $t$, nessuna strategia causale ha guadagno atteso
positivo**; e per la crescita logaritmica $E\log(1+\Pi/C)\le E\Pi/C$.
*Dim.* (a) Comprare $\Delta q>0$ costa $S_t\Delta q(1+c_1)\ge\tilde S_t\Delta q$ e vendere rende
$S_t\lvert\Delta q\rvert(1-c_1)\le\tilde S_t\lvert\Delta q\rvert$: la cassa finale è $\le-\sum_t\tilde S_t(q_t-q_{t-1})=\sum_tq_t(\tilde S_{t+1}-\tilde S_t)$
(sommazione per parti, $q_{-1}=q_T=0$). (b) Torre. (c) $\tilde S_t:=S_t+\operatorname{clip}(A_t;\pm c_1S_t)=M_t-e_t$ con
$M_t=E[S_T\mid\mathcal F_t]$ martingala. $\square$ È la forma elementare del principio dei sistemi di prezzi consistenti
(Guasoni–Rásonyi–Schachermayer; Kallsen–Muhle-Karbe). Rispetto alla classe $\mathfrak S_h$ la soglia è il costo di
**sola andata**: chi trascina le posizioni può invertirle senza chiuderle. La condizione è necessaria, non sufficiente.

### 4.2 Esecuzione passiva: il costo per unità di turnover dipende da $X$ e dal modo di eseguire

Un *tentativo* è: lato $s=\pm1$, dimensione $q>0$ (frazione di capitale), modo $e$. Il modo fissa un costo firmato
$\kappa_e$ rispetto al mid alla decisione e un indicatore di riempimento $F_e\in\{0,1\}$:
aggressivo ($e=\mathrm T$): $F\equiv1$, $\kappa_{\mathrm T}=\tfrac s2+f_{\mathrm T}$ ($\tfrac s2$ = mezzo spread);
passivo a profondità $\delta$ ($e=\mathrm M$): $F_\delta=1$ se una stampa passa oltre il prezzo (regola rigida, C1
Prop. 2.3), $\kappa_{\mathrm M}=f_{\mathrm M}-\delta$ (**negativo**: si incassa $\delta$). Con $r_\tau$ rendimento del mid
all'orizzonte $\tau$, il guadagno lineare del tentativo è $q\,F_e\,(s\,r_\tau-\kappa_e)$.

**Proposizione 4.10 (costo effettivo; DIMOSTRATO, identità).** Con $\varphi_e(x):=P(F_e=1\mid x)$ e
$\alpha_s(x):=s\,E[r_\tau\mid x]$ (l'alfa di chi decide):
$$E\big[F_e(s\,r_\tau-\kappa_e)\mid x\big]=\varphi_e(x)\,\big[\alpha_s(x)-c_e(x)\big],\qquad c_e(x):=\kappa_e+a_e(x),$$
$$a_e(x):=s\big(E[r_\tau\mid x]-E[r_\tau\mid x,F_e=1]\big)=-\frac{s\operatorname{Cov}(r_\tau,F_e\mid x)}{\varphi_e(x)}\quad\text{(selezione avversa)}.$$
Quindi il **costo per unità di turnover eseguito** è: aggressivo $c_{\mathrm T}=\tfrac s2+f_{\mathrm T}$; passivo
$c_{\mathrm M}(x,\delta)=f_{\mathrm M}-\delta+a(x,\delta)$. Nella notazione di C1: il markout è
$\mu(\delta,\tau\mid x)=\alpha_s(x)-a(x,\delta)$ e $e(\delta,\tau)=\delta+\mu-f=\alpha-c_{\mathrm M}$ (C1 Prop. 4.1, §5).

**Teorema 4.11 (tetto con costo dipendente dall'esecuzione; DIMOSTRATO).** Per ogni politica che sceglie modo, lato e
dimensione $q\le\bar q$ in funzione di $x$:
(i) guadagno atteso per tentativo $\le\bar q\,E_X\big[\max_{e,s}\varphi_e(X)\,(\alpha_s(X)-c_e(X))^+\big]$;
(ii) crescita: $E\log(1+qF_e(sr_\tau-\kappa_e))\le E_X\big[\varphi_e(X)\inf\{D(P_{r\mid X,F_e=1}\Vert Q):sE_Qr_\tau\le\kappa_e\}\big]$;
(iii) *(non quotare)* se $\alpha_s(x)\le c_e(x)$ per ogni $x,s,e$, nessuna politica ha crescita positiva.
*Dim.* (i) Prop. 4.10 e $q\le\bar q$. (ii) Sul non-riempimento $\log1=0$; sul riempimento, Lemma 4.1 applicato alla
legge condizionata al riempimento (un solo lato, soglia $\kappa_e$). (iii) da (i) e $\log(1+u)\le u$. $\square$ È la
versione condizionata a $X$ di C1 Prop. 4.3.

**Proposizione 4.12 (selezione avversa e informazione; DIMOSTRATO).** Se $P_{r_\tau\mid x}$ è sub-gaussiana di
parametro $v_x$:
$$\lvert a_e(x)\rvert\ \le\ \sqrt{\frac{2v_x\,I(F_e;r_\tau\mid X=x)}{\varphi_e(x)}},\qquad I(X,F_e;r_\tau)=I(X;r_\tau)+I(F_e;r_\tau\mid X).$$
**Un riempimento che non porta informazione sul rendimento non ha selezione avversa**; quella che resta è alimentata
dall'informazione $I(F;r\mid X)$ che le controparti hanno e che $X$ non contiene. *Dim.* Prop. 4.4 con $P=P_{r\mid x,F=1}$,
$Q=P_{r\mid x}$, e $\varphi\,D(P_{r\mid x,F=1}\Vert P_{r\mid x})\le I(F;r\mid X=x)$; regola della catena. $\square$ È la forma
quantitativa dell'ipotesi di C2 ("la selezione avversa è informazione che non abbiamo"): aggiungere a $X$ ciò che
sanno le controparti riduce $I(F;r\mid X)$ e quindi il costo $c_{\mathrm M}$.

**Collegamento ai parametri misurabili.**
- *C1 (intensità di fill, markout).* A latenza nulla i riempimenti di una quota a profondità costante $\delta$ sono
  gli sweep oltre $\delta$ (C1 Prop. 4.1): $\varphi\leftrightarrow\lambda^{>}(\delta)$ e, per chi non ha alfa,
  $c_{\mathrm M}(\delta)=f_{\mathrm M}-\delta-\mu(\delta,\tau)$ si stima **dalla storia senza simulare ordini**. Su SKLUSDT
  (C1): $\mu\approx-3{,}5\ldots-5$ bp, $f=2$ bp, spread catturato $\approx$ commissione $\Rightarrow c_{\mathrm M}>0$: il modo
  passivo **non** ha costo negativo, e il tetto di §4.1 si applica con $c=\min(c_{\mathrm T},c_{\mathrm M})$ per gamba.
- *C2 (ritardo $\theta$, $\sigma\sqrt\theta$).* Nel modello a ritardo, le controparti informate conoscono $V$ con
  $V-F\sim N(0,\Sigma)$, $\Sigma=\sigma^2\theta$ per chi non vede il sottostante, e colpiscono il nostro bid a $F-\delta$
  se $V<F-\delta$ (C2 §4.1). Allora (C2 Prop. 4.1, DIMOSTRATO lì) $a(\delta)=\sqrt\Sigma\,\lambda(\delta/\sqrt\Sigma)>\delta$
  con $\lambda=\phi/\Phi(-\cdot)$: **il costo passivo contro il solo flusso informato è sempre $>f$**; con flusso non
  informato in quota $1-\omega$, $c_{\mathrm M}=f-\delta+\omega\,a(\delta)$ (C2 Prop. 4.2). Chi osserva il sottostante con
  latenza $\ell$ ha $\Sigma'=\sigma^2\ell+\text{rumore}\ll\sigma^2\theta$: la scala della selezione avversa passa da
  $\sigma\sqrt\theta$ a $\sigma\sqrt\ell$. In termini di informazione: $I(F;r\mid X)$ è l'entropia binaria del
  riempimento informato quando $X$ non contiene $V$, ed è $\approx0$ quando lo contiene.
- *Tetto di flusso (C1 §5).* Il turnover passivo è limitato dal flusso che passa oltre la quota e dalla
  partecipazione: $R_d\le\frac{\pi V_d}C\max_\delta(\delta+\mu(\delta,\tau)-f)^+$, indipendentemente dall'informazione.

## 5. Corollario operativo: condizioni necessarie per $+1\,\%$ al giorno

Dati per un'attività, un orizzonte $h$ e una famiglia di osservazioni $X$: informazione per periodo $I_h=I(X;r_h)$
(nat), costo di andata e ritorno $c$, volatilità $\sigma_h$ ($\sigma_h^2n_h=\sigma_d^2$, $n_h$ periodi al giorno), leva
massima $L$, obiettivo $g^\dagger=\log1{,}01=0{,}00995$ nat/giorno, crescita non informata $g_{0,d}$ ($\approx0$ per
un prezzo martingala). **Classe coperta** $\mathfrak S_h(X)$: decisioni ai tempi $kh$ funzione di $X_{kh}$, posizione
chiusa a $(k+1)h$. Per la proprietà della torre i limiti per periodo si sommano sul giorno senza ipotesi
d'indipendenza (con $P_x$ = legge condizionata a ciò che la strategia usa).

**Corollario 5.1 (solo informazione; DIMOSTRATO).** $g_d\le g_{0,d}+n_hI_h$. Necessario:
$\;n_h\,I_h\ \ge\ g^\dagger-g_{0,d}$. Vale anche per le posizioni trascinate.

**Corollario 5.2 (soglia puntuale; DIMOSTRATO sotto sub-gaussianità di $P_r$).** Necessario che in qualche stato
$\lvert E[r_h\mid x]\rvert>c$, e quindi $D_x>c^2/(2v_h)$. Per le posizioni trascinate (Teo. 4.9): necessario che per qualche
$t$ e qualche orizzonte $\lvert E[S_{T}-S_t\mid\mathcal F_t]\rvert>c_1S_t$ ($c_1$ = costo di sola andata).

**Corollario 5.3 (leva limitata; DIMOSTRATO).** $g_d\le n_hL\,E(\lvert\mu_X\rvert-c)^+\le\dfrac{L\,\sigma_d^2\,\kappa_v}{2c}\,I_h$
($\kappa_v=v_h/\sigma_h^2\ge1$). Necessario: $\ I_h\ \ge\ \dfrac{2c\,g^\dagger}{L\,\kappa_v\,\sigma_d^2}$ **a ogni orizzonte**.
Esempio: $L=5$, $\sigma_d=4\,\%$, $c=10$ bp: $I_h\ge0{,}0025$ nat **per periodo** ($\rho\gtrsim0{,}07$), anche a $h=1$ s.

**Corollario 5.4 (forma gaussiana; DIMOSTRATO sotto H-G).**
$g_d\le n_h(1+a)\dfrac{\rho^2}{2(1-\rho^2)}\Lambda\Big(\dfrac c{\rho\sigma_h}\Big)$ con $\rho^2\le\min(1,2\kappa_vI_h)$.

**Corollario 5.5 (segnali concentrati; DIMOSTRATO).** Se l'informazione sta in eventi di frequenza $q$ per periodo:
$g_d\le n_hI_h\big(1-c\sqrt{q/(2v_hI_h)}\big)^+$. Fissati $I_h$ e l'obiettivo, è necessario
$q\le q^*:=\frac{2v_hI_h}{c^2}\big(1-\frac{g^\dagger}{n_hI_h}\big)^{+2}$: la mappa riporta $q^*$ ("quanto raro deve essere il segnale").

**Lettura.** Correlazione minima $\rho$ fra segnale e rendimento del periodo perché il tetto gaussiano (Cor. 5.4,
$a=0$) arrivi a $1\,\%$/giorno, per $\sigma_d=4\,\%$ (calcolata da `models.ceiling.bounds.required_rho`):

| orizzonte | $\sigma_h$ | $c=10$ bp | $c=4$ bp | $c=0$ | leva media $E\lvert\pi^*\rvert$ a $c=10$ bp |
|---|---|---|---|---|---|
| 1 s | 1,36 bp | impossibile | 0,639 | 0,0005 | — |
| 10 s | 4,30 bp | 0,573 | 0,256 | 0,0015 | 0,02 |
| 1 min | 10,5 bp | 0,291 | 0,134 | 0,0037 | 0,09 |
| 10 min | 33,3 bp | 0,139 | 0,071 | 0,0118 | 0,46 |
| 1 h | 81,6 bp | 0,098 | 0,060 | 0,0288 | 1,23 |
| 4 h | 163 bp | 0,099 | 0,076 | 0,0575 | 2,01 |
| 1 giorno | 400 bp | 0,159 | 0,147 | 0,140 | 2,64 |

(i valori sono rigenerati dal test `test_ceiling_bounds.py::test_required_rho_table`; "impossibile" = non basta
nemmeno $\rho=0{,}999$; $c$ è il costo per unità di nozionale ruotato nel periodo). Il minimo è fra 1 e 4 ore: **serve
un $R^2$ dell'ordine dell'1 % sull'ora** per un'attività al 4 %/giorno con 10 bp di costo. La posizione è
$(\lvert\mu_x\rvert-c)^+/\sigma_h^2$: nulla quasi sempre e grande nelle code (a 1 h, $\approx12\times$ il capitale per ogni
deviazione standard di segnale oltre la soglia); con leva limitata vale il Cor. 5.3, più severo. Sotto i 10 secondi
il costo aggressivo esclude l'obiettivo qualunque sia il segnale gaussiano: è la lezione empirica di C1 in forma di
teorema.

**Proposizione 5.6 (posizioni trascinate, segnali senza memoria; DIMOSTRATO).** Siano i segnali $X_t$ indipendenti dal
passato, con legge di $\mu_X$ simmetrica e $\sigma_X^2\equiv\sigma^2_{\rm c}$, la posizione $\pi_t$ (frazione di capitale)
scelta in modo causale, il costo **di sola andata** $c_1\lvert\pi_t-\pi_{t-1}\rvert$, e guadagno netto per periodo $\le a$. Allora
la crescita attesa di ogni periodo è $\le(1+a)\,E(\lvert\mu_X\rvert-c_1)^{+2}/(2\sigma^2_{\rm c})$: **lo stesso tetto della classe
$\mathfrak S_h$, con il costo di sola andata al posto di quello di andata e ritorno**.
*Dim.* Come nella Prop. 4.6, $E_x\log W\le\pi\mu_x-c_1\lvert\pi-\pi_{t-1}\rvert-\pi^2\sigma_{\rm c}^2/(2(1+a))$. Data la storia,
$\pi_{t-1}=\beta$ è fissato e $X_t$ è indipendente: la crescita attesa è $\le V(\beta):=E_\mu\max_\pi[\pi\mu-\frac{\pi^2\sigma_{\rm c}^2}{2(1+a)}-c_1\lvert\pi-\beta\rvert]$.
$V$ è concava (massimo parziale di una funzione concava in $(\pi,\beta)$, poi media) e pari (simmetria di $\mu_X$):
$V(\beta)\le V(0)$, che è la formula della soglia morbida con $c=c_1$. $\square$ È l'analogo del Teo. 2.9(a). Con
segnali **persistenti** la parte prevedibile del segnale si sfrutta senza turnover e questo limite non vale al passo
$h$: il segnale compare però come informazione all'orizzonte della sua persistenza, ed è giudicato da quella riga.

**Osservazione 5.7 (che cosa significa "+1 %/giorno").** I tetti limitano la crescita del **log-capitale**. La lettura
di default dell'obiettivo è la crescita **composta**: $g^\dagger=\log1{,}01=0{,}00995$ nat/giorno (capitale che si
raddoppia in ~70 giorni). La lettura "media aritmetica dei rendimenti giornalieri $=1\,\%$" **non** è coperta da un tetto
sulla crescita logaritmica: una strategia con varianza enorme può avere media aritmetica $1\,\%$ e crescita logaritmica
negativa. Se però il rendimento giornaliero $R$ ha deviazione standard $\le s$ e perdita massima $\le L$ (frazione del
capitale), da $\ln(1+R)\ge R-\frac{R^2}{2(1-L)}$ per $R\ge-L$ (dimostrato: la derivata della differenza ha il segno di
$R\,(\frac1{1+R_{\min}}-\frac1{1+R})$) segue
$$g\ \ge\ m-\frac{s^2+m^2}{2(1-L)},\qquad m=0{,}01:\quad s=5\,\%,\ L=50\,\%\ \Rightarrow\ g\ge0{,}0074 .$$
La mappa accetta `--arith-sd s --max-loss L` e usa questo $g^\dagger$ (più basso di $\log1{,}01$): è una condizione
**necessaria** su $g$ per le strategie con quei limiti di rischio, e nulla di più. Il default non assume alcun limite di rischio.

**Verdetti della mappa** (`python -m research.ceiling map`). Con $[\hat I^-,\hat I^+]$ intervallo dell'informazione
per periodo, $\hat\sigma_h$ stimata e $\hat c_1$ = costo **di sola andata** nel caso pessimistico (commissione
aggressiva $+$ mezzo spread; il costo passivo effettivo $c_{\mathrm M}=f_{\mathrm M}-\delta-\mu(\delta,\tau)$ di §4.2
lo sostituisce solo se è stato misurato ed è più basso):
- **ESCLUSO (informazione)**: $n_h\hat I^+<g^\dagger$ (Cor. 5.1; non dipende dai costi né da H-G).
- **ESCLUSO (costi, H-G)**: il tetto del Cor. 5.4 calcolato con $\hat I^+$, con $\rho^2\le2\kappa_v\hat I^+$, $a=1$ e il
  costo di sola andata (Prop. 5.6: così copre sia $\mathfrak S_h$ sia le posizioni trascinate con segnali senza
  memoria), è $<g^\dagger$. Ipotesi: forma gaussiana dei segnali (H-G). La mappa riporta anche il tetto con il costo
  di andata e ritorno e $q^*$ del Cor. 5.5 (quanto dovrebbe essere concentrato un segnale per sfuggire all'esclusione).
- **NON ESCLUSO**: il test di permutazione rifiuta l'indipendenza e il tetto calcolato con $\hat I^-$ è $\ge g^\dagger$.
  È una condizione necessaria soddisfatta, **non** una prova di fattibilità.
- **NON DETERMINABILE**: l'intervallo attraversa la soglia, oppure i dati sono insufficienti (la mappa riporta l'MDE
  dell'informazione e l'informazione minima richiesta), oppure la commissione è ignota.

*Portata.* Un verdetto ESCLUSO alla riga $(h,X)$ riguarda le strategie che ruotano la posizione alla scala $h$
usando $X$. Un segnale persistente va letto alla riga del suo tempo di persistenza; l'obiettivo è escluso per una
famiglia di osservazioni solo se lo è **a ogni orizzonte della griglia** (la copertura degli orizzonti intermedi non
è dimostrata: DERIVATO).

## 6. Cosa stima il codice (`backend/models/ceiling/`)

- `discrete.py` — §2: regola tagliata, $\Gamma(c)$, curva informazione–turnover, limiti, problema dinamico binario.
- `nonstationary.py` — §3: cammini a tenda e a dente di sega della classe $\mathcal C(\varepsilon)$, puntata a finestra,
  rimpianto d'inseguimento, informazione "in blocco" contro informazione locale.
- `bounds.py` — §4–§5: $\Lambda$, tetti (informazione, soglia puntuale, gaussiano, leva limitata, segnali concentrati),
  ottimo esatto a supporto finito con il certificato duale, $\rho$ richiesto, verdetti.
- `mi.py` — informazione mutua (sotto).
- `costs.py` — costo **per unità di turnover** (un verso): taker $=$ commissione $+$ mezzo spread; passivo
  $=f_{\mathrm M}-\delta-\mu(\delta,\tau)$ (markout di C1); regola pessimistica (il passivo sostituisce il taker solo se
  misurato e più basso; passivo negativo: segnalato e azzerato per i tetti); proxy OHLC (Corwin–Schultz, Abdi–Ranaldo: le
  stesse formule di `crypto/f1/spread.py`, controllate uguali) quando non c'è il book; selezione avversa contro un flusso
  informato (media gaussiana troncata, C2 Prop. 4.1) e il suo limite d'informazione (Prop. 4.12). Una commissione `None`
  dà un costo `None`, mai un valore di ripiego.
- `synthetic.py` — processi con informazione e costi **noti**: coppie gaussiane (anche a correlazione variabile e con
  serie persistenti), catene di Markov con canale, mercato a segnale latente con feature rumorose, mercato binario a
  forma chiusa (ottimo esatto per ogni costo), simulatori di crescita per posizioni di andata e ritorno e trascinate.

### 6.1 Stimatore dell'informazione mutua

**Scelte (e perché).**
1. *KSG algoritmo 1* (eq. (8) di Kraskov–Stögbauer–Grassberger, letta: norma del massimo, $\epsilon(i)/2$ distanza dal
   $k$-esimo vicino, conteggi **strettamente** minori) sui *punteggi normali* delle colonne (l'informazione è invariante,
   lo stimatore no): $k=5$ di default. Distorsione $\tilde O(N^{-1/(d_x+d_y)})$ e varianza $\tilde O(1/N)$ per campioni
   i.i.d. (Gao–Oh–Viswanath, Teo. 1–2, enunciato letto). Colonne costanti restano costanti.
2. *Finestra di Theiler* $w$: con serie persistenti in **entrambe** le variabili i vicini temporali sono anche vicini
   nello spazio e KSG li legge come dipendenza (distorsione positiva fra serie **indipendenti**); si escludono i punti a
   $\le w$ passi dalla ricerca e dai conteggi ($N'=N-2w$). $w$ = minimo dei due tempi di decorrelazione (autocorrelazione dei
   punteggi normali e dei loro moduli $<0{,}2$); $w=0$ se una sola serie è persistente.
3. *Intervallo a blocchi contigui.* Il bootstrap a blocchi dei **termini locali** (resample dei $\iota_i$, non dei punti,
   perché ricampionare i punti crea duplicati che un metodo a vicini legge come dipendenza) è troppo stretto: rapporto
   errore stimato/vero $0{,}75$–$0{,}86$ su dati gaussiani, copertura $0{,}84$–$0{,}90$ invece di $0{,}95$ (i termini locali di
   punti vicini sono correlati attraverso i vicini condivisi). Si usa invece il campione diviso in $G$ lotti contigui
   ($G=\min(12,\max(4,\lfloor N/1000\rfloor))$, ciascuno $\ge100+2w$ punti): $\mathrm{se}=\mathrm{sd}(\hat I_g)/\sqrt G$ e intervallo
   $\hat I\pm t_{G-1}\,\mathrm{se}$ (la varianza di KSG scala come $1/n$, quindi la media dei lotti ha la stessa varianza dello
   stimatore pieno a meno di un fattore vicino a 1). L'errore Newey–West dei termini locali resta nel risultato (`se_local_terms`)
   solo a titolo informativo.
4. *Informazione locale.* Per ogni lotto si sottrae il "nullo trasversale" (stesse $x$ del lotto $g$, $y$ del lotto $g+1$:
   le stesse strutture seriali senza la dipendenza fra le serie): $\hat I^{\rm loc}=\mathrm{mean}_g(\hat I_g-\hat I_g^{\rm null})$.
   Il bersaglio è l'**informazione locale media** $\frac1n\sum_tI_t$, che la stima in blocco sottostima quando una marginale
   è stazionaria (Prop. 3.6): $[\mathrm{lo,hi}]$ e $[\mathrm{lo,hi}]_{\rm loc}$ sono riportati insieme e la mappa usa l'**unione**
   per il limite superiore dell'esclusione (un'esclusione per informazione deve valere per entrambe le definizioni).
5. *Test e distorsione.* $p$-value e distorsione dal **nullo per traslazione circolare** di $y$ (lag casuale $\ge$ blocco: le
   strutture seriali di entrambe le serie restano intatte, la dipendenza fra loro no): $p=(1+\#\{\text{null}\ge\text{oss}\})/(B+1)$.
   La distorsione sotto l'indipendenza di KSG è $\approx0$ (misurata sotto); il suo errore di stima si somma alla varianza.
6. *Copula gaussiana* ($-\frac12\sum\log(1-\lambda_i^2)$ sui punteggi normali, $\lambda$ = correlazioni canoniche): un limite
   **inferiore** (il gaussiano massimizza l'entropia a covarianza data), esatto per coppie gaussiane; può rivelare, non
   escludere. Intervallo: bootstrap a blocchi circolari delle coppie, intervallo di base (rimuove la distorsione del
   plug-in).
7. *Alfabeti finiti.* Plug-in con correzione di Miller–Madow ($(K_{xy}-K_x-K_y+1)/(2n)$) e bootstrap a blocchi delle **coppie**
   (intervallo di base), per catene di Markov / segnali discreti.
8. *Riduzione di dimensione* (fino a $\approx10$ feature $\to m\le3$ coordinate): direzione di regressione dei punteggi
   normali + prime direzioni principali ortogonali; **rifatta dentro ogni permutazione**. Ogni riduzione può solo **perdere**
   informazione (elaborazione dei dati): il tetto calcolato dopo la riduzione vale per le strategie che usano le feature
   ridotte, non per ogni uso delle osservazioni originali.
9. *Finestra adattiva* (regola di Lepski, causale): la finestra finale più lunga il cui stimatore non contraddice (a
   $\kappa=2$ errori standard, errori Newey–West $\times1{,}3$) tutti quelli più corti; per l'informazione **corrente**.

**Copertura misurata (VERIFICATO NUMERICAMENTE; 300 repliche per cella, coppie gaussiane i.i.d., nominale 0,95).**
Frazione di intervalli che contengono la verità. "unione" = verità $\le\max(\mathrm{hi},\mathrm{hi}_{\rm loc})$ (il limite
superiore usato per escludere).

| $n$ | $\rho=0$ | $\rho=0{,}1$ | $\rho=0{,}3$ | $\rho=0{,}6$ |
|---|---|---|---|---|
| 1000, in blocco / locale | 0,970 / 0,987 | 0,953 / 0,947 | 0,937 / 0,937 | 0,940 / 0,953 |
| 2000 | 0,983 / 0,990 | 0,933 / 0,957 | 0,957 / 0,960 | 0,940 / 0,923 |
| 8000 | 0,960 / 0,953 | 0,937 / 0,947 | 0,950 / 0,953 | 0,957 / 0,950 |
| 30000 | 0,963 / 0,953 | 0,920 / 0,953 | 0,910 / 0,940 | 0,923 / 0,913 |

Il minimo di tutte le celle è $0{,}91$: l'intervallo è **leggermente anti-conservativo a $n$ grande e $\rho>0$** (la
distorsione $O(N^{-1/d})$ diventa grande rispetto all'errore standard $\propto N^{-1/2}$: a $n=30000$ la distorsione media è
$-0{,}0003$ contro $\mathrm{sd}=0{,}004$). Il limite superiore dell'esclusione (unione) ha copertura $\ge0{,}993$ in tutte le celle.
Con $X$ persistente (AR(0,9)) e canale bianco, $n=8000$: $0{,}977$ / $0{,}947$ (in blocco), $0{,}98$ / $0{,}913$ (locale).
Serie persistenti in **entrambe** (AR(0,9) con $\rho=0$, $w=14$ misurata): copertura $0{,}99$ / $0{,}97$, **rifiuto dell'indipendenza al
5 % pari a $0{,}04$** (dimensione nominale); con $\rho=0{,}3$: copertura $0{,}91$ / $0{,}95$, potenza $0{,}99$. Senza la
finestra di Theiler la distorsione fra serie indipendenti persistenti è $+0{,}006\ldots+0{,}026$ nat; con $w=10$ è
$-0{,}002\ldots-0{,}012$ (su 40 repliche, $n=1000$–$8000$).

Altre verifiche con verità nota (`test_ceiling_mi.py`, `test_ceiling_synthetic.py`): catena di Markov persistente con canale
asimmetrico (informazione $0{,}164$): copertura del bootstrap a blocchi (blocco 60) $0{,}947$ contro $0{,}913$ del bootstrap
i.i.d.; correlazione variabile $\rho(t)=0{,}6\sin2\pi t/T$ ($T=24000$, finestre da 2000): correlazione fra stima di finestra e
verità $>0{,}85$, media locale $0{,}098\pm0{,}027$ contro verità $0{,}105$, mentre la stima in blocco dà $0{,}014$; segno della
dipendenza che si inverte a metà campione: in blocco $0{,}055$, locale $0{,}228$, verità $0{,}223$; la finestra adattiva dopo un
cambio di regime 1500 passi prima della fine sceglie 1000 passi e stima $0{,}31$ contro $0{,}34$; dipendenza non lineare
($y=x^2+\text{rumore}$): copula $0{,}000$, KSG $0{,}81$. La riduzione a 2 coordinate di 8 feature (una rilevante) recupera
l'informazione ($0{,}097$ contro $0{,}087$) e il suo test, con la direzione rifatta in ogni permutazione, ha dimensione $0{,}06$ al
livello nominale $0{,}05$ (100 repliche).

**Limiti dichiarati.** (a) La validità asintotica degli intervalli con dipendenza seriale è **verificata numericamente, non
dimostrata** (KSG ha garanzie solo per campioni i.i.d.). (b) La distorsione cresce con la dimensione
($\tilde O(N^{-1/(d_x+d_y)})$): oltre $d\approx5$ si riduce, con la perdita di informazione dichiarata sopra. (c) La
copula gaussiana non può escludere. (d) Non esiste un limite superiore di confidenza dell'informazione valido senza
ipotesi di regolarità: l'esclusione "per informazione" eredita quelle di KSG e va letta insieme alla copertura sopra (anti-conservativa
dello 0,5–4 % a $n$ grande). (e) Informazione e crescita sono **per periodo**: la mappa converte con il numero di periodi al
giorno e assume campioni dell'orizzonte $h$ non sovrapposti (rendimenti sovrapposti gonfierebbero l'autocorrelazione: Theiler).

## 7. Cosa non è verificato

- **Fonti non lette** (non raggiungibili): Kelly 1956; Cover–Thomas; Barron–Cover 1988 (enunciato letto in Permuter et
  al.); Blum–Kalai 1999; **Iyengar–Cover 2000 e Iyengar 2005** (i più vicini a §2: la novità di §2 è dichiarata con
  questa riserva); Magill–Constantinides 1976; Davis–Norman 1990; Taksar–Klass–Assaf 1988; Gârleanu–Pedersen 2013;
  Cvitanić–Karatzas 1996; Shannon/Berger; Erkip–Cover 1998; Dahlhaus 1997. Nessuna loro formula è usata senza
  ri-dimostrazione.
- Disuguaglianza di Bernstein nella variante della Prop. 4.4: citata, non ricontrollata.
- Prop. 3.4 (costo d'inseguimento con costi e alfabeti generali): derivata, manca la costante di Lipschitz di
  $\theta\mapsto\log b^*(\theta)$. Oss. 3.5(ii): congettura.
- L'uguaglianza del Teo. 4.2(i) oltre il supporto finito; il "quasi raggiunto" della Prop. 4.6.
- Estensione di §3 a processi dipendenti localmente stazionari nel senso di Dahlhaus: il Teo. 3.1 vale (non usa
  l'indipendenza nella forma del Teo. 2.9(d)); i Teo. 3.2–3.3 sono dimostrati solo per giri indipendenti.
- Uscite adattive *dentro* il periodo $h$ non sono nella classe $\mathfrak S_h$: sono coperte dalla riga dell'orizzonte
  più corto e, con il costo di sola andata, dal Teo. 4.9.
- Nessun dato reale è stato letto: i numeri di questo documento sono teorici o sintetici.
- Formalizzazione Lean (§2.9): nessun `sorry` residuo; **non** formalizzati il Teo. 2.5(v), il Cor. 2.7, il Teo. 2.8
  (regola ottima), il Teo. 2.9(a)–(c), il Lemma 2.11 e i §3–§5. La libreria è stata compilata nel sandbox con Mathlib
  costruito dai sorgenti (la cache era bloccata dal proxy); la compilazione sul portatile dell'utente con la cache
  ufficiale non è stata provata da me.

## 8. La mappa (`backend/research/ceiling/`, `python -m research.ceiling map`)

**Cosa produce.** Per ogni simbolo × orizzonte ($1$ s, $10$ s, $1$ min, $10$ min, $1$ h, $4$ h, $1$ g) × famiglia (prezzo,
book, flusso dei trade, funding, sottostante esterno, tutte insieme): $\hat I$ con intervallo, $\hat c$, il tetto netto e un
verdetto contro l'obiettivo pessimistico (Oss. 5.7). Uscite: `report.md`, `map.csv` (una riga per cella, tutte le
colonne), `meta.json`; una riga nel registro dei trial (`research/registry.py`, `label=exploratory`, con il numero di
celle, l'hash della configurazione e dell'output). Il holdout (`crypto/holdout.py`) è controllato **prima** di qualunque
lettura; i dati registrati richiedono lo split congelato (`--rec-split`, C1 §6.3) e sono verificati su ogni record.

**Pipeline** (un solo passaggio sugli eventi, memoria costante):
1. *Sorgenti.* `bulk`: orizzonti $<1$ h dagli eventi USDⓈ-M (`bookTicker` + `trades`, finestra `--from/--to`; l'archivio ha il
   book solo fino a marzo 2024); orizzonti $\ge1$ h dai klines orari (con il volume *taker-buy*) e dai mesi di funding
   (finestra `--slow-from/--slow-to`, di default la stessa): così si hanno anni di storia agli orizzonti lenti. `rec`: tutti
   gli orizzonti dagli eventi registrati; `--underlying SYM` aggiunge il sottostante (registratore equity).
2. *Barre da 1 s* (`bars.py`): stato a fine barra (mid, imbalance, microprezzo, funding, premio, sottostante) propagato nei
   secondi silenziosi, mezzo spread e imbalance **mediati nel tempo** dentro la barra, flussi (volume taker per verso, numero di
   stampe). I giorni mancanti, i buchi del registratore e la **coda** dopo l'ultimo evento sono barre non usate (`gap`):
   un prezzo vecchio non diventa mai una barra valida. Gli orizzonti più lunghi si ottengono per aggregazione (allineati al
   giorno UTC).
3. *Osservazioni e etichetta* (`features.py`): $X_t$ usa solo barre $\le t$; l'etichetta è il rendimento della barra
   **successiva**, **standardizzato** da una volatilità causale (EWMA, emivita 20 barre). Perché: l'informazione sulla scala non
   si monetizza (Prop. 4.3) e, poiché $y\mapsto y/\sigma_t$ è una funzione determinista di $(y,X)$, i tetti di §4–§5 valgono
   per l'etichetta standardizzata; i costi entrano come $c/\sigma_t$ e l'esclusione per informazione non ne dipende.
   *Artefatto dichiarato*: dividere etichetta e feature per la stessa $\sigma_t$ crea una dipendenza spuria di qualche $10^{-3}$ nat
   (misurato: $0{,}005$–$0{,}007$ su serie i.i.d. senza informazione) che spinge $\hat I$ **verso l'alto**: è dal lato sicuro per
   escludere, e per questo non si dichiara "scoperta" nulla sulla base di $\hat I$ da solo.
   Famiglie (≤ 5 feature): *prezzo* ($z_0,z_1,z_2$, somma di quattro rendimenti, $\log\sigma$), *book* (imbalance a fine barra e
   medio, microprezzo, $\log$ mezzo spread, differenza), *flusso* (squilibrio del flusso firmato di tre barre, numero di stampe,
   volume relativo), *funding* (tasso, premio, variazione in 24 barre), *sottostante* (base, rendimento del sottostante e proprio,
   differenza; vale solo con quote fresche: più vecchie di 60 s sono scartate). Una colonna **mai osservata** da una sorgente
   non è una feature (niente book nei klines, niente premio nei flussi bulk); una famiglia senza la sua colonna caratteristica è
   `non disponibile` (trattino nel report), non riempita. `tutte` = le famiglie osservate in $\ge90\%$ delle barre utili (il
   sottostante, che c'è solo in seduta, resta fuori e lo dice: includerlo ridurrebbe i periodi coperti e sottostimerebbe il
   tetto giornaliero).
4. *Stima* (`cells.py`, §6.1): **KSG** sulle feature (proiezione lineare a 3 coordinate se sono di più, rifatta in ogni
   permutazione) dà il lato **alto** ($\hat I_{\rm hi}$ = massimo fra i limiti superiori in blocco e locale): serve a escludere.
   La **copula gaussiana** sulle feature complete (limite inferiore, cieca alla scala) con test di permutazione per traslazione
   dà il lato **basso** e il $p$-value: serve a "non escludere". Segnalazioni: `scale_only` (KSG vede informazione, la copula no:
   non monetizzabile, il verdetto non può essere NON-ESCL), `riduzione-sospetta` (la copula sulle feature complete supera il
   KSG proiettato: l'esclusione è ritirata).
5. *Costo* (`models/ceiling/costs.py`): commissione *taker* di `crypto/fees.json` (`null` ⇒ costo ignoto: nessun verdetto per
   costi) $+$ mezzo spread misurato dal book (stream) o stimato da OHLC (klines), **un verso**: l'esclusione più debole,
   valida per posizioni di andata e ritorno e per posizioni trascinate con segnali senza memoria (Prop. 5.6).
   **Portata dell'esclusione per costi**: senza altro, vale per le strategie che pagano il costo *taker*. Un'esecuzione passiva
   ha un costo diverso, $c_{\mathrm M}=f_{\mathrm M}-\delta-\mu(\delta,\tau)$ (§4.2), che si misura con un replay di C1/C2 (regola di
   fill rigida) e che può essere più basso (su SKLUSDT era quasi nullo). `--passive-cost-bps SYM=BPS` lo inserisce: si usa il
   minore dei due (`cost_mode` in `map.csv`) e allora l'esclusione vale anche per il market making; un valore $\le0$ è il regime della
   Prop. 4.11 (il vincolo è il flusso dei riempimenti, non il costo), il costo è azzerato, `passivo<=0` è segnalato e nessuna
   esclusione per costi può scattare.
6. *Verdetto* (`bounds.verdict`, §5): ESCLUSO se $n_{\rm periodi}\hat I_{\rm hi}<g^\dagger$ (informazione, senza modelli) oppure
   il tetto gaussiano del Cor. 5.4 con $\rho^2\le2\kappa_v\hat I_{\rm hi}$, $a=1$ è $<g^\dagger$ (costi, sotto H-G);
   NON ESCLUSO se il test rifiuta l'indipendenza e il tetto al limite inferiore della copula è $\ge g^\dagger$; altrimenti NON
   DETERMINABILE, con $\mathrm{MDE}=2{,}8\,\mathrm{se}$ in nat, la $\hat I$ richiesta al costo misurato ($\texttt{required\_information}$)
   e il fattore di dati in più ($n_{\rm needed}=n\,(\mathrm{MDE}/I_{\rm req})^2$) che porterebbe l'MDE a quel valore. I periodi
   al giorno sono quelli **realmente validi** della famiglia (non $86400/h$).

**Verificato (test `test_ceiling_map.py`, 22 test + 1 lento; dati sintetici nei formati reali).** Barre: pesi temporali, riporto dello stato
attraverso la mezzanotte, buchi, quote del sottostante scadute, funding come funzione a gradini (un tasso regolato a un istante
$\le$ fine barra è noto alla fine della barra). Nessun look-ahead (cambiare tutto dopo $t_0$ non cambia nessuna feature né $\sigma$
a $t\le t_0$; l'etichetta di $t_0$ è il futuro). Un book il cui imbalance predice il secondo successivo ($\rho=0{,}3$, informazione
$0{,}0472$) è rilevato (copula $p\le0{,}05$) e il limite superiore copre la verità ($\hat I_{\rm hi}\ge0{,}0472$; stima puntuale
$0{,}052$: l'artefatto); un segnale orario nei klines ($\rho=0{,}5$) dà NON-ESCL a commissione $1$ bp e `dati insufficienti` a $4$ h e
$1$ g (n = 546 e 91 osservazioni); controllo negativo di timing: nel mercato sintetico di C1 il flusso sposta il mid *nello stesso
secondo*, quindi la barra successiva non ha informazione e il verdetto non è mai NON-ESCL; un giorno assente è un buco, non prezzi
vecchi; la finestra che finisce nell'holdout (anche solo per i klines) è rifiutata prima di leggere qualsiasi file.

**Risorse (misurate su dati sintetici, sandbox 4 core).** 3 giorni $\times$ $\approx1{,}2$ M eventi (3,7 M eventi, 68 MB di zip),
4 orizzonti $\times$ 6 famiglie $=24$ celle: **109 s e 280 MB di RSS di picco** in un processo nuovo (la memoria non cresce con i
giorni: ogni raccoglitore tiene al più $4\,\texttt{max\_samples}$ righe). $\approx11\,\mu$s per evento nel passaggio in streaming e
$\approx3$ s per cella. Per un simbolo liquido (decine di milioni di eventi al giorno, **non misurato**) il passaggio costa
dell'ordine di 10 minuti per ogni 50 M di eventi. Disco: la cache di `bulk` ($\approx18$ byte compressi per evento nei dati sintetici;
i reali non sono stati misurati) e basta: la mappa non scrive file di lavoro.

**Non verificato / limiti.** (a) Nessun dato reale è stato letto. (b) L'archivio bulk non è raggiungibile dal sandbox: il formato
dei CSV `bookTicker`/`trades`/`fundingRate`/klines è quello già assunto da `crypto/` (non verificato sui documenti ufficiali);
il taker-buy dei klines (colonne 10–11) è dal formato storico dei klines Binance, **non** riletto. (c) I periodi non
sono sovrapposti e allineati al giorno UTC; i giorni di borsa chiusa per il sottostante hanno meno periodi utili (corretto
nei conteggi, non nel calendario). (d) Esclusione per costi: forma gaussiana H-G e $\kappa_v=1$ per default (rendimenti con
code pesanti richiedono $\kappa_v>1$: `--kappa-v`). (e) Ogni cella è una prova esplorativa: nessuna correzione per
molteplicità sulle celle NON-ESCL. (f) La latenza non è nel tetto.
