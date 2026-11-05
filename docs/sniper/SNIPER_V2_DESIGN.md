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
  - Menu chiuso **a {breakout, reversion, off}** (V2-0: `filter_sym` resta nella matrice ombra come book M descrittivo, ma l'LLM non lo può scegliere).
  - Nessuna chiamata LLM durante la seduta.
- **D4.** Matrice ombra completa titolo × modo, con i book L, R, S (tabella di lookup), $S_{vr}$ (variance ratio), $M_m$ e il riferimento EW-BH.
- **D5.** Processo, configurazione, database e protocollo propri.
  - Nulla di Elfo v2/v4 cambia.
  - Nessuna chiamata LLM all'ora dell'EOD di Elfo (17:30 NY).

### 0.3 Contraddizioni reali con il codice

Le contraddizioni sono segnalate, non risolte in silenzio. Dove serve una scelta, la raccomandazione è al §D o al §H.

| # | Contraddizione | Dove | Conseguenza per la v2 |
|---|---|---|---|
| C1 | Il `Ledger` è **long-only**: «a sell larger than the position is REJECTED (no shorting)». `Book.allow_short` è `Literal[False]` (DESIGN S7) | `agent/ledger.py:13`, `agent/sniper/config.py` | La v2 non può riusare il Ledger. Serve un simulatore a posizioni con segno, nuovo e in file nuovi (§1.4). Il Ledger resta intatto perché lo usa Elfo |
| C2 | `s0_filter` e `regime_filter_v1` sono **long/flat per costruzione**: LONG se il rischio è assente, altrimenti FLAT. Non sono una regola direzionale, e «estenderli ai due lati» non è definito | `agent/sniper/levels.py::direction`, `agent/sniper/rules.py` | `filter_sym` (§1.3), una versione dispari rispetto al riflesso del prezzo, vive **solo come book M descrittivo** (V2-0, ex H1): l'LLM non può sceglierlo |
| C3 | Due convenzioni di fill nel codice. I segnali v1 riempiono a $O_{k+1}$, cioè a latenza zero (`signals.py`: «zero-latency assumption»). I book v1 riempiono all'Open della prima barra da 5m che inizia dopo l'istante di decisione | `signals.py`, `books.py` | La v2 usa **solo il fill causale** dei book, per ogni modo (§1.4) |
| C4 | Commissione fissa di 2,95 EUR per ordine. Con sleeve di capitale $1/K$ il costo in bps dipende da $K$ e rompe la linearità book = Σ celle | `sniper_config.json: costs` | Commissione proporzionale a un nozionale di riferimento congelato (§D-iii) |
| C5 | IBKR senza abbonamento: anche le barre storiche recenti arrivano con circa 15 minuti di ritardo. Il clientId 53 è già del runner dei segnali v1 | `CLAUDE.md` (IBKR), `services/intraday_bars.py`, `client_ids.py` | IBKR non è utilizzabile in diretta senza abbonamento. Se scelto, servirebbe un clientId nuovo, non il 53 (§D-ii) |
| C6 | `CLAUDE.md` descrive l'inferenza di Elfo v2 come «CPU-only» con timeout di 1800 s. La macchina descritta ha una RTX 5060 da 8 GB e misura 11–14 tok/s | `CLAUDE.md` | Innocua: è solo un disallineamento della documentazione. I timeout della v2 sono dimensionati sui numeri misurati (§E) |
| C7 | `services/local_llm.check_loopback` accetta solo URL di loopback. Con Ollama nativo su Windows e il demone in WSL2 serve la rete **mirrored**, già documentata per TWS in `docs/ibkr/IBKR_SETUP.md` | `services/local_llm.py` | È un prerequisito operativo, non una modifica al codice; setup confermato dall'utente (V2-0, ex H7): WSL2 mirrored, `OLLAMA_NUM_PARALLEL=1`, Ollama non aggiornato |
| C8 | La regola di casa «T < 60 ⇒ descrittivo» e un'epoca che inizia a dicembre: con meno di 60 sedute **nessun** endpoint è inferenziale | `measure_v4.T_INFERENTIAL` | Epoca di 60 sedute, decisa (§B.3, §D-iv) |

**Verifiche V2-0 contro il codice** (nessuna contraddizione nuova):
- **Fingerprint.** `OllamaIntrospection.fingerprint()` = `"<digest del modello derivato>|ollama-<versione>"` (`services/local_llm.py:119`). Dipende dai **contenuti** del modello e dalla stringa di versione, non dall'host: è identico su laptop e su una GPU affittata se digest e versione coincidono. Non cattura GPU, driver CUDA, kernel di quantizzazione o split di offload: sono limiti dichiarati (§E, host LLM).
- **Endpoint.** `check_loopback` accetta solo URL di loopback. WSL2 con rete mirrored e il tunnel SSH verso la GPU affittata arrivano entrambi su `127.0.0.1`: nessuna modifica al codice. L'URL viene già da `LOCAL_LLM_BASE_URL` / `LOCAL_LLM_NATIVE_URL`.
- **Calendario.** Conteggio a mano: da lunedì 2026-12-07 a venerdì 2027-03-05 ci sono 13 settimane = 65 giorni feriali, meno 4 festività (12-25, 01-01, 01-18, 02-15) = 61 sedute, meno la mezza giornata 12-24 = **60 sedute intere**. Confermato eseguendo `agent.nyse` (`is_session`, `is_early_close`) su 2026-12-07 → 2027-03-05: 60 sedute intere, mezza giornata solo 2026-12-24.
- **Profondità di Yahoo.** I 5m di Yahoo coprono 60 sedute: il lookback dell'universo (60 sedute fino a $d_U$) va eseguito **il giorno $d_U$ stesso** e la raccolta delle barre grezze deve partire subito (V2-1), altrimenti le sedute più vecchie escono dalla finestra e la taratura (che richiede fino a 40 sedute di storia EWMA prima di 2026-11-12) non è più ricostruibile.

---

## 1. Oggetti del disegno

### 1.1 Universo (D1)

Regola pre-registrata: i **primi 50** per liquidità sul pool S&P 500 ∪ Nasdaq-100, **indipendente** da `agent/universe_v2.csv` di Elfo (decisione V2-0, ex H8). Calcolata una volta al **giorno di riferimento** $d_U$ (venerdì 2026-11-20, dopo la chiusura). Il risultato è un file `backend/agent/sniper_v2_universe.csv` che viene **congelato alla data di freeze** (sera 2026-12-04), con il suo SHA-256 nel protocollo; la prova generale usa lo stesso file e fra $d_U$ e il freeze non si ricalcola nulla.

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
| `filter_sym` (C2; **solo book M, non nel menu dell'LLM**) | Direzione di seduta $\delta_{i,s}=\operatorname{sgn}(z_{i,s,k_0})$ alla prima barra decisionale ($k_0$, 09:30–09:45; $z=0$ ⇒ flat tutta la seduta). Si applica la logica di `regime_filter_v1` con LONG sostituito da $\delta$: $\theta=\delta$ se RISK è falso (con `confirm_bars` = 2 per il rientro), $\theta=0$ se RISK è vero | Nessuna barriera (come S0 v1); stop giornaliero della sleeve; flat alle 15:45 |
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

**Parametri dei segnali v1: verifica di scala (V2-0, preliminare).** I parametri ereditati sono invariati. Lettura di `levels.py`, `rules.py`, `features.py`, `calibrate.py`:
- **Senza scala di titolo:** $z^*$ (soglia sullo score z), $k_{tp}$ e $k_{sl}$ (moltiplicatori di $S=\sqrt{\hat\Sigma\sum v_j}$), $H_{\max}$, $H_{\min}$ (barre), le finestre in sedute (profilo 20, EWMA 10/40) e $\lambda=0{,}94$. Il profilo $v_k$ e $\hat\Sigma$ sono stimati **per titolo**, quindi lo score è già standardizzato.
- **Specifici del titolo, già ricalibrati per titolo sulla finestra di taratura:** $\theta_{\text{shock}}$ e $\theta_{\text{gap}}$ (quantili 0,9 / 0,1 delle feature), metà spread (mediana CS) e i 10 peer QD.
- **Da controllare (V2-3, test dedicato):** (a) la nota in `rules.py` sul punto di massa a zero delle intensità di shock (≈94% delle barre di calibrazione **di AAPL**) è una proprietà del titolo: va riportata per ogni titolo la quota di zeri, e il quantile 0,9 non deve cadere dentro la massa (la condizione `wv_shock_frac > 0` lo evita, ma va verificato che non spenga il flag per tutti i titoli); (b) le bande CWT (shock 3, banda 2–8, cresta ≈34 barre) sono in barre da 15m, non in unità del titolo, ma la loro scelta è stata fatta su AAPL: nessuna ricalibrazione per titolo in questa epoca, solo la verifica descrittiva della quota di barre valide per titolo; (c) il pavimento dello spread (1 bp) è assoluto: va riportato quanti titoli lo toccano. Se un parametro risultasse specifico del titolo, la v2 lo **ricalibra per titolo sulla finestra di taratura** con il pattern v1 (quantili delle feature, mai P&L) e il caso entra nel protocollo come amendment pre-freeze.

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

Lo stop è a livello di sleeve, non di book, per preservare la linearità (decisione V2-0, ex H3): si veda §D-iii.

**Dati mancanti (regola deterministica, V2-0).** Una barra da 5m è *valida* per $(i,s)$ se è stata ricevuta con il suo `bar_end` ≤ istante corrente e non è marcata stale (`stale_after_bars` come nella v1).
- *Titolo con barra decisionale o di fill mancante o stale:* nessun **nuovo ingresso** su quel titolo (per tutti i modi e per tutti i book, uguale per L, R, S, $S_{vr}$, M).
- *Posizioni aperte su quel titolo:* restano; gli ordini a riposo (TP/SL) si valutano sulle barre che arrivano; al flat forzato delle 15:45 si chiudono al **prezzo valido più recente** ± metà spread, con il flag `flat_last_valid` registrato.
- *Seduta annullata:* un titolo è «senza dati» in $s$ se la copertura delle barre da 5m ricevute a chiusura + 30 min è < 95% (la stessa soglia del filtro dell'universo) oppure manca la barra delle 09:30 o l'ultima barra prima delle 15:45. Se **più di $X=10\%$ dei 50 titoli** (cioè ≥ 6) sono senza dati, la seduta è **annullata per tutti i book allo stesso modo**: esclusa da $\mathcal E$ e da $T$, registrata in `voided_sessions` con la lista dei titoli e la causa. La regola dipende solo dai dati, mai dal P&L, quindi non può introdurre selezione.
- *Perché $X=10\%$.* Il filtro dell'universo richiede copertura ≥ 95% nel lookback, quindi un titolo mancante è già un evento raro; i guasti di Yahoo sono quasi sempre tutto-o-niente (un `yf.download` per 50 titoli) e non cadono nella zona 1–5 titoli. Con ≥ 6 titoli mancanti la composizione di $K_s$ e del riferimento EW-BH cambia in modo non trascurabile (> 10% del nozionale) e la riga della seduta non è confrontabile con le altre. Una soglia più stretta (es. 4%, 2 titoli) annullerebbe sedute per un singolo titolo illiquido o un ritardo isolato; una più larga (es. 20%) lascerebbe passare sedute con il 20% del panel degradato. **Valore proposto, da misurare nella prova generale** (frazione osservata di titoli senza dati per seduta) e fissato nel freeze.
- La gestione precedente «intention-to-treat per i dati mancanti» è sostituita da questa regola; il numero di sedute annullate si riporta e $T$ è il numero di sedute di valutazione **non** annullate.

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

All'apertura di $s$ ogni selettore assegna un modo $m_b(i,s)\in\{\text{breakout},\text{reversion},\text{off}\}$ (i book $M_m$ assegnano $m$ a tutti i titoli, incluso `filter_sym` per $M_{\text{filter}}$). **Il menu di L, S e $S_{vr}$ è chiuso a {breakout, reversion, off}.**

| Book | Selezione | Allocazione per sleeve |
|---|---|---|
| **L** (Folletto) | Modo scelto dall'LLM pre-apertura (§E) in {breakout, reversion, off}. Ogni fallback o risposta non valida è `off` | $u_{L,s}=1/\max(K_s,K_{\min})$, dove $K_s=\#\{i:m_L\ne\text{off}\}$ e $K_{\min}=10$ |
| **R** (casuale) | Assegnazione casuale **iniettiva** del multinsieme di modi realizzato da L (conteggi $n_{m,s}$, quindi stesso $K_s$) a titoli presi uniformemente; seed per seduta $=\mathrm{SHA256}(\texttt{"sniper-v2/R"}\Vert 20261207\Vert s)$ | $u_{L,s}$ |
| **R̄** (attesa di R, calcolata) | $\mathbb E[R_s\mid n_{\cdot,s}]$: ogni titolo riceve il modo $m$ con probabilità $n_{m,s}/N$ | $u_{L,s}$ |
| **S** (tabella di lookup, V2-0) | Le **stesse feature anonime** del payload dell'LLM (§E) sono discretizzate in bande fisse; ogni riga della tabella assegna un modo in {breakout, reversion, off}. Specifica nel §1.6 | $1/\max(K^S_s,K_{\min})$ |
| **$S_{vr}$** (controllo descrittivo più semplice) | Variance ratio di Lo–MacKinlay ($q=4$) sui rendimenti da 15m standardizzati col profilo, $r_k/\sqrt{v_k}$, delle 5 sedute precedenti, solo dentro la seduta. Con $z_{VR}>1$ breakout, $z_{VR}<-1$ reversion, altrimenti off (soglia ±1). Il selettore S dell'ex bozza | $1/\max(K^{vr}_s,K_{\min})$ |
| **$M_m$**, $m\in$ {breakout, reversion, filter_sym} | Il modo $m$ su tutti i 50 titoli. $M_{\text{filter}}$ è un book **descrittivo** a sé (risultati riportati separatamente; l'LLM non lo sceglie) | $1/50$ |
| **EW-BH** (riferimento) | $1/N$ comprato all'Open di $s=1$ (fill senza attrito), mai ribilanciato, dividendi reinvestiti, tenuto anche overnight fino alla chiusura dell'ultima seduta | pesi in deriva |

**Linearità** (invariante I5). Le sleeve sono indipendenti e ridimensionate a $u_{b,s}\,\mathrm{NAV}_{b,s^-}$ all'inizio di ogni seduta. Lo stop è per sleeve e la commissione è proporzionale, quindi:

$$
R_{b,s}=\frac{\mathrm{NAV}_{b,s}}{\mathrm{NAV}_{b,s^-}}-1=u_{b,s}\sum_{i}\pi_{i,s,m_b(i,s)}\quad\text{(esatta)}.
$$

Il vincolo $\sum_i|w|\le1$ vale **esattamente agli istanti di fill**, perché $|w|\le u$ per sleeve e $Ku\le1$. Tra un fill e l'altro la deriva dei prezzi lo può superare di poco: la sleeve short in perdita è limitata dallo SL o dallo stop del 2%, quindi $\sum|w|\lesssim1{,}04$. Il massimo osservato si riporta.

**NAV di riferimento.** 1 000 000 USD per book, come Elfo. Con $K_{\min}=10$ la sleeve di L vale fino a 100 000 USD, che coincide con $N_{\text{ref}}$.

### 1.6 Book S: tabella di lookup sulle feature dell'LLM (V2-0)

S è una funzione **deterministica** delle stesse feature anonime che vede l'LLM (stessi campi del payload di §E, stesso istante, nessun campo in più). Risponde a: «l'LLM elabora quelle feature meglio di una tabella fissa?».

**Feature e assi.** I campi del payload sono ~12 numeri per titolo. Una tabella con una banda per campo avrebbe migliaia di righe contro ~750 osservazioni di taratura (15 sedute × 50 titoli): non è stimabile. Quindi i campi sono raggruppati **in anticipo, per ruolo e non per P&L**, in tre assi, ciascuno a 3 bande → **27 righe**:

| Asse | Campi (percentili empirici, medi con peso uguale) | Lettura |
|---|---|---|
| A, persistenza | $z_{VR}$, AR(1) a 15m su 10 sedute | alto = persistenza |
| B, evento e volatilità | $\hat\Sigma_s$/mediana RV a 40 sedute, \|rendimento\| e range della seduta precedente in unità di $\sqrt{\hat\Sigma}$, numero di eventi $\lvert z\rvert\ge z^*$ nella seduta precedente | alto = seduta precedente stressata |
| C, regime spettrale e rischio | `ridge_period_rel`, `ridge_power_rel`, `shock_pctile`, `b28_z`, `1 − qd_gap_pctile`, quota di barre RISK nella seduta precedente | alto = rischio |

**Bande.** Per ogni campo si congela la CDF empirica (101 nodi) sull'insieme (titolo, seduta) della finestra di taratura. Il punteggio di asse è la media dei percentili dei suoi campi; le bande sono i **terzili** del punteggio di asse sulla stessa finestra (due bordi per asse, congelati). Nessun P&L entra in questo passo: è il pattern v1 (quantili delle feature).

**Mappa riga → modo.** Per ogni riga $\rho$ si usano i P&L di cella $\pi_{i,s,m}$ (netti, dal simulatore di cella di V2-3 rigiocato offline) delle sedute della **finestra di taratura**, strettamente anteriori all'epoca: $\bar\pi_{\rho,m}$ è la media su $(i,s)$ della riga. Si pone
$$
m(\rho)=\begin{cases}\arg\max_{m\in\{\text{breakout},\text{reversion}\}}\bar\pi_{\rho,m} & \text{se } n_\rho\ge n_{\min}=30\text{ e }\max_m\bar\pi_{\rho,m}>0,\\ \text{off} & \text{altrimenti.}\end{cases}
$$
Con 750 osservazioni e 27 righe molte righe avranno $n_\rho<30$ e finiranno in `off`: è atteso e dichiarato, **non** si abbassa $n_{\min}$ dopo aver visto la tabella. Lo scarto dal pattern v1 (la mappa usa il P&L della finestra passata, la v1 solo quantili) è un limite dichiarato e una domanda aperta (H1).

**Congelamento.** La finestra di taratura è **la stessa** delle soglie S0 (15 sedute intere, 2026-11-12 → 2026-12-04, mezza giornata esclusa) e non contiene nessuna seduta dell'epoca. Feature list, CDF, bordi, tabella delle 27 righe, $n_{\min}$ e identificativi delle sedute sono congelati e hashati con il protocollo (`hashes.lookup_table`). Il demone rifiuta una tabella con hash diverso. La stessa tabella vale per tutta l'epoca, senza aggiornamenti. Invariante I13.

**Limite.** La tabella è addestrata in-sample sulla finestra di taratura, l'LLM no: il confronto è comunque **fuori campione** sulle 60 sedute di epoca. Un SEL-S positivo significa che l'LLM batte una regola che ha visto il passato prossimo; un SEL-S nullo non dimostra che l'LLM sia inutile ma solo che non batte la tabella.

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
- Non isola il contributo dell'LLM: $\pi^L$ mescola l'edge delle regole e la selezione. Per questo **SEL-R**, **SEL-S** e **SEL-S$_{vr}$** (§A.4) sono confermativi nella prima famiglia secondaria. P1 resta invariato nella forma: timing intraday netto di L contro EW-BH; cambia solo che L sceglie in {breakout, reversion, off}, e quindi la riga di riferimento della potenza è «L solo breakout/reversion» (§C.3).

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

**L contro S e contro $S_{vr}$ (stesso titolo, stessa seduta, capitale unitario).** Per $c\in\{S,S_{vr}\}$:

$$
d^{Lc}_{i,s}=\pi_{i,s,m_L(i,s)}-\pi_{i,s,m_c(i,s)},\qquad \text{SEL-}c_s=\frac1N\sum_i d^{Lc}_{i,s}.
$$

- La differenza è esattamente 0 dove i modi coincidono.
- Lo stimando è definito a **capitale unitario per titolo**, con media sui 50 titoli: non mescola l'allocazione diversa dei book. I confronti a livello di book (con $u$ diversi) sono esplorativi.
- L'insieme informativo di L e quello di S coincidono (stesso payload, §1.6): SEL-S misura se l'LLM **elabora** le stesse feature meglio di una tabella fissa. Il payload contiene anche $z_{VR}$, quindi l'insieme di L contiene anche quello di $S_{vr}$: SEL-S$_{vr}$ misura se l'LLM batte la regola più semplice.
- SEL-S e SEL-S$_{vr}$ sono i due confronti appaiati **confermativi** L − S e L − S$_{vr}$.

**Decomposizioni esatte** (esplorative). Sia $\bar U_s=u_{L,s}K_s\cdot\frac12\sum_{m\in\{\text{breakout},\text{reversion}\}}\bar\pi_{\cdot,s,m}$, cioè $K_s$ titoli casuali con modi uniformi nel menu. Allora:
- $L_s-\bar U_s=(L_s-\bar R_s)+(\bar R_s-\bar U_s)$, cioè assegnazione + **composizione** (il mix di modi scelto);
- SEL-R si scompone per modo: $\text{SEL-R}_s=\sum_m\text{SEL-R}^{(m)}_s$, con $m\in\{\text{breakout},\text{reversion}\}$.

### A.5 Edge delle regole: timing netto dei book $M_m$

$\pi^{M_m}_s$ è definito come $\pi^L_s$ (§A.3), applicato al book $M_m$. Gli stimandi confermativi sono RULE-B e RULE-R $=\mathbb E[\pi^{M_m}_s]$ per $m\in\{\text{breakout},\text{reversion}\}$. Con $M_m$ sui 50 titoli a pesi $1/50$, rispondono a: «la regola $m$, applicata a tutto l'universo, ha timing netto diverso da zero?». **$M_{\text{filter}}$** (`filter_sym`) è un book **descrittivo** con risultati propri, riportati a parte (media, IC, T, MDE, senza p-value in nessuna famiglia): l'LLM non può sceglierlo, quindi non è un'ipotesi sul Folletto. Il test di frequenza di TP contro il nullo di Cox–Miller (`outcomes.tp_frequency_test`) per i due modi z è un diagnostico esplorativo al lordo dei costi.

### A.6 Famiglie

| id | tipo | etichetta | stimando |
|---|---|---|---|
| **P1** | primario | confermativo | $\mathbb E[\pi^L_s]$, timing intraday netto di L contro EW-BH |
| SEL-R | F1 «selezione LLM» | confermativo | $\mathbb E[L_s-\bar R_s]$ (unità di book L) |
| SEL-S | F1 | confermativo | $\mathbb E[\text{SEL-S}_s]$ (L − S tabella, capitale unitario per titolo, media su N) |
| SEL-S$_{vr}$ | F1 | confermativo | $\mathbb E[\text{SEL-S}^{vr}_s]$ (L − $S_{vr}$, stesso schema) |
| RULE-B, RULE-R | F2 «regole» | confermativo | $\mathbb E[\pi^{M_m}_s]$, $m\in$ {breakout, reversion} |
| $M_{\text{filter}}$ | — | descrittivo | $\mathbb E[\pi^{M_{\text{filter}}}_s]$ con IC, senza p, fuori da ogni famiglia |
| E1–E13 | F3 | esplorativo | si veda l'elenco sotto |

L'elenco di F3:

| id | Stimando |
|---|---|
| E1 | P1 al lordo dei costi |
| E2 | SEL-R al lordo dei costi |
| E3 | SEL-S al lordo dei costi |
| E4 | L − R con la singola estrazione del seed |
| E5 | L − S a livello di book |
| E6–E7 | SEL-R per modo (breakout, reversion) |
| E8 | SEL-S$_{vr}$ al lordo dei costi |
| E13 | L − $S_{vr}$ a livello di book |
| E9 | composizione $\bar R-\bar U$ |
| E10 | P1 sulle sole sedute con tutti i chunk validi |
| E11 | P&L intraday netto grezzo di L ($R^{\mathrm{ID}}_L$, senza togliere la media per titolo) |
| E12 | STRUCT$_L$ per seduta |

- **Regola BH.** Una procedura di Benjamini–Hochberg con q = 0,10 per **ciascuna** famiglia F1 (SEL-R, SEL-S, SEL-S$_{vr}$), F2 (RULE-B, RULE-R), F3, su p bilaterali (`measure_v4.benjamini_hochberg`). Si separano le famiglie perché le domande scientifiche sono distinte: contributo dell'LLM e edge delle regole. Il primario resta fuori da ogni famiglia.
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

- **Campione effettivo = T sedute di valutazione** (non annullate, §1.4). Non $T\times N\times n_b$ barre e nemmeno il numero di trade. Letture descrittive a 15, 25, 40 sedute; lettura inferenziale a 60 (decisione V2-0).
- I trade dei modi z sono pochi. Nella simulazione sotto $H_0$ (§C) sono circa 0,35 per cella per seduta a 15m. Su 40 sedute L con $K=10$ fa circa 140 trade z, raggruppati in 40 cluster.
- Per le statistiche per trade (hit rate, frequenza di TP) l'effetto di disegno è $1+(\bar m-1)\bar\rho$. Restano descrittive.

**Regola T < 60.** Si potrebbe sostenere un'eccezione: le sedute sono quasi indipendenti per costruzione, quindi un test con lag 0 e riferimento $t_{T-1}$ sarebbe calibrato già a T ≈ 25–40. **Raccomando di non farla**, per tre motivi:
1. $\pi_s$ ha code pesanti: i giorni di notizie pesano molto (e $M_{\text{filter}}$, esposto tutta la seduta, ancora di più). Con T ≤ 40 HAC e bootstrap hanno copertura incerta.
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
   - `filter_sym` con gate di rischio sempre aperto, che dà il massimo di esposizione (ora rilevante solo per il book $M_{\text{filter}}$);
   - L sotto $H_0$: 10 titoli casuali, modi casuali **in {breakout, reversion}** (le cifre «L misto» della simulazione originale includevano `filter_sym` e restano come riferimento storico);
   - S e $S_{vr}$: modo casuale con circa 1/3 di `off` (la tabella di lookup non è stata simulata: stessa sd assunta per S, provvisoria);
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
| $\pi^L$ (B/R/F, solo storico: L non sceglie più F): sd | 29,6–35,8 | 34,2 |
| L − R̄: sd (B/R; B/R/F storico) | 11,4–12,5; 26,3–31,7 | 11,7; 28,3 |
| SEL-S (capitale unitario, media su N): sd (B/R; B/R/F storico) | 5,1–5,6; 7,8–8,9 | 4,7; 8,1 |
| $M_{\text{breakout}}$, $M_{\text{reversion}}$, $M_{\text{filter}}$: sd | 8,2–8,4; 10,7–10,8; 44–48 | 5,8; 9,7; 46 |

Due conseguenze per il disegno:
1. La varianza è **dominata dalle sleeve `filter_sym`**: per cella è circa 4 volte quella dei modi z, perché restano esposte per l'83% della seduta. Con il menu chiuso (V2-0) L non può sceglierle: la varianza di P1 è quella della colonna «B/R» (sd ≈ 13 bps) e il caso misto è ora solo il riferimento per il book $M_{\text{filter}}$.
2. A 5m i trade per cella raddoppiano (0,76 contro 0,34) e i costi per seduta salgono di circa 2,5 volte, senza ridurre la varianza (§D-i).

### C.3 MDE (α = 0,05 bilaterale, potenza 0,80; MDE = 2,8016·sd/√T)

| Endpoint (sd di riferimento, bps/seduta) | T = 15 | T = 25 | T = 40 | T = 60 |
|---|---|---|---|---|
| **P1, L solo breakout/reversion (riga di riferimento)** (13) | 9,4 | 7,3 | 5,8 | **4,7** |
| P1, stress su L breakout/reversion (50) | 36,2 | 28,0 | 22,1 | 18,1 |
| SEL-R (12) | 8,7 | 6,7 | 5,3 | 4,3 |
| SEL-S e SEL-S$_{vr}$, capitale unitario (5; scenario sfavorevole 9) | 3,6 / 6,5 | 2,8 / 5,0 | 2,2 / 4,0 | 1,8 / 3,3 |
| RULE-B (8) | 5,8 | 4,5 | 3,5 | 2,9 |
| RULE-R (11) | 8,0 | 6,2 | 4,9 | 4,0 |
| **Book M-filter** (descrittivo; sd 48 per $M_{\text{filter}}$, ex «P1 con filter» 35 per L misto: 25,3 / 19,6 / 15,5 / 12,7) | 34,7 | 26,9 | 21,3 | 17,4 |
| lag HAC | 2 | 2 | 3 | 3 |

La colonna **T = 60** è la colonna già presente nelle cifre esistenti: MDE $=2{,}8016\cdot sd/\sqrt T$, quindi scala come $1/\sqrt T$ (es. P1: $9{,}4\sqrt{15/60}=4{,}7$). Resta **provvisoria** fino ai dati della prova generale. Il lag HAC è quello di $\lfloor4(T/100)^{2/9}\rfloor$. **Riga di testa:** P1, L solo breakout/reversion, **MDE = 4,7 bps/seduta a T = 60** (stress: 18,1).

**Lettura.**
- Sotto $H_0$ il valore atteso di L è tra −1 e −6 bps per seduta: sono i soli costi.
- A T = 60 l'MDE di P1 va da 4,7 bps (riga di riferimento) a 18 bps (stress); a T = 40 da 5,8 a 22. Un'abilità reale dell'ordine dei costi (1–6 bps) si distingue da zero solo nello scenario favorevole.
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

### D(ii) Sorgente dati dell'epoca → **decisa: Yahoo**, unica per tutta l'epoca, taratura pre-epoca compresa

IBKR e Alpaca sono **fuori ambito per questa epoca** (decisione V2-0, ex H5). Motivazione in una riga: senza abbonamento real-time IBKR serve barre recenti con ~15 min di ritardo (C5) e Alpaca free è solo IEX (~3% del volume, H/L e Open diversi dal consolidato); Yahoo è consolidata, gratuita, senza pacing per i 50 titoli e già usata dalla v1.

Rischi accettati di Yahoo: API non ufficiale (429, cambi di formato), barre occasionalmente riviste, latenza non garantita.

**Regole.**
- Una sola sorgente per epoca, mai mescolata.
- Barre grezze (`auto_adjust=False`) in tabella append-only con **timestamp di ricezione** (`fetched_utc`) e versione: la prima ricezione è quella usata per decidere, le revisioni sono conservate per audit.
- Una decisione usa solo le barre ricevute prima del suo istante (registrato).
- **Dati mancanti:** regola deterministica del §1.4 (nessun nuovo ingresso sul titolo, posizioni aperte chiuse al flat forzato con l'ultimo prezzo valido + flag, seduta annullata per tutti i book se più del 10% dei 50 titoli è senza dati).
- **Barra di fill mancante:** si applica la stessa regola (niente sostituzione con la barra successiva: sostituisce il comportamento `fill_bar_substituted` della v1).

### D(iii) Capitale e allocazione in L/R/S → **raccomando $u_s=1/\max(K_s,10)$**, sleeve con stop propri, commissione proporzionale

| Opzione | Problema |
|---|---|
| $1/K_s$ puro (scelto dall'LLM) | Con $K_s=1$ tutto il NAV va su un titolo: la varianza esplode e diventa inconfrontabile tra sedute |
| $K$ fisso (es. 10) | I chunk non si vedono tra loro, quindi imporre esattamente 10 richiede un campo di priorità o un troncamento: un campo in più nel menu chiuso, oppure un troncamento arbitrario |
| **$1/\max(K_s,K_{\min})$, con $K_{\min}=10$** | Nessun campo aggiuntivo, deterministica, $\sum|w|\le1$, al massimo 10% per titolo. Con $K_s<10$ la parte non usata resta in cassa, e questo è parte della decisione «off». R usa lo stesso $u$ (stesso $K_s$); S usa $1/\max(K^S_s,10)$ |

- **Stop giornaliero per sleeve, non per book** (deciso, ex H3). È l'unico modo di mantenere $R_{b,s}=u\sum_i\pi_{i,s,m}$ esatta. Senza, R̄ e i confronti appaiati non sarebbero esatti. Uno stop di book al 2% del NAV si può riportare come **book di sensibilità** «L-bs» (esplorativo), non sui book primari.
- **Commissione proporzionale.** $c=$ 2,95 EUR × EURUSD / 100 000 USD per ordine (circa 0,34 bps), con EURUSD congelato prima dell'epoca. Approssima la tariffa fissa della v1 alla dimensione della sleeve di L ($u\cdot$NAV ≤ 100 000). Per i book $M_m$ (sleeve da 20 000 USD) sottostima la commissione reale di circa 1,3 bps per ordine: lo si dichiara, ed è comunque piccola rispetto alla metà dello spread.

### D(iv) Inizio e lunghezza dell'epoca → **decisi: prova generale 2026-11-30 → 2026-12-04, freeze del protocollo, epoca dal lunedì 2026-12-07 per 60 sedute fino al 2027-03-05**

Calendario: liste di festività e mezze giornate da `agent.nyse`, ricontrollate il 2026-11-05 (60 sedute intere, §0.3).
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
- *Stop a 40 sedute (2027-02-04):* resta tutto descrittivo; scartata (60 sedute decise, ex H2).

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
- **Esclusi (deciso, ex H6):** P&L passati della matrice (track record dei modi), per evitare un selettore che insegue i vincitori recenti e per tenere gli insiemi informativi di L e S uguali, con differenza solo nell'elaborazione. Aggiungerlo è una **possibile v3**.
- **Output (schema chiuso):** `{"decisions": [{"id", "mode", "reason_code"}]}` con **esattamente** gli id del chunk, `mode` ∈ {`breakout`, `reversion`, `off`}, `reason_code` in un enum chiuso. Una risposta con `mode` fuori menu (compreso `filter`) viola lo schema e vale `off` per il chunk.
- **Prompt:** nuovo file `agent/prompts/sniper_v2_morning.md` (V2-5): descrive solo i due modi e `off`; non nomina `filter_sym`.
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

Non c'è mai un tentativo di riparazione del contenuto, come nella v1. Un **fingerprint diverso** da quello pinnato manda `off` su tutti i 50 titoli e registra un incidente. Il fingerprint è `"<digest del modello>|ollama-<versione>"` ed è uguale a quello di Elfo (D3).

**Host dell'LLM (V2-0, ex H7).**
- *Endpoint = valore di configurazione, mai hardcoded* (`LOCAL_LLM_BASE_URL` / `LOCAL_LLM_NATIVE_URL`, già letti da `services/local_llm.py`; l'URL non entra nell'hash del protocollo, il fingerprint sì).
- *Fino al 2026-12-17:* laptop Windows (Ollama nativo su Windows, demone in WSL2 con `networkingMode=mirrored`, `OLLAMA_NUM_PARALLEL=1`, aggiornamenti di Ollama disattivati).
- *Dal 2026-12-18:* **può** essere una GPU affittata raggiunta con il tunnel SSH esistente (resta su `127.0.0.1`, quindi `check_loopback` non cambia).
- *Requisiti.* Stesso digest del modello e stessa versione di Ollama: il fingerprint è **indipendente dall'host** perché contiene solo digest e versione, non GPU, driver, kernel o split di offload. Le differenze numeriche tra GPU diverse sono un **limite dichiarato**: con temperatura 0 l'uscita non è garantita identica bit per bit.
- *Replay esatto di L.* Ogni mattina si persistono prompt hash, risposta grezza, token, latenza, fingerprint e host id (etichetta, non URL) in `llm_calls`; L si ricalcola **solo** dalle scelte persistite, mai richiamando l'LLM. Il test N7 lo verifica.
- *Cambio host.* Avviene a un confine non di trading (dopo il 16:20 NY e prima delle 08:15, fuori dalla finestra 17:15–21:00 per i job pesanti; es. sera del 2026-12-17 dopo l'EOD di Elfo, o un fine settimana) ed è registrato come **evento dichiarato** `llm_host_change` (data, host id, digest, versione), non come modifica di protocollo. La prima mattina sul nuovo host passa dal controllo del fingerprint.

**Conseguenze del fallback.**
- R usa i conteggi **realizzati** di L, fallback compresi, quindi SEL-R non è distorto dai fallback.
- S non dipende dall'LLM.
- La quota di fallback si riporta, ed E10 ripete P1 sulle sole sedute con tutti i chunk validi.

**Riproducibilità.** Con offload parziale su GPU l'uscita a temperatura 0 non è garantita identica bit per bit tra esecuzioni. Fa fede la risposta persistita (prompt hash, output, token, latenza, fingerprint in `llm_calls`). La scelta è una funzione pura della risposta registrata (invariante I11).

**Valutazione pre-epoca con backend mock**, come `agent.eval.runner_v2`. Controlla:
- validità dello schema;
- **invarianza per assegnazione ai chunk**: lo stesso titolo con compagni diversi deve cambiare modo in ≤ 2% dei casi, come in Elfo, misurata con Ollama nella prova generale;
- distribuzione dei modi (solo `breakout`, `reversion`, `off`).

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
| **I13 Tabella S pura** | Le scelte di S sono funzione solo delle feature del payload e della tabella congelata (hash nel protocollo); nessuna dipendenza da P&L dell'epoca; il demone rifiuta una tabella con hash diverso | Perturbazione di P&L e barre future ⇒ scelte identiche; tabella modificata ⇒ rifiuto |
| **I14 Dati mancanti** | La regola di §1.4 è una funzione pura dei dati ricevuti: stesso input ⇒ stesse sedute annullate e stessi flag; una seduta annullata è esclusa da tutti i book allo stesso modo e da $T$ | Tabella di casi + replay con barre rimosse |
| **N1 Neutralità di Elfo** | `epoch_config_hash(load_config_v2())` invariato; SHA-256 invariati della lista `FROZEN_V2`, di `elfo_protocol_v4.json` e di `agent/ledger.py`. Il processo v2 apre solo i propri DB e rifiuta i path di Elfo v1/v2, PaperBroker e Sniper v1 | Spia su `sqlite3.connect`, come `test_sniper_neutrality.py` |
| **N2 Neutralità della v1** | `python -m agent.sniper.protocol --check` passa; gli hash dei moduli v1 elencati nel protocollo v1 restano invariati | Test |
| **N3 Identità del modello** | Fingerprint a ogni mattina = valore pinnato nel protocollo v2 = valore pinnato in locale da Elfo (lettura del file di configurazione, mai scrittura) | Test con introspezione finta |
| **N4 Nessun ordine** | `tests/test_sniper_no_orders.py` copre i file v2. Se stanno sotto `agent/sniper/v2/` la copertura è automatica via `rglob` | Esistente + asserzione di copertura |
| **N5 Neutralità della matrice** | Il payload e le scelte di L sono identici con il calcolo della matrice, di R, di S e di M acceso o spento | Replay doppio |
| **N6 Finestra di calcolo** | Nessun job v2 di calcolo pesante tra 17:15 e 21:00 NY (EOD e recovery di Elfo) | Ispezione dello scheduler |
| **N7 Replay di L e host** | (a) L, ricalcolata dalle sole scelte persistite (`llm_calls`), coincide con il book registrato (digest deterministico del ledger); (b) un `llm_host_change` è ammesso solo fuori da 08:15–16:20 NY di una seduta, è registrato con digest e versione, e il fingerprint della prima mattina sul nuovo host è uguale a quello pinnato; (c) nessun URL di endpoint nel codice o nell'hash del protocollo | Replay con backend spia che solleva se chiamato; scansione AST/regex per URL hardcoded; test con due host finti |

---

## G. Piano di implementazione a slice

Vale per tutti gli slice:
- codice nuovo sotto `backend/agent/sniper/v2/`, così il test «no orders» lo copre automaticamente e gli hash dei moduli v1 restano invariati;
- test in `backend/tests/test_sniper_v2_*.py`;
- nessun file v1, Elfo o ledger viene modificato;
- prima di ogni push: `cd backend && ../venv/bin/pytest tests/test_sniper_v2_*.py tests/test_sniper_*.py -q` e `../venv/bin/flake8 agent/sniper/v2`.

| Slice | Modello · effort | Contenuto | File | Test |
|---|---|---|---|---|
| **V2-0** | Sonnet 5.5 · low | Aggiornare questo documento e la bozza JSON con le decisioni dell'utente (nessun codice) | `docs/sniper/SNIPER_V2_DESIGN.md`, `agent/protocol/sniper_protocol_v2.draft.json` | — |
| **V2-1** | Sonnet 5.5 · medium | Configurazione strict (pydantic, extra vietati, hash canonico), store proprio (WAL, rifiuta i path di Elfo, PaperBroker e v1), dati Yahoo 5m append-only con `fetched_utc` e versione (la raccolta parte subito: §0.3, profondità di Yahoo), aggregazione 5m→15m, tabella delle azioni societarie, regola dei dati mancanti (§1.4) | `agent/sniper_v2_config.json`, `agent/sniper/v2/{config,store,data}.py` | Regola della barra chiusa, append-only con revisioni, aggregazione, rifiuto dei path esterni, N1 (spia sqlite), I14 |
| **V2-2** | Sonnet 5.5 · medium | Costruttore dell'universo (§1.1, puro) + CLI `python -m agent.sniper.v2.universe build --as-of D` → CSV + manifest | `agent/sniper/v2/universe.py` | Ranking, deduplica delle classi, filtri, spareggi, determinismo su dati sintetici |
| **V2-3** | Sonnet 5.5 · **high** (nessuna revisione Opus) | Modi simmetrici (riuso di `levels.py`, `rules.py`, `outcomes.py` per import, senza modificarli) e simulatore di cella: fill causali, barriere, stop di sleeve, bilancio ordini, Rule 201, costi; pesi per intervallo e $x$, $c$. **Verifica di scala dei parametri v1** (§1.3): quota di zeri dello shock e di titoli sul pavimento dello spread per titolo; se un parametro risulta specifico del titolo, ricalibrazione per titolo sulla finestra di taratura | `agent/sniper/v2/{modes,cells}.py` | I3, I4, I8, I9, chiusura costi = $-$costi sotto $H_0$ (Monte Carlo a seed), casi di gap e ambigui |
| **V2-4** | Sonnet 5.5 · medium | Selettori $S_{vr}$ (VR robusto), S (tabella di lookup §1.6: CDF, bordi, righe, hash), R (permutazione a seed), allocazione $u_s$, aggregazione lineare dei book | `agent/sniper/v2/{selectors,books}.py` | I5, I6, I7, I13 |
| **V2-5** | Sonnet 5.5 · high | Chiamata mattutina: payload anonimo, prompt nuovo, schema chiuso a {breakout, reversion, off}, chunk da 10, finestra e scadenza, retry solo di trasporto, fallback `off`, guardia del fingerprint, endpoint da configurazione, persistenza delle scelte, evento `llm_host_change`; runner di valutazione mock | `agent/prompts/sniper_v2_morning.md`, `agent/sniper/v2/{morning,eval_morning}.py` | I1, I2, I11, I12, N3, N7; nessun import di `services.local_llm` con `--no-llm` (spia su `sys.modules`) |
| **V2-6** | Sonnet 5.5 · high (identità esatta già dimostrata nel doc, il test a $10^{-12}$ la protegge; scalare a **Opus solo** se un test d'identità fallisce senza spiegazione) | Misura: griglia con overnight, EW-BH total-return, identità a cinque termini + raffinamento ID/ON/STRUCT, $\pi_s$, R̄, SEL-S e SEL-S$_{vr}$, sedute annullate, famiglie F1–F3 e BH, riuso di `measure_v4.mean_test` e di `measure_timing_v4.decompose` | `agent/sniper/v2/measure.py` | I10 (pannelli sintetici con soluzione nota), invarianza TIMING+X alla convenzione entro $O(\#\text{fill}/J)$, R̄ = media Monte Carlo di R, regola T < 60 |
| **V2-7** | Sonnet 5.5 · high | Demone (`BlockingScheduler` proprio, filelock, job 08:15/08:35/08:40, passi da 5m a fine barra + 3 min, decisioni da 15m a :03/:18/:33/:48, chiusura 16:20, nessun job 17:15–21:00), replay offline con LLM mock e digest deterministico, ricalcolo dell'MDE sulle barre reali. **Misura dell'host del loop di regole (15:30–22:00 Roma, lun–ven; ancora NON deciso):** CPU time e RAM di picco per ogni passo da 15 minuti per 50 titoli su (a) laptop 8 GB (i5-1035G1) e (b) setup WSL2 da 12 GB. **Criterio:** si accetta un host se il tempo di passo è < 20% dell'intervallo della barra (< 3 min su 15m) al 95° percentile **e** la RAM di picco lascia ≥ 25% di margine rispetto alla memoria disponibile al processo. **Fallback:** piccolo server affittato (CPU-only, nessuna GPU: il loop di regole non usa l'LLM) | `agent/sniper/v2/{daemon,replay}.py` | N1, N2, N5, N6, replay ripetuto ⇒ digest identico; rapporto di misura (CPU, RAM, percentili) nella prova generale |
| **V2-8** | Sonnet 5.5 · medium | Report markdown + JSON (primario, famiglie, cinque termini, affidabilità, sedute annullate, MDE, regime descrittivo/inferenziale; $M_{\text{filter}}$ a parte) | `agent/sniper/v2/report.py` | Rendering, nessun NaN, etichette delle famiglie |
| **V2-9** | Sonnet 5.5 · low | Congelamento: dalla bozza a `sniper_protocol_v2.json` con hash di config, prompt, universo, tabella di lookup, taratura e moduli, più il fingerprint; `--check`; il demone rifiuta le differenze | `agent/protocol/sniper_protocol_v2.json`, `agent/sniper/v2/protocol.py` | Rifiuto di una configurazione o di un prompt modificati, `--check` |

Un'interfaccia utente non è necessaria per l'epoca: il report basta. Un'eventuale stanza `/sniper-v2` in sola lettura verrebbe dopo l'epoca.

---

## H. Domande per l'utente

| # | Domanda | Raccomandazione |
|---|---|---|
Le ex H1 (filter_sym), H2 (60 sedute), H3 (stop per sleeve), H4 (u, $K_{\min}$, parametri v1, ±1), H5 (Yahoo), H6 (payload senza P&L), H7 (macchina) e H8 (universo) sono **chiuse** dalle decisioni V2-0 (vedi Changelog). Restano aperte solo queste:

| # | Domanda / verifica ancora aperta | Raccomandazione |
|---|---|---|
| H1 | **Tabella di lookup di S (§1.6).** (a) Confermi il raggruppamento in tre assi (persistenza, evento/volatilità, regime spettrale) e le 27 righe, dato che una banda per campo non è stimabile con ~750 osservazioni? (b) Confermi che la mappa riga → modo usi il P&L di cella della **finestra di taratura passata** (la v1 usava solo quantili) con $n_{\min}=30$ e `off` altrimenti? | Sì a entrambe; molte righe saranno `off` |
| H2 | **Soglia $X$ delle sedute annullate (§1.4).** $X=10\%$ (≥ 6 titoli su 50 senza dati) è una proposta: si fissa al freeze dopo aver misurato la frazione osservata nella prova generale | 10% |
| H3 | **Host del loop di regole (15:30–22:00 Roma).** Non deciso. Si decide in V2-7 con il criterio «passo < 20% dell'intervallo di barra» misurato su laptop 8 GB e WSL2 12 GB; fallback: piccolo server affittato | Misurare, poi decidere |
| H4 | **GPU affittata dal 2026-12-18.** Passare o restare sul laptop? Se sì, quale fornitore e quale data di cambio (confine non di trading), con digest e versione identici | Restare sul laptop se la latenza della finestra mattutina regge; altrimenti passare |
| H5 | **Verifica di scala dei parametri v1 (V2-3).** Da eseguire: confermare che nessun parametro sia specifico di AAPL (vedi §1.3); se uno lo è, ricalibrazione per titolo sulla finestra di taratura | Eseguire in V2-3 |

---

## Changelog V2-0 (2026-11-05)

Solo documentazione; nessun codice, configurazione o protocollo esistente toccato.

- **Menu di L chiuso** a {breakout, reversion, off}; `filter_sym` resta book M descrittivo (§0.2, §0.3 C2, §1.3, §1.5, A.5, A.6, E).
- **S = tabella di lookup** sulle stesse feature del payload, calibrata su finestra passata e congelata con hash (§1.6, I13); il vecchio selettore a variance ratio diventa **S_vr** (descrittivo). SEL-S e SEL-S_vr confermativi in F1 (A.4, A.6).
- **Epoca:** prova generale 2026-11-30 → 12-04, freeze, 60 sedute dal 2026-12-07 al 2027-03-05; letture descrittive a 15/25/40, inferenziale a 60. Tabella MDE: riga di testa «L solo breakout/reversion», colonna T = 60 con scala 1/sqrt(T), relabel del caso «con filter» in book M-filter (B.3, C.3, D(iv)).
- **Stop per sleeve**, $u=1/\max(K,10)$, $K_{\min}=10$, parametri v1 invariati, soglia VR ±1; nuova verifica di scala dei parametri v1 (§1.3, V2-3).
- **Dati:** solo Yahoo per tutta l'epoca, IBKR/Alpaca fuori ambito; regola deterministica per i dati mancanti e sedute annullate con $X=10\%$ proposto (§1.4, D(ii), I14).
- **Payload senza P&L passati** (possibile v3) (E).
- **Host LLM** da configurazione, fingerprint indipendente dall'host, scelte persistite, cambio host come evento dichiarato (§0.3, E, N7).
- **Universo** top 50 indipendente da `universe_v2.csv`, file congelato al freeze (§1.1).
- **Slice V2-7:** misura CPU/RAM del loop di regole con criterio e fallback. **Modelli degli slice** aggiornati (G).
- **Sezione H** ridotta alle sole domande ancora aperte.