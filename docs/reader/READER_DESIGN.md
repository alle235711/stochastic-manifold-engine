# Folletto Lettore — design dello studio (notizie → rendimenti, small/mid cap USA, orizzonte giornaliero)

Data: 2026-11-06. Base: `origin/main` @ `552c361` (PR #14 inclusa).
Stato: **bozza, solo documentazione**. Nessun codice, nessuna configurazione e nessun
protocollo esistente sono stati toccati. La bozza del protocollo è
`backend/agent/protocol/reader_protocol_v1.draft.json` (`status: "draft"`, senza hash).
Scopo: solo ricerca. Tutti i book sono simulati; nessun ordine reale.

**Domanda di ricerca.** Un LLM che legge i titoli delle notizie di una small/mid cap USA
produce, *dopo* il primo prezzo eseguibile, un rendimento netto migliore del buy-and-hold
delle stesse azioni sullo stesso periodo? La risposta è un numero con il suo intervallo
di confidenza. Uno zero misurato bene è un risultato valido. Non esistono soglie di successo.

**Perché questo studio dopo undici backtest nulli.** I segnali tecnici e geometrici
provati finora (SDE, Fokker–Planck, HJB, TDA, olomorfi, Sniper v1) usano solo prezzi
passati. Questa è la prima ipotesi del repo che usa **informazione non contenuta nei
prezzi**, e ha un meccanismo documentato in letteratura: sottoreazione alle notizie con
limiti all'arbitraggio (§1.1). Il prior di un edge netto resta basso, per le ragioni
dette in §E.

---

## 0. Fonti, verifiche e convenzioni

### 0.1 Fonti lette nel repo

| Area | File |
|---|---|
| Istruzioni | `CLAUDE.md` (tutto) |
| Gemini | `backend/services/quant_agent.py` (servizio unico, `gemini-2.5-flash`, `google-generativeai`; nessun `generation_config` impostato oggi; modo `elfo_explain_stream` come precedente di "modo aggiuntivo") |
| Misura | `backend/agent/measure_v4.py` (`mean_test`, `newey_west_se`, `studentized_block_ci`, `mde`, `benjamini_hochberg`, `spearman_ic`, `T_INFERENTIAL = 60`), `backend/agent/measure_timing_v4.py` (`decompose(W, R, WBH)`, `ew_bh_weights`), `backend/agent/report_v2.py` |
| Convenzioni | `docs/agent_v2/PROTOCOL_V4_DESIGN.md`, `docs/sniper/SNIPER_V2_DESIGN.md`, `backend/agent/protocol/elfo_protocol_v4.json`, `backend/agent/protocol/sniper_protocol_v2.draft.json` |
| Calendario | `backend/agent/nyse.py` (conteggi delle sedute di questo documento: eseguito localmente) |
| Lucchetto one-shot | `backend/services/neural_operator_gp_service.py` (`eval_report.json` rifiutato se esiste) |
| LLM locale | `backend/agent/llm/Modelfile.elfo` (`FROM qwen2.5:14b`, `temperature 0`, `num_ctx 8192`) |

### 0.2 Verifiche esterne (stato al 2026-11-06)

La rete della sessione risolveva solo `arxiv.org` e il motore di ricerca; i siti dei
fornitori (`ai.google.dev`, `alpaca.markets`, `finnhub.io`, `sec.gov`, `huggingface.co`,
`wikipedia.org`, `ishares.com`, `nasdaqtrader.com`) **non erano raggiungibili** per lettura
diretta. Regola usata: un fatto è "verificato" solo se letto dal documento primario;
"da estratto" se viene dall'estratto della pagina ufficiale restituito dal motore di
ricerca (il testo della pagina non è stato letto per intero); altrimenti "**da verificare**".
Nessun limite, profondità o prezzo è stato indovinato.

| # | Fatto | Valore | Stato | Fonte |
|---|---|---|---|---|
| V1 | Paper di riferimento | Lopez-Lira & Tang, arXiv 2304.07619 v6 (28-10-2025) | verificato (abstract e HTML v6) | arxiv.org |
| V2 | Cutoff di `gemini-2.5-flash` | gennaio 2025; rilascio stabile 2025-06-17 | da estratto | pagina modello Gemini API; model card Gemini 2.5 Flash; pagina deprecazioni |
| V3 | Stato di servizio di `gemini-2.5-flash` | nota di rilascio 2026-09-18: modelli 2.5 «not deprecated», serviti «until further notice», accesso limitato a chi li ha già usati; per progetti nuovi si consigliano modelli 3.x | da estratto | changelog e deprecazioni Gemini API |
| V4 | Limiti free tier di `gemini-2.5-flash` | la pagina ufficiale non riporta numeri (rimanda ad AI Studio); i forum riportano da 20 a 250 RPD, valori in conflitto | **da verificare** (in AI Studio, sul progetto dell'utente) | rate-limits Gemini API |
| V5 | Prezzi `gemini-2.5-flash` (USD / 1M token) | standard 0,30 input testo, 2,50 output (thinking incluso); Batch 0,15 / 1,25; Batch senza free tier | da estratto | pricing Gemini API |
| V6 | Uso dei dati, servizi non pagati | input e output usati per migliorare i prodotti Google; revisori umani dopo la disconnessione dall'account; con un account di fatturazione attivo tutto l'uso diventa "Paid Service" | da estratto | Gemini API Additional Terms |
| V7 | Restrizioni per utenti nello SEE/UK/CH sui servizi non pagati | — | **da verificare** (l'utente è in Italia) | Gemini API Additional Terms |
| V8 | Cutoff di Qwen2.5 | il report tecnico (arXiv 2412.15115, v1 19-12-2024) **non dichiara** un cutoff; la data di rilascio dei pesi non è stata letta | **da verificare** (model card HF) | arxiv.org |
| V9 | Alpaca News API | dati Benzinga, storico dal 2015, stream WebSocket `wss://stream.data.alpaca.markets/v1beta1/news`; il blog di lancio (beta, ~2022) indicava 200 chiamate/min sul piano free; un forum segnala buchi 2015-02 → 2016-10 | da estratto (limiti e diritti sul piano free **da verificare**) | docs.alpaca.markets, blog Alpaca |
| V10 | Finnhub company-news | free: 1 anno di storico, 60 chiamate/min (+30/s) | da estratto | pricing e docs Finnhub |
| V11 | SEC EDGAR | ≤ 10 richieste/s per utente; User-Agent con contatti dichiarati obbligatorio; blocco temporaneo se si supera | da estratto | sec.gov (accessing EDGAR data, developer resources) |
| V12 | Rule 201 | attivazione a un calo ≥ 10% dalla chiusura precedente, per il resto della seduta e la seduta successiva | **da verificare** (dalla memoria, non letta) | — |
| V13 | Liste storiche S&P 400/600, holdings iShares IJH/IJR/IWM con data, liste Reg SHO threshold storiche | — | **da verificare** | — |
| V14 | Licenza del dizionario Loughran–McDonald | — | **da verificare** | — |
| V15 | Cutoff degli auction MOO/MOC di NYSE e Nasdaq | — | **da verificare** (§A.3 usa scadenze più prudenti) | — |

---

## 1. Ipotesi pre-registrate (Stadio 1)

### 1.1 Meccanismo

Una notizia societaria cambia il valore fondamentale atteso. Il prezzo assorbe subito una
parte dell'informazione: è la **reazione iniziale**, non negoziabile, che avviene prima
del primo prezzo eseguibile. Il resto arriva più lentamente, per tre ragioni:
- attenzione limitata degli investitori;
- costi di elaborazione del testo;
- limiti all'arbitraggio (spread, costo di prestito, capacità), più forti nelle piccole capitalizzazioni.

Questa parte lenta è il **drift**. Un LLM sopra una soglia di capacità legge il testo
meglio di un dizionario e a costo marginale quasi nullo, quindi il suo punteggio dovrebbe
prevedere il drift. Il paper di riferimento (§1.3) aggiunge tre predizioni:
- l'effetto è maggiore dove gli arbitraggisti sono più vincolati (titoli piccoli, notizie negative: lo short è più costoso);
- l'effetto decresce man mano che l'adozione degli LLM rende i prezzi più efficienti;
- l'effetto è molto sensibile ai costi.

### 1.2 Ipotesi

| Id | Ipotesi | Meccanismo | Endpoint (§A) |
|---|---|---|---|
| **H1 (primaria)** | Il punteggio dell'LLM di frontiera (Gemini) sui titoli delle notizie prevede il rendimento dal **primo prezzo eseguibile** dopo la notizia fino all'orizzonte fisso h = 1 seduta. Il book long/short netto batte l'EW-BH nel termine TIMING + COSTI | sottoreazione | **P1** |
| H2 | L'effetto è più forte nei titoli più piccoli (S&P 600 contro S&P 400) | limiti all'arbitraggio | SR1 |
| H3 | L'effetto è più forte dopo notizie negative (gamba short contro gamba long) | vincoli allo short, sottoreazione asimmetrica | SR2 |
| H4 | Soglia di capacità: Gemini > Qwen2.5-14B locale > dizionario LM ≥ controllo casuale | capacità di lettura emergente | SR3a, SR3b, SR3c |
| H5 | Drift a 2 e 5 sedute | assorbimento lento | SR4 (h = 2), SR5 (h = 5) |
| H6 | IC di Spearman giornaliero positivo a h = 1 | stessa di H1, senza vincolo di portafoglio | SR6 |

### 1.3 Riferimento: Lopez-Lira & Tang (arXiv 2304.07619 v6)

I punti seguenti sono stati letti nell'HTML della v6. L'intestazione dell'HTML riporta
«This Version: August 24, 2026», in conflitto con la data della v6 sulla pagina
dell'abstract (28-10-2025): la data della versione è quindi incerta.

- **Dati.**
  - Fonti: CRSP più titoli raccolti dal web e abbinati a RavenPack.
  - Periodo: 2021-10 → 2024-05; 159.137 osservazioni impresa-titolo-data su 4.123 imprese.
  - Filtri: relevance score = 100; si escludono i titoli "stock-gain"/"stock-loss"; deduplica per similarità OSA > 0,6 nello stesso giorno.
  - Composizione: circa 82% notizie overnight.
- **Timing.**
  - Overnight (prima delle 9:00 o dopo le 16:00): ingresso all'apertura, uscita alla chiusura dello stesso giorno. Per le notizie dopo la chiusura si entra all'apertura successiva.
  - Intraday: ingresso 15 minuti dopo la notizia. La versione negoziabile del portafoglio è close-to-close.
  - La reazione iniziale (dalla chiusura t−1 all'apertura t) **non** è negoziabile.
- **Prompt e punteggio.**
  - Modello `gpt-4-0314` a temperatura 0, un titolo per richiesta.
  - Risposta YES / NO / UNKNOWN, mappata a +1 / −1 / 0.
  - Il portafoglio aggrega per impresa-giorno; la formula di aggregazione non era visibile nel testo letto.
- **Risultati** (drift overnight, prima dei costi):
  - long–short 0,34%/giorno, Sharpe 2,97;
  - gamba short 26 bps/giorno contro long 8 bps/giorno;
  - interazione con i titoli piccoli 0,404 (t = 4,75) contro una base di 0,087;
  - modelli piccoli (GPT-1, GPT-2, BERT) con Sharpe del drift negativi.
- **Decadimento.** Sharpe 6,54 (2021Q4), 3,68 (2022), 2,33 (2023), 1,22 (2024-01 → 05).
- **Costi.** Costo round-trip fisso: con 5 bps il rendimento cumulato supera il 300%; con 10 bps supera il 100%; con 20 bps la strategia non è redditizia. Turnover circa 190%/giorno.
- **Cutoff.** Il campione inizia un mese dopo il cutoff di `gpt-4-0314` (settembre 2021). Gli autori notano che Llama-2 ha un cutoff più tardo, quindi i confronti fra famiglie di modelli possono essere sovrastimati.

**Ordini di grandezza per noi.** Con il turnover lordo 2 dei due lati, 0,34%/giorno
corrispondono a **≈ 17 bps per unità di capitale lordo** prima dei costi, con deviazione
standard ≈ 91 bps/giorno. Il decadimento del 2024 porta questo valore a **≈ 7 bps**.

### 1.4 Dove il nostro disegno differisce dal paper

| Punto | Paper | Noi | Effetto atteso |
|---|---|---|---|
| Fonte delle notizie | RavenPack + scraping, relevance = 100 | Benzinga via Alpaca, filtro di pertinenza proprio (§B.1) | più rumore per impresa; filtro meno fine |
| Modello | `gpt-4-0314` | `gemini-2.5-flash` (classe frontier del 2025, non del 2026), Qwen2.5-14B, LM, casuale | capacità diversa, non confrontabile 1:1 |
| Periodo | 2021-10 → 2024-05 | sviluppo 2025-07 → 2025-12, holdout 2026-01 → 2026-10, live da 2026-12-18 | adozione degli LLM molto più alta: la previsione di H1 è più debole (decadimento) |
| Universo | tutto CRSP (codici 10/11) | S&P 400 ∪ S&P 600, filtri di prezzo, liquidità e spread | meno titoli microcap, dove il paper trova più effetto |
| Notizie intraday | ingresso dopo 15 minuti | ingresso all'**asta di chiusura** dello stesso giorno (§A.3) | si perde il tratto 15' → chiusura (Tab. 3 del paper: coefficiente 0,189) |
| Notizie 9:00–9:30 | regola non visibile nel testo letto | asta di chiusura | prudente |
| Costi | round-trip fisso 5/10/20 bps, nessuno spread (aste) | metà spread per titolo + commissione + prestito; Rule 201 (§C) | più severi |
| Chiamate | un titolo per richiesta | lotti di 25 titoli per richiesta, con test di concordanza (§D.1) | possibile contaminazione nel lotto, misurata |
| Inferenza | regressioni a effetti fissi, errori doppiamente clusterizzati; Sharpe di portafoglio | serie di sedute del book, HAC + bootstrap, MDE, BH, DSR (§A.6) | più prudente |
| Benchmark | long–short contro zero | **TIMING + COSTI contro EW-BH** (definizione di edge dell'utente) | stessa grandezza, al netto di esposizione e selezione statiche (§A.5) |
| Epoca live | assente | Stadio 3 pre-registrato | — |
| Ticker | nome dell'impresa nel prompt | ticker e nome nel prompt; protezione dalla memorizzazione solo tramite il cutoff (§2.1) | uguale |

---

## A. Stimandi

Notazione:
- $d$ indica le sedute NYSE (calendario `agent.nyse`, mezze giornate comprese);
- $i$ indica i titoli dell'universo $U_m$ del mese $m$ (§B.3);
- $j$ indica i titoli di notizia, con istante di pubblicazione $t_j$ (UTC, convertito in America/New_York) e istante di ricezione $t^{rx}_j$;
- $\mathcal A = \{\text{OPEN}(d), \text{CLOSE}(d)\}_d$ è l'insieme delle aste, ordinate nel tempo.

### A.1 Punteggio

**Per titolo di notizia.** Lo scorer $k$ restituisce $y_{j,k}\in\{\text{YES},\text{NO},\text{UNKNOWN}\}$ e
$s_{j,k}=\mathbb 1[\text{YES}]-\mathbb 1[\text{NO}]\in\{-1,0,+1\}$. Una risposta non valida o mancante vale 0 e viene contata.

**Per titolo-asta** (l'aggregato "per stock-day"). Sia $J_{i,a}$ l'insieme dei titoli di notizia, dopo filtri e deduplica (§B.1), sul ticker $i$ e assegnati all'asta $a$ dalla mappa di timing (§A.3). Il punteggio aggregato è

$$
S_{i,a,k}=\frac{1}{|J_{i,a}|}\sum_{j\in J_{i,a}} s_{j,k}\in[-1,1],\qquad \text{segnale } \sigma_{i,a,k}=\operatorname{sgn}(S_{i,a,k})\in\{-1,0,+1\}.
$$

Usiamo la media perché la formula del paper non è nota (§1.3). È una scelta dichiarata; la somma è una variante esplorativa (E7).

### A.2 Regola di trading

- **Coorte $c=(a,k,h)$.** È l'insieme dei titoli con $\sigma\neq 0$ assegnati all'asta $a$.
  - $L_c$ è la gamba lunga ($\sigma=+1$), $S_c$ la gamba corta ($\sigma=-1$).
  - Il fill avviene al prezzo d'asta $a$ ± metà spread.
- **Uscita.** All'asta di chiusura della $h$-esima seduta intera tenuta:
  - $\text{OPEN}(d)\to\text{CLOSE}(d+h-1)$;
  - $\text{CLOSE}(d)\to\text{CLOSE}(d+h)$.
  - Nessun ribilanciamento durante la detenzione.
- **Capitale.** Il book ha capitale 1. Ogni coorte riceve all'ingresso il capitale $1/m_h$, dove $m_h=2h$ è il numero di coorti che possono essere vive insieme (una di apertura e una di chiusura per ognuna delle $h$ sedute).
  - Dentro la coorte: gamba lunga $\tfrac{1}{2m_h}$ e gamba corta $\tfrac{1}{2m_h}$, equipesate dentro ciascuna gamba.
  - Se una gamba è vuota, il suo capitale resta in cassa con rendimento 0 (dichiarato; esposizione netta non nulla quel giorno).
  - Il **cap di partecipazione** (§C.3) può ridurre una posizione; l'eccesso resta in cassa.
- **Vincoli sugli short.** Nessun nuovo short sotto Rule 201 (§C.4) né sui titoli esclusi dallo short (§C.4).
- **Varianti dichiarate** (sensibilità, esplorative): solo long (E1); prestito al 10% annuo (E2).

La costruzione a coorti (alla Jegadeesh–Titman) produce una **serie giornaliera non sovrapposta** di rendimenti del book anche per h > 1. Così l'HAC standard di `measure_v4` resta corretto senza il lag $h-1$ delle serie sovrapposte.

### A.3 Convenzione di timing: dal timestamp al primo prezzo eseguibile

Ogni asta $a$ ha una **scadenza di decisione** $D(a)$, ora di New York:

| Asta | Scadenza $D(a)$ | Motivo |
|---|---|---|
| $\text{OPEN}(d)$ | 09:00 di $d$ | stessa soglia del paper; lascia 30 minuti per punteggio e ordine (le scadenze MOO reali sono **da verificare**, V15, e sono più tarde) |
| $\text{CLOSE}(d)$ | 15:30 di $d$; 12:30 nelle mezze giornate | 20 minuti prima delle scadenze MOC usuali (da verificare); prudente |

Sia $\delta$ la latenza di decisione (scaricare, punteggiare, decidere). Valore base: **$\delta=5$ min**; sensibilità a 15 min (E3).
Un titolo di notizia con istante effettivo $\tilde t_j$ è assegnato alla **prima asta $a$ con $D(a)\ge \tilde t_j+\delta$**:

$$
a(j)=\min\{a\in\mathcal A:\ D(a)\ge \tilde t_j+\delta\}.
$$

L'istante effettivo è:
- in **Stadio 2** (storico), $\tilde t_j=t_j$, l'istante di pubblicazione della fonte (§B.1);
- in **Stadio 3** (live), $\tilde t_j=\max(t_j, t^{rx}_j)$: conta quando la notizia **è arrivata da noi**.

Casi:

| Caso | Istante (NY) | Asta | Paper |
|---|---|---|---|
| Pre-apertura | seduta $d$, prima di 08:55 | OPEN($d$) | uguale (soglia 9:00) |
| Fra le 08:55 e le 09:30 | seduta $d$ | CLOSE($d$) | regola non visibile |
| Intraday | 09:30 → 15:25 | CLOSE($d$) | ingresso a +15 minuti |
| Fine seduta | 15:25 → 16:00 | OPEN($d+1$) | intraday, +15 minuti |
| Dopo la chiusura, notte, weekend, festivi | — | OPEN della seduta successiva | uguale |

I fill avvengono **solo** ai prezzi d'asta, cioè ai confini degli intervalli della griglia di §A.5. Per costruzione il termine ESECUZIONE di `measure_timing_v4` è quindi identicamente nullo (§A.5).

La reazione iniziale (fino all'asta) non è mai attribuita al book. Questo è il punto critico se si riusa `measure_timing_v4` così com'è, si veda §A.5 nota (iii).

**Prezzi d'asta.** L'Open e il Close giornalieri della sorgente di prezzo (§B.2) sono usati come prezzi d'asta. Il fatto che l'Open della sorgente sia il prezzo dell'asta d'apertura ufficiale e non il primo scambio è **da verificare** per la sorgente scelta. La differenza è dichiarata come limite.

### A.4 IC giornaliero

Per ogni seduta $d$ si considera la sezione trasversale $\{(i,a): a\in\{\text{OPEN}(d),\text{CLOSE}(d)\},\ |J_{i,a}|>0\}$ con il rendimento di detenzione $R^{(h)}_{i,a}$ dall'asta d'ingresso all'uscita. Si calcola

$$
IC_{d,k}=\rho_{\text{Spearman}}\big(S_{i,a,k},\,R^{(h)}_{i,a}\big)
$$

con `measure_v4.spearman_ic`. La seduta viene saltata se la sezione ha meno di `MIN_CROSS_SECTION = 10` titoli; le sedute saltate si riportano. I pareggi sono molti (punteggi ternari): il ρ di Spearman con ranghi medi è dichiarato.

### A.5 Rendimento netto e scomposizione contro l'EW-BH (definizione di edge dell'utente)

**Griglia a due intervalli per seduta:**
- $\text{ON}(d)$ = [CLOSE($d-1$), OPEN($d$)];
- $\text{ID}(d)$ = [OPEN($d$), CLOSE($d$)].

Indice d'intervallo $\ell=1,\dots,2T$. Il rendimento del titolo è total-return, con lo split e il dividendo applicati **solo** su ON (stessa formula di `SNIPER_V2_DESIGN.md` §1.2):

$$
r_{i,\text{ON}(d)}=\frac{\kappa_{i,d}\,O_{i,d}+D_{i,d}}{C_{i,d-1}}-1,\qquad r_{i,\text{ID}(d)}=\frac{C_{i,d}}{O_{i,d}}-1 .
$$

**Pesi del book.** $w_{i\ell}=q_{i\ell}P_{i,\ell^-}/V_{\ell^-}$, con:
- $q$ = quantità **dopo** i fill all'inizio dell'intervallo;
- $P_{\ell^-}$ = prezzo d'inizio intervallo, che coincide con il prezzo d'asta;
- $V$ = NAV.

Sono i "pesi post-fill valutati al prezzo precedente" di `measure_timing_v4`, applicati alla griglia a intervalli.

**EW-BH.** $1/N_m$ su $U_m$ alla prima seduta del mese; deriva senza ribilanciamento dentro il mese; viene ricostituito a $1/N_{m+1}$ al cambio di mese, con costi di ricostituzione **non** addebitati, dichiarato. I pesi $W^{BH}$ si passano espliciti a `decompose(W, R, WBH)`. I titoli fuori universo hanno $w=w^{BH}=0$; l'identità è algebrica e vale su qualunque pannello.

**Identità** (riuso di `measure_timing_v4.decompose` senza modifiche). Con $a=w-w^{BH}$:

$$
\sum_\ell\sum_i a_{i\ell}r_{i\ell}=\text{ESPOSIZIONE}+\text{SELEZIONE}+\text{TIMING},\qquad
\sum_\ell (R^{\text{net}}_{\ell}-R^{BH}_\ell)=\text{ESPOSIZIONE}+\text{SELEZIONE}+\text{TIMING}+\underbrace{\text{ESECUZIONE}}_{\equiv 0}+\text{COSTI}.
$$

**Serie per seduta:**

$$
\nu_{d,k}=\sum_{\ell\in\{\text{ON}(d),\text{ID}(d)\}}\tau_\ell+\kappa_d,\qquad \tau_\ell=\sum_i(a_{i\ell}-\bar a_i)\,r_{i\ell},
$$

dove $\kappa_d\le 0$ raccoglie i costi della seduta (metà spread dei fill, commissioni, prestito), in frazione del NAV.

Note.
1. **Perché TIMING + COSTI misura l'edge.** Scomponendo, $\tau_\ell=\sum_i(w_{i\ell}-\bar w_i)r_{i\ell}-\sum_i(w^{BH}_{i\ell}-\bar w^{BH}_i)r_{i\ell}$.
   - Il primo addendo è il rendimento lordo del book meno quello del suo portafoglio medio statico. Poiché un titolo ha notizie in pochi giorni, $\bar w_i\approx 0$.
   - Il secondo addendo è la deriva e la ricostituzione dell'EW-BH: rumore piccolo, non legato alle notizie.
   - ESPOSIZIONE (il premio di mercato rinunciato tenendo poco capitale netto investito) e SELEZIONE (inclinazioni statiche) non sono edge da notizie e restano descrittive.
2. **$\bar a_i$ è una media sul campione intero** (distorsione $O(1/T)$, la stessa cautela di `measure_timing_v4`). Il demeaning si fa sulla finestra di valutazione: sviluppo, holdout o epoca live, mai su finestre mescolate.
3. **Trappola evitata.** `measure_timing_v4` usa rendimenti close-to-close su griglia giornaliera con fill all'apertura. Applicato a questa strategia attribuirebbe a TIMING il movimento chiusura → apertura dei titoli comprati all'OPEN, cioè la reazione iniziale **non negoziabile** (93% di hit rate nel paper), e lo toglierebbe solo in ESECUZIONE. Con la griglia a due intervalli e i fill solo alle aste, ESECUZIONE ≡ 0 e TIMING contiene solo rendimenti successivi al fill. Il test I8 lo verifica.
4. **Rendimento netto long–short (descrittivo, confrontabile con il paper):** $\text{LS}^{\text{net}}_{c}=\overline{R}_{L_c}-\overline{R}_{S_c}-\text{costi}$ per coorte.

### A.6 Endpoint, famiglie, regole

**Endpoint primario (uno solo).**

> **P1** = media per seduta di $\nu_{d,\text{Gemini}}$, a h = 1, al netto dei costi, book a coorti, contro l'EW-BH. Stimata con `measure_v4.mean_test`:
> - SE HAC Newey–West (lag $\lfloor 4(T/100)^{2/9}\rfloor$);
> - IC bootstrap studentizzato a blocchi circolari (B = 2000, seed **20261218**, 95%);
> - $t$ e $p$ a due code;
> - $T$ e MDE = $(z_{0,975}+z_{0,80})\,\mathrm{SE}_{\text{HAC}}$.

Si stima nell'**holdout** (Stadio 2) e nell'**epoca live** (Stadio 3), mai aggregando le due finestre.

**Famiglia secondaria SR** (BH, q = 0,10, p a due code, etichette pre-registrate):

| Id | Stimando (serie per seduta, media con `mean_test`) | Etichetta |
|---|---|---|
| SR1 | $\nu^{600}_d-\nu^{400}_d$: book separati sui membri S&P 600 e S&P 400 (stessa regola, capitale 1 ciascuno) | confermativa |
| SR2 | $\big[-(\bar r_{S,d}-\bar r_{U,d})\big]-\big[\bar r_{L,d}-\bar r_{U,d}\big]$: contributo netto della gamba short meno quello della gamba long, ciascuno in eccesso sul rendimento EW dell'universo nello stesso intervallo | confermativa |
| SR3a | $\nu_{d,\text{Gemini}}-\nu_{d,\text{Qwen}}$ | confermativa |
| SR3b | $\nu_{d,\text{Qwen}}-\nu_{d,\text{LM}}$ | confermativa |
| SR3c | $\nu_{d,\text{LM}}-\nu_{d,\text{rand}}$ | confermativa |
| SR4 | $\nu_{d,\text{Gemini}}$ a h = 2 | confermativa |
| SR5 | $\nu_{d,\text{Gemini}}$ a h = 5 | confermativa |
| SR6 | $IC_{d,\text{Gemini}}$ a h = 1 | confermativa |

**Esplorativi** (nessuna BH, solo stime con SE; etichettati):

| Id | Stimando |
|---|---|
| E1 | Variante solo long, contro l'EW-BH |
| E2 | Costi: spread × 2; prestito al 10% annuo |
| E3 | Latenza δ = 15 minuti; scadenze delle aste spostate di ±30 minuti |
| E4 | Coorte OPEN contro coorte CLOSE (notizie overnight contro intraday) |
| E5 | Baseline "reazione": segno della reazione iniziale non negoziabile ($r_{\text{ON}}$ per la coorte OPEN; rendimento OPEN → 15:30 per la coorte CLOSE) al posto di $\sigma$; confronto appaiato con Gemini |
| E6 | Concordanza dei punteggi a lotti contro singoli (§D.1) |
| E7 | Aggregazione per somma invece che per media |
| E8 | Decadimento: P1 per trimestre (descrittivo) |
| E9 | Termini ESPOSIZIONE, SELEZIONE e la tabella per titolo di `measure_timing_v4` |
| E10 | Eventi di versione del modello Gemini (§D.5) |
| E11 | Hit rate della reazione iniziale (stessa misura del paper, non negoziabile) |

**Confronti appaiati con le baseline.** Sono le differenze per seduta SR3a–c ed E5, sullo **stesso** universo, le stesse aste e la stessa regola; cambia solo $\sigma$. Le serie appaiate eliminano il rumore comune di mercato.

**Regole.**
- Nessun pass/fail del progetto; si stampano sempre stima, SE, IC, $T$ e MDE.
- Con $T<60$ il report è descrittivo (regola di casa `T_INFERENTIAL`): nessun flag di scoperta.
- Nessuna interruzione né modifica di un'epoca sulla base di risultati intermedi.
- La regola di instradamento fra Stadio 2 e Stadio 3 (§2.4) **non** è un verdetto sull'edge.

---

## 2. Il funnel a tre stadi

### 2.1 Stadio 1 — pre-registrazione

Questo documento e la bozza JSON fissano:
- ipotesi, meccanismi ed endpoint (§1, §A);
- la mappa di timing e la regola di trading (§A.2–A.3);
- universo e costi (§B, §C);
- scorer e prompt (§D);
- finestre (§2.2).

Prima di ogni misura su dati di rendimento si congela lo **stato "stage2"** della bozza:
- hash del documento e del JSON;
- l'evento viene registrato nel registro dei trial (§2.3).

### 2.2 Stadio 2 — test storico dopo il cutoff

**Finestra sicura.** Inizia dopo il più tardo fra il cutoff dichiarato e il rilascio stabile di ogni scorer (un modello non può conoscere fatti successivi al proprio snapshot):

| Scorer | Cutoff dichiarato | Rilascio | Inizio sicuro proposto |
|---|---|---|---|
| `gemini-2.5-flash` | 2025-01 (V2, da estratto) | 2025-06-17 | **2025-07-01** |
| `elfo-qwen2.5-14b` (base `qwen2.5:14b`) | non dichiarato (V8) | da verificare | ≤ 2025-07-01 se il rilascio è anteriore (da verificare in R3) |
| Loughran–McDonald, casuale | — | — | — |

La finestra comune parte quindi il **2025-07-01**: un cutoff più tardo di Gemini (aggiornamenti silenziosi dello snapshot) è un rischio dichiarato, mitigato dal margine di 5 mesi fra cutoff dichiarato e rilascio e dal test di E8, che cerca un decadimento anomalo all'inizio del campione, come la nota del paper su GPT-4.

**Partizione** (sedute contate con `agent.nyse`):

| Finestra | Date | Sedute | Uso |
|---|---|---|---|
| Sviluppo | 2025-07-01 → 2025-12-31 | **128** | ingegneria, scelta della configurazione, ogni valutazione nel registro dei trial |
| Holdout | 2026-01-02 → 2026-10-30 | **209** | aperto **una volta**, con il lucchetto |
| Quarantena | 2026-11-02 → 2026-12-17 | 33 | solo archivio live, misure di latenza e prova generale; nessuna statistica di rendimento |
| Epoca live | dal 2026-12-18 | T = 20 / 60 / 120 → 2027-01-19 / 2027-03-17 / 2027-06-11 | Stadio 3 |

**Confini.**
- Una posizione di sviluppo deve uscire entro il 2025-12-31.
- Una posizione di holdout deve entrare dal 2026-01-02 in poi.
- Nessun rendimento è condiviso fra le due finestre.

L'holdout è più lungo dello sviluppo perché lo spazio delle configurazioni è piccolo e pre-registrato, mentre la potenza serve nell'holdout (§E).

**Il punteggio non è misura.** Gli scorer possono punteggiare i titoli dell'holdout prima dell'apertura del lucchetto: il punteggio non usa prezzi. Il lucchetto blocca solo l'unione con i rendimenti.

### 2.3 Registro dei trial e lucchetto dell'holdout (riusabili fra studi)

**Registro** (`backend/research/trial_registry.py`, SQLite WAL, `data/research/trials.db`). Tabelle:

- `trials`. Colonne:
  - `seq`, `study_id`, `ts_utc`;
  - `config_canonical` (JSON canonico) e `config_sha256`;
  - `window` (`dev` | `holdout` | `live`), `unit` (`nyse_session` | `utc_day` | …);
  - `code_commit`, `data_manifest_sha256`;
  - `stats` (stima, SE, T, SR per unità, asimmetria, curtosi);
  - `prev_hash`, `row_hash` = sha256(`prev_hash` ‖ riga canonica).
- `trial_series`: la serie per unità di ogni trial, con hash, necessaria per $V[\widehat{SR}]$ e per le correlazioni fra trial.
- `events`: freeze, apertura dell'holdout, eventi del modello.

Regole:
- trigger SQLite che abortiscono ogni `UPDATE` e ogni `DELETE`;
- verifica della catena di hash;
- l'harness **non restituisce** una statistica su dati di rendimento senza aver prima scritto la riga del trial (la funzione di valutazione riceve il registro come argomento obbligatorio).

**Che cosa è un trial.** Ogni valutazione di una statistica che dipende dai rendimenti, su dati di sviluppo, per una configurazione canonica distinta: scorer, hash del prompt, filtri, scadenze, δ, h, modello di costo, regola d'universo. Ripetere la stessa configurazione non aggiunge trial, ma la ripetizione si registra.

**Correzione per il numero di trial (Bailey & López de Prado, *The Deflated Sharpe Ratio*, 2014).** Sia $\widehat{SR}$ lo Sharpe per seduta del trial selezionato su $T$ sedute, con asimmetria $\hat\gamma_3$ e curtosi $\hat\gamma_4$ (non in eccesso), $N$ il numero di trial e $V$ la varianza degli $\widehat{SR}$ fra i trial:

$$
\widehat{SR}_0=\sqrt{V}\Big[(1-\gamma)\,\Phi^{-1}\!\big(1-\tfrac1N\big)+\gamma\,\Phi^{-1}\!\big(1-\tfrac{1}{N e}\big)\Big],\qquad
\mathrm{DSR}=\Phi\!\left(\frac{(\widehat{SR}-\widehat{SR}_0)\sqrt{T-1}}{\sqrt{1-\hat\gamma_3\widehat{SR}+\frac{\hat\gamma_4-1}{4}\widehat{SR}^2}}\right),
$$

con $\gamma\approx0{,}5772$ (costante di Eulero–Mascheroni).

- $N$ = numero grezzo di trial (scelta prudente).
- Come sensibilità si usa $N_{\text{eff}}$ da un clustering gerarchico delle serie dei trial (distanza $\sqrt{(1-\rho)/2}$, soglia pre-registrata 0,5).

Si riporta:
- il DSR del trial selezionato in sviluppo;
- nell'holdout, lo SR della configurazione pre-registrata con il test semplice (è valutata una sola volta) **e** il DSR con il numero di trial di sviluppo, come lettura prudente.

Le famiglie di endpoint hanno la loro correzione BH (q = 0,10).

**Lucchetto** (`backend/research/holdout_lock.py`, sul modello di `eval_report.json` di nogp):
1. Ogni funzione che unisce punteggi e rendimenti riceve la finestra e solleva `HoldoutLockedError` se interseca l'holdout e il lucchetto è chiuso. Il controllo riguarda il calcolo dei rendimenti futuri, non la lettura dei prezzi: i filtri d'universo usano solo dati passati.
2. `python -m research.holdout_lock open --study reader` richiede:
   - lo stato "stage2" congelato, con gli hash nel registro;
   - la lista delle configurazioni da valutare (hash), cioè la primaria e le baseline.

   Scrive `holdout_report.json` **una volta** e registra l'evento; si rifiuta se il file o l'evento esistono già.
3. L'hash di `holdout_report.json` viene committato in `docs/reader/HOLDOUT_RECEIPT.md`. Cancellare il file è possibile, ma rilevabile (catena del registro + git).

Il lucchetto è meccanico, non crittografico: protegge dagli errori, non da un aggiramento deliberato. È un limite dichiarato.

**Riuso (studio 2, microstruttura crypto).** `research/` non conosce le notizie:
- unità di tempo astratta (`unit`: sessione NYSE o giorno UTC 24/7);
- `study_id`;
- serie per unità;
- adattatore del pannello a intervalli per `decompose(W, R, WBH)`;
- `mean_test` e `benjamini_hochberg` importati da `agent.measure_v4` senza modifiche.

### 2.4 Dallo Stadio 2 allo Stadio 3

- **Prima dell'apertura** si congela una sola configurazione primaria (Gemini, h = 1, regola §A.2) più le baseline in ombra (Qwen, LM, casuale). La configurazione nasce dal paper ed è già fissata qui; lo sviluppo serve a correggere errori di ingegneria e a stimare le varianze. Ogni deviazione è un trial registrato.
- **Regola d'instradamento proposta** (pre-registrata, non un verdetto). La configurazione primaria va in Stadio 3 se la **stima puntuale** di P1 nell'holdout è > 0. Altrimenti lo Stadio 3 non parte e si riporta "edge = 0 ± X" (domanda J6).
- Nessuna configurazione nuova, scelta guardando l'holdout, entra nello Stadio 3.

### 2.5 Stadio 3 — epoca live in carta

Si applicano le convenzioni di Elfo v4:
- file di protocollo `reader_protocol_v1.json` congelato con gli hash (§F, I9–I13);
- $T$ e MDE stampati sempre;
- `T < 60` ⇒ descrittivo;
- nessuno stop né modifica sui risultati intermedi;
- un evento di versione del modello è registrato, non corretto.

Book in carta: primario Gemini, ombre Qwen, LM, casuale, solo-long. Nessun ordine reale.

---

## B. Dati

### B.1 Notizie

| Fonte | Profondità dopo il cutoff | Timestamp | Pubblicazione / ingestione | Deduplica e ticker | Licenza | Ruolo |
|---|---|---|---|---|---|---|
| **Alpaca News API (Benzinga)** | storico dal 2015 (V9): copre tutto 2025-07 → oggi | `created_at`, `updated_at` (formato e fuso **da verificare**; atteso UTC) | `created_at` = pubblicazione Benzinga; per i comunicati ripresi da newswire può essere **più tardi** dell'originale, quindi prudente; un backfill con `created_at` anteriore alla reale disponibilità è possibile ed è misurato in quarantena (§B.4) | `symbols` della voce; `id` stabile; revisioni via `updated_at` | uso del piano free, diritti di ricerca personale e **invio dei titoli a Google** da verificare (J3) | **primaria** (stessa fonte nello storico e nel live) |
| SEC EDGAR 8-K | completa | `acceptanceDateTime` (data e ora di accettazione) — il campo nei JSON di `data.sec.gov` è **da verificare** | l'accettazione è un orologio ufficiale indipendente | per CIK ↔ ticker (mappa SEC da verificare) | pubblico; ≤ 10 req/s; User-Agent con contatti dichiarati (V11) | **controllo incrociato** dei timestamp |
| Finnhub company-news | free: 1 anno (V10), cioè solo da 2025-11 se scaricato oggi | `datetime` unix (da verificare) | aggregatore: semantica dell'istante sconosciuta | `related` (da verificare) | da verificare | scartata come primaria: profondità insufficiente per lo sviluppo |
| RSS dei newswire (GlobeNewswire, PR Newswire, Business Wire) | **nessuno storico** | preciso al minuto (da verificare) | è l'originale | mappatura dei ticker da costruire | per feed | solo live: non permette lo Stadio 2 |
| GDELT | lunga | aggiornamento a 15 minuti (da verificare) | ingestione | **nessuna mappatura ai ticker** | aperto | scartata: copertura delle small cap e mappatura inadeguate |

**Raccomandazione.**
- **Primaria: Alpaca News (Benzinga).** È l'unica candidata che dà, con la stessa semantica, storico dopo il cutoff, stream live e ticker già mappati, quindi lo Stadio 2 e lo Stadio 3 misurano la stessa cosa.
- **Controllo incrociato: EDGAR 8-K.** Per ogni 8-K di un titolo dell'universo si cerca la voce Benzinga corrispondente in ±24 h e si riporta la distribuzione di $t_j-t^{\text{acc}}$: misura il ritardo e scopre timestamp impossibili ($t_j\ll t^{\text{acc}}$ per un comunicato che cita il deposito).
- Lo User-Agent di EDGAR è un valore di configurazione `edgar.user_agent`, `null` nel repo: il loader si rifiuta di partire finché l'utente non lo imposta. Nessun indirizzo è scritto nel codice.

**Archivio grezzo** (`data/reader/news_raw.db`, append-only). Per ogni voce:
- `source`, `source_id`, `created_at`, `updated_at`, `received_utc`;
- `historical` (0/1), `symbols`, `headline`, `summary`;
- JSON grezzo e `sha256`.

Le revisioni sono righe nuove. La prima versione ricevuta è quella usata per le decisioni live.

**Filtri pre-registrati** (versionati, con hash):
1. **Pertinenza.**
   - Si tengono le voci con al più 3 simboli totali: le voci con molti simboli sono rassegne di mercato (soglia proposta).
   - Si scartano i canali di Benzinga che sono rassegne. L'elenco dei canali è da costruire in R2 sui dati di sviluppo; è un trial registrato.
2. **Nessun movimento di prezzo nel testo.** Il paper escludeva "stock-gain/stock-loss". Un'espressione regolare congelata esclude i titoli che descrivono il movimento del titolo: *shares … higher/lower/up/down*, *jumps, falls, surges, plunges, rallies, slides, soars, tumbles, gaps*, *52-week*, *movers*, *trading halted*. La quota esclusa si riporta. La perdita residua (movimento descritto con altre parole) è un **limite dichiarato** (invariante I4).
3. **Deduplica.** Stesso ticker e stessa asta, similarità OSA normalizzata > 0,6 (come il paper): si tiene la voce più antica.

**Volume atteso** (stima da misurare in R1–R2, non un fatto).
- Il paper ha circa 197 impresa-giorno al giorno su circa 4.100 imprese (105.742 + 26.109 osservazioni su circa 670 sedute), cioè circa il 4,8% delle imprese per giorno.
- Le small/mid cap hanno copertura minore. Per circa 900 titoli si pianificano **20–60 titolo-asta con notizie per seduta** e **100–400 titoli di notizia grezzi per seduta** prima dei filtri.
- Il primo numero determina la dimensione delle gambe e la varianza (§E).

### B.2 Prezzi

- **Una sola sorgente** per tutto lo studio (storico, quarantena, live), scelta in R2 prima di qualunque trial:
  - **candidata preferita:** barre giornaliere SIP di Alpaca (stesso account delle notizie). Dipende da due verifiche: (a) che il piano free dia lo storico SIP oltre il ritardo di 15 minuti; (b) che i **titoli delistati** siano presenti;
  - **alternativa:** yfinance (`auto_adjust=False`, azioni societarie da `actions`), la sorgente di casa, senza delistati.
- **OHLCV giornaliero con Open.** Le barre **non aggiustate** più una tabella propria di split e dividendi; gli aggiustamenti si applicano solo all'intervallo ON (§A.5). Una ri-aggiustatura retroattiva della sorgente non tocca i dati già archiviati.
- **Distorsione da sopravvivenza.** yfinance non ha i delistati. Nel periodo 2025-07 → 2026-10 i membri S&P 400/600 usciti per fusione o delisting sono quasi tutti target di acquisizione.
  - **Mitigazione:** universo point-in-time (§B.3) e la sorgente con delistati se R2 la conferma.
  - **Limite dichiarato:** quota $\phi$ degli impresa-asta con notizie che cadono su titoli senza prezzi, riportata per finestra; una posizione aperta su un titolo che smette di quotare si chiude all'ultimo Close disponibile, con flag.
  - **Effetto atteso piccolo:** dopo l'annuncio di un'acquisizione il prezzo si ancora al prezzo dell'offerta (drift ≈ 0), ma l'annuncio stesso è una notizia fortemente positiva che il book comprerebbe. La direzione della distorsione non è nota a priori; si dichiara $\phi$ e non si corregge.

### B.3 Universo

- **Pool:** S&P MidCap 400 ∪ S&P SmallCap 600, al più 1.000 titoli, **point-in-time al primo giorno di ogni mese** (appartenenza alla chiusura del mese precedente).
  - **Ricostruzione proposta:** liste correnti + cronologia dei cambi (pagine "selected changes", **da verificare** in completezza) controllate con le holdings iShares IJH/IJR a più date, se scaricabili con data (V13).
  - **Alternativa:** Russell 2000 (holdings IWM), con le stesse verifiche (J11).
  - Lo snapshot mensile si salva con hash.
- **Filtri,** calcolati sulle sedute ≤ $d-1$, mai sul futuro:
  - Close precedente ≥ 5 USD;
  - dollar volume mediano a 20 sedute ≥ **5 mln USD** (proposto; fissa la capacità, §C.3);
  - metà spread Abdi–Ranaldo mediana a 20 sedute ≤ **25 bps** (proposto; cap di spread);
  - ≥ 60 sedute di storia.
- **Dimensione:** ≤ 1.000; dopo i filtri, **da misurare** in R2 (ordine atteso 700–950: stima, non un fatto).
- **Ruolo dell'appartenenza all'indice:** distingue i sottoinsiemi di SR1 (S&P 600 = "più piccoli").

### B.4 Quarantena e latenza

Dal giorno in cui R1 è attivo fino al 2026-12-17 l'archivio live registra $t^{rx}$. Sulle stesse voci si confrontano:
- il ritardo $t^{rx}-t_j$ (distribuzione per ora del giorno);
- la stabilità di `created_at` fra REST e stream;
- le revisioni.

Se il ritardo mediano supera $\delta$, la $\delta$ dello Stadio 2 viene alzata **prima** dell'apertura del lucchetto (trial registrato).

---

## C. Costi e capacità

### C.1 Metà spread per titolo

Si usa **Abdi–Ranaldo (2017)** su dati giornalieri, con $c_t=\ln C_t$ e $\eta_t=\tfrac12(\ln H_t+\ln L_t)$:

$$
\hat s^2_i=\max\Big\{0,\ 4\,\widehat{\mathrm{E}}\big[(c_t-\eta_t)(c_t-\eta_{t+1})\big]\Big\},\qquad h_i=\tfrac12\hat s_i ,
$$

- stima su una finestra mobile di 21 coppie con $t+1\le d-1$;
- pavimento di 2 bps (proposto);
- **Corwin–Schultz (2012)** come controllo incrociato.

Le aste hanno prezzo unico, e il paper non addebita spread. Noi addebitiamo comunque $h_i$ a ogni fill: è una scelta prudente e dichiarata.

### C.2 Commissione e prestito

- **Commissione:** 0,0035 USD per azione, ipotesi IBKR Pro tiered **da verificare**; si registra anche in bps per fill.
- **Prestito sugli short:** non esistono dati gratuiti storici di costo di prestito.
  - Base: **3% annuo** su tutti gli short, maturato per giorno di calendario /360.
  - Sensibilità: 10% annuo (E2) e variante solo long (E1).
- **Esclusione dallo short** dei titoli sulle liste Reg SHO threshold di NYSE/Nasdaq della seduta precedente, se lo storico è scaricabile (V13); altrimenti nessuna esclusione, dichiarato.

### C.3 Partecipazione e dimensione del book

**Cap:** il nozionale per posizione è ≤ 1% del dollar volume mediano a 20 sedute.

Il caso vincolante è una gamba con un solo titolo: nozionale $K/(2m_h)$. Il cap è garantito per **ogni** titolo ammesso se

$$
\frac{K}{2m_h}\le 0{,}01\cdot \text{DV}_{\text{floor}}\quad\Longrightarrow\quad K_h=2m_h\cdot 0{,}01\cdot 5\ \text{mln}=4h\cdot 50.000\ \text{USD}.
$$

| h | $m_h$ | Capitale del book $K_h$ |
|---|---|---|
| 1 | 2 | **200.000 USD** |
| 2 | 4 | 400.000 USD |
| 5 | 10 | 1.000.000 USD |

Quindi **non** 1 mln per l'endpoint primario: a h = 1, 1 mln romperebbe il cap nei giorni con gambe di un solo titolo. Con il pavimento a 10 mln i capitali raddoppiano (J7).

I rendimenti in frazione di $K$ sono indipendenti da $K$ sotto il modello di costo proporzionale. La commissione per azione è quasi proporzionale. L'impatto di mercato sotto l'1% dell'ADV è **ignorato**: è un'ipotesi dichiarata.

### C.4 Rule 201 (simulata, prudente)

Fino alla verifica di V12 si usa la regola letta: attivazione a $L\le 0{,}9\,C_{d-1}$, per il resto della seduta e la seduta successiva.
- **Coorte OPEN($d$):** niente short se la restrizione è attiva su $d$ per un'attivazione di $d-1$ ($L_{d-1}\le0{,}9C_{d-2}$).
- **Coorte CLOSE($d$):** niente short se $L_d\le0{,}9C_{d-1}$ oppure se c'è l'attivazione di $d-1$.
- Il minimo giornaliero $L_d$ include gli scambi dopo le 15:30, un leggero look-ahead che però va **nella direzione prudente** (più restrizioni).
- La regola reale consente lo short sopra il best bid; vietarlo del tutto è una semplificazione prudente.

### C.5 Costo atteso contro effetto atteso (napkin)

- Round trip per posizione ≈ $2h_i$ + 2 commissioni. Con $h_i$ fra 3 e 15 bps (da misurare) sono **8–32 bps**; il turnover è circa 2 per unità di capitale lorda al giorno a h = 1.
- Il paper perde tutto a 20 bps round trip.
- L'edge netto plausibile a h = 1 è quindi **vicino a zero o negativo**, a meno che l'effetto nelle small/mid sia molto più grande dei 7–17 bps lordi impliciti nel paper. Questo motiva h = 2 e h = 5 (SR4, SR5), che dimezzano o riducono a un quinto il turnover.

---

## D. Scorer

### D.1 Gemini (classe frontier), tramite il servizio unico esistente

- **Dove.** Un **modo aggiuntivo** di `services/quant_agent.QuantAgentService`, sul modello di `elfo_explain_stream`, solo aggiunte. Si chiamerà per esempio `score_headlines(items, *, prompt_version)`, con la costante `NEWS_SCORER_SYSTEM_INSTRUCTION`. Nessun secondo servizio Gemini.
- **Isolamento.**
  - Nessuna scrittura su `journal/entries.json`;
  - nessun contesto dell'Oraculum;
  - nessun dato di prezzo nel prompt.
- **Configurazione di generazione** (oggi il servizio non ne imposta):
  - `temperature = 0`;
  - output JSON;
  - `max_output_tokens` limitato;
  - thinking disattivato o a budget 0 se l'SDK `google-generativeai 0.8.6` lo consente. È **da verificare** in R3; il SDK `google-genai 2.2.0` è già nei requirements. Il thinking si fattura come output (V5).
- **Prompt** (`agent/prompts/reader_score_v1.md`, con hash). È il testo del paper adattato:
  - *«Is this headline good or bad for the stock price of {company} ({ticker}) in the short term?»*;
  - risposta YES / NO / UNKNOWN in JSON per `id`;
  - nessuna spiegazione richiesta: riduce i token, ed è una differenza dichiarata dal paper, che chiedeva una frase.
- **Lotti di 25 titoli per richiesta**, con ordine casuale a seed fisso.
  - **E6:** su 2.000 titoli di sviluppo estratti a seed, il punteggio singolo contro quello a lotto: concordanza e κ di Cohen. Se κ < 0,8 i lotti scendono a 5 (trial registrato).
- **Throughput.** Ipotesi di 60 token di input e 12 di output per titolo, più circa 400 token di istruzioni per richiesta.
  - **Live:** 100–400 titoli al giorno → **4–16 richieste al giorno** in due finestre (prima delle 09:00 e delle 15:30) → entra anche in un free tier di 20 RPD, **se** il progetto ha accesso al free tier di `gemini-2.5-flash` (V3, V4: da verificare in AI Studio).
  - **Storico:** sviluppo + holdout = 337 sedute → con 100–400 titoli per seduta servono 34k–135k titoli, cioè 1,3k–5,4k richieste. **Non entra** in un free tier da 20–250 RPD in tempi utili (da circa 5 a 270 giorni).
- **Alternativa a pagamento** (prezzi V5, da estratto). Calcolo per 135k titoli: input ≈ 135k × 60 + 5,4k × 400 ≈ 10,3 M token; output ≈ 1,6 M token.
  - **Batch:** ≈ 10,3 × 0,15 + 1,6 × 1,25 ≈ **3,6 USD** una tantum.
  - **Live a prezzo standard:** ≤ 400 titoli × 21 sedute ≈ 8,4k titoli al mese → ≈ 0,7 M input + 0,1 M output ≈ **0,5 USD al mese**.
  - Anche con un margine di 10× restano sotto i 40 USD una tantum e i 5 USD al mese.
  - Il vincolo vero non è il costo: è **abilitare la fatturazione**, che `CLAUDE.md` dice non attiva. Si propone un progetto Google separato con la sua chiave, usata solo dall'host del Lettore (J1).
  - Con la fatturazione l'uso diventa "Paid Service" per i termini sui dati (V6). Sul free tier gli input possono essere letti da revisori umani: i titoli sono pubblici, ma la licenza Benzinga sull'invio a terzi è **da verificare** (J3).
- **Disponibilità.** I modelli 2.5 sono serviti "until further notice" e solo a chi li ha già usati (V3). Se `gemini-2.5-flash` venisse ritirato durante l'epoca, l'evento è registrato e i giorni senza punteggio valgono $\sigma=0$ (nessuna posizione). **Nessuna sostituzione con un altro modello dentro l'epoca**: sarebbe un'epoca nuova.
- **Perché non un Gemini 3.x più recente.** Un cutoff più tardo (per esempio marzo 2026 dichiarato per 3.8 Flash, da estratto) accorcerebbe la finestra sicura a pochi mesi e lascerebbe un holdout troppo corto.

### D.2 `elfo-qwen2.5-14b` locale ("sotto soglia")

- Stesso prompt e stesso schema, tramite `services/local_llm.py` (riuso **senza modifiche**).
- `temperature 0` già nel Modelfile; seed fisso nelle opzioni.
- Fingerprint `digest|ollama-versione` registrato e pinnato nel protocollo.
- Il modello derivato non va ricreato né aggiornato: lo usa Elfo.
- **Throughput.** Misura citata in `SNIPER_V2_DESIGN.md`: 11–14 tok/s di generazione su RTX 5060 8 GB.
  - Con 12 token di output per titolo e l'elaborazione del prompt a lotti: circa 1–1,5 s per titolo → **34k–135k titoli in 10–55 ore di GPU**;
  - live: 100–400 titoli in 2–10 minuti.
- **Dove gira.** **Mai** sul laptop di Elfo durante l'epoca v4 (2026-11-16 → 2026-12-17; job alle 10:33–15:33 e alle 17:30/19:00 NY, `OLLAMA_NUM_PARALLEL=1`). Candidati: il pod GPU già usato via tunnel SSH, oppure una macchina dell'utente (J4).

### D.3 Loughran–McDonald

- Dizionario Master (anno e file da fissare, hash; licenza da verificare, V14).
- Si tokenizza il titolo in maiuscolo, $P$ e $N$ sono i conteggi di parole positive e negative; $S=\operatorname{sgn}(P-N)$; 0 se $P=N$.
- Deterministico.

### D.4 Controllo casuale

$s_j=F^{-1}(u_j)$, dove:
- $u_j$ = sha256(`source_id` ‖ `seed`) normalizzato in [0,1);
- $F$ = distribuzione empirica dei punteggi Gemini **di sviluppo**, congelata.

Mantiene le dimensioni delle gambe e non usa informazione.

### D.5 Determinismo e versioni

- Ogni richiesta e risposta è persistita (`data/reader/scores.db`):
  - prompt canonico e sha256;
  - testo grezzo;
  - punteggi analizzati;
  - token d'uso, latenza;
  - `model_version` restituito (campo presente nella risposta REST come `modelVersion`; esposizione nell'SDK **da verificare**).
- Nessun punteggio viene sovrascritto: la chiave è (`source_id`, `scorer_id`, `prompt_sha256`, `attempt`) e vale il primo valido.
- La temperatura 0 di un'API non garantisce il determinismo: dichiarato.
- Un cambio del `model_version` restituito è un **evento dichiarato** (E10): non interrompe l'epoca.

### D.6 Budget giornaliero (Stadio 3)

| Scorer | Richieste/giorno | Tempo | Costo |
|---|---|---|---|
| Gemini | 4–16 (lotti da 25) | < 2 min | 0 (free, se disponibile) o < 0,05 USD |
| Qwen 14B | 4–16 | 2–10 min di GPU | elettricità o ore del pod |
| LM, casuale | — | < 1 s | 0 |

---

## E. Potenza

**Metodo.** È lo stesso di `measure_v4`: $\text{MDE}=(z_{0,975}+z_{0,80})\,\hat\sigma/\sqrt T=2{,}8016\,\hat\sigma/\sqrt T$, con $\hat\sigma$ deviazione standard per seduta di $\nu_d$. L'HAC con dipendenza debole cambia poco: la serie a coorti non è sovrapposta.

**Ipotesi su σ.** Il paper implica ≈ 91 bps per unità di capitale lordo con circa 20+ titoli per gamba. Noi abbiamo gambe più piccole (§B.1), quindi più rumore idiosincratico, ma anche capitale lordo ≤ 1 nell'intervallo ON. Si usa **σ = 100 bps** come caso base, 70 e 150 come estremi. σ verrà ristimata sullo sviluppo; la ristima è permessa, perché usa la varianza e non la media, e l'MDE viene congelato prima dell'apertura del lucchetto.

| Finestra | T | MDE (σ = 70) | MDE (σ = 100) | MDE (σ = 150) |
|---|---|---|---|---|
| Live | 20 | 43,9 | 62,6 | 94,0 |
| Live | 60 | 25,3 | 36,2 | 54,3 |
| Live | 120 | 17,9 | 25,6 | 38,4 |
| Sviluppo (riferimento) | 128 | 17,3 | 24,8 | 37,1 |
| **Holdout** | **209** | **13,6** | **19,4** | **29,1** |

Valori in bps per seduta, α = 0,05 a due code, potenza 0,80.

**IC (SR6).** Con sd giornaliera dell'IC ipotizzata a 0,25, l'MDE nell'holdout è 2,8016 · 0,25/√209 ≈ **0,048**.

**Fonti di varianza.**
1. Rumore idiosincratico di poche posizioni (dominante).
2. Gambe vuote ⇒ esposizione netta al mercato quel giorno.
3. Correlazione trasversale (giorni di notizie macro, stagione degli utili).
4. Autocorrelazione (HAC).
5. Variabilità dei costi.
6. Variabilità del numero di notizie (stagione degli utili contro agosto e dicembre).

**Lettura onesta.** Gli effetti lordi impliciti nel paper sono 17 bps (intero periodo) e 7 bps (2024); al netto dei costi (§C.5) sono ≤ 0–10 bps. L'MDE dell'holdout è ≈ 19 bps netti. Quindi:
- la finestra rileva solo un edge **netto** ≥ ~20 bps per seduta nelle small/mid;
- un edge della taglia del paper decaduto non è distinguibile da zero né nell'holdout né in 120 sedute live;
- "edge = 0 ± 19 bps" è l'esito più probabile ed è un risultato valido.

h = 5 ha costi per seduta ~5 volte minori e lo stesso σ per unità di capitale: è il candidato più plausibile per un netto positivo, ma il paper ne mostra il decadimento dopo 2 giorni (34 → 19 bps).

---

## F. Invarianti (enunciati verificabili da test)

| # | Enunciato | Test |
|---|---|---|
| I1 | Ogni riga grezza ha `created_at` tz-aware in UTC e `received_utc`. Nel live, una voce con `received_utc` > $D(a)-\delta$ non entra mai nella coorte $a$ | voce sintetica arrivata 1 s dopo la scadenza: assente dalla coorte |
| I2 | La mappa $a(j)$ è monotona, rispetta le mezze giornate (scadenza 12:30), weekend, festivi e i **cambi d'ora** (marzo e novembre: date note per US/Eastern contro UTC) | tabella di casi, compresi 2025-11-02 e 2026-03-08 |
| I3 | Nessun titolo con $t_j<$ `safe_start` (2025-07-01) entra in un campione valutato | iniezione di una voce del 2025-06-30 |
| I4 | Il costruttore del prompt accetta solo (`ticker`, `company`, `headline`, `id`); nessun campo numerico di prezzo o rendimento esiste nel suo tipo d'ingresso; i titoli che soddisfano il filtro dei movimenti di prezzo sono esclusi | verifica di tipo e firma; test sull'espressione regolare con casi positivi e negativi |
| I5 | Decisioni, universo, spread e ADV di $d$ dipendono solo da sedute $<d$ e da notizie con $D(a)$ superata. Perturbare i prezzi da $d$ in poi lascia identici coorti e pesi | test di neutralità (come N1 di Elfo) |
| I6 | Con il lucchetto chiuso, ogni funzione che unisce rendimenti all'holdout solleva `HoldoutLockedError`; `open` riesce una volta; il secondo `open` viene rifiutato; il registro ha esattamente un evento `holdout_open` | test sul lucchetto |
| I7 | Il registro è append-only (trigger su `UPDATE`/`DELETE` → abort), la catena di hash si verifica, ogni valutazione scrive la riga prima di restituire la statistica | test sul registro |
| I8 | Sul pannello a intervalli $G=E+S+\text{TIMING}$ entro $10^{-12}$ e $\sum(R^{\text{net}}-R^{BH})=E+S+\text{TIMING}+\text{COSTI}$ entro $10^{-9}$, con ESECUZIONE $=0$ esatta; un book che compra solo la reazione ON non ha TIMING positivo | pannelli sintetici con soluzione nota |
| I9 | **Elfo v4 intatto.** Gli SHA-256 di `agent/agent_config_v2.json`, `agent/prompts/elfo_*_v2.md`, `agent/llm/Modelfile.elfo` e `agent/protocol/elfo_protocol_v{2,3,4}.json`, più il tree hash git di `models/allocation/` e `models/pulse/`, sono uguali ai valori registrati nel protocollo del Lettore al freeze. Il codice del Lettore non apre i database di Elfo (`agent_ledger*.db`, `agent_features*.db`, intraday, review, compute cache, `market_cache.db`) e non importa `agent.cycle_v2`, `agent.pulse`, `agent.governor`, `models.allocation`, `models.pulse` | hash; guardia sui path; scansione AST degli import |
| I10 | Nessun ordine: nessun import di API d'ordine (`ib_insync` order API, `alpaca.trading`, endpoint `/v2/orders`) in `agent/reader/` e `research/` | scansione AST (come `test_sniper_no_orders.py`) |
| I11 | Nessuna chiave nel repo. Il Lettore si rifiuta di partire su un host marcato come host di Elfo (`READER_HOST_ROLE != "reader"` oppure il ledger v2 di Elfo presente nello stesso checkout) | scansione dei segreti; test della guardia |
| I12 | Servizio Gemini unico: nessun import di `google.generativeai` o `google.genai` fuori da `services/quant_agent.py`; i modi esistenti hanno system instruction invariate (hash); il modo del Lettore non chiama `advisor_journal` | AST + hash + spia |
| I13 | Ogni punteggio ha `scorer_id`, `prompt_sha256`, il modello richiesto e la `model_version` restituita; nessun punteggio è sovrascritto; un cambio di `model_version` genera un evento | test sullo store |
| I14 | Il controllo casuale è una funzione pura di (`source_id`, seed) | test di determinismo |
| I15 | Il protocollo congelato rifiuta configurazione, prompt, filtri, dizionario, snapshot d'universo o fingerprint diversi (`--check`) | come `test_sniper_protocol.py` |

---

## G. Infrastruttura e segreti

- **Host di Elfo** (laptop Windows condiviso, WSL2). **Nessuna chiave API.** Non ospita il demone del Lettore, né le sue chiavi, né il suo database. Ollama resta riservato a Elfo per tutta l'epoca v4.
- **Host del Lettore:** il laptop dell'utente o un piccolo VPS Linux (J5). Deve essere acceso nelle finestre 08:30–09:00 e 15:00–15:30 NY (14:30–15:00 e 21:00–21:30 a Roma; un'ora prima, 13:30–14:00 e 20:00–20:30, nelle settimane in cui l'ora legale USA e quella UE non coincidono) e lo stream deve girare in continuo per $t^{rx}$.
- **Segreti** in un file d'ambiente fuori dal repo (per esempio `~/.config/quantdesk-reader/env`, permessi 600), letto solo dal demone del Lettore:
  - `ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`;
  - `GEMINI_API_KEY` del progetto separato (J1).

  Lo User-Agent di EDGAR non è un segreto ma è personale: va in `reader_config.json` come `null` nel repo e si imposta in locale.
- **Processo, configurazione, database e protocollo propri:**
  - `python -m agent.reader.daemon` con `BlockingScheduler` proprio e filelock;
  - `backend/agent/reader_config.json` (pydantic strict);
  - `data/reader/{news_raw,scores,reader_ledger}.db` e `data/research/trials.db` (git-ignored);
  - `backend/agent/protocol/reader_protocol_v1.json` (dalla bozza).
- **Fisso:** nessuno scheduler in `server.py`, nessuna rotta nuova durante lo Stadio 2. Un'eventuale stanza in sola lettura viene dopo.

---

## H. Slice di implementazione (sessioni Claude Code separate)

Vale per tutti gli slice:
- codice in `backend/agent/reader/` (specifico) e `backend/research/` (riusabile);
- test in `backend/tests/test_reader_*.py` e `test_research_*.py`;
- nessun file di Elfo, Sniper o di protocolli esistenti viene modificato. L'unica eccezione è il modo aggiuntivo di `services/quant_agent.py` in R3, solo aggiunte, protetto da I12;
- prima di ogni push: `cd backend && ../venv/bin/pytest tests/test_reader_*.py tests/test_research_*.py tests/test_agent_v2_protocol_v4.py -q` e `../venv/bin/flake8 agent/reader research`.

| Slice | Modello · effort | Contenuto | File | Test |
|---|---|---|---|---|
| **R1** (subito) | Sonnet 5.5 · medium | Archiviatore live: stream WebSocket Alpaca News + polling REST di riserva e recupero dei buchi; store append-only con `received_utc`, revisioni, sha256; configurazione strict; caricatore dei segreti fuori repo; guardia sull'host di Elfo; unità systemd utente | `agent/reader/{config,store,news_alpaca,daemon_archive}.py`, `agent/reader_config.json`, `deploy/systemd/quantdesk-reader-archive.service` | I1, I10, I11; append-only; riconnessione; nessuna chiave nel repo |
| **R2** | Sonnet 5.5 · medium | Loader storico 2025-07-01 → 2026-10-30 (paginazione, limiti di frequenza); EDGAR 8-K con User-Agent da configurazione (rifiuto se `null`); snapshot mensili dell'universo point-in-time; sorgente di prezzo unica (test di presenza dei delistati) + azioni societarie; spread AR/CS; report di sopravvivenza $\phi$; filtri di pertinenza, movimento di prezzo e deduplica | `agent/reader/{news_history,edgar,universe,prices,costs,filters,dedup}.py` | I2, I3, I4 (filtro); determinismo dell'universo; AR/CS su serie sintetiche |
| **R3** | Sonnet 5.5 · high | Scorer: modo aggiuntivo Gemini in `quant_agent` (temperatura 0, JSON, thinking off, `model_version`); Qwen via `local_llm` (fingerprint); LM; casuale; prompt v1; persistenza di richieste e risposte; lotti + E6; punteggio storico (sviluppo + holdout: solo punteggi) | `services/quant_agent.py` (solo aggiunte), `agent/prompts/reader_score_v1.md`, `agent/reader/{scorers,score_store}.py` | I4, I12, I13, I14; mock dell'SDK; nessuna scrittura sul journal |
| **R4** | Sonnet 5.5 · high | Harness: mappa di timing, coorti, book a capitale 1, costi (spread, commissione, prestito, Rule 201, esclusioni dallo short), cap di partecipazione; registro dei trial e lucchetto generici | `agent/reader/{timing,book,harness}.py`, `research/{trial_registry,holdout_lock}.py` | I2, I5, I6, I7; casi di Rule 201 e di gambe vuote |
| **R5** | **Opus 5.5 · high** (parte formale) | Misura: pannello a intervalli → `decompose(W,R,WBH)`, $\nu_d$, P1, famiglia SR con BH, esplorativi, DSR con $N$ e $N_{\text{eff}}$, MDE, IC; report markdown + JSON; `holdout_report.json` | `research/{interval_panel,dsr}.py`, `agent/reader/{measure,report}.py` | I8; DSR contro valori di riferimento calcolati a mano; T < 60 descrittivo |
| **R6** | Sonnet 5.5 · high | Demone live in carta (finestre 08:45/09:00 e 15:20/15:30 NY, EOD dopo le 18:00 NY), ledger proprio, prova generale; replay deterministico con digest | `agent/reader/{daemon,live_book}.py` | I1, I5, I9, I10; replay ⇒ digest identico |
| **R7** | Sonnet 5.5 · low | Freeze: dalla bozza a `reader_protocol_v1.json` con tutti gli hash (config, prompt, filtri, dizionario, universo, moduli, fingerprint, modelli) + `--check` | `agent/protocol/reader_protocol_v1.json`, `agent/reader/protocol.py` | I15 |

---

## I. Calendario (obiettivo: app operativa il 2026-12-18)

| Date (2026) | Passo |
|---|---|
| 11-09 → 11-10 | **R1 attivo**: l'archivio live parte (servono account e chiave Alpaca: J3) |
| 11-10 → 11-16 | R2 storico e universo; inizio della misura di latenza (quarantena) |
| 11-16 → 11-23 | R3 scorer; punteggio storico (Gemini Batch se la fatturazione è attiva; Qwen sul pod, fuori dal laptop di Elfo) |
| 11-18 → 11-27 | R4 harness, registro, lucchetto |
| 11-24 → 12-02 | R5 misura (Opus) |
| 11-30 → 12-04 | Analisi di sviluppo (ogni valutazione è un trial registrato); ristima di σ e MDE |
| 12-04 | Freeze "stage2": configurazione primaria + baseline, hash nel registro |
| 12-07 | **Apertura del lucchetto** (una volta) → `holdout_report.json`; regola d'instradamento (§2.4) |
| 12-01 → 12-11 | R6 demone live |
| 12-14 → 12-17 | Prova generale (4 sedute, non conteggiate) |
| 12-17 sera | R7 freeze di `reader_protocol_v1.json` |
| **12-18** | Prima seduta dell'epoca live. T = 20 il 2027-01-19, T = 60 il 2027-03-17, T = 120 il 2027-06-11 |

**Rischi.**
- Il calendario è stretto (tre settimane per R2–R5). Se lo Stadio 2 non si chiude entro il 12-07, l'epoca live **slitta**: non si parte prima dell'apertura del lucchetto, perché la configurazione live deve essere fissata prima di vedere l'holdout, non dopo. Nel frattempo l'archivio e il punteggio in ombra continuano, senza valutazione.
- L'epoca Elfo v4 (fino al 12-17) non è toccata: host diversi, Ollama del laptop non usato.

---

## J. Domande per l'utente

| # | Domanda | Raccomandazione |
|---|---|---|
| J1 | Abiliti la fatturazione Gemini per il Lettore? (stima: < 40 USD una tantum per lo storico, < 5 USD al mese live; senza fatturazione lo storico non entra nel free tier) | Progetto Google **separato** con la sua chiave, solo sull'host del Lettore; il resto dell'app resta com'è |
| J2 | Il tuo progetto ha ancora accesso a `gemini-2.5-flash` (V3) e quali limiti free mostra AI Studio (V4)? Vale per te, in Italia, qualche restrizione SEE sui servizi non pagati (V7)? | Verifica in AI Studio prima di R3 |
| J3 | Apri un account Alpaca (piano free) e accetti i termini dei dati Benzinga, compreso l'invio dei titoli a Google e a un LLM locale? | Sì, primaria; se i termini lo vietano, il ripiego è EDGAR-only (solo 8-K: meno notizie, timestamp ufficiali) |
| J4 | Dove gira Qwen 14B per il Lettore (pod GPU, tua macchina)? Mai sul laptop di Elfo durante l'epoca v4 | Pod GPU per lo storico; per il live, la macchina con GPU più disponibile alle 08:45 e 15:20 NY |
| J5 | Host del Lettore: tuo laptop (deve restare acceso con lo stream in continuo) o VPS (costo mensile da scegliere)? | VPS piccolo: l'archivio continuo è la parte che non deve fermarsi |
| J6 | Regola d'instradamento: Stadio 3 solo se la stima di P1 nell'holdout è > 0, oppure sempre (anche per misurare uno zero dal vivo)? | Solo se > 0; altrimenti si riporta lo zero e si passa allo studio 2 |
| J7 | Accetti un book da 200k USD a h = 1 (cap 1% ADV con pavimento di 5 mln) invece di 1 mln, oppure alzi il pavimento a 10 mln (400k, universo più piccolo)? | 200k, pavimento 5 mln |
| J8 | Primario long/short (come il paper) con il solo long come sensibilità, oppure il contrario per l'incertezza sul prestito? | Long/short primario |
| J9 | Scorer di frontiera: `gemini-2.5-flash` (cutoff gennaio 2025, finestra lunga) invece di un 3.x più recente (finestra di pochi mesi)? | 2.5 Flash, confermando J2 |
| J10 | Stringa User-Agent per EDGAR (nome + contatto) da mettere solo nella configurazione locale | — |
| J11 | Universo S&P 400 ∪ 600 oppure Russell 2000 (più titoli piccoli, più notizie, potenza maggiore, ma più spread e prestito) | S&P 400 ∪ 600, se le liste storiche si ricostruiscono (V13) |

---

## Fonti esterne

- Lopez-Lira, A., Tang, Y., *Can ChatGPT Forecast Stock Price Movements? Return Predictability and Large Language Models*, arXiv:2304.07619 v6 — https://arxiv.org/abs/2304.07619
- Bailey, D. H., López de Prado, M. (2014), *The Deflated Sharpe Ratio*, Journal of Portfolio Management 40(5).
- Abdi, F., Ranaldo, A. (2017), *A Simple Estimation of Bid-Ask Spreads from Daily Close, High, and Low Prices*, RFS 30(12); Corwin, S., Schultz, P. (2012), JF 67(2).
- Loughran, T., McDonald, B. (2011), *When Is a Liability Not a Liability?*, JF 66(1).
- Qwen Team, *Qwen2.5 Technical Report*, arXiv:2412.15115 — https://arxiv.org/abs/2412.15115
- Gemini API (da estratti, pagine non lette per intero): [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [pricing](https://ai.google.dev/gemini-api/docs/pricing), [terms](https://ai.google.dev/gemini-api/terms), [modello 2.5 Flash](https://ai.google.dev/gemini-api/docs/models/gemini-2.5-flash), [deprecazioni](https://ai.google.dev/gemini-api/docs/deprecations), [changelog](https://ai.google.dev/gemini-api/docs/changelog), [model card 2.5 Flash](https://storage.googleapis.com/model-cards/documents/gemini-2.5-flash.pdf), [model card 3.8 Flash](https://storage.googleapis.com/deepmind-media/Model-Cards/Gemini-3-8-Flash-Model-Card.pdf).
- Alpaca (da estratti): [Historical News Data](https://docs.alpaca.markets/us/docs/historical-news-data), [Real-time News](https://docs.alpaca.markets/in-giftcity/docs/streaming-real-time-news), [blog di lancio](https://alpaca.markets/blog/introducing-news-api-for-real-time-fiancial-news/), [market data](https://alpaca.markets/data), [forum: buchi 2015–2016](https://forum.alpaca.markets/t/historical-news-data-missing-for-2016/13576).
- Finnhub (da estratti): [pricing](https://api.finnhub.io/pricing), [market news](https://finnhub.io/docs/api/market-news).
- SEC (da estratti): [Accessing EDGAR data](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data), [developer resources](https://www.sec.gov/about/developer-resources), [webmaster FAQ](https://www.sec.gov/about/webmaster-frequently-asked-questions).
