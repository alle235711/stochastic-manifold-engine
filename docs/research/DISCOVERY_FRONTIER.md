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
