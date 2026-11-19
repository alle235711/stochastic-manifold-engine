# Strada "probabilità non stazionaria": dieci scenari, valutati, e i due più promettenti

Data: 2026-11-18. Ramo `research/scenarios-probability` (da `main`). Nessun ordine, nessuna chiave, nessun endpoint di
conto; nessuna modifica a `CLAUDE.md`, a `backend/agent/`, ai pacchetti esistenti o ai protocolli congelati; il ramo
`research/scenarios-information` non è stato letto. Nessun dato dal 2026-08-01 è stato richiesto o letto, in nessuna
forma: l'unica misura su dati di mercato (§4) ha chiesto solo barre giornaliere fra il 2005-06-01 e il 2016-02-29.

Materiali in `docs/research/scenarios_probability/`:

- `registry.jsonl`: registro di questo studio (formato `research/registry.py`, catena di hash, 2 righe). Riga 1 =
  pre-registrazione della verifica rapida QC-D1, commit `8559309` spinto **prima** di scaricare un solo prezzo; riga 2 =
  risultati.
- `quickcheck_daily.py`: la verifica rapida (regole in `RULES`, sha256 nella riga 1); `results/qc_d1.json`.
- `arith.py`: tutta l'aritmetica delle tabelle (limiti superiori, lordo necessario, potenza, probabilità); nessun dato di
  mercato; `results/arith.json`.
- `sources/`: note di fonte su costi, accessi, norme e letteratura, ogni fatto con URL, citazione e stato **VERIFICATO**
  / **NON VERIFICATO** (scritte da un subagente Sonnet e rilette da me; §8).
- Dati nuovi: `quantdesk-data/scenarios_probability_qc_d1_v1/` (ramo omonimo), i file grezzi di QC-D1 con lo sha256.

Etichette delle affermazioni, come in `CEILING_THEORY.md`, `DISCOVERY_FRONTIER.md` (qui "DF") e `ADVANTAGES.md`:
**DIMOSTRATO**, **DERIVATO FORMALMENTE** (un passaggio non rigoroso dichiarato), **MISURATO** (numero del progetto o di
questo studio, con il file), **LETTERATURA** (con lo stato della lettura), **IPOTESI** (un mio numero di lavoro, con il
motivo), **CONGETTURA**.

## 0. Esito in breve

**L'obiettivo.** $+0{,}5\,\%$ al giorno netto rispetto al buy-and-hold dello stesso asset è
$g^\dagger=\ln1{,}005=0{,}00499$ nat per seduta: a leva di Kelly serve uno Sharpe giornaliero del flusso *attivo* di
$0{,}0999$ (annuo $1{,}59$ su 252 sedute; $1{,}84$ dopo il 26 % d'imposta). Con un tetto di leva $L$ serve almeno
$g^\dagger/L$ di rendimento netto per dollaro esposto e per seduta: $0{,}25\,\%$ a 2:1, $0{,}10\,\%$ a 5:1 (CFD su
azioni: margine del 20 % fissato dalla Banca centrale d'Irlanda, VERIFICATO), $0{,}025\,\%$ a 20:1 (CFD su S&P 500,
Dow e Nasdaq 100: margine del 5 %, VERIFICATO). **Il tetto di leva decide la forma**: le operazioni di più giorni non
ci arrivano (servirebbero $1{,}5$–$2{,}2\,\%$ netti per evento a 5–10 sedute con leva 2); restano le operazioni
**intraday con la leva dei CFD** (5:1 sulle azioni, 20:1 sugli indici) e le **opzioni** (leva interna al contratto), con
un vantaggio di qualche punto base per operazione sull'indice, di qualche decina sulle azioni, o di qualche punto
percentuale del premio sulle opzioni (§2).

**I dieci scenari** (dettagli §3; colonne: limite superiore alla crescita con l'effetto ipotizzato H1 e con quello
ottimistico, lordo per operazione necessario per $+0{,}5\,\%$ al giorno, probabilità a priori di superare un cancello
confermativo, probabilità a priori di arrivare all'obiettivo; tutte da `arith.py`, ipotesi nel §3):

| ID | Scenario | Chi perde a tuo favore | Limite sup. %/giorno (H1 / ottimistico) | Lordo necessario / lordo ottimistico | P(cancello) | P(obiettivo) | Misura che lo falsifica |
|---|---|---|---|---|---|---|---|
| S1 RL | reversione di liquidità dopo shock idiosincratici estremi, condizionata al regime | chi vende in fretta (deflussi, margini, stop) | 0,04 / 0,20 | 1,93 | 0,13 | 0,1 % | media coperta a 5 sedute $\le$ costo, regime per regime |
| S2 CA | fornitura di liquidità nell'asta di chiusura, uscita all'apertura | flussi passivi all'asta (fondi indice) | 0,06 / 0,32 | 1,36 | 0,06 | < 0,1 % | asta→asta $\le$ commissione (QC-D1: **quasi chiuso**) |
| **S3 LE** | **flussi meccanici dell'ultima mezz'ora sull'indice (ETF a leva, coperture gamma), via CFD 20:1** | ribilanciatori obbligati a ogni prezzo | **0,12 / 0,39** | **1,17** | **0,20** | **1,6 %** | media netta degli eventi 2016–2026 $\le0$ |
| S4 AO | eccesso d'attenzione all'apertura, inversione intraday | acquirenti al dettaglio guidati dall'attenzione | 0,27 / 1,02 | 0,69 | 0,09 | 0,3 % | inversione open→close $\le$ costo (QC-D1: **chiuso** sulle large cap senza gap) |
| S5 ORB | titoli "in gioco": rottura della fascia d'apertura con stop su ATR | fornitori di liquidità contro il flusso informato; ritardatari | $\le0$ / $\le0$ (0,17 a costo zero con i numeri del lavoro) | 2,59 | 0,05 | ≈ 0 | il lavoro stesso: con la sua leva 4× rende 0,14 %/giorno senza forchetta |
| S6 SC | cascate di stop altrui ai livelli salienti | chi ha lo stop dove l'hanno tutti | 0,12 / 0,57 | 0,94 | 0,08 | 0,3 % | continuazione dopo l'attraversamento $\le$ costo |
| S7 MR | il motore dei segnali dello Sniper (z intraday su profilo non stazionario) | nessuno identificato | 0,00 / 0,19 | 1,39 | 0,05 | 0 | rendimento netto dei segnali $\le0$ (passa solo per caso) |
| **S8 EV** | **varianza programmata sugli utili: salto implicito nelle opzioni contro un modello di salto non stazionario** | chi paga male l'assicurazione sull'evento | **0,14 / 0,98** | **0,84** | **0,10** | **0,6 %** | P&L netto per evento di una struttura a rischio definito $\le0$ su 2023–2026 |
| S9 IX | domanda anelastica degli indici (inclusioni S&P 400/600, ricostituzione Russell) | fondi indice | 0,07 / 0,34 | 1,36 | 0,08 | 0,1 % | deriva annuncio→data effettiva $\le$ costo |
| S10 DH | drawdown profondi e tenuta del supporto (Kaplan–Meier): il Dislocation Hunter | venditori forzati a un mese | 0,04 / 0,29 | 1,46 | 0,08 | < 0,1 % | rimbalzo coperto a 10 sedute $\le$ costo |

**I due scelti: S3 LE e S8 EV** (§5, bozze in §6). Fra i quattro scenari che l'aritmetica del tetto di leva non
esclude con un effetto plausibile (lordo necessario / lordo ottimistico $\le1{,}2$: S3, S4, S6, S8) sono i due con la
probabilità più alta di arrivare all'obiettivo dopo la verifica rapida; hanno un perdente identificato che tratta per
obbligo o per assicurazione in un istante noto, e un modello non stazionario vi serve davvero (regime di copertura per
S3, salto a tempo noto con ampiezza variabile per S8). S3 è nettamente primo: ha la
probabilità più alta e una conferma che porta più informazione della penalità per averlo scelto fra dieci
($G-\log10>0$, DF Cor. 3.3; vale anche per S4, che però la verifica rapida ha abbassato). S8 è secondo e ha un vincolo dichiarato: si conferma solo con un pannello storico di prezzi d'opzione di
fine giornata, che non è gratuito (e senza il quale la potenza resta sotto il livello del test). Il terzo posto resta
vuoto di proposito. **S5 ORB, l'unico con un risultato pubblicato della taglia dell'obiettivo (Sharpe 2,81), è escluso
dai numeri del lavoro stesso** (letto sul PDF, `sources/letteratura.md`): +1 600 % in 8 anni con leva al più 4× e
**senza forchetta né slittamento** sono $0{,}14\,\%$ al giorno, circa 5 pb lordi per dollaro e per operazione; con quel
Sharpe servirebbe una leva di circa 15× per arrivare a $0{,}5\,\%$, e a 1000 € il minimo per ordine e la forchetta dei
titoli in gioco superano quei 5 pb. Gli altri sette o sono esclusi dall'aritmetica dell'obiettivo (S1, S2, S9, S10), o
sono stati abbassati dalla verifica rapida (S2, S4), o non hanno una conferma con potenza dopo la penalità di
selezione (S6), o pagano solo per caso (S7). Se S8 risultasse impraticabile per i dati, il ripiego è S4 nella versione
con il gap (stessi criteri, probabilità più bassa).

**Verifica rapida QC-D1** (esplorativa, 2006–2015, 464 titoli dell'S&P 500 di oggi, quindi con distorsione di
sopravvivenza dichiarata; §4): reversione a 5 sedute $+15{,}6$ pb per evento $[-3{,}6;+35{,}6]$, ma $+90$ pb
$[+24;+157]$ con VIX $\ge25$ e negativa altrove (quasi tutta nel 2008); inversione intraday dopo un giorno d'attenzione
$-0{,}3$ pb $[-8{,}8;+8{,}5]$: **chiusa**; asta di chiusura→apertura $+7{,}0$ pb $[+1{,}8;+12{,}7]$ **anche con il segnale
contaminato** (limite superiore), cioè quanto la commissione; drawdown $\le-15\,\%$ poi 10 sedute $+36$ pb
$[+1;+72]$. Nessuna cella dei dati giornalieri si avvicina al lordo necessario per l'obiettivo.

**Probabilità, onestamente.** Le probabilità della tabella sono giudizi (IPOTESI, ragionate nel §3 con la teoria del
progetto), non misure. La somma delle probabilità di arrivare all'obiettivo sui dieci scenari è circa il 3 %; con i due
scelti circa il 2 %. Una conferma superata non è l'obiettivo: è il primo cancello.

**Passo successivo** (§9): una sessione **Opus** per congelare la pre-registrazione di S3 LE (le regole del §6.1 vanno
fissate con la lettura del testo di Gao–Han–Li–Zhou e di Baltussen et al., e la forchetta del CFD sul tuo conto) e,
**prima**, tu: qualche ora di scarico delle barre a 5 minuti di SPY 2005–2026-07 dal tuo IBKR con lo strumento già nel
repository (`agent.data.ibkr_archive`), senza guardarle. S8 EV viene dopo: richiede prima di decidere la fonte di un
pannello storico di opzioni di fine giornata (§6.2).

## 1. Che cosa il progetto ha già misurato e chiuso (dalle fonti)

| Che cosa | Esito | Perché | Fonte |
|---|---|---|---|
| Famiglie di segnale dei modelli del progetto (SDE, Fokker–Planck, HJB, TDA, olomorfi) | rumore o nessun alfa in undici backtest | — (i rapporti dei backtest non sono nel repository: il fatto è riportato in tre documenti) | `docs/mssa/MSSA_NOTES.md`, `docs/neural_operator_gp/NOTES.md`, `docs/reader/READER_DESIGN.md` |
| Sniper v1, AAPL a 15 minuti, filtro di rischio S0 (wavelet + dinamica quantistica) | S0 − BH $=-11{,}9$ pb per seduta (ES HAC 14,5; 35 sedute); lordo $-2{,}5$ pb, il resto è costo | il filtro riduce il rischio senza alfa; ogni giro deve catturare più di una barra mediana per andare in pari | `docs/sniper/REPORT_REPLAY.md` §2–3 |
| Segnali simulati dello Sniper (Entry/TP/SL, `breakout_z`, `reversion_z`) | **mai eseguiti su dati reali** (Yahoo bloccato dal sandbox; Yahoo intraday dà solo 60 sedute) | — | `docs/sniper/REPORT_SIGNALS.md` |
| Elfo v2, prova di replay di 59 sedute (modelli + LLM, libri C, A, B) | B − A $-0{,}4$ pb al giorno ($t=-0{,}26$); tutti i libri negativi (C $-1{,}6\,\%$, A $-2{,}2\,\%$, B $-2{,}4\,\%$) | descrittivo ($T<60$) | `docs/agent_v2/phase7_trial_report.md` |
| Sniper v2 (50 titoli, LLM sceglie fra breakout e reversion) | **solo disegno**, epoca prevista dicembre 2026 | — | `docs/sniper/SNIPER_V2_DESIGN.md` |
| Lettore (notizie → rendimenti, IC di E0) | **non eseguito** | — | `docs/reader/R2_R3_E0.md` |
| Dislocation Hunter (drawdown + correlazione + olomorfo + Kaplan–Meier + Gemini) | in *paper trading* congelato sul tuo computer (`~/dislocation_paper/`); **i risultati non sono nel repository** | — | `CLAUDE.md`, skill `sme-frozen-protocol` |
| Market making (C1), funding estremo (F1), libri sottili (THINBOOK), crolli da liquidazione (A′), annunci (annreact) | chiusi | reddito = prezzo di un costo (selezione avversa, carry prezzato); A′ non confermato; annunci: vantaggio di secondi non accessibile | `ADVANTAGES.md` §1, `DIRECTION_3.md` §1 |
| Perpetual su azioni ed ETF (KQ1–KQ4, KQ6) | scarti fra venue sotto i costi; il perpetual fuori orario prevede l'apertura senza distorsione (pendenza $1{,}03$); **dopo un grande movimento intraday l'ultima mezz'ora non prosegue** ($-0{,}02\,\%$ $[-0{,}10;+0{,}07]$, 467 eventi su 9 titoli/ETF, feb–lug 2026) | | `DIRECTION_3.md` §2.1 |
| Libro trasversale orario (KQ5) | Sharpe 1,6 a costo **zero**, negativo da 1 pb | | `DIRECTION_3.md` §2.2 |
| Velocità, costo, informazione per un conto da 1000 USDT | nessuno dei tre vantaggi costruibile | Prop. 1: rendita = distanza dal concorrente marginale | `ADVANTAGES.md` §0, §2 |
| Premi noti con la leva consentita | ×2 l'anno non raggiungibile; i premi accessibili netti hanno Sharpe 0,3–1,0 | lo Sharpe è il termine che lega | `PREMIA_X2.md` §0, §5 |
| Corto sui perpetual appena quotati | E1 fallito ($t=0{,}33$) | premio per un rischio di coda raggruppato | `EXPLORE_X2.md` §0, §8 |

Tre lezioni ne seguono, e le uso tutte nel §3. **(a)** Un reddito che chiunque può incassare è il prezzo di un costo, e
il netto è zero (ADVANTAGES Prop. 1). **(b)** Le celle isolate dopo aver guardato i dati, con il totale concentrato in
pochi giorni, non si confermano (FORCED_FLOW §8, ANNOUNCEMENTS §7). **(c)** Per un conto piccolo il vincolo che morde
non è il tetto informativo ma i costi fissi per ordine e la leva consentita (REPORT_REPLAY §3; ADVANTAGES §2.6): la
strada delle azioni è stata scartata in `DIRECTION.md` §3 (riga I) senza una misura propria, solo "nessun vantaggio
identificato; undici backtest negativi". Questo documento è la prima ricognizione dedicata.

**Come interpreto il campo.** "Entrate, take profit e stop loss decisi da modelli di probabilità non stazionari" non è
una famiglia di segnali: è un modo di *eseguire* un'ipotesi sulla legge condizionata del prezzo. Il §2.3 mostra che
TP e SL da soli non creano nulla e che il valore di un modello non stazionario sta in una sola grandezza, la variabilità
nel tempo dello Sharpe condizionato. Per questo i dieci scenari sono scelti per **meccanismo** (chi perde, e quando),
e il modello non stazionario entra in ciascuno come lo strumento che dice *quando* il meccanismo è attivo e con quale
volatilità dimensionare entrata, TP e SL.

## 2. Che cosa chiede $+0{,}5\,\%$ al giorno contro il buy-and-hold

### 2.1 La misura

Seguo DF Oss. 2.2: l'eccesso sul buy-and-hold va misurato come **conto di sovrapposizione**
$R=1+\sum_ta_tr_t-\text{costi}$, con $a_t$ la posizione *attiva* (scarto dal riferimento) decisa prima di $r_t$.
Altrimenti una strategia che sta in cassa metà del tempo "batte" il buy-and-hold di un titolo volatile senza alcuna
informazione (DF Oss. 2.2: $\approx\tfrac38\sigma^2$ al giorno). Per uno scenario su molti titoli il riferimento è il
buy-and-hold equipesato degli stessi titoli (come la scomposizione S-TIMING di `measure_timing_v4`); per uno scenario
sull'indice è l'indice. In pratica: si tiene il riferimento (o lo si sottrae nella misura) e l'operazione mirata è la
sovrapposizione.

### 2.2 Aritmetica (DERIVATO FORMALMENTE: sviluppo al secondo ordine di $\log(1+x)$, CT §4.1)

- **Sharpe.** Con il flusso attivo di media $\mu$ e deviazione $\sigma$ per seduta, la crescita massima è
  $\tfrac12(\mu/\sigma)^2$ a leva $\mu/\sigma^2$. Serve $\mu/\sigma\ge\sqrt{2g^\dagger}=0{,}0999$, cioè $1{,}59$ annuo su
  252 sedute ($1{,}91$ se "al giorno" vuol dire per giorno di calendario). Se il 26 % d'imposta sulle plusvalenze si
  applica ai guadagni netti, servono $\approx0{,}676\,\%$ lordi d'imposta al giorno: Sharpe annuo $1{,}84$.
- **Tetto di leva.** Con esposizione lorda $\le L$ volte il capitale, $g\le L\,m-\tfrac12L^2s^2$ con $m$ il netto per
  dollaro per seduta: **serve $m\ge g^\dagger/L$**.

| leva massima | dove la si ha (stato in `sources/ibkr_stocks_options_cfd.md`) | netto minimo per dollaro e per seduta |
|---|---|---|
| 1 | conto cassa | $0{,}50\,\%$ |
| ≈ 2–4 | conto a margine IBKR Ireland: margine "basato sul rischio" per i residenti europei (VERIFICATO), leva effettiva sulle azioni NON TROVATA; la regola PDT **non** si applica ai clienti di IBKR Ireland (VERIFICATO) | $0{,}25$–$0{,}125\,\%$ |
| 5 | CFD su azioni (margine 20 %, Banca centrale d'Irlanda, VERIFICATO) | $0{,}10\,\%$ |
| 20 | CFD su IBUS500, IBUS30, IBUST100 (margine 5 %, VERIFICATO) | $0{,}025\,\%$ più la penalità di varianza |
| interna | opzioni (il premio è la perdita massima; la frazione di Kelly del capitale in premio è piccola) | — (forma a eventi) |

- **Forma a eventi.** $\nu$ operazioni per seduta, ciascuna con netto $e$ e deviazione $s$, frazione $f$ del capitale:
  $g=\nu(fe-\tfrac12f^2s^2)$, massimo in $f^*=e/s^2$ (troncato a $L$ diviso il numero di posizioni contemporanee).
  Senza tetto: $g^*=\tfrac12\nu(e/s)^2$, quindi serve $\nu\,(e/s)^2\ge0{,}01$: Sharpe per operazione $0{,}10$ con
  un'operazione al giorno, $0{,}045$ con cinque indipendenti.
- **Conseguenza (la chiave dell'ordinamento).** Un'operazione che dura $h$ sedute impegna il capitale per $h$ sedute:
  con $L=2$ serve un netto per evento di $h\cdot0{,}25\,\%$, cioè $1{,}25\,\%$ a 5 sedute e $2{,}5\,\%$ a 10. Su titoli
  liquidi nessuna letteratura che conosca riporta medie del genere al netto. Restano: l'intraday con leva 5–20 (CFD) e
  le opzioni, la cui leva è interna al contratto.

### 2.3 Che cosa può e non può fare un modello di probabilità non stazionario

**Fatto 1 (arresto opzionale; DIMOSTRATO, `docs/sniper/SIGNALS.md` §2).** Se il prezzo è una martingala, per ogni
regola di TP, SL e uscita a tempo con tempo d'arresto limitato $E[P_\tau/E-1]=0$: il netto atteso è $-$costi. Una
frequenza di TP alta non dice nulla (con TP vicino e SL lontano la frequenza è alta e la media zero: è vendere una
lotteria). TP e SL **rimodellano** la distribuzione; il guadagno viene solo dalla deriva condizionata.

**Proposizione 2 (valore di un modello non stazionario; DIMOSTRATO nel regime quadratico).** Siano $\mu_t,\sigma_t$
deriva e volatilità condizionate del periodo $t$, note a chi decide. La crescita massima con una frazione costante è
$g_{\rm cost}=\dfrac{(E\mu_t)^2}{2E\sigma_t^2}$; con la frazione adattata $f_t=\mu_t/\sigma_t^2$ è
$g_{\rm ad}=\tfrac12E\big[(\mu_t/\sigma_t)^2\big]$, e
$$g_{\rm ad}\ \ge\ g_{\rm cost},\qquad\text{e a volatilità costante}\quad g_{\rm ad}-g_{\rm cost}=\tfrac12\operatorname{Var}(\mu_t/\sigma).$$
*Dim.* Con $f$ costante, $E[f\mu_t-\tfrac12f^2\sigma_t^2]$ è massimo in $f=E\mu/E\sigma^2$ e vale $g_{\rm cost}$;
con $f_t$ libero il massimo punto per punto è $\tfrac12\mu_t^2/\sigma_t^2$. Posto $x_t=\mu_t/\sigma_t$,
Cauchy–Schwarz dà $(E\mu)^2=(E[x\sigma])^2\le E[x^2]\,E[\sigma^2]$, cioè $g_{\rm cost}\le g_{\rm ad}$, con
uguaglianza se e solo se $x_t\propto\sigma_t$, cioè $\mu_t/\sigma_t^2$ costante. Se $\sigma_t\equiv\sigma$,
$g_{\rm ad}-g_{\rm cost}=\tfrac12(E[x^2]-(Ex)^2)=\tfrac12\operatorname{Var}(x)$. $\square$

Lettura: **un modello non stazionario vale quanto fa variare lo Sharpe condizionato**. Un modello di sola volatilità
($\mu_t\equiv0$) vale zero; uno che sa *quando* il meccanismo è attivo (il regime) vale la dispersione di
$\mu_t/\sigma_t$ fra i regimi. È la versione in crescita del filtro adattato di DF Prop. 6.4, e ha il suo rovescio:
se l'effetto vive solo in una frazione $q$ del tempo, una finestra di $T$ sedute ne porta l'informazione di $qT$
(QC-D1, §4: la reversione vive nei giorni con VIX $\ge25$, circa il 15–20 % delle sedute 2006–2015 e molto meno nel
2016–2026).

**Fatto 3 (dove il costo fisso morde meno; CT Cor. 5.5).** Con un costo $c$ per giro e un segnale di forza
proporzionale alla volatilità ($|\mu_t|\approx\rho\sigma_t$), la condizione necessaria $|\mu_t|>c$ (CT Cor. 5.2) è
soddisfatta solo dove $\sigma_t>c/\rho$: un modello di volatilità non stazionario serve a **concentrare** le operazioni
nelle ore e nei giorni ad alta volatilità (apertura, eventi programmati, regimi di crisi), dove il costo pesa meno.
Vale anche per i concorrenti, che si concentrano negli stessi posti.

### 2.4 Costi per un conto da 1000 €

Fatti con fonte e stato in `sources/ibkr_stocks_options_cfd.md`, `sources/italia_fiscale.md`,
`sources/aste_borse_usa.md` (letti dal subagente, controllati a campione da me). Le **tariffe** sono VERIFICATE sulle
pagine di IBKR Ireland; le **forchette** sono IPOTESI.

| Strumento | Tariffa (VERIFICATO) | Costo per giro usato nel §3 | Note |
|---|---|---|---|
| azioni USA, IBKR Pro *tiered* | 0,0035 USD/azione, **minimo 0,35 USD per ordine**, più tasse di terzi (SEC 0,0000206 × vendite, compensazione 0,0002/azione) | a ~1000 USD: 7–8 pb di commissione + 2–4 pb di forchetta = **10–14 pb** | a 4000 USD la commissione scende a ~2 pb |
| azioni USA, ordini d'asta | tasse d'asta NON TROVATE nella pagina statica | **7–8 pb**, nessuna forchetta | NYSE: MOC/LOC fino alle 15:50, squilibrio pubblicato dalle 15:50; Nasdaq: MOC fino alle 15:55, LOC fino alle 15:58 |
| CFD su azioni USA | 0,005 USD/azione, **minimo 1,00 USD per ordine**, tasse di borsa incluse; finanziamento overnight riferimento ± 1,5 % | a ~2900 USD di nozionale (leva 5, due posizioni): ~7 pb di commissione + forchetta = **10 pb** | margine iniziale in contanti |
| CFD su indice (IBUS500) | **0,005 % del valore, minimo 1,00 USD**; IBUST100 0,010 % | a 10–23 mila USD di nozionale (leva 10–20): 1–1,7 pb di commissione + forchetta (NON TROVATA) = **3 pb** | il minimo di 1 USD morde sotto 20 000 USD di nozionale; contrattazione "23 ore" (orari esatti NON TROVATI) |
| opzioni USA su azioni | 0,65 USD a contratto (meno per premi sotto 0,10), **minimo 1,00 USD per ordine**; ammesse per i clienti al dettaglio MiFID | commissione ~1–2 % del premio per giro + forchetta 3–8 % = **6 % del premio** | storia delle opzioni scadute **non** disponibile da IBKR |
| ETF USA (SPY, QQQ) | **acquisto vietato** ai clienti al dettaglio SEE (nessun KID, blocco di IBKR) | — | alternative di IBKR: ETF UCITS europei, CFD sugli ETF USA |
| dati di mercato | pacchetto "US Securities Snapshot and Futures Value" 10 USD/mese (azzerato con 30 USD di commissioni); squilibri d'asta NYSE 1 USD/mese, Nasdaq TotalView 16,50 USD/mese | — | storia via API: "generally" serve l'abbonamento; **titoli non più quotati non disponibili** |

Imposte: 26 % sostitutiva su derivati e CFD, in dichiarazione (quadro RT) con un intermediario estero, minusvalenze
riportabili per quattro anni (VERIFICATO, Risoluzione 71/E del 2016); 26 % su azioni e opzioni su azioni NON VERIFICATO
su fonte primaria in questa sessione; la Tobin tax italiana riguarda solo emittenti italiani (lettura del testo di legge);
IVAFE 0,20 % annuo sul valore detenuto all'estero (VERIFICATO). Sul totale: a 1000 € l'IVAFE è 2 € l'anno; il pacchetto
dati, se non azzerato, 10 USD al mese, cioè $\approx0{,}03\,\%$ del capitale al giorno (ADVANTAGES Prop. 5).

## 3. I dieci scenari

Ogni scenario ha: meccanismo (chi perde), dati, costi, limite superiore, probabilità a priori, misura falsificante,
rischi di misura. I numeri di crescita vengono da `arith.py` con le ipotesi dichiarate (lordo per operazione H1 =
"effetto plausibile se il meccanismo è vivo", lordo ottimistico = "il meglio credibile"; $s$ = deviazione standard per
operazione; $c$ = costo per giro; $\nu$ = operazioni per seduta che un conto da 1000 € può prendere). Le probabilità
sono ragionate con DF:

- $p_0$ = probabilità a priori che l'effetto H1 sia vero e sopravviva fino alla finestra di conferma; la fisso guardando
  (a) la forza del meccanismo e del perdente, (b) la letteratura e il suo calo dopo la pubblicazione (McLean–Pontiff:
  $-58\,\%$, LETTERATURA VERIFICATA in `PREMIA_X2.md` §6), (c) la storia del progetto (circa venti decisioni a cancello,
  quasi tutte negative: un a priori basso è quello calibrato su questa storia), (d) la Prop. 1 di ADVANTAGES (sei
  inframarginale in qualcosa?).
- potenza $=\Phi(\sqrt{2G}-z_{0,95})$ con $G=n\,(e/s)^2/(2\,\mathrm{deff})$ l'informazione della finestra di conferma
  sull'effetto *netto* (DF Prop. 6.1, 6.3(d)); P(cancello) $=p_0\cdot$potenza$+(1-p_0)\cdot0{,}05$ (il secondo termine
  sono i falsi positivi); P(H1 | cancello superato) $=p_0\cdot$potenza / P(cancello).
- **penalità di selezione**: scegliere uno scenario fra dieci costa $\log10=2{,}3$ nat di informazione (DF Cor. 3.3,
  Teo. 3.1): se $G-\log10\le0$, quella conferma non può separare un vero effetto dalla fortuna della scelta.
- P(obiettivo) $=p_0^{\rm target}\cdot$potenza, con $p_0^{\rm target}$ la probabilità a priori che il lordo sia almeno
  quello necessario per $+0{,}5\,\%$.

Tabella completa (`python docs/research/scenarios_probability/arith.py`):

| ID | veicolo, leva | $c$ (pb) | $s$ (pb) | H1 / ott. (pb) | $\nu$ | $g$ a H1 / ott. (%/g) | lordo necessario (pb) | $n$ conferma | $G$ | $G-\log10$ | potenza | $p_0$ | P(cancello) | P(H1 \| superato) | P(obiettivo) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S1 RL | azioni, 2:1 | 12 | 600 | 40 / 80 | 0,4 | 0,04 / 0,20 | 155 | 5000 | 1,81 | $-0{,}49$ | 0,60 | 0,15 | 0,13 | 0,68 | 0,1 % |
| S2 CA | azioni all'asta, 2:1 | 8 | 150 | 12 / 25 | 2 | 0,06 / 0,32 | 34 | 8000 | 0,71 | $-1{,}59$ | 0,33 | 0,04 | 0,06 | 0,21 | < 0,1 % |
| S3 LE | CFD indice, 20:1 | 3 | 35 | 6 / 10 | 1/3 | 0,12 / 0,39 | 11,7 | 880 | 3,23 | 0,93 | 0,82 | 0,20 | 0,20 | 0,80 | 1,6 % |
| S4 AO | CFD azioni, 5:1 | 10 | 250 | 25 / 45 | 1,5 | 0,27 / 1,02 | 31 | 3000 | 3,60 | 1,30 | 0,85 | 0,05 | 0,09 | 0,47 | 0,3 % |
| S5 ORB | CFD azioni, 5:1 | 15 | 120 | 5 / 10 | 4 | $\le0$ / $\le0$ | 26 | 2400 | 0 | — | 0 | 0,08 | 0,05 | 0 | ≈ 0 |
| S6 SC | CFD azioni, 5:1 | 8 | 60 | 10 / 16 | 3 | 0,12 / 0,57 | 15 | 6000 | 1,67 | $-0{,}64$ | 0,57 | 0,05 | 0,08 | 0,38 | 0,3 % |
| S7 MR | CFD mega cap, 5:1 | 6 | 30 | 4 / 8 | 4 | 0,00 / 0,19 | 11 | 10000 | 0 | — | 0 | 0,03 | 0,05 | 0 | 0 |
| S8 EV | opzioni, rischio definito | 600 | 7000 | 900 / 1400 | 1,5 | 0,14 / 0,98 | 1171 | 4200 | 1,93 | $-0{,}37$ | 0,63 | 0,08 | 0,10 | 0,52 | 0,6 % |
| S9 IX | azioni small/mid, 2:1 | 25 | 500 | 60 / 150 | 0,3 | 0,07 / 0,34 | 204 | 500 | 0,82 | $-1{,}49$ | 0,36 | 0,08 | 0,08 | 0,38 | 0,1 % |
| S10 DH | azioni, 2:1 | 12 | 900 | 60 / 150 | 0,3 | 0,04 / 0,29 | 219 | 2500 | 0,89 | $-1{,}41$ | 0,38 | 0,08 | 0,08 | 0,40 | < 0,1 % |

(Per S8 i pb sono del premio dell'opzione e $n$ presuppone un pannello storico 2023-01 → 2026-07 di circa 300 titoli;
con un universo più largo $G$ cresce in proporzione. Per S5 H1 è il lordo per dollaro implicito nei numeri del lavoro
pubblicato, sotto il costo: la conferma passerebbe solo per caso. "Lordo necessario" risolve $\max_fg(f)=g^\dagger$ con
tutto il resto fisso.)

### S1 RL — Reversione di liquidità dopo shock idiosincratici estremi, condizionata al regime

- **Meccanismo.** Chi deve vendere in fretta (deflussi dei fondi, richiami di margine, stop) paga l'immediatezza a chi
  compra: il prezzo scende oltre il valore e rientra in pochi giorni. Il compenso cresce quando la liquidità scarseggia
  (Nagel 2012: i rendimenti delle strategie di reversione salgono con il VIX; Da–Liu–Schaumburg 2014: la reversione
  sta negli shock non spiegati da notizie o settore; Llorente et al. 2002: con volume alto lo shock tende a proseguire
  nei titoli piccoli e a rientrare nei grandi). LETTERATURA, stato in `sources/letteratura.md`.
- **Modello non stazionario.** Residuo sul mercato (o sul settore) standardizzato con una volatilità EWMA/GARCH del
  titolo; regime di liquidità da VIX (o da un HMM, `services/markov_engine.py`); TP a una frazione del rientro atteso,
  SL a $k\sigma$, uscita a tempo. Per la Prop. 2 il modello vale quanto la dispersione dello Sharpe fra i regimi.
- **Dati.** Barre giornaliere: Yahoo (gratis, raggiungibile, solo titoli vivi) o IBKR (il tuo conto, gratis, solo
  titoli vivi). Universo storico: liste gratuite dei membri dell'S&P 500 su GitHub (NON VERIFICATE); prezzi dei
  delistati: **non gratuiti** (dati con delistati a pagamento, prezzi NON VERIFICATI).
- **Costi.** 10–14 pb per giro (azioni) più rischio di gap overnight.
- **Limite superiore.** Con $L=2$ e 5 sedute serve un lordo di 155 pb per evento: $0{,}04\,\%$ al giorno a H1 (40 pb),
  $0{,}20\,\%$ con 80 pb. QC-D1: $+90$ pb solo con VIX $\ge25$, che ricorre in una frazione piccola delle sedute: la media
  nel tempo resta molto sotto l'obiettivo. **Escluso dall'obiettivo per aritmetica**, salvo crisi.
- **Probabilità.** $p_0=0{,}15$ (meccanismo solido e documentato; calo nel tempo; sopravvivenza a favore). P(cancello)
  0,13, ma $G-\log10<0$: la conferma 2016–2026 non separa l'effetto dalla scelta. La sola versione "regime di crisi"
  ha ancora meno informazione: con circa 200 sedute di VIX $\ge25$ nel 2016–2026 e $s\approx7\,\%$ per evento,
  $G\approx0{,}6$ nat, sotto la soglia di dimostrabilità ($3{,}09$; DF §6.1).
- **Falsificazione.** Media coperta a 5 sedute, ingresso all'apertura successiva, sulla finestra riservata con universo
  storico e delistati imputati a $-100\,\%$: limite superiore al 95 % sotto il costo, regime per regime.
- **Rischi di misura.** Sopravvivenza (enorme per chi compra i perdenti: i titoli falliti mancano); look-ahead se si
  entra alla chiusura del giorno del segnale; selezione del regime dopo aver visto i dati (la cella VIX $\ge25$ di
  QC-D1 era secondaria pre-dichiarata, ma sceglierla ora conta come prova).

### S2 CA — Fornitura di liquidità nell'asta di chiusura, uscita all'apertura

- **Meccanismo.** I flussi passivi (fondi indice, creazioni e rimborsi di ETF, ribilanciamenti) eseguono alla chiusura
  a qualunque prezzo: lo squilibrio dell'asta sposta il prezzo di chiusura, che rientra durante la notte
  (Bogousslavsky–Muravyev, LETTERATURA, stato in `sources/`). Chi perde: chi accetta l'impatto per non avere errore di
  replica. Le borse pubblicano lo squilibrio negli ultimi minuti (orari in `sources/aste_borse_usa.md`).
- **Modello.** Squilibrio pubblicato (o, senza quel dato, il movimento della giornata) e volatilità notturna attesa;
  posizione contraria con ordini LOC, uscita MOO.
- **Dati.** Barre giornaliere (limite superiore contaminato); per la versione vera servono gli squilibri d'asta
  storici (non gratuiti; NON VERIFICATO se IBKR li fornisce in storia).
- **Costi.** Solo commissione: 7–8 pb per giro (nessuna forchetta all'asta).
- **Limite superiore.** Serve un lordo di 34 pb per notte a $L=2$. **QC-D1: $+7{,}0$ pb $[+1{,}8;+12{,}7]$ anche con il
  segnale contaminato** (il prezzo di chiusura entra nel segnale e nell'ingresso, quindi è un limite superiore), cioè
  la commissione; $-0{,}6$ pb con VIX $<15$; $-9{,}9$ pb nel 2015.
- **Probabilità.** $p_0$ abbassata da 0,10 a 0,04 dopo QC-D1. P(obiettivo) $<0{,}1\,\%$.
- **Falsificazione.** Asta→asta, segnale dallo squilibrio delle 15:50, sotto la commissione.
- **Rischi.** Il segnale dalla chiusura stessa (contaminazione); l'apertura di Yahoo non è garantita essere il prezzo
  d'asta.

### S3 LE — Flussi meccanici dell'ultima mezz'ora sull'indice, eseguiti con un CFD 20:1 (scelto)

- **Meccanismo.** Gli ETF a leva e inversi devono ribilanciare a fine giornata nel verso del movimento del giorno, per
  un importo proporzionale a $L(L-1)\times$patrimonio$\times$rendimento; gli intermediari corti di gamma coprono nello
  stesso verso. Sono flussi obbligati, insensibili al prezzo, prevedibili dalla traiettoria della giornata. Gao–Han–Li–Zhou
  (2018) trovano che il rendimento della prima mezz'ora (e della penultima) prevede quello dell'ultima mezz'ora dello
  SPY; Baltussen–Da–Lammers–Martens (2021) lo trovano in molti mercati e lo legano alla domanda di copertura (gamma
  negativa degli intermediari). LETTERATURA, stato in `sources/letteratura.md`. Chi perde: chi ribilancia per obbligo.
- **Modello non stazionario.** Previsione del rendimento dell'ultima mezz'ora dalla prima mezz'ora e dalla traiettoria
  della giornata, con **segno e forza che dipendono dal regime** (gamma degli intermediari: positiva ⇒ rientro,
  negativa ⇒ prosecuzione; proxy gratuiti: livello e pendenza del VIX, rendimento realizzato contro implicito;
  patrimonio degli ETF a leva) e volatilità dell'ultima mezz'ora dal profilo intraday e da un modello di volatilità
  (rough volatility e profilo dello Sniper sono già nel repository). Entrata alle 15:30 New York se la previsione supera
  il costo, SL a $k\sigma$ della mezz'ora, uscita alla chiusura del CFD.
- **Dati.** Barre a 5 minuti di SPY 2005–2026-07 dal tuo IBKR (gratis con il conto; `agent.data.ibkr_archive pull
  --tickers SPY --interval 5m`, paginazione e ritmo già scritti); VIX da FRED o Cboe (gratis). Patrimonio degli ETF a
  leva: dai siti degli emittenti, NON VERIFICATO in storia.
- **Costi.** CFD IBUS500: 0,005 % del valore con minimo 1 USD (VERIFICATO) più la forchetta (NON TROVATA): circa 3 pb
  per giro a leva 10–20 (sotto 20 000 USD di nozionale il minimo di 1 USD pesa di più). Il future micro (MES) costa
  meno per giro ma il suo nozionale (~30 000 USD) è circa 30 volte il capitale, sopra Kelly: non dimensionabile. SPY
  non è acquistabile da un cliente al dettaglio SEE (VERIFICATO); gli ETF UCITS europei sull'S&P 500 sono chiusi
  nell'ultima mezz'ora americana. Resta il CFD su indice (o il CFD su SPY).
- **Limite superiore.** Con 6 pb lordi negli 1/3 di sedute a grande movimento iniziale e $s=35$ pb: $0{,}12\,\%$ al
  giorno a $L=20$; con 10 pb $0{,}39\,\%$. Serve un lordo di 11,7 pb in quelle sedute (o circa 6 pb in tutte):
  **l'aritmetica non lo esclude**, ma richiede un effetto più forte dell'$R^2\approx1{,}6\,\%$ riportato in campione
  (che dà circa 7 pb medi sul terzile estremo: $0{,}126\times35\times1{,}6$).
- **Probabilità.** $p_0=0{,}20$ (due articoli su JFE, meccanismo con un perdente identificato e in crescita, costo del
  veicolo bassissimo; contro: calo dopo la pubblicazione, il cambiamento del posizionamento in gamma con le opzioni a
  scadenza giornaliera, KQ3 nullo su 9 titoli ed ETF nel 2026 con limite superiore $+7$ pb). Potenza 0,82 su 880 eventi
  2016–2026 (ES 1,2 pb, MDE 2,9 pb); dopo la penalità di selezione 0,39. P(obiettivo) $\approx1{,}6\,\%$.
- **Falsificazione.** Media netta per evento $\le0$ nella finestra 2016-01 → 2026-07, oppure segno opposto fra le due metà
  della finestra.
- **Rischi di misura.** Barre IBKR consolidate contro prezzo del CFD (il CFD segue l'indice cassa o il future: base
  intraday da misurare); la penultima mezz'ora usata come predittore deve chiudersi prima dell'ingresso (15:30); il
  regime di gamma va stimato con dati noti a quell'ora; molte varianti (soglie, orari) ⇒ fissarle sull'esplorazione
  2005–2015 e contarle. La finestra feb–lug 2026 è già stata guardata da KQ3 per una domanda vicina: va dichiarato.

### S4 AO — Eccesso d'attenzione all'apertura e inversione intraday

- **Meccanismo.** Gli acquisti al dettaglio guidati dall'attenzione si concentrano all'apertura con ordini a mercato
  e spingono il prezzo d'apertura dei titoli "di cui si parla", che poi rientra durante la seduta (Berkman–Koch–Tuttle–Zhang
  2012; LETTERATURA, stato in `sources/`). Chi perde: chi compra all'apertura.
- **Modello.** Attenzione (movimento e volume anomali del giorno prima, gap all'apertura), volatilità intraday attesa,
  corto all'apertura con SL sopra il massimo dei primi minuti, uscita alla chiusura.
- **Dati.** Versione senza gap: barre giornaliere. Versione con il gap: barre intraday (le stesse di S5).
- **Costi.** CFD corto ~10 pb per giro (minimo 1 USD per ordine); azioni corte 10–14 pb più il prestito (permesso e costo per IBKR Ireland NON TROVATI); la regola PDT non si applica a IBKR Ireland (VERIFICATO).
- **Limite superiore.** $0{,}27\,\%$ al giorno a H1 (25 pb), $1{,}0\,\%$ con 45 pb (5:1, due posizioni).
- **QC-D1.** Sulle large cap, il giorno dopo un rialzo con $z\ge3$ e volume $\ge3$ volte il normale, l'intraday
  (apertura→chiusura) vale $-0{,}3$ pb $[-8{,}8;+8{,}5]$: **chiuso** nella forma senza gap. $p_0$ da 0,10 a 0,05.
- **Falsificazione.** La stessa misura con il gap e sulle mid/small cap: inversione sotto il costo.
- **Rischi.** L'apertura di Yahoo non è il prezzo d'asta; prestito dei titoli "caldi" difficile proprio quando serve.

### S5 ORB — Titoli "in gioco": rottura della fascia d'apertura con stop su ATR (escluso dai numeri del lavoro)

- **Meccanismo.** Nei giorni di notizia un titolo ha volume relativo eccezionale all'apertura; l'informazione si diffonde
  nella seduta e il prezzo prosegue nel verso del primo movimento. Chi perde: chi fornisce liquidità contro il flusso
  informato e chi arriva tardi. Zarattini–Barbon–Aziz (2024, SSRN) riportano, su azioni USA 2016–2023, una regola
  semplice (i 20 titoli con il volume relativo più alto nei primi 5 minuti, entrata alla rottura della fascia dei primi
  5 minuti nel verso della prima candela, stop al 10 % dell'ATR, uscita alla chiusura). Letto sul PDF
  (`sources/letteratura.md`, VERIFICATO): oltre 7 000 titoli, 2016–2023, **Sharpe 2,81**, rendimento totale netto oltre
  il 1 600 %; commissione 0,0035 USD/azione senza minimo per ordine, capitale iniziale 25 000 USD, leva al più 4×;
  **nessuna occorrenza di "slippage" o "spread" nel testo**. La stessa regola senza il filtro dei titoli in gioco ha
  Sharpe 0,48.
- **Modello non stazionario.** Volume relativo (attività del titolo rispetto al suo profilo), ATR (volatilità del
  titolo), stop e dimensione in unità di volatilità; è letteralmente "entrate, TP e SL da un modello di probabilità
  non stazionario". La regola è già pubblicata: **la si replica senza ritocchi**.
- **Dati.** Barre a 1–5 minuti di **tutte** le azioni USA quotate (serve la classifica del volume relativo) dal 2016:
  IBKR troppo lento per l'intero mercato (ritmo di 50 richieste ogni 10 minuti, nessun delistato); fonti con l'intero
  mercato e i delistati: a pagamento (prezzi NON VERIFICATI); il piano gratuito di Alpaca (chiavi che il Lettore già
  usa) dichiara storia dal 2016, NON VERIFICATO per i delistati e per la fonte SIP.
- **Costi.** CFD su azioni (minimo 1 USD per ordine: a 1000 € e 4 posizioni da ~1450 USD sono ~14 pb per giro di sola
  commissione) più la forchetta dei titoli in gioco (spesso 5–20 pb): IPOTESI 15 pb per giro, ottimistica.
- **Limite superiore, dai numeri del lavoro (DERIVATO).** $\times17$ in 2014 sedute è $0{,}14\,\%$ al giorno di crescita
  logaritmica a leva $\le4$: per unità di esposizione lorda $\approx3{,}5$ pb al giorno netti della sola commissione,
  cioè circa 5 pb lordi per dollaro e per operazione. Con lo Sharpe 2,81 del lavoro la crescita è $0{,}14\,\%$ a 4×,
  $0{,}17\,\%$ a 5× (il tetto dei CFD su azioni), e $0{,}5\,\%$ richiederebbe una leva di **15,5×**. Anche se il lavoro
  è giusto e trasferibile, **l'obiettivo è escluso dal tetto di leva**; e con i costi di un conto da 1000 € (minimo per
  ordine, forchetta) i 5 pb lordi diventano negativi.
- **Probabilità.** $p_0=0{,}08$ che l'effetto del lavoro sia vero e sopravviva (un solo articolo di autori praticanti;
  regola semplice e copiabile; riempimenti su ordini stop non modellati); P(cancello) $\approx0{,}05$ (solo per caso,
  perché il netto ipotizzato è negativo ai tuoi costi); P(obiettivo) $\approx0$.
- **Falsificazione.** È già falsificato per l'obiettivo dal lavoro stesso. Per sapere se esiste un netto positivo con
  costi da conto grande: replica pessimistica dopo la pubblicazione (2024-03 → 2026-07), media per operazione $\le$
  forchetta + commissione.
- **Rischi.** Sopravvivenza (i titoli in gioco sono spesso piccoli e muoiono); look-ahead nella classifica del volume
  relativo (deve usare solo i primi 5 minuti); riempimenti degli ordini stop (ingresso al prezzo peggiore fra lo stop e
  l'apertura della barra successiva, più mezza forchetta); spese di prestito per i corti.

### S6 SC — Cascate di stop altrui ai livelli salienti

- **Meccanismo.** Gli ordini stop si raggruppano appena oltre numeri tondi e massimi/minimi recenti; quando il prezzo
  li tocca diventano ordini a mercato e il movimento accelera (Osler 2003, 2005 sui cambi; Bhattacharya et al. sulle
  azioni attorno ai numeri tondi, citato a memoria e NON VERIFICATO; stato degli altri in `sources/`). Chi perde: chi ha lo stop dove l'hanno tutti.
- **Modello.** Probabilità di attraversamento del livello (moto con volatilità intraday non stazionaria) e salto
  condizionato dopo l'attraversamento.
- **Dati.** Barre a 1 minuto (IBKR; gratis con il conto) di titoli liquidi.
- **Costi.** 6–10 pb per giro (CFD).
- **Limite superiore.** $0{,}12$–$0{,}57\,\%$ al giorno; lordo necessario 15 pb per evento.
- **Probabilità.** $p_0=0{,}05$ (prove forti sui cambi, deboli sulle azioni; nelle azioni gli stop sono spesso nascosti
  al broker e gli algoritmi li cercano). $G-\log10<0$: la conferma non separa l'effetto dalla scelta.
- **Falsificazione.** Rendimento a 15–30 minuti dopo il primo attraversamento del massimo del giorno prima, contro un
  attraversamento placebo a un livello non saliente: differenza sotto il costo.
- **Rischi.** I livelli "salienti" sono infiniti (molteplicità); va fissata una sola famiglia prima.

### S7 MR — Il motore dei segnali dello Sniper (z intraday su profilo non stazionario)

- **Meccanismo.** Nessun perdente identificato: è una regola generica (`breakout_z` o `reversion_z` a $|z|\ge2$ sul
  profilo intraday e sulla $\hat\Sigma$ EWMA; `agent/sniper/levels.py`).
- **Modello.** Già costruito, con le probabilità nulle di Cox–Miller per TP e SL.
- **Dati.** Barre a 5 minuti delle mega cap dal tuo IBKR (lo strumento di archivio c'è).
- **Costi.** 6 pb per giro (CFD) contro una $\sigma$ di 30 pb sull'orizzonte del segnale.
- **Limite superiore.** CT Cor. 5.4: a 5–30 minuti, con un'attività all'1,5–2 % giornaliero e 6–10 pb di costo, serve
  una correlazione segnale–rendimento di 0,2–0,3. Con un lordo plausibile di 4 pb **anche se l'effetto è vero il netto è
  negativo**: passa solo per caso.
- **Probabilità.** $p_0=0{,}03$; P(obiettivo) $\approx0$.
- **Falsificazione.** Il replay del `REPORT_SIGNALS.md` sulle barre IBKR 2016–2026: rendimento netto medio $\le0$.
  È economico e chiude bene lo strumento del progetto: lo consiglio come compito meccanico, non come direzione.
- **Rischi.** Il riempimento a $O_{k+1}$ è a latenza zero (`SIGNALS.md` §7): usare il riempimento causale dei libri.

### S8 EV — Varianza programmata sugli utili: salto implicito contro un modello di salto (scelto)

- **Meccanismo.** Sugli annunci trimestrali il prezzo salta a un istante noto. Le opzioni prezzano quel salto (la
  "mossa implicita"); un modello del salto costruito sulla storia degli annunci del titolo (salto a tempo noto con
  ampiezza che varia nel tempo) può dire se l'assicurazione è cara o a buon mercato. La letteratura ha i due segni:
  Dubinsky et al. (2019) misurano un premio per il rischio di salto, Gao–Xing–Zhang (2018) trovano che comprare
  *straddle* prima degli annunci ha reso (LETTERATURA, stato in `sources/`). Chi perde: chi paga male l'assicurazione.
- **Modello non stazionario.** Ampiezza del salto all'annuncio come variabile che cambia nel tempo e fra titoli
  (storia dei salti del titolo, volatilità implicita fuori evento, regime di mercato); confronto fra la distribuzione
  prevista del salto e quella implicita (la differenza fra la varianza implicita della scadenza che contiene l'annuncio
  e quella delle scadenze vicine isola il salto). Entrata alla chiusura prima dell'annuncio, uscita alla chiusura
  successiva; la perdita massima è fissata dalla struttura (farfalla o *straddle* comprato).
- **Dati.** Date degli annunci con ora (prima dell'apertura / dopo la chiusura): gratuite per esempio da Yahoo (NON
  VERIFICATO in storia); **prezzi storici delle opzioni: non gratuiti** (IBKR non fornisce le opzioni scadute,
  VERIFICATO); esiste forse un pannello pubblico gratuito di fine giornata (NON VERIFICATO; va cercato prima di tutto),
  altrimenti un fornitore a pagamento (prezzo NON VERIFICATO). Senza storia la misura è solo in avanti, e lenta.
- **Costi.** Commissione 0,65 USD a contratto con minimo 1 USD per ordine (VERIFICATO): ~1–2 % del premio per giro;
  forchetta 3–8 % del premio: IPOTESI 6 % per giro.
- **Limite superiore.** $0{,}14\,\%$ al giorno a H1 (9 % del premio lordo), $0{,}98\,\%$ con 14 %; la leva è interna
  (frazione di Kelly del capitale in premio $\approx0{,}2$, compatibile con 1000 €); lordo necessario 11,7 % del premio.
- **Probabilità.** $p_0=0{,}08$ (segno incerto in letteratura, costo alto). Con un pannello 2023-01 → 2026-07 di circa 300
  titoli (4200 eventi) potenza 0,63, P(cancello) 0,10, P(obiettivo) 0,6 %; ma $G-\log10<0$: per separare l'effetto dalla
  scelta serve un universo più largo (circa il doppio degli eventi) o un effetto più grande.
- **Falsificazione.** P&L netto medio per evento della struttura pre-registrata sulla finestra di conferma $\le0$.
- **Rischi.** Prezzi di metà forchetta irrealistici; eventi fuori orario; selezione dei titoli con opzioni liquide.

### S9 IX — Domanda anelastica degli indici

- **Meccanismo.** Tra annuncio e data effettiva di un'inclusione i fondi indice devono comprare; gli arbitraggisti
  anticipano. Greenwood–Sammon documentano la scomparsa dell'effetto sull'S&P 500 (LETTERATURA, stato in `sources/`);
  sugli indici piccoli e sulla ricostituzione Russell potrebbe restare qualcosa.
- **Dati.** Elenchi degli annunci con data e ora (comunicati S&P DJI; liste preliminari Russell; storia gratuita NON
  VERIFICATA); prezzi giornalieri.
- **Costi.** 20–30 pb per giro (titoli più piccoli).
- **Limite superiore.** Con 5 sedute a 2:1 serve un lordo di 204 pb: escluso dall'obiettivo per aritmetica.
- **Probabilità.** $p_0=0{,}08$; pochi eventi l'anno, $G-\log10<0$.
- **Falsificazione.** Rendimento coperto annuncio→data effettiva sotto il costo.
- **Rischi.** Ora dell'annuncio (spesso dopo la chiusura: l'effetto d'annuncio non è catturabile); sopravvivenza.

### S10 DH — Drawdown profondi e tenuta del supporto: il Dislocation Hunter

- **Meccanismo.** Come S1 a un mese, con il rischio opposto del momentum (i perdenti continuano) e delle "trappole di
  valore". Il Dislocation Hunter filtra con correlazione, singolarità olomorfe e una probabilità di Kaplan–Meier di
  rimbalzo dal supporto $>80\,\%$. Per il Fatto 1 una probabilità di rimbalzo alta non dice nulla sulla media.
- **Dati.** Giornalieri; il suo *paper trading* congelato è già una misura in avanti, sul tuo computer.
- **Limite superiore.** 10 sedute a 2:1: serve un lordo di 219 pb; escluso dall'obiettivo per aritmetica.
- **QC-D1** (solo la gamba del drawdown, senza i filtri): $+36$ pb $[+1;+72]$ per evento, con sopravvivenza a favore e
  anni alterni ($-35$ pb nel 2008, $+104$ nel 2009).
- **Probabilità.** $p_0=0{,}08$.
- **Falsificazione.** I risultati del suo *paper trading* (endpoint del protocollo congelato), che non consumano nulla.
- **Rischi.** Sopravvivenza; selezione dei filtri dopo i dati (il protocollo congelato la previene).

### Scartati prima dei dieci (una riga ciascuno)

| Idea | Perché fuori |
|---|---|
| tenere solo la notte (tiro alla fune notte/giorno) | un giro al giorno costa più dell'eccesso storico della notte sulla giornata |
| coppie cointegrate con parametri variabili | quattro gambe con il minimo per ordine a 1000 €; letteratura: profitti spariti al netto dopo il 2002 |
| corto su entrambi gli ETF a leva (rialzo e ribasso) | con sottostante martingala il valore atteso di un prodotto a leva ribilanciato ogni giorno è costante: il "decadimento" è nella mediana, non nella media (Fatto 1); costa il prestito; acquisto vietato dai PRIIPs |
| premio di varianza a scadenza giornaliera (0DTE) | premio con Sharpe dell'ordine di 1: escluso dall'aritmetica di `PREMIA_X2.md`; storia delle opzioni a pagamento; vendere lotterie |
| perpetual su azioni fuori orario | KQ2: il prezzo fuori orario prevede l'apertura senza distorsione |
| deriva dopo gli utili, notizie | è "informazione", il campo della sessione parallela; e Martineau 2022 la dà per scomparsa sulle grandi |
| criptovalute | tutte le direzioni misurate sono chiuse (§1) |

## 4. Verifica rapida QC-D1 (esplorativa, solo per ordinare)

**Regola** (`quickcheck_daily.py`, `RULES`, sha256 `30a65d1b…` nella riga 1 del registro, commit `8559309` spinto prima
dello scarico). Barre giornaliere Yahoo 2005-06-01 → 2016-02-29 dei 503 membri **attuali** dell'S&P 500 (464 con dati),
prezzi aggiustati per split e dividendi; segnali dal 2006-01-03 al 2015-12-31; esito = rendimento semplice del titolo
meno la media equipesata dell'universo sullo stesso intervallo (sovrapposizione rispetto al buy-and-hold equipesato);
idoneità: prezzo $\ge5$ USD e controvalore mediano a 60 giorni $\ge5$ milioni; incertezza dal bootstrap per settimana
(B = 2000, seme 20261118). Quattro celle primarie, una per scenario; secondarie riportate, mai decisive.
**Non letto né chiesto**: 2016-01-01 → 2026-07-31 (riservato a una conferma) e nulla dal 2026-08-01.

| Cella (scenario) | Regola | Eventi | Media (pb) | IC 90 % (pb) | Costo base (pb) | Esito pre-registrato |
|---|---|---|---|---|---|---|
| RL (S1) | $z\le-3$; lungo apertura $t{+}1$ → chiusura $t{+}5$ | 7430 | $+15{,}6$ | $[-3{,}6;+35{,}6]$ | 10 | indeterminato |
| AO (S4) | $z\ge3$ e volume $\ge3\times$; corto apertura $t{+}1$ → chiusura $t{+}1$ | 2955 | $-0{,}3$ | $[-8{,}8;+8{,}5]$ | 10 | **chiuso** |
| CA (S2) | $z_u\le-3$ (intraday); lungo chiusura $t$ → apertura $t{+}1$ (contaminato) | 6537 | $+7{,}0$ | $[+1{,}8;+12{,}7]$ | 8 | non chiuso (limite sup.) |
| DH (S10) | primo drawdown $\le-15\,\%$ a 21 sedute; lungo apertura $t{+}1$ → chiusura $t{+}10$ | 4780 | $+36{,}3$ | $[+1{,}0;+72{,}4]$ | 10 | indeterminato |

Secondarie (MISURATO, `results/qc_d1.json`):

| | VIX $<15$ | $15\le$ VIX $<25$ | VIX $\ge25$ | altro |
|---|---|---|---|---|
| RL | $-6{,}6$ $[-22;+10]$ | $-7{,}1$ $[-22;+8]$ | **$+90{,}1$ $[+23{,}5;+156{,}9]$** (1726 eventi) | 2008: $+148$; 2009: $-68$; le 5 settimane migliori fanno il 129 % del totale; a 1 seduta $-2{,}3$, a 2 sedute $+3{,}3$; corto sui vincenti $+11{,}2$ $[-2{,}8;+26{,}0]$ |
| AO | $-4{,}5$ | $-6{,}8$ | $+28{,}7$ $[-7{,}8;+62{,}3]$ | lungo il giorno dopo un ribasso d'attenzione: $-1{,}3$ |
| CA | $-0{,}6$ | $+7{,}5$ | $+14{,}7$ | corto sui vincenti dell'intraday: $+11{,}7$ $[+6{,}9;+16{,}2]$; 2015: $-9{,}9$ |
| DH | $-5{,}9$ | $+23{,}2$ | $+49{,}2$ | 2008 $-35$, 2009 $+104$, 2015 $+103$ |

**Lettura.**

1. **Nessuna cella giornaliera si avvicina al lordo necessario per l'obiettivo** (155 pb per RL a 5 sedute, 34 per CA,
   219 per DH): conferma l'esclusione aritmetica del §2.2 con numeri, anche con la sopravvivenza a favore.
2. **La reversione di liquidità esiste nei regimi di crisi** (90 pb a 5 sedute con VIX $\ge25$, intervallo che esclude
   il costo), è negativa altrove ed è una lotteria nel tempo (quasi tutta nel 2008). È la forma esatta prevista da Nagel
   e dalla Prop. 2: il valore sta nel sapere quando. Ma l'informazione vive nelle crisi, e nel 2016–2026 ce ne sono
   poche: la conferma non avrebbe potenza (§3, S1).
3. **L'asta di chiusura vale la commissione anche nel caso più favorevole** (segnale contaminato): S2 quasi chiuso.
4. **L'inversione del giorno dopo un giorno d'attenzione non c'è sulle large cap**: S4 chiuso nella forma senza gap;
   resta la versione con il gap, che si misura con gli stessi dati di S5.

Difetti dichiarati prima: sopravvivenza (membri di oggi), apertura Yahoo non garantita come prezzo d'asta, segnale
contaminato in CA, mia conoscenza del periodo. Nessun parametro è stato toccato dopo aver visto i numeri.

## 5. Ordinamento motivato

Criteri, nell'ordine: (1) l'aritmetica del tetto di leva non esclude l'obiettivo con un effetto plausibile (lordo
necessario / lordo ottimistico $\le1{,}2$); (2) P(obiettivo), che contiene già la verifica rapida; (3) $G-\log10$ nella
finestra di conferma disponibile (DF Cor. 3.3: se $\le0$ la conferma non distingue l'effetto dalla scelta, e va
allargata prima di congelare); (4) costo e tempo della misura; (5) eseguibilità per te. S4 ha un $G-\log10$ migliore
di S8 ma una probabilità più bassa, perché la verifica rapida ne ha chiuso la forma senza gap.

| Posto | Scenario | (1) | (3) | (2) P(obiettivo) | (4) misura | (5) esecuzione | Decisione |
|---|---|---|---|---|---|---|---|
| 1 | **S3 LE** | 1,17 | +0,93 | 1,6 % | dati gratis dal tuo IBKR, qualche ora di scarico; una sessione | CFD su indice: tariffa VERIFICATA, forchetta da leggere sul conto | **scelto** |
| 2 | **S8 EV** | 0,84 | $-0{,}37$ | 0,6 % | serve un pannello storico di opzioni (gratis solo se esiste quello da verificare) | opzioni USA ammesse (VERIFICATO) | **scelto, con il vincolo dei dati** |
| 3 | S4 AO (col gap) | 0,69 | +1,30 | 0,3 % | intraday dell'intero mercato, da procurare | CFD corto | ripiego se S8 è impraticabile |
| 4 | S6 SC | 0,94 | $-0{,}64$ | 0,3 % | IBKR, 1 minuto | CFD | rinviato |
| 5 | S1 RL | 1,93 | $-0{,}49$ | 0,1 % | gratis (sopravvivenza da correggere) | azioni | escluso dall'obiettivo; effetto vero probabile solo in crisi |
| 6 | S9 IX | 1,36 | $-1{,}49$ | 0,1 % | elenchi da costruire | azioni | escluso dall'obiettivo |
| 7 | S10 DH | 1,46 | $-1{,}41$ | < 0,1 % | il tuo *paper trading* | azioni | escluso dall'obiettivo; leggere il suo esito |
| 8 | S2 CA | 1,36 | $-1{,}59$ | < 0,1 % | — | — | quasi chiuso (QC-D1) |
| 9 | S5 ORB | 2,59 | — | ≈ 0 | intraday dell'intero mercato | CFD su azioni 5:1 | escluso dall'obiettivo dai numeri del lavoro (serve leva 15,5×) |
| 10 | S7 MR | 1,39 | — | 0 | gratis, codice pronto | — | da chiudere come compito meccanico |

**Perché proprio questi due.** S3 LE è l'unico scenario in cui il perdente è *obbligato per regola* a trattare in un
istante noto ogni giorno (come i fondi indice, ma non quattro volte l'anno), il veicolo costa circa 3 pb per giro e la
leva del CFD su indice trasforma pochi punti base per evento nella crescita giornaliera che l'obiettivo richiede; la
sua conferma ha l'errore standard più piccolo (1,2 pb) e regge la penalità di selezione. S8 EV usa l'opzione, un
veicolo in cui la leva non è il vincolo, ha un istante noto (l'annuncio) e un modello non stazionario con
un ruolo preciso (il salto previsto contro quello implicito); il suo limite è statistico e di dati, non aritmetico.
I due sono indipendenti: uno vive sull'indice nell'ultima mezz'ora, l'altro sui singoli titoli nelle notti degli
annunci.

**Che cosa ha cambiato le fonti verificate.** Avevo scelto S5 ORB come secondo prima di leggere il lavoro sul PDF: è
l'unico risultato pubblicato della taglia giusta, ma letto per intero dice da solo che, alla leva consentita, rende un
terzo dell'obiettivo senza contare la forchetta (S5 sopra). È la lezione di PREMIA_X2 (Prop. 1, 4): uno Sharpe alto
(2,81) non è una crescita alta se la leva è vincolata.

**Che cosa non farei.** Non confermerei la reversione di liquidità (S1) per l'obiettivo: anche se vera, a 2:1 e 5 sedute
non ci arriva, e la sua informazione vive in poche settimane di crisi. Non spenderei la finestra 2016–2026 su S2, S5,
S9, S10.

## 6. Bozze di pre-registrazione (da congelare in una sessione successiva)

Regole comuni: registro proprio con catena di hash (`research/registry.py`), una riga di pre-registrazione committata e
spinta prima di scaricare; finestre **esplorazione 2005-01-01 → 2015-12-31**, **conferma 2016-01-01 → 2026-07-31 una
sola volta** (nessun parametro toccato dopo l'esplorazione), poi **verifica in avanti su carta** dal giorno del
congelamento (il periodo riservato del progetto dal 2026-08-01 si usa solo così, con una regola congelata); nessun
ordine; costi pessimistici fissati prima; eccesso come sovrapposizione rispetto al buy-and-hold dello stesso asset
(§2.1); inferenza HAC (Newey–West, ritardo $\lfloor4(T/100)^{2/9}\rfloor$) e bootstrap a blocchi; il conto di tutte le
righe del registro che toccano gli stessi eventi entra in $K$.

### 6.1 S3 LE — "ultima mezz'ora dell'indice" (bozza)

| Voce | Bozza |
|---|---|
| Domanda | Il rendimento dell'ultima mezz'ora dell'S&P 500, previsto dalla traiettoria della giornata fino alle 15:30 New York e dal regime di copertura, supera in media il costo di un CFD su indice? |
| Dati | barre a 5 minuti TRADES di SPY (orario regolare) dal tuo IBKR, 2005-01-03 → 2026-07-31, `agent.data.ibkr_archive pull --tickers SPY --interval 5m` (scaricate senza guardarle; sha256 nel registro); VIX e VIX3M giornalieri (Cboe/FRED). Mezze giornate escluse. |
| Segnale | $x_1$ = rendimento 09:30–10:00; $x_2$ = rendimento 10:00–15:30; $\hat\sigma$ = volatilità attesa dell'ultima mezz'ora (EWMA delle ultime 20 sedute sullo stesso intervallo); regime $\gamma$ = indicatore pre-dichiarato fra due soltanto, da scegliere **in esplorazione** e poi fissare: (a) VIX $\ge$ sua mediana a 1 anno, (b) VIX3M/VIX $<1$ (inversione della curva). Previsione $\hat r=\beta_1x_1+\beta_2x_2$ (con interazione col regime), coefficienti stimati in esplorazione e **congelati** |
| Regola | alle 15:30 se $|\hat r|>c+\delta$ si apre nel verso di $\hat r$ con frazione $f=\min(\hat r_{\rm net}/\hat\sigma^2,\,L_{\max})$, $L_{\max}=10$ (metà del tetto ESMA, per prudenza); SL a $1{,}5\hat\sigma$ dall'entrata, nessun TP; uscita alla barra delle 15:55 (prima della chiusura del CFD: orario da verificare) |
| Riempimenti | entrata al prezzo d'apertura della barra delle 15:35 (5 minuti di ritardo) più mezza forchetta; SL eseguito all'apertura della barra successiva al tocco se c'è un salto; uscita all'apertura della barra delle 15:55 meno mezza forchetta |
| Costi | per giro: commissione del CFD IBUS500 (0,005 % del valore, minimo 1 USD per ordine: VERIFICATO) + forchetta letta sul conto prima di congelare; base 3 pb, stress 5 pb; nessun finanziamento (intraday) |
| Endpoint primario | media netta per evento nella finestra di conferma, stress 5 pb, $t_{\rm HAC}\ge1{,}645$ (unilaterale al 5 %) **e** media netta positiva in entrambe le metà (2016–2020, 2021–2026-07) |
| Endpoint dell'obiettivo (secondo cancello) | crescita media $E\log(1+r_d)$ del conto di sovrapposizione alla frazione congelata $\ge\ln1{,}005$ per seduta; riportata sempre, cancello solo dopo il primo |
| Potenza (prima di guardare) | con $s=35$ pb e circa 880 eventi nel terzile estremo: ES $\approx1{,}2$ pb, MDE $\approx2{,}9$ pb; per un netto vero di 3 pb potenza $\approx0{,}8$ (0,4 dopo la penalità di scelta fra dieci); con tutte le sedute e una regola continua l'informazione sale (in campione $\rho^2/2\approx0{,}008$ nat per seduta lordi) |
| Molteplicità | in esplorazione al più 8 varianti (2 regimi × 2 soglie $\delta$ × 2 orari d'entrata), contate; in conferma **una** regola |
| Cosa la ferma | primo cancello fallito ⇒ direzione chiusa, nessuna variante in conferma |
| Rischi da trattare nella sessione | prezzo del CFD contro SPY (base intraday); orari e chiusura del CFD; dividendi irrilevanti (intraday); KQ3 ha già guardato una domanda vicina sul 2026 (dichiararlo) |

### 6.2 S8 EV — "salto degli utili" (bozza)

| Voce | Bozza |
|---|---|
| Domanda | Una struttura d'opzioni a rischio definito, aperta alla chiusura prima di un annuncio trimestrale e chiusa alla chiusura successiva, nel verso indicato dal confronto fra il salto previsto da un modello non stazionario e quello implicito nei prezzi, rende in media più della forchetta e delle commissioni? |
| Dati | (a) date e ore degli annunci (prima dell'apertura / dopo la chiusura), con la fonte e lo sha256 di ogni scarico; (b) pannello di fine giornata delle catene d'opzioni (denaro, lettera, volatilità implicita) dei titoli con opzioni liquide, 2019-01 → 2026-07; (c) prezzi giornalieri dei sottostanti. **Prima di tutto**: verificare se esiste un pannello gratuito utilizzabile (copertura, campi, licenza); altrimenti scegliere un fornitore e il suo prezzo. Nessun dato dal 2026-08-01 |
| Salto implicito | dalla struttura per scadenze: varianza totale implicita della scadenza che contiene l'annuncio meno la varianza diffusiva interpolata dalle scadenze vicine ⇒ $\sigma^2_{J,\rm imp}$ (formula classica, da riscrivere e verificare nella sessione) |
| Salto previsto | modello non stazionario fissato in esplorazione fra **due soli** candidati: (a) media mobile esponenziale dei quadrati dei salti agli ultimi 8 annunci del titolo, scalata dal rapporto fra la volatilità realizzata attuale e quella media; (b) regressione trasversale del logaritmo del salto su salto passato, volatilità implicita fuori evento, settore e regime di mercato. Coefficienti congelati alla fine dell'esplorazione |
| Regola | segnale $Q=\hat\sigma_J/\sigma_{J,\rm imp}$; se $Q>1+\delta$ si **compra** lo *straddle* alla scadenza più vicina che contiene l'annuncio; se $Q<1-\delta$ si **vende** una farfalla di ferro (rischio definito) con ali a una distanza fissa; altrimenti niente. Frazione del capitale in premio (o in perdita massima) $\le$ un tetto pre-fissato (IPOTESI: 10 %), al più 4 eventi aperti |
| Riempimenti | entrata al prezzo di **lettera** per ciò che si compra e di **denaro** per ciò che si vende alla chiusura (mai al prezzo medio); uscita alla chiusura successiva allo stesso modo; eventi senza quotazione valida esclusi e contati |
| Costi | commissione del conto (0,65 USD a contratto, minimo 1 USD per ordine) più la forchetta pagata per intero; esercizio e assegnazione non modellati (uscita prima della scadenza) |
| Finestre | **esplorazione 2019-01 → 2022-12** (scelta fra i due modelli e di $\delta$, al più 6 varianti contate); **conferma 2023-01 → 2026-07 una sola volta**; poi in avanti su carta |
| Endpoint primario | P&L netto medio per evento, in percentuale del capitale a rischio, con ES raggruppato per data d'annuncio; $t\ge1{,}645$ unilaterale **e** segno positivo in entrambe le metà |
| Potenza (prima di guardare) | con $s\approx70\,\%$ del premio, un netto vero del 3 % del premio e circa 4200 eventi (300 titoli): $G\approx1{,}9$ nat, potenza 0,63; il cancello a priori (DF §6.5) chiede di allargare l'universo finché $G\ge3{,}09+\log K$ **prima** di congelare, altrimenti non congelare |
| Cosa la ferma | potenza a priori insufficiente ⇒ non si congela; conferma fallita ⇒ direzione chiusa |
| Rischi | prezzi di fine giornata non contemporanei a quelli del sottostante; annunci spostati; sopravvivenza dei titoli; la vendita di farfalle è vendere lotterie (code a sinistra raggruppate nelle stagioni: misurare la crescita, non solo la media) |

**S5 ORB, se lo vuoi comunque**: una replica pessimistica del lavoro sul periodo dopo la pubblicazione (2024-03 →
2026-07) dice se esiste un netto positivo con costi da conto grande; non può portare all'obiettivo (S5 nel §3). La
sessione che la facesse dovrebbe prima procurare le barre intraday dell'intero mercato con i delistati.

## 7. Rischi di misura comuni

- **Look-ahead**: il segnale non deve contenere il prezzo d'ingresso (QC-D1 lo mostra in CA); le classifiche (volume
  relativo, regime) solo con dati noti all'istante della decisione.
- **Sopravvivenza**: gratis ci sono solo i titoli vivi; per chi compra perdenti e titoli piccoli è la distorsione più
  grande. Rimedio pessimistico: un titolo senza prezzo all'uscita conta $-100\,\%$.
- **Selezione**: dieci scenari sono già $K=10$ ($\log K=2{,}3$ nat); le celle secondarie di QC-D1 guardate oggi contano
  per chi le riprende.
- **Non stazionarietà dell'effetto**: un effetto che decade (DF §5) va confermato sul periodo recente e diviso in metà.
- **Riempimenti**: mai al tocco; ordini stop al prezzo peggiore; latenza esplicita.

## 8. Che cosa non è verificato

- **Costi, accessi e norme**: lo stato di ogni fatto è nelle note `sources/*.md` (scritte da un subagente Sonnet;
  le pagine di IBKR sono state lette con una richiesta HTTP diretta perché lo strumento di lettura riceveva 403). NON
  TROVATI: la forchetta e gli orari esatti del CFD su indice; le tasse d'asta MOC/LOC; la leva effettiva del conto a
  margine di IBKR Ireland (margine "basato sul rischio"); il minimo di patrimonio del conto a margine; le regole del
  conto cassa; il permesso e il costo del prestito titoli per i corti; quali squilibri d'asta arrivano via API. NON
  VERIFICATI su fonte primaria: il 26 % su azioni e opzioni su azioni; la Rule 201. La pagina delle commissioni azioni
  riporta un massimo dell'1 % nella tabella e dello 0,5 % nelle note. Le pagine sono lette tramite un modello che
  riassume e la vista di un nodo non italiano può differire dalla tua: i numeri vanno ricontrollati sul conto prima di
  agire.
- **Letteratura**: gli articoli del §3 sono citati per il loro meccanismo; lo stato della lettura è in
  `sources/letteratura.md` (VERIFICATI su pagine dell'autore o versioni di lavoro: Nagel, Lou–Polk–Skouras,
  Llorente et al., Osler 2002, Greenwood–Sammon, Zarattini–Barbon–Aziz 2024, Zarattini–Aziz 2023; gli altri solo da
  riassunti su aggregatori: NON VERIFICATI). L'unico numero di un articolo che entra in un verdetto è quello di
  Zarattini–Barbon–Aziz (S5), letto sul PDF.
- **Probabilità a priori e ipotesi H1**: sono giudizi miei (IPOTESI), resi espliciti in `arith.py` perché si possano
  cambiare; i risultati di `arith.py` sono sensibili a $s$ e $c$.
- **QC-D1**: universo di oggi (sopravvivenza), apertura di Yahoo non garantita come prezzo d'asta, una sola fonte di
  prezzi, periodo che conosco dall'addestramento. È esplorativa e decide solo l'ordinamento.
- **Prop. 2 del §2.3**: dimostrata nel regime quadratico (sviluppo al secondo ordine della crescita), non per la
  crescita esatta.
- **Risultati del Dislocation Hunter** e dei backtest sui modelli: non nel repository.

## 9. Passo successivo e modello consigliato

1. **Tu** (senza guardare i dati): scarica con il tuo IBKR le barre a 5 minuti di SPY 2005-01 → 2026-07
   (`cd backend && python -m agent.data.ibkr_archive pull --tickers SPY --interval 5m --from 2005-01-03 --to 2026-07-31`,
   qualche ora per il ritmo di IBKR; `--to` è inclusivo e il limite superiore è la mezzanotte di New York del 2026-08-01,
   un sabato: nessuna barra dal 2026-08-01) e controlla sul conto: forchetta e orari del CFD sull'S&P 500 (IBUS500), leva
   offerta, permesso per le opzioni USA e i dati di opzioni. Se vuoi un risultato rapido sul progetto, i risultati del *paper trading* del
   Dislocation Hunter.
2. **Una sessione Opus** per S3 LE: leggere i due articoli, fissare segnale, regime e soglie in esplorazione
   (2005–2015), congelare la pre-registrazione del §6.1, eseguire **una** conferma 2016–2026-07, scrivere l'esito. Il
   lavoro di scrittura del codice e dei test può andare a subagenti Sonnet. È ragionamento (scelte di disegno con
   conseguenze sulla potenza), quindi Opus.
3. **In parallelo, una sessione Sonnet** (lavoro meccanico): cercare e verificare una fonte di catene d'opzioni storiche
   di fine giornata per S8 (gratuita se esiste, altrimenti prezzi e copertura dei fornitori) e una fonte storica delle
   date e ore degli annunci. Senza quella fonte S8 non si congela.
4. **Compito meccanico** (Sonnet, quando vuoi): chiudere S7 rigiocando i segnali dello Sniper sulle barre IBKR.

## Appendice — riprodurre

```bash
cd backend
```

```bash
python -m research.registry verify ../docs/research/scenarios_probability/registry.jsonl
```

```bash
python ../docs/research/scenarios_probability/arith.py
```

```bash
PYTHONPATH=. python ../docs/research/scenarios_probability/quickcheck_daily.py run --cache /percorso/quantdesk-data/scenarios_probability_qc_d1_v1
```

(`run` rifiuta di girare una seconda volta sullo stesso registro: per rifare i conti, copiare la cartella del
registro. Dipendenze: pandas, numpy; `yfinance` solo per `fetch`.)

| Riga del registro | Studio | Che cosa |
|---|---|---|
| 1 | `scenarios_probability.qc_d1.prereg` | regole di QC-D1, spinte prima dello scarico |
| 2 | `scenarios_probability.qc_d1.result` | risultati (esplorativi) |
