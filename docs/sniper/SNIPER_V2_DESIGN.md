# Intraday Sniper v2 ("Folletto"): multi-ticker, long/short — design e bozza di protocollo

Data: 2026-11-05. Base: `origin/main` @ `5663f26` (PR #13 inclusa: `measure_timing_v4`).
Stato: **bozza, solo documentazione**. Nessun codice, nessuna configurazione e nessun
protocollo esistente sono stati modificati. La bozza del protocollo è
`backend/agent/protocol/sniper_protocol_v2.draft.json` (`status: "draft"`, non congelata,
senza hash).
Scopo: solo ricerca. I book sono simulati, non c'è nessun ordine reale e
`tests/test_sniper_no_orders.py` deve restare valido.

**Domanda di ricerca.** Il Folletto (LLM pre-apertura + regole deterministiche simmetriche)
negozia intraday meglio di un buy-and-hold equipesato delle stesse azioni? La risposta
attesa è un insieme di numeri con intervallo di confidenza. Uno zero misurato bene è un
risultato valido e non esistono soglie di successo.

---

## 0. Fonti, decisioni prese, contraddizioni con il codice

### 0.1 Fonti lette

| Area | File |
|---|---|
| Istruzioni | `CLAUDE.md` (sezioni Intraday Sniper, segnali simulati, IBKR, Elfo v2/v4) |
| Sniper v1 | `backend/agent/sniper/{config,rules,levels,outcomes,signals,books,governor,daemon,replay,report,protocol,features,clock,data}.py` |
| Configurazione | `backend/agent/sniper_config.json`, `backend/agent/sniper_signals_config.json` |
| Protocolli | `backend/agent/protocol/sniper_protocol_v1.json` |
| Documenti | `docs/sniper/*`, `docs/ibkr/IBKR_SETUP.md` |
| Dati e LLM | `backend/services/intraday_bars.py`, `backend/services/local_llm.py`, `backend/integrations/ibkr/client_ids.py`, `backend/agent/nyse.py` |
| Misura | `backend/agent/measure_v4.py`, `backend/agent/measure_timing_v4.py` |
| Test | `backend/tests/test_sniper_no_orders.py` |

### 0.2 Decisioni dell'utente (non riaperte)

- **D1.** Universo: i 50 titoli USA più liquidi, scelti con una regola pre-registrata e congelati in un file.
- **D2.** Regole deterministiche simmetriche con $w_{i,s}\in[-1,1]$ e $\sum_i|w_{i,s}|\le 1$.
  - Flat forzato alle 15:45 New York, niente overnight.
  - Stop per trade e stop giornalieri.
  - Rule 201 simulata.
  - Costi: commissione + metà spread, come nella v1.
  - Costo di prestito intraday = 0.
- **D3.** Una sola chiamata LLM per seduta, prima dell'apertura.
  - Modello `elfo-qwen2.5-14b`, con la stessa versione di Ollama di Elfo.
  - Id anonimi, chiamata a chunk.
  - Menu chiuso: {breakout, reversion, filter, off}.
  - Nessuna chiamata LLM durante la seduta.
- **D4.** Matrice ombra completa titolo × modo, con i book L, R, S, $M_m$ e il riferimento EW-BH.
- **D5.** Processo, configurazione, database e protocollo propri.
  - Nulla di Elfo v2/v4 cambia.
  - Nessuna chiamata LLM all'ora dell'EOD di Elfo (17:30 NY).

### 0.3 Contraddizioni reali con il codice

Le contraddizioni sono segnalate, non risolte in silenzio. Dove serve una scelta, la raccomandazione è al §D o al §H.

| # | Contraddizione | Dove | Conseguenza per la v2 |
|---|---|---|---|
| C1 | Il `Ledger` è **long-only**: «a sell larger than the position is REJECTED (no shorting)». `Book.allow_short` è `Literal[False]` (DESIGN S7) | `agent/ledger.py:13`, `agent/sniper/config.py` | La v2 non può riusare il Ledger. Serve un simulatore a posizioni con segno, nuovo e in file nuovi (§1.4). Il Ledger resta intatto perché lo usa Elfo |
| C2 | `s0_filter` e `regime_filter_v1` sono **long/flat per costruzione**: LONG se il rischio è assente, altrimenti FLAT. Non sono una regola direzionale, e «estenderli ai due lati» non è definito | `agent/sniper/levels.py::direction`, `agent/sniper/rules.py` | Propongo `filter_sym` (§1.3), una versione dispari rispetto al riflesso del prezzo. **Domanda H1** |
| C3 | Due convenzioni di fill nel codice. I segnali v1 riempiono a $O_{k+1}$, cioè a latenza zero (`signals.py`: «zero-latency assumption»). I book v1 riempiono all'Open della prima barra da 5m che inizia dopo l'istante di decisione | `signals.py`, `books.py` | La v2 usa **solo il fill causale** dei book, per ogni modo (§1.4) |
| C4 | Commissione fissa di 2,95 EUR per ordine. Con sleeve di capitale $1/K$ il costo in bps dipende da $K$ e rompe la linearità book = Σ celle | `sniper_config.json: costs` | Commissione proporzionale a un nozionale di riferimento congelato (§D-iii) |
| C5 | IBKR senza abbonamento: anche le barre storiche recenti arrivano con circa 15 minuti di ritardo. Il clientId 53 è già del runner dei segnali v1 | `CLAUDE.md` (IBKR), `services/intraday_bars.py`, `client_ids.py` | IBKR non è utilizzabile in diretta senza abbonamento. Se scelto, servirebbe un clientId nuovo, non il 53 (§D-ii) |
| C6 | `CLAUDE.md` descrive l'inferenza di Elfo v2 come «CPU-only» con timeout di 1800 s. La macchina descritta ha una RTX 5060 da 8 GB e misura 11–14 tok/s | `CLAUDE.md` | Innocua: è solo un disallineamento della documentazione. I timeout della v2 sono dimensionati sui numeri misurati (§E) |
| C7 | `services/local_llm.check_loopback` accetta solo URL di loopback. Con Ollama nativo su Windows e il demone in WSL2 serve la rete **mirrored**, già documentata per TWS in `docs/ibkr/IBKR_SETUP.md` | `services/local_llm.py` | È un prerequisito operativo, non una modifica al codice. **Domanda H7** |
| C8 | La regola di casa «T < 60 ⇒ descrittivo» e un'epoca che inizia a dicembre: con meno di 60 sedute **nessun** endpoint è inferenziale | `measure_v4.T_INFERENTIAL` | Raccomando un'epoca di 60 sedute (§B.3, §D-iv). **Domanda H2** |

---

## 1. Oggetti del disegno

### 1.1 Universo (D1)

Regola pre-registrata, calcolata una volta al **giorno di riferimento** $d_U$ (proposta: venerdì 2026-11-20). Il risultato è congelato in `backend/agent/sniper_v2_universe.csv`, con il suo SHA-256 nel protocollo.

1. **Pool candidato.** Unione dei costituenti di S&P 500 e Nasdaq-100 a $d_U$, da un'istantanea salvata con hash.
   - Restano solo le azioni ordinarie con listing primario NYSE o Nasdaq.
   - Si escludono ETF, ETN, fondi, ADR e privilegiate.
   - Per le classi multiple dello stesso emittente (es. GOOGL/GOOG) si tiene solo quella con il dollar volume maggiore: due serie con $\rho\approx 1$ sprecherebbero due slot.
2. **Lookback congelato.** Le 60 sedute NYSE che terminano a $d_U$.
3. **Filtri rigidi.**
   - Prezzo mediano ≥ 10 USD.
   - Copertura ≥ 95% delle barre da 5m attese nel lookback.
   - **Proxy di easy-to-borrow:** capitalizzazione ≥ 10 mld USD e nessuna presenza nelle Reg SHO threshold list di NYSE o Nasdaq durante il lookback.
4. **Filtro spread.** Si calcola lo spread Corwin–Schultz mediano delle barre da 5m (coppie dentro la stessa seduta, come `rules.cs_spread_median`). Si esclude chi supera 2 × la mediana dei 100 candidati con il dollar volume maggiore. È un filtro relativo, senza soglia in bps da tarare.
5. **Ranking.** Dollar volume mediano giornaliero, $\operatorname{med}_d(C_d V_d)$ sul lookback. Si prendono i primi 50; a parità decide l'ordine lessicografico del ticker.

Il file salva per ogni titolo:
- rango, dollar volume mediano, spread CS mediano in bps, prezzo mediano;
- i flag dei filtri, $d_U$, il lookback e la sorgente dei dati.

L'universo **non** cambia durante l'epoca. Una delisting o una fusione sono incidenti: il titolo resta nella griglia con $w=0$ dall'evento in poi.

### 1.2 Griglia temporale (include l'overnight)

Sedute $s=1,\dots,T_g$ dell'epoca (tutte le sedute NYSE, comprese le mezze giornate), titoli $i=1,\dots,N$ con $N=50$.

**Intervalli della seduta $s$.** Si indicizzano con $j\in\{0,1,\dots,n_b(s)\}$:
- $j=0$ è l'**intervallo overnight**, dalla chiusura regolare di $s-1$ (16:00, o 13:00 nelle mezze giornate) all'Open delle 09:30 di $s$;
- $j\ge 1$ è la $j$-esima **barra da 5m** della seduta regolare: $n_b=78$, oppure 42 nelle mezze giornate.

La griglia di misura è sempre quella da **5m**, qualunque sia l'intervallo decisionale (§D-i): i fill avvengono all'Open di barre da 5m, quindi i pesi sono costanti su ogni intervallo della griglia e l'identità di §A.1 è esatta.

**Prezzi** (barre grezze, non aggiustate; §D-ii). $P_{i,s,0}=O_{i,s,1}$, l'Open della prima barra, e $P_{i,s,j}=C_{i,s,j}$ per $j\ge1$, con $C_{i,s-1,\text{last}}$ chiusura della seduta precedente.

**Rendimenti semplici:**

$$
r_{i,s,0}=\frac{\kappa_{i,s}\,O_{i,s,1}+D_{i,s}}{C_{i,s-1,\text{last}}}-1,\qquad
r_{i,s,1}=\frac{C_{i,s,1}}{O_{i,s,1}}-1,\qquad
r_{i,s,j}=\frac{C_{i,s,j}}{C_{i,s,j-1}}-1\ (j\ge2),
$$

- $D_{i,s}$ è il dividendo per azione con data ex = $s$;
- $\kappa_{i,s}$ è il fattore di split con effetto all'apertura di $s$.

Il prodotto $\prod_j(1+r_{i,s,j})$ è il rendimento close-to-close total-return della seduta. Le azioni societarie si leggono da una tabella giornaliera propria, congelata a fine epoca. Agiscono **solo** sull'intervallo overnight, perché le decisioni intraday usano rendimenti dentro la seduta, che non ne sono toccati.

**Vincolo strutturale.** Per ogni book di trading, $w_{b,i,s,0}=0$ (overnight) e $w_{b,i,s,j}=0$ su ogni barra che inizia alle 15:45 o dopo (flat forzato). L'EW-BH invece è investito su tutta la griglia.

### 1.3 Modi simmetrici (D2, D3)

Tutti i modi usano lo stato di volatilità **già implementato** in `levels.py`:
- il profilo intraday $v_k$ su 20 sedute;
- $\hat\Sigma_s$, una EWMA con λ = 0,94 congelata all'apertura e funzione delle sole sedute $<s$;
- lo score $z_{i,s,k}=\ln(C_{i,s,k}/O_{i,s,1})/\sqrt{\hat\Sigma_{i,s}V_k}$.

I parametri dei segnali v1 sono ereditati **senza modifiche** e restano ipotesi dichiarate, non tarate:

| Parametro | Valore |
|---|---|
| $z^*$ | 2,0 |
| $k_{tp}$, $k_{sl}$ | 2, 1 |
| $H_{\max}$ | 6 barre |
| $H_{\min}$ | 2 barre |

Cambiarli adesso aggiungerebbe gradi di libertà del ricercatore.

L'obiettivo di posizione della cella è $\theta_{i,s,k}\in\{-1,0,+1\}$, deciso all'istante $d_k=e_k+g$, dove $e_k$ è la fine della barra decisionale $k$ e $g=3$ min.

| Modo | Definizione | Uscite |
|---|---|---|
| `breakout` (= `breakout_z`) | Da flat: $\theta=+1$ se $z\ge z^*$, $-1$ se $z\le -z^*$, 0 altrimenti | TP $=Ee^{\pm a}$, SL $=Ee^{\mp b}$ con $a=k_{tp}S$, $b=k_{sl}S$, $S=\sqrt{\hat\Sigma\sum_{j=k+1}^{k+H}v_j}$ (`levels.make_levels`). Uscita a tempo a fine barra $k+H$; flat alle 15:45 |
| `reversion` (= `reversion_z`) | Come sopra con il segno invertito | Uguali |
| `filter` → **`filter_sym`** (proposta, C2) | Direzione di seduta $\delta_{i,s}=\operatorname{sgn}(z_{i,s,k_0})$ alla prima barra decisionale ($k_0$, 09:30–09:45; $z=0$ ⇒ flat tutta la seduta). Si applica la logica di `regime_filter_v1` con LONG sostituito da $\delta$: $\theta=\delta$ se RISK è falso (con `confirm_bars` = 2 per il rientro), $\theta=0$ se RISK è vero | Nessuna barriera (come S0 v1); stop giornaliero della sleeve; flat alle 15:45 |
| `off` | $\theta\equiv0$ | — |

**RISK** è `rules.risk_flags`. Usa le soglie $\theta_{\text{shock}},\theta_{\text{gap}}$ **per titolo**, tarate come nella v1 (quantili delle feature, mai P&L) sulle 15 sedute di taratura pre-epoca. Ogni titolo ha la propria quantum dynamics sui 10 titoli dell'universo più correlati, scelti sulla stessa finestra e congelati, come `default_peers` della v1.

**Equivarianza** (proprietà verificabile, invariante I8 di §F). Sia $\mathcal R$ il riflesso del cammino di seduta attorno all'apertura, $\ln\tilde P=2\ln O_{s,1}-\ln P$, applicato a tutti i titoli e a tutte le sedute passate.
- Sono invarianti: $v_k$ e $\hat\Sigma$ (funzioni dei quadrati), le intensità di shock della CWT ($|W|^2$ di $-x$), le correlazioni tra titoli (quindi il gap QD) e gli spread CS (dipendono dai range $\ln H/L$).
- Per lo score vale $\tilde z=-z$.
- Quindi per `breakout`, `reversion` e `filter_sym` vale $\tilde\theta=-\theta$. Le barriere sono simmetriche in log-prezzo, quindi il P&L lordo **logaritmico** di ogni trade è invariato.
- Fanno eccezione due elementi asimmetrici dichiarati:
  - la Rule 201, che vieta solo nuovi short;
  - la convenzione dei rendimenti semplici: $e^y-1\ne 1-e^{-y}$ al second'ordine.

Senza C2 risolta, il `filter` long-only della v1 violerebbe D2: $\mathcal R$ manderebbe LONG in LONG.

### 1.4 Celle: il simulatore a capitale unitario

La **cella** $(i,m,s)$ è una sleeve di capitale 1 all'inizio della seduta che segue il modo $m$ sul titolo $i$. La matrice $\Pi=\{\pi_{i,s,m}\}$ raccoglie il P&L netto di seduta di ogni cella, in frazione del capitale della sleeve, con $\pi_{i,s,\text{off}}=0$. Tutti i book sono **combinazioni lineari** delle celle (§1.5). Per questo la contabilità vive solo nelle celle: posizioni con segno, quantità frazionarie e nessun Ledger (C1).

**Fill causale (C3)**, uguale per ogni modo:
- un ordine deciso a $d_k$ si riempie all'Open della prima barra da 5m che inizia a o dopo $d_k$: con $g=3$ è la barra che inizia a $e_k+5$ min;
- il prezzo di riferimento è $F$ e il prezzo eseguito $F(1\pm h_i)$, con $h_i$ metà dello spread congelato del titolo;
- gli ordini **a orario noto** (uscita a tempo $k+H$, flat alle 15:45) si riempiono all'Open della barra da 5m che inizia a quell'orario, come l'ingresso BH della v1.

**Barriere.** TP e SL sono ordini «a riposo» dal fill in poi. Il primo tocco si cerca sulle barre da 5m a partire da quella del fill, compresa, con le regole di `outcomes.first_touch_arrays`:
- **gap:** si esce all'Open;
- **entrambe toccate:** l'esito è SL (conservativo), e la variante ottimistica è conservata;
- **prezzo di uscita:** barriera ∓ metà spread.

**Stop.**
- *Per trade:* è lo SL della barriera; `filter_sym` non ha uno stop per trade.
- *Giornaliero, sulla sleeve:* se il valore della sleeve a una chiusura da 5m è ≤ 0,98, la sleeve va flat all'Open successivo e non apre altro fino a fine seduta. Il livello del 2% è ereditato dalla v1.
- *Bilancio ordini:* al più 6 ordini per sleeve e per seduta, flat finale compreso. Un ingresso è ammesso solo se ordini + 2 ≤ 6, come in `books.entry_allowed`.

Lo stop è a livello di sleeve, non di book, per preservare la linearità: si veda §D-iii e la **domanda H3**.

**Rule 201 (simulata, conservativa).**
- *Attivazione:* alla fine della prima barra da 5m con $L_{i,s,j}\le 0{,}9\,C_{i,s-1,\text{last}}$.
- *Durata:* fino alla chiusura di $s+1$.
- *Effetto:* nessun nuovo $\theta=-1$, che viene sostituito da 0; gli short già aperti restano.

La regola reale consente lo short solo sopra il national best bid: «nessun nuovo short» è una semplificazione conservativa e dichiarata. L'evento è registrato.

**Costi.**
- Metà spread $h_i=\tfrac12\max(\text{CS}_i,1\text{ bp})$, mediana Corwin–Schultz per titolo sulle sedute di taratura, congelata come nella v1.
- Commissione proporzionale $c=\text{2,95 EUR}\times\text{EURUSD}/N_{\text{ref}}$ per ordine, con $N_{\text{ref}}=100\,000$ USD (§D-iii); EURUSD è l'ultima chiusura strettamente precedente l'epoca, congelata.
- Prestito intraday = 0 (D2).
- Interesse sulla cassa = 0. È un'assunzione: entra solo nel termine EXPOSURE (§A.1).

**Mezze giornate.** Nessuna operatività: $\theta\equiv0$. Restano nella griglia e sono escluse dalle serie inferenziali.

### 1.5 Selettori, book e allocazione

All'apertura di $s$ ogni selettore assegna un modo $m_b(i,s)\in\{\text{breakout},\text{reversion},\text{filter\_sym},\text{off}\}$:

| Book | Selezione | Allocazione per sleeve |
|---|---|---|
| **L** (Folletto) | Modo scelto dall'LLM pre-apertura (§E). Ogni fallback è `off` | $u_{L,s}=1/\max(K_s,K_{\min})$, dove $K_s=\#\{i:m_L\ne\text{off}\}$ e $K_{\min}=10$ |
| **R** (casuale) | Assegnazione casuale **iniettiva** del multinsieme di modi realizzato da L (conteggi $n_{m,s}$, quindi stesso $K_s$) a titoli presi uniformemente; seed per seduta $=\mathrm{SHA256}(\texttt{"sniper-v2/R"}\Vert 20261207\Vert s)$ | $u_{L,s}$ |
| **R̄** (attesa di R, calcolata) | $\mathbb E[R_s\mid n_{\cdot,s}]$: ogni titolo riceve il modo $m$ con probabilità $n_{m,s}/N$ | $u_{L,s}$ |
| **S** (semplice) | Variance ratio di Lo–MacKinlay ($q=4$) sui rendimenti da 15m standardizzati col profilo, $r_k/\sqrt{v_k}$, delle 5 sedute precedenti, solo dentro la seduta. Con $z_{VR}>1$ breakout, $z_{VR}<-1$ reversion, altrimenti off; non sceglie mai `filter_sym` | $1/\max(K^S_s,K_{\min})$ |
| **$M_m$**, $m\in$ {breakout, reversion, filter_sym} | Il modo $m$ su tutti i 50 titoli | $1/50$ |
| **EW-BH** (riferimento) | $1/N$ comprato all'Open di $s=1$ (fill senza attrito), mai ribilanciato, dividendi reinvestiti, tenuto anche overnight fino alla chiusura dell'ultima seduta | pesi in deriva |

**Linearità** (invariante I5). Le sleeve sono indipendenti e ridimensionate a $u_{b,s}\,\mathrm{NAV}_{b,s^-}$ all'inizio di ogni seduta. Lo stop è per sleeve e la commissione è proporzionale, quindi:

$$
R_{b,s}=\frac{\mathrm{NAV}_{b,s}}{\mathrm{NAV}_{b,s^-}}-1=u_{b,s}\sum_{i}\pi_{i,s,m_b(i,s)}\quad\text{(esatta)}.
$$

Il vincolo $\sum_i|w|\le1$ vale **esattamente agli istanti di fill**, perché $|w|\le u$ per sleeve e $Ku\le1$. Tra un fill e l'altro la deriva dei prezzi lo può superare di poco: la sleeve short in perdita è limitata dallo SL o dallo stop del 2%, quindi $\sum|w|\lesssim1{,}04$. Il massimo osservato si riporta.

**NAV di riferimento.** 1 000 000 USD per book, come Elfo. Con $K_{\min}=10$ la sleeve di L vale fino a 100 000 USD, che coincide con $N_{\text{ref}}$.

---

## A. Stimandi

### A.1 Identità esatta a cinque termini sulla griglia

Notazione:
- $\mathrm{NAV}_{b,s^-}$ è il NAV del book $b$ alla chiusura di $s-1$; l'overnight è tutto in cassa, quindi coincide con il NAV all'apertura di $s$;
- $q_{b,i,s,j}$ è la quantità **dopo** i fill dell'intervallo $j$;
- $\Delta q$ è la quantità eseguita nell'intervallo, al prezzo di riferimento $F$.

I pesi seguono la convenzione di `measure_timing_v4`: posizione dopo i fill, valutata al prezzo precedente. La base è il NAV di inizio seduta:

$$
w_{b,i,s,j}=\frac{q_{b,i,s,j}\,P_{i,s,j-1}}{\mathrm{NAV}_{b,s^-}},\qquad
x_{b,s,j}=\sum_i\frac{\Delta q_{b,i,s,j}\,(P_{i,s,j-1}-F_{i,s,j})}{\mathrm{NAV}_{b,s^-}},\qquad
c_{b,s,j}=\sum_i\frac{|\Delta q_{b,i,s,j}|\,F_{i,s,j}\,(h_i+c)}{\mathrm{NAV}_{b,s^-}}.
$$

Dalla contabilità della cassa (algebra, nessuna stima):

$$
R_{b,s}=\sum_{j=0}^{n_b(s)}\Big(\sum_i w_{b,i,s,j}\,r_{i,s,j}+x_{b,s,j}-c_{b,s,j}\Big).
$$

Per il riferimento vale $R_{\mathrm{BH},s}=\sum_j\sum_i w^{\mathrm{BH}}_{i,s,j}r_{i,s,j}$, con $x=c=0$.

**Decomposizione.** Sia $a=w_b-w^{\mathrm{BH}}$ sul pannello di $J=\sum_s(n_b(s)+1)$ righe (intervalli) per $N$ colonne. Le medie temporali sono $\bar a_i,\bar r_i$ su tutte le $J$ righe, e $\bar A,\bar R$ le loro medie tra titoli. Allora:

$$
G_b=\sum_s(R_{b,s}-R_{\mathrm{BH},s})=\underbrace{JN\bar A\bar R}_{\text{EXPOSURE}}+\underbrace{J\sum_i(\bar a_i-\bar A)(\bar r_i-\bar R)}_{\text{SELECTION}}+\underbrace{\sum_{s,j}\sum_i(a_{i,s,j}-\bar a_i)r_{i,s,j}}_{\text{TIMING}}+\underbrace{\sum_{s,j}x_{b,s,j}}_{\text{EXECUTION}}+\underbrace{\Big(-\sum_{s,j}c_{b,s,j}\Big)}_{\text{COSTS}}.
$$

È esattamente `measure_timing_v4.decompose(W, R, WBH)` applicata al pannello degli intervalli, con le righe = intervalli invece che sedute, più i due termini di libro mastro. Il residuo si riporta come `identity_residual` e `reconciliation_residual` (invariante I10).

**Lettura per L.** I pesi di L sono quasi a media nulla e quelli dell'EW-BH valgono circa $1/N$, quindi $\bar a_i\approx-1/N$. Ne segue EXPOSURE ≈ $-\sum_{s,j}\bar R$, cioè **meno il rendimento dell'EW-BH sull'epoca**. È rumore di mercato puro, con deviazione standard dell'ordine di 1% per seduta × $\sqrt T$, e non è un'abilità.

### A.2 Raffinamento: TIMING = TIMING^ID + TIMING^ON + STRUCT (esatto)

Gli intervalli sono di due tipi: $h\in\{\mathrm{ID},\mathrm{ON}\}$ (intraday, overnight).
- $J_{\mathrm{ON}}=T_g$ e $J_{\mathrm{ID}}=\sum_sn_b(s)$.
- $\bar a_i^h$ e $\bar r_i^h$ sono le medie per tipo, con $\bar a_i=(J_{\mathrm{ID}}\bar a^{\mathrm{ID}}_i+J_{\mathrm{ON}}\bar a^{\mathrm{ON}}_i)/J$.

Allora:

$$
\sum_{s,j}(a_{ij}-\bar a_i)r_{ij}=\sum_{h}\sum_{j\in h}(a_{ij}-\bar a^h_i)r_{ij}+\sum_h(\bar a^h_i-\bar a_i)J_h\bar r^h_i,
$$

e poiché $\bar a^{\mathrm{ID}}_i-\bar a_i=\tfrac{J_{\mathrm{ON}}}{J}(\bar a^{\mathrm{ID}}_i-\bar a^{\mathrm{ON}}_i)$ e $\bar a^{\mathrm{ON}}_i-\bar a_i=-\tfrac{J_{\mathrm{ID}}}{J}(\bar a^{\mathrm{ID}}_i-\bar a^{\mathrm{ON}}_i)$,

$$
\text{TIMING}=\underbrace{\sum_{j\in\mathrm{ID}}\sum_i(a_{ij}-\bar a^{\mathrm{ID}}_i)r_{ij}}_{\text{TIMING}^{\mathrm{ID}}}+\underbrace{\sum_{j\in\mathrm{ON}}\sum_i(a_{ij}-\bar a^{\mathrm{ON}}_i)r_{ij}}_{\text{TIMING}^{\mathrm{ON}}}+\underbrace{\frac{J_{\mathrm{ID}}J_{\mathrm{ON}}}{J}\sum_i(\bar a^{\mathrm{ID}}_i-\bar a^{\mathrm{ON}}_i)(\bar r^{\mathrm{ID}}_i-\bar r^{\mathrm{ON}}_i)}_{\text{STRUCT}}.\qquad\blacksquare
$$

Perché serve:
- **STRUCT** è il prodotto tra «esposizione giorno meno notte» e «rendimento medio per intervallo, giorno meno notte». È noto in letteratura che il premio azionario si accumula in buona parte overnight. Un book flat di notte per vincolo (D2) prende quindi un TIMING negativo che non dipende da alcuna decisione intraday: è struttura, non abilità.
- **TIMING^ON.** Di notte $a=-w^{\mathrm{BH}}$ per **ogni** book di trading, quindi il termine dipende solo dalla deriva dei pesi BH. È identico per L, R, S e $M_m$, ed è dell'ordine di $(1/N)\times$ la dispersione cumulata: trascurabile.
- **TIMING^ID** contiene ciò che il Folletto decide.

### A.3 Endpoint primario

**Proposta: P1 = timing intraday netto di L contro EW-BH.**

$$
\pi^{L}_s=\sum_{j\ge1}\sum_i\big(a_{L,i,s,j}-\bar a^{\mathrm{ID}}_{L,i}\big)r_{i,s,j}+\sum_{j\ge1}\big(x_{L,s,j}-c_{L,s,j}\big),\qquad
\theta_{P1}=\mathbb E[\pi^L_s],\quad \widehat{\theta}_{P1}=\frac1T\sum_{s\in\mathcal E}\pi^L_s,
$$

- $\mathcal E$ è l'insieme delle **sedute di valutazione**: sedute intere dell'epoca, mezze giornate escluse, gestione intention-to-treat delle sedute con dati incompleti.
- Su tutto $\mathcal E$, $\sum_s\pi^L_s=\text{TIMING}^{\mathrm{ID}}+\text{EXECUTION}+\text{COSTS}$, a meno del contributo di deriva BH delle mezze giornate escluse (nessun trading in quelle sedute).
- Con pesi di L a media nulla per titolo, $\pi^L_s$ coincide con il **P&L netto intraday di L** a meno della deriva dei pesi BH: $\pi^L_s=R^{\mathrm{ID}}_{L,s}-\sum_i\bar w^{\mathrm{ID}}_{L,i}\sum_{j\ge1}r_{i,s,j}-(\text{deriva BH})$.

Rispetto alla raccomandazione dell'utente (TIMING + EXECUTION + COSTS) concordo, con un raffinamento: **solo la parte ID** del TIMING. STRUCT e TIMING^ON si riportano come termini descrittivi.

**Argomenti a favore.**
1. **Varianza.** Rimuove EXPOSURE, che è il rendimento di mercato, e SELECTION, che dipende da medie campionarie statiche. Senza questa rimozione nessuna epoca ≤ 60 sedute avrebbe potenza.
2. **Invarianza alla convenzione di attribuzione dei fill.** Un'uscita su barriera a metà barra mette in EXECUTION il tratto $P_{j-1}\to F$ con la convenzione «dopo il fill», e in TIMING con la convenzione «prima del fill». La somma TIMING + EXECUTION cambia solo di quanto cambiano EXPOSURE e SELECTION tramite $\bar a$, cioè di un termine $O(\#\text{fill}/J)$. TIMING da solo, invece, dipenderebbe dalla convenzione.
3. **È al netto dei costi.** Un agente senza abilità ha $\mathbb E[\pi^L]=-$costi $<0$ (sotto $H_0$ martingala, per optional stopping, come in `levels.h0_expected_net`). Una stima positiva è quindi abilità di timing al netto dei costi.
4. **Risponde alla domanda di ricerca** nella sua parte stimabile: «negozia intraday meglio del BH?».

**Argomenti contro, e come si gestiscono.**
- Non è il confronto «totale» $G_L$. $G_L$ include il premio di mercato che L per costruzione non prende di notte. Si riporta con il suo intervallo, ma è descrittivo: la sua varianza è dominata dal mercato.
- Non isola il contributo dell'LLM: $\pi^L$ mescola l'edge delle regole e la selezione. Per questo **SEL-R** e **SEL-S** (§A.4) sono confermativi nella prima famiglia secondaria.

Ho valutato l'alternativa di usare L − R̄ come primario e la scarto: misura la selezione dato il menu, ma non risponde a «meglio del buy-and-hold».

### A.4 Abilità di selezione dell'LLM: confronti appaiati nella matrice

La matrice è completa: ogni cella $(i,s,m)$ esiste per ogni modo. Ogni confronto è quindi **appaiato sulla stessa coppia (titolo, seduta)** e il rumore comune di mercato e del titolo si cancella dove i modi coincidono.

**L contro R (assegnazione casuale con conteggi uguali).** Per titolo e seduta:

$$
d^{LR}_{i,s}=\pi_{i,s,m_L(i,s)}-\sum_m\frac{n_{m,s}}{N}\pi_{i,s,m},\qquad
\text{SEL-R}_s=u_{L,s}\sum_i d^{LR}_{i,s}=L_s-\bar R_s=u_{L,s}\sum_m\sum_{i:m_L=m}\big(\pi_{i,s,m}-\bar\pi_{\cdot,s,m}\big),
$$

con $\bar\pi_{\cdot,s,m}=N^{-1}\sum_i\pi_{i,s,m}$.

- È l'**abilità di assegnazione dentro il modo**: dato che L ha scelto $n_m$ titoli per il modo $m$, ha scelto quelli in cui $m$ ha reso più della media trasversale dello stesso modo nella stessa seduta?
- Si usa R̄, cioè $\mathbb E[R\mid n]$, invece della singola estrazione R. Per Rao–Blackwell $\operatorname{Var}(L-\bar R)\le\operatorname{Var}(L-R)$ e lo stimando è lo stesso. Il book R con seed esiste e si riporta come realizzazione operativa (esplorativo).

**L contro S (stesso titolo, stessa seduta, capitale unitario).**

$$
d^{LS}_{i,s}=\pi_{i,s,m_L(i,s)}-\pi_{i,s,m_S(i,s)},\qquad \text{SEL-S}_s=\frac1N\sum_i d^{LS}_{i,s}.
$$

- La differenza è esattamente 0 dove i modi coincidono.
- Lo stimando è definito a **capitale unitario per titolo**, con media sui 50 titoli: non mescola l'allocazione diversa dei due book. Il confronto L − S a livello di book (con $u$ diversi) è esplorativo.
- L'insieme informativo di L contiene quello di S, perché $z_{VR}$ è nel payload (§E). SEL-S misura quindi se l'LLM **elabora** meglio della regola semplice la stessa informazione.

**Decomposizioni esatte** (esplorative). Sia $\bar U_s=u_{L,s}K_s\cdot\frac13\sum_m\bar\pi_{\cdot,s,m}$, cioè $K_s$ titoli casuali con modi uniformi. Allora:
- $L_s-\bar U_s=(L_s-\bar R_s)+(\bar R_s-\bar U_s)$, cioè assegnazione + **composizione** (il mix di modi scelto);
- SEL-R si scompone per modo: $\text{SEL-R}_s=\sum_m\text{SEL-R}^{(m)}_s$.

### A.5 Edge delle regole: timing netto dei book $M_m$

$\pi^{M_m}_s$ è definito come $\pi^L_s$ (§A.3), applicato al book $M_m$. Gli stimandi sono RULE-B, RULE-R e RULE-F $=\mathbb E[\pi^{M_m}_s]$. Con $M_m$ sui 50 titoli a pesi $1/50$, rispondono a: «la regola $m$, applicata a tutto l'universo, ha timing netto diverso da zero?». Il test di frequenza di TP contro il nullo di Cox–Miller (`outcomes.tp_frequency_test`) per i due modi z è un diagnostico esplorativo al lordo dei costi.

### A.6 Famiglie

| id | tipo | etichetta | stimando |
|---|---|---|---|
| **P1** | primario | confermativo | $\mathbb E[\pi^L_s]$, timing intraday netto di L contro EW-BH |
| SEL-R | F1 «selezione LLM» | confermativo | $\mathbb E[L_s-\bar R_s]$ (unità di book L) |
| SEL-S | F1 | confermativo | $\mathbb E[\text{SEL-S}_s]$ (capitale unitario per titolo, media su N) |
| RULE-B, RULE-R, RULE-F | F2 «regole» | confermativo | $\mathbb E[\pi^{M_m}_s]$ |
| E1–E12 | F3 | esplorativo | si veda l'elenco sotto |

L'elenco di F3:

| id | Stimando |
|---|---|
| E1 | P1 al lordo dei costi |
| E2 | SEL-R al lordo dei costi |
| E3 | SEL-S al lordo dei costi |
| E4 | L − R con la singola estrazione del seed |
| E5 | L − S a livello di book |
| E6–E8 | SEL-R per modo (tre endpoint) |
| E9 | composizione $\bar R-\bar U$ |
| E10 | P1 sulle sole sedute con tutti i chunk validi |
| E11 | P&L intraday netto grezzo di L ($R^{\mathrm{ID}}_L$, senza togliere la media per titolo) |
| E12 | STRUCT$_L$ per seduta |

- **Regola BH.** Una procedura di Benjamini–Hochberg con q = 0,10 per **ciascuna** famiglia F1, F2, F3, su p bilaterali (`measure_v4.benjamini_hochberg`). Si separano le famiglie perché le domande scientifiche sono distinte: contributo dell'LLM e edge delle regole. Il primario resta fuori da ogni famiglia.
- **Solo descrittivi, senza p:**
  - $G_b$ e i cinque termini per ogni book, con TIMING scomposto (§A.2);
  - sensibilità dello spread a 1 e 2 bps, la variante ottimistica delle barriere ambigue;
  - turnover, costi, conteggi Rule 201, $\max\sum|w|$;
  - affidabilità: dati, fallback LLM, latenze, fingerprint.

---

## B. Inferenza

### B.1 Unità di analisi: la seduta

Ogni serie inferenziale è **una per seduta**: $\pi^L_s$, $\text{SEL-R}_s$, $\text{SEL-S}_s$, $\pi^{M_m}_s$. Le dipendenze si trattano così:

| Dipendenza | Trattamento |
|---|---|
| Autocorrelazione intraday (AR(1) circa +0,13 a 15m su AAPL, DESIGN S6) e volatilità a U | Si sommano dentro la seduta: cambiano la **varianza** di $\pi_s$, non la validità. Il profilo $v_k$ normalizza $z$ ma non serve all'inferenza |
| Fattore comune tra titoli (correlazione dei rendimenti da 1–5 min circa 0,3–0,5 tra mega-cap) | Clustering per seduta: le celle della stessa seduta si **sommano prima** dell'inferenza. Nessun test tratta i trade o le celle come indipendenti |
| Dipendenza tra sedute | Per costruzione è debole: flat alle 15:45, nessuna posizione trasportata, $\hat\Sigma$ e soglie funzioni del passato. Resta il volatility clustering (eteroschedasticità di $\pi_s$), coperto dall'HAC |
| Effetti persistenti per titolo | La popolazione d'inferenza è **questo universo in questo periodo**. Le medie per titolo fanno parte dello stimando (effetti fissi), non del rumore. Nessuna generalizzazione ad altri titoli |

### B.2 Strumenti riusati, senza codice nuovo di statistica

La funzione è `measure_v4.mean_test(x)` per ogni serie:
- media, SE di Newey–West con kernel di Bartlett e lag $\lfloor4(T/100)^{2/9}\rfloor$ (= 2, 2, 3, 3 per T = 15, 25, 40, 60);
- $t$ contro $N(0,1)$, p uni- e bilaterale;
- IC bootstrap a blocchi circolari studentizzato: blocco $\lceil T^{1/3}\rceil$, B = 2000, **seed proposto 20261207** (data di inizio dell'epoca; Elfo usa 20261116);
- MDE $=(z_{0,975}+z_{0,80})\,\mathrm{SE}_{\mathrm{HAC}}=2{,}8016\,\mathrm{SE}$;
- `benjamini_hochberg` per le famiglie;
- `measure_timing_v4.decompose` per l'identità.

Il nuovo modulo di misura (slice V2-6) **costruisce soltanto i pannelli** e chiama queste funzioni.

### B.3 Numerosità effettiva e regola T < 60

- **Campione effettivo = T sedute di valutazione.** Non $T\times N\times n_b$ barre e nemmeno il numero di trade.
- I trade dei modi z sono pochi. Nella simulazione sotto $H_0$ (§C) sono circa 0,35 per cella per seduta a 15m. Su 40 sedute L con $K=10$ fa circa 140 trade z, raggruppati in 40 cluster.
- Per le statistiche per trade (hit rate, frequenza di TP) l'effetto di disegno è $1+(\bar m-1)\bar\rho$. Restano descrittive.

**Regola T < 60.** Si potrebbe sostenere un'eccezione: le sedute sono quasi indipendenti per costruzione, quindi un test con lag 0 e riferimento $t_{T-1}$ sarebbe calibrato già a T ≈ 25–40. **Raccomando di non farla**, per tre motivi:
1. $\pi_s$ ha code pesanti: le sleeve `filter_sym` restano esposte tutta la seduta e i giorni di notizie pesano molto. Con T ≤ 40 HAC e bootstrap hanno copertura incerta.
2. La coerenza con le regole di casa evita argomenti ad hoc.
3. Il problema si risolve allungando l'epoca a 60 sedute (§D-iv).

Con meno di 60 sedute il report resta **descrittivo**: stime, IC, T e MDE, nessun flag di scoperta e nessuna interruzione o modifica dell'epoca da risultati intermedi. I report a 15, 25 e 40 sedute sono letture pre-registrate e solo descrittive.

### B.4 Cose che non si fanno

- Nessun test per trade come endpoint.
- Nessuna scelta di parametri dai risultati.
- Nessuna rimozione di sedute dopo averle viste, oltre alle regole pre-registrate (mezze giornate escluse; ITT per i dati mancanti).
- Nessun ricalcolo retroattivo delle scelte dell'LLM: fa fede quanto persistito.

---

## C. Potenza

### C.1 Metodo e assunzioni

La rete di questo ambiente verso Yahoo, Alpaca e Stooq è bloccata dal proxy: CONNECT 403, verificato il 2026-11-05. Non è stato quindi possibile stimare le varianze da barre reali, e **nessun numero di mercato è stato inventato**. Le varianze vengono da:

1. **un modello analitico:**

$$
\operatorname{Var}(\pi^L_s)\approx u^2\,\varphi\,\sigma_d^2\,\big[K+K(K-1)\rho_{\text{eff}}\big],
$$

   - $\sigma_d$ è la deviazione standard intraday del titolo;
   - $\varphi$ è la frazione di varianza intraday con posizione aperta;
   - $\rho_{\text{eff}}$ è la correlazione tra i P&L delle sleeve, cioè correlazione dei rendimenti × correlazione dei segni;

2. **un Monte Carlo usa-e-getta** (script nello scratchpad, **non** committato; nessun dato salvato) che rende misurabili $\varphi$ e $\rho_{\text{eff}}$. Il modello:
   - $H_0$ martingala; cammini a 1 minuto per 50 titoli;
   - modello a un fattore con correlazione 0,35 dei rendimenti;
   - profilo a U ($1+2{,}5e^{-t/20}+0{,}8e^{-(390-t)/20}$);
   - $\sigma_d$ log-normale con mediana 160 bps (RMS 169–181 bps nelle tre repliche);
   - $\hat\Sigma$ oracolo; regole v1 ($z^*=2$, $k_{tp}=2$, $k_{sl}=1$, $H=6$);
   - fill causale (primo Open da 5m dopo $e_k+3$); flat alle 15:45;
   - metà spread 2,5 bps, commissione 0,335 bps per ordine;
   - `filter_sym` con gate di rischio sempre aperto, che dà il massimo di esposizione;
   - L sotto $H_0$: 10 titoli casuali, modi casuali;
   - S: modo casuale con circa 1/3 di `off`;
   - 400 sedute × 3 repliche (seed 1–3).

Le varianze reali saranno **più alte**: code pesanti, volatility clustering, errore di $\hat\Sigma$ (che aumenta i trigger) e notizie macro che sincronizzano i segni. Per questo la tabella MDE include uno scenario di stress.

### C.2 Risultati della simulazione (bps per seduta, sotto $H_0$)

| Quantità | 15m (2 repliche) | 5m |
|---|---|---|
| Cella breakout: sd · $\varphi$ · trade/seduta | 36–40 · 0,05 · 0,32–0,34 | 32 · 0,04 · 0,76 |
| Cella reversion: sd · $\varphi$ · trade/seduta | 42–45 · 0,06 · 0,35–0,38 | 41 · 0,05 · 0,81 |
| Cella filter_sym: sd · $\varphi$ | 152–166 · 0,83 | 160 · 0,88 |
| Correlazione tra celle dello stesso modo | +0,03…+0,08 | +0,01…+0,07 |
| Media di una cella z (= −costi) | −1,6…−2,4 | −4,0…−4,9 |
| $\pi^L$ (solo modi B/R): sd | 11,9–13,4 | 13,3 |
| $\pi^L$ (B/R/F): sd | 29,6–35,8 | 34,2 |
| L − R̄: sd (B/R; B/R/F) | 11,4–12,5; 26,3–31,7 | 11,7; 28,3 |
| SEL-S (capitale unitario, media su N): sd (B/R; B/R/F) | 5,1–5,6; 7,8–8,9 | 4,7; 8,1 |
| $M_{\text{breakout}}$, $M_{\text{reversion}}$, $M_{\text{filter}}$: sd | 8,2–8,4; 10,7–10,8; 44–48 | 5,8; 9,7; 46 |

Due conseguenze per il disegno:
1. La varianza di L è **dominata dalle sleeve `filter_sym`**: per cella è circa 4 volte quella dei modi z, perché restano esposte per l'83% della seduta. Quanto spesso il Folletto sceglie `filter` determina la potenza.
2. A 5m i trade per cella raddoppiano (0,76 contro 0,34) e i costi per seduta salgono di circa 2,5 volte, senza ridurre la varianza (§D-i).

### C.3 MDE (α = 0,05 bilaterale, potenza 0,80; MDE = 2,8016·sd/√T)

| Endpoint (sd di riferimento, bps/seduta) | T = 15 | T = 25 | T = 40 | T = 60 |
|---|---|---|---|---|
| **P1, L solo B/R** (13) | 9,4 | 7,3 | 5,8 | 4,7 |
| **P1, L misto B/R/F** (35) | 25,3 | 19,6 | 15,5 | 12,7 |
| **P1, stress** (50) | 36,2 | 28,0 | 22,1 | 18,1 |
| SEL-R, B/R (12) | 8,7 | 6,7 | 5,3 | 4,3 |
| SEL-R, B/R/F (30) | 21,7 | 16,8 | 13,3 | 10,9 |
| SEL-S, capitale unitario (5 / 9) | 3,6 / 6,5 | 2,8 / 5,0 | 2,2 / 4,0 | 1,8 / 3,3 |
| RULE-B (8) | 5,8 | 4,5 | 3,5 | 2,9 |
| RULE-R (11) | 8,0 | 6,2 | 4,9 | 4,0 |
| RULE-F (48) | 34,7 | 26,9 | 21,3 | 17,4 |
| lag HAC | 2 | 2 | 3 | 3 |

**Lettura.**
- Sotto $H_0$ il valore atteso di L è tra −1 e −6 bps per seduta: sono i soli costi.
- A T = 40 l'MDE di P1 va da 6 bps (scenario B/R) a 22 bps (stress). Un'abilità reale dell'ordine dei costi si distingue da zero solo nello scenario favorevole.
- A T = 15 nessun effetto plausibile è rilevabile: è una lettura descrittiva.
- Questi valori sono **provvisori**. Lo slice V2-7 li ricalcola sulle barre reali della prova generale e sulle sedute di taratura (replay con LLM mock), e li scrive nel protocollo prima del congelamento.

---

## D. Scelte aperte (analisi e raccomandazione)

### D(i) Intervallo decisionale 5m o 15m → **raccomando 15m**, griglia di misura e fill a 5m

| Criterio | 5m | 15m |
|---|---|---|
| Latenza del fill causale ($g=3$ min) | Fill all'Open della barra $k+2$: **una barra intera** di ritardo, e l'informazione della barra $k$ è vecchia di 5–10 min | Fill 5 min dentro la barra $k+1$: **1/3 di barra** |
| Costo per movimento ($\sigma$ di barra, AAPL: 23,9 bps a 15m, circa 13,8 a 5m) | Costo per andata e ritorno (circa 12 bps con CS) ≈ 0,9 $\sigma_{\text{bar}}$; barriere $S$ circa 34 bps | ≈ 0,5 $\sigma_{\text{bar}}$; $S$ circa 59 bps |
| Trade e costi (simulazione §C.2) | 0,76 trade per cella; costi −4…−5 bps | 0,34 trade; costi −1,6…−2,4 bps |
| Osservazioni | Più decisioni, ma il campione effettivo è sempre **T sedute**: la varianza di $\pi_s$ non scende | — |
| Coerenza | Le bande CWT della v1 (shock 3, banda 2–8, ridge circa 34 barre) e le soglie S0 sono definite a 15m | Coerente con S0 v1 |
| Calcolo (50 titoli × CWT+QD, misure DESIGN §12) | circa 50 × 0,35 s = 17 s su 300 s | circa 50 × 0,12 s = 6 s su 900 s |

Si scarica solo la serie da 5m. La barra da 15m è l'aggregazione deterministica di tre barre da 5m: una sola sorgente e nessuna incoerenza tra intervalli.

### D(ii) Sorgente dati dell'epoca → **raccomando Yahoo**, unica per tutta l'epoca, taratura pre-epoca compresa

| Sorgente | Pro | Contro |
|---|---|---|
| **Yahoo** (yfinance, 5m) | Prezzi consolidati; gratuita; un `yf.download` per tutti i 50 titoli ogni 5 min, quindi nessun vincolo di pacing; 60 giorni di 5m coprono riscaldamento (20 sedute di profilo, fino a 40 di EWMA) e taratura (15 sedute); già usata dalla v1 con grace 3 min | API non ufficiale (rischio 429 o cambi di formato); barre occasionalmente riviste; latenza non garantita |
| IBKR storico (clientId **nuovo**, non il 53: C5) | Dati di qualità, TRADES consolidati | **Senza abbonamento real-time le barre recenti arrivano circa 15 min in ritardo** (CLAUDE.md, IBKR_SETUP): inutilizzabile per decisioni a 15m. Pacing di circa 60 richieste storiche ogni 10 min: 50 titoli × una richiesta per barra da 15m = 33 ogni 10 min (al limite), a 5m impossibile senza `keepUpToDate` (50 linee di market data). Gli split sono aggiustati, i dividendi no |
| Alpaca free (IEX) | Real-time | **Solo IEX**, circa 2,5–3% del volume: H/L compressi (meno stampe), quindi tocchi di barriera mancati, CS distorto, Open diversi dal consolidato. Nuova dipendenza e chiavi API |

**Regole qualunque sia la sorgente.**
- Una sola sorgente per epoca, mai mescolata.
- Barre grezze (`auto_adjust=False`) in tabella append-only con `fetched_utc` e versione: la prima ricezione è quella usata per decidere, le revisioni sono conservate per audit.
- Una decisione usa solo le barre ricevute prima del suo istante (registrato).
- **Barra decisionale mancante:** nessun nuovo ingresso e posizioni mantenute; le barriere si valutano quando la barra arriva (gli ordini a riposo sono simulati come vivi).
- **Barra di fill mancante:** si sostituisce con la successiva, come l'evento `fill_bar_substituted` della v1.

Se l'utente acquista un abbonamento real-time IBKR (**domanda H5**), IBKR diventa preferibile, ma solo come sorgente unica di un'epoca nuova e con un clientId dedicato.

### D(iii) Capitale e allocazione in L/R/S → **raccomando $u_s=1/\max(K_s,10)$**, sleeve con stop propri, commissione proporzionale

| Opzione | Problema |
|---|---|
| $1/K_s$ puro (scelto dall'LLM) | Con $K_s=1$ tutto il NAV va su un titolo: la varianza esplode e diventa inconfrontabile tra sedute |
| $K$ fisso (es. 10) | I chunk non si vedono tra loro, quindi imporre esattamente 10 richiede un campo di priorità o un troncamento: un campo in più nel menu chiuso, oppure un troncamento arbitrario |
| **$1/\max(K_s,K_{\min})$, con $K_{\min}=10$** | Nessun campo aggiuntivo, deterministica, $\sum|w|\le1$, al massimo 10% per titolo. Con $K_s<10$ la parte non usata resta in cassa, e questo è parte della decisione «off». R usa lo stesso $u$ (stesso $K_s$); S usa $1/\max(K^S_s,10)$ |

- **Stop giornaliero per sleeve, non per book.** È l'unico modo di mantenere $R_{b,s}=u\sum_i\pi_{i,s,m}$ esatta. Senza, R̄ e i confronti appaiati non sarebbero esatti. Uno stop di book al 2% del NAV si può riportare come **book di sensibilità** «L-bs» (esplorativo), non sui book primari. **Domanda H3.**
- **Commissione proporzionale.** $c=$ 2,95 EUR × EURUSD / 100 000 USD per ordine (circa 0,34 bps), con EURUSD congelato prima dell'epoca. Approssima la tariffa fissa della v1 alla dimensione della sleeve di L ($u\cdot$NAV ≤ 100 000). Per i book $M_m$ (sleeve da 20 000 USD) sottostima la commissione reale di circa 1,3 bps per ordine: lo si dichiara, ed è comunque piccola rispetto alla metà dello spread.

### D(iv) Inizio e lunghezza dell'epoca → **raccomando l'inizio lunedì 2026-12-07 e 60 sedute**, fino al 2027-03-05

Calendario verificato con `agent.nyse`.
- **Festività:** 2026-11-26, 2026-12-25, 2027-01-01, 2027-01-18, 2027-02-15, 2027-03-26.
- **Mezze giornate:** 2026-11-27 e 2026-12-24.

| Fase | Date | Note |
|---|---|---|
| Giorno di riferimento dell'universo $d_U$ | 2026-11-20 | Lookback di 60 sedute: 2026-08-28 → 2026-11-20 |
| Taratura (soglie S0, spread CS, peers per titolo) | 15 sedute intere da 2026-11-12 a 2026-12-04 (mezza giornata del 27-11 esclusa) | Nessun P&L usato |
| Prova generale (DB separato, non valutata) | 2026-11-30 → 2026-12-04 | Misura latenza LLM, completezza dei dati, tempi di calcolo e MDE su dati reali; poi congelamento del protocollo (sera del 2026-12-04, dopo le 16:30 e prima delle 17:15 NY, oppure nel weekend) |
| Epoca | dal 2026-12-07 | 2026-12-24 è no-trade (mezza giornata) |
| 15 / 25 / 40 / **60** sedute di valutazione | 2026-12-29 / 2027-01-13 / 2027-02-04 / **2027-03-05** | Letture descrittive a 15, 25 e 40; inferenza a 60 |

Le alternative considerate:
- *Inizio dopo la fine dell'epoca Elfo (2026-12-18):* 60 sedute portano al 2027-03-18. La prima settimana cadrebbe nelle sedute natalizie, poco liquide e atipiche, che in un'epoca corta pesano molto.
- *Sovrapposizione con Elfo (7–17 dicembre):* è sicura per costruzione, grazie alle finestre LLM disgiunte e agli invarianti N1–N5 di §F.
- *Stop a 40 sedute (2027-02-04):* resta tutto descrittivo (**domanda H2**).

---

## E. Budget LLM della chiamata pre-apertura

**Calendario mattutino** (NY, solo nelle sedute):

| Ora | Passo |
|---|---|
| 08:15 | Calcolo delle feature con i dati fino alla chiusura di $s-1$ |
| 08:35 | Controllo del fingerprint e preload (`keep_alive=-1`, come `OllamaIntrospection`) |
| 08:40 | Prima chiamata |
| 09:15 | Ultimo avvio di una chiamata |
| 09:20 | Scadenza dura: le scelte vengono congelate, con hash e timestamp, prima delle 09:30 |

**Payload** (anonimo e normalizzato; nessun prezzo, nessun ticker, nessuna data).
- Gli id sono $\mathrm{SHA256}(\text{salt}\Vert s\Vert\text{ticker})$[:4], con il salt nel protocollo. I chunk si formano per id ordinato, quindi la composizione cambia a ogni seduta.
- Feature per titolo (circa 10), tutte funzioni di sedute < $s$ e persistite:
  - $z_{VR}$ (l'input di S);
  - AR(1) dei rendimenti da 15m su 10 sedute;
  - $\hat\Sigma_s$ / mediana di RV su 40 sedute;
  - rendimento e range della seduta precedente in unità di $\sqrt{\hat\Sigma}$;
  - CWT alla chiusura precedente: `ridge_period_rel`, `ridge_power_rel`, `shock_pctile`, `b28_z`;
  - `qd_gap_pctile`;
  - quota di barre RISK nella seduta precedente;
  - numero di eventi $|z|\ge z^*$ nella seduta precedente.
- **Esclusi:** P&L passati della matrice (track record dei modi), per evitare un selettore che insegue i vincitori recenti e per tenere $\mathcal I_L\supseteq\mathcal I_S$ con differenza solo nell'elaborazione. **Domanda H6.**
- Formato: una riga di intestazione e una riga CSV per titolo, invece di `key: value` per titolo come nella v1.

**Token e tempi** per chunk da 10 titoli (raccomandato al posto di 20: un fallimento spegne 10 titoli invece di 20 e il budget resta ampio).

| Voce | Stima | Base |
|---|---|---|
| Prompt | circa 1 300 token (statico circa 800 + intestazione 40 + 10 × 45) | Dimensioni dei prompt v1 ed Elfo (2,4–3,1 kB statici) |
| Output | circa 275 token (10 × circa 25 per `{"id","mode","reason_code"}` + 15) | Schema chiuso |
| Valutazione del prompt | 3–9 s | 140–430 tok/s misurati |
| Generazione | 20–25 s | 11–14 tok/s misurati |
| **Per chunk** | **circa 23–35 s**; 5 chunk = **2–3 min** | Sequenziali (concorrenza 1) |
| Caricamento a freddo (se il modello non è residente) | non misurato; stima 15–60 s | Modello Q4 circa 9 GB con KV cache a 8192 circa 1,6 GB: non entra tutto negli 8 GB della 5060, quindi offload parziale (coerente con 11–14 tok/s) |

**Parametri.** Sono quelli di Elfo, per non cambiare il fingerprint:

| Parametro | Valore |
|---|---|
| `num_ctx` | 8192 |
| temperatura | 0 |
| seed | 20260928 |
| `max_tokens` | 600 (circa 2 volte l'atteso) |
| `read_timeout_s` | 180 (≥ 5 volte il caso peggiore stimato) |
| Guardia di contesto | 1 300 + 600 ≪ 0,6 × 8192 |

**Scenari peggiori.** 5 × 180 s = 15 min, dentro la finestra 08:40–09:20.

**Fallback deterministico: `off`** per tutti i titoli del chunk in questi casi:
- timeout;
- errore di connessione dopo **un solo** retry, ammesso solo per errori di trasporto e solo prima delle 09:15;
- JSON non valido;
- violazione dello schema (id mancante, sconosciuto o duplicato; modo fuori menu);
- guardia di contesto;
- chiamata fuori finestra.

Non c'è mai un tentativo di riparazione del contenuto, come nella v1. Un **fingerprint diverso** da quello pinnato manda `off` su tutti i 50 titoli e registra un incidente. Il fingerprint è (digest del modello, versione di Ollama) ed è uguale a quello di Elfo (D3).

**Conseguenze del fallback.**
- R usa i conteggi **realizzati** di L, fallback compresi, quindi SEL-R non è distorto dai fallback.
- S non dipende dall'LLM.
- La quota di fallback si riporta, ed E10 ripete P1 sulle sole sedute con tutti i chunk validi.

**Riproducibilità.** Con offload parziale su GPU l'uscita a temperatura 0 non è garantita identica bit per bit tra esecuzioni. Fa fede la risposta persistita (prompt hash, output, token, latenza, fingerprint in `llm_calls`). La scelta è una funzione pura della risposta registrata (invariante I11).

**Valutazione pre-epoca con backend mock**, come `agent.eval.runner_v2`. Controlla:
- validità dello schema;
- **invarianza per assegnazione ai chunk**: lo stesso titolo con compagni diversi deve cambiare modo in ≤ 2% dei casi, come in Elfo, misurata con Ollama nella prova generale;
- distribuzione dei modi.

---

## F. Invarianti verificabili (test)

| id | Enunciato | Test (come) |
|---|---|---|
| **I1 Payload pre-apertura** | L'hash del payload LLM di $s$ è funzione solo di barre con `bar_end` ≤ chiusura di $s-1$ e della taratura congelata | Si perturba una barra a o dopo l'Open di $s$ ⇒ hash identico |
| **I2 Nessun LLM in seduta** | Ogni chiamata ha timestamp in [08:35, 09:20] NY di una seduta. Nessuna chiamata nelle fasce [09:20, 08:35+1g) e quindi nessuna alle 17:30 | Orologio finto e backend spia lungo un replay di una settimana |
| **I3 Causalità delle decisioni** | $\theta_{i,s,k}$ usa solo barre con `bar_end` ≤ $e_k$, ricevute prima di $d_k$ | Fornitore di replay che solleva un'eccezione oltre $d_k$ (come `ReplayBarProvider` v1) + perturbazione delle barre future ⇒ decisioni identiche |
| **I4 Causalità dei fill** | Ogni fill di mercato è all'Open della prima barra da 5m con inizio ≥ istante di decisione. Ogni fill su barriera avviene su una barra che inizia dopo l'ingresso o ne è la barra di fill | Proprietà su dati sintetici |
| **I5 Linearità** | $\lvert R_{b,s}-u_{b,s}\sum_i\pi_{i,s,m_b(i,s)}\rvert\le10^{-12}$ per ogni book e seduta (analogo di F1) | Replay sintetico |
| **I6 Indipendenza di R** | Le scelte di R sono funzione solo di (seed, $s$, $n_{\cdot,s}$) | Permutando Π o le feature, le scelte di R non cambiano |
| **I7 Indipendenza di S** | Le scelte di S sono funzione solo delle barre < $s$ | Perturbazione |
| **I8 Simmetria dei modi** | Sotto il riflesso $\mathcal R$ (Rule 201 disattivata): $\tilde\theta=-\theta$ per breakout, reversion e filter_sym; P&L lordo logaritmico per trade invariato | Proprietà su cammini sintetici |
| **I9 Vincoli** | $w=0$ su ogni intervallo overnight e su ogni barra che inizia alle 15:45 o dopo. $\sum_i\lvert w\rvert\le1$ agli istanti di fill. Nessun ingresso short in $(i,s)$ soggetto a Rule 201. Al più 6 ordini per sleeve e per seduta | Asserzioni sul replay |
| **I10 Identità** | $\lvert G_b-(\mathrm{E}+\mathrm{S}+\mathrm{T}+\mathrm{X}+\mathrm{C})\rvert\le10^{-10}$; TIMING = T^ID + T^ON + STRUCT entro $10^{-10}$ | Pannelli sintetici e un replay |
| **I11 Fallback deterministico** | La mappa (risposta registrata) → modi è pura; ogni violazione dà `off` per il chunk | Tabella di casi |
| **I12 Anonimato** | Nessun ticker, nome, prezzo o data nei messaggi LLM | Regex sull'universo e sulle date |
| **N1 Neutralità di Elfo** | `epoch_config_hash(load_config_v2())` invariato; SHA-256 invariati della lista `FROZEN_V2`, di `elfo_protocol_v4.json` e di `agent/ledger.py`. Il processo v2 apre solo i propri DB e rifiuta i path di Elfo v1/v2, PaperBroker e Sniper v1 | Spia su `sqlite3.connect`, come `test_sniper_neutrality.py` |
| **N2 Neutralità della v1** | `python -m agent.sniper.protocol --check` passa; gli hash dei moduli v1 elencati nel protocollo v1 restano invariati | Test |
| **N3 Identità del modello** | Fingerprint a ogni mattina = valore pinnato nel protocollo v2 = valore pinnato in locale da Elfo (lettura del file di configurazione, mai scrittura) | Test con introspezione finta |
| **N4 Nessun ordine** | `tests/test_sniper_no_orders.py` copre i file v2. Se stanno sotto `agent/sniper/v2/` la copertura è automatica via `rglob` | Esistente + asserzione di copertura |
| **N5 Neutralità della matrice** | Il payload e le scelte di L sono identici con il calcolo della matrice, di R, di S e di M acceso o spento | Replay doppio |
| **N6 Finestra di calcolo** | Nessun job v2 di calcolo pesante tra 17:15 e 21:00 NY (EOD e recovery di Elfo) | Ispezione dello scheduler |

---

## G. Piano di implementazione a slice

Vale per tutti gli slice:
- codice nuovo sotto `backend/agent/sniper/v2/`, così il test «no orders» lo copre automaticamente e gli hash dei moduli v1 restano invariati;
- test in `backend/tests/test_sniper_v2_*.py`;
- nessun file v1, Elfo o ledger viene modificato;
- prima di ogni push: `cd backend && ../venv/bin/pytest tests/test_sniper_v2_*.py tests/test_sniper_*.py -q` e `../venv/bin/flake8 agent/sniper/v2`.

| Slice | Modello · effort | Contenuto | File | Test |
|---|---|---|---|---|
| **V2-0** | Opus 5.5 · medium | Aggiornare questo documento e la bozza JSON con le risposte a §H (nessun codice) | `docs/sniper/SNIPER_V2_DESIGN.md`, `agent/protocol/sniper_protocol_v2.draft.json` | — |
| **V2-1** | Sonnet 5.5 · medium | Configurazione strict (pydantic, extra vietati, hash canonico), store proprio (WAL, rifiuta i path di Elfo, PaperBroker e v1), dati Yahoo 5m append-only con `fetched_utc` e versione, aggregazione 5m→15m, tabella delle azioni societarie | `agent/sniper_v2_config.json`, `agent/sniper/v2/{config,store,data}.py` | Regola della barra chiusa, append-only con revisioni, aggregazione, rifiuto dei path esterni, N1 (spia sqlite) |
| **V2-2** | Sonnet 5.5 · medium | Costruttore dell'universo (§1.1, puro) + CLI `python -m agent.sniper.v2.universe build --as-of D` → CSV + manifest | `agent/sniper/v2/universe.py` | Ranking, deduplica delle classi, filtri, spareggi, determinismo su dati sintetici |
| **V2-3** | Sonnet 5.5 · **high** (revisione Opus della parte formale) | Modi simmetrici (riuso di `levels.py`, `rules.py`, `outcomes.py` per import, senza modificarli) e simulatore di cella: fill causali, barriere, stop di sleeve, bilancio ordini, Rule 201, costi; pesi per intervallo e $x$, $c$ | `agent/sniper/v2/{modes,cells}.py` | I3, I4, I8, I9, chiusura costi = $-$costi sotto $H_0$ (Monte Carlo a seed), casi di gap e ambigui |
| **V2-4** | Sonnet 5.5 · medium | Selettori S (VR robusto), R (permutazione a seed), allocazione $u_s$, aggregazione lineare dei book | `agent/sniper/v2/{selectors,books}.py` | I5, I6, I7 |
| **V2-5** | Sonnet 5.5 · high | Chiamata mattutina: payload anonimo, prompt nuovo, schema chiuso, chunk da 10, finestra e scadenza, retry solo di trasporto, fallback `off`, guardia del fingerprint; runner di valutazione mock | `agent/prompts/sniper_v2_morning.md`, `agent/sniper/v2/{morning,eval_morning}.py` | I1, I2, I11, I12, N3; nessun import di `services.local_llm` con `--no-llm` (spia su `sys.modules`) |
| **V2-6** | **Opus 5.5 · high** | Misura: griglia con overnight, EW-BH total-return, identità a cinque termini + raffinamento ID/ON/STRUCT, $\pi_s$, R̄, SEL-S, famiglie F1–F3 e BH, riuso di `measure_v4.mean_test` e di `measure_timing_v4.decompose` | `agent/sniper/v2/measure.py` | I10 (pannelli sintetici con soluzione nota), invarianza TIMING+X alla convenzione entro $O(\#\text{fill}/J)$, R̄ = media Monte Carlo di R, regola T < 60 |
| **V2-7** | Sonnet 5.5 · high | Demone (`BlockingScheduler` proprio, filelock, job 08:15/08:35/08:40, passi da 5m a fine barra + 3 min, decisioni da 15m a :03/:18/:33/:48, chiusura 16:20, nessun job 17:15–21:00), replay offline con LLM mock e digest deterministico, ricalcolo dell'MDE sulle barre reali | `agent/sniper/v2/{daemon,replay}.py` | N1, N2, N5, N6, replay ripetuto ⇒ digest identico |
| **V2-8** | Sonnet 5.5 · medium | Report markdown + JSON (primario, famiglie, cinque termini, affidabilità, MDE, regime descrittivo/inferenziale) | `agent/sniper/v2/report.py` | Rendering, nessun NaN, etichette delle famiglie |
| **V2-9** | Opus 5.5 · medium | Congelamento: dalla bozza a `sniper_protocol_v2.json` con hash di config, prompt, universo, taratura e moduli, più il fingerprint; `--check`; il demone rifiuta le differenze | `agent/protocol/sniper_protocol_v2.json`, `agent/sniper/v2/protocol.py` | Rifiuto di una configurazione o di un prompt modificati, `--check` |

Un'interfaccia utente non è necessaria per l'epoca: il report basta. Un'eventuale stanza `/sniper-v2` in sola lettura verrebbe dopo l'epoca.

---

## H. Domande per l'utente

| # | Domanda | Raccomandazione |
|---|---|---|
| H1 | **Modo `filter` simmetrico (C2).** Il `filter` della v1 è long/flat e non è simmetrico. Accetti `filter_sym` (direzione = segno di $z$ alla prima barra da 15m, mantenuta finché il gate di rischio S0 è chiuso)? L'alternativa è tenere `filter` long-only come eccezione dichiarata a D2 | `filter_sym`. Nota: nella simulazione domina la varianza di L |
| H2 | **Lunghezza dell'epoca.** Accetti 60 sedute (fino al 2027-03-05), così P1 diventa inferenziale secondo la regola di casa? Con 40 sedute (2027-02-04) tutto resta descrittivo | 60 sedute |
| H3 | **Stop giornaliero per sleeve (2% della sleeve) invece che per book.** È necessario per la linearità esatta book = Σ celle; lo stop di book resterebbe solo come book di sensibilità | Per sleeve |
| H4 | **Allocazione e soglie.** Confermi $u_s=1/\max(K_s,10)$, cioè $K_{\min}=10$? Confermi i parametri dei segnali ereditati senza modifiche ($z^*=2$, $k_{tp}=2$, $k_{sl}=1$, $H=6$) e la regola di S ($z_{VR}=\pm1$)? | Sì a entrambe |
| H5 | **Dati.** Un abbonamento real-time IBKR è un'opzione? Senza abbonamento la scelta è Yahoo per tutta l'epoca | Yahoo |
| H6 | **Payload LLM.** Confermi l'esclusione del track record dei modi (P&L passati della matrice) dal payload? | Escludere |
| H7 | **Macchina.** Puoi confermare tre cose: WSL2 in modalità `networkingMode=mirrored` (altrimenti `check_loopback` rifiuta l'URL di Ollama su Windows), `OLLAMA_NUM_PARALLEL=1`, e che Ollama non verrà aggiornato fino al 2027-03-05 (il fingerprint è condiviso con Elfo)? | — |
| H8 | **Pool dell'universo.** S&P 500 ∪ Nasdaq-100 a $d_U$ (raccomandato), oppure il file congelato di Elfo `agent/universe_v2.csv` (107 titoli, già con hash, ma più ristretto)? | S&P 500 ∪ Nasdaq-100 |
