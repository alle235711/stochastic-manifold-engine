# Audit indipendente di TRACK_B_HL_01 (H5, Sharpe deflazionato, liquidazione del 2025-10-10)

Data: 2026-12-02. Ramo `audit/track-b-hl-01` (da `research/track-b-hl-01`, aggiornato con `main` @ `5980f26`: fast-forward, PR #51 e #52).
Sessione di un secondo modello, indipendente da quella che ha scritto `TRACK_B_HL_01.md`: il codice di verifica
(`docs/research/track_b_hl_01/audit/`) è scritto da zero e non importa `backend/crypto/hlb`; il codice di ricerca esistente è stato
letto e non modificato. Nulla con timestamp ≥ 2026-01-01 (inizio della convalida, riga 0 del registro) è stato richiesto, letto o usato
(`audit/results/raw_manifest.json`: massimo di ogni file di input < 2026-01-01); **la convalida non è stata eseguita né congelata**.
Nessun ordine, nessuna chiave, nessun endpoint di conto: solo `info` pubblico di Hyperliquid (`meta`, `candleSnapshot`, `fundingHistory`) e
file statici di `data.binance.vision`. Gli archivi S3 `hyperliquid-archive` e `hydromancer-reservoir` non sono stati usati (un mio controllo
che li includeva per errore è stato bloccato e non è stato ripetuto).

> **AGGIORNAMENTO (post-audit, 2026-12-02).** Le voci su `tools/hl_archive/` e `hl_mark_bracket_v1/` («Input che non ho trovato»,
> §1.5, «Risposte finali» (4) punto 9 e «Cosa non è verificato») sono chiuse da `docs/research/track_b_hl_01/CLOSURE_HL_ARCHIVE.md`:
> i due artefatti non verranno creati, non sono «da spingere» e non sono «pianificati»; la forchetta del mark è quella derivata qui (§3).
> Il testo che segue non è stato modificato.

## Input che non ho trovato (da leggere per primo)

- **`tools/hl_archive/` non esiste** su nessun ramo di `stochastic-manifold-engine` (né su `main`, né su `research/track-b-hl-01`, né su alcuno dei 59 rami remoti: cercato nell'albero di ciascuno).
- **`quantdesk-data/hl_mark_bracket_v1/` non esiste** su nessun ramo né in nessuna PR di `quantdesk-data` (l'unica PR aperta è la #8, `track_b_hl_01_v1/`).
  Perciò **non ho potuto confrontare le mie derivazioni con le uscite A–E**; la derivazione indipendente del punto 3 sta in piedi da sola.
  Se quei file sono solo nella tua copia locale, vanno spinti prima che questo confronto abbia senso (i miei file, con sha256, sono in `audit/results/raw_manifest.json`).
- La griglia **al minuto di Hyperliquid** per il 2025-10-09 → 13 **non è ricavabile dall'API pubblica**: `candleSnapshot` a `1m` e `1h` per quei giorni risponde con 0 candele
  (verificato), il `4h` parte dal 2024-08-17, il giornaliero dal 2023. Le uscite al minuto sono quindi della parte CEX (Binance: ultimo scambio, indice, mark) e
  dei minimi delle barre HL a 4h e giornaliere; il prezzo HL entro la barra resta sconosciuto. Questo vincolo decide la struttura della forchetta (§3).

## Verdetti in una tabella

| Punto | Verdetto | Numero che lo regge |
|---|---|---|
| 0 Perimetro | **corretto** | nessun filone chiuso ripetuto, nessun argomento asintotico; Track A **letto male** (come `X2_2027`, è il carry BTC/ETH): nessun effetto, ma la riga 0 lo registra sbagliato |
| 1.1 Causalità | **confermato** | 799 / 687 / 1177 scambi delle tre celle riprodotti **identici** da zero; serie giornaliere lorde, commissioni e slittamento identiche a 0,0; invarianza al troncamento su 40 barre |
| 1.2 Barre n = 0 | **corretto** | nessun fill né uscita da barre n = 0; ma 9/799 scambi (C1) hanno una chiusura sintetica fra le 31 dietro σ; con tutte le barre n = 0 rimosse: lordo 14,0 vs 15,1 pb/g, t 3,35 vs 3,45 |
| 1.3 Sopravvivenza | **confermato, con limite** | l'API serve le monete ritirate (56 flaggate, 22 nel terzile grande); 7,5 % degli scambi; senza di esse lordo 14,2 pb/g, t 3,52: nessun gonfiamento |
| 1.4 Contabilità | **confermato** | tre giorni + 2025-10-10 uguali al centesimo (−118,92 USDC su 1000); serie netta di C1 e C2 identica su 1024 giorni; C3: ≤ 7,9 pb in 27 giorni (funding mancante dichiarato) |
| 1.5 Test | **corretto** | 60/60 dei test dello studio; suite: 3011 passati, 1 fallito (lettore unico, **9 file**: 7 preesistenti + 2 aggiunti da `crypto/hlb`) |
| 1.6 Conteggio | **confermato, con riserve** | 127 celle registrate prima della valutazione; non contati: 18 sensibilità dichiarate, diagnostiche, scelta di k = 2,5, due test di robustezza |
| 2 DSR | **corretto** | 0,000 e 0,86 riprodotti; la varianza registrata viola l'ipotesi nulla (60 % è dispersione di Sharpe veri); con la formula corretta C1 passa 0,95 solo se N_eff ≤ 46 (a) / 58 (b) |
| 3 Liquidazione | **corretto** | cross, cella C1: **esclusa** fino a L = 1,459, **indecidibile** in (1,459 ; 1,504], **certa** oltre (1,547 con l'estremo favorevole max(O,C3)); la forchetta è larga ~3 %, non di più |
| 4 Rischio di coda | nuovo | un solo giorno vincola (2025-10-10); un tetto a 10 posizioni porta L* da 1,46 a 3,07 e **alza** il t (4,08), ma non è implementabile come modellato |
| 5 P(×2) | **corretto** | il 0,033 dello studio è riprodotto (L = 0,68) ma è una leva scelta *dentro* il vincolo; a L = 1,43: 0,45 in campione, 0,16 con edge corretto per selezione |
| 6 Potenza | nuovo | convalida 212 g: MDE 3,2 di Sharpe annuo, potenza 0,45 (stima puntuale) o 0,21 (corretta); serve 4,9 anni per 0,8 sull'effetto corretto |

---

## 0. Perimetro

Confronto con la sezione «Governance della ricerca: due binari» di `CLAUDE.md` (commit `fc03870`, PR #51 unita a `c6962c7`).

1. **Track A.** La sezione la definisce come il carry del funding coperto su BTC/ETH (Sharpe ~5, +9–11 %/anno lordo), in attesa della misura in avanti su carta.
   `TRACK_B_HL_01.md` §1 e la riga 0 del registro (`scope.track_a`) la leggono come «il protocollo in avanti di `X2_2027` (indice a leva + carry come rendimento della liquidità)»: **errore di lettura**.
   Conseguenze: nessuna sul lavoro (nessun file di `backend/crypto/f1`, `backend/agent`, dei registri `x2_2027/` o di altri studi è stato toccato: `git diff --name-status d5b90c4 2bd07e4`
   elenca solo `backend/crypto/hlb/*`, `backend/tests/test_hlb_*`, `docs/research/track_b_hl_01/*` e `docs/research/TRACK_B_HL_01.md`, tutti nuovi), ma la riga 0 è immutabile e riporta la lettura sbagliata.
   **Annotazione**: nella pre-registrazione della convalida, citare `scope.track_a` della riga 0 come *errata*; l'unico contatto con Track A resta il conteggio di prove di progetto (188 + 127), usato solo come informazione.
2. **«La sezione non esiste su nessun ramo»** (§1, §10.1). La PR #51 (ramo `docs/two-track-rules`, commit `fc03870` delle 14:35:07Z) era aperta alle 14:35:18Z ed è stata unita alle 14:35:48Z;
   la riga 0 del registro è delle 14:40:48Z. L'affermazione era vera solo per un clone non aggiornato. Il lavoro è partito da `d5b90c4`, senza la sezione: è la ragione per cui il perimetro è stato ricostruito dai rapporti.
3. **Filoni chiusi (regola 3)**: market making puro, carry F1, libri sottili Kraken, funding all'istante di pagamento, odd-lot, rimbalzo dopo cattive notizie, short sulle nuove quotazioni, calendario FDA, ultima mezz'ora.
   Nessuno è ripetuto. H1 (ordini passivi profondi), H3, H4, H5 sono acquisti/vendite *condizionali* a riposo dopo un overshoot, non quotazione a due lati; H2 (ritardo dopo il BTC) non è in elenco.
   H1-T (entrata taker dopo lo shock, a barre 4h) è il caso più vicino a un filone chiuso (inversione dopo un calo, ma di prezzo e non di notizie; KQ5 non è nell'elenco): è dichiarato nel registro come **controllo di scomposizione**, non come candidata, e vale zero (|t| ≤ 0,6).
4. **Regola 4 (filoni riapribili)**. H1/H4 (overshoot del libro rispetto all'oracolo, esecuzione maker su Hyperliquid) sono *esattamente* l'adattamento a Hyperliquid di «dislocazioni post-liquidazione / riallineamento mark–index»: la riapertura era ammessa.
   Il rapporto dice di non averla usata perché i filoni non erano identificabili: l'effetto è solo di inquadramento. Lo spillover degli annunci Binance non è stato toccato.
5. **Regola 1 (nessun argomento asintotico/teorico per scartare ipotesi).** Ricerca di `CEILING`, `FRONTIER`, `Browne`, «asintot» in rapporto, registro, script e fonti: nessuna occorrenza usata come argomento. `X2_2027` compare solo per Track A e per il conteggio di progetto.
   Una riserva sul metodo: la chiusura del **terzile piccolo** poggia sullo slittamento *dichiarato* (30 pb), non misurato (Tardis non raggiungibile), e il rapporto la presenta come «la tesi della capacità non regge nei dati» (§6.1): è una chiusura condizionata a un parametro, non ai dati.
6. **Regola 2 (ciclo di ottimizzazione).** Il giro 1 di H5 (5 celle) è registrato prima della valutazione (righe 14 → 15), conta in N (127): conforme.
7. **Validazione di fatto.** Il mio ricalcolo con i soli dati < 2026-01-01 riproduce *esattamente* i numeri della scoperta dello studio (§1.1): mostra che i risultati della scoperta sono funzione dei soli dati < 2026-01-01 (nessun dato del 2026 è entrato).

## 1. Integrità di H5

Motore indipendente: `audit/h5_engine.py` (specifica del rapporto e del registro, nessuna riga del codice dello studio). Dati: candele giornaliere pubbliche di tutte le 235 monete di `meta` (227 con candele), dal 2021-01-01
(l'inizio serve: lo stesso inizio del pannello dello studio dà lo stesso seme di σ; partendo dal 2023 σ differiva di 1e-4 e un fill cambiava), `meta`, funding orario dei periodi di detenzione.

### 1.1 Causalità e riproduzione (`results/h5_integrity.json`)

| Cella | scambi (mio / studio / in comune) | ordini posti → fill → ammessi | max \|Δ\| prezzo d'ingresso | max \|Δ\| lordo per scambio | max \|Δ\| serie giornaliera lorda / commissioni / slittamento |
|---|---|---|---|---|---|
| C1 `7c4c23cf9923` (k 2,5; terzile grande; h 0) | 799 / 799 / 799 | 31 798 → 961 → 799 | 0 | 0 | 0 / 0 / 0 |
| C2 `cc60bef4e2c2` (h 2) | 687 / 687 / 687 | 31 798 → 961 → 687 | 0 | 0 | 0 / 0 / 0 |
| C3 `5edeb4c12ef4` (terzili medio + grande; h 0) | 1177 / 1177 / 1177 | 63 945 → 1960 → 1177 | 0 | 0 | 0 / 0 / 0 |

(tasso di fill 3,02 % degli ordini, come nel rapporto). Anche l'ammissione casuale con seme 20261128 (un solo flusso `default_rng` consumato per ogni barra di fill in ordine crescente) è riprodotta.

- **σ senza la barra della decisione?** σ_b include il rendimento della barra *b* (la barra che si chiude all'istante della decisione): è nota a T_b, quindi causale; esclude la barra *b*+1 in cui vive l'ordine. Prova: **invarianza al troncamento**:
  su 40 barre di decisione (seme 20261202) ricalcolando le feature con i soli dati ≤ b, σ, il limite L, l'idoneità e il terzile sono **identici** (differenza massima 0,0; 0 idoneità e 0 terzili diversi).
- **Livello noto prima dell'apertura**: L = piancia(C_b·e^{−kσ_b}) con C_b, σ_b di T_b; stesso test.
- **Fill solo strettamente sotto**: tutti i 961 fill hanno (L − min)/tick ≥ 1,0000 (minimo 1,0000000000001); un ordine con minimo nel tick di L (solo tocco) non è riempito; nessun ordine rifiutato per apertura già oltre il limite (0 su 31 798).
- **Uscita e costi**: uscita alla chiusura della barra *b*+1+h con slittamento 5 pb e commissione taker sul prezzo di uscita; ingresso con commissione maker: riprodotto al centesimo (§1.4).
- **Il sospetto strutturale che resta** non è di causalità: il fill a L presuppone un ordine *a riposo a quel prezzo* e un nozionale oltre il livello sufficiente; ci sono ~100 ordini aperti ogni giorno (31 798 / 1024 ≈ 31 al giorno nel terzile grande, 62 con C3) e il rapporto non verifica come Hyperliquid tratti il margine degli ordini a riposo (non verificato nella documentazione che ho letto).
  Il controllo di secondo ordine è §1.7.

### 1.2 Barre senza scambi (n = 0)

`candleSnapshot` restituisce anche le barre senza scambi con un intervallo sintetico (h > l, v = n = 0): 52 929 delle 176 849 candele scaricate (29,9 %); **il 99,86 % di esse precede il primo scambio reale della moneta** (124 monete: sono i giorni di pre-lancio; mediana 1,5 giorni fra la prima candela e il primo scambio).

- **Fill da barre n = 0**: 0 (la regola `n > 0` è applicata; 0 ordini su barre n = 0, quindi anche 0 fill che sarebbero avvenuti sull'intervallo sintetico). **Uscite su barre n = 0**: 0 in tutte e tre le celle (anche C2, h = 2).
- **Prezzi da barre n = 0**: l'affermazione «nessun prezzo da barre senza scambi» è **vera per fill e uscite, falsa per σ, età e adv**, che nel pannello dello studio usano anche le chiusure sintetiche. Scambi con almeno una barra n = 0 fra le 31 chiusure dietro σ:
  C1 9/799, C2 6/687, C3 24/1177 (monete nei primi 30 giorni di vita).
- **Effetto** (variante A1, registrata, tutte le barre n = 0 rimosse prima di ogni calcolo, finestra della scoperta):

| Cella | scambi (mascherata / base / in comune) | lordo pb/g (mascherata / base) | t HAC lordo (mascherata / base) |
|---|---|---|---|
| C1 | 805 / 799 / 738 | 14,02 / 15,08 | 3,35 / 3,45 |
| C2 | 691 / 687 / 630 | 14,00 / 14,77 | 3,33 / 3,46 |
| C3 | 1188 / 1177 / 1038 | 18,90 / 19,66 | 4,26 / 3,94 |

  Circa il 7 % degli scambi cambia identità (σ e idoneità cambiano per le monete nuove) ma lordo e t restano sopra la soglia 3,0: **correzione di formulazione, nessun effetto sulle conclusioni**.

### 1.3 Sopravvivenza (`results/h5_integrity.json`, sezione `survivorship`)

- `meta` contiene 235 perp, 56 con `isDelisted`; l'API serve le candele delle ritirate (227 monete hanno candele < 2026; le altre 8 non ne hanno prima del taglio). 40 monete non hanno scambi negli ultimi 30 giorni del pannello: 37 flaggate ritirate, **3 no** (`AXS`, `DASH`, `XMR`: in `meta` come attive ma senza scambi: anomalia da verificare).
  19 delle 56 flaggate erano ancora in negoziazione a fine 2025 (ritirate nel 2026).
- **Monete ritirate nel terzile liquido nei giorni di segnale**: 22 (tra cui `MATIC`, `FTM`, `RNDR`, `MKR`, `TON`, `OM`, `AI16Z`, `FTT`); 44 sono state almeno una volta nel terzile medio o grande.
- **Peso e effetto su C1**: 60 scambi su 799 (7,5 %), lordo medio per scambio 3,71 % contro 3,88 % delle altre; l'universo **senza le ritirate**, ricalcolato dalla selezione dei terzili: lordo 14,24 pb/g (t 3,52) contro 15,08 (t 3,45): **la presenza delle ritirate non gonfia H5**. C2: 14,8 → 13,6 pb/g (t 3,75 contro 3,46); C3: 19,7 → 17,6 pb/g (t 4,12 contro 3,94).
- **Limite**: perp tolti del tutto da `meta` sarebbero invisibili. Nessuna evidenza: 3 dei 91 nomi storici provati risultano fuori da `meta` (gli altri 88 sono in `meta`, per lo più come ritirati) e nessuno dei 3 restituisce candele con scambi. Ordine di grandezza se esistessero in numero paragonabile alle ritirate visibili:
  ±1 pb/giorno (±7 %), non cambia segno né t ≥ 3. **NON VERIFICATO** che nessun perp sia stato rimosso (`meta` non espone la storia).

### 1.4 Contabilità al centesimo (`results/h5_accounting.json`)

Tre giorni estratti con seme 20261202 fra i 165 giorni (su 1024) con almeno un fill di C1 (escluso 2025-10-10), più il 2025-10-10; capitale 1000,00 USDC; funding riscaricato da `fundingHistory`.

| Giorno | scambi | P&L mio (USDC) | P&L studio (USDC) | uguali al centesimo | lordo / commissioni / slittamento / funding (USDC) |
|---|---|---|---|---|---|
| 2023-11-16 | 3 | +1,9588 | +1,9588 | sì | 2,3316 / −0,0910 / −0,0762 / −0,2056 |
| 2024-07-07 | 1 | +0,2599 | +0,2599 | sì | 0,3152 / −0,0301 / −0,0252 / 0,0000 |
| 2025-04-13 | 1 | −40,8125 | −40,8125 | sì | −40,7738 / −0,0116 / −0,0046 / −0,0225 |
| 2025-10-10 | 20 | **−118,9177** | −118,9177 | sì | −117,2490 / −0,5470 / −0,4414 / −0,6803 |

Serie netta intera (1024 giorni): **C1 e C2: differenza massima 0,0** (anche il funding per scambio); **C3**: differenza massima 7,9 pb in 27 giorni, tutta nel funding: lo studio conta come zero 2184 ore di funding mancante del terzile medio (dichiarato nel rapporto);
con il funding completo la media netta di C3 è 18,34 pb/g contro 18,37 (**−0,03 pb/g**: il rapporto stimava ≲ 1).

### 1.5 Test

- I **60 test dello studio** (`test_hlb_cutoff`, `test_hlb_engine`, `test_hlb_study_guards`, `test_hlb_tardis`, `test_crypto_no_orders`) passano.
- **Suite completa** (`backend/tests`, dipendenze di `requirements.txt` e `requirements-datakit.txt`): **3011 passati, 32 saltati, 2 xfail, 2 xpass, 1 fallito** in 18 min.
  L'unico fallito è `test_datakit.py::test_loader_is_the_only_reader_of_the_dataset_in_the_backend`: **9 file** leggono parquet fuori dal caricatore del datakit, non 7.
  I 7 preesistenti: `crypto/annreact/{data,study}.py`, `crypto/delistreact/kraken_io.py`, `crypto/forcedflow/{export_ffkraken,kraken,study}.py`, `research/direction_next/hl_data.py`.
  **I due aggiunti da TRACK_B_HL_01**: `crypto/hlb/loader.py` (è il caricatore dello studio: lettore unico del *suo* dataset, ma il test lo esenta solo per il datakit e `thinbook`) e
  **`crypto/hlb/__main__.py`** (`python -m crypto.hlb status` legge i parquet con `pd.read_parquet` **senza** passare dal caricatore e senza i controlli di taglio: stampa solo conteggi e intervalli, ma `last=` riporta il massimo timestamp del file, quindi rivela fin dove arriva la convalida in cache).
  `tools/hl_archive` non esiste nel repository, quindi non aggiunge letture. Nessun valore di mercato esce da `status`: è una violazione del *principio* del lettore unico, non una fuga di dati.

### 1.6 Conteggio delle prove

- **Le 127 sono tutte le celle valutate e registrate prima**: 68 (righe 2: 54 H1 + 6 H1-T + 8 H2) + 24 (H3) + 16 (H4) + 12 (H5) + 2 (varianti deep-through) + 5 (giro 1) = 127; ogni riga di pre-registrazione precede i risultati nel registro e il suo `cumulative_trials` torna.
- **Valutato sui dati e usato nel testo senza essere una prova registrata**, tutto dichiarato o descrittivo: (i) 18 sensibilità di costo e di liquidazione (riga 16/17, «non usate per scegliere»);
  (ii) `audit_support.json` (quota dei 5 giorni migliori, serie senza il 2025-10-10, ecc.), stampato dopo i risultati;
  (iii) la riga 1 dice «ogni controllo di robustezza è una prova registrata»: contate le 2 varianti deep-through, **non** i controlli «metà della scoperta» e «senza i 5 giorni migliori» (sulle stesse celle);
  (iv) la scelta di **k = 2,5** per le barre giornaliere: il valore non è nella griglia a 4h {2, 3, 4} dove la cella lungo/grande ha t lordo massimo a **k = 2** (2,44; 1,70 a k = 3): un punto interno mai valutato prima, registrato come H5 ma non scelto da una procedura dichiarata; (v) l'idea stessa del giornaliero e di h ∈ {0, 2} (post hoc, registrata).
  Nessuna cella valutata e usata per decidere è sfuggita al registro; i gradi di libertà (iii)–(v) non entrano in N. Il conteggio di progetto (≥ 315 con le 188 di X2) è informativo e non entra nella DSR.

### 1.7 Controllo di secondo ordine sui fill (`results/cex_confirm.json`, registrato in D3 prima del calcolo)

Per ogni scambio con un perp USD-M su Binance, il minimo giornaliero del perp Binance del giorno di fill ≤ limite × 1,005 (Binance ha scambiato anche attraverso il limite):

| Cella | scambi | **confermati** (quota / lordo per scambio / quota del netto) | **non confermati: stoppino solo su HL** | non verificabili (nessun perp Binance) | libro senza i non confermati |
|---|---|---|---|---|---|
| C1 | 799 | 746 (93,4 % / 3,22 % / 77,1 %) | **44 (5,5 % / 13,46 % / 19,7 %)** | 9 | 11,5 pb/g, **t 2,93** (contro 14,4 pb/g, t 3,34) |
| C3 | 1177 | 1097 (93,2 % / 2,86 % / 76,9 %) | 61 (5,2 % / 12,8 % / 20,3 %) | 19 | 14,6 pb/g, t 3,40 (contro 18,3, t 3,77) |

**Un quinto del netto di H5 viene da 44 scambi (5,5 %) su stoppini presenti solo su Hyperliquid** (21 nel 2024, 20 nel 2025, 3 nel 2023; molti il 2024-02-28 e il 2024-01-08: `kPEPE` +50 %, `SOL` limite 97,3 con minimo HL 90 e minimo Binance 104,6).
Sono scambi reali sul libro HL, ma sono *il* meccanismo (libro sottile che si stacca dall'oracolo) e anche la parte che un ordine piccolo riempie in modo più incerto. Senza di essi il libro ha t netto 2,93 (il criterio «lordo reale» t ≥ 3 non è stato rivalutato su questo sottoinsieme).
Questo è coerente con la variante deep-through dello studio (t 1,39) e non è un errore dello studio: è una concentrazione da dichiarare.

---

## 2. Sharpe deflazionato (`audit/dsr_audit.py`, `results/dsr_audit.json`)

**Riproduzione.** Regola registrata (formula di Bailey–López de Prado con `V = 0,005373709560687222`, la varianza fra le 68 celle della riga 2, N = 122 per C1 e C2, 127 per C3, asimmetria e curtosi del candidato):
**C1 1,8019e-06 (stampato 0,000), C2 5,772e-04, C3 8,83e-05**: identici ai valori del registro a tutte le cifre. SR₀ = 3,641 annuo.
**Lo 0,86 del rapporto** è `N = 122`, `V = 1/T` con `T = 1024` (non `T − 1`), asimmetria **γ₃ = 13,47** e curtosi **γ₄ = 289,8** di C1: **0,855984**; con `1/(T−1)`: 0,8555; per C2 lo 0,72 (γ₃ 2,69, γ₄ 39,6) e per C3 lo 0,975 con N = 127.

**La regola registrata viola le ipotesi della formula? Sì.** La formula presuppone che, sotto il nullo, tutte le prove abbiano Sharpe *vero* nullo e che `V` sia la varianza *campionaria* delle stime. La varianza registrata è la varianza *fra le stime osservate* delle 68 celle:
0,005374, di cui solo 0,002134 (**39,7 %**) è varianza campionaria attesa a T = 471 (`1/(T−1)` corretta per Sharpe); il resto, 0,003239, è **dispersione di Sharpe veri** (mediana annua −0,40; minimo −5,92; 7 celle sotto −2: il lato corto in un periodo rialzista).
In più `V` è calcolata a T = 471 (barre 4h) e applicata a una serie di T = 1024: per H5 la varianza campionaria è 0,000978 (5,5 volte meno). Effetto: SR₀ = 3,64 annuo, un livello che *nessuna* cella con Sharpe annuo < 3,6 può battere;
il cancello come registrato non è «più severo»: è mal posto, e nessuna cella del disegno può passarlo in pratica (il massimo osservato è 2,28). **Errore di disegno**, dichiarato come tale (non come nuova regola favorevole).

**Varianti, ciascuna per sé (N = 127, T = 1024):**

| Cella | Sharpe annuo | (a) 1/(T−1), γ₃, γ₄ del candidato | (b) SE HAC (funzione d'influenza, Newey–West lag 6), nullo con autocorrelazione | fattore di Lo (2002) | (a) con den = 1 (momenti ignorati) |
|---|---|---|---|---|---|
| C1 (h 0, grande) | 1,942 | **0,850** (z 1,04; SR₀ 1,56) | **0,882** (SE = 0,60 × 1/√(T−1); SR₀ 1,52) | 0,97 | 0,738 |
| C2 (h 2, grande) | 1,873 | **0,717** | **0,824** (ρ₁ = −0,10; SE 0,78×) | 0,92 | 0,699 |
| C3 (ampiezza) | 2,278 | **0,975** | **0,968** | 1,01 | 0,886 |

- **L'autocorrelazione non è il problema**: ρ₁ = 0,002 (C1), −0,10 (C2: negativa, non positiva come farebbe pensare la sovrapposizione), −0,02 (C3); la correzione di Lo vale 0,92–1,01.
- **I momenti sì**: C1 ha γ₃ = 13,5 e γ₄ = 290 per **un solo giorno** (2025-02-03, +32,4 %); a valore di PSR il denominatore passa da 1 a 0,61 e porta C1 da 0,74 a 0,85. Togliendo quel giorno lo Sharpe *sale* (1,94 → 2,16) ma γ₃ scende a 5,6 e γ₄ a 107 (DSR (a) 0,883).
  Per C3 il passaggio di 0,95 **dipende dai momenti** (0,886 con den = 1).
- **(c) N effettivo.** Metodo registrato prima del calcolo (A0): rapporto di partecipazione `(Σλ)²/Σλ²` degli autovalori della matrice di correlazione delle serie giornaliere delle 127 prove sulla finestra comune (2024-09-17 → 2025-12-31, 471 giorni); secondario ONC.
  **N_eff = 7,70** (primo autovalore 29,4 % della varianza); **ONC: 2** (qualità massima a k = 2: lungo contro corto).

| N | C1 (a) | C1 (b) | C1 registrata | C2 (a) | C2 (b) | C3 (a) | C3 (b) |
|---|---|---|---|---|---|---|---|
| 1 | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 | 1,000 |
| 5 | 1,000 | 1,000 | 0,771 | 0,984 | 0,995 | 1,000 | 1,000 |
| 8 (≈ N_eff) | 0,998 | 0,999 | 0,391 | 0,967 | 0,989 | 1,000 | 1,000 |
| 10 | 0,997 | 0,998 | 0,236 | 0,957 | 0,984 | 1,000 | 1,000 |
| 20 | 0,986 | 0,990 | 0,025 | 0,912 | 0,962 | 0,999 | 0,999 |
| 32 (nullo Monte Carlo, vedi sotto) | 0,970 | 0,978 | 0,003 | 0,872 | 0,938 | 0,997 | 0,996 |
| 40 | 0,958 | 0,970 | 0,001 | 0,851 | 0,924 | 0,996 | 0,994 |
| 60 | 0,930 | 0,947 | 0,000 | 0,807 | 0,894 | 0,992 | 0,989 |
| 127 | **0,850** | **0,882** | 0,000 | 0,717 | 0,824 | **0,975** | **0,968** |

  N a cui la DSR scende sotto 0,95: **C1: 46 (a) / 58 (b); C2: 12 / 26; C3: 225 / 188.**
  **Riserva sull'N_eff registrato** (calcolo di controllo *non* registrato prima, dichiarato in D0): il rapporto di partecipazione tratta una correlazione −0,8 (lungo contro corto) come ridondanza; per il *massimo* di statistiche con segno non lo è.
  Il nullo Monte Carlo del massimo delle 127 stime standardizzate sotto la matrice osservata dà `E[max] = 2,095` contro 2,614 di 127 prove indipendenti e 1,459 di 7,7: **N implicito = 32**. Con 32: C1 0,970/0,978, C2 0,872/0,938, C3 0,997/0,996.
- **(d) La variante «ampiezza» (C3).** Il criterio dello 0,975 (V = 1/T, N = 127) **non coincide con quello registrato** (V fra le prove → 8,8e-05): per il cancello come scritto **non passa**. In più il cancello richiede il deep-through (netto > 0) per ogni candidata:
  per C3 **non è mai stato valutato** (esistono solo per C1 e C2, righe 12–13). Controlli disponibili: metà della scoperta 21,9 / 14,8 pb/g (> 0), senza i 5 giorni migliori 10,2 pb/g (> 0). Nata da un giro di ottimizzazione *dopo* i risultati, il suo passaggio a 0,975 dipende dai momenti di un giorno (den = 1: 0,886).

**Risposte separate.**
1. *La regola registrata viola le ipotesi?* **Sì** (varianza fra Sharpe osservati con Sharpe veri non nulli, calcolata a T diverso).
2. *Con la formula corretta H5 supera 0,95?* **Dipende dall'N effettivo, e va scritto così:**
   con N = 127 nominale **no per C1 (0,850/0,882) e C2 (0,717/0,824)**, sì per C3 (0,975/0,968); con N_eff = 7,7 (registrato) o ONC = 2 **sì per C1 e C3, C2 al limite (0,967/0,989)**; con N implicito 32 **sì per C1, no per C2 (0,872/0,938), sì per C3**.
   C1 passa 0,95 se e solo se N_eff ≤ 46 (a) / 58 (b), cioè **se le 127 prove valgono meno di un terzo-metà di prove indipendenti**. Il margine di C1 è sottile e poggia su un giorno (+32 %).
3. *Non promozione.* Da questo numero non si promuove nulla: serve il resto del cancello (deep-through, mezzi, senza i 5 giorni: C1 li soddisfa alla lettera, 5,2 / 17,2 e 11,5 / 7,1 pb/g) e la convalida.

---

## 3. Liquidazione del 2025-10-10: la forchetta del mark

### 3.1 Fatti della documentazione (letta il 2026-12-02; «last updated 1 year ago» per la pagina dei prezzi robusti: il testo in vigore il 2025-10-10 non è verificato)

- **Mark** = mediana di C1 = oracolo + EMA a 150 s di (mid HL − oracolo), C2 = mediana di (miglior bid, miglior ask, ultimo scambio HL), C3 = mediana pesata (3, 2, 2, 1, 1) dei mid dei perp di Binance, OKX, Bybit, Gate, MEXC. **Se esistono solo due dei tre, si aggiunge la EMA a 30 s di C2** (non nell'enunciato del compito: conta per le monete native HL). **Confermato**.
- Margine e liquidazioni al **mark**. Mantenimento = metà del margine iniziale alla leva massima dell'asset (1,25 %–16,7 %), a scaglioni con detrazione (`maintenance_deduction`); per gli scaglioni minimi (nozionali ≪ 3 M$) vale il primo. **Confermato**.
- **Meccanica**: sotto il mantenimento le posizioni sono chiuse con ordini a mercato nel libro (20 % se > 100 k$, poi 30 s di pausa); se l'equity scende sotto **2/3 del mantenimento** subentra il **backstop**: le posizioni cross e **tutto il margine cross** passano al vault (equity → 0 senza posizioni isolate) e il mantenimento non è restituito; per l'isolato solo quella posizione e il suo margine. **Confermato.**
  Il modello registrato dallo studio («capitale a zero all'incrocio del mantenimento») è più severo della meccanica in due fasi, ma sul 2025-10-10 le due coincidono (§3.3).
- **Premio**: campione = max(bid d'impatto − oracolo, 0)/oracolo − max(oracolo − ask d'impatto, 0)/oracolo; `premium` di `fundingHistory` = media oraria dei campioni. Il limite inferiore richiesto è corretto: con campioni ≤ 0, |premio medio| ≤ (oracolo − mid)/oracolo perché ask d'impatto ≥ mid; richiede *tutti* i campioni dell'ora ≤ 0 (la sola media oraria ≤ 0 non basta).
- **Mediana di tre numeri fra due qualsiasi di essi**: vero (se i due scelti sono il minimo e il massimo la mediana è in mezzo; se includono la mediana ne è un estremo). Con C1 ≈ O: M(t) ∈ [min(O, C3), max(O, C3)] per qualunque C2.

### 3.2 Derivazione indipendente della finestra 2025-10-09 → 13 (dati pubblici grezzi)

37 monete aperte da H5 nella finestra (C1 ∪ C2 ∪ C3); 35 hanno un perp USD-M su Binance (`kBONK`, `kPEPE` → `1000BONK/PEPE`); **`LAUNCHCOIN` e `MNT` no** (404): nessun riferimento CEX, solo estremo pessimistico, segnalate. Scaricati da `data.binance.vision`: ultimo scambio, **indice**, **mark** di Binance, a 1 minuto, 5 giorni × 35 monete (756 000 righe, 0 file mancanti); HL: candele a 4h e giornaliere.
C3 (CEX): Bybit risponde 403 (geoblocco), Gate limita lo storico a 10 000 minuti, MEXC vuoto, OKX raggiungibile ma la mediana pesata a due fonti (Binance 3, OKX 2) coincide con il prezzo Binance: **C3 = perp Binance** (pesi rinormalizzati), dichiarato.

**HL e Binance sulle stesse monete, 2025-10-10, C1 (minimo del giorno / limite d'ingresso, media sulle 20 posizioni):** HL ultimo scambio 0,340; Binance perp 0,357; Binance **mark** 0,364; Binance **indice** 0,376. I minimi cadono tutti fra le 21:19 e le 21:22 UTC. Lo stoppino non è un fatto di libro HL: è **tutto il mercato** (mediana dell'indicatore di stress m = −1,30, minimo del giorno al 27 % della chiusura precedente).

### 3.3 Estremi, equity sincrona e verdetto (`audit/liq_model.py`, `results/window_2025-10-10.json`, `results/stress_runs.json`)

Definizioni registrate prima del calcolo (B0): equity(t) = 1 + L·A(t), mantenimento L·B(t) con A = Σ w(M_i/E_i − 1), B = Σ w(M_i/E_i)·mmr_i, mmr = 1/(2 maxLeverage) con la `meta` **di oggi** (limite: non quella del 2025-10-10; sensibilità sotto);
posizione esistente dal minuto di fill (primo minuto della barra 4h di fill in cui il riferimento CEX incrocia il limite); `L*(k) = 1/max_t(k·B(t) − A(t))`: forma chiusa, nessuna griglia.
Estremi: **ref** = min(minimo-minuto dell'indice, minimo-minuto del perp Binance) (identità: min su un minuto di min(a, b) = min(min a, min b)); **i_d** = regola registrata alla risoluzione del pannello H5 (ogni moneta al minimo giornaliero HL, tutte insieme);
**i_4h** = lo stesso sulle barre 4h; **ii** = ref tranne al minuto del minimo del perp in ciascuna barra 4h, dove il mark è ref × (minimo HL / minimo perp) della barra. Sensibilità: `ref_mark` (min(indice, mark Binance)), `ref_index` (indice solo), `ref_max` (max(indice, perp): estremo favorevole dell'intervallo della mediana, D2).

**Leva massima senza liquidazione al 2025-10-10, margine cross (L\*, k = 1):**

| Cella | ref min(O,C3) | ref_mark | ref_index | ref_max max(O,C3) | ii | i_4h | **i_d (registrata)** |
|---|---|---|---|---|---|---|---|
| C1 (h 0, grande) | 1,504 | 1,519 | 1,547 | 1,547 | 1,482 | 1,459 | **1,459** |
| C2 (h 2, grande) | 1,504 | 1,519 | 1,547 | — | 1,482 | 1,459 | 1,459 |
| C3 (ampiezza) | 1,700 | 1,716 | 1,739 | 1,744 | 1,683 | 1,635 | 1,635 |

**Verdetto cross, C1 (e C2: le stesse 20 posizioni il 10-10), per leva** (esito alla liquidazione: esecuzione al minimo della barra 4h dell'evento, backstop se equity dopo l'uscita < 2/3 del mantenimento):

| L | ref | ii | i_4h | i_d | verdetto |
|---|---|---|---|---|---|
| 1 | non liquida (margine 0,34) | idem | idem | idem (0,31) | **esclusa** |
| 1,4 | non liquida (margine 0,07) | non liquida (0,06) | non liquida (0,04) | non liquida (0,04) | **esclusa** (margine di equity 4–7 % del capitale) |
| 1,459 < L ≤ 1,504 | liquida solo a i_d e i_4h | | | | **indecidibile** (larghezza 3 %) |
| 2 · 3 · 5 · L_max 6,98 | liquida, backstop, equity finale 0 | idem | idem | idem | **certa** (perdita totale) |

Per C3: esclusa fino a 1,635, indecidibile in (1,635 ; 1,700], certa oltre; `L_max` iniziale 5,84. Con `ref_max` la banda indecidibile arriva a 1,547 (C1) / 1,744 (C3): il mark vero, qualunque punto dell'intervallo, non supera quel valore.

**Margine isolato** (leva impostata = L su ogni posizione, margine w = 1/20; liquidata se M/E < (L−1)/(L(1−mmr))): su 20 posizioni del 10-10 (C1) liquidate **a L = 1: 0**; **L = 1,4: 8 (ref) / 10 (ii, i_d)**; L = 2: 18; L = 3: 18–19; L = 5: 20. Ogni posizione liquidata perde il suo margine (5 % del capitale): a L = 1,4 l'isolato perde il 40–50 % del capitale
con certezza (almeno 8 posizioni a entrambi gli estremi), mentre il cross a L = 1,4 sopravvive (−17 % alla chiusura). L'isolato non protegge in un crollo che colpisce tutte le posizioni insieme.

**Sensibilità.** Mantenimento ×0,5 / ×1 / ×2: L\*(C1, i_d) = 1,487 / 1,459 / 1,406 (ref 1,536 / 1,504 / 1,444), cioè da +2 % a −4 % (`results/mmr_sensitivity.json`). **Profondità** (tutti i prezzi dell'estremo × (1 − s)): L\* (C1, i_d) = 1,459 (s = 0) · 1,426 (5 %) · 1,395 (10 %) · 1,336 (20 %) · 1,283 (30 %) (`results/extras.json`):
la leva vincolante *scende lentamente* con la profondità, ma già a L = 1,43 basta un crollo ~4 % più profondo (prezzi dell'estremo × 0,96) per liquidare: **il margine di sicurezza k = 1,5 sul mantenimento, registrato prima, vale 2 % di leva ed è quasi vuoto**.

### 3.4 Tutti i giorni di stress della scoperta (definizione fissata prima, B0)

m_t = mediana trasversale, fra le monete idonee in t−1, di ln(minimo_t / chiusura_{t−1}); giorno di stress = i 30 (⌊0,03·1024⌋) con m_t più basso: **27 episodi** (sequenze di giorni consecutivi), nessun P&L usato (`results/stress_days.json`).
Il 2025-10-10 ha m = −1,305, il secondo −0,363 (2024-12-09), la mediana dei 30 è −0,16. Per C1, L\* (k = 1) nei 30 giorni, forchetta fra gli estremi (`results/tables.md`):

- **Minimo**: 2025-10-10, 1,46–1,50. **Secondo**: 2024-04-12 (4,66 ref / 4,88 i_d), poi 2024-12-09 (4,92–5,34), 2024-01-03 (5,2–5,8), 2025-02-03 (5,3–5,4), 2024-08-05 (5,7–5,8). **Senza il 2025-10-10: L\* ≥ 4,66** (C1), 3,80–3,98 (C3).
- **Un solo giorno vincola.** Gli altri 29 danno ≥ 3× la leva del 10-10: per quei giorni la forchetta è larga ma irrilevante per la decisione; il più largo è il **2024-02-28** (5,34 a i_d, 31,05 a ref: uno stoppino solo su HL, vedi §1.7).
- Prima del 2024-08-17 (13 giorni su 30) non esistono barre 4h HL: vale solo i_d (e i_4h = i_d), segnato `*` in tabella.
- Alla regola registrata (i_d, forma chiusa) su **tutti i 1024 giorni** della scoperta l'unico giorno con L\* < 3 è il 2025-10-10 (`results/day_level.json`, `days_with_Lstar_below_3`).

**L_safe come intervallo [L_pess, L_ref]** (buffer registrato k = 1,5; senza buffer k = 1):

| Cella | L_pess (k 1,5) | L_ref (k 1,5) | L\* senza buffer pess / ref | senza il 2025-10-10 |
|---|---|---|---|---|
| C1 | **1,432** | **1,473** | 1,459 / 1,504 | 4,88 / 4,66 |
| C3 | 1,589 | 1,648 | 1,635 / 1,700 | 3,80 / 3,98 |

### 3.5 Fonti che chiuderebbero la banda indecidibile (entro 20 €/mese; non acquistato, non scaricato)

La banda residua (1,459–1,547 per C1) **non contiene la leva che la regola sceglie** (L_pess = 1,432): per decidere la leva operativa non serve alcun dato aggiuntivo; serve solo per spingere L da 1,43 a ~1,5 (+3,5 %), che non consiglio. Per completezza, verificate oggi (documentazione pubblica e prezzi):

| Fonte | Contenuto utile per il 2025-10-10 | Accessibilità / costo (verificato oggi) | Esito |
|---|---|---|---|
| Tardis.dev (Hyperliquid) | canale `activeAssetCtx` (**mark**, oracolo, funding, OI), `bbo`, `l2Book`, `trades` | dati dal 2024-10-29; **gratis solo il primo giorno di ogni mese** (il 2025-10-10 no); piani perp da **350 $/mese** | **fuori budget** |
| `hyperliquid-archive` (`asset_ctxs`), `hydromancer-reservoir` | mark/oracolo giornalieri e book | AccessDenied per l'utente (dato) | **escluse** (non toccate) |
| `hl-mainnet-node-data` (fill con `liquidation.markPx`) | mark all'istante di ogni liquidazione del crollo | *requester pays*, serve un account AWS; non verificato né sondato (non toccato: regole della sessione); costo trasferimento stimato dal rapporto 23–30 $ per l'intero intervallo | **da verificare dall'utente**, probabilmente oltre 20 € una tantum se non limitato a un giorno |
| Coinalyze (chiave gratuita) | OHLC/funding/liquidazioni aggregate | l'API risponde 401 senza chiave; copertura HL e profondità intraday **non verificate** | non risolve il mark |
| CoinGlass, Dune | liquidazioni aggregate / tabelle HL | piani a pagamento (CoinGlass) o con crediti (Dune); contenuto HL non verificato | non verificate |

---

## 4. Regole strutturali sul rischio di coda (B0/B2, celle h = 0)

Tutti i risultati del libro del 2025-10-10 *dipendono dal fatto che 20 posizioni si riempiono nello stesso giorno*. Tre regole ammesse, registrate prima di calcolarle:

**R1, tetto alle posizioni simultanee** (≤ 10 o ≤ 5 su 20 slot: la stessa ammissione casuale dell'engine con `cap = 0,5` / `0,25`, sottoinsieme annidato) — `results/day_level.json`, `results/growth.json`:

| Cella | tetto | netto pb/g | t HAC | Sharpe | giorno peggiore | L\* (k=1) pess / ref | L_safe (k 1,5) pess / ref | L\* senza 2025-10-10 pess / ref |
|---|---|---|---|---|---|---|---|---|
| C1 | 1,0 | 14,37 | 3,34 | 1,94 | −11,9 % | 1,459 / 1,504 | 1,432 / 1,473 | 4,88 / 4,66 |
| C1 | 0,5 | 10,55 | **4,08** | **2,35** | −4,2 % | **3,070 / 3,202** | 2,999 / 3,118 | 8,46 / 8,28 |
| C1 | 0,25 | 6,24 | 4,46 | 2,57 | −4,7 % | 5,173 / 5,227 | 5,105 / 5,157 | 17,06 / 16,53 |
| C3 | 1,0 | 18,34 | 3,77 | 2,28 | −12,2 % | 1,635 / 1,700 | 1,589 / 1,648 | 3,80 / 3,98 |
| C3 | 0,5 | 12,13 | 4,79 | 2,89 | −4,6 % | 3,450 / 3,627 | 3,337 / 3,495 | 7,46 / 7,82 |
| C3 | 0,25 | 8,48 | 5,35 | 3,28 | −4,1 % | 6,468 / 6,750 | 6,255 / 6,509 | 16,00 / 15,97 |

Tagliare l'esposizione nei crolli *non* taglia qui i rimbalzi in proporzione: il netto scala ~0,73× (tetto 0,5) e ~0,43× (0,25) ma il giorno peggiore scende da −11,9 % a −4,2 % e la leva sicura sale 2,1× e 3,5×; per unità di leva sicura il netto è *più alto*
(C1: 14,4×1,43 = 20,6 pb/g contro 10,5×3,0 = 31,6 con tetto 0,5). **Cautela decisiva**: questo tetto è l'ammissione dell'engine («fra i fill dello stesso giorno ne entrano al più n»), **non una regola implementabile** (non si cancellano ordini durante un crollo): la forma implementabile è un *budget ex ante di ordini a riposo* con ordinamento deterministico,
che è un'altra strategia (cambia anche i giorni normali, dove si riempie il 3 % degli ordini) e non è stata valutata. Registrata come voce aperta (B2).

**R2, margine isolato per posizione** (§3.3): non riduce la perdita in questo crollo (a L = 1,4: 8–10 posizioni liquidate su 20 contro un cross che sopravvive) e a L ≤ 1 coincide con il cross. **Non raccomandato** come regola di coda per L > 1.

**R3, L = min(f·Kelly, L_safe)**, f ∈ {0,25 ; 0,5}: il Kelly sulle chiusure (registrato in B2: argmax del log-rendimento medio, senza liquidazione) vale 7,35 per C1/C3 con tetto 1 (18–20 con i tetti): f·Kelly = 1,84 / 3,68 > L_safe, quindi **L = L_safe** per entrambi gli f (C1: **1,432** all'estremo pessimistico; 1,473 a quello di riferimento).
Il Kelly con liquidazione (B0) coincide con la soglia (C1: 1,45 pess / 1,50 ref): per costruzione è *il bordo*.
**La leva del rapporto** (m\* = 1,36, f·m\* = 0,34–0,68) era dunque un riflesso del 2025-10-10, non un Kelly.

**Filtro di regime: non proposto.** Eventi indipendenti della scoperta che lo sosterrebbero: **27 episodi di stress, uno solo (2025-10-10) vincolante**; un parametro tarato su un evento solo non è sostenibile.

## 5. P(×2 in 12 mesi) (`results/growth.json`, `results/extras.json`)

Bootstrap a blocchi (10 giorni, 365 giorni per cammino, 10 000 cammini, seme 20261202) dei rendimenti giornalieri netti di C1 **con il 2025-10-10 e gli altri 29 giorni di stress**; un giorno con L > L\*(estremo) è sostituito dal rendimento di liquidazione del modello (pressoché sempre perdita totale: backstop); la rovina è assorbente.
*Controllo di riproduzione*: con L = 0,34 e 0,68 (f·m\* dello studio) ottengo **P(×2) = 0,000 e 0,033**, i numeri del rapporto (§7): il modello è lo stesso.

C1 (tetto 1), in campione, il «mercato» è l'estremo con cui si valuta la liquidazione:

| Regola | L | mercato | P(×2) | P(<0,5) | P(liquidazione) | mediana W₃₆₅ | P(×2) condiz. «nessun 2025-10-10» |
|---|---|---|---|---|---|---|---|
| L = 0,68 (f·m\*, studio) | 0,68 | pess | 0,033 | 0,000 | 0,000 | 1,38 | — |
| L = 1,0 | 1,0 | pess = ref | 0,197 | 0,000 | 0,000 | 1,59 | 0,235 |
| L = 1,4 (studio) | 1,4 | pess = ref | 0,433 | 0,000 | 0,000 | 1,89 | 0,515 |
| **L_safe pess (f 0,25 e 0,5)** | **1,432** | pess = ref | **0,451** | 0,000 | 0,000 | 1,92 | 0,534 |
| L_safe ref | 1,473 | **pess** | 0,377 | **0,306** | **0,306** | 1,73 | 0,556 |
| L_safe ref | 1,473 | ref | 0,472 | 0,000 | 0,000 | 1,95 | 0,556 |

Letture. (i) La P(liquidazione) di 0,306 è la probabilità che un anno bootstrap contenga il 2025-10-10 (1 − (1 − 1/1024)^365): **chi usa 1,473 e il mercato è all'estremo pessimistico viene liquidato nel 30,6 % degli anni**.
(ii) **Le stime con 2025-10-10 non sono sostituibili con quelle senza**: la colonna «condiz.» è etichettata *condizionata a «nessun crollo nell'anno»* e non va usata.
(iii) **In campione l'edge non è corretto per selezione.** Con l'effetto corretto per selezione (Sharpe 1,94 → 1,08; stesso volume, media spostata, D1), mercato pessimistico:
L = 1,0: **0,052**; L = 1,4: 0,151; **L = 1,432: 0,160**, mediana 1,38, P(<0,5) = 0.
(iv) **Scenario di crolli su storia lunga (etichettato, solo per la coda).** Su 39 monete con perp Binance dal 2020, la stessa statistica m^B supera la soglia del 3 % della scoperta (m^B ≤ −0,115) **28,3 giorni/anno nel 2020–2022 contro 10,7 nel 2023–2025** (2020: 21; 2021: 41; 2022: 22; 2023: 7; 2024: 15; 2025: 9; `results/long_history.json`): la scoperta è circa **2,6 volte più calma** della storia lunga.
Con 28,3 giorni di stress/anno pescati dal pool della scoperta: **P(liquidazione) = 0,612** a L_safe ref (1,473) contro mercato pessimistico, **0** a L_safe pess (1,432); P(×2) a L = 1,432: 0,91 (in campione) / 0,74 (edge corretto).
**Il P(×2) di questo scenario non è conservativo**: il pool di giorni di stress del 2023–2025 (mercato rialzista) è composto quasi solo da rimbalzi vinti; vale per la *frequenza* della liquidazione, non per il rendimento.

Con tetto 0,5 (C1, non implementabile come modellato): L = L_safe pess = 2,999: P(×2) **0,790** in campione, **0,409** con edge corretto; con tetto 0,25 (L = 5,105): 0,807 / —. C3 tetto 1 a L_safe pess 1,589: 0,717 / 0,355.

## 6. Potenza e MDE (`audit/power.py`, `results/growth.json`)

Test della regola dello studio: t HAC unilaterale ≥ 1,645 sulla media dei netti giornalieri; κ = SE_HAC·√T/σ della scoperta (C1: 0,973). Effetto corretto per selezione (registrato in B0/B2): `SR_c = max(0, SR − SR₀)` con SR₀ = √(1/(T−1))·E[max di N normali], N_eff = 7,7 (registrato); sensibilità: N = 32 (nullo MC), N = 127, limite inferiore bootstrap unilaterale 95 %.

| Serie | SR in campione | SR corretto (N_eff 7,7) | (N = 32) | (N = 127) | LB bootstrap 95 % | MDE 212 g (Sharpe annuo) | potenza 212 g: naive / corretto / N = 127 | giorni per potenza 0,8: naive / corretto / N = 127 |
|---|---|---|---|---|---|---|---|---|
| C1 tetto 1 | 1,94 | **1,08** | 0,69 | 0,38 | 1,38 | **3,17** | 0,45 / **0,21** / 0,09 | 567 / **1824** / 14 745 |
| C1 tetto 0,5 | 2,35 | 1,49 | 1,09 | 0,79 | 1,84 | 3,15 | 0,58 / 0,32 / 0,15 | 380 / 946 / 3386 |
| C3 tetto 1 | 2,28 | 1,42 | 1,02 | 0,72 | 1,69 | 3,30 | 0,53 / 0,28 / 0,14 | 445 / 1147 / 4491 |

- **Convalida (212 giorni, 2026-01-01 → 2026-07-31)**: MDE = 3,2 di Sharpe annuo contro 1,94 (in campione) o 1,08 (corretto): potenza **0,45 / 0,21**. **Un esito negativo non è informativo**; uno positivo è plausibile anche con edge vero molto più basso (la soglia t ≥ 1,645 passa per caso con prob. 5 % a Sharpe nullo).
- **Test finale dal 2026-08-01**: finora (2026-12-02) 124 giorni: MDE 4,15, potenza 0,32 (naive) / 0,16 (corretto). Per potenza 0,8 al Sharpe corretto servono **≈ 1824 giorni (5,0 anni)**, a Sharpe in campione 567 giorni (1,6 anni, il rapporto diceva 1,7).
- Convalida e test finale insieme (212 + oggi 124 = 336 giorni) darebbero potenza ≈ 0,28 al Sharpe corretto: non cambia la conclusione.

---

## Risposte finali

**(1) H5 supera il cancello registrato? No.** Con la regola come scritta (varianza fra le prove registrata, N = 122/127): DSR C1 1,8e-06, C2 5,8e-04, C3 8,8e-05; per C3 il criterio 0,975 non è il registrato e il deep-through manca.
Tutte le cifre del rapporto sono riprodotte (799/687/1177 scambi, 14,37 pb/g, t 3,34, Sharpe 1,94, serie giornaliere identiche, 0,86 con N = 122 e V = 1/T, P(×2) 0,033 a L = 0,68, −118,92 USDC il 2025-10-10).

**(2) La regola va corretta, e l'esito dipende dall'N effettivo.** `V` non è la varianza fra le stime osservate ma `1/(T−1)` (o HAC) e va calcolata alla lunghezza della serie del candidato; N va sostituito da un N_eff con metodo fissato *prima*.
Con N = 127 nominale C1 fa 0,850 (a) / 0,882 (b): **non passa**; con N_eff 7,7 (rapporto di partecipazione) o ONC 2: passa (≥ 0,998); con N implicito 32 (nullo Monte Carlo): **passa (0,970/0,978)**; passa se e solo se N_eff ≤ 46 (a) / 58 (b).
C2 non passa a N = 32 né a 127. C3 passa a 127 (0,975/0,968) ma per effetto dei momenti di un giorno (0,886 con den = 1) e senza deep-through. **La correzione non promuove da sola: toglie un ostacolo mal posto e lascia un cancello sottile (un giorno, un N_eff incerto).**

**(3) Liquidazione del 2025-10-10, margine cross, C1 (le stesse 20 posizioni valgono per C2); C3 fra parentesi:**
**esclusa** per L ≤ 1,459 (1,635); **indecidibile** per 1,459 < L ≤ 1,504 (1,635 < L ≤ 1,700; fino a 1,547 / 1,744 con l'estremo favorevole max(O, C3)); **certa** oltre (perdita totale per backstop).
Isolato: a L = 1,4 liquidate 8–10 posizioni su 20 con certezza (≥ 8 a tutti gli estremi); a L ≤ 1 nessuna.
**L_safe = [1,432 ; 1,473]** (C1, buffer registrato k = 1,5) ; [1,459 ; 1,504] senza buffer; con un crollo 20 % più profondo del 10-10: [1,336 ; 1,37]. Senza il 2025-10-10 il minimo è 4,7: **un solo giorno su 1024 fissa il limite**. La banda indecidibile non contiene la leva scelta dalla regola (1,432) e nessuna fonte entro 20 €/mese la chiude.
Il mark non è lo stoppino HL: a 21:20 UTC tutti i luoghi stampano lo stesso minimo (HL 0,340, perp Binance 0,357, mark Binance 0,364, indice 0,376 del limite d'ingresso).

**(4) Che cosa deve contenere la pre-registrazione della convalida** (da scrivere e congelare *prima* di leggere il 2026, non in questa sessione):

1. **Una sola cella: C1** (H5 lungo, k = 2,5, terzile grande, h = 0, delta = 0): è l'unica registrata prima di qualunque risultato (riga 11, post hoc ma prima della valutazione); C3 nasce dopo i risultati e non ha deep-through. Se se ne vogliono due (C1, C3): correzione di Holm, soglia t ≥ 1,96 sul più forte, e deep-through di C3 da valutare nella scoperta *prima*.
2. **Metrica primaria**: media giornaliera netta del libro a esposizione unitaria (K = 20, w = 1/20), t HAC unilaterale; metrica secondaria: rendimento a L operativa con il modello di liquidazione. Soglia primaria **t ≥ 1,645** — ma dichiarare che con 212 giorni la **potenza è 0,21–0,45** e che l'esito va classificato come *non informativo* se negativo.
   Alternativa onesta: dichiarare la convalida **test di non-falsificazione** (cade se media netta ≤ 0 o t < 0) e rimandare la promozione al test finale con ≥ 1000 giorni, oppure cumulare i giorni fino alla potenza 0,8 con una regola di arresto fissata prima.
3. **Soglia di passaggio della scoperta (DSR) corretta**: `V = 1/(T−1)`, N_eff con metodo fissato (rapporto di partecipazione *e* nullo Monte Carlo del massimo; riportare entrambi), N_totale dichiarato (127 + prove dell'audit), soglia 0,95, e il criterio «una giornata» (momenti con e senza il giorno).
4. **Modello di liquidazione con la forchetta**: i quattro estremi (ref min(O,C3); i_d; i_4h; ii) e le sensibilità (ref_max, mantenimento ×0,5/×2, profondità +10/+20/+30 %); la meccanica in due fasi (book-liquidation poi backstop a 2/3 del mantenimento, cross: tutto il margine); la `meta` del momento (storia di `maxLeverage`/tabelle, scaricata prima).
5. **Leva**: L_op ≤ L_pess alla *profondità* scelta, non solo k = 1,5 sul mantenimento. Per C1: L_op ≤ **1,34** (copre un crollo 20 % più profondo del 2025-10-10); senza leva (L ≤ 1) la liquidazione è esclusa.
   Cross, non isolato. P(liquidazione) dichiarata a entrambi gli estremi; nessuna leva nella banda indecidibile.
6. **Regole di coda**: il tetto alle posizioni è ammesso solo come **budget ex ante di ordini a riposo** con ordinamento deterministico (da pre-registrare e valutare nella scoperta come prova nuova); il tetto dell'engine (random fra i fill) **non è una regola** e non va usato per dimensionare. Nessun filtro di regime (1 evento vincolante su 27 episodi).
7. **Potenza** esplicita: MDE 3,2 (212 g); giorni per 0,8 all'effetto corretto 1824; regola di cumulo.
8. **Controlli secondari dichiarati**: A1 (barre n = 0 mascherate), conferma Binance dei fill (D3: libro senza i fill solo-HL), deep-through, funding completo per tutte le monete (non 57), `meta` storica.
9. **Errata**: `scope.track_a` della riga 0; il lettore unico (rendere `crypto.hlb status` un lettore sotto il caricatore); `tools/hl_archive` e `hl_mark_bracket_v1` da spingere.

---

## Registro dell'audit e conteggio delle prove

Catena propria `docs/research/track_b_hl_01/audit/registry_audit.jsonl` (8 righe, `python -m research.registry verify` → OK), che cita la testa del registro dello studio
(`10a1a0cc…`, 127 prove) senza modificarlo (scriverci avrebbe cambiato N per ogni esecuzione futura di `registered_trials()`).

| Riga | Contenuto | Prove |
|---|---|---|
| A0 | perimetro, input mancanti, scelte dei punti 1–2 (motore, tre giorni con seme, variante n = 0, N_eff) | 3 (A1 su C1, C2, C3) |
| B0 | giorni di stress, estremi, margini, buffer, regole di coda, bootstrap, potenza | 14 |
| B1 | emendamento *dopo* un primo sguardo (dichiarato) a `ref_mark`/`ref_index`, mantenimento | 2 |
| B2 | lettura di R3, esecuzione alla liquidazione, tetto non implementabile | 0 |
| D0 | **dichiarazione a posteriori** di calcoli fatti prima di registrarli: fattore di Lo, DSR con den = 1, influenza del giorno migliore, nullo Monte Carlo, `day_level`, tabella per moneta | 0 (4 diagnostiche) |
| D1 | sensibilità alla profondità; bootstrap con edge corretto | 2 |
| D2 | estremo favorevole max(O, C3) | 1 |
| D3 | conferma Binance dei fill | 1 |

Prove dell'audit: **23 registrate + 4 diagnostiche dichiarate in D0 (Lo, den = 1, influenza del giorno migliore, nullo Monte Carlo) = 27**; N totale ≈ 127 + 27 = **154**. (Il campo `cumulative_trials_audit` delle righe resta a 0 per errore di schema: fanno fede `trials_registered_by_this_line` e questa tabella.)
Le uniche scelte fatte *dopo* aver visto un numero sono dichiarate in B1 (primo sguardo al 2025-10-10) e D0.

## Cosa non è verificato

- Il mark vero del 2025-10-10: la forchetta usa proxy CEX (indice e perp Binance; Bybit/OKX/Gate/MEXC assenti) e i minimi HL a 4h/giornalieri; il prezzo HL entro la barra e il mid HL minuto per minuto sono sconosciuti.
- `maxLeverage` e tabelle di margine **di oggi**, non del 2025-10-10 (sensibilità ±3,5 % su L\*); il testo della documentazione dei prezzi robusti è «1 anno fa».
- Margini degli ordini a riposo: ~31–62 ordini al giorno da 50 USDC su 1000 USDC: la regola della venue sul margine degli ordini non è stata verificata; l'ammissione casuale fra i fill è un'assunzione dello studio.
- Nessun perp rimosso da `meta` (sonda su ~90 nomi, 3 fuori da `meta`, nessuno con scambi).
- Confronto con `hl_mark_bracket_v1`: impossibile (file assenti).
- L'edge fuori dal 2023-03 → 2025-12 (mercato rialzista): la storia 2020–2022 è usata solo per la frequenza dei crolli.

## File e come riprodurre

Codice (da zero) e risultati in `docs/research/track_b_hl_01/audit/`; dati grezzi **non** committati (`results/raw_manifest.json`: righe, estremi temporali, sha256).

```bash
cd docs/research/track_b_hl_01/audit
python fetch_hl.py meta   --out $RAW22
python fetch_hl.py candles --interval 1d --start 2021-01-01 --end 2025-12-31 --out $RAW22
python fetch_hl.py candles --interval 4h --start 2024-08-17 --end 2025-12-31 --out $RAW4H
python fetch_funding_trades.py $DERIVED $RAW            # DERIVED = quantdesk-data track_b_hl_01_v1/ (PR #8)
python dsr_audit.py --derived $DERIVED --study-results ../results --out results/dsr_audit.json
python h5_integrity.py --raw $RAW22 --derived $DERIVED --out results/h5_integrity.json
python h5_accounting.py --raw $RAW22 --derived $DERIVED --funding $RAW/funding_trades.parquet --out results/h5_accounting.json
python stress_days.py --raw $RAW22 --out results/stress_days.json
python build_jobs.py $RAW22 results/stress_days.json $CEX/jobs_stress.csv $CEX/trades_all.parquet
python fetch_cex.py binance --pairs "<HL:BINANCE,...>" --days 2025-10-09,...,2025-10-13 --out $CEX
python fetch_cex_jobs.py $CEX/jobs_stress.csv $CEXS
python run_window.py --day 2025-10-10 --cex $CEX/binance_1m.parquet --trades $CEX/trades_all.parquet --raw1d $RAW22 --raw4h $RAW4H --out results/window_2025-10-10.json
python stress_runs.py --raw1d $RAW22 --raw4h $RAW4H --cexdir $CEXS --stress results/stress_days.json --funding $RAW/funding_trades.parquet --out results/stress_runs.json
python day_level.py ... ; python long_history.py ... ; python long_history_stats.py ... ; python final_analysis.py ... ; python extras.py $SP ; python cex_confirm.py $SP results/cex_confirm.json ; python make_tables.py
```
