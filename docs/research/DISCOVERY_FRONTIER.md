# La frontiera di scopribilità: quanto vale un edge per chi deve prima trovarlo, dimostrarlo e trasferirlo

Stato: ricerca (teoria, formalizzazione, verifiche numeriche su dati sintetici con verità nota, specifiche di test per i
dati). Nessun ordine reale, nessuna chiave, nessuna API privata. **Nessun risultato empirico**: i test di §8 li esegue
un altro modello. Prosegue `docs/research/CEILING_THEORY.md` (citato "CT Teo. x").
Codice: `backend/models/frontier/` (matematica pura), test `backend/tests/test_frontier_*.py`, Lean
`research/lean/Ceiling/Ceiling/Discovery.lean`, tabelle e calibrazioni `docs/research/frontier/`.

**Domanda.** Il teorema del tetto (CT) dice quanto può crescere chi *conosce* la legge congiunta di segnale e
rendimento. Chi cerca un edge non la conosce: ha $T$ giorni di dati, $N$ attività dipendenti, $K$ candidati provati,
costi, un edge che può dissolversi, e può eseguire solo su uno strumento diverso da quello dove il segnale si vede.
Quanto resta?

**Risposta in una riga.** La valuta è una sola: il log-capitale dell'oracolo senza attriti *è* il log-rapporto di
verosimiglianza $\ell$ contro "nessun edge". Con $G=E\ell$ (informazione di vita dell'edge):
(1) nessuna strategia cresce in media più dell'**informazione apprendibile** $D=G-I(\theta;\text{dati})$, e nessun
test ha errori sotto $\tfrac12e^{-D}$ (Teo. 2.1, 2.3: stessa $D$);
(2) con $K$ candidati ortogonali, $D\approx E(\ell-\log K)^+$: un'**opzione call sull'evidenza con strike $\log K$**
(Teo. 3.1), nulla sotto $G\approx\log K$ per evidenza diffusa;
(3) con un costo per scommessa pari alla frazione $\kappa$ dell'edge lordo, chi impara non scambia finché l'evidenza non
ha percorso $a_K=\log K+\operatorname{logit}\kappa-\operatorname{logit}p_0$ nat, paga una "retta" in forma chiusa e
scambia un edge inesistente con probabilità $\le$ (odds a priori)/(odds di soglia), **qualunque sia $K$** (Teo. 4.2–4.5);
(4) un edge che porta in tutta la sua vita meno di $a_K$ nat rende al più la frazione $e^{-(a_K-G)^2/4G}$ dell'oracolo
(Cor. 5.3);
(5) su uno strumento diverso da quello del segnale arriva solo la parte dell'edge che riguarda il fattore comune:
$\eta^2_B=\rho^2\eta^2_F$; il carry non si trasferisce, e la base che converge cambia segno all'edge (§7).

## 0. Legenda, scelte, notazione, mappa

**Etichette** (le stesse di CT).
- **DIMOSTRATO**: dimostrazione completa in questo documento.
- **DIMOSTRATO IN LEAN**: in più verificato dal kernel di Lean 4 (file e nome in §10).
- **DERIVATO FORMALMENTE**: calcolo corretto con un passaggio non rigoroso dichiarato, oppure risultato classico usato
  senza averne ricontrollato la fonte.
- **VERIFICATO NUMERICAMENTE**: controllato dai test indicati (seed fissi); nessuna dimostrazione.
- **CONGETTURA**: plausibile, né dimostrato né verificato.

**Problemi scelti e perché.** Dei quattro problemi aperti tratto il 2 (tetto statistico di scopribilità: §2, §3, §6),
il 3 nella forma "quanto si estrae da un edge mentre lo si impara, e se intanto si dissolve" (§4, §5) e il 4
(trasferibilità: §7), come tre pezzi della stessa catena *trovare → imparare → trasferire*. Motivo: i fatti empirici del
progetto (market making negativo, undici backtest di rumore, un solo effetto positivo che è quasi tutto carry su uno
strumento non accessibile) dicono che il vincolo che morde non è il tetto economico di CT ma ciò che sta prima e dopo:
la scopribilità e l'eseguibilità. Il problema 1 (classe dei segnali che sfuggono al tetto) non è trattato in sé;
l'Esempio 3.4 ne dà il lato statistico: l'evidenza che arriva "a grumi" (segnali rari e forti) sfugge anche alla
penalità di molteplicità, non solo al costo (CT Cor. 5.5).

**Notazione.** Logaritmi naturali (nat). $D(p\Vert q)$ divergenza di Kullback–Leibler, $\mathrm{TV}$ variazione
totale, $d(a\Vert b)=a\log\frac ab+(1-a)\log\frac{1-a}{1-b}$ divergenza binaria, $H$ entropia, $I$ informazione
mutua, $u^+=\max(u,0)$, $u^-=\max(-u,0)$, $\phi,\Phi$ densità e ripartizione normali standard,
$z_p=\Phi^{-1}(p)$, $\operatorname{logit}p=\log\frac p{1-p}$, $\eta^2(Y\mid X)=\operatorname{Var}(E[Y\mid X])/\operatorname{Var}(Y)$
rapporto di correlazione. In §4–§5 $\sigma$ è una volatilità e la funzione logistica è scritta
$\operatorname{logit}^{-1}$.

**Mappa.** §1 ricognizione. §2 crescita $\le$ evidenza; test. §3 un edge vero fra $K$ candidati. §4 chi impara pagando
un costo per scommessa. §5 edge che si dissolvono. §6 l'edge minimo dimostrabile ($T$, $N$, $K$, dipendenza); confronto
con il deflated Sharpe e con la legge di Grinold. §7 trasferibilità. §8 ponte verso i dati: previsioni e specifiche di
test. §9 auto-verifica avversaria. §10 Lean. §11 cosa non è verificato. §12 sintesi.

## 1. Ricognizione: cosa esiste già

Fonti raggiungibili dal sandbox in questa sessione: arXiv (pagine dei riassunti), il sito di D. H. Bailey (PDF del
deflated Sharpe), la pagina personale di M. Forde; bis.org è rifiutato dal proxy. "Letto" = passaggi controllati di
persona sul testo; "riassunto letto" = solo l'abstract di arXiv.

| Fonte | Stato della verifica | Cosa uso |
|---|---|---|
| Bailey, López de Prado, *The Deflated Sharpe Ratio: correcting for selection bias, backtest overfitting and non-normality*, J. Portfolio Management 40 (2014) | **Letto** (PDF degli autori): eq. (1) e Appendice 1, eq. (5)–(6): $E[\max_N]\approx E[\widehat{SR}]+\sqrt{V[\widehat{SR}]}\,\big((1-\gamma)\Phi^{-1}(1-\tfrac1N)+\gamma\Phi^{-1}(1-\tfrac1{Ne})\big)$, $\gamma$ di Eulero–Mascheroni; il DSR è "un PSR in cui la soglia di rifiuto è aggiustata per la molteplicità delle prove"; l'Appendice 3 tratta le prove non indipendenti. La formula del PSR con asimmetria e curtosi è illeggibile nell'estrazione del testo e **non è usata** | benchmark del DSR (§6.2, `evidence.expected_max_null_sharpe`) |
| Grünwald, de Heide, Koolen, *Safe testing*; arXiv:1906.07801. Shafer, *The language of betting as a strategy for statistical and scientific communication*; arXiv:1903.06991. Ramdas, Grünwald, Vovk, Shafer, *Game-theoretic statistics and safe anytime-valid inference*; arXiv:2210.01948 | **Riassunti letti**: e-value, ottimalità del tasso di crescita (GRO), "gli e-value GRO hanno la forma di fattori di Bayes"; interpretazione del rapporto di verosimiglianza come scommessa; una martingala di test è "il processo di ricchezza di un giocatore in un gioco di scommesse" | il Teo. 2.1 è **noto** in questa letteratura; qui è ri-dimostrato |
| Kelly (1956); Breiman (1961); Cover, Thomas; Barron, Cover (1988) | **Non letti** (come in CT §1) | ri-dimostrati (Teo. 2.1) |
| Ville (1939); Wald (1945, SPRT); Shiryaev (test sequenziale della deriva di un moto browniano) | **Non letti**. Risultati classici: disuguaglianza di Ville, limite $\alpha\le1/A$ del SPRT, diffusione a posteriori per due ipotesi | il Teo. 4.4 è la loro forma con soglia fissata dai costi; dimostrato qui |
| Bretagnolle, Huber (1979); Tsybakov, *Introduction to nonparametric estimation* (Lemma 2.6) | **Non letti** | la disuguaglianza è dimostrata qui e in Lean |
| Ingster (1997); Donoho, Jin, *Higher criticism for detecting sparse heterogeneous mixtures*, Ann. Statist. 32 (2004); arXiv:math/0410072 | **Riassunto letto** (Donoho–Jin). La soglia di rilevazione $\mu=\sqrt{2\log n}$ per un solo ago fra $n$ è citata **a memoria**, non riletta sul testo | la soglia $G=\log K$ del Cor. 3.2 è di tipo noto |
| Reeves, Xu, Zadik, *The all-or-nothing phenomenon in sparse linear regression*; arXiv:1903.05046. Niles-Weed, Zadik, *The all-or-nothing phenomenon in sparse tensor PCA*; arXiv:2007.11138 | **Riassunti letti**: transizione "tutto o niente" a una soglia critica di SNR | analogia con il Cor. 3.3 (limite $K\to\infty$) |
| Guo, Shamai, Verdú, *Mutual information and minimum mean-square error in Gaussian channels*; arXiv:cs/0412108. Duncan (1970) | **Riassunto letto** (GSV): $dI/d\mathrm{snr}=\tfrac12\mathrm{mmse}$. Duncan **non letto** | l'Oss. 4.7 è il teorema di Duncan letto come crescita |
| Cover (1991, portafogli universali); Vovk (algoritmo aggregante) | **Non letti**. Il rimpianto $\log K$ della mistura è classico | limite inferiore del Teo. 3.1 |
| Forde, *Optimal trade execution with unknown drift* (nota dell'autore, 20 ottobre 2025) | **Letto**: §1, §3 (problema di Merton in modello di Bachelier con deriva ignota e a priori gaussiano: $\varphi^*=\hat\mu_t/(\alpha\sigma^2)$; Oss. 3.1: utilità logaritmica; Oss. 3.2: "si potrebbe sostenere che non si dovrebbe scambiare prima di aver rifiutato $\mu=0$"; §3.1: larghezza al primo ordine della regione di non-scambio con piccoli costi proporzionali, $\propto\varepsilon^{1/3}$). Cita [BGP19] e [Driss22] (**non letti**) | modello diverso dal §4 (costo sulle *variazioni* di posizione, a priori gaussiano, asintotica); contesto |
| Grinold (1989); Grinold, Kahn; Clarke, de Silva, Thorley (2002, *transfer coefficient*); Buckle (2004, ampiezza con scommesse correlate) | **Non letti**; enunciati a memoria | la Prop. 6.3 li ri-deriva in unità d'informazione |
| Harvey, Liu, *Backtesting* (2014) | **Non letto**; citato da Bailey–López de Prado come soglia alternativa | contesto del Cor. 3.3 |
| He, Manela, Ross, von Wachter, *Fundamentals of perpetual futures*; arXiv:2212.06888. Angeris, Chitra, Evans, Lorig, *A primer on perpetuals*; arXiv:2209.03307 | **Riassunti letti**: i perpetual "non hanno garanzia di convergere allo spot"; il funding è proporzionale allo scarto; prezzi di non arbitraggio e limiti con costi | contesto di §7 |
| Schmeling, Schrimpf, Todorov, *Crypto carry* (BIS WP 1087) | **Non raggiungibile**; nessun contenuto usato | — |
| Anantharam, Gohari, Kamath, Nair, *On maximal correlation, hypercontractivity, and the data processing inequality studied by Erkip and Cover*; arXiv:1304.6133 | **Riassunto letto**: controesempio a una disuguaglianza di elaborazione dei dati con costante $\rho_m^2$ | motivo per cui §7 è enunciato per $\eta^2$ e non per l'informazione mutua |

Ricerche fatte (motore di ricerca, tre interrogazioni: Kelly bayesiano con deriva ignota e costi; crescita, ipotesi
multiple e soglia di rilevazione; funding dei perpetual e rendimenti spot): nessun lavoro trovato con le forme chiuse di
§4 né con la lettura "call sull'evidenza" di §3. **L'assenza di risultati non è una prova di novità.**

### 1.1 Cosa è noto e cosa (forse) è nuovo — dichiarazione

**Noto** (qui ri-dimostrato): (a) la crescita in più di qualunque scommettitore è limitata dalla divergenza di
Kullback–Leibler, e la ricchezza di chi scommette contro un'ipotesi nulla è una misura d'evidenza (Kelly, Barron–Cover;
e-value: Teo. 2.1); (b) i limiti inferiori di Le Cam / Pinsker / Bretagnolle–Huber per i test (Teo. 2.3); (c) la mistura
uniforme su $K$ esperti perde al più $\log K$ (Teo. 3.1(i)); (d) la soglia di rilevazione di un ago fra $K$ in rumore
gaussiano e i fenomeni "tutto o niente" (Cor. 3.2–3.3: tipo di risultato noto); (e) la diffusione a posteriori per due
ipotesi sulla deriva e i limiti del SPRT (Teo. 4.4); (f) informazione mutua = errore quadratico causale (Duncan; Oss.
4.7); (g) il deflated Sharpe e l'aspettazione del massimo di $K$ nulli; (h) la legge fondamentale e le sue correzioni per
scommesse correlate e vincoli (Prop. 6.3); (i) il funding lega perpetual e spot senza garantire la convergenza.

**Non trovato nella letteratura consultata** (con la riserva sopra): (i) il Teo. 3.1(ii)–(iii) con costanti
esplicite, cioè $D\approx E(\ell-\log K)^+$, e l'Esempio 3.4 (la penalità di molteplicità si paga per grumo d'evidenza,
$q\log K$, non per nat); (ii) le forme chiuse del §4 per chi impara con un costo per scommessa: zona morta, retta
$C_1$, perdita da falsa scoperta $L_0$ (Teo. 4.3), e il Teo. 4.5 (con $K$ candidati la soglia è
$\log K+\operatorname{logit}\kappa-\operatorname{logit}p_0$ e il numero atteso di falsi candidati scambiati non dipende
da $K$: Bonferroni emerge dalla regola di crescita ottima); (iii) il Teo. 5.1 e il Cor. 5.3 (edge che muoiono prima di
essere imparati); (iv) il cancello a priori del §6.5 e la decomposizione quantitativa del §7. Sono risultati
**elementari** (Jensen condizionato, funzioni di Green di un moto browniano con deriva, arresto opzionale, legge della
varianza totale): il contributo è la sintesi in un'unica valuta e la forma operativa.

## 2. La crescita è limitata dall'evidenza

### 2.1 Modello

$(\Omega,\mathcal F)$ contiene **tutti** i dati dello studio (prezzi e segnali sull'intero periodo). Una *strategia*
produce una ricchezza finale $S\ge0$; $S^{\rm b}>0$ è la ricchezza del portafoglio di riferimento e
$R:=S/S^{\rm b}$ il **rapporto di ricchezza**.

**Ipotesi nulla (N).** $P_0$ è una legge su $\Omega$ sotto la quale $E_0[R]\le1$ per ogni strategia ammissibile, costi
inclusi. In parole: sotto $P_0$ il riferimento è il portafoglio numerario (di crescita ottima) e nessuna strategia ha
ricchezza relativa attesa maggiore di uno. Esempi: (a) corsa dei cavalli con quote eque rispetto a $P_0$, riferimento
= cassa; (b) prezzi che sono $P_0$-martingale in unità del riferimento, strategie autofinanzianti a ricchezza non
negativa: la ricchezza relativa è una supermartingala non negativa, i costi la abbassano soltanto, e (N) vale a ogni
tempo d'arresto. Il caso in cui il riferimento è il buy-and-hold è nell'Oss. 2.2.

**Candidati.** $(P_\theta)_{\theta\in\Theta}$ sono le leggi "l'edge $\theta$ è vero", $\pi$ un a priori su $\Theta$,
$M:=\int P_\theta\,\pi(d\theta)$ la mistura. $G_\theta:=D(P_\theta\Vert P_0)$ è l'**informazione di vita** dell'edge
$\theta$ e $\bar G:=\int G_\theta\,\pi(d\theta)$.

**Teorema 2.1 (crescita $\le$ evidenza; DIMOSTRATO IN LEAN per $\Omega,\Theta$ finiti; noto, §1.1(a)).**
(a) Per ogni legge $P$ e ogni strategia ammissibile, $E_P\log R\le D(P\Vert P_0)$, con uguaglianza se e solo se
$R=dP/dP_0$ $P$-q.c.
(b) $\int\pi(d\theta)\,E_\theta\log R=E_M\log R\le D:=D(M\Vert P_0)$, e vale l'identità di compensazione
$$\bar G\;=\;D\;+\;I(\theta;\omega),\qquad I(\theta;\omega)=\int\pi(d\theta)\,D(P_\theta\Vert M)\ \le\ H(\pi).$$
(c) Per ogni strategia esiste $\theta$ nel supporto di $\pi$ con $E_\theta\log R\le D$: nessuna strategia
**garantisce** più di $D$ su tutti i candidati.
(d) Se $dM/dP_0$ è il rapporto di ricchezza di una strategia (mercato completo: corsa dei cavalli a quote eque; il
modello del §4 senza costi), la strategia di Bayes realizza $D$.

*Dimostrazione.* (a) Se $P\not\ll P_0$ il secondo membro è $+\infty$. Altrimenti sia $Z=dP/dP_0$. Per Jensen
$$E_P\log R=E_P\log\frac RZ+E_P\log Z\ \le\ \log E_P\Big[\frac RZ\Big]+D(P\Vert P_0),\qquad
E_P\Big[\frac RZ\Big]=E_0\big[R\,\mathbf 1_{Z>0}\big]\le E_0[R]\le1 .$$
L'uguaglianza richiede $R/Z$ costante $P$-q.c. e la costante uguale a $1$. (b) $P\mapsto E_P\log R$ è lineare in
$P$, quindi il primo membro è $E_M\log R$, e si applica (a) con $P=M$. Per l'identità si integra
$\log\frac{dP_\theta}{dP_0}=\log\frac{dP_\theta}{dM}+\log\frac{dM}{dP_0}$ rispetto a $P_\theta$ e poi a $\pi$;
$\int\pi\,D(P_\theta\Vert M)$ è l'informazione mutua fra l'indice e i dati, che non supera l'entropia dell'indice.
(c) Una media $\le D$ ha un termine $\le D$. (d) Caso di uguaglianza di (a) con $P=M$. $\square$

**Lettura.** In un mercato completo l'oracolo che conosce $\theta$ ha $R=dP_\theta/dP_0$: *il suo log-capitale è il
log-rapporto di verosimiglianza* $\ell_\theta$, e la sua crescita attesa è $G_\theta$. Chi non conosce $\theta$
ottiene al più $D$, l'**informazione apprendibile**. La differenza $I(\theta;\omega)$ è evidenza che i dati
contengono ma che serve a identificare *quale* candidato è vero: non diventa crescita. Tutto il resto del documento
calcola $D$ (e la sua versione con costi) in modelli concreti.

**Osservazione 2.2 (quale riferimento: il buy-and-hold non è il numerario; DIMOSTRATO, esempio).** Se il prezzo è una
martingala con volatilità $\sigma$ per periodo, il numerario è la **cassa**, non il buy-and-hold: quest'ultimo perde
$\approx\sigma^2/2$ per periodo in crescita logaritmica. Allora il rapporto (metà in cassa)/(buy-and-hold) ha
$E_0[R]>1$ e cresce di $\approx\tfrac38\sigma^2$ per periodo **senza alcuna informazione**: con $\sigma_d=5{,}7\,\%$
(mediana 2024 dei perpetual, §6.4) sono $0{,}12\,\%$ al giorno, $0{,}44$ nat l'anno. Esempio a due punti
($r=\pm6\,\%$ con probabilità $\tfrac12$): $E_0\big[\tfrac{1+r/2}{1+r}\big]=1{,}0018$
(`test_counterexample_cash_beats_buy_and_hold_without_information`). Conseguenza per la metrica del progetto ("edge
netto contro il buy-and-hold"): perché il Teo. 2.1 si applichi, l'eccesso va misurato come **conto di sovrapposizione**
$R=1+\sum_ta_tr_t-\text{costi}$, dove $a_t$ è la posizione *attiva* (scarto dal riferimento) decisa prima di $r_t$:
sotto la nulla "gli $r_t$ sono differenze di martingala" si ha $E_0R\le1$. Altrimenti una parte dell'"edge" misurato è
riduzione di varianza, che non richiede informazione e non è ciò che si cerca.

### 2.2 Nessun test batte l'evidenza

**Teorema 2.3 (DIMOSTRATO IN LEAN per $\Omega$ finito; noto, §1.1(b)).** Sia $A$ una qualunque regione di rifiuto
della nulla, $\alpha=P_0(A)$ l'errore di prima specie e $\beta=M(A^c)$ quello di seconda specie mediato sull'a priori.
Allora:
(a) $\alpha+\beta\ \ge\ 1-\mathrm{TV}(M,P_0)$;
(b) $\alpha+\beta\ \ge\ 1-\sqrt{D/2}\ $ (Pinsker) e $\ \alpha+\beta\ \ge\ \tfrac12e^{-D}$ (Bretagnolle–Huber);
(c) $d(1-\beta\,\Vert\,\alpha)\le D$, quindi $(1-\beta)\log\frac1\alpha\le D+\log2$.

*Dimostrazione.* (a) $P_0(A)+M(A^c)=1-(M(A)-P_0(A))\ge1-\mathrm{TV}$. (b) La prima è Pinsker
($\mathrm{TV}\le\sqrt{D/2}$, dimostrata in `Ceiling/Pinsker.lean`). Per la seconda sia
$\mathrm{BC}=\int\sqrt{dM\,dP_0}$. Jensen:
$\mathrm{BC}=E_M\sqrt{dP_0/dM}\ge\exp\big(\tfrac12E_M\log\tfrac{dP_0}{dM}\big)=e^{-D/2}$. Cauchy–Schwarz con
$\sqrt{dM\,dP_0}=\sqrt{\min}\sqrt{\max}$:
$\mathrm{BC}^2\le\int\min(dM,dP_0)\int\max(dM,dP_0)=(1-\mathrm{TV})(1+\mathrm{TV})\le2(1-\mathrm{TV})$. Quindi
$1-\mathrm{TV}\ge\tfrac12\mathrm{BC}^2\ge\tfrac12e^{-D}$. (c) Disuguaglianza log-somma sulle due celle $A$, $A^c$
(elaborazione dei dati): $D(M\Vert P_0)\ge d(M(A)\Vert P_0(A))$; poi
$d(a\Vert b)=a\log\frac1b+(1-a)\log\frac1{1-b}-h(a)\ge a\log\frac1b-\log2$ ($h$ entropia binaria). $\square$

La forma (b) di Bretagnolle–Huber non è decorativa: per $D\ge2$ quella di Pinsker è vuota. La forma (c) dice quanta
evidenza serve a un test: per $(\alpha,\beta)=(5\,\%,20\,\%)$ servono $D\ge1{,}91$ nat, per $(1\,\%,20\,\%)$ $3{,}19$,
per $(0{,}1\,\%,20\,\%)$ $5{,}03$, **qualunque** sia il modello (`evidence.evidence_needed`); nel caso gaussiano la
frontiera esatta è più alta (Prop. 6.1).

**Corollario 2.4 (frontiera di scopribilità; DIMOSTRATO IN LEAN nella forma finita, `discovery_frontier`).** Lo stesso
numero $D=D(M\Vert P_0)$ (i) limita la crescita media di ogni strategia, costi inclusi, e ciò che una strategia può
garantire su tutti i candidati; (ii) limita dal basso gli errori di ogni test dell'esistenza di un edge; (iii) è
l'informazione dell'oracolo meno quella d'identificazione. Una famiglia di candidati cade quindi in una di tre regioni:

| Regione | Condizione | Significato |
|---|---|---|
| dimostrabile e sfruttabile | $D\ge d(1-\beta\Vert\alpha)$ (nel caso gaussiano $D\ge\tfrac12(z_{1-\alpha}+z_{1-\beta})^2$) | esiste un test con quegli errori, e chi impara può crescere fino a $D$ |
| sfruttabile in media, non dimostrabile | $0<D<d(1-\beta\Vert\alpha)$ | chi impara ha crescita attesa positiva ma $\le D$ nat **in tutto il periodo**; nessun test raggiunge $(\alpha,\beta)$ |
| esiste ma non è né dimostrabile né sfruttabile | $\bar G>0$, $D\approx0$ | un oracolo guadagnerebbe $\bar G$; tutta l'evidenza va nell'identificazione ($I(\theta;\omega)\approx\bar G$) |

La seconda riga risponde alla domanda "esistono edge che non sono dimostrabili con i dati disponibili?": sì, e sono
**piccoli nella stessa valuta**: se in $T$ giorni un edge non è dimostrabile, in quei $T$ giorni nemmeno l'oracolo a
piena leva di Kelly ha guadagnato in media più di qualche nat (un fattore $\lesssim20$–$50$ sul capitale, una volta
sola). Dimostrabilità e profitto non sono due domande: sono la stessa grandezza letta da due lati.

## 3. Un edge vero fra $K$ candidati

### 3.1 Modello

$P_0$ è la nulla; $P_1,\dots,P_K$ i candidati, a priori uniforme; $L_k:=dP_k/dP_0$; $J$ l'indice vero. Chiamiamo
$\ell:=\log L_J$, sotto $P_J$ e con $J$ uniforme, il **log-capitale dell'oracolo**; $G:=E\ell=\frac1K\sum_kG_k$.

- **(O) ortogonalità**: $E_j[L_k\mid L_j]=1$ per ogni $k\ne j$.
- **(PM) modello prodotto**: $\Omega=\prod_k\Omega_k$, $P_0=\bigotimes_kQ_k$, e $P_j$ sostituisce il solo fattore
  $Q_j$ con $Q_j'\ll Q_j$; allora $L_j$ dipende solo da $\omega_j$ e (PM) $\Rightarrow$ (O). È il caso di $K$ regole
  candidate i cui P&L sono indipendenti sotto la nulla.

**Teorema 3.1 (l'informazione apprendibile è una call sull'evidenza; (i) DIMOSTRATO IN LEAN; (ii) DIMOSTRATO, nucleo
in Lean; (iii) DIMOSTRATO).**
(i) Sempre: $D\ \ge\ (G-\log K)^+$.
(ii) Sotto (O):
$$D\ \le\ E\log\!\big(1-\tfrac1K+e^{\,\ell-\log K}\big)\ \le\ E(\ell-\log K)^+ + E\,e^{-\lvert\ell-\log K\rvert},\qquad
D\ \le\ \log\!\Big(1+\frac{E\,e^{\ell}-1}{K}\Big).$$
(iii) Sotto (PM), con $A_j:=\frac1K\sum_{k\ne j}L_k$:
$\ D\ \ge\ E(\ell-\log K)^+-\frac1K\sum_jE_0\big(\log A_j\big)^-$.

*Dimostrazione.* $D=E_M\log\frac{dM}{dP_0}=\frac1K\sum_jE_j\log\big(\frac1K\sum_kL_k\big)$.
(i) $\frac1K\sum_kL_k\ge L_j/K$ dà $D\ge\frac1K\sum_j(G_j-\log K)$; e $D\ge0$.
(ii) Per Jensen condizionato a $L_j$ (il logaritmo è concavo) e (O):
$$E_j\log\Big(\frac{L_j}K+\frac1K\sum_{k\ne j}L_k\Big)\le E_j\log\Big(\frac{L_j}K+\frac1KE_j\Big[\sum_{k\ne j}L_k\,\Big|\,L_j\Big]\Big)
=E_j\log\Big(\frac{L_j}K+\frac{K-1}K\Big).$$
Poi $\log(1-\frac1K+e^x)\le\log(1+e^x)=x^++\log(1+e^{-\lvert x\rvert})\le x^++e^{-\lvert x\rvert}$. Per il limite del
secondo momento: $D\le\log E_M\frac{dM}{dP_0}=\log E_0\big[(\frac1K\sum_kL_k)^2\big]$ (Jensen), con
$E_0[L_jL_k]=E_j[L_k]=1$ per $k\ne j$ (per (O)) e $E_0[L_j^2]=E_j[L_j]=E_je^{\ell_j}$.
(iii) Sotto (PM) e sotto $P_j$ il vettore $(L_k)_{k\ne j}$ ha la sua legge sotto $P_0$ ed è indipendente da $L_j$;
$\log(\frac{L_j}K+A_j)\ge\max(\ell_j-\log K,\log A_j)\ge(\ell_j-\log K)^+-(\log A_j)^-$. $\square$

**Lettura.** A meno di un termine $\le1$ nat, $D$ è il valore atteso di una **call sul log-capitale dell'oracolo con
strike $\log K$**: conta solo l'evidenza *in eccesso* di $\log K$. Per Jensen $E(\ell-\log K)^+\ge(G-\log K)^+$:
a parità d'informazione media $G$, l'evidenza più dispersa vale di più (Esempio 3.4).

**Corollario 3.2 (ago gaussiano; DIMOSTRATO; soglia di tipo noto, §1.1(d)).** Sia $L_k=\exp(aZ_k-a^2/2)$ con
$Z_k$ i.i.d. $N(0,1)$ sotto $P_0$ e $Z_j\sim N(a,1)$ sotto $P_j$ (per esempio $K$ regole con P&L indipendenti, una sola
con Sharpe per periodo $s$ su $T$ periodi: $a^2=Ts^2$). Allora $G=a^2/2$, $\ell\sim N(G,2G)$ e, con $\lambda=\log K$,
$\Delta=G-\lambda$:
$$D\le\Delta^++\Big(1+\sqrt{G/\pi}\Big)e^{-\Delta^2/(4G)}\quad(G\ge\lambda/3),\qquad
D\le e^{2G-\lambda}+\Big(\tfrac12+\sqrt{G/\pi}\Big)e^{-\Delta^2/(4G)}\quad(G<\lambda/3),$$
e sempre $D\le\log\big(1+(e^{2G}-1)/K\big)$.
*Dimostrazione.* $X:=\ell-\lambda\sim N(\Delta,s^2)$, $s^2=2G$. (1) $EX^+=\Delta^++\big[s\phi(\Delta/s)-\lvert\Delta\rvert\Phi(-\lvert\Delta\rvert/s)\big]
\le\Delta^++\frac s{\sqrt{2\pi}}e^{-\Delta^2/(2s^2)}=\Delta^++\sqrt{G/\pi}\,e^{-\Delta^2/(4G)}$.
(2) $Ee^{-\lvert X\rvert}=e^{G-\Delta}\Phi\big(\tfrac{\Delta-2G}s\big)+e^{G+\Delta}\Phi\big(-\tfrac{\Delta+2G}s\big)$
(completamento del quadrato). Con $\Phi(-t)\le\frac12e^{-t^2/2}$ per $t\ge0$: il primo termine ha $2G-\Delta=G+\lambda>0$
e vale $\le\frac12\exp(G-\Delta-\frac{(\Delta-2G)^2}{4G})=\frac12e^{-\Delta^2/(4G)}$; il secondo, se
$\Delta+2G\ge0$ (cioè $G\ge\lambda/3$), vale $\le\frac12e^{-\Delta^2/(4G)}$, altrimenti $\le e^{G+\Delta}=e^{2G-\lambda}$.
(3) Teo. 3.1(ii) con $Ee^\ell=e^{2G}$. $\square$

**Corollario 3.3 (transizione di fase e deflazione dello Sharpe; DIMOSTRATO).** Nel modello del Cor. 3.2 con
$G=r\log K$ e $K\to\infty$: $D\to0$ se $r<1$, e $D/G\to1-1/r$ se $r>1$. In unità di Sharpe: chi deve trovare l'ago
cresce come un oracolo su un edge con
$$SR_{\rm eff}^2\;=\;\Big(SR^2-\frac{2\log K}{T}\Big)^+\qquad(\text{a meno di }O(1+\sqrt G)\text{ nat sull'intero periodo}),$$
e sotto $SR^*=\sqrt{2\log K/T}$ non resta nulla. Con $T=5$ anni: $SR^*=0{,}96$ ($K=10$), $1{,}36$ ($K=100$),
$1{,}66$ ($K=1000$), annualizzati (`evidence.deflated_sharpe_sq`).
*Dim.* Per $r>1$: $(G-\lambda)/G=1-1/r$ e il resto del Cor. 3.2 diviso $G$ tende a zero. Per $\frac13\le r<1$:
$D\le(1+\sqrt{G/\pi})K^{-(1-r)^2/(4r)}\to0$; per $r<\frac13$: $D\le K^{2r-1}+(\frac12+\sqrt{G/\pi})K^{-(1-r)^2/(4r)}\to0$. $\square$
È la deflazione del *vero* Sharpe dell'ago (ciò che resta a chi impara), non di un massimo osservato; il confronto con
il deflated Sharpe è in §6.2.

*Verifica numerica (VERIFICATO NUMERICAMENTE, `test_frontier_needle.py`; `docs/research/frontier/tables.txt` T1–T2).*
$D$ esatto per Monte Carlo (variabile di controllo; errore standard in ultima cifra), limite inferiore, integrale del
Teo. 3.1(ii), limite chiuso del Cor. 3.2:

| $K$ | $G/\log K$ | $G$ | $(G-\log K)^+$ | $D$ esatto | integrale (ii) | limite chiuso |
|---|---|---|---|---|---|---|
| 100 | 0,5 | 2,30 | 0 | 0,202 | 0,316 | 0,688 |
| 100 | 1,0 | 4,61 | 0 | 1,134 | 1,401 | 2,211 |
| 100 | 2,0 | 9,21 | 4,605 | 4,775 | 5,000 | 6,130 |
| 10 000 | 0,5 | 4,61 | 0 | 0,101 | 0,161 | 0,693 |
| 10 000 | 1,0 | 9,21 | 0 | 1,557 | 1,857 | 2,712 |
| 10 000 | 2,0 | 18,42 | 9,210 | 9,272 | 9,417 | 10,292 |

La quota apprendibile $D/G$ a $G=\tfrac12\log K$ è al più $0{,}30$ ($K=10^2$), $0{,}15$ ($10^4$), $0{,}03$ ($10^8$),
$0{,}002$ ($10^{16}$): la transizione si affila lentamente (correzioni $\log\log$), quindi a $K$ realistici
($10$–$10^3$) c'è una fascia critica larga attorno a $\log K$ in cui $D$ è dell'ordine di $1$ nat.

**Esempio 3.4 (lotteria: l'evidenza a grumi paga $q\log K$, non $\log K$; DIMOSTRATO, calcolo finito esatto).** $K$
eventi indipendenti, ciascuno di probabilità $q_0$ sotto la nulla; sotto $P_j$ l'evento $j$ ha probabilità $q$. Il
log-capitale dell'oracolo vale il **grumo** $\log(q/q_0)$ con probabilità $q$ e $\log\frac{1-q}{1-q_0}\approx0$
altrimenti. Se il grumo è $\gg\log K$, la call vale $q(\text{grumo}-\log K)$ e per il Teo. 3.1(ii)–(iii)
$D\approx G-q\log K$. Con $K=1000$ (`needle.lottery`, tabella T3):

| $q$ | grumo | $G$ | $D$ esatto | $(G-\log K)^+$ | call $-$ resto (iii) | $G-D$ | $q\log K$ |
|---|---|---|---|---|---|---|---|
| 0,02 | 40 | 0,780 | 0,642 | 0 | 0,641 | 0,138 | 0,138 |
| 0,05 | 40 | 1,951 | 1,606 | 0 | 1,602 | 0,345 | 0,345 |
| 0,20 | 40 | 7,822 | 6,440 | 0,914 | 6,394 | 1,382 | 1,382 |
| 0,05 | $\log100$ | 0,182 | 0,002 | 0 | 0 | 0,180 | — |

Un edge con $G=1{,}95<\log K=6{,}9$ è quasi tutto apprendibile (82 %) se la sua evidenza arriva in un solo evento
decisivo; la stessa informazione media in grumi più piccoli di $\log K$ (ultima riga) non lo è affatto. **La penalità
di molteplicità si paga per grumo, non per nat.** È il lato statistico di CT Cor. 5.5 (i segnali rari e forti eludono
il costo): eludono anche $\log K$. *Limite d'applicazione:* per un flusso di scommesse con Sharpe per scommessa $s$ i
grumi valgono $\approx sz+s^2/2$: con $s\ll1$ (per gli eventi di funding estremo $s\approx0{,}06$–$0{,}08$, §6.5)
l'evidenza è diffusa, $\ell\approx N(G,2G)$ per il teorema del limite centrale, e vale il Cor. 3.2 per intero. Sfuggono
alla molteplicità solo gli eventi con Sharpe per evento $\gtrsim\sqrt{2\log K}$, cioè i quasi-arbitraggi.

**Osservazione 3.5 (quando (O) cade: candidati dipendenti; DIMOSTRATO).** Se i $K$ candidati sono copie dello stesso,
$M=P_1$ e $D=G$: il limite (ii) è violato ($G=2$, $K=1000$: $D=2$ contro un limite di $0{,}05$;
`test_orthogonality_is_needed_duplicated_candidates_break_the_upper_bound`). In generale la penalità **esatta** è
$\bar G-D=I(\theta;\omega)\le\log K$ (Teo. 2.1(b)): conta il numero di candidati *distinguibili dai dati*. Se i
candidati cadono in $K_{\rm eff}$ gruppi di quasi-copie, $D\ge G-\log K_{\rm eff}$ (Teo. 3.1(i) sui rappresentanti).
Contare tutte le prove ($K$) nel limite inferiore (i) è quindi prudente; usare $K$ nel limite superiore (ii) richiede
l'ortogonalità. L'Appendice 3 di Bailey–López de Prado tratta lo stesso problema per il numero di prove indipendenti.

**Osservazione 3.6 (a priori non uniforme; DIMOSTRATO IN LEAN).** Con pesi a priori $w_k$:
$D\ge\sum_kw_kG_k-H(w)$ (`learnable_ge`): un a priori informato sostituisce $\log K$ con $\log(1/w_J)$ per il
candidato vero. Una teoria che restringe i candidati plausibili vale, alla lettera, i nat che toglie a $\log K$.

## 4. Chi impara pagando: un costo per scommessa

### 4.1 Modello (BL)

- **Rendimento della regola candidata** a leva unitaria, lordo dei costi: $R_t=\vartheta\,\theta\,t+\sigma B_t$, con
  $\vartheta\in\{0,1\}$ ("l'edge è vero") indipendente dal moto browniano $B$, $P(\vartheta=1)=p_0$, e $\theta>0$,
  $\sigma>0$ noti (l'ampiezza ignota è nell'Oss. 4.8(c)).
- **Ricchezza**: $dS_t/S_t=\pi_t\,dR_t-c\,\lvert\pi_t\rvert\,dt$, con $\pi_t$ adattato alla filtrazione
  $\mathcal F^R$ di $R$.
- **(H-oss)** $R$ si osserva anche quando $\pi=0$: il "paper trading" è gratuito. È vero per segnali costruiti su
  dati pubblici; se per osservare bisognasse scambiare, il problema sarebbe un bandit e nulla di ciò che segue vale.
- **Significato del costo.** $c$ è un costo per unità di esposizione lorda e di tempo: è il limite diffusivo della
  classe $\mathfrak S_h$ di CT §4.1 (ogni scommessa è aperta e chiusa nel periodo, costo di andata e ritorno $c_b$ per
  unità di nozionale). Con $n$ scommesse per unità di tempo di rendimento lordo $N(\vartheta m,s_b^2)$:
  $\theta=nm$, $\sigma^2=ns_b^2$, $c=nc_b$. **Non** è il costo sulle *variazioni* di posizione (controllo singolare,
  regione di non-scambio $\propto\varepsilon^{1/3}$: Forde §3.1, CT Oss. 2.10).
- **Due numeri.** $\kappa:=c/\theta=c_b/m$, **costo per scommessa diviso edge lordo per scommessa**; e il **tempo
  d'informazione** $u:=\theta^2t/(2\sigma^2)=(\text{numero di scommesse})\times(\text{Sharpe per scommessa})^2/2$, cioè i
  nat che guadagna l'oracolo senza attriti; $G:=u(T)$.
- **Oracolo** (sa che $\vartheta=1$): $\pi=\theta(1-\kappa)^+/\sigma^2$, crescita $(1-\kappa)^{+2}$ per unità di $u$.

**Filtro.** $w_t:=P(\vartheta=1\mid\mathcal F^R_t)$ e
$\Lambda_t:=\operatorname{logit}w_t=\operatorname{logit}p_0+\theta R_t/\sigma^2-\theta^2t/(2\sigma^2)$ (formula di Bayes
con il rapporto di verosimiglianza di Girsanov). In tempo d'informazione, con $W$ browniano standard:
$$\Lambda_u=\operatorname{logit}p_0\pm u+\sqrt2\,W_u\qquad(+\text{ se }\vartheta=1,\ -\text{ se }\vartheta=0).$$

**Lemma 4.1 (funzione di Green; DIMOSTRATO).** Sia $Y_u=u+\sqrt2W_u$, $Y_0=0$. Per ogni $f\ge0$ misurabile,
$E\int_0^Gf(Y_u)\,du=\int f(y)\,g_G(y)\,dy$ con
$$g_G(y)=e^{(y-\lvert y\rvert)/2}\,\Phi\Big(\frac{G-\lvert y\rvert}{\sqrt{2G}}\Big)-e^{(y+\lvert y\rvert)/2}\,\Phi\Big(-\frac{G+\lvert y\rvert}{\sqrt{2G}}\Big),
\qquad g_\infty(y)=\min(1,e^{y}).$$
Per $-Y$ (deriva $-1$) la densità è $g_G(-y)$.
*Dim.* $g_G(y)=\int_0^Gp_u(y)\,du$ con $p_u(y)=(4\pi u)^{-1/2}e^{-(y-u)^2/(4u)}$. Con $a=\lvert y\rvert$,
$\frac{d}{dG}\frac{G-a}{\sqrt{2G}}=\frac{G+a}{2G\sqrt{2G}}$, $\frac{d}{dG}\big(-\frac{G+a}{\sqrt{2G}}\big)=-\frac{G-a}{2G\sqrt{2G}}$, e
$e^{(y\mp a)/2}\phi\big(\frac{G\mp a}{\sqrt{2G}}\big)=\frac1{\sqrt{2\pi}}e^{y/2-G/4-y^2/(4G)}$ per entrambi i segni; la
derivata del secondo membro è quindi $\frac1{\sqrt{2\pi}}e^{-(y-G)^2/(4G)}\cdot\frac{2G}{2G\sqrt{2G}}=p_G(y)$, e per
$G\downarrow0$ il secondo membro tende a $0$ ($y\ne0$). Per $G\to\infty$ le due $\Phi$ tendono a $1$ e $0$. $\square$

### 4.2 La regola ottima e la zona morta

**Teorema 4.2 (soglia morbida sulla probabilità a posteriori; DIMOSTRATO; algebra in Lean).**
(a) $\pi^*_t=\theta\,(w_t-\kappa)^+/\sigma^2$ massimizza $E\log S_T$ fra le strategie adattate, per ogni $T$. **Zona
morta**: nessuna posizione finché $w_t\le\kappa$.
(b) Tassi di crescita per unità di tempo d'informazione, con la regola ottima:
$$\text{percepito: }(w-\kappa)^{+2};\qquad\text{se l'edge è vero: }(w-\kappa)^+(2-\kappa-w)=\big[(1-\kappa)^2-(1-w)^2\big]\mathbf 1_{w\ge\kappa};
\qquad\text{se non lo è: }-(w-\kappa)^+(w+\kappa).$$
(c) $V(G):=\max E\log S=\int_0^GE_M(w_u-\kappa)^{+2}\,du=p_0W_1(G)-(1-p_0)W_0(G)$, dove
$W_1:=E[\log S\mid\vartheta=1]$ e $W_0:=-E[\log S\mid\vartheta=0]\ge0$.

*Dimostrazione.* $d\log S=(\pi\vartheta\theta-c\lvert\pi\rvert-\tfrac12\pi^2\sigma^2)dt+\pi\sigma\,dB$. Per $\pi$ con
$E\int\pi^2<\infty$, la proprietà della torre ($\pi_t$ è $\mathcal F^R_t$-misurabile, $E[\vartheta\mid\mathcal F^R_t]=w_t$) dà
$E\log S_T=E\int_0^T(\pi_t\theta w_t-c\lvert\pi_t\rvert-\tfrac12\pi_t^2\sigma^2)\,dt$. L'integrando è massimo, punto per
punto, nella soglia morbida ($\max_\pi[\pi m-c\lvert\pi\rvert-\tfrac12\pi^2\sigma^2]=(\lvert m\rvert-c)^{+2}/(2\sigma^2)$,
`soft_threshold_bound`), che è limitata da $\theta/\sigma^2$ e quindi ammissibile. Per (H-oss) la legge di $w$ non
dipende da $\pi$: il massimo puntuale è globale (nessun motivo di esplorazione). (b) è sostituzione
(`learner_rate_real`, `learner_rate_null`, `bayes_consistency`); (c) Fubini e torre. $\square$

### 4.3 Quanto costa imparare, quanto costa sbagliare

Siano $x_0=\operatorname{logit}p_0$, $x^*=\operatorname{logit}\kappa$ e $d:=(x^*-x_0)^+$ la **distanza di zona morta**.

**Teorema 4.3 (retta e perdita da falsa scoperta; DIMOSTRATO).** Esistono i limiti
$$C_1(\kappa,p_0):=\lim_{G\to\infty}\big[(1-\kappa)^2G-W_1(G)\big]=
\begin{cases}\log\dfrac1{p_0}-\kappa^2\,\dfrac{1-p_0}{p_0}&p_0\ge\kappa,\\[2mm]
(1-\kappa)^2\,(1+d)+\log\dfrac1\kappa-(1-\kappa)&p_0\le\kappa,\end{cases}$$
$$L_0(\kappa,p_0):=\lim_{G\to\infty}W_0(G)=
\begin{cases}\dfrac{p_0}{1-p_0}\,(1-\kappa)^2&p_0\le\kappa,\\[2mm]
\kappa(1-\kappa)-\kappa^2\log\dfrac{p_0}\kappa+(1-\kappa^2)\log\dfrac{1-\kappa}{1-p_0}&p_0\ge\kappa.\end{cases}$$
$C_1$ è la **retta**: i nat che un edge vero costa a chi parte dall'a priori $p_0$, rispetto all'oracolo. $L_0$ è la
perdita totale attesa quando l'edge non esiste.

*Dimostrazione.* Per il Teo. 4.2(b) e il Lemma 4.1 (sotto $\vartheta=1$, $\Lambda-x_0=Y$; sotto $\vartheta=0$,
$\Lambda-x_0=-Y$):
$$C_1=\int_{\mathbb R}h_1(x)\min(1,e^{x-x_0})\,dx,\qquad L_0=\int_{x^*}^\infty(w^2-\kappa^2)\min(1,e^{-(x-x_0)})\,dx,$$
con $w=\operatorname{logit}^{-1}x$ e $h_1=(1-\kappa)^2$ per $x<x^*$, $h_1=(1-w)^2$ per $x\ge x^*$
(`tuition_integrand`, `loss_integrand`). Si cambia variabile: $dx=\frac{dw}{w(1-w)}$, $e^x=\frac w{1-w}$.
*$C_1$, caso $p_0\ge\kappa$.* Su $x<x^*$: $(1-\kappa)^2e^{x^*-x_0}=\kappa(1-\kappa)\frac{1-p_0}{p_0}$. Su $[x^*,x_0]$:
$\frac{1-p_0}{p_0}\int_\kappa^{p_0}dw=\frac{1-p_0}{p_0}(p_0-\kappa)$. Su $x>x_0$: $\int_{p_0}^1\frac{1-w}w\,dw=\log\frac1{p_0}-(1-p_0)$.
Somma: $\frac{1-p_0}{p_0}(p_0-\kappa^2)+\log\frac1{p_0}-(1-p_0)=\log\frac1{p_0}-\kappa^2\frac{1-p_0}{p_0}$.
*$C_1$, caso $p_0\le\kappa$.* Su $x<x_0$: $(1-\kappa)^2\int_{-\infty}^{x_0}e^{x-x_0}dx=(1-\kappa)^2$. Su $[x_0,x^*]$:
$(1-\kappa)^2d$. Su $x>x^*$: $\int_\kappa^1\frac{1-w}w\,dw=\log\frac1\kappa-(1-\kappa)$.
*$L_0$, caso $p_0\le\kappa$.* $\frac{p_0}{1-p_0}\int_\kappa^1\frac{w^2-\kappa^2}{w^2}\,dw=\frac{p_0}{1-p_0}\big[w+\tfrac{\kappa^2}w\big]_\kappa^1=\frac{p_0}{1-p_0}(1-\kappa)^2$.
*$L_0$, caso $p_0\ge\kappa$.* Su $[x^*,x_0]$: $\int_\kappa^{p_0}\frac{w^2-\kappa^2}{w(1-w)}\,dw=-(p_0-\kappa)-(1-\kappa^2)\log\frac{1-p_0}{1-\kappa}-\kappa^2\log\frac{p_0}\kappa$;
su $x>x_0$: $\frac{p_0}{1-p_0}\big[w+\tfrac{\kappa^2}w\big]_{p_0}^1=p_0-\kappa^2$. Somma: la formula. $\square$

*Casi limite.* Senza costi: $C_1=\log\frac1{p_0}$ (il rimpianto classico della mistura con peso $p_0$) e
$L_0=\log\frac1{1-p_0}$; $V(G)\to p_0G-H(p_0)$, cioè $D=\bar G-I$ del Teo. 2.1 con $I\to H(\pi)$; a ogni $G$ finito
$V(G)|_{\kappa=0}=E_M\log(1-p_0+p_0L_G)=D$ (`test_bayes_value_without_costs_is_the_learnable_information`). Per
$\kappa\to1$: $C_1,L_0\to0$ (non c'è nulla da imparare se nemmeno l'oracolo guadagna).

| $p_0$ | $\kappa$ | $d$ | rapporto di verosimiglianza richiesto $e^d$ | $C_1$ | $C_1/(1-\kappa)^2$ | $L_0$ | $P(\text{scambiato}\mid\text{falso})=e^{-d}$ |
|---|---|---|---|---|---|---|---|
| 0,5 | 0 | 0 | 1 | 0,693 | 0,69 | 0,693 | 1 |
| 0,1 | 0,2 | 0,81 | 2,2 | 1,968 | 3,08 | 0,0711 | 0,444 |
| 0,1 | 0,5 | 2,20 | 9 | 0,992 | 3,97 | 0,0278 | 0,111 |
| 0,01 | 0,2 | 3,21 | 24,7 | 3,503 | 5,47 | 0,0065 | 0,040 |
| 0,01 | 0,5 | 4,60 | 99 | 1,592 | 6,37 | 0,0025 | 0,010 |
| 0,001 | 0,5 | 6,91 | 999 | 2,170 | 8,68 | 0,0003 | 0,001 |

($C_1/(1-\kappa)^2$ è la retta in "nat dell'oracolo": quanta vita informativa dell'edge va persa. Tabella completa:
T4.) **L'asimmetria è il risultato**: i costi rendono le false scoperte quasi gratuite ($L_0\approx$ odds a priori) e
le vere scoperte lente ($C_1\approx(1-\kappa)^2(1+d)$): con $p_0=1\,\%$ e $\kappa=0{,}5$ un edge vero deve "pagare"
$6{,}4$ nat dell'oracolo prima di rendere come l'oracolo, mentre un edge falso costa in media $0{,}0025$ nat.

**Teorema 4.4 (la prima scommessa; (a),(b) DIMOSTRATO; (c) formula classica: DERIVATO e VERIFICATO).** Sia
$\tau:=\inf\{u:w_u\ge\kappa\}$ e $d>0$.
(a) $P(\tau<\infty\mid\vartheta=0)=e^{-d}=\dfrac{p_0/(1-p_0)}{\kappa/(1-\kappa)}$: **un edge inesistente viene
scambiato con probabilità (odds a priori)/(odds di soglia)**.
(b) $P(\tau<\infty\mid\vartheta=1)=1$ ed $E[\tau\mid\vartheta=1]=d$: il tempo morto atteso è $d$ nat, cioè
$d/(s^2/2)$ scommesse di Sharpe $s$.
(c) $P(\tau\le G\mid\vartheta=1)=\Phi\big(\tfrac{G-d}{\sqrt{2G}}\big)+e^{d}\Phi\big(-\tfrac{G+d}{\sqrt{2G}}\big)$ e
$P(\tau\le G\mid\vartheta=0)=\Phi\big(-\tfrac{G+d}{\sqrt{2G}}\big)+e^{-d}\Phi\big(\tfrac{G-d}{\sqrt{2G}}\big)$.

*Dim.* (a) Sotto $\vartheta=0$, $L_u:=e^{\Lambda_u-x_0}=\exp(\sqrt2W_u-u)$ è una martingala continua positiva con
$L_0=1$ e $L_u\to0$ q.c.; arresto opzionale su $\tau\wedge n$ ($L\le e^d$ fino a $\tau$) e $n\to\infty$:
$1=e^dP(\tau<\infty)$. È la disuguaglianza di Ville, con uguaglianza perché la traiettoria è continua. (b) Sotto
$\vartheta=1$, $Y_u=u+\sqrt2W_u\to\infty$; $E[\tau\wedge n]=EY_{\tau\wedge n}\le d$, quindi $E\tau\le d<\infty$ e per
l'identità di Wald $E\tau=EY_\tau=d$. (c) Legge classica del primo passaggio di un moto browniano con deriva (gaussiana
inversa); confrontata con l'integrale numerico della densità $\frac d{\sqrt{4\pi t^3}}e^{-(d-t)^2/(4t)}$ a $10^{-7}$
(`test_first_trade_probabilities`). $\square$

**Lettura: il costo è un filtro di significatività automatico.** Chi massimizza la crescita non sceglie un livello
$\alpha$: lo eredita, $\alpha^*=e^{-d}$. Con costi piccoli rispetto all'edge ($\kappa\to0$) la regola è indulgente
(scommette poco su evidenza debole, ed è giusto: la posizione è proporzionale a $w-\kappa$); con $\kappa$ vicino a uno
è severissima. Tempo morto atteso se l'edge è vero: $p_0=10\,\%$, $\kappa=0{,}3$: $d=1{,}35$, cioè 270 scommesse di
Sharpe $0{,}1$; $p_0=1\,\%$, $\kappa=0{,}3$: $d=3{,}75$, 750 scommesse di Sharpe $0{,}1$ o 3000 di Sharpe $0{,}05$;
$p_0=1\,\%$, $\kappa=0{,}5$, Sharpe $0{,}07$: 1876 scommesse.

A vita finita (tabella T5; `learning.learner_growth_real`, quadratura con $g_G$): con $p_0=0{,}1$, $\kappa=0{,}3$ chi
impara tiene il $7\,\%$ dell'oracolo a $G=1$, il $30\,\%$ a $G=3$, il $52\,\%$ a $G=6$, il $68\,\%$ a $G=10$; con
$p_0=0{,}01$: $0{,}1\,\%$, $7\,\%$, $26\,\%$, $47\,\%$.

### 4.4 $K$ candidati e un costo: Bonferroni emerge da solo

**Modello (BL-K).** $K$ flussi $R^k_t=\vartheta_k\theta t+\sigma B^k_t$ con browniani indipendenti; con probabilità
$1-p_0$ nessun candidato è vero, con probabilità $p_0$ lo è uno solo, uniforme su $\{1..K\}$;
$dS/S=\sum_k\pi^k\,dR^k-c\sum_k\lvert\pi^k\rvert\,dt$. $L^k$ è il rapporto di verosimiglianza del flusso $k$.

**Teorema 4.5 (DIMOSTRATO; (ii) algebra in Lean).** Sia $d:=\operatorname{logit}\kappa-\operatorname{logit}p_0$
(qui senza parte positiva) e
$$a_K:=\log K+\operatorname{logit}\kappa-\operatorname{logit}p_0 .$$
(i) La regola ottima è $\pi^k=\theta(w^k-\kappa)^+/\sigma^2$ con
$w^k=\dfrac{(p_0/K)L^k}{1-p_0+(p_0/K)\sum_jL^j}$.
(ii) $\{w^k_u\ge\kappa\}\subseteq\{\log L^k_u\ge a_K\}$: **nessun candidato viene scambiato prima che il suo
log-rapporto di verosimiglianza abbia raggiunto $a_K$**. La molteplicità aggiunge $\log K$ alla soglia, i costi
$\operatorname{logit}\kappa$, l'a priori toglie $\operatorname{logit}p_0$.
(iii) Il numero atteso di candidati **falsi** mai scambiati è $\le e^{-d}\frac{K-1}K$ se uno è vero e $\le e^{-d}$ se
nessuno lo è: in ogni caso $\le$ (odds a priori)/(odds di soglia), **indipendentemente da $K$**.
(iv) Se il candidato $k$ è vero, $E[\log S\mid k]\le(1-\kappa)^2G\cdot P\big(\sup_{u\le G}(u+\sqrt2W_u)\ge a_K\big)
\le(1-\kappa)^2G\,e^{-(a_K-G)^2/(4G)}$ per $G\le a_K$.

*Dimostrazione.* (i) Come nel Teo. 4.2: $E\log S=E\int\sum_k(\pi^k\theta w^k-c\lvert\pi^k\rvert-\tfrac12(\pi^k)^2\sigma^2)dt$
(browniani indipendenti: la varianza del portafoglio è $\sum_k(\pi^k)^2\sigma^2$), separabile in $k$; $w^k$ è la formula
di Bayes. (ii) Da $w^k\ge\kappa$ e $\sum_jL^j\ge L^k$: $\frac{p_0}KL^k\ge\kappa(1-p_0)+\kappa\frac{p_0}KL^k$, cioè
$L^k\ge K\frac\kappa{1-\kappa}\frac{1-p_0}{p_0}=e^{a_K}$ (`needle_threshold`). (iii) Se $k$ è falso, il suo flusso non
ha deriva qualunque sia il candidato vero, quindi $L^k$ è una martingala positiva con valore iniziale $1$ e per Ville
$P(\sup_uL^k_u\ge e^{a_K})\le e^{-a_K}=e^{-d}/K$; si somma sui candidati falsi. (iv) Il tasso del candidato vero è
$\le(1-\kappa)^2\mathbf 1_{w^k\ge\kappa}$ e quello dei falsi è $\le0$ (Teo. 4.2(b)); per (ii)
$\int_0^GP(w^k_u\ge\kappa)\,du\le G\,P(\tau_{a_K}\le G)$, e
$P\big(\sup_{u\le G}(u+\sqrt2W_u)\ge a\big)\le P\big(\sqrt2\sup_{u\le G}W_u\ge a-G\big)=2\Phi\big(-\tfrac{a-G}{\sqrt{2G}}\big)\le e^{-(a-G)^2/(4G)}$. $\square$

**Lettura.** (1) La correzione per la molteplicità non va aggiunta a mano alla regola di crescita ottima: è già nella
formula di Bayes, e controlla il numero atteso di falsi scambiati a un livello che non dipende da $K$. (2) Il prezzo è
tutto sul lato del vero: il tempo morto cresce di $\log K$ nat. (3) Costi e molteplicità si sommano **nello stesso
esponente**: sotto $G\approx a_K$ non si guadagna nulla (iv), sopra si perde circa $(1-\kappa)^2a_K$.

*Verifica (VERIFICATO NUMERICAMENTE, `test_k_candidates_with_costs_bonferroni_emerges`, tabella T13).* 800 scommesse
discrete di Sharpe $0{,}1$ ($G=4$), $\kappa=0{,}4$, $p_0=0{,}2$ ($e^{-d}=0{,}375$), 4000 traiettorie:

| $K$ | $a_K$ | crescita se vero | tetto (iv) | vero scambiato | falsi scambiati (uno vero / nessuno) | limite (iii) | min $\log L$ a cui si è scambiato |
|---|---|---|---|---|---|---|---|
| 1 | 0,98 | 0,694 | 1,385 | 95 % | — / 0,333 | — / 0,375 | 0,98 |
| 10 | 3,28 | 0,224 | 1,056 | 71 % | 0,134 / 0,218 | 0,338 / 0,375 | 3,29 |
| 40 | 4,67 | 0,106 | 0,752 | 48 % | 0,100 / 0,150 | 0,366 / 0,375 | 4,68 |
| 160 | 6,06 | 0,041 | 0,452 | 27 % | 0,068 / 0,076 | 0,373 / 0,375 | 6,09 |

### 4.5 Segno ignoto, ampiezza ignota, robustezza

**Proposizione 4.6 (segno ignoto; DIMOSTRATO).** Se la deriva è $J\theta$ con $J=\pm1$ equiprobabili, la media a
posteriori di $J$ è $m=\tanh(\Lambda/2)$ con $\Lambda_u\sim N(\pm4u,8u)$, la regola ottima è
$\pi=\theta\operatorname{sgn}(m)(\lvert m\rvert-\kappa)^+/\sigma^2$ (non si scambia finché
$\lvert\Lambda\rvert\le\log\frac{1+\kappa}{1-\kappa}$), la crescita è $\int_0^GE(\lvert m_u\rvert-\kappa)^{+2}du$ e
$$C(\kappa):=\lim_{G\to\infty}\big[(1-\kappa)^2G-\text{crescita}\big]=(1-\kappa)^2\Big[\tfrac14\log\tfrac{1+\kappa}{1-\kappa}+\tfrac{\kappa}{2(1+\kappa)}\Big]
+\log\tfrac2{1+\kappa}-\tfrac{\kappa(1-\kappa)}{1+\kappa},\qquad C(0)=\log2 .$$
*Dim.* Per simmetria la crescita condizionata a $J=+1$ è quella media, uguale all'integrale del tasso percepito
(torre). La funzione di Green di $\Lambda$ sotto $J=+1$ (deriva 4, varianza 8 per unità di $u$) è
$\frac14\min(1,e^x)$. Con $m=\tanh(x/2)$, $dx=\frac{2\,dm}{1-m^2}$, $e^x=\frac{1+m}{1-m}$, $x_s=\log\frac{1+\kappa}{1-\kappa}$:
la regione $\lvert m\rvert\le\kappa$ dà $\frac{(1-\kappa)^2}4\big[(1-e^{-x_s})+x_s\big]$ con $1-e^{-x_s}=\frac{2\kappa}{1+\kappa}$;
la regione $m>\kappa$ dà $\frac12\int_\kappa^1\frac{1+m-2\kappa}{1+m}dm=\frac12\big[(1-\kappa)-2\kappa\log\frac2{1+\kappa}\big]$; la regione
$m<-\kappa$ dà $\frac12\int_\kappa^1\frac{(1-n)(1+n-2\kappa)}{(1+n)^2}dn=-\frac{1-\kappa}2+(1+\kappa)\log\frac2{1+\kappa}-\frac{\kappa(1-\kappa)}{1+\kappa}$.
Somma: la formula. $\square$ Valori: $C=0{,}693$; $0{,}496$; $0{,}231$; $0{,}047$ per $\kappa=0$; $0{,}2$; $0{,}5$;
$0{,}8$ (T6).

**Osservazione 4.7 (a priori gaussiano senza costi: è il teorema di Duncan; DERIVATO).** Se
$\theta\sim N(0,v_0)$ e $c=0$, la crescita di chi impara è $\int_0^TE[m_t^2]/(2\sigma^2)\,dt=G-\tfrac12\log(1+2G)$
con $G=v_0T/(2\sigma^2)$ la crescita media dell'oracolo (varianza a posteriori $1/(1/v_0+t/\sigma^2)$). La differenza
$\tfrac12\log(1+v_0T/\sigma^2)$ è l'informazione mutua $I(\theta;R^T)$ del canale gaussiano: il Teo. 2.1(b),(d) con
l'uguaglianza, ovvero "informazione mutua = errore quadratico causale integrato" (Duncan; non riletto). Per $G$
piccolo la crescita è $\approx G^2$: chi impara estrae al secondo ordine.

**Osservazione 4.8 (robustezza: dove le ipotesi mordono).**
(a) *Scommesse discrete* (VERIFICATO, T12): 600 scommesse di Sharpe $0{,}1$, $\kappa=0{,}4$, $p_0=0{,}1$: crescita se
vero $0{,}280\pm0{,}003$ (teoria $0{,}282$), perdita se falso $0{,}0113$ (teoria $0{,}0115$); la frazione che scambia
un edge falso è $0{,}131$ contro $0{,}140$ della formula continua e $0{,}167$ del limite di Ville, che vale a ogni
orizzonte anche in tempo discreto (supermartingala).
(b) *Rendimenti non gaussiani* (DERIVATO): usando la verosimiglianza gaussiana con rendimenti di asimmetria $\gamma_1$
ed eccesso di curtosi $\gamma_2$, sotto la nulla $\log L$ deriva di $\gamma_1s^3/6+\gamma_2s^4/24$ per scommessa
(cumulanti), cioè $G\,(\gamma_1s/3+\gamma_2s^2/12)$ sull'intera vita: trascurabile per Sharpe per scommessa $s\ll1$
(con $s=0{,}07$, $\gamma_1=-1$, $\gamma_2=20$: $-0{,}023\,G+0{,}008\,G$), non per $s\sim1$. Con code senza funzione
generatrice dei momenti $L$ non è una supermartingala e il Teo. 4.4(a) può cadere: serve una verosimiglianza robusta.
(c) *Ampiezza mal specificata* (VERIFICATO, controesempio): chi crede a un edge 4 volte quello vero ha, su un edge
**vero**, crescita $-0{,}98$ nat invece di $+0{,}0075$ (T12). I Teo. 4.2–4.5 valgono per l'ampiezza giusta; con
ampiezza ignota si usa una mistura sulle ampiezze, che costa al più $\log(\#\text{valori})$ nat (Teo. 2.1(b)), o l'a
priori gaussiano dell'Oss. 4.7.
(d) *Osservazione non gratuita*: fuori da (H-oss) non trattato.

## 5. Edge che si dissolvono mentre li si impara

**Teorema 5.1 (invarianza per cambio di tempo; DIMOSTRATO).** Siano $\theta_t>0$, $\sigma_t>0$, $c_t\ge0$ profili
deterministici **noti**, $R_t=\vartheta\int_0^t\theta_sds+\int_0^t\sigma_sdB_s$,
$dS/S=\pi_tdR_t-c_t\lvert\pi_t\rvert dt$. Con
$$u(t):=\int_0^t\frac{\theta_s^2}{2\sigma_s^2}\,ds,\qquad G:=u(\infty)\le\infty\ \ (\textbf{informazione di vita}),\qquad\kappa(u):=\frac{c_t}{\theta_t}\Big|_{t=t(u)},$$
valgono: $\Lambda_u=\operatorname{logit}p_0\pm u+\sqrt2W_u$ (lo stesso filtro del §4), la regola ottima è
$\pi_t=\theta_t(w_t-\kappa_t)^+/\sigma_t^2$, e
$$W_1=\int_0^GE\big[(w_u-\kappa(u))^+(2-\kappa(u)-w_u)\big]du,\quad W_0=\int_0^GE\big[(w_u-\kappa(u))^+(w_u+\kappa(u))\big]du,\quad
\text{oracolo}=\int_0^G(1-\kappa(u))^{+2}du .$$
**Ciò che si può estrarre da un edge dipende dall'edge solo attraverso $(G,\kappa(\cdot),p_0)$**: la sua vita
informativa, il profilo del rapporto costo/edge lungo quella vita, e l'a priori.
*Dim.* Il log-rapporto di verosimiglianza è $\int\frac{\theta_s}{\sigma_s^2}dR_s-\int\frac{\theta_s^2}{2\sigma_s^2}ds=\pm u(t)+M_t$
con $M_t=\int\frac{\theta_s}{\sigma_s}dB_s$ processo gaussiano a incrementi indipendenti di varianza $2u(t)$, cioè
$M=\sqrt2W_{u(\cdot)}$ in legge. Il tasso percepito al tempo $t$ è
$(\theta_tw-c_t)^{+2}/(2\sigma_t^2)\,dt=(w-\kappa)^{+2}du$; il resto è il Teo. 4.2. $\square$
(`learning.profile_growth_real`; con profilo costante riproduce il §4 a $2\cdot10^{-3}$.)

**Proposizione 5.2 (decadimento esponenziale; DIMOSTRATO).** Se $\theta_t=\theta_0e^{-t/\tau}$ con $\sigma,c$ costanti:
$G=\theta_0^2\tau/(4\sigma^2)$, $\kappa(u)=\kappa_0/\sqrt{1-u/G}$, l'oracolo scambia fino a
$t^*=\tau\log(1/\kappa_0)$ e guadagna
$$G\cdot F(\kappa_0),\qquad F(k)=1-4k+3k^2+2k^2\log\frac1k\qquad(k<1).$$
*Dim.* Con $s=e^{-2t/\tau}$ (frazione d'informazione residua), $\theta_t^2=\theta_0^2s$ e $dt=-\tau\,ds/(2s)$:
$\int_0^{t^*}\frac{(\theta_t-c)^2}{2\sigma^2}dt=G\int_{\kappa_0^2}^1(1-\kappa_0s^{-1/2})^2ds=G\,[(1-k^2)-4k(1-k)+2k^2\log\tfrac1k]$. $\square$

| $\kappa_0$ | 0,05 | 0,1 | 0,2 | 0,3 | 0,5 |
|---|---|---|---|---|---|
| oracolo, edge stazionario: $(1-\kappa)^2$ | 0,90 | 0,81 | 0,64 | 0,49 | 0,25 |
| oracolo, edge che decade: $F(\kappa_0)$ | 0,82 | 0,68 | 0,45 | 0,29 | 0,10 |
| chi impara ($p_0=0{,}1$, $G=6$), stazionario: quota di $G$ | 0,58 | 0,50 | 0,36 | 0,26 | 0,11 |
| chi impara ($p_0=0{,}1$, $G=6$), edge che decade: quota di $G$ | 0,50 | 0,38 | 0,20 | 0,10 | 0,016 |

(T7; VERIFICATO NUMERICAMENTE, `test_decaying_edge`.) Il decadimento costa due volte: l'ultima frazione $\kappa_0^2$
dell'informazione arriva quando l'edge è già sotto il costo, e $\kappa(u)$ sale proprio quando chi impara ha finito
di imparare. Con $\kappa_0=0{,}3$ e a priori $10\,\%$ resta il $10\,\%$ della vita informativa.

**Corollario 5.3 (edge che muoiono prima di essere imparati; DIMOSTRATO).** Nel modello del Teo. 5.1 con
$\kappa(u)\ge\kappa_{\min}$ e $K$ candidati (Teo. 4.5), sia $a:=\log K+\operatorname{logit}\kappa_{\min}-\operatorname{logit}p_0$.
Allora
$$W_1\ \le\ \text{oracolo}\times P\Big(\sup_{u\le G}(u+\sqrt2W_u)\ge a\Big)\ \le\ \text{oracolo}\times e^{-(a-G)^2/(4G)}\qquad(G\le a),$$
cioè il **rimpianto** rispetto all'oracolo è almeno $\text{oracolo}\times\big(1-e^{-(a-G)^2/(4G)}\big)$.
*Dim.* Tasso se vero $\le(1-\kappa(u))^{+2}\mathbf 1_{\tau\le u}$ con $\tau$ il primo istante in cui $\log L\ge a$
(Teo. 4.5(ii)); $\int_0^G(1-\kappa(u))^{+2}P(\tau\le u)du\le P(\tau\le G)\int_0^G(1-\kappa(u))^{+2}du$; poi il
Teo. 4.5(iv). $\square$ Valori (probabilità esatta di primo passaggio / limite gaussiano):
$a=4{,}6$ (un candidato, $p_0=1\,\%$, $\kappa=0{,}5$): $G=1$: $0{,}009$ / $0{,}039$; $G=2$: $0{,}145$ / $0{,}43$;
$G=3$: $0{,}35$ / $0{,}81$. $a=9{,}2$ (lo stesso fra 100 candidati): $G=2$: $0{,}0003$; $G=4$: $0{,}048$ / $0{,}18$;
$G=6$: $0{,}23$ / $0{,}65$. In scommesse: un edge di Sharpe per scommessa $s$ che dura $n$ scommesse porta
$G=ns^2/2$ nat; per essere imparato deve durare $n\gtrsim2a/s^2$ scommesse: con $s=0{,}07$, 1900 scommesse se
$a=4{,}6$ e 3800 se $a=9{,}2$. **Un edge più breve di così esiste, ma per chi deve impararlo vale meno della frazione
indicata, qualunque strategia usi.**

**Osservazione 5.4 (profilo ignoto; rapporto con CT §3).** Se il profilo di decadimento non è noto ma appartiene a una
famiglia finita di $m$ profili, la mistura sui profili costa al più $\log m$ nat in più (Teo. 2.1(b)). Il costo minimax
dell'ignoranza del profilo su famiglie continue non è calcolato qui: **CONGETTURA** che sia logaritmico nel numero di
scale temporali distinguibili. CT Teo. 3.2–3.3 trattano un problema diverso e complementare: una legge che varia
lentamente *per sempre* e va inseguita (costo $\Theta(\varepsilon^{2/3})$ per giro); qui l'edge ha un'informazione di
vita finita e la domanda è se si fa in tempo a crederci.

## 6. L'edge minimo dimostrabile con $T$ giorni, $N$ attività, $K$ prove

### 6.1 La frontiera gaussiana

**Proposizione 6.1 (DIMOSTRATO; lemma di Neyman–Pearson).** Siano i dati gaussiani, $y\sim N(0,\Sigma)$ sotto la nulla
e $y\sim N(m,\Sigma)$ sotto l'alternativa; $G=D(P_1\Vert P_0)=\tfrac12m^\top\Sigma^{-1}m$. Il miglior test unilaterale di
livello $\alpha$ ha potenza $\Phi(\sqrt{2G}-z_{1-\alpha})$; quindi errori $(\alpha,\beta)$ sono raggiungibili **se e
solo se**
$$G\ \ge\ G_{\min}(\alpha,\beta):=\tfrac12\,(z_{1-\alpha}+z_{1-\beta})^2 .$$
(Bilaterale: $\alpha/2$ al posto di $\alpha$; $K$ prove con Bonferroni: $\alpha/K$.) Per un flusso di $T$ rendimenti
i.i.d. con Sharpe per periodo $SR$: $G=T\,SR^2/2$, che è anche la crescita attesa dell'oracolo a leva di Kelly. Quindi
$$SR_{\min}=\sqrt{2G_{\min}/T},\qquad g_{\min}=G_{\min}/T\ \text{ nat per periodo}.$$
*Dim.* La statistica del rapporto di verosimiglianza $m^\top\Sigma^{-1}y$ è $N(0,2G)$ sotto $P_0$ e $N(2G,2G)$ sotto
$P_1$; si standardizza. $\square$

**Lettura.** *Un edge è dimostrabile a $(5\,\%,80\,\%)$ se e solo se, sullo stesso campione, l'oracolo senza attriti a
piena leva avrebbe moltiplicato il capitale per $e^{G_{\min}}$*: $\times22$ (unilaterale, $3{,}09$ nat), $\times51$
(bilaterale, $3{,}92$); con 100 prove $\times5100$–$\times11\,400$ ($8{,}5$–$9{,}3$ nat). Poiché
$z_{1-\alpha/K}^2\approx2\log(K/\alpha)$, le $K$ prove costano $\approx\log K$ nat anche al test: la stessa moneta del
Teo. 3.1. Sui due periodi del dataset (`evidence.min_provable_sharpe`, tabella T8; Sharpe annualizzato con 365 giorni):

| campione | $K$ | $G_{\min}$ uni / bi | $SR_{\min}$ annuo uni / bi | crescita minima dimostrabile (Kelly pieno) |
|---|---|---|---|---|
| discovery, $T=1827$ g | 1 | 3,09 / 3,92 | 1,11 / 1,25 | 0,17 / 0,21 % al giorno |
| discovery | 10 | 5,84 / 6,66 | 1,53 / 1,63 | 0,32 / 0,36 |
| discovery | 100 | 8,54 / 9,34 | 1,85 / 1,93 | 0,47 / 0,51 |
| discovery | 1000 | 11,20 / 11,99 | 2,12 / 2,19 | 0,61 / 0,66 |
| validazione, $T=577$ g | 1 | 3,09 / 3,92 | 1,98 / 2,23 | 0,54 / 0,68 |
| validazione | 10 | 5,84 / 6,66 | 2,72 / 2,90 | 1,01 / 1,15 |

Potenza della sola validazione (una regola congelata, unilaterale al $5\,\%$): $35\,\%$ per uno Sharpe annuo vero di
$1$, $60\,\%$ per $1{,}5$, $81\,\%$ per $2$. L'obiettivo $+1\,\%$ al giorno composto ($g^\dagger=\log1{,}01$) a leva
di Kelly corrisponde a $SR=0{,}141$ al giorno ($2{,}70$ annuo): è dimostrabile in 311 giorni (unilaterale) o 394
(bilaterale) se cercato da solo, in 939 (bilaterale) se trovato fra 100 candidati. **Regione degli edge che esistono ma non sono
dimostrabili sul discovery**: Sharpe annuo vero sotto $1{,}1$ (da solo) o sotto $1{,}85$ (fra 100 prove).

### 6.2 Confronto con il deflated Sharpe ratio

**Proposizione 6.2 (calcolo DIMOSTRATO; il resto è lettura).** Il benchmark di Bailey–López de Prado sotto la nulla è
$SR_0=\sqrt{V[\widehat{SR}]}\;E[\max_K]$ con $E[\max_K]\approx(1-\gamma)\Phi^{-1}(1-\tfrac1K)+\gamma\Phi^{-1}(1-\tfrac1{Ke})$
(letto; `evidence.expected_max_null_sharpe`, che coincide con la simulazione a $0{,}03$) e $V[\widehat{SR}]=1/T$ al
primo ordine. Un candidato il cui Sharpe **vero** è pari al benchmark porta l'informazione
$G_0=T\,SR_0^2/2=\tfrac12(E\max_K)^2$:

| $K$ | 10 | 100 | 1000 | $10^6$ | $10^{12}$ |
|---|---|---|---|---|---|
| $E[\max_K]$ (errori standard) | 1,57 | 2,53 | 3,26 | 4,87 | 7,11 |
| $G_0$ (nat) | 1,24 | 3,20 | 5,30 | 11,85 | 25,31 |
| $G_0/\log K$ | 0,54 | 0,70 | 0,77 | 0,86 | 0,92 |

Poiché $E\max_K\sim\sqrt{2\log K}$, $G_0/\log K\to1$: **la soglia del deflated Sharpe e la soglia dell'ago
$G=\log K$ coincidono al primo ordine**, con convergenza lenta; ai $K$ realistici il benchmark sta sotto $\log K$,
dentro la fascia critica in cui $D$ vale una frazione di nat (tabella del §3).

*Che cosa aggiunge la frontiera.* (1) Il DSR è un test di significatività sul massimo **osservato**: controlla i falsi
positivi, non dice quale potenza si ha né che cosa può fare un'altra procedura. Il Teo. 3.1 è bilaterale e in unità
di crescita: nessuna procedura, test o regola di trading, ottiene più di $D$, e la mistura ottiene almeno
$(G-\log K)^+$. (2) Il DSR si applica *dopo* un backtest (richiede la varianza degli Sharpe provati e il numero
effettivo di prove); la frontiera si applica *prima*: dato il disegno (numero di eventi, dipendenza, varianza) e
l'effetto ipotizzato dice se quel disegno potrà mai dimostrare qualcosa (§6.5). (3) Nessuno dei due conta il costo
d'imparare: è il §4. Sono strumenti complementari, non alternativi.

### 6.3 Ampiezza con dipendenza trasversale: la legge di Grinold in nat

**Proposizione 6.3 (DIMOSTRATO).** In un periodo, $r=\mu+\varepsilon$ con $\varepsilon\sim N(0,\Sigma)$,
$\Sigma=D_\sigma RD_\sigma$ ($R$ matrice di correlazione dei residui), e previsioni $\mu_i=\iota\,\sigma_iz_i$ con
$z_i$ segnale standardizzato ($\iota$ = "IC") e $R_z:=E[zz^\top]$.
(a) L'informazione per periodo (= crescita massima = metà dello Sharpe massimo al quadrato) è
$$I=\tfrac12E[\mu^\top\Sigma^{-1}\mu]=\frac{\iota^2}2\operatorname{tr}(R^{-1}R_z)=:\frac{\iota^2}2\,BR_{\rm eff}.$$
(b) Con residui equicorrelati ($\rho$): $R_z=R\Rightarrow BR_{\rm eff}=N$; **segnale comune** ($R_z=\mathbf 1\mathbf 1^\top$,
"market timing") $\Rightarrow BR_{\rm eff}=\dfrac N{1+(N-1)\rho}<\dfrac1\rho$; **segnali idiosincratici** ($R_z=I$)
$\Rightarrow BR_{\rm eff}=\operatorname{tr}R^{-1}=\dfrac{N-1}{1-\rho}+\dfrac1{1+(N-1)\rho}\ \ge N$.
(c) Il P&L di un portafoglio $w$ porta la frazione $TC^2=\dfrac{(w^\top\mu)^2}{w^\top\Sigma w\ \mu^\top\Sigma^{-1}\mu}\le1$
dell'informazione, con uguaglianza se e solo se $w\propto\Sigma^{-1}\mu$.
(d) *Studi per evento.* $n$ esiti di media $\bar\mu$ e deviazione standard $\sigma_e$, raggruppati in giorni di
numerosità $m_d$ con correlazione $\rho_w$ dentro il giorno e indipendenti fra giorni:
$$\operatorname{Var}(\text{media})=\frac{\sigma_e^2}n\,\mathrm{deff},\qquad\mathrm{deff}=1+\rho_w\Big(\frac{\sum_dm_d^2}n-1\Big),\qquad
G=\frac{n}{\mathrm{deff}}\cdot\frac{(\bar\mu/\sigma_e)^2}2 .$$
*Dim.* (a) $D(N(\mu,\Sigma)\Vert N(0,\Sigma))=\tfrac12\mu^\top\Sigma^{-1}\mu$, raggiunto come crescita da
$\pi=\Sigma^{-1}\mu$ (regime quadratico); $\mu^\top\Sigma^{-1}\mu=\iota^2z^\top R^{-1}z$ e si prende la media. (b)
$R^{-1}=\frac1{1-\rho}\big[I-\frac{\rho}{1+(N-1)\rho}\mathbf 1\mathbf 1^\top\big]$ (Sherman–Morrison). (c) Cauchy–Schwarz
nel prodotto scalare di $\Sigma$. (d) $\operatorname{Var}(\sum)=\sigma_e^2[n+\rho_w\sum_dm_d(m_d-1)]$. $\square$
(a)–(c) sono la legge fondamentale di Grinold ($IR=IC\sqrt{BR}$), la sua correzione per scommesse correlate e il
*transfer coefficient* di Clarke–de Silva–Thorley, riscritti come informazione (fonti non rilette, §1).

*Numeri (correlazione media a coppie misurata sul discovery, §6.5).* Con $\rho=0{,}55$ e $N=249$ (2024): un segnale
comune vale $BR_{\rm eff}=1{,}81$ scommesse indipendenti per periodo; segnali idiosincratici ne valgono $551$. Con
$N=15$, $\rho=0{,}72$ (2020): $1{,}35$ contro $50$. **Un segnale di market timing su 250 perpetual vale meno di due
scommesse; uno idiosincratico, coperto dal fattore comune, ne vale più di $N$.** È la leva più grande di tutto il
documento sulla dimostrabilità, e la usa la specifica S1 del §8.

### 6.4 Non stazionarietà: quale $T$ conta

**Proposizione 6.4 (filtro adattato; DIMOSTRATO).** Se l'edge ha profilo $\theta_t$ (media per periodo, rumore
$\sigma$), l'informazione è $G=\sum_t\theta_t^2/(2\sigma^2)$ (Teo. 5.1) e la media campionaria non pesata ne porta la
frazione $\bar\theta^2/\overline{\theta^2}\le1$; il filtro adattato (pesi $\propto\theta_t$) la porta tutta.
*Dim.* La media ha valore atteso $\bar\theta$ e varianza $\sigma^2/T$: informazione $T\bar\theta^2/(2\sigma^2)$;
Cauchy–Schwarz. $\square$ Per un edge che decade esponenzialmente osservato per $T=3\tau$ la frazione è $0{,}60$; per
un edge vivo solo in una frazione $f$ del tempo è $f$. **Il $T$ della Prop. 6.1 è la vita informativa, non il
calendario**: aggiungere anni in cui l'edge non c'è diluisce la media senza aggiungere informazione, e dividere il
campione in sottoperiodi per "cercare dove funziona" moltiplica $K$ (un profilo ignoto fra $m$ costa $\log m$ nat,
Oss. 5.4).

### 6.5 Calibrazione sul periodo discovery e cancello a priori di un disegno

**Che cosa è stato letto.** Solo il periodo discovery ($2020$-$01$-$01\le t<2025$-$01$-$01$) di `explore_v1`, attraverso
`research.datakit.loader.load`, e solo **grandezze ancillari** (volatilità, correlazioni, base perp–spot, conteggi e
raggruppamento degli eventi). **Nessun rendimento successivo a un evento è stato calcolato o guardato.** Script e
uscite: `docs/research/frontier/calibration_discovery_{markets,events,basis}.{py,json}`.

| Grandezza (discovery) | Valore |
|---|---|
| perpetual con dati | 391 (di 651 nell'universo) |
| deviazione standard oraria mediana, per anno 2020…2024 | 1,16 %; 1,84 %; 1,25 %; 0,94 %; 1,20 % |
| deviazione standard giornaliera mediana, 2020…2024 | 5,8 %; 8,5 %; 5,9 %; 4,5 %; 5,7 % |
| correlazione media a coppie (rendimenti orari), 2020…2024 | 0,72; 0,59; 0,62; 0,53; 0,55 (giornalieri: 0,76; 0,59; 0,64; 0,53; 0,54) |
| gemelli spot con correlazione oraria $\ge0{,}9$ | 296–317 secondo la regola; correlazione mediana 0,996 |
| base $b=\log P^{\rm perp}-\log P^{\rm spot}$ (Open orari, 260 gemelli) | mediana $-2$ bp; deviazione standard robusta 10 bp; autocorrelazione 0,73 (1 h), 0,65 (8 h), 0,60 (24 h), 0,51 (72 h) |
| deviazione standard della variazione di base a 24 h | 0,107 %, cioè l'1,75 % di quella del rendimento a 24 h (6,3 %) |

Eventi di funding estremo, con **la stessa definizione del codice F1** (`crypto.events.extreme_flags` sul quantile
proprio *expanding*, almeno 270 liquidazioni precedenti, declustering a 24 h, ingresso una barra dopo):

| cella | eventi | simboli | giorni con eventi | $\sum_dm_d^2/n$ | max in un giorno | funding mediano | base all'ingresso: mediana (q10; q25) |
|---|---|---|---|---|---|---|---|
| `p1_lo` | 4635 | 315 | 1163 | 10,8 | 82 | $-0{,}081\,\%$ | $-0{,}12\,\%$ ($-0{,}56$; $-0{,}25$), negativa nell'86 % |
| `p1_hi` | 4771 | 290 | 357 | 48,8 | 148 | $+0{,}064\,\%$ | $+0{,}16\,\%$ |
| `p5_lo` | 21 178 | 340 | 1508 | 32,2 | 98 | $-0{,}027\,\%$ | $-0{,}10\,\%$ |
| `p5_hi` | 13 557 | 328 | 653 | 86,7 | 236 | $+0{,}053\,\%$ | $+0{,}15\,\%$ |

**Cancello a priori** (`evidence.design_gate`; tabella T11). Dato un disegno e un effetto *ipotizzato*, si calcola
$G=n\,s^2/(2\,\mathrm{deff})$ e lo si confronta con $G_{\min}+\log K$ **prima** di guardare gli esiti. Per l'effetto
riferito dall'utente ($+0{,}48\,\%$ per evento, quasi tutto carry) sulla cella `p1_lo`, unilaterale al $5\,\%$:

| disegno | $\mathrm{deff}$ | $n_{\rm eff}$ | $G$ (nat) | potenza | verdetto |
|---|---|---|---|---|---|
| rendimento totale non coperto, $\sigma_e=8\,\%$, $\rho_w=0{,}55$ | 6,4 | 727 | 1,31 | 49 % | NON DIMOSTRABILE |
| idem, $\sigma_e=5{,}7\,\%$ | 6,4 | 727 | 2,58 | 73 % | NON DIMOSTRABILE ($<3{,}09$) |
| idem sulla validazione (577 g, stessa frequenza di eventi) | 6,4 | 230 | 0,41–0,82 | 23–36 % | NON DIMOSTRABILE |
| stessi eventi, **coperti dal mercato** ($\rho_w\approx0{,}05$, $\sigma_e\sqrt{1-0{,}55}$), se l'effetto è idiosincratico | 1,5 | 3114 | 24,5 | $\approx100\,\%$ | DIMOSTRABILE |
| idem con effetto $0{,}2\,\%$ | 1,5 | 3114 | 4,3 | 90 % | DIMOSTRABILE |
| `p1_hi` non coperto, $\sigma_e=8\,\%$ | 27 | 175 | 0,31 | 20 % | NON DIMOSTRABILE |

($\rho_w$ e $\sigma_e$ sono **ipotesi** di calibrazione: $\rho_w$ = correlazione media a coppie, $\sigma_e$ = volatilità
giornaliera mediana o un valore più alto per gli stati estremi; la specifica S2 del §8 li misura.) Tre conseguenze:

1. **L'effetto $+0{,}48\,\%$ misurato sul rendimento totale non coperto sta sotto la frontiera del discovery**
   ($G\approx1{,}3$–$2{,}6$ nat): una statistica $t$ robusta ai cluster di $1{,}6$–$2{,}3$ è ciò che un effetto *vero* di
   quella taglia produrrebbe tipicamente. In quella valuta "esiste forse, ma non è dimostrabile": la soglia è
   $\bar\mu/\sigma_e\ge0{,}092$, cioè $0{,}53\,\%$ per evento a $\sigma_e=5{,}7\,\%$ e $0{,}74\,\%$ a $8\,\%$.
2. **Una regola F1 non coperta congelata oggi ha il 64–77 % di probabilità di fallire la validazione anche se
   l'effetto è vero e stabile.** Un fallimento non lo confuterebbe e un successo sarebbe poco più di un lancio di
   moneta: è il disegno a essere sbagliato, non necessariamente l'edge.
3. **Gli stessi eventi, misurati in una valuta a bassa varianza** (eccesso sul mercato, oppure differenza appaiata
   perp–spot), portano 10–20 volte più informazione (Prop. 6.3(b),(d)): lì la domanda non è più "c'è?" ma "di che cosa
   è fatto e su quale strumento resta positivo al netto?", che è il §7.

## 7. Trasferibilità: il segnale si vede su A, si esegue su B

A è lo strumento dove il segnale nasce e l'edge è stato misurato (per esempio un perpetual Binance); B quello su cui
si può eseguire (lo spot dello stesso asset, o un future regolamentato). Su un orizzonte $h$ e per una posizione
lunga: rendimento totale $R^\bullet=r^\bullet+k^\bullet$, con $r^\bullet$ log-rendimento di prezzo e $k^\bullet$ flussi
(funding ricevuto da un long sul perpetual; $0$ sullo spot; rendimento di roll su un future a scadenza). **Base**
$b_t:=\log P^A_t-\log P^B_t$, e identicamente $r^A-r^B=b_{t+h}-b_t=:\Delta b$.

**Proposizione 7.1 (decomposizione esatta; DIMOSTRATO, identità).** Per ogni stato $x$ del segnale,
$$E[R^B\mid x]\;=\;E[R^A\mid x]\;-\;E[k^A\mid x]\;-\;E[\Delta b\mid x]\;+\;E[k^B\mid x].$$
In parole: *edge su B = edge su A − carry di A − convergenza attesa della base + carry di B*
(`transfer.decomposition`; l'identità vale anche campione per campione, e uno scarto numerico non nullo segnala gambe
disallineate). **Osservazione statistica:** la differenza $R^A-R^B=k^A-k^B+\Delta b$ ha la variabilità della *base*,
non del prezzo: a 24 h la deviazione standard di $\Delta b$ è l'$1{,}75\,\%$ di quella di $r$ (§6.5), quindi la
differenza appaiata porta per evento $\approx3000$ volte l'informazione del livello. **Di che cosa è fatto un edge si
può stabilire con precisione anche quando la sua esistenza in livello non è dimostrabile.**

**Corollario 7.2 (il carry non si trasferisce, e la convergenza cambia il segno; DIMOSTRATO).** Sia B lo spot
($k^B=0$) e $\lambda(x):=-E[r^B\mid x]/E[\Delta b\mid x]$ la **quota di convergenza fatta dallo spot**. Allora
$$E[r^A\mid x]=(1-\lambda)\,E[\Delta b\mid x],\qquad E[r^B\mid x]=-\lambda\,E[\Delta b\mid x].$$
In particolare, se l'edge su A è "tutto carry" ($E[r^A\mid x]=0$, cioè $\lambda=1$): $E[R^B\mid x]=-E[\Delta b\mid x]$.
Se la media condizionata della base rientra, $E[b_{t+h}\mid\mathcal F_t]=\bar b+\varphi_h(b_t-\bar b)$:
$$E[r^B\mid x]=\lambda\,(1-\varphi_h)\,(b_t-\bar b)\ \overset{\lambda=1}{=}\ (1-\varphi_h)(b_t-\bar b),$$
**negativo quando il perpetual è a sconto** ($b_t<\bar b$), che è proprio lo stato in cui il funding è negativo e il
long sul perpetual incassa. *Dim.* Prop. 7.1 con $r^A-r^B=\Delta b$. $\square$ I due casi polari: $\lambda=1$ ("il
perpetual ha ragione": lo spot scende fino al perpetual) e $\lambda=0$ ("lo spot ha ragione": il prezzo del perpetual
risale e il long incassa carry **e** convergenza).

*Verifica su un mercato sintetico a due gambe (VERIFICATO NUMERICAMENTE, `test_frontier_transfer.py`, T14):* base AR(1)
con $\varphi=0{,}9$, decile più basso della base ($-32$ bp): convergenza $+3{,}2$ bp, carry del long $+4{,}0$ bp. Con
$\lambda=1$: prezzo del perpetual $-0{,}01$ bp, **spot $-3{,}23$ bp** (previsto $-3{,}22$); con $\lambda=0$: perpetual
$+3{,}21$ bp, spot $-0{,}01$. Sugli stessi eventi il rendimento totale è positivo sul perpetual e negativo sullo spot.

**Teorema 7.3 (trasferimento attraverso un fattore comune; DIMOSTRATO).** Sia $r^B=\beta_BF+e_B$ con
**(H-F)** $E[e_B\mid F,X]=0$: il segnale informa su B solo attraverso il fattore $F$. Allora
$$E[r^B\mid X]=\beta_B\,E[F\mid X],\qquad\eta^2(r^B\mid X)=\rho^2(F,r^B)\;\eta^2(F\mid X).$$
*Dim.* Torre: $E[r^B\mid X]=\beta_BE[F\mid X]+E[E[e_B\mid F,X]\mid X]$. Da $E[e_B\mid F]=0$:
$\operatorname{Cov}(F,r^B)=\beta_B\operatorname{Var}F$, quindi $\rho^2=\beta_B^2\operatorname{Var}F/\operatorname{Var}r^B$ e
$\eta^2(r^B\mid X)=\beta_B^2\operatorname{Var}(E[F\mid X])/\operatorname{Var}r^B=\rho^2\eta^2(F\mid X)$. $\square$

Conseguenze. (i) Se A stesso è (quasi) il fattore: $\eta^2_B=\rho^2_{AB}\,\eta^2_A$. Con la correlazione oraria
perpetual–spot mediana $0{,}996$ un segnale **direzionale** arriva allo spot gemello per il $99{,}2\,\%$. (ii) Verso un
future su BTC o ETH: un segnale *specifico di un'altcoin* riguarda la parte idiosincratica, che ha correlazione nulla
con il future, e non si trasferisce affatto; un segnale *di mercato* si trasferisce con $\rho^2(F,\text{BTC})$, ma vale
$BR_{\rm eff}<2$ (Prop. 6.3(b)). (iii) In crescita (CT Cor. 4.7, forma gaussiana): su B il tetto è
$\frac{\eta_B^2}{2(1-\eta_B^2)}\Lambda\big(c_B/(\eta_B\sigma_B)\big)$: la perdita di trasferimento è il fattore
$\rho^2\,\Lambda(k_B)/\Lambda(k_A)$, e a decidere è il rapporto costo/segnale **su B**, $k_B=c_B/(\eta_B\sigma_B)$.

*Controesempi fuori da (H-F)* (`test_counterexamples_outside_the_factor_hypothesis`): (a) segnale sulla gamba
specifica di A (la base): A è prevedibile ($\eta^2>0{,}05$), B no ($<10^{-4}$); (b) segnale sul rumore proprio di B:
$\eta^2_B>0{,}05$ mentre $\rho^2\eta^2_F=0$. L'ipotesi è necessaria nei due versi. *Perché $\eta^2$ e non
l'informazione mutua:* una contrazione del tipo $I(X;r^B)\le\rho^2I(X;F)$ è falsa in generale (la costante giusta è
quella di ipercontrattività: Anantharam et al., riassunto letto); per coppie gaussiane e informazione piccola
$I\approx\eta^2/2$ e le due letture coincidono (DERIVATO).

**Proposizione 7.4 (di quanto possono differire le medie condizionate; DIMOSTRATO).** Se $\Delta b$ è sub-gaussiana
di parametro $v_b$:
$$\big\lvert E[r^A\mid x]-E[r^B\mid x]-E\Delta b\big\rvert\le\sqrt{2\,v_b\,D\big(P_{\Delta b\mid x}\Vert P_{\Delta b}\big)},\qquad
E_X\big(\mu_A-\mu_B-E\Delta b\big)^2\le2\,v_b\,I(X;\Delta b),$$
e inoltre $I(X;r^B)\le I(X;r^A)+I(X;\Delta b\mid r^A)$.
*Dim.* $\mu_A(x)-\mu_B(x)=E[\Delta b\mid x]$ e CT Prop. 4.4 applicata a $\Delta b$; regola della catena con
$r^B=r^A-\Delta b$. $\square$ Con $\sqrt{v_b}\approx0{,}107\,\%$ a 24 h: un segnale che porta $0{,}01$ nat sulla
variazione di base separa le due medie condizionate di al più $0{,}015\,\%$ in media quadratica. **Due strumenti legati
da arbitraggio hanno la stessa media condizionata di prezzo a meno di (volatilità della base)$\times\sqrt{2\,I}$**: ciò
che riguarda il prezzo comune passa; ciò che è carry o base no.

### 7.1 Conseguenze per l'esecuzione (utente retail in Italia)

| Strumento B | Che cosa arriva dell'edge visto sul perpetual | Vincoli e costi | Ampiezza |
|---|---|---|---|
| spot gemello, solo lungo | la parte di **prezzo** ($\rho^2\approx0{,}99$); il carry no; la convergenza della base entra **col segno** (Cor. 7.2) | costo di andata e ritorno $2\times$ commissione taker spot $+$ spread (commissione spot: `null` in `fees.json`, quindi **ignota**: nessun netto senza quel dato); solo lungo: di segnali simmetrici si usa metà dell'informazione ($E(\mu^+)^2=\tfrac12E\mu^2$) | $N$ nomi, ma non coperti: $BR_{\rm eff}$ del segnale comune |
| future regolamentato su BTC/ETH (via IBKR) | solo i segnali **di mercato**; i segnali specifici delle altcoin non passano (Teo. 7.3(ii)) | lungo e corto; base e roll propri del future ($k^B\ne0$); disponibilità e costi per un cliente retail italiano **non verificati** | 2 nomi: $BR_{\rm eff}\approx1{,}3$–$1{,}8$ |
| spot dell'altcoin lungo $+$ future BTC/ETH corto come copertura | segnali **idiosincratici** di prezzo, con il fattore comune tolto a meno dell'errore di beta | due gambe di costo; varianza residua $(1-\rho^2_{\text{alt,BTC}})\sigma^2$ | è l'unica configurazione che dà accesso alla leva $\operatorname{tr}R^{-1}\ge N$ della Prop. 6.3 |

**Verdetto teorico sull'effetto F1.** Per il Cor. 7.2, un edge che sul perpetual è "quasi tutto carry" **non si
trasferisce** né allo spot né a un future a scadenza: sullo spot, negli stessi eventi, la teoria prevede un rendimento
medio pari a *meno* la convergenza della base (qualche punto base fino a qualche decimo di punto percentuale, §8 S1),
non $+0{,}48\,\%$. Ciò che potrebbe trasferirsi è solo un'eventuale componente di **prezzo** idiosincratica, che la
misura non coperta non può né vedere né escludere (§6.5) e che la specifica S1 isola.

## 8. Ponte verso i dati: previsioni falsificabili e specifiche di test

Le specifiche sono scritte per essere eseguite da un altro modello sul dataset `explore_v1`. Qui **non** è stato
eseguito nessuno di questi test: gli unici numeri letti dai dati sono le grandezze ancillari del §6.5.

### 8.0 Regole comuni a tutte le specifiche

1. **Lettura.** Solo `research.datakit.loader.load(kind, symbols, period="discovery")`
   ($2020$-$01$-$01\le t<2025$-$01$-$01$). Tipi presenti in `explore_v1` com'è stato consegnato: `klines_perp`,
   `klines_spot`, `funding`. Il tipo `metrics` (open interest) **non c'è** (fase B dell'export non chiusa nel
   `MANIFEST.json`): nessuna specifica lo usa. La validazione ($2025$-$01$-$01\le t<2026$-$08$-$01$) si legge solo con
   `trial_id=` l'`entry_hash` di una prova **congelata** nel registro (`config["frozen"] is True`) e solo se il cancello
   S5 è superato. I dati dal $2026$-$08$-$01$ sono vietati (il caricatore solleva `HoldoutViolation`).
2. **Eventi** (identici al codice F1, nessuna nuova definizione): per ogni simbolo
   `ct = crypto.f1.carry.normalize_settlement_ms(calc_time)`, `rt = last_funding_rate`,
   `hi, lo = crypto.events.extreme_flags(rt, p/100, min_history=270, mode="expanding")`, declustering
   `crypto.events.decluster(ct[flag], 24 h)`, ingresso all'Open della barra oraria `entry = (ct // 1h) * 1h + 1h`,
   uscita all'Open di `entry + H` ore. Cella primaria: $p=1$, coda `lo`, $H=24$. Gli eventi con uscita
   $\ge2025$-$01$-$01$ sono esclusi.
3. **Gemello spot valido**: correlazione dei log-rendimenti orari (Close) perpetual/spot $\ge0{,}9$ sulle barre comuni
   **precedenti l'ingresso** ($\ge200$): è la regola F1 resa causale.
4. **Grandezze per evento $i$** (log-rendimenti fra Open d'ingresso e Open d'uscita):
   $r^A_i$ (perpetual), $r^B_i$ (spot), $k_i=-$`crypto.events.carry_long(ct, rt, entry, H)` (funding **ricevuto** dal
   long: la funzione restituisce quello pagato), $\Delta b_i=r^A_i-r^B_i$, $b_i$ = base all'ingresso,
   $m_i$ = log-rendimento di `BTCUSDT` (perpetual) sulla stessa finestra, $\hat\beta_i$ = pendenza OLS dei rendimenti
   orari dello spot su quelli di BTC nelle 720 barre precedenti l'ingresso, $h_i=r^B_i-\hat\beta_im_i$ (**spot coperto**;
   il perpetual BTC fa da proxy del future regolamentato: la differenza è la variazione di base del future, non
   misurabile su questo dataset e dichiarata tale). Per $i=$ BTC stesso $h_i$ non è definito: escluso e contato.
5. **Esecuzione taker pessimistica.** Prezzi all'Open orario; costo di andata e ritorno per gamba
   $=2f+S$, con $S$ = media dei proxy di Corwin–Schultz e Abdi–Ranaldo sulle 24 barre chiuse prima dell'ingresso
   (`crypto.f1.spread.trailing_spreads` e `combine`), e in più lo scenario di stress $2f+2S$. Commissioni: perpetual
   $f=0{,}0005$ (`crypto/fees.json`); **spot: `null` in `fees.json`**, quindi per regola del repository nessun netto
   senza che l'utente lo inserisca: si riportano il lordo, la commissione di pareggio e, etichettato come *ipotesi*,
   lo scenario $f_{\rm spot}=0{,}001$; gamba di copertura (future): costo parametrico $c_{\rm fut}$, scenari $0$,
   $0{,}001$, $0{,}002$ per andata e ritorno. Evento senza proxy di spread: escluso dai netti e contato, mai riempito.
6. **Inferenza.** Statistica = media sugli eventi; errore standard = deviazione standard del **bootstrap a blocchi di 7
   giorni UTC** (i blocchi contengono tutti gli eventi con ingresso in quei giorni; $B=2000$, seme $20261113$): copre
   sia la dipendenza dentro il giorno sia la sovrapposizione delle finestre di 24–72 h fra giorni contigui. $t$ =
   media/errore standard. Si riportano sempre $n$, il numero di giorni con eventi, $\sum_dm_d^2/n$, l'effetto minimo
   rilevabile $(z_{0,95}+z_{0,80})\times$ES e i conteggi degli esclusi per motivo.
7. **Registro.** Ogni esecuzione aggiunge una riga con
   `research.registry.append_trial("frontier.S<k>", label="exploratory", config=..., dataset_window=..., metrics=...)`.
   La famiglia di prove di questo documento è dichiarata qui: 5 specifiche, endpoint primari P1a, P1c, P2, P3, P4
   ($K=5$); dentro ogni specifica gli endpoint secondari passano per Benjamini–Hochberg a $q=0{,}10$.

### 8.1 Elenco delle previsioni

| ID | Risultato | Previsione | Che cosa la falsifica |
|---|---|---|---|
| **P1a** | Cor. 7.2 | dopo un funding estremo negativo la base rientra: $E[\Delta b\mid\texttt{p1\_lo}]>0$, fra $+0{,}03\,\%$ e $+0{,}25\,\%$ a 24 h | $t(\overline{\Delta b})<-1{,}645$ (la base si allarga) |
| **P1b** | Prop. 7.1 | la parte non trasferibile $\overline{k+\Delta b}$ è positiva ed è $\ge$ l'$80\,\%$ dell'edge totale sul perpetual | limite superiore al $95\,\%$ di $\overline{k+\Delta b}$ sotto l'$80\,\%$ di $\overline{R^A}$ con $\overline{R^A}>0$ |
| **P1c** | Cor. 7.2, Prop. 6.3 | lo spot coperto negli stessi eventi **non** ha media positiva oltre i costi: $E[h]\le0$, $\hat\lambda\in[0{,}5;1{,}5]$ | limite inferiore unilaterale al $95\,\%$ di $\bar h$ maggiore del costo di andata e ritorno (allora esiste una componente di prezzo eseguibile) |
| **P2** | Prop. 6.3(d) | $\mathrm{VR}:=\widehat{\operatorname{Var}}_{\rm blocchi}/\widehat{\operatorname{Var}}_{\rm iid}$ della media di $R^A$ in `p1_lo` fra 4 e 9; per $h$ sotto 2; rapporto d'informazione coperto/non coperto $\ge5$ | $\mathrm{VR}(R^A)<2$ o $>15$; rapporto d'informazione $<3$ |
| **P3** | Teo. 4.4(a), 4.5(iii) | la frazione di regole placebo mai scambiate dal filtro di Bayes con costo è $\le e^{-d}$ | frazione $>2e^{-d}$ |
| **P4** | Teo. 3.1, Cor. 3.3 | il vincitore fra $K$ celle si restringe fuori campione: $\hat s_{\rm OOS}/\hat s_{\rm IS}\le\sqrt{(1-\log K_{\rm eff}/\hat G_{\rm IS})^+}$ a meno del rumore, con $K_{\rm eff}\in[4,12]$ | rapporto medio $>0{,}9$ con $\hat G_{\rm IS}<\log12$ |
| **P5** | Prop. 6.1, §6.5 | una regola F1 **non coperta** congelata oggi ha potenza $\le40\,\%$ in validazione | potenza calcolata con i parametri misurati da S2 $>80\,\%$ |

### 8.2 S1 — Decomposizione appaiata perpetual/spot degli eventi `p1_lo` (**da eseguire per prima**)

- **Che cosa decide.** Di che cosa è fatto l'effetto F1 (carry, convergenza, prezzo), se una sua parte arriva allo
  spot, e se esiste una componente di prezzo idiosincratica eseguibile come "spot lungo + future BTC corto".
- **Dati.** `funding`, `klines_perp`, `klines_spot`, discovery; simboli con gemello valido (§8.0.3).
- **Calcolo.** Per ogni evento le grandezze di §8.0.4; poi le medie con il loro errore standard (§8.0.6) di:
  $R^A=r^A+k$, $r^A$, $k$, $\Delta b$, $k+\Delta b$, $r^B$, $h$; la regressione di $\Delta b_i$ su $b_i-\tilde b_i$
  ($\tilde b_i$ = mediana della base del simbolo sulle 720 barre precedenti) per stimare $1-\varphi_{24}$
  condizionato all'evento; $\hat\lambda=-\bar h/\overline{\Delta b}$ con intervallo bootstrap; identità di controllo
  $\max_i\lvert r^A_i-r^B_i-\Delta b_i\rvert<10^{-12}$.
- **Ipotesi nulle, statistiche, soglie.**

| Endpoint | $H_0$ | Statistica | Esito |
|---|---|---|---|
| P1a (primario) | $E[\Delta b]\le0$ | $t(\overline{\Delta b})$ | $t>2{,}33$: confermata; $t<-1{,}645$: falsificata; altrimenti indeterminata (riportare l'effetto minimo rilevabile) |
| P1b | $E[k+\Delta b]\le0$ | $t(\overline{k+\Delta b})$ e rapporto $\overline{k+\Delta b}/\overline{R^A}$ con intervallo | misura di composizione: errore standard atteso dell'ordine di $0{,}01$–$0{,}02\,\%$ |
| P1c (primario, decisivo) | $E[h]\le c_{\rm RT}$, con $c_{\rm RT}=(2f_{\rm spot}+S_{\rm spot})+c_{\rm fut}$ | $t_c=(\bar h-\bar c_{\rm RT})/\mathrm{ES}(\bar h)$ | $t_c>1{,}645$ nello scenario di stress: **candidato eseguibile** (si passa a S5); limite superiore al $95\,\%$ di $\bar h$ sotto $\bar c_{\rm RT}$: **F1 chiuso per lo spot** |
| secondari | — | le stesse medie per $H=8$, $72$; per `p5_lo`; per anno; per terzile di $b_i$ | descrittivi, BH a $q=0{,}10$ |

- **Potenza attesa (dal §6.5, prima di guardare gli esiti).** $\mathrm{ES}(\bar h)\approx3{,}8\,\%/\sqrt{3100}\approx0{,}07\,\%$:
  effetto minimo rilevabile $\approx0{,}17\,\%$, **sotto** un costo di andata e ritorno realistico ($0{,}2$–$0{,}3\,\%$).
  Quindi P1c decide in entrambi i versi: o trova una componente di prezzo più grande dei costi, o la esclude. Per
  confronto $\mathrm{ES}(\overline{r^B})\approx0{,}2$–$0{,}3\,\%$: il livello non coperto non decide nulla.
- **Che cosa dice la teoria.** Edge "quasi tutto carry" $\Rightarrow\lambda\approx1$, $E[h]\approx-E[\Delta b]\le0$:
  P1c non rifiutata, F1 chiuso per lo spot. Se invece P1c è rifiutata, la premessa empirica ("quasi tutto carry") era
  un artefatto della bassa potenza della misura non coperta, e c'è un edge di prezzo trasferibile.

### 8.3 S2 — Effetto di disegno e ampiezza (solo varianze)

- **Dati e calcolo.** Gli stessi eventi di S1 (anche `p1_hi`). Per $y\in\{R^A,r^B,h,\Delta b\}$:
  $\hat\sigma_e=\operatorname{sd}(y_i)$; $\widehat{\operatorname{Var}}_{\rm iid}=\hat\sigma_e^2/n$;
  $\widehat{\operatorname{Var}}_{\rm blocchi}$ dal bootstrap di §8.0.6; $\mathrm{VR}$ = rapporto;
  $\hat\rho_w=(\mathrm{VR}-1)/(\sum_dm_d^2/n-1)$; informazione per unità di effetto al quadrato
  $\mathcal I(y)=1/\widehat{\operatorname{Var}}_{\rm blocchi}(\bar y)$.
- **Previsioni (P2).** $\mathrm{VR}(R^A,\texttt{p1\_lo})\in[4,9]$, $\mathrm{VR}(R^A,\texttt{p1\_hi})\in[15,40]$,
  $\mathrm{VR}(h)<2$, $\operatorname{sd}(h)/\operatorname{sd}(r^B)\in[0{,}55;0{,}8]$, $\mathcal I(h)/\mathcal I(r^B)\ge5$
  (atteso 9–19), $\mathcal I(\Delta b)/\mathcal I(r^A)\ge500$.
- **Soglia d'esito.** Falsificata se $\mathrm{VR}(R^A,\texttt{p1\_lo})<2$ o $>15$, o se $\mathcal I(h)/\mathcal I(r^B)<3$.
  In quel caso i numeri del §6.5 vanno rifatti con $\hat\rho_w$ e $\hat\sigma_e$ misurati (il cancello resta valido:
  è una formula, non una stima). Nessun test sulle medie: questa specifica non consuma evidenza sull'esistenza dell'edge.

### 8.4 S3 — Placebo: il filtro di Bayes con costo su regole false

- **Scopo.** Verificare su rendimenti veri (code pesanti, dipendenza) che il Teo. 4.4(a) regge: è la condizione per
  usare il filtro del §4 come regola d'ingresso prudente.
- **Costruzione.** $K=200$ regole placebo: gli istanti degli eventi `p1_lo` di **tutti** i simboli traslati
  circolarmente dello stesso ritardo $\ell_j=30+1{,}5\,j$ giorni ($j=1..200$), così il raggruppamento per giorno resta
  e l'allineamento con i rendimenti no. Per ogni placebo la sequenza per giorno-evento
  $x_d$ = media sugli eventi del giorno di $R^A_i$ lordo.
- **Filtro** (tempo discreto, causale): edge creduto $\theta_b=0{,}0048$, costo per scommessa
  $c_b=2f+\bar S$ (perpetual), $\kappa=c_b/\theta_b$, $p_0=0{,}1$; $\hat\sigma_d$ = deviazione standard *expanding* di
  $x$ (almeno 60 giorni-evento, prima nessun aggiornamento);
  $\Lambda\leftarrow\Lambda+\theta_bx_d/\hat\sigma_d^2-\theta_b^2/(2\hat\sigma_d^2)$; "scambiato" se
  $\operatorname{logit}^{-1}\Lambda\ge\kappa$ almeno una volta.
- **$H_0$, statistica, soglia.** $H_0$: $P(\text{scambiato})\le e^{-d}$, $d=\operatorname{logit}\kappa-\operatorname{logit}p_0$
  (con $\kappa\approx0{,}4$: $e^{-d}\approx0{,}17$). Statistica: frazione $\hat F$ di placebo scambiati. I placebo
  sono dipendenti (ritardi vicini): si usa un numero efficace prudente $K/4$. **P3 falsificata se
  $\hat F>2e^{-d}$**; in tal caso il filtro gaussiano non è calibrato su questi dati e va usata una verosimiglianza
  robusta (Oss. 4.8(b)). Secondario: lo stesso con $x_d$ costruito su $h$ (coperto), dove la previsione è più stretta.

### 8.5 S4 — Restringimento per selezione fra celle

- **Famiglia.** Le 12 celle F1: $p\in\{1,5\}\times$ coda $\in\{\texttt{lo},\texttt{hi}\}\times H\in\{8,24,72\}$,
  direzione *fade*, endpoint $x_d$ = media per giorno-evento del netto sul perpetual (prezzo $+$ carry $-2f-S$).
- **Procedura.** $B=200$ divisioni casuali dei simboli in due metà (seme $20261113$). Selezione: metà $\mathcal A$,
  periodo 2020-01..2022-06; valutazione: metà $\mathcal B$, periodo 2022-07..2024-12. In selezione
  $\hat s_k=\bar x/\operatorname{sd}(x)$, $\hat G_k=n_{\rm giorni}\hat s_k^2/2$, vincitore
  $k^*=\arg\max\hat G_k$ fra le celle con $\bar x>0$; in valutazione $\hat s^{\rm OOS}_{k^*}$.
- **Previsione (P4).** $\rho:=\operatorname{media}_B\big(\hat s^{\rm OOS}_{k^*}/\hat s^{\rm IS}_{k^*}\big)\le
  \sqrt{(1-\log K_{\rm eff}/\overline{\hat G_{\rm IS}})^+}+2\,\mathrm{ES}$, con $K_{\rm eff}\in[4,12]$ (le celle si
  sovrappongono: Oss. 3.5). **Falsificata se $\rho>0{,}9$ con $\overline{\hat G_{\rm IS}}<\log12=2{,}48$**: vorrebbe
  dire che le celle non sono una famiglia "ad ago" ma copie dello stesso effetto ($K_{\rm eff}\approx1$), che è a sua
  volta un'informazione utile. Una sola storia: l'esito è descrittivo, non confermativo.

### 8.6 S5 — Cancello a priori e congelamento per la validazione

Procedura, non test. Prima di congelare una regola per la validazione:
1. con $\hat\rho_w$, $\hat\sigma_e$ di S2 e l'effetto stimato in S1 **ridotto** per la selezione
   ($\hat s^2\to\hat s^2-2\log K/n_{\rm eff}$, Cor. 3.3, con $K$ = numero di righe del registro che hanno toccato quegli
   eventi) si calcola `evidence.design_gate(information_from_events(n_val, ...))`, dove $n_{\rm val}$ è il numero di
   eventi atteso in validazione alla frequenza del discovery;
2. si congela **solo** un endpoint con potenza prevista $\ge80\,\%$ (unilaterale al $5\,\%$): per l'effetto F1 questo
   esclude il rendimento totale non coperto (P5: potenza prevista 23–36 %) e ammette gli endpoint appaiati o coperti;
3. la riga congelata del registro contiene: definizione degli eventi, endpoint, costi, statistica, soglia, e la
   potenza prevista; solo allora `load(..., period="validation", trial_id=<entry_hash>)`.

**P5** è falsificata se, con i parametri misurati, la potenza della regola non coperta supera l'$80\,\%$: allora la
calibrazione del §6.5 era sbagliata per eccesso di prudenza, e lo si scrive nel registro.

### 8.7 Quale test per primo, e perché

**S1 (con S2 nello stesso passaggio).** (i) È l'unico test la cui risposta cambia la decisione dell'utente in entrambi
i versi: o chiude l'effetto F1 per gli strumenti accessibili, o trova una componente di prezzo eseguibile via spot più
future regolamentato. (ii) Ha la potenza che alla misura originale manca: errore standard $\approx0{,}07\,\%$ contro
$0{,}2$–$0{,}3\,\%$, per la Prop. 6.3. (iii) Costa un solo passaggio su dati già scaricati (klines e funding orari),
senza nuovi segnali e senza nuove soglie da scegliere: $K$ non cresce. (iv) Il suo esito fissa i parametri
($\rho_w$, $\sigma_e$, $\varphi_{24}$, $\lambda$) di tutte le altre specifiche.

## 9. Auto-verifica avversaria: che cosa ho provato a rompere

Per ogni risultato, il controesempio cercato ai margini delle ipotesi e l'esito. I test sono in
`backend/tests/test_frontier_*.py` (76 test, seed fissi, dati sintetici; nessuno è evidenza di mercato).

| Risultato | Attacco | Esito |
|---|---|---|
| Teo. 2.1 | riferimento che non è il numerario sotto la nulla (buy-and-hold di un prezzo senza deriva) | **l'ipotesi (N) è necessaria**: crescita positiva con informazione nulla (Oss. 2.2) |
| Teo. 2.1 | 300 mercati casuali con costo aleatorio; scommettitore di Bayes su 100 famiglie | violazione massima $\le10^{-12}$; il limite è raggiunto esattamente (non migliorabile) |
| Teo. 2.3 | 300 coppie di leggi, tutti i test di Neyman–Pearson; $D$ grande | i tre limiti reggono; per $D=8$ Pinsker è vuoto e Bretagnolle–Huber no. **Difetto trovato nel codice**: il test banale "rifiuta sempre" dava potenza $1-2\cdot10^{-16}$ per arrotondamento e divergenza binaria infinita; corretto (`size_and_power`) |
| Teo. 3.1(ii) | candidati non ortogonali ($K$ copie) | **(O) è necessaria**: $D=G$ contro un limite di $0{,}05$ |
| Teo. 3.1(i) | evidenza a grumi | il limite $(G-\log K)^+$ è corretto ma inutile ($0$ contro $D=1{,}6$): serve (iii), che è stretta entro l'$1\,\%$ |
| Cor. 3.2 | griglia $K\in\{2,\dots,10^{12}\}$, $G\in(0,3\log K+5]$, compresi i due lati di $G=\lambda/3$; $K=1$ | limite chiuso $\ge$ integrale ovunque; $D$ esatto fra i limiti in 7 casi; con $K=1$ nessuna penalità. **Nota**: il primo stimatore Monte Carlo di $D$ (variabile di controllo con coefficiente 1) era instabile per $K=10^4$ ($0{,}17\pm0{,}03$ contro $0{,}10$); sostituito con il coefficiente di regressione, stabile su tre semi |
| Teo. 4.2–4.3 | 25 coppie $(\kappa,p_0)$ fra cui $\kappa=0$, $\kappa=0{,}9$, $p_0=10^{-3}$, $p_0=0{,}95$; continuità in $p_0=\kappa$; $G$ finito | forme chiuse = quadratura a $10^{-8}$; i due rami coincidono in $p_0=\kappa$; $G=250$ riproduce i limiti a $10^{-6}$ |
| Teo. 4.2–4.4 | scommesse discrete invece della diffusione; orizzonti diversi | crescita e perdita entro l'errore Monte Carlo; il limite di Ville regge a ogni orizzonte; la formula continua sovrastima di poco gli attraversamenti (Oss. 4.8(a)) |
| Teo. 4.2–4.4 | ampiezza dell'edge creduta 4 volte quella vera | **fuori dalle ipotesi il risultato cade**: crescita negativa su un edge vero (Oss. 4.8(c)) |
| Teo. 4.5 | $K=1$; nessun candidato vero; $K$ fino a 160 | $K=1$ riproduce il Teo. 4.2. **Errore mio trovato dalla simulazione**: la prima versione di (iii) dava il limite $e^{-d}(K-1)/K$ anche quando nessun candidato è vero (per $K=1$: $0$, contro $0{,}33$ osservato); corretto in $e^{-d}$ |
| Teo. 5.1, Prop. 5.2 | profilo costante; a priori $\to1$ | riproduce il §4 e la frazione $F(\kappa_0)$ dell'oracolo a $2\cdot10^{-3}$ |
| Cor. 5.3 | 21 punti con $G\le d$ | crescita $\le$ oracolo $\times$ probabilità di primo passaggio $\le$ limite gaussiano, sempre |
| Prop. 6.1 | simulazione del test del rapporto di verosimiglianza ($4\cdot10^5$ estrazioni) | livello $0{,}050$, potenza $0{,}80$ a $G=G_{\min}$ |
| Prop. 6.2 | massimo simulato di $K$ nulli | benchmark entro $0{,}03$ errori standard per $K=10,100,1000$ |
| Prop. 6.3 | 200 portafogli casuali; solo lungo equipesato su un alfa lungo/corto; cluster simulati | $TC^2\le1$ sempre; $TC=0$ nel caso solo lungo; effetto di disegno entro il $3\,\%$ |
| Teo. 7.3 | segnale sulla gamba specifica di A; segnale sul rumore di B | **(H-F) è necessaria nei due versi** |
| Cor. 7.2 | mercato sintetico con $\lambda=1$ e $\lambda=0$ | previsioni entro l'errore campionario. Un errore di segno nella prima parametrizzazione del mercato sintetico è stato corretto prima dell'esecuzione (ora documentato nella docstring: $E[r^A\mid b]=(\text{carico}-(1-\varphi))(b-\bar b)$) |

## 10. Formalizzazione in Lean 4

`research/lean/Ceiling/Ceiling/Discovery.lean` (Lean 4.35.0, Mathlib v4.35.0, lo stesso progetto di CT;
$\approx510$ righe). **Compila senza errori e senza `sorry`**; `Ceiling/Audit.lean` stampa per ciascun teorema gli
assiomi: solo `propext`, `Classical.choice`, `Quot.sound`. L'intera libreria compila (`lake build`, 2293 lavori).

| Enunciato | In Lean | Teorema |
|---|---|---|
| Teo. 2.1(a): $E_p\log R\le D(p\Vert q)$ se $E_qR\le1$ | sì | `growth_le_kl` |
| Teo. 2.1(b): identità di compensazione e tetto di chi impara | sì | `kl_mix_identity`, `learner_growth_le_kl_mix`, `learner_growth_le` |
| Teo. 2.3(a),(b): limiti di Le Cam, Pinsker, Bretagnolle–Huber | sì | `test_error_ge_one_sub_tv`, `test_error_ge_pinsker`, `bretagnolle_huber`, `test_error_ge_exp` |
| Teo. 2.3(c): $d(\text{potenza}\Vert\text{livello})\le D$ | sì | `kl_ge_binary_test` |
| **Cor. 2.4** (enunciato principale: crescita, test e compensazione con la stessa $D$) | sì | `discovery_frontier` |
| Teo. 3.1(i) e Oss. 3.6: $D\ge\bar G-\log K$; $D\ge\sum w_kG_k-H(w)$ | sì | `learnable_ge_uniform`, `learnable_ge`, `kl_le_log_inv_weight` |
| Teo. 3.1(ii): passo di Jensen condizionato sugli altri candidati | nucleo | `needle_upper_core` (struttura prodotto a due blocchi), `sum_mul_log_le_log_sum` |
| Teo. 4.2: soglia morbida, zona morta, tassi, coerenza di Bayes | algebra | `soft_threshold_bound`, `soft_threshold_attained`, `no_trade_in_dead_zone`, `learner_rate_real`, `learner_rate_null`, `learner_rate_real_eq`, `bayes_consistency`, `tuition_integrand`, `loss_integrand` |
| Teo. 4.4(a): errore di prima specie di una soglia sul rapporto di verosimiglianza | forma a un colpo | `null_prob_le_of_lr_ge` (Markov; la versione sequenziale di Ville no) |
| Teo. 4.5(ii): nessun candidato scambiato prima di $L\ge Ke^{d}$ | sì (algebra) | `needle_threshold` |
| Cor. 3.2–3.3, Teo. 3.1(iii), integrali del Teo. 4.3, Teo. 4.4(b),(c), Teo. 4.5(iii),(iv), §5–§7 | no | solo sulla carta, con verifiche numeriche |

*Differenze di modellazione.* (1) $\Omega$ e l'insieme dei candidati sono **finiti**; la nulla $q$ è strettamente
positiva. (2) Il rapporto di ricchezza è **strettamente positivo** (con $R=0$ la crescita è $-\infty$, che in Lean
diventerebbe $0$ per la convenzione $\log0=0$). (3) In `discovery_frontier` l'errore di seconda specie è quello sotto
la mistura. (4) `needle_upper_core` formalizza il passo analitico del Teo. 3.1(ii) per una struttura prodotto
(coordinata del candidato vero $\times$ coordinate degli altri); l'assemblaggio sui $K$ candidati e le stime gaussiane
restano sulla carta.

## 11. Cosa non è verificato

- **Fonti non lette** (non raggiungibili o non cercate): Kelly, Breiman, Cover–Thomas, Barron–Cover; Ville, Wald,
  Shiryaev; Bretagnolle–Huber, Tsybakov; Ingster; Duncan; Cover (portafogli universali), Vovk; Grinold, Grinold–Kahn,
  Clarke–de Silva–Thorley, Buckle; Harvey–Liu; Schmeling–Schrimpf–Todorov; [BGP19] e [Driss22] citati da Forde. Di
  Donoho–Jin, Reeves–Xu–Zadik, Niles-Weed–Zadik, Guo–Shamai–Verdú, Grünwald et al., Shafer, Ramdas et al., He et al.,
  Angeris et al., Anantharam et al. è stato letto **solo il riassunto**. Nessuna loro formula è usata senza
  ri-dimostrazione, tranne il benchmark del deflated Sharpe (letto sul PDF degli autori).
- **Novità**: dichiarata con riserva (§1.1). In particolare non posso escludere che le forme chiuse del §4 esistano
  nella letteratura sul controllo con deriva ignota ([BGP19], [Driss22]) o sui test sequenziali.
- Teo. 4.4(c) (legge del primo passaggio): formula classica, verificata numericamente, non ri-dimostrata.
- Oss. 4.7 (identificazione con il teorema di Duncan) e Oss. 4.8(b) (rendimenti non gaussiani): derivate, non
  dimostrate. Oss. 5.4: congettura.
- **Limiti del modello (BL).** Ampiezza e volatilità note e costanti a tratti deterministici; rumore gaussiano; costo
  **per scommessa** (andata e ritorno a ogni periodo), non sulle variazioni di una posizione trascinata: con posizioni
  trascinate la struttura della zona morta cambia (CT Teo. 2.9, Forde §3.1) e i §4–§5 non la coprono. Osservazione
  gratuita (H-oss).
- **Calibrazioni del §6.5.** $\rho_w$ e $\sigma_e$ sono ipotesi (la varianza degli esiti condizionata all'evento non è
  stata letta, per scelta); la persistenza della base è quella *non condizionata*. Li misura S2. I fatti empirici
  citati ($+0{,}48\,\%$ per evento "quasi tutto carry"; market making negativo; undici backtest di rumore) sono presi
  dalla consegna dell'utente e **non** riverificati.
- **§7.** Disponibilità, taglia minima e costi dei futures regolamentati su criptovalute per un cliente retail
  italiano di Interactive Brokers: **non verificati**. Commissione spot: ignota (`fees.json`). La base del future
  regolamentato rispetto al perpetual non è misurabile su `explore_v1`.
- **Dati.** Nessuno dei test del §8 è stato eseguito; nessun rendimento successivo a un evento è stato letto; il
  periodo di validazione non è mai stato aperto; nessun dato dal $2026$-$08$-$01$. Gli script di calibrazione
  leggono il dataset solo attraverso `research.datakit.loader` (unito a `main` mentre questo lavoro era in corso: sono
  stati eseguiti contro il ramo `claude/eager-feynman-nsa51g`, commit `9cb8e22`, lo stesso codice); i moduli e i test
  della frontiera non dipendono né dal caricatore né dal dataset.
- **Lean**: non formalizzati gli enunciati dell'ultima riga della tabella del §10.

## 12. Sintesi

**Dimostrato** (con dimostrazione completa qui; in grassetto ciò che è anche verificato da Lean):
**crescita $\le$ evidenza, con costi, e identità di compensazione** (Teo. 2.1); **nessun test sotto
$\tfrac12e^{-D}$ e $d(1-\beta\Vert\alpha)\le D$** (Teo. 2.3, Cor. 2.4); l'informazione apprendibile fra $K$ candidati
ortogonali è una call sull'evidenza con strike $\log K$, con limiti bilaterali (Teo. 3.1; **(i) in Lean**), le forme
chiuse gaussiane e la deflazione $SR^2-2\log K/T$ (Cor. 3.2–3.3), la penalità $q\log K$ per evidenza a grumi (Es. 3.4);
la regola ottima di chi impara con un costo per scommessa, la zona morta, la retta $C_1$, la perdita da falsa scoperta
$L_0$ (Teo. 4.2–4.3; **algebra in Lean**), la probabilità $e^{-d}$ di scambiare un edge inesistente e il tempo morto
$d$ (Teo. 4.4(a),(b)); con $K$ candidati la soglia $a_K=\log K+\operatorname{logit}\kappa-\operatorname{logit}p_0$,
il controllo dei falsi indipendente da $K$ e il tetto $e^{-(a_K-G)^2/4G}$ (Teo. 4.5; **(ii) in Lean**); il segno
ignoto (Prop. 4.6); l'invarianza per cambio di tempo, il decadimento esponenziale e gli edge che muoiono prima di
essere imparati (Teo. 5.1, Prop. 5.2, Cor. 5.3); la frontiera gaussiana $G_{\min}$, l'ampiezza con dipendenza
$\operatorname{tr}(R^{-1}R_z)$, l'effetto di disegno, il filtro adattato (Prop. 6.1, 6.3, 6.4); la decomposizione
esatta del trasferimento, il carry che non si trasferisce, $\eta^2_B=\rho^2\eta^2_F$ e il limite sulla differenza delle
medie condizionate (Prop. 7.1, Cor. 7.2, Teo. 7.3, Prop. 7.4).

**Derivato o solo verificato numericamente:** la legge del primo passaggio a orizzonte finito (Teo. 4.4(c)); la
lettura di Duncan (Oss. 4.7); la robustezza a rendimenti non gaussiani (Oss. 4.8(b)); il confronto con il deflated
Sharpe come lettura (Prop. 6.2); la coincidenza fra $\eta^2$ e informazione mutua a piccola informazione (§7).

**Congettura:** il costo minimax dell'ignoranza del profilo di decadimento (Oss. 5.4); la nozione di $K_{\rm eff}$
oltre il caso dei gruppi di copie (Oss. 3.5 è dimostrata solo lì).

**Previsioni, tutte da verificare** (§8): P1a–P1c (composizione e trasferibilità dell'effetto F1), P2 (effetto di
disegno), P3 (placebo del filtro), P4 (restringimento per selezione), P5 (potenza della validazione).

**La previsione da testare per prima è P1c dentro S1**: negli eventi di funding estremo negativo, lo spot coperto dal
mercato non ha media positiva oltre i costi (e la quota di convergenza è $\lambda\approx1$). Perché: è il solo test
che decide in entrambi i versi se l'unico effetto positivo trovato finora ha una parte eseguibile dall'utente; ha
errore standard $\approx0{,}07\,\%$ dove la misura originale ha $0{,}2$–$0{,}3\,\%$; usa dati già pronti e non aggiunge
prove alla famiglia. Se la teoria ha ragione, chiude una strada con poca spesa; se ha torto, la componente che
contraddice la teoria è esattamente l'edge che si stava cercando.
