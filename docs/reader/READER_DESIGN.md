# Folletto Lettore — design dello studio (notizie → rendimenti, azioni USA large/mid/small cap, orizzonte giornaliero)

Data: 2026-11-06. Base: `origin/main` @ `8844dd9` (PR #15, design del Lettore, e PR #16, archiviatore R1, incluse).
Stato: **bozza, solo documentazione**. Nessun codice, nessuna configurazione e nessun
protocollo esistente sono stati toccati. La bozza del protocollo è
`backend/agent/protocol/reader_protocol_v1.draft.json` (`status: "draft"`, senza hash).
Scopo: solo ricerca. Tutti i book sono simulati; nessun ordine reale.

**Aggiornamento 2026-11-06.** Decisioni dell'utente applicate (elenco in «Changelog 2026-11-06 (a)», in fondo): orizzonte primario **h = 5 sedute** (h = 1 e h = 2 secondari), regola pre-registrata di accesso allo Stadio 3, Gemini a pagamento su progetto separato, Qwen su GPU a noleggio, host del Lettore = VPS, universo S&P 400 ∪ 600 ricostruito ogni mese. Stato invariato: bozza, senza hash.

**Aggiornamento 2026-11-06 (b).** Scorer primario **`gemini-3.1-flash-lite`** (cutoff gennaio 2025) per Stadio 2 e Stadio 3, perché `gemini-2.5-flash` non è disponibile per la chiave dell'utente (V3); **`gemini-3.8-flash`** (cutoff marzo 2026, parziale) solo come scorer secondario **live**; universo allargato a **S&P 500 ∪ Nasdaq-100 ∪ S&P 400 ∪ S&P 600** (point-in-time, ricostruito ogni mese) con il bucket di taglia large/mid/small come dimensione di H2; nuova voce aperta J14 sull'Advisor dell'app. Ricalcolati dimensione dell'universo, volume di notizie, capacità, costi, MDE e costo di scoring. Elenco in «Changelog 2026-11-06 (b)». Stato invariato: bozza, senza hash.

**Domanda di ricerca.** Un LLM che legge i titoli delle notizie di un'azione USA (large, mid o small cap)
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
| V2 | Scorer primario `gemini-3.1-flash-lite` (id stabile, GA) | cutoff delle conoscenze **gennaio 2025** (model card, citata dall'utente); chiamabile con la chiave dell'utente, **verificato dall'utente il 2026-11-06**. La data GA non è stata verificata ed è irrilevante per la finestra sicura (§2.2) | riferito dall'utente (model card e prova di chiamata non rilette da me; URL della model card da inserire) | model card Gemini 3.1 Flash-Lite; prova dell'utente |
| V3 | `gemini-2.5-flash` | **non disponibile per la chiave dell'utente**: HTTP 404, «no longer available to new users» (verificato dall'utente il 2026-11-06). Sostituisce l'assunzione precedente («servito until further notice»). Il modello resta il default dell'Advisor dell'app (J14) | riferito dall'utente | prova dell'utente |
| V4 | Limiti di frequenza | i numeri RPM/TPM/RPD riportati in precedenza valevano per il free tier di `gemini-2.5-flash` e **non si applicano** a `gemini-3.1-flash-lite` né al progetto a pagamento; i limiti di quest'ultimo vanno letti in AI Studio | **da verificare** (AI Studio, progetto separato) | AI Studio (utente) |
| V5 | Prezzi (USD / 1M token) | di `gemini-3.1-flash-lite` e di `gemini-3.8-flash`: **da verificare**. Come **segnaposto** di costo si usano ancora quelli di 2.5 Flash (da estratto): standard 0,30 input testo, 2,50 output (thinking incluso); Batch 0,15 / 1,25. Il margine di 10× in §D.1 copre una differenza di prezzo di quell'ordine | segnaposto, **da verificare** | pricing Gemini API |
| V6 | Uso dei dati, servizi non pagati | input e output usati per migliorare i prodotti Google; revisori umani dopo la disconnessione dall'account; con un account di fatturazione attivo tutto l'uso diventa "Paid Service" | da estratto | Gemini API Additional Terms |
| V7 | Restrizioni per utenti nello SEE/UK/CH sui servizi non pagati | — | **da verificare** (l'utente è in Italia) | Gemini API Additional Terms |
| V8 | Cutoff di Qwen2.5 | il report tecnico (arXiv 2412.15115, v1 19-12-2024) **non dichiara** un cutoff; la data di rilascio dei pesi non è stata letta | **da verificare** (model card HF) | arxiv.org |
| V9 | Alpaca News API | dati Benzinga, storico dal 2015, stream WebSocket `wss://stream.data.alpaca.markets/v1beta1/news`; il blog di lancio (beta, ~2022) indicava 200 chiamate/min sul piano free; un forum segnala buchi 2015-02 → 2016-10. **2026-11-06 (slice R1):** `docs.alpaca.markets` non raggiungibile dall'ambiente di sviluppo (proxy: CONNECT 403), quindi endpoint, schema dei messaggi e disponibilità sul piano free **non** sono stati riletti; il codice R1 segue lo schema documentato noto e lo isola in una sola funzione con test su fixture | da estratto (limiti, schema e diritti sul piano free **da verificare** contro la documentazione ufficiale) | docs.alpaca.markets, blog Alpaca |
| V10 | Finnhub company-news | free: 1 anno di storico, 60 chiamate/min (+30/s) | da estratto | pricing e docs Finnhub |
| V11 | SEC EDGAR | ≤ 10 richieste/s per utente; User-Agent con contatti dichiarati obbligatorio; blocco temporaneo se si supera | da estratto | sec.gov (accessing EDGAR data, developer resources) |
| V12 | Rule 201 | attivazione a un calo ≥ 10% dalla chiusura precedente, per il resto della seduta e la seduta successiva | **da verificare** (dalla memoria, non letta) | — |
| V13 | Liste storiche S&P 400/600, holdings iShares IJH/IJR/IWM con data, liste Reg SHO threshold storiche | — | **da verificare** | — |
| V14 | Licenza del dizionario Loughran–McDonald | — | **da verificare** | — |
| V15 | Cutoff degli auction MOO/MOC di NYSE e Nasdaq | — | **da verificare** (§A.3 usa scadenze più prudenti) | — |
| V16 | `gemini-3.8-flash` | cutoff **marzo 2026, parziale** (model card); usato solo live, mai nello Stadio 2 (§D.1b). Disponibilità per la chiave dell'utente e prezzi: **da verificare** | da estratto (model card non letta per intero) | model card Gemini 3.8 Flash |
| V17 | **Misure dell'utente del 2026-11-07** (chiave gratuita di un account paper Alpaca, News REST v1beta1) | (1) il piano gratuito include l'endpoint news e lo storico arriva ad almeno il 2016; (2) il campo `source` vale `""` prima del ~2024, `"benzinga"` dal 2024, e compare `"fiscal.ai"` in ott–nov 2026 (ultima voce AAPL, 2026-11-06, è fiscal.ai; ACLS in ott 2026: 5 benzinga + 4 fiscal.ai); (3) `content` è vuoto in tutte le 500 voci campionate: **sono disponibili solo titolo e sommario**; (4) buchi di copertura possibili: ACLS ha 0 voci in luglio 2025, 9 in giugno 2024 e 9 in ottobre 2026 | misurato dall'utente (non rieseguito da me) | prova dell'utente |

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
| **H1 (primaria)** | Il punteggio di Gemini (`gemini-3.1-flash-lite`) sui titoli delle notizie prevede il rendimento dal **primo prezzo eseguibile** dopo la notizia fino all'orizzonte fisso **h = 5 sedute**. Il book long/short netto batte l'EW-BH nel termine TIMING + COSTI | sottoreazione (drift) | **P1** |
| H2 | L'effetto è più forte nei titoli più piccoli, ordinato per bucket di taglia: piccoli (S&P 600) ≥ medi (S&P 400) ≥ grandi (S&P 500 ∪ Nasdaq-100) | limiti all'arbitraggio | SR1a, SR1b |
| H3 | L'effetto è più forte dopo notizie negative (gamba short contro gamba long) | vincoli allo short, sottoreazione asimmetrica | SR2 |
| H4 | Soglia di capacità: Gemini 3.8 Flash (solo live) ≥ Gemini 3.1 Flash-Lite > Qwen2.5-14B locale > dizionario LM ≥ controllo casuale. 3.1 Flash-Lite è il livello leggero della famiglia, non il più capace: l'ordine rispetto a Qwen non è garantito ed è il contenuto del test (a due code) | capacità di lettura emergente | SR3a, SR3b, SR3c, SR3d (live) |
| H5 | Profilo del drift: l'effetto a h = 1 e h = 2 rispetto al primario h = 5 | assorbimento lento | SR4 (h = 1), SR5 (h = 2) |
| H6 | IC di Spearman giornaliero positivo a h = 5 (e a h = 1) | stessa di H1, senza vincolo di portafoglio | SR6 (h = 5), SR7 (h = 1) |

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
| Modello | `gpt-4-0314` | `gemini-3.1-flash-lite` (livello leggero, cutoff gennaio 2025); solo live anche `gemini-3.8-flash`; Qwen2.5-14B, LM, casuale | capacità diversa e più bassa del modello di punta: non confrontabile 1:1; la previsione di H1 è più debole |
| Periodo | 2021-10 → 2024-05 | sviluppo 2025-07 → 2025-12, holdout 2026-01 → 2026-10, live da 2026-12-18 | adozione degli LLM molto più alta: la previsione di H1 è più debole (decadimento) |
| Universo | tutto CRSP (codici 10/11) | S&P 500 ∪ Nasdaq-100 ∪ S&P 400 ∪ S&P 600 (≈ 1.500–1.550 titoli, point-in-time mensile), filtri di prezzo, liquidità e spread | niente microcap, dove il paper trova più effetto; circa due terzi dei titolo-asta sono large cap, dove l'effetto atteso è minore (H2) |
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
  - Il **cap di partecipazione** (§C.3) può ridurre una posizione; l'eccesso resta in cassa. Si applica al nozionale **aggregato per titolo** sulle coorti vive (a h = 5 lo stesso titolo può comparire in più coorti).
- **Vincoli sugli short.** Nessun nuovo short sotto Rule 201 (§C.4) né sui titoli esclusi dallo short (§C.4).
- **Varianti dichiarate** (sensibilità, esplorative): solo long (E1); prestito al 10% annuo (E2).

La costruzione a coorti (alla Jegadeesh–Titman) produce **una serie in tempo di calendario con un solo rendimento del book per seduta**. Per h = 1 le coorti vive non condividono rendimenti futuri; per h > 1 le **finestre di detenzione si sovrappongono** (fino a $m_h=2h$ coorti vive), anche se ogni seduta contribuisce con un solo rendimento giornaliero. Le posizioni persistenti rendono possibile una dipendenza seriale (per esempio continuazione o inversione di breve periodo dello stesso titolo), quindi l'HAC dell'endpoint primario usa il lag $L=\max(\lfloor 4(T/100)^{2/9}\rfloor,\ h-1)$, pre-registrato; `measure_v4.mean_test` accetta il parametro `lag`. La serie **non sovrapposta** (somme di blocchi di $h$ sedute consecutive) è riportata come sensibilità (E12).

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

> **P1** = media per seduta di $\nu_{d,\text{Gemini}}$, a **h = 5**, al netto dei costi, book a coorti da 1 mln USD (§C.3), contro l'EW-BH. Stimata con `measure_v4.mean_test`:
> - SE HAC Newey–West con lag $L=\max(\lfloor 4(T/100)^{2/9}\rfloor,\ h-1)$ sulla serie in tempo di calendario (**sovrapposta, corretta con HAC**; la serie non sovrapposta è la sensibilità E12, §A.2);
> - IC bootstrap studentizzato a blocchi circolari (B = 2000, seed **20261218**, 95%);
> - $t$ e $p$ a due code;
> - $T$ e MDE = $(z_{0,975}+z_{0,80})\,\mathrm{SE}_{\text{HAC}}$.

Si stima nell'**holdout** (Stadio 2) e nell'**epoca live** (Stadio 3), mai aggregando le due finestre.

**Famiglia secondaria SR** (BH, q = 0,10, p a due code, etichette pre-registrate). SR1a–SR3d sono a **h = 5**, l'orizzonte primario; SR4–SR7 variano l'orizzonte. I membri della famiglia sono quelli presenti nella finestra: dieci nell'holdout, undici nell'epoca live (SR3d esiste solo lì):

| Id | Stimando (serie per seduta, media con `mean_test`) | Etichetta |
|---|---|---|
| SR1a | $\nu^{\text{small}}_d-\nu^{\text{mid}}_d$: book separati sui membri S&P 600 (small) e S&P 400 (mid) (stessa regola, capitale 1 ciascuno) | confermativa |
| SR1b | $\nu^{\text{mid}}_d-\nu^{\text{large}}_d$: book separati sui membri S&P 400 (mid) e large (S&P 500 ∪ Nasdaq-100) | confermativa |
| SR2 | $\big[-(\bar r_{S,d}-\bar r_{U,d})\big]-\big[\bar r_{L,d}-\bar r_{U,d}\big]$: contributo netto della gamba short meno quello della gamba long, ciascuno in eccesso sul rendimento EW dell'universo nello stesso intervallo | confermativa |
| SR3a | $\nu_{d,\text{Gemini}}-\nu_{d,\text{Qwen}}$ | confermativa |
| SR3b | $\nu_{d,\text{Qwen}}-\nu_{d,\text{LM}}$ | confermativa |
| SR3c | $\nu_{d,\text{LM}}-\nu_{d,\text{rand}}$ | confermativa |
| SR3d (solo live) | $\nu_{d,\text{G3.8}}-\nu_{d,\text{Gemini}}$: `gemini-3.8-flash` meno `gemini-3.1-flash-lite`, appaiati sulle stesse aste | confermativa, solo Stadio 3 |
| SR4 | $\nu_{d,\text{Gemini}}$ a h = 1 (book da 200k USD, §C.3) | confermativa |
| SR5 | $\nu_{d,\text{Gemini}}$ a h = 2 (book da 400k USD) | confermativa |
| SR6 | $IC_{d,\text{Gemini}}$ con rendimento di detenzione a h = 5 | confermativa |
| SR7 | $IC_{d,\text{Gemini}}$ con rendimento di detenzione a h = 1 | confermativa |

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
| E12 | P1 sulla serie non sovrapposta (somme di blocchi di 5 sedute consecutive, $T_b=\lfloor T/5\rfloor$; media per seduta = somma/5), con lo stesso bootstrap a blocchi |
| E13 | Contrasto estremo $\nu^{\text{small}}_d-\nu^{\text{large}}_d$ e rapporto effetto/costo per bucket |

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

**Finestra sicura.** Inizia **dopo il cutoff dichiarato** di ogni scorer dello Stadio 2, con un margine di almeno 5 mesi (un modello non può conoscere fatti successivi ai propri dati di addestramento). La data GA o di rilascio **non** entra nella regola (decisione 2026-11-06 (b)): la contaminazione dipende dai dati di addestramento, non dalla data di pubblicazione:

| Scorer | Cutoff dichiarato | Rilascio | Inizio sicuro proposto |
|---|---|---|---|
| `gemini-3.1-flash-lite` | 2025-01 (V2, model card riferita dall'utente) | GA non verificata, irrilevante | **2025-07-01** |
| `gemini-3.8-flash` (solo live) | 2026-03, parziale (V16) | — | non usato nello Stadio 2; l'epoca live (dal 2026-12-18) è posteriore al cutoff |
| `elfo-qwen2.5-14b` (base `qwen2.5:14b`) | non dichiarato (V8) | da verificare | ≤ 2025-07-01 se il rilascio è anteriore (da verificare in R3) |
| Loughran–McDonald, casuale | — | — | — |

La finestra comune parte quindi il **2025-07-01** (cutoff gennaio 2025 + 6 mesi: il mese di cutoff e i 5 mesi seguenti restano fuori). Giustificazione:
1. con la regola del 2026-11-06 (b) il margine si calcola sul cutoff dichiarato, che è la grandezza rilevante;
2. un cutoff effettivo più tardo di quello dichiarato (rischio dichiarato: la model card è riferita dall'utente e non riletta) è coperto dai 5 mesi;
3. la finestra inferenziale, l'holdout, inizia il 2026-01-02, cioè 11 mesi dopo il cutoff: una contaminazione residua nei primi mesi di sviluppo non tocca l'endpoint;
4. E8 cerca comunque un decadimento anomalo all'inizio del campione, come la nota del paper su GPT-4;
5. non si posticipa l'inizio: 128 sedute di sviluppo sono già poche.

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

- **Prima dell'apertura** si congela una sola configurazione primaria (Gemini, **h = 5**, regola §A.2) più le baseline in ombra (Qwen, LM, casuale) e il book secondario a h = 1. La configurazione nasce dal paper ed è già fissata qui; lo sviluppo serve a correggere errori di ingegneria e a stimare le varianze. Ogni deviazione è un trial registrato.
- **Regola di accesso allo Stadio 3 (pre-registrata il 2026-11-06, non un verdetto sull'edge).** La configurazione primaria va in Stadio 3 **se e solo se la stima puntuale di P1 nell'holdout, al netto dei costi, è > 0**; la significatività non è richiesta. Altrimenti lo Stadio 3 non parte: si documenta il risultato nullo («edge = 0 ± X», con X = MDE e IC) e lo studio si chiude.
- Nessuna configurazione nuova, scelta guardando l'holdout, entra nello Stadio 3.

### 2.5 Stadio 3 — epoca live in carta

Si applicano le convenzioni di Elfo v4:
- file di protocollo `reader_protocol_v1.json` congelato con gli hash (§F, I9–I13);
- $T$ e MDE stampati sempre;
- `T < 60` ⇒ descrittivo;
- nessuno stop né modifica sui risultati intermedi;
- un evento di versione del modello è registrato, non corretto.

Book in carta: primario Gemini a h = 5 (1 mln USD), secondario Gemini a h = 1 (200k USD) e h = 2 (400k USD), ombre Qwen, LM, casuale, solo-long, più l'ombra `gemini-3.8-flash` (G38, h = 5, **solo live**, §D.1b). G38 non entra in P1 né nella regola di instradamento di §2.4. Nessun ordine reale.

---

## B. Dati

### B.1 Notizie

| Fonte | Profondità dopo il cutoff | Timestamp | Pubblicazione / ingestione | Deduplica e ticker | Licenza | Ruolo |
|---|---|---|---|---|---|---|
| **Alpaca News API (Benzinga)** | storico dal 2015 (V9): copre tutto 2025-07 → oggi | `created_at`, `updated_at` (formato e fuso **da verificare**; atteso UTC) | `created_at` = pubblicazione Benzinga; per i comunicati ripresi da newswire può essere **più tardi** dell'originale, quindi prudente; un backfill con `created_at` anteriore alla reale disponibilità è possibile ed è misurato in quarantena (§B.4) | `symbols` della voce; `id` stabile; revisioni via `updated_at` | uso del piano free, diritti di ricerca personale e **invio dei titoli a Google** da verificare (J3′) | **primaria** (stessa fonte nello storico e nel live) |
| SEC EDGAR 8-K | completa | `acceptanceDateTime` (data e ora di accettazione) — il campo nei JSON di `data.sec.gov` è **da verificare** | l'accettazione è un orologio ufficiale indipendente | per CIK ↔ ticker (mappa SEC da verificare) | pubblico; ≤ 10 req/s; User-Agent con contatti dichiarati (V11) | **controllo incrociato** dei timestamp |
| Finnhub company-news | free: 1 anno (V10), cioè solo da 2025-11 se scaricato oggi | `datetime` unix (da verificare) | aggregatore: semantica dell'istante sconosciuta | `related` (da verificare) | da verificare | scartata come primaria: profondità insufficiente per lo sviluppo |
| RSS dei newswire (GlobeNewswire, PR Newswire, Business Wire) | **nessuno storico** | preciso al minuto (da verificare) | è l'originale | mappatura dei ticker da costruire | per feed | solo live: non permette lo Stadio 2 |
| GDELT | lunga | aggiornamento a 15 minuti (da verificare) | ingestione | **nessuna mappatura ai ticker** | aperto | scartata: copertura delle small cap e mappatura inadeguate |

**Raccomandazione.**
- **Primaria: Alpaca News (Benzinga).** È l'unica candidata che dà, con la stessa semantica, storico dopo il cutoff, stream live e ticker già mappati, quindi lo Stadio 2 e lo Stadio 3 misurano la stessa cosa.
- **Controllo incrociato: EDGAR 8-K.** Per ogni 8-K di un titolo dell'universo si cerca la voce Benzinga corrispondente in ±24 h e si riporta la distribuzione di $t_j-t^{\text{acc}}$: misura il ritardo e scopre timestamp impossibili ($t_j\ll t^{\text{acc}}$ per un comunicato che cita il deposito).
- Lo User-Agent di EDGAR è un valore di configurazione `edgar.user_agent`, `null` nel repo: il loader si rifiuta di partire finché l'utente non lo imposta. Nessun indirizzo è scritto nel codice.

**Archivio grezzo** (`data/reader_news.db`, append-only). Per ogni voce:
- `source`, `source_id`, `created_at`, `updated_at`, `received_utc`;
- `historical` (0/1), `symbols`, `headline`, `summary`;
- JSON grezzo e `sha256`.

Le revisioni sono righe nuove. La prima versione ricevuta è quella usata per le decisioni live.

**Sorgente e flussi (misure V17, 2026-11-07).** Il campo `source` della singola voce (dentro `raw_json`; la colonna `news_raw.source` dell'archivio vale invece `alpaca_news`) distingue chi ha prodotto il testo.
- L'archiviatore memorizza **ogni** voce grezza, qualunque sia `source` (già così).
- **Flusso primario:** solo le voci con `source == "benzinga"` (uguaglianza esatta). Vale per l'endpoint primario P1, per tutto lo Stadio 2 (sviluppo, holdout) e per le coorti live dei book primari. Le voci con `source == ""` (precedenti al ~2024, quindi fuori dalla finestra che parte il 2025-07-01) e qualunque altro valore sono contate e riportate, mai usate in P1.
- **Flusso secondario:** `source == "fiscal.ai"` è un flusso **separato** (book ombra, solo descrittivo, fuori dalla famiglia BH dei confermativi finché non pre-registrato), con timestamp e latenza misurati a parte. Non si mescola mai nei punteggi aggregati $S_{i,a}$ del primario.
- **Una nuova sorgente che compare a studio avviato** (altro valore di `source`, o cambio di semantica di un valore esistente) è un **evento dichiarato**: il rapporto settimanale di copertura (§B.5) conta le voci per valore di `source`; la comparsa è registrata nel registro dei trial con data e conteggio; la sorgente è **esclusa dal primario** finché un emendamento pre-registrato non la ammette (e, per l'epoca live, un emendamento che la ammetta apre una nuova epoca). Nessuna riclassificazione retroattiva di voci già archiviate.
- **Rischio da misurare (J16):** se fiscal.ai sostituisce Benzinga per i titoli dell'universo (l'ultima voce AAPL è fiscal.ai), il flusso primario live si assottiglia senza che nulla si rompa. Misura in R2: per settimana e per bucket, quota di voci benzinga e fiscal.ai da ottobre 2026. Se la quota benzinga cala in modo duraturo, la regola di slittamento del calendario (§I) e la decisione su un'epoca live con altra sorgente tornano all'utente.

**Contenuto del testo.** `content` è vuoto (V17): l'ingresso dello scorer è **solo titolo + sommario**. Il corpo non è mai disponibile e non entra in nessun costo o stima.

**Filtri pre-registrati** (versionati, con hash):
0. **Sorgente.** `source == "benzinga"` per il flusso primario (vedi sopra).
1. **Pertinenza.**
   - Si tengono le voci con al più 3 simboli totali: le voci con molti simboli sono rassegne di mercato (soglia proposta).
   - Si scartano i canali di Benzinga che sono rassegne. L'elenco dei canali è da costruire in R2 sui dati di sviluppo; è un trial registrato.
2. **Nessun movimento di prezzo nel testo.** Il paper escludeva "stock-gain/stock-loss". Un'espressione regolare congelata esclude i titoli che descrivono il movimento del titolo: *shares … higher/lower/up/down*, *jumps, falls, surges, plunges, rallies, slides, soars, tumbles, gaps*, *52-week*, *movers*, *trading halted*. La quota esclusa si riporta. La perdita residua (movimento descritto con altre parole) è un **limite dichiarato** (invariante I4).
3. **Deduplica.** Stesso ticker e stessa asta, similarità OSA normalizzata > 0,6 (come il paper): si tiene la voce più antica.

**Volume atteso** (stima da misurare in R1–R2, non un fatto).
- Il paper ha circa 197 impresa-giorno al giorno su circa 4.100 imprese (105.742 + 26.109 osservazioni su circa 670 sedute), cioè circa il 4,8% delle imprese per giorno.
- Le small/mid cap hanno copertura minore, le large cap maggiore. Ipotesi per bucket, sul pool filtrato di §B.3:
  - **mid + small** (≈ 700–950 titoli): invariato, **20–60 titolo-asta con notizie per seduta** (2,2%–6,7% dei titoli);
  - **large** (≈ 500–520 titoli): **40–100 titolo-asta** (8%–20%; ipotesi: copertura Benzinga più densa, dopo i filtri di pertinenza e di movimento di prezzo);
  - **totale 60–160 titolo-asta per seduta** e, con 5–7 titoli grezzi per titolo-asta (il rapporto 100/20–400/60 della stima precedente), **300–1.100 titoli di notizia grezzi per seduta** prima dei filtri (prima: 100–400).
- Il primo numero determina la dimensione delle gambe e la varianza (§E).

### B.2 Prezzi

- **Una sola sorgente** per tutto lo studio (storico, quarantena, live), scelta in R2 prima di qualunque trial:
  - **candidata preferita:** barre giornaliere SIP di Alpaca (stesso account delle notizie). Dipende da due verifiche: (a) che il piano free dia lo storico SIP oltre il ritardo di 15 minuti; (b) che i **titoli delistati** siano presenti;
  - **alternativa:** yfinance (`auto_adjust=False`, azioni societarie da `actions`), la sorgente di casa, senza delistati.
- **OHLCV giornaliero con Open.** Le barre **non aggiustate** più una tabella propria di split e dividendi; gli aggiustamenti si applicano solo all'intervallo ON (§A.5). Una ri-aggiustatura retroattiva della sorgente non tocca i dati già archiviati.
- **Distorsione da sopravvivenza.** yfinance non ha i delistati. Nel periodo 2025-07 → 2026-10 i membri dei quattro indici usciti per fusione o delisting sono quasi tutti target di acquisizione (più rari fra le large cap).
  - **Mitigazione:** universo point-in-time (§B.3) e la sorgente con delistati se R2 la conferma.
  - **Limite dichiarato:** quota $\phi$ degli impresa-asta con notizie che cadono su titoli senza prezzi, riportata per finestra; una posizione aperta su un titolo che smette di quotare si chiude all'ultimo Close disponibile, con flag.
  - **Effetto atteso piccolo:** dopo l'annuncio di un'acquisizione il prezzo si ancora al prezzo dell'offerta (drift ≈ 0), ma l'annuncio stesso è una notizia fortemente positiva che il book comprerebbe. La direzione della distorsione non è nota a priori; si dichiara $\phi$ e non si corregge.

### B.3 Universo

- **Pool:** S&P 500 ∪ Nasdaq-100 ∪ S&P MidCap 400 ∪ S&P SmallCap 600, **point-in-time al primo giorno di ogni mese** (appartenenza alla chiusura del mese precedente), ricostruito ogni mese.
  - **Dimensione del pool** (ordine di grandezza, da misurare in R2): S&P 500 ≈ 500 titoli; Nasdaq-100 ≈ 100, in gran parte già nell'S&P 500, con ≈ 15–25 titoli in più (stima); S&P 400 = 400; S&P 600 = 600 ⇒ unione **≈ 1.500–1.550 titoli** (prima: ≤ 1.000). Le liste S&P 500/400/600 sono per costruzione disgiunte; la sovrapposizione del Nasdaq-100 con S&P 400/600 è rara e si risolve con la priorità del bucket.
  - **Ricostruzione proposta:** liste correnti + cronologia dei cambi (pagine "selected changes", **da verificare** in completezza) controllate con le holdings iShares IVV, IJH, IJR e QQQ a più date, se scaricabili con data (V13).
  - Lo snapshot mensile si salva con hash.
- **Bucket di taglia** (dimensione di H2), assegnato nello snapshot mensile con questa priorità: **large** = S&P 500 o Nasdaq-100; **mid** = S&P 400; **small** = S&P 600. È l'appartenenza all'indice, non una soglia di capitalizzazione: un'etichetta ordinale (H2: small ≥ mid ≥ large).
- **Filtri,** calcolati sulle sedute ≤ $d-1$, mai sul futuro:
  - Close precedente ≥ 5 USD;
  - dollar volume mediano a 20 sedute ≥ **5 mln USD** (proposto; fissa la capacità, §C.3);
  - metà spread Abdi–Ranaldo mediana a 20 sedute ≤ **25 bps** (proposto; cap di spread);
  - ≥ 60 sedute di storia.
- **Dimensione dopo i filtri:** da misurare in R2. Ordine atteso: large ≈ 500–520 (passano quasi tutti), mid + small ≈ 700–950 (stima invariata) ⇒ **≈ 1.200–1.470 titoli** (prima: 700–950; stime, non fatti).
- **Ruolo dell'appartenenza all'indice:** definisce i book per bucket di SR1a e SR1b.

### B.4 Quarantena e latenza

Dal giorno in cui R1 è attivo fino al 2026-12-17 l'archivio live registra $t^{rx}$. Sulle stesse voci si confrontano:
- il ritardo $t^{rx}-t_j$ (distribuzione per ora del giorno);
- la stabilità di `created_at` fra REST e stream;
- le revisioni.

Se il ritardo mediano supera $\delta$, la $\delta$ dello Stadio 2 viene alzata **prima** dell'apertura del lucchetto (trial registrato).

### B.5 Controllo di qualità della copertura delle notizie (slice R2, prima di qualunque statistica sui rendimenti)

Motivo (V17): ACLS ha 0 voci in luglio 2025 contro 9 in giugno 2024 e 9 in ottobre 2026; i buchi di copertura esistono e uno zero può essere un buco del fornitore, non assenza di notizie.

**Procedura** (`reader/news_history.py`, rapporto in `docs/reader/COVERAGE_<data>.md` più `coverage_stock_month.csv`; i conteggi sono su voci con `source == "benzinga"`, prima di pertinenza, movimento di prezzo e deduplica):
1. Per ogni titolo del pool point-in-time (§B.3) e per ogni mese di calendario dal **2025-07 a oggi** (il mese corrente è parziale e marcato), il numero $n_{i,m}$ di voci il cui `symbols` contiene il ticker, con `created_at` nel mese (UTC). Una riga per coppia (titolo, mese) in cui il titolo è nel pool.
2. **Zeri spiegati** (non segnalati): titolo non quotato o non nel pool nel mese; titolo sospeso/delistato; mese parziale.
3. **Zeri non spiegati** (segnalati), tre regole **proposte, non calibrate**:
   - Z1: $n_{i,m}=0$ con $n_{i,m-1}\ge1$ e $n_{i,m+1}\ge1$ (buco isolato);
   - Z2: $n_{i,m}=0$ con mediana mensile del titolo sugli altri mesi della finestra $\ge 3$;
   - Z3 (a livello di mese, tutto l'universo): totale mensile di voci o quota di titoli con $n=0$ che si discosta di più del 50% dalla mediana dei mesi; segnala un buco del fornitore (o un cambio di `source`, §B.1).
4. Il rapporto riporta, per mese e per bucket (large/mid/small): numero di titoli nel pool, quota con $n=0$, quota segnalata, conteggio per valore di `source`, e la lista dei titoli e dei mesi segnalati.

**Trattamento dei buchi.** Una coppia (titolo, mese) segnalata è **esclusa dall'universo per quel titolo-mese**, nel book **e** nel benchmark EW-BH (stesso universo per entrambi, altrimenti TIMING e COSTI non sono confrontabili). **Mai imputazione**: non si inventano voci, non si interpola, non si usa un'altra sorgente per riempire. La regola vale per lo Stadio 2 (storico); la lista è fissata prima dello Stadio 2 e congelata col protocollo (hash dei conteggi).

**Avvertenza sul bias (J15).** L'esclusione dipende da un fatto che non è noto ex ante (l'assenza di notizie nel mese), perciò è una scelta ex post: per costruzione i titoli-mese esclusi non avrebbero avuto posizioni, ma escluderli dal benchmark può cambiare il confronto. Sensibilità registrata (E14): P1 con e senza l'esclusione, e con l'esclusione limitata a Z3. Nel live l'archiviatore (`check`, `gaps`) segnala i buchi del fornitore e le coppie interessate sono contrassegnate; la regola non è applicabile ex ante.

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

Il caso vincolante è una gamba con un solo titolo: nozionale $K/(2m_h)$. Il cap è garantito per **ogni posizione di coorte** ammessa se

$$
\frac{K}{2m_h}\le 0{,}01\cdot \text{DV}_{\text{floor}}\quad\Longrightarrow\quad K_h=2m_h\cdot 0{,}01\cdot 5\ \text{mln}=4h\cdot 50.000\ \text{USD}.
$$

| h | $m_h$ | Capitale del book $K_h$ | Ruolo |
|---|---|---|---|
| **5** | 10 | **1.000.000 USD** | **primario (P1)** |
| 2 | 4 | 400.000 USD | secondario (SR5) |
| 1 | 2 | 200.000 USD | secondario (SR4) |

**Decisione 2026-11-06.** Il book primario è quello che il cap consente a h = 5, cioè 1 mln USD (verifica: $K_5/(2m_5)=1\,000\,000/20=50.000$ USD per posizione-coorte, cioè l'1% di 5 mln). Il book a h = 1 è 200k USD: a 1 mln romperebbe il cap nei giorni con gambe di un solo titolo. Con il pavimento a 10 mln i capitali raddoppiano; il pavimento resta 5 mln.

**Limite del garantito a h = 5.** La condizione sopra vale per ogni posizione di *coorte*. A h = 5 lo stesso titolo può avere notizie in sedute consecutive e comparire in fino a 10 coorti vive: il nozionale aggregato per titolo può arrivare a 10 × 50.000 = 500.000 USD, cioè fino al 10% di un DV di 5 mln. Il cap si applica quindi **sul nozionale aggregato per titolo** (|lungo| + |corto| sulle coorti vive): la posizione della coorte più recente è ridotta e l'eccesso resta in cassa. Si riporta la quota di posizioni ridotte (invariante da aggiungere in R4: nessun titolo supera l'1% del DV a 20 sedute in nessun intervallo).

**Effetto dell'universo allargato (2026-11-06 (b)).** Il pavimento del dollar volume (5 mln USD) e quindi $K_h$ **non cambiano**: il vincolo binding è il titolo meno liquido ammesso, che resta del bucket small/mid. Per le large cap l'1% del DV è molto più grande (ipotesi: DV a 20 sedute tipicamente ≥ 100 mln USD, cioè ≥ 1 mln USD per posizione) e il cap non è mai binding a 50.000 USD per posizione-coorte. La capacità aggregata che la strategia potrebbe assorbire sale (le large cap assorbono molto di più), ma il book primario resta a 1 mln USD: non cambia la definizione di P1 e il risultato non è dominato dal bucket large. Book per bucket con $K$ proporzionali al loro DV sono una variante possibile, non adottata. Con 60–160 titolo-asta per seduta (contro 20–60) il nozionale medio per posizione scende a circa un terzo, quindi il cap ridurrà meno posizioni.

I rendimenti in frazione di $K$ sono indipendenti da $K$ sotto il modello di costo proporzionale. La commissione per azione è quasi proporzionale. L'impatto di mercato sotto l'1% dell'ADV è **ignorato**: è un'ipotesi dichiarata.

### C.4 Rule 201 (simulata, prudente)

Fino alla verifica di V12 si usa la regola letta: attivazione a $L\le 0{,}9\,C_{d-1}$, per il resto della seduta e la seduta successiva.
- **Coorte OPEN($d$):** niente short se la restrizione è attiva su $d$ per un'attivazione di $d-1$ ($L_{d-1}\le0{,}9C_{d-2}$).
- **Coorte CLOSE($d$):** niente short se $L_d\le0{,}9C_{d-1}$ oppure se c'è l'attivazione di $d-1$.
- Il minimo giornaliero $L_d$ include gli scambi dopo le 15:30, un leggero look-ahead che però va **nella direzione prudente** (più restrizioni).
- La regola reale consente lo short sopra il best bid; vietarlo del tutto è una semplificazione prudente.

### C.5 Costo atteso contro effetto atteso (napkin)

- **Orizzonte h = 1.** Round trip per posizione ≈ $2h_i$ + 2 commissioni. Con $h_i$ fra 2 (pavimento, large cap) e 15 bps (da misurare) sono **6–32 bps**, pagati ogni seduta (turnover ≈ 2 per unità di capitale lorda al giorno), contro un effetto lordo implicito nel paper di **7–17 bps**. Il paper perde tutto a 20 bps round trip. Netto plausibile a h = 1: da −25 a +11 bps, cioè **vicino a zero o negativo**.
- **Orizzonte h = 5 (primario dal 2026-11-06).** Lo stesso round trip è ripartito su 5 sedute: **1,2–6,4 bps per seduta** per unità di capitale lorda (turnover ≈ 0,4). La scelta di h = 5 deriva da questa analisi dei costi ed è stata fatta **prima di vedere alcun dato di rendimento**.
- **Napkin del lordo a h = 5** (ipotesi, non misura). Si assume 17 bps al giorno lordi nella prima seduta (§1.3) e, dal decadimento dopo 2 giorni citato in §E (34 → 19 bps; **non riletto in questa sessione**), 17 · 19/34 ≈ 9,5 bps nella seconda; terza–quinta seduta fra 0 e 9,5. Il lordo medio per seduta nella finestra di detenzione è allora **5–11 bps** sull'intero campione e **2–5 bps** al livello decaduto del 2024 (fattore 7/17). Netto: **da −1 a +10 bps** (intero campione), **da −4 a +4 bps** (livello 2024). Questo lordo è probabilmente un **tetto**: è tarato su CRSP intero, mentre circa due terzi dei titolo-asta sono large cap, dove H2 prevede un effetto minore.
- **Confronto con la potenza (§E).** Il netto centrale del napkin (≈ +4 bps, intervallo −1…+10) sta sotto l'MDE di base dell'holdout (9,3 bps; 5–19 secondo σ) e solo l'estremo ottimistico lo raggiunge: la lettura onesta resta «edge = 0 ± X». h = 1 e h = 2 restano come secondari (SR4, SR5) per misurare il profilo del drift.

---

## D. Scorer

### D.1 Gemini (`gemini-3.1-flash-lite`), tramite il servizio unico esistente

- **Modello.** Scorer primario `gemini-3.1-flash-lite` (id stabile, GA), **lo stesso** per Stadio 2 (storico) e Stadio 3 (live). Cutoff delle conoscenze **gennaio 2025** secondo la model card (citata dall'utente; V2): 5 mesi prima dell'inizio dello sviluppo e 11 prima dell'holdout (§2.2). Chiamabile con la chiave dell'utente, verificato dall'utente il 2026-11-06. `gemini-2.5-flash`, previsto in origine, **non è disponibile** per la chiave (V3) e il Lettore non lo usa.
- **Dove.** Un **modo aggiuntivo** di `services/quant_agent.QuantAgentService`, sul modello di `elfo_explain_stream`, solo aggiunte. Si chiamerà per esempio `score_headlines(items, *, model, prompt_version)`, con la costante `NEWS_SCORER_SYSTEM_INSTRUCTION`. Il modello è un parametro della chiamata (oggi il servizio lo fissa per istanza: è un'aggiunta, da verificare in R3). Nessun secondo servizio Gemini.
- **Isolamento.**
  - Nessuna scrittura su `journal/entries.json`;
  - nessun contesto dell'Oraculum;
  - nessun dato di prezzo nel prompt.
- **Configurazione di generazione** (oggi il servizio non ne imposta):
  - `temperature = 0`;
  - output JSON;
  - `max_output_tokens` limitato;
  - thinking disattivato o a budget 0, se il modello lo consente. Sono **da verificare** in R3 la configurazione di thinking di 3.1 Flash-Lite e se `google-generativeai 0.8.6` accetta l'id e i parametri del modello 3.x; l'alternativa `google-genai 2.2.0` (già nei requirements) resterebbe dentro `services/quant_agent.py` (I12). Il thinking si fattura come output (V5).
- **Prompt** (`reader/prompts/reader_score_v1.md`, con hash). È il testo del paper adattato:
  - *«Is this headline good or bad for the stock price of {company} ({ticker}) in the short term?»*;
  - l'ingresso è **titolo + sommario** (nessun corpo: `content` è vuoto, V17); risposta YES / NO / UNKNOWN in JSON per `id`;
  - nessuna spiegazione richiesta: riduce i token, ed è una differenza dichiarata dal paper, che chiedeva una frase.
- **Lotti di 25 titoli per richiesta**, con ordine casuale a seed fisso.
  - **E6:** su 2.000 titoli di sviluppo estratti a seed, il punteggio singolo contro quello a lotto: concordanza e κ di Cohen. Se κ < 0,8 i lotti scendono a 5 (trial registrato; con lotti da 5 le richieste storiche salgono a 20k–74k, da riverificare contro i limiti).
- **Throughput** (ricalcolato per l'universo allargato). Ipotesi di **150 token di input** (titolo + sommario; prima 60, assunti per il solo titolo; la lunghezza dei sommari non è stata misurata) e 12 di output per voce, più circa 400 token di istruzioni per richiesta. Il corpo non è disponibile, quindi non entra nelle stime.
  - **Live:** 300–1.100 titoli grezzi al giorno (prima 100–400) → **12–44 richieste al giorno** (prima 4–16) in due finestre (prima delle 09:00 e delle 15:30).
  - **Storico:** sviluppo + holdout = 337 sedute → **101k–371k titoli** (prima 34k–135k), cioè **4,0k–14,8k richieste** (≈ 18–66 M token, prima 9–33: input 16,8–61,6 M, prima 7,7–28,2 M; output 1,2–4,5 M).
  - **Limiti di frequenza:** quelli di `gemini-3.1-flash-lite` sul progetto a pagamento non sono noti (V4) e vanno letti in AI Studio prima di R3. Il Batch è l'opzione per lo storico se i limiti sincroni fossero stretti (disponibilità per questo modello: da verificare).
- **Costo** (segnaposto V5, prezzi di 2.5 Flash; quelli di 3.1 Flash-Lite sono da verificare).
  - **Storico, Batch:** da 16,8 M × 0,15 + 1,2 M × 1,25 ≈ **4,0 USD** a 61,6 M × 0,15 + 4,5 M × 1,25 ≈ **14,9 USD** una tantum (prima 2,7–9,8).
  - **Live, prezzo standard:** ≤ 1.100 titoli × 21 sedute ≈ 23k titoli al mese → ≈ 3,8 M token di input (prima 1,8 M) e 0,28 M di output ≈ **1,9 USD al mese** per modello (prima 1,2).
  - Con un margine di 10× restano sotto i 150 USD una tantum e i 20 USD al mese (prima 100 e 12).
- **Decisione 2026-11-06: fatturazione abilitata su un progetto Google SEPARATO con tetto di spesa; la chiave sta solo sull'host del Lettore** (variabile d'ambiente `GEMINI_API_KEY` di quell'host; il resto dell'app, sull'host di Elfo, non ha questa chiave). Con la fatturazione il progetto passa al tier a pagamento e l'uso diventa "Paid Service" per i termini sui dati (V6); i suoi limiti vanno letti in AI Studio (V4). **Da verificare:** se il «tetto di spesa» è un blocco rigido o solo un avviso (i budget di Google Cloud di norma avvisano e non bloccano). Sul free tier gli input possono essere letti da revisori umani: i titoli sono pubblici, ma la licenza Benzinga sull'invio a terzi è **da verificare** (J3′).
- **Disponibilità.** Se `gemini-3.1-flash-lite` venisse ritirato durante l'epoca, l'evento è registrato e i giorni senza punteggio valgono $\sigma=0$ (nessuna posizione). **Nessuna sostituzione con un altro modello dentro l'epoca**: sarebbe un'epoca nuova. La data di ritiro annunciata, se esiste, deve cadere dopo T = 120 (2027-06-11): da verificare (J2′).
- **Perché non un modello con cutoff più tardo nello Stadio 2.** `gemini-3.8-flash` (cutoff marzo 2026, parziale, V16) renderebbe contaminati i primi mesi dell'holdout (2026-01 → 2026-03 cadrebbe prima del cutoff) o lo accorcerebbe; per questo è usato solo live (§D.1b).

### D.1b `gemini-3.8-flash` (secondario, solo live)

- **Scopo.** Ipotesi di soglia di capacità (H4): il modello più capace della famiglia, confrontato in coppia con 3.1 Flash-Lite sulle stesse aste (SR3d, solo Stadio 3).
- **Solo live, mai nello Stadio 2.** Il cutoff di marzo 2026 (parziale, V16) cade dentro l'holdout (2026-01 → 2026-10): un punteggio storico sarebbe contaminato. Non si punteggia nessuno storico con questo modello e non esistono trial di sviluppo per esso (guardia: invariante I16). Nell'epoca live (dal 2026-12-18) il cutoff è anteriore di 9 mesi.
- **Stesso prompt, schema, modo del servizio e persistenza** (I13, `scorer_id` distinto), nessun adattamento del prompt. La dimensione dei lotti è quella fissata sul 3.1 Flash-Lite: E6 non viene ripetuto per 3.8 (dichiarato).
- **Ombra.** Book G38 con h = 5 e le stesse regole; non entra in P1 né nella regola di accesso allo Stadio 3 (§2.4). Il controllo casuale resta tarato sulla distribuzione di sviluppo di 3.1 Flash-Lite.
- **Disponibilità e prezzi** per la chiave dell'utente: **da verificare** (V16, J2′). Se il modello non è disponibile alla prova generale, G38 e SR3d non esistono: nessuna sostituzione. Il costo live raddoppia circa (≈ 1,2 USD al mese al segnaposto V5; prezzo di 3.8 non noto).

### D.2 `elfo-qwen2.5-14b` locale ("sotto soglia")

- Stesso prompt e stesso schema, tramite `services/local_llm.py` (riuso **senza modifiche**).
- `temperature 0` già nel Modelfile; seed fisso nelle opzioni.
- Fingerprint `digest|ollama-versione` registrato e pinnato nel protocollo.
- Il modello derivato non va ricreato né aggiornato: lo usa Elfo.
- **Throughput.** Misura citata in `SNIPER_V2_DESIGN.md`: 11–14 tok/s di generazione su RTX 5060 8 GB.
  - Con 12 token di output per titolo e l'elaborazione del prompt a lotti: circa 1–1,5 s per titolo → **101k–371k titoli in 28–155 ore di GPU** (prima 10–55); con il sommario il prefill cresce: stima non ricalcolata, da misurare in R3;
  - live: 300–1.100 titoli in 5–28 minuti. Il caso alto è al limite della finestra di 30 minuti prima delle 09:00: la GPU a noleggio deve essere più veloce della RTX 5060 (da misurare, J4′), altrimenti Qwen salta la coorte ($\sigma=0$, contata).
- **Dove gira (decisione 2026-11-06).** Su una **GPU a noleggio** (pod), sia per lo storico sia per il live; **mai sul laptop di Elfo** durante l'epoca v4 (2026-11-16 → 2026-12-17; job alle 10:33–15:33 e alle 17:30/19:00 NY, `OLLAMA_NUM_PARALLEL=1`). Il throughput di 11–14 tok/s sopra è quello della RTX 5060 locale; quello della GPU a noleggio è **da misurare** (fornitore e tipo di GPU: J4′).

### D.3 Loughran–McDonald

- Dizionario Master (anno e file da fissare, hash; licenza da verificare, V14).
- Si tokenizza il testo di ingresso (titolo + sommario, lo stesso dello scorer) in maiuscolo, $P$ e $N$ sono i conteggi di parole positive e negative; $S=\operatorname{sgn}(P-N)$; 0 se $P=N$.
- Deterministico.

### D.4 Controllo casuale

$s_j=F^{-1}(u_j)$, dove:
- $u_j$ = sha256(`source_id` ‖ `seed`) normalizzato in [0,1);
- $F$ = distribuzione empirica dei punteggi Gemini **di sviluppo**, congelata.

Mantiene le dimensioni delle gambe e non usa informazione.

### D.5 Determinismo e versioni

- Ogni richiesta e risposta è persistita (`data/reader_scores.db`):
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
| Gemini 3.1 Flash-Lite | 12–44 (lotti da 25) | < 2 min | ≈ 0,06 USD al giorno (segnaposto V5) |
| Gemini 3.8 Flash (ombra) | 12–44 | < 2 min | prezzo da verificare (V16) |
| Qwen 14B | 12–44 | 5–28 min di GPU | elettricità o ore del pod |
| LM, casuale | — | < 1 s | 0 |

---

## E. Potenza

**Metodo.** È lo stesso di `measure_v4`: $\text{MDE}=(z_{0,975}+z_{0,80})\,\mathrm{SE}_{\text{HAC}}=2{,}8016\,\hat\sigma/\sqrt T$ nel caso di serie incorrelata, con $\hat\sigma$ deviazione standard per seduta di $\nu_d$. **A h = 5 la serie è in tempo di calendario con finestre di detenzione sovrapposte** (§A.2): `mean_test` usa il lag $\max(\lfloor 4(T/100)^{2/9}\rfloor,4)$ e l'SE HAC può superare quello incorrelato. La tabella usa la formula incorrelata e una riga di stress con SE × 1,3 (ipotesi).

**Ipotesi su σ a h = 5.** Il caso h = 1 di partenza era σ = 100 bps (il paper implica ≈ 91 bps per unità di capitale lordo con 20+ titoli per gamba). Si modella $\sigma^2=\sigma_{\text{idio}}^2+\sigma_{\text{com}}^2$. A h = 5 il capitale è ripartito su ~5 volte più posizioni contemporanee (fino a 10 coorti vive): la componente idiosincratica scala come $1/\sqrt h$; la componente comune (gambe vuote ⇒ esposizione netta, mercato, rendimenti ON delle posizioni tenute) non si diversifica. Con 20–60 titolo-asta per seduta (versione precedente) si assumevano $\sigma_{\text{idio}}=45$ (=100/√5) e $\sigma_{\text{com}}\approx40$, cioè σ ≈ 60.

**Con l'universo allargato** i titolo-asta per seduta sono 60–160 (punto medio ≈ 110 contro ≈ 40, fattore ≈ 2,75): $\sigma_{\text{idio}}$ scende di $\sqrt{2{,}75}\approx1{,}66$ a ≈ 27 bps (si ignora la minore volatilità delle large cap: direzione prudente), $\sigma_{\text{com}}$ resta 40, quindi $\sigma\approx\sqrt{27^2+40^2}\approx48$. Casi: **σ = 48** base, **27** (solo scala idiosincratica) e **100** (nessun guadagno di diversificazione: estremo prudente, invariato; prima 45 / 60 / 100). **Sono ipotesi**: σ verrà ristimata sullo sviluppo; la ristima è permessa perché usa la varianza e non la media, e l'MDE viene congelato prima dell'apertura del lucchetto.

| Finestra | T | MDE (σ = 27) | MDE (σ = 48) | MDE (σ = 100) |
|---|---|---|---|---|
| Live | 20 | 16,9 | 30,1 | 62,6 |
| Live | 60 | 9,8 | 17,4 | 36,2 |
| Live | 120 | 6,9 | 12,3 | 25,6 |
| Sviluppo (riferimento) | 128 | 6,7 | 11,9 | 24,8 |
| **Holdout** | **209** | **5,2** | **9,3** | **19,4** |
| Holdout, stress SE × 1,3 | 209 | 6,8 | 12,1 | 25,2 |

Valori in bps per seduta (per unità di capitale del book), α = 0,05 a due code, potenza 0,80. Serie non sovrapposta (E12): con blocchi di 5 sedute, $T_b=41$ nell'holdout, $\sigma_b\approx\sqrt5\,\sigma$ e MDE per seduta 5,3 / 9,4 / 19,6 bps (stessi valori della tabella se i rendimenti giornalieri sono incorrelati, ma con soli 41 punti l'SE è meno preciso).

**Book secondario h = 1** (SR4). Stesso modello ($\sigma_{\text{idio}}\approx91{,}7/1{,}66\approx55$, $\sigma_{\text{com}}=40$ ⇒ 68), σ = 55 / 68 / 100 (prima 70 / 100 / 150; l'estremo prudente 100 è il vecchio caso base): MDE holdout 10,7 / 13,2 / 19,4 bps; live T = 20 / 60 / 120: 42,6 / 24,6 / 17,4 bps con σ = 68 (62,6 / 36,2 / 25,6 con σ = 100).

**Contrasti di taglia SR1a e SR1b** (a h = 5, differenza fra due book per bucket; si assume che la componente comune si cancelli e che le idiosincratiche siano indipendenti). Con ≈ 10–30 titolo-asta per seduta nei bucket small e mid (punto medio 20) e ≈ 40–100 nel large (punto medio 70): $\sigma_{\text{idio}}\approx45\sqrt{40/20}\approx64$ (small, mid) e $45\sqrt{40/70}\approx34$ (large), da cui σ delle differenze ≈ 90 (small − mid) e ≈ 72 (mid − large). MDE nell'holdout ≈ **17 e 14 bps** (ipotesi). Potenza bassa: un contrasto di taglia plausibile (pochi bps) non è rilevabile; l'esito atteso è «= 0 ± ~15 bps».

**IC (SR6, SR7).** Con sd giornaliera dell'IC ipotizzata a 0,19 (nulla di Spearman ≈ $1/\sqrt{n-1}$ con n ≈ 30 titoli per asta, il limite basso dell'intervallo 60–160 titolo-asta per seduta; legami e correlazione trasversale non inclusi; prima 0,25 con una sezione più piccola), l'MDE nell'holdout è 2,8016 · 0,19/√209 ≈ **0,037**. Il rendimento di detenzione a h = 5 sovrappone le osservazioni di sedute vicine: l'SE dell'IC usa lo stesso lag HAC.

**Fonti di varianza.**
1. Rumore idiosincratico di poche posizioni (dominante; ridotto a h = 5).
2. Gambe vuote ⇒ esposizione netta al mercato quel giorno.
3. Correlazione trasversale (giorni di notizie macro, stagione degli utili).
4. Autocorrelazione (HAC) e sovrapposizione delle coorti.
5. Variabilità dei costi.
6. Variabilità del numero di notizie (stagione degli utili contro agosto e dicembre).

**Lettura onesta.** Effetti lordi impliciti nel paper: 17 bps (intero periodo) e 7 bps (2024) a h = 1; a h = 5 il napkin di §C.5 dà **netti da −4 a +10 bps per seduta**, con il lordo probabilmente un tetto (due terzi dei titolo-asta sono large cap). L'MDE dell'holdout a h = 5 è **≈ 5–19 bps (9,3 con σ = 48)**:
- la finestra rileva solo un edge netto ≥ ~9 bps per seduta (da ~5 a ~19 secondo σ);
- un edge della taglia del paper decaduto non è distinguibile da zero né nell'holdout né in 120 sedute live (MDE 7–26 bps);
- «edge = 0 ± ~9 bps» è l'esito più probabile ed è un risultato valido.

h = 5 ha costi per seduta ~5 volte minori di h = 1 e una σ più bassa per la diversificazione; il paper ne mostra però il decadimento dopo 2 giorni (34 → 19 bps).

---

## F. Invarianti (enunciati verificabili da test)

| # | Enunciato | Test |
|---|---|---|
| I1 | Ogni riga grezza ha `created_at` tz-aware in UTC e `received_utc`. Nel live, una voce con `received_utc` > $D(a)-\delta$ non entra mai nella coorte $a$ | voce sintetica arrivata 1 s dopo la scadenza: assente dalla coorte |
| I2 | La mappa $a(j)$ è monotona, rispetta le mezze giornate (scadenza 12:30), weekend, festivi e i **cambi d'ora** (marzo e novembre: date note per US/Eastern contro UTC) | tabella di casi, compresi 2025-11-02 e 2026-03-08 |
| I3 | Nessun titolo con $t_j<$ `safe_start` (2025-07-01) entra in un campione valutato | iniezione di una voce del 2025-06-30 |
| I4 | Il costruttore del prompt accetta solo (`ticker`, `company`, `headline`, `summary`, `id`); nessun campo numerico di prezzo o rendimento esiste nel suo tipo d'ingresso; i titoli che soddisfano il filtro dei movimenti di prezzo sono esclusi | verifica di tipo e firma; test sull'espressione regolare con casi positivi e negativi |
| I5 | Decisioni, universo, spread e ADV di $d$ dipendono solo da sedute $<d$ e da notizie con $D(a)$ superata. Perturbare i prezzi da $d$ in poi lascia identici coorti e pesi | test di neutralità (come N1 di Elfo) |
| I6 | Con il lucchetto chiuso, ogni funzione che unisce rendimenti all'holdout solleva `HoldoutLockedError`; `open` riesce una volta; il secondo `open` viene rifiutato; il registro ha esattamente un evento `holdout_open` | test sul lucchetto |
| I7 | Il registro è append-only (trigger su `UPDATE`/`DELETE` → abort), la catena di hash si verifica, ogni valutazione scrive la riga prima di restituire la statistica | test sul registro |
| I8 | Sul pannello a intervalli $G=E+S+\text{TIMING}$ entro $10^{-12}$ e $\sum(R^{\text{net}}-R^{BH})=E+S+\text{TIMING}+\text{COSTI}$ entro $10^{-9}$, con ESECUZIONE $=0$ esatta; un book che compra solo la reazione ON non ha TIMING positivo | pannelli sintetici con soluzione nota |
| I9 | **Elfo v4 intatto.** Gli SHA-256 di `agent/agent_config_v2.json`, `agent/prompts/elfo_*_v2.md`, `agent/llm/Modelfile.elfo` e `agent/protocol/elfo_protocol_v{2,3,4}.json`, più il tree hash git di `models/allocation/` e `models/pulse/`, sono uguali ai valori registrati nel protocollo del Lettore al freeze. Il codice del Lettore non apre i database di Elfo (`agent_ledger*.db`, `agent_features*.db`, intraday, review, compute cache, `market_cache.db`) e non importa `agent.cycle_v2`, `agent.pulse`, `agent.governor`, `models.allocation`, `models.pulse` | hash; guardia sui path; scansione AST degli import |
| I10 | Nessun ordine: nessun import di API d'ordine (`ib_insync` order API, `alpaca.trading`, endpoint `/v2/orders`) in `reader/` e `research/` | scansione AST (come `test_sniper_no_orders.py`) |
| I11 | Nessuna chiave nel repo. Il Lettore si rifiuta di partire su un host marcato come host di Elfo (`READER_HOST_ROLE != "reader"` oppure il ledger v2 di Elfo presente nello stesso checkout) | scansione dei segreti; test della guardia |
| I12 | Servizio Gemini unico: nessun import di `google.generativeai` o `google.genai` fuori da `services/quant_agent.py`; i modi esistenti hanno system instruction invariate (hash); il modo del Lettore non chiama `advisor_journal` | AST + hash + spia |
| I13 | Ogni punteggio ha `scorer_id`, `prompt_sha256`, il modello richiesto e la `model_version` restituita; nessun punteggio è sovrascritto; un cambio di `model_version` genera un evento | test sullo store |
| I14 | Il controllo casuale è una funzione pura di (`source_id`, seed) | test di determinismo |
| I15 | Il protocollo congelato rifiuta configurazione, prompt, filtri, dizionario, snapshot d'universo o fingerprint diversi (`--check`) | come `test_sniper_protocol.py` |
| I16 | `gemini-3.8-flash` non punteggia mai una voce con data anteriore all'inizio dell'epoca live (2026-12-18) e non compare in nessuna finestra di sviluppo o holdout; nessun trial di sviluppo lo cita | test sulla guardia di finestra; scansione del registro dei trial |
| I17 | Solo le voci con `raw_json.source == "benzinga"` entrano in coorti, punteggi aggregati $S_{i,a}$ e P1; `"fiscal.ai"`, `""` e ogni altro valore sono archiviati, contati, mai mescolati al primario; un valore di `source` mai visto genera un evento nel registro e resta escluso finché un emendamento non lo ammette. Nessuna coppia (titolo, mese) segnalata da §B.5 entra nell'universo | voci sintetiche con `source` benzinga / fiscal.ai / `""` / nuovo: solo la prima nella coorte; evento alla comparsa del valore nuovo; coppia segnalata assente dall'universo |

---

## G. Infrastruttura e segreti

- **Host di Elfo** (laptop Windows condiviso, WSL2). **Nessuna chiave API.** Non ospita il demone del Lettore, né le sue chiavi, né il suo database. Ollama resta riservato a Elfo per tutta l'epoca v4.
- **Host del Lettore (decisione 2026-11-06): un piccolo VPS Linux sempre acceso.** Le finestre di decisione sono 08:30–09:00 e 15:00–15:30 NY (14:30–15:00 e 21:00–21:30 a Roma; un'ora prima, 13:30–14:00 e 20:00–20:30, nelle settimane in cui l'ora legale USA e quella UE non coincidono) e lo stream deve girare in continuo per $t^{rx}$. Procedura di installazione: `docs/reader/OPERATIONS.md`.
- **Segreti solo come variabili d'ambiente sull'host** (per esempio un `EnvironmentFile` con permessi 600 letto dall'unità systemd, mai nel repo né nel checkout):
  - `ALPACA_API_KEY_ID`, `ALPACA_API_SECRET_KEY`;
  - `GEMINI_API_KEY` del progetto separato con fatturazione (J1′);
  - `READER_EDGAR_USER_AGENT` (non è un segreto ma è personale).

  Lo User-Agent di EDGAR è il valore di configurazione `edgar.user_agent`, `null` nel repo; l'utente lo imposta sull'host (variabile `READER_EDGAR_USER_AGENT`, che prevale sul valore di file). **Finché è `null` EDGAR è disabilitato** e gli altri flussi continuano.
- **Processo, configurazione, database e protocollo propri:**
  - `python -m reader.daemon` con `BlockingScheduler` proprio e filelock;
  - `backend/reader/reader_config.json` (pydantic strict);
  - `data/reader_news.db`, `data/reader_scores.db`, `data/reader_ledger.db` e `data/research/trials.db` (git-ignored);
  - `backend/agent/protocol/reader_protocol_v1.json` (dalla bozza).
- **Fisso:** nessuno scheduler in `server.py`, nessuna rotta nuova durante lo Stadio 2. Un'eventuale stanza in sola lettura viene dopo.

---

## H. Slice di implementazione (sessioni Claude Code separate)

Vale per tutti gli slice:
- codice in `backend/reader/` (specifico) e `backend/research/` (riusabile);
- test in `backend/tests/test_reader_*.py` e `test_research_*.py`;
- nessun file di Elfo, Sniper o di protocolli esistenti viene modificato. L'unica eccezione è il modo aggiuntivo di `services/quant_agent.py` in R3, solo aggiunte, protetto da I12;
- prima di ogni push: `cd backend && ../venv/bin/pytest tests/test_reader_*.py tests/test_research_*.py tests/test_agent_v2_protocol_v4.py -q` e `../venv/bin/flake8 reader research`.

| Slice | Modello · effort | Contenuto | File | Test |
|---|---|---|---|---|
| **R1** (subito) | Sonnet 5.5 · medium | Archiviatore live **implementato su `feat/reader-archiver`**: stream WebSocket Alpaca News + polling REST per il recupero dei buchi a ogni (ri)connessione; poller EDGAR 8-K (disabilitato finché lo User-Agent è `null`); store SQLite WAL append-only (`source_timestamp`, `receive_timestamp`, simboli, `raw_json`, sha256), tabella a parte per eventi di connessione e buchi; configurazione strict; segreti solo da ambiente; CLI `python -m reader.archiver run\|backfill\|status`; unità systemd utente | `reader/archiver/{alpaca_news,edgar,store,__main__}.py`, `reader/reader_config.json`, `deploy/systemd/reader-archiver.service`, `docs/reader/OPERATIONS.md` | I1 (timestamp), I10; append-only; riconnessione + backfill; nessuna chiave nei log |
| **R2** | Sonnet 5.5 · medium | Loader storico 2025-07-01 → 2026-10-30 (paginazione, limiti di frequenza); EDGAR 8-K con User-Agent da configurazione (rifiuto se `null`); snapshot mensili dell'universo point-in-time; sorgente di prezzo unica (test di presenza dei delistati) + azioni societarie; spread AR/CS; report di sopravvivenza $\phi$; filtri di sorgente (`benzinga`), pertinenza, movimento di prezzo e deduplica; **controllo di qualità della copertura 2025-07 → oggi (§B.5)**: conteggi per titolo-mese e per valore di `source`, zeri non spiegati, esclusioni, rapporto | `reader/{news_history,edgar,universe,prices,costs,filters,dedup}.py` | I2, I3, I4 (filtro), I17; determinismo dell'universo; AR/CS su serie sintetiche; copertura su pannello sintetico con buchi iniettati (Z1, Z2, Z3) |
| **R3** | Sonnet 5.5 · high | Scorer: modo aggiuntivo Gemini in `quant_agent` (modello come parametro: 3.1 Flash-Lite; 3.8 Flash solo live, rifiutato su finestre storiche; temperatura 0, JSON, thinking off se possibile, `model_version`); Qwen via `local_llm` (fingerprint); LM; casuale; prompt v1; persistenza di richieste e risposte; lotti + E6; punteggio storico (sviluppo + holdout: solo punteggi) | `services/quant_agent.py` (solo aggiunte), `reader/prompts/reader_score_v1.md`, `reader/{scorers,score_store}.py` | I4, I12, I13, I14; mock dell'SDK; nessuna scrittura sul journal |
| **R4** | Sonnet 5.5 · high | Harness: mappa di timing, coorti, book a capitale 1, costi (spread, commissione, prestito, Rule 201, esclusioni dallo short), cap di partecipazione; registro dei trial e lucchetto generici | `reader/{timing,book,harness}.py`, `research/{trial_registry,holdout_lock}.py` | I2, I5, I6, I7; casi di Rule 201 e di gambe vuote |
| **R5** | **Opus 5.5 · high** (parte formale) | Misura: pannello a intervalli → `decompose(W,R,WBH)`, $\nu_d$, P1, famiglia SR con BH, esplorativi, DSR con $N$ e $N_{\text{eff}}$, MDE, IC; report markdown + JSON; `holdout_report.json` | `research/{interval_panel,dsr}.py`, `reader/{measure,report}.py` | I8; DSR contro valori di riferimento calcolati a mano; T < 60 descrittivo |
| **R6** | Sonnet 5.5 · high | Demone live in carta (finestre 08:45/09:00 e 15:20/15:30 NY, EOD dopo le 18:00 NY), ledger proprio, prova generale; replay deterministico con digest | `reader/{daemon,live_book}.py` | I1, I5, I9, I10; replay ⇒ digest identico |
| **R7** | Sonnet 5.5 · low | Freeze: dalla bozza a `reader_protocol_v1.json` con tutti gli hash (config, prompt, filtri, dizionario, universo, moduli, fingerprint, modelli) + `--check` | `agent/protocol/reader_protocol_v1.json`, `reader/protocol.py` | I15 |

---

## I. Calendario (obiettivo: app operativa il 2026-12-18)

| Date (2026) | Passo |
|---|---|
| 11-09 → 11-10 | **R1 attivo**: l'archivio live parte (servono account e chiave Alpaca: J3′) |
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

## J. Questioni ancora aperte

Le decisioni del 2026-11-06 hanno chiuso J1 (progetto Gemini separato), J4 (Qwen su GPU a noleggio), J5 (VPS), J6 (regola di accesso allo Stadio 3), J7 (book da 1 mln a h = 5, 200k a h = 1, pavimento 5 mln), J8 (long/short primario, solo long come variante), J9 (modello Gemini: `gemini-2.5-flash`, sostituito il 2026-11-06 (b) da `gemini-3.1-flash-lite`) e J11 (universo: ampliato il 2026-11-06 (b) a S&P 500 ∪ Nasdaq-100 ∪ S&P 400 ∪ S&P 600, ricostruito ogni mese). Restano solo le voci seguenti.

| # | Voce ancora aperta | Chi | Nota |
|---|---|---|---|
| J1′ | **Tetto di spesa** del progetto Google separato: blocco rigido o solo avviso? | utente | Verificare nella console. Fino ad allora il limite reale è il costo atteso (< 100 USD una tantum per lo storico, < 12 USD al mese live per modello, con margine 10×; §D.1) |
| J2′ | **`gemini-3.1-flash-lite`:** model card (URL; cutoff gennaio 2025 da rileggere), limiti di frequenza e prezzi del progetto a pagamento (V4, V5), data di ritiro annunciata (deve cadere dopo T = 120, 2027-06-11), supporto di JSON e thinking nell'SDK `google-generativeai 0.8.6`. **`gemini-3.8-flash`:** disponibilità per la chiave, prezzi, cutoff (V16). Restrizioni SEE/UK/CH sui servizi non pagati (V7) irrilevanti solo se la fatturazione è attiva (da confermare) | utente | Prima di R3. Se un modello non fosse disponibile, lo studio non passa a un altro modello (nuova epoca); per 3.8 il book G38 semplicemente non si apre |
| J3′ | **Account Alpaca** in apertura. **Termini Benzinga/Alpaca da controllare**, perché i titoli sono inviati a Google (Gemini), a un LLM su GPU a noleggio e archiviati a tempo indeterminato. Le clausole non sono state lette (documentazione non raggiungibile); le quattro da individuare nel contratto dati Alpaca / nei termini di Benzinga sono: (1) *ambito d'uso consentito* (personale/non commerciale/interno contro uso professionale o «non-display»); (2) **divieto di ridistribuzione, ritrasmissione o ripubblicazione a terzi** («further dissemination»), che riguarda l'invio dei titoli all'API di Google e al pod GPU; (3) **divieto o limiti sull'uso dei contenuti con sistemi di intelligenza artificiale / dati derivati** (addestramento, elaborazione da parte di terzi); (4) **conservazione dell'archivio oltre la durata dell'abbonamento** e pubblicazione di risultati derivati (l'archivio è append-only e non si cancella) | utente | Se (2) o (3) lo vietano: ripiego EDGAR-only (solo 8-K, timestamp ufficiali). L'archiviatore R1 non invia i titoli a nessuno: la verifica serve prima di R3 |
| J4′ | **GPU a noleggio** per Qwen 14B: fornitore, tipo di GPU, costo orario; data di rilascio e cutoff dei pesi Qwen2.5 (V8) | utente | Prima di R3. Mai sul laptop di Elfo durante l'epoca v4 |
| J5′ | **VPS**: fornitore e dimensione (Ubuntu LTS, fuso UTC); installazione secondo `docs/reader/OPERATIONS.md` | utente | Serve entro il 2026-11-09 per avviare R1 |
| J10′ | **User-Agent di EDGAR** (nome + contatto): l'utente lo imposta sull'host in `READER_EDGAR_USER_AGENT` (o nella configurazione locale); `null` nel repo, EDGAR disabilitato finché è `null` | utente | — |
| J12 | **σ a h = 5 e numero di posizioni per seduta**: ipotesi (§E), da misurare in R1–R2 e sullo sviluppo | Claude (R2, R5) | L'MDE si congela prima dell'apertura del lucchetto |
| J13 | **Verifiche esterne V12–V15 e le restanti «da verificare» di §0.2** (Rule 201, liste storiche S&P 500/400/600 e Nasdaq-100, holdings iShares (IVV, IJH, IJR) e QQQ, licenza Loughran–McDonald, cutoff MOO/MOC) | Claude (R2) | Da risolvere o dichiarare prima del freeze «stage2» |
| J14 | **Advisor dell'app** (`services/quant_agent.py`): il default è `gemini-2.5-flash` (`_DEFAULT_MODEL_NAME`; override con `GEMINI_MODEL`), che per la chiave dell'utente non è disponibile (V3). **Da controllare** se la `GEMINI_API_KEY` del backend (host di Elfo; non quella del progetto separato del Lettore) ha ancora accesso al modello, senza stampare la chiave: `curl -s -o /dev/null -w '%{http_code}\n' -H "x-goog-api-key: $GEMINI_API_KEY" https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash` (200 = accessibile, 404 = no). **Se non lo ha, PR separata e futura** con il cambio minimo: o sola configurazione (`GEMINI_MODEL=gemini-3.1-flash-lite` in `backend/.env`, nessun codice), o la costante `_DEFAULT_MODEL_NAME` più le righe che citano il default (`CLAUDE.md` righe 114 e 270, `docs/ops/LOCAL_SETUP.md`, `.claude/skills/sme-architecture/SKILL.md`) dopo aver controllato che `google-generativeai` accetti l'id. Resta il vincolo «non passare ai modelli Pro» (fatturazione dell'app non abilitata). **Nessun codice cambia ora.** Il cambio non riguarda il Lettore (modello passato per parametro, §D.1) ma cambia il modello che scrive le previsioni del journal: va annotata la continuità di `journal/advisor_verification.py` | utente (controllo), Claude (PR) | Indipendente dal calendario del Lettore |
| J15 | **Esclusione ex post dei titolo-mese con zeri non spiegati** (§B.5): dipende dall'assenza di notizie, non nota ex ante; effetto su P1 da misurare (E14) | Claude (R2) | Regola e soglie Z1–Z3 sono proposte non calibrate; da congelare prima dello Stadio 2 |
| J16 | **Transizione Benzinga → fiscal.ai** (V17): quota per settimana e bucket da ottobre 2026; se il flusso primario live si assottiglia, decisione dell'utente su sorgente e calendario | utente, Claude (R2) | Nessuna sorgente nuova entra nel primario senza emendamento (§B.1, I17) |

---

## Changelog 2026-11-06 (a)

Decisioni dell'utente applicate a questo documento e a `reader_protocol_v1.draft.json` (stato invariato: bozza, senza hash):

1. **Orizzonte primario h = 5 sedute**; h = 1 e h = 2 diventano secondari (SR4, SR5). Motivazione: scelto dall'analisi dei costi di §C.5 (round trip 8–32 bps contro 7–17 bps lordi impliciti a h = 1), **prima di vedere alcun dato**. Ricalcolati: capacità (cap di partecipazione ≤ 1% ADV, anche aggregato per titolo), book (1 mln USD a h = 5; 200k a h = 1; 400k a h = 2) e tabella MDE di §E (serie in tempo di calendario con finestre sovrapposte, HAC con lag ≥ h − 1; la serie non sovrapposta è la sensibilità E12). Corretta l'affermazione precedente che la serie a coorti fosse non sovrapposta anche per h > 1 (§A.2).
2. **Regola dello Stadio 3 pre-registrata:** si va in live se e solo se la stima puntuale di P1 nell'holdout, al netto dei costi, è > 0 (significatività non richiesta); altrimenti si documenta il nullo e lo studio si chiude (§2.4).
3. **Gemini:** `gemini-2.5-flash`, fatturazione su progetto Google separato con tetto di spesa, chiave solo sull'host del Lettore. Limiti free riportati dall'utente (user-reported, to verify): RPM 10–15, TPM 250k, RPD 250–1000, reset giornaliero, nessun limite settimanale o mensile. Disponibilità del modello per l'account: da confermare.
4. **Qwen 14B** su GPU a noleggio; mai sul laptop di Elfo durante l'epoca v4.
5. **Host del Lettore:** VPS Linux sempre acceso; segreti solo come variabili d'ambiente sull'host.
6. **Long/short primario**, variante solo long; universo S&P 400 ∪ S&P 600 ricostruito ogni mese.
7. **EDGAR:** User-Agent impostato dall'utente sull'host, `null` nel repo, EDGAR disabilitato finché è `null`.
8. **Alpaca:** account in apertura; clausole Benzinga da controllare elencate in J3′.
9. **Sezione J** ridotta alle sole voci aperte.
10. **Percorsi** (allineamento a R1): codice del Lettore in `backend/reader/` (nessun import da `agent/`), database `data/reader_news.db`, `data/reader_scores.db`, `data/reader_ledger.db`, prompt in `reader/prompts/`; il file di protocollo resta in `backend/agent/protocol/`.

---

## Changelog 2026-11-06 (b)

Decisioni dell'utente applicate a questo documento e a `reader_protocol_v1.draft.json` (stato invariato: bozza, senza hash). Base: `origin/main` con PR #15 e #16.

1. **Scorer primario `gemini-3.1-flash-lite`** (id stabile GA; cutoff gennaio 2025 secondo la model card, citata dall'utente; chiamabile con la chiave dell'utente, verificato dall'utente il 2026-11-06), lo stesso per Stadio 2 e Stadio 3. `gemini-2.5-flash` **non è disponibile** per la chiave (HTTP 404, «no longer available to new users»): sostituito ovunque nel Lettore (V2–V5, §1.4, §2.2, §D.1, J2′).
2. **Finestra storica:** inizio invariato al **2025-07-01**. La regola passa da «dopo il più tardo fra cutoff e rilascio» a «dopo il cutoff dichiarato, con almeno 5 mesi di margine»; la data GA non è richiesta. Giustificazione in §2.2 (margine di 5 mesi sul cutoff dichiarato, holdout a 11 mesi dal cutoff, E8). Sviluppo (128 sedute), holdout (209), quarantena e date live invariati.
3. **`gemini-3.8-flash`** (cutoff marzo 2026, parziale) **solo come scorer secondario live** (book ombra G38, SR3d, invariante I16), mai nello Stadio 2 perché il cutoff cade dentro l'holdout; fuori da P1 e dalla regola di accesso allo Stadio 3 (§D.1b).
4. **Universo:** S&P 500 ∪ Nasdaq-100 ∪ S&P 400 ∪ S&P 600, point-in-time, ricostruito ogni mese (§B.3). **Bucket di taglia** large (S&P 500 o Nasdaq-100) / mid (S&P 400) / small (S&P 600) come dimensione di H2: SR1 diventa **SR1a** (small − mid) e **SR1b** (mid − large); E13 (small − large). La famiglia BH ha dieci membri nell'holdout e undici nel live.
5. **Ricalcoli** (tutte stime e ipotesi dichiarate, da misurare in R2/R5):
   - pool ≈ 1.500–1.550 titoli (prima ≤ 1.000); dopo i filtri ≈ 1.200–1.470 (prima 700–950);
   - titolo-asta con notizie 60–160 per seduta (prima 20–60); titoli grezzi 300–1.100 per seduta (prima 100–400);
   - richieste Gemini: live 12–44 al giorno (prima 4–16); storico 101k–371k titoli e 4,0k–14,8k richieste (prima 34k–135k); costo al segnaposto V5 ≈ 2,7–9,8 USD una tantum e ≈ 1,2 USD al mese (prima ≈ 3,6 e 0,5); Qwen 28–155 ore di GPU storiche (prima 10–55), 5–28 minuti al giorno live;
   - capacità: pavimento di DV e book primario (1 mln USD) invariati; cap non binding per le large cap; costi di round trip 6–32 bps (prima 8–32), 1,2–6,4 bps per seduta a h = 5; netto del napkin −1…+10 bps (prima −1…+9), con il lordo probabilmente un tetto;
   - MDE: σ a h = 5 da 45 / 60 / 100 a **27 / 48 / 100** (più titoli per coorte, componente comune invariata); holdout T = 209: **5,2 / 9,3 / 19,4 bps** (prima 8,7 / 11,6 / 19,4); live T = 60 e 120 con σ = 48: 17,4 e 12,3 bps; book h = 1: σ 55 / 68 / 100; IC: 0,037 (prima 0,048); SR1a ≈ 17 bps e SR1b ≈ 14 bps (nuove stime).
6. **Voce aperta J14:** l'Advisor dell'app (`services/quant_agent.py`) ha ancora `gemini-2.5-flash` come default; controllare se la chiave del backend vi accede; in caso contrario, PR separata e futura con il cambio minimo. **Nessun codice è stato modificato.**
7. Rimosso un paragrafo duplicato in §C.3 (nessun cambio di contenuto).

---

## Changelog 2026-11-07

Misure dell'utente (V17) applicate a questo documento, a `reader_protocol_v1.draft.json` (stato invariato: bozza, senza hash) e a `docs/reader/OPERATIONS.md`. Nessun codice modificato.

1. **Sorgente.** Primario, Stadio 2 e coorti live usano solo `source == "benzinga"`; `fiscal.ai` è un flusso secondario separato, mai mescolato in P1; nuova invariante **I17**; regola per una sorgente che compare a studio avviato (evento dichiarato, esclusa dal primario finché non pre-registrata) in §B.1. Voci aperte J15, J16.
2. **Ingresso dello scorer = titolo + sommario** (`content` vuoto in 500/500 voci). Ricalcolo con 150 token di input per voce (prima 60, assunti per il solo titolo; ipotesi, sommari non misurati): storico 18–66 M token (prima 9–33), Batch ≈ 4,0–14,9 USD (prima 2,7–9,8), live ≈ 1,9 USD al mese per modello (prima 1,2); margini 10×: 150 USD e 20 USD al mese. Qwen: prefill più lungo, non ricalcolato. I4 aggiornata (campo `summary`); LM sullo stesso testo.
3. **Slice R2: controllo di qualità della copertura** per titolo e mese 2025-07 → oggi (§B.5): zeri non spiegati, regole Z1–Z3 non calibrate; i buchi si escludono dall'universo per quel titolo-mese (book e benchmark), **mai imputati**; sensibilità E14.
4. **OPERATIONS.md:** nuova sezione «Run on the user's Linux laptop (no VPS yet)»; corretti i comandi non allineati al codice (ramo `feat/reader-archiver` già in `main`, ecc.).
5. V17 aggiunta a §0.2 (misure dell'utente, non rieseguite da me).

---

## Fonti esterne

- Lopez-Lira, A., Tang, Y., *Can ChatGPT Forecast Stock Price Movements? Return Predictability and Large Language Models*, arXiv:2304.07619 v6 — https://arxiv.org/abs/2304.07619
- Bailey, D. H., López de Prado, M. (2014), *The Deflated Sharpe Ratio*, Journal of Portfolio Management 40(5).
- Abdi, F., Ranaldo, A. (2017), *A Simple Estimation of Bid-Ask Spreads from Daily Close, High, and Low Prices*, RFS 30(12); Corwin, S., Schultz, P. (2012), JF 67(2).
- Loughran, T., McDonald, B. (2011), *When Is a Liability Not a Liability?*, JF 66(1).
- Qwen Team, *Qwen2.5 Technical Report*, arXiv:2412.15115 — https://arxiv.org/abs/2412.15115
- Gemini API (da estratti, pagine non lette per intero): [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [pricing](https://ai.google.dev/gemini-api/docs/pricing), [terms](https://ai.google.dev/gemini-api/terms), [modello 2.5 Flash](https://ai.google.dev/gemini-api/docs/models/gemini-2.5-flash), [deprecazioni](https://ai.google.dev/gemini-api/docs/deprecations), [changelog](https://ai.google.dev/gemini-api/docs/changelog), [model card 2.5 Flash](https://storage.googleapis.com/model-cards/documents/gemini-2.5-flash.pdf), [model card 3.8 Flash](https://storage.googleapis.com/deepmind-media/Model-Cards/Gemini-3-8-Flash-Model-Card.pdf). Gemini 3.1 Flash-Lite: model card citata dall'utente (cutoff gennaio 2025; URL da inserire) e prova di chiamata dell'utente del 2026-11-06, non rilette in questa sessione. Le pagine di 2.5 Flash restano come storico (modello non disponibile per la chiave, V3).
- Alpaca (da estratti): [Historical News Data](https://docs.alpaca.markets/us/docs/historical-news-data), [Real-time News](https://docs.alpaca.markets/in-giftcity/docs/streaming-real-time-news), [blog di lancio](https://alpaca.markets/blog/introducing-news-api-for-real-time-fiancial-news/), [market data](https://alpaca.markets/data), [forum: buchi 2015–2016](https://forum.alpaca.markets/t/historical-news-data-missing-for-2016/13576).
- Finnhub (da estratti): [pricing](https://api.finnhub.io/pricing), [market news](https://finnhub.io/docs/api/market-news).
- SEC (da estratti): [Accessing EDGAR data](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data), [developer resources](https://www.sec.gov/about/developer-resources), [webmaster FAQ](https://www.sec.gov/about/webmaster-frequently-asked-questions).
