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
