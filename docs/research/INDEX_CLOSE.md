# S3 — L'ultima mezz'ora dell'indice: fonte pubblica, pre-registrazione, disegno, cancello a priori

Data: 2026-11-23/24. Ramo `research/index-close` (da `main`) in `stochastic-manifold-engine` e in `quantdesk-data`.
Nessun ordine, nessuna chiave, nessun conto; IBKR non usato; nessuna modifica a `CLAUDE.md`, ad `agent/`, ai protocolli
congelati; il ramo `research/fda-calendar` non è stato letto. **Nessun prezzo della finestra di conferma
(2016-01-01 → 2026-07-31) è stato esaminato** (prima della correzione d'audit F1 il caricatore li leggeva in memoria per
il solo controllo di validità, senza usarli: §5); **nulla dal 2026-08-01 è stato richiesto o letto, in nessuna forma.**

Materiali: codice `backend/research/index_close/` (puro + I/O separati), test `backend/tests/test_index_close.py`,
registro `docs/research/index_close/registry.jsonl` (formato `research/registry.py`, catena di hash), risultati
`docs/research/index_close/results/`, controlli di metadati `docs/research/index_close/meta/`, note di fonte
`docs/research/index_close/sources/` (scritte da subagenti Sonnet, rilette da me), dati
`quantdesk-data/index_close_v1/` (ramo `research/index-close`, MANIFEST con sha256).

Etichette: **VERIFICATO** (visto in questa sessione, con comando o pagina), **NON VERIFICATO**, **MISURATO** (numero di
questo studio, con il file), **DERIVATO** (aritmetica dichiarata), **IPOTESI**.

## 0. Esito in breve

**Letture scelte senza l'utente** (dichiarate qui, prima di tutto). (i) "Fonte pubblica e gratuita, senza chiavi":
escluse le fonti che richiedono credenziali anche se gratuite (lo storico in blocco di Dukascopy passa da un bucket S3
*requester pays*: servono credenziali AWS) e i mirror senza provenienza. (ii) Il cancello a priori del progetto
(DISCOVERY_FRONTIER §6.5, §8.6) è un cancello di questo studio: se il disegno non promette una conferma con potenza
$\ge0{,}80$, C1 **non si esegue** e la finestra di conferma resta intatta. (iii) "Netto rispetto al buy-and-hold e alla
liquidità": la strategia è piatta fuori dalla mezz'ora, quindi il suo conto è già una sovrapposizione (DF Oss. 2.2) e
la si confronta con il buy-and-hold dell'indice e con la cassa a tasso zero.

| Voce | Esito |
|---|---|
| Fonte | **HistData.com, SPXUSD a 1 minuto** (CFD sull'S&P 500, solo denaro, volume 0), 2010-11-14 → 2026-07-31, senza chiavi. L'orologio dei file **non** è quello della FAQ: è l'ora di New York fino al 2018 e "UTC−5/UTC−4 secondo l'ora legale europea" dal 2019, deciso dalla sola presenza delle righe (§1.3) |
| Finestre | disegno **2010-11-15 → 2015-12-31** (la fonte parte nel 2010-11: ridotto rispetto alla bozza); conferma **2016-01-01 → 2026-07-31** (invariata) |
| Pre-registrazione | riga 1 del registro, commit `f5332ba` spinto prima di leggere un prezzo; `rules.py` sha256 `f56cb311…` |
| Disegno | 8 varianti (regime VIX × soglia × latenza), $\beta$ in finestra espandente (causale). Lordo per operazione **+5,2 … +7,2 pb**, netto al costo di stress **−1,5 … +0,4 pb**; selezionata V4 (+0,34 pb, ES 2,4, $t=0{,}14$) |
| **Cancello G0** | **fallito**: effetto dopo la penalità di selezione fra 8 = **0**; potenza prevista di C1 **0,05** (serve 0,80); MDE previsto di C1 **3,8 pb** per operazione. Verdetto pre-registrato: **"non dimostrabile con i dati disponibili"** |
| Audit (Sonnet, a codice fermo) | nessun difetto che cambi G0 o il disegno; 8 rilievi, corretti F1 (lettura in memoria dei prezzi della conferma, mai esaminati), F3, F4, F5; disegno rifatto identico (§5) |
| **C1** | **non eseguito** (cancello precedente fallito; nessuna variante provata dopo) |
| Netto % al giorno (conto da 1000 €, leva ≤ 10, sul disegno, $\beta$ causale) | **+0,018 %/g** (ES HAC 0,023; IC 90 % $[-0{,}020;+0{,}056]$) a costi base; **−0,011 %/g** $[-0{,}048;+0{,}025]$ a costi di stress. Obiettivo: 0,499 %/g. Buy-and-hold dell'indice nello stesso periodo: +0,047 %/g |
| Termine che decide | **il costo per giro contro il lordo**. L'effetto della letteratura c'è nel 2011–2015 (pendenza 0,04, $t_{\rm HAC}=2{,}5$, $R^2=2{,}1\,\%$), ma vale **+1,7 pb lordi al giorno** con la regola del segno e **+7 pb** per operazione nei giorni selezionati, contro un giro che costa **3,8 pb** (base) e **6,7 pb** (stress) ai livelli d'indice di allora. G0 passerebbe solo con un costo per giro $\le0{,}8$ pb (§6.3) |

**L'obiettivo $+0{,}5\,\%$ al giorno è fuori portata per questo meccanismo anche senza attriti**: con i numeri del
disegno la regola del segno a leva di Kelly (×28–32, sopra il tetto ESMA di 20) darebbe 0,23–0,26 %/g lordi, e a 20:1
0,21–0,23 %/g, prima di qualsiasi costo (§6.3).

**Passo successivo** (§9): nessuna conferma di S3 con un CFD al dettaglio. Se l'utente vuole ancora sapere se
l'effetto esiste nel 2016–2026, la domanda giusta è sul **lordo** (senza costi, come misura di esistenza, non di
eseguibilità), oppure su un veicolo con costo per giro $\le1$ pb (future micro MES, che chiede più capitale): una
sessione **Opus** breve per una nuova pre-registrazione con quella domanda, se e solo se l'utente lo decide.

## 1. Fonti valutate e scelta

### 1.1 Tabella (solo metadati: raggiungibilità, date, conteggi, orari, licenze; mai prezzi)

Dettaglio con comandi e stato in `index_close/sources/sources_eval.md` (subagente Sonnet) e, per Dukascopy, i miei
controlli (`meta/` e §1.2).

| Fonte | Strumento | Raggiungibile dal sandbox | Granularità | Copertura | Fuso | Licenza / termini | Chiave | Verdetto |
|---|---|---|---|---|---|---|---|---|
| **HistData.com** | SPXUSD (CFD S&P 500), solo denaro, volume 0 | sì (pagina + POST `/get.php` con token del modulo) | 1 minuto, barra solo se c'è un tick | 2010-11-14 18:00 → 2026-07-31 16:13 (file 2026-07); file annuali 2010–2025, mensili 2026 | **dedotto dai dati** (§1.3); la FAQ dice "EST senza ora legale", smentita | "no warranty … use the data at your own will and risk"; nessuna pagina di termini (404) | no | **scelta** |
| Dukascopy datafeed | USA500IDXUSD | sì, ma **429** dopo ~1 richiesta ogni pochi secondi (VERIFICATO: risposta `{"error": "Too Many Requests. For instructions, see: https://wiki.dukascopy.com/en/development/data-export/"}`) | tick, candele min/ora/giorno | candele giornaliere con volume > 0: 2013 (203 giorni), dal 2014 completo (MISURATO, conteggi); nessun dato utile prima del 2013 | UTC (NON VERIFICATO sulla pagina) | la pagina indicata dal 429 rimanda allo storico in blocco su S3 *requester pays* (**credenziali AWS**); i termini del sito vietano di "construct a database" (lettura del subagente) | sì, per lo storico in blocco | scartata: parte dal 2013 e lo scarico pratico richiede credenziali |
| Stooq | ^SPX, SPY.US | no: sfida JavaScript, `stooq.pl` irraggiungibile | — | — | — | — | — | scartata |
| Finam | SPY | no: 403 / 400 | — | — | — | — | — | non determinabile |
| Kibot, FirstRate, Pi Trading, BacktestMarket | — | sì | — | gratuito solo campioni recenti o nessun S&P | — | a pagamento | — | scartate |
| Mirror Hugging Face (`thillsss/SPX-MES-VIX-data` 2008–2026, `CarlosSilva1/us500-ticks` 2021–2026, altri) | SPX, MES, US500 | sì | 1 min / tick | vedi note | — | **nessuna provenienza** o licenza dichiarata dal caricatore | no | scartati (provenienza ignota) |
| Yahoo Finance | SPY, ^GSPC | non provato | 1–5 min | solo 7–60 giorni recenti (NON VERIFICATO, documentazione) | — | — | no | inutile per la storia |

### 1.2 Scelta

HistData è l'unica fonte senza chiavi con storia intraday dal 2010 raggiungibile dal sandbox. Difetti dichiarati
prima dei dati: è il **denaro** di un CFD di un fornitore non nominato (non il CFD IBUS500 di IBKR, non SPY), senza
volume; parte nel 2010-11 (la bozza voleva il 2005); minuti mancanti quando non arrivano tick (anni iniziali più
radi). Per la domanda (rendimento della mezz'ora finale di un CFD che segue il future) un CFD è il veicolo che
l'utente userebbe; la differenza fra due CFD sullo stesso future in 30 minuti è assunta piccola e non è misurabile qui.

### 1.3 Orologio dei file: deciso dalla sola presenza delle righe

La FAQ di HistData dice "Eastern Standard Time WITHOUT Day Light Savings" (UTC−5 fisso). Ho controllato tre convenzioni
guardando **dove cadono le pause note del future** (pausa giornaliera CME, fermo delle 16:15–16:30 New York prima del
2021) per anno e per categoria d'ora legale (estate, inverno, settimane di disallineamento USA/UE), contando solo se
in un intervallo di 15 minuti esiste almeno una riga (`meta/clock_check2.py`, `clock_check3.py`, uscite `.json`):

- **dal 2019**: con la convenzione "eu" (UTC−4 nell'ora legale europea, UTC−5 altrimenti) il profilo è identico in
  estate, inverno e settimane di disallineamento (quotazioni fino alle 16:15 New York, nessuna fino alle 18:00, in
  tutte le sedute); con "UTC−5 fisso" la pausa si sposta di un'ora d'estate; con "ora di New York" si sposta di un'ora
  nelle settimane di disallineamento. **Regola: "eu"**, che coincide con New York tranne nelle 2–3 settimane l'anno
  di disallineamento, dove il file vale New York − 1 h;
- **2011–2018**: estate e inverno coincidono con "eu"/"ny" (fermo 16:15–16:30 visibile, pausa 17:30–18:00), mentre
  nelle settimane di disallineamento il profilo coincide solo con **"ny"** (ora locale di New York).
- Il passaggio cade fra il 2018-11-05 e il 2019-03-09, dove le due convenzioni coincidono: la data 2019-01-01 della
  regola registrata è esatta per ogni minuto scambiato. Nessuna riga dopo il 2026-07-31 20:13 UTC.

Un errore d'un'ora nelle settimane di disallineamento sposterebbe la "mezz'ora finale" sulla 14:30–15:00: è il
rischio di misura più grosso della fonte, ed è stato chiuso prima di leggere un prezzo.

### 1.4 Copertura (presenza delle righe, `meta/coverage.py`)

Sedute NYSE intere con tutti gli istanti necessari (chiusura precedente, 15:30, ingresso, uscita): 2011–2022 tra 241 e
250 l'anno; **2023: 153 su 248** (buchi del fornitore, soprattutto d'estate); 2024–2025: 244; 2026 (gen–lug): 145.
Disegno: 1258 sedute complete; conferma: 2515 (latenza 1) – 2540 (latenza 5). Le sedute incomplete sono escluse e
contate, mai riempite.

## 2. Pre-registrazione (riga 1, commit `f5332ba`, prima di leggere un prezzo)

Tutto in `backend/research/index_close/rules.py` (sha256 nella riga 1, i 23 file di dati fissati con il loro sha256).
In sintesi:

- **Istanti** (New York, barre a 1 minuto etichettate dall'apertura): $C_{\rm prev}$ = chiusura dell'ultima barra in
  [15:55, 16:00) della seduta precedente (13:00 se mezza giornata); $P_{15:30}$ = ultima barra in [15:25, 15:30);
  **ingresso** all'apertura della prima barra in [15:31, 15:36) (latenza 1) o [15:35, 15:40) (latenza 5); **uscita**
  all'apertura della prima barra in [15:59, 16:15) (ordine a tempo inviato alle 15:59). Mezze giornate escluse.
- **Previsore**: $\mathrm{ROD}_t=\ln P_{15:30}-\ln C_{\rm prev}$ (resto della giornata con la notte: Baltussen–Da–
  Lammers–Martens, letto per intero; la sola prima mezz'ora ha $R^2$ fuori campione negativo su ES e perde la gara con
  ROD). $\hat r_t=\beta_{s_t}\,\mathrm{ROD}_t$, una pendenza per stato di regime $s_t$ (a: VIX ≥ mediana a 252 sedute;
  b: VIX3M/VIX < 1), osservazioni FRED datate prima della seduta.
- **Regola**: alle 15:30 si apre nel verso di $\hat r_t$ se $|\hat r_t|>c_{\rm base}(P_{15:30})+\delta$; stop a
  $1{,}5\hat\sigma_t$ (EWMA a 20 sedute del quadrato del rendimento 15:30–16:00, solo sedute precedenti), riempito a
  $\min(\text{apertura},\text{stop})$ meno 1 punto di slittamento; nessun take-profit.
- **Costi per giro** (frazione del nozionale): base $\max(3\text{ pb},\,1\text{ pb}+0{,}5\text{ pt}/P)$, stress
  $\max(5\text{ pb},\,1\text{ pb}+1{,}0\text{ pt}/P)$; 1 pb = 2 × commissione IBKR IBUS500 0,005 % (VERIFICATO); la
  forchetta in punti è una griglia perché nessuna fonte primaria UE la pubblica (IG 0,4 pt su una pagina non UE, IBKR
  "future + spread del fornitore" senza numero: `sources/cfd_costs.md`). Nessun finanziamento (piatti prima delle 16:00).
- **Varianti** (8, il massimo della bozza): regime {a, b} × $\delta\in\{0,2\}$ pb × latenza {1, 5} min.
- **Selezione**: nel disegno $\beta$ in finestra **espandente** (solo sedute precedenti; prime 250 sedute di
  riscaldamento), statistica = $t_{\rm HAC}$ della media netta per operazione al costo di **stress**, fra le varianti con
  ≥ 100 operazioni.
- **G0** (DF §8.6): $\hat s_{\rm shr}={\rm sign}(\hat s)\sqrt{(\hat s^2-2\ln8/n_{\rm eff})^+}$; potenza prevista di C1
  con $n$ e ES ricavati dal disegno e dal numero di sedute complete della conferma (solo presenza delle righe);
  **si procede solo se media netta di stress > 0 e potenza ≥ 0,80**.
- **C1** (un colpo): media netta di stress per operazione > 0 con $t_{\rm HAC}\ge1{,}645$ **e** positiva in entrambe le
  metà (2016–2020, 2021–2026-07). Obiettivo (secondo cancello, solo riportato): crescita logaritmica media del conto
  ≥ ln 1,005 per seduta.
- **Portafoglio**: 1000 € (trattati come USD), esposizione $f_t=\min(10,(|\hat r_t|-c_{\rm base})^+/\hat\sigma_t^2)$,
  unità intere, commissione max(1 USD, 0,005 %) per ordine, chiusura forzata ESMA al 50 % del margine iniziale del 5 %,
  protezione dal saldo negativo.
- **Potenza a priori** (prima dei dati; `study.apriori_power`, riga 1): con 2515 sedute di conferma, $s=25$–35 pb per
  operazione e una frazione di sedute negoziate 1 / 0,5 / 0,25, l'MDE va da **1,2 a 3,5 pb**; per un netto vero di 2 pb
  la potenza va da 0,42 a 0,99.

**Differenze dalla bozza (§6.1 di SCENARIOS_PROBABILITY), dichiarate nella riga 1**: fonte (HistData invece di SPY da
IBKR); finestra di disegno ridotta al 2010-11 → 2015-12; previsore ROD con pendenza per regime invece di
$\beta_1x_1+\beta_2x_2$; latenza come dimensione delle varianti al posto dei due orari d'ingresso; uscita alle 15:59
invece che alla barra delle 15:55; costi = massimo fra pb fissi e punti/prezzo; cancello G0 aggiunto; slittamento dello
stop; unità intere e regole ESMA nel portafoglio. **Rischi dichiarati prima**: prezzo di un fornitore diverso da IBKR;
cambio di fornitura nel 2019; buchi del 2023; letteratura dopo il 2013 nulla (un blog su SPY 2013–2019 e un blog di un
fornitore su SPX 2022–2026, entrambi letti prima della riga 1; KQ3 su perpetual 2026); il periodo di disegno è a bassa
volatilità e lo conosco dall'addestramento.

## 3. Disegno (riga 2, commit `2911e95`; `results/design.json`)

1278 sedute intere 2010-11-15 → 2015-12-31; valutate 1027–1028 dopo il riscaldamento (dal 2011-11-11). Medie per
operazione in pb del nozionale; ES e $t$ con Newey–West sul netto di stress.

| Var. | regime | $\delta$ | latenza | sedute valutate | operazioni | stop | lordo | netto base | netto stress | ES | $t_{\rm HAC}$ |
|---|---|---|---|---|---|---|---|---|---|---|---|
| V1 | a | 0 | 1 | 1027 | 234 | 25 | +5.23 | +1.37 | -1.48 | 1.57 | -0.94 |
| V2 | a | 0 | 5 | 1028 | 201 | 17 | +5.42 | +1.58 | -1.27 | 1.72 | -0.74 |
| V3 | a | 2 | 1 | 1027 | 145 | 14 | +5.97 | +2.13 | -0.70 | 2.15 | -0.33 |
| **V4** | a | 2 | 5 | 1028 | 114 | 9 | +7.00 | +3.17 | **+0.34** | 2.39 | **+0.14** |
| V5 | b | 0 | 1 | 1027 | 178 | 21 | +5.29 | +1.43 | -1.44 | 1.68 | -0.85 |
| V6 | b | 0 | 5 | 1028 | 161 | 14 | +5.84 | +1.94 | -0.95 | 1.73 | -0.55 |
| V7 | b | 2 | 1 | 1027 | 61 | 9 | +7.16 | +3.27 | +0.39 | 3.61 | +0.11 |
| V8 | b | 2 | 5 | 1028 | 47 | 5 | +6.99 | +3.04 | +0.08 | 3.00 | +0.03 |

**Selezione: V4** (regime VIX ≥ mediana, $\delta=2$ pb, latenza 5 minuti); $\beta$ congelati sul disegno intero:
$\beta_0=0{,}0038$ (VIX sotto la mediana), $\beta_1=0{,}0495$ (sopra).

**G0** (MISURATO, riga 2): $\hat s=0{,}0149$, $n_{\rm eff}=93{,}7$ (114 operazioni), $2\ln8/n_{\rm eff}=0{,}044\gg\hat s^2$
⇒ $\hat s_{\rm shr}=0$; operazioni previste in C1 282, ES previsto 1,52 pb, **MDE previsto 3,8 pb, potenza 0,05**.
**Fallito.** Anche senza la penalità di selezione la potenza per +0,34 pb sarebbe 0,08. Per regola: **nessuna conferma,
nessuna variante**; la riga di arresto (§5) lo registra. La regola "congelata" esiste solo come candidata nella riga 2:
non c'è una riga di congelamento per C1, perché C1 non si esegue (riga 5, `stop`).

## 4. Descrittivi sul disegno (esplorativi; dati già letti; non decidono nulla)

`results/design_descriptive.json`, riga 4 del registro.

- **L'effetto della letteratura c'è, della taglia della letteratura**: pendenza del rendimento 15:31→15:59 su ROD
  0,040 ($t_{\rm HAC}$ 2,46, $R^2$ 2,1 %) con latenza 1; 0,035 ($t$ 2,63, $R^2$ 1,95 %) con latenza 5 (BDLM su ES
  1982–2020: 0,062, $R^2$ 3,4 %). Regola del segno su tutte le sedute: **+1,67 pb lordi al giorno** (ES 0,72, $t$ 2,3);
  per VIX: < 15 **0,0**; 15–25 +2,2 ($t$ 2,6); ≥ 25 +5,9 ($t$ 1,1, 114 sedute). Per anno: 2011 +3,2; 2012 +0,5; 2013 +3,2;
  2014 +1,2; 2015 +0,5. Movimento medio assoluto della finestra: 14–15 pb.
- **V4**: lordo +7,0 pb per operazione ($t$ 2,8), costo medio 3,8 pb (base) e 6,7 pb (stress): ai livelli d'indice
  2011–2015 (1100–2100 punti) il termine in punti domina il minimo in pb. Griglia di costo piatto: netto +6 (1 pb),
  +4 (3 pb), +2 (5 pb), −1 (8 pb), −3 (10 pb). Le 5 operazioni migliori fanno il **40 %** del lordo totale; senza di
  esse il netto di stress è **−2,3 pb**. Lordo per anno: 2011 +21 (12 op.), 2012 +12 (6), 2013 +9 (16), 2014 +2,5 (27),
  2015 +4,9 (53): l'effetto per operazione cala mentre le operazioni crescono.
- **Conto da 1000 €** (V4, $\beta$ espandente, 1028 sedute dal 2011-11-11, 114 operazioni, in media 6,2 unità ≈ 9× il
  capitale):

| | NAV finale | crescita log media %/g (ES HAC) | IC 90 % | max drawdown | P(dimezzamento in 252 sedute) | chiusure ESMA |
|---|---|---|---|---|---|---|
| costi base (forchetta 0,5 pt) | 1206 € | +0,018 (0,023) | $[-0{,}020;+0{,}056]$ | 16 % | 0,00 | 0 |
| costi stress (1,0 pt) | 891 € | −0,011 (0,022) | $[-0{,}048;+0{,}025]$ | 28 % | 0,00 | 0 |
| buy-and-hold indice (prezzo, senza dividendi, senza leva) | +61 % | +0,047 | | | | |
| liquidità (tasso 0) | 0 | 0 | | | | |
| obiettivo | | **+0,499** | | | | |

## 5. Audit a codice fermo (subagente Sonnet)

Un subagente Sonnet ha letto tutto il codice a codice fermo (`index_close/results/audit.md`), con prezzi solo prima del
2016 e, per la conferma, solo presenza delle righe. **Verdetto: nessun difetto che possa cambiare G0 o i numeri del
disegno.** Controlli indipendenti: riconversione di tutti i 4 599 353 timbri con `pandas` (0 discordanze con la regola
dell'orologio, serie convertita strettamente crescente); ampiezza delle barre di denaro che salta al timbro 09:30 e ha i
picchi alle 08:30 e 10:00 in ogni anno e categoria d'ora legale del disegno (conferma indipendente dell'orologio e
dell'etichetta "apertura della barra"); sedute per anno uguali a quelle NYSE; nessun look-ahead in $\hat\sigma$, $\beta$,
regime, soglia, stop.

| | Gravità | Rilievo | Correzione (riga 3 del registro, `amendment`) |
|---|---|---|---|
| F1 | media, processo | il caricatore leggeva in memoria **anche i prezzi 2016–2026-07** (solo per il controllo "prezzo > 0 e finito"), senza che nessuna statistica li usasse | il disegno ora legge solo i file della sua finestra, il conteggio di G0 solo i timbri (`data.load_times`); disegno rifatto su una copia del registro: **identico**. Le righe successive dicono "prezzi della conferma esaminati: 0" e dichiarano la lettura in memoria precedente |
| F2 | interpretazione | G0 è deciso dal livello di costo pre-registrato; a costo zero passerebbe | nessuna (è il risultato, §6.3) |
| F3 | bassa, ottimistica | `count_complete` non chiedeva P_close | richiesto; sedute della conferma 2540 → 2540 |
| F4 | bassa | il cambio d'ora UE non avviene a mercato chiuso per questo CFD (domenica sera di ottobre 2019–2025: un'ora di barre domenicali mal etichettata) | docstring corretta; nessun istante lun–ven toccato |
| F5 | bassa | solo `rules.py` era fissato da sha256 | sha256 di ogni file del pacchetto nelle righe 3 e 5 |
| F6 | bassa, ottimistica | stop del corto sul massimo del denaro (la lettera lo farebbe scattare prima), riempimento dello stop limitato a ±1 punto, latenza zero all'apertura della barra | non corretto (C1 non eseguito); ≤ 9 operazioni su 114, < 0,3 pb sulla media |
| F7 | bassa | l'idoneità di un'operazione richiede la barra d'uscita (2 sedute) | non corretto |
| F8 | info | comando `descriptive` assente nel file letto dall'auditore (aggiunto dopo) | — |

Solo F3 e F6 vanno nel verso ottimistico, e sono irrilevanti rispetto allo scarto fra lo Sharpe per operazione osservato
(0,015) e quello che G0 avrebbe chiesto (≈ 0,27).

## 6. C1, esecuzione, e che cosa ha deciso

### 6.1 C1

**Non eseguito**: il cancello G0 è fallito al disegno (§3). `study.confirm` rifiuta (test `test_confirm_*`); la
riga 5 del registro (`stop`) chiude lo studio. G0 ha usato della conferma solo il **numero di sedute complete**
(presenza delle righe). La finestra 2016–2026-07 resta disponibile per una domanda diversa, pre-registrata da capo.

### 6.2 Esecuzione (costi pessimistici, fonti)

CFD IBKR IBUS500 per un cliente al dettaglio SEE: commissione 0,005 % con minimo 1 USD per ordine (VERIFICATO); prezzo
= future + forchetta aggiuntiva del fornitore di liquidità, **numero non pubblicato** (VERIFICATO il testo); margine
5 % (20:1) per gli indici principali, chiusura forzata al 50 % del margine, protezione dal saldo negativo (ESMA,
VERIFICATO sul comunicato; misure nazionali permanenti confermate dalla dichiarazione ESMA del 2026-02-24); finanziamento
notturno benchmark ± 1,5 % (+1 % per i clienti al dettaglio, ambiguo), **irrilevante qui** (piatti prima della
chiusura). IG US 500: 0,4 pt nelle ore USA su una pagina non UE (NON VERIFICATO per l'entità UE). Dettagli:
`sources/cfd_costs.md`. A 1000 € il minimo di 1 USD per ordine pesa 0,9 pb per lato su un nozionale di ~11 000 USD.

### 6.3 Il termine che decide (DERIVATO dai numeri del disegno)

- **Costo contro lordo.** G0 chiede, con l'ES previsto di C1 (1,52 pb), un effetto dopo la penalità di almeno
  $2{,}487\times1{,}52=3{,}8$ pb, cioè $\hat s_{\rm shr}\ge0{,}164$, cioè $\hat s\ge\sqrt{0{,}164^2+0{,}044}=0{,}267$, cioè un
  netto nel disegno di almeno **6,2 pb** per operazione con la dispersione di V4 (23 pb): con un lordo di 7,0 pb serve un
  costo per giro **≤ 0,8 pb**. Un CFD al dettaglio costa 3–7 pb; un future micro (MES) circa 0,8–1 pb ma con un
  nozionale (~30 000 USD) che a 1000 € non si dimensiona. A costo zero G0 passerebbe (potenza 0,95): il lordo c'è, il
  netto no.
- **Obiettivo.** Regola del segno sul disegno: media 1,67 pb, deviazione 23–25 pb per seduta ⇒ leva di Kelly 28–32,
  crescita **0,23–0,26 %/g senza attriti**, 0,21–0,23 %/g al tetto di 20:1. Con i costi la crescita è ~0 (§4). L'obiettivo
  di 0,5 %/g richiederebbe uno Sharpe giornaliero del flusso attivo di 0,10 (SCENARIOS §2.2): qui è 0,07 lordo e ~0 netto.
- **Nota sui livelli dell'indice.** Il costo in punti rende il disegno (indice a 1100–2100) più caro della conferma
  (indice a 2000–6900, dove vale il minimo di 3/5 pb). Anche così: con 5 pb di stress il netto di V4 sarebbe +2,0 pb,
  potenza 0,37 senza penalità e $\hat s_{\rm shr}=0$ con la penalità. Il verdetto di G0 non dipende da questo.

## 7. Bozza di verifica in avanti

Non scritta: C1 non è passato (non è stato eseguito).

## 8. Che cosa non è verificato

- **Prezzo eseguibile**: il denaro di un CFD di un fornitore non nominato su HistData non è il prezzo di IBUS500; la
  forchetta di IBKR non è pubblicata; quella di IG è su una pagina non UE. I costi sono griglie, non misure.
- **Orologio**: dedotto dalla presenza delle righe attorno alle pause note del future (non da una documentazione);
  la FAQ di HistData è smentita dai dati. Le aperture delle 09:30 non entrano nella regola.
- **Fonte**: nessuna licenza formale di HistData oltre l'esclusione di garanzia; redistribuzione dei file in
  `quantdesk-data` (privato) NON VERIFICATA come permessa.
- **Letteratura**: Gao–Han–Li–Zhou non letto (403/404 su tutte le copie): i suoi numeri non entrano; Baltussen et al.
  letto per intero (`sources/literature.md`); le repliche dopo il 2013 sono blog (uno scritto con un modello), non
  articoli.
- **Calendario**: chiusure straordinarie 2010–2026 aggiunte a mano (Sandy, Bush, Carter); altre eventuali no.
- **Portafoglio**: EURUSD ignorato; unità intere assunte (le unità frazionarie del CFD IBKR non verificate); interessi
  sulla liquidità ignorati; imposte (26 %) non applicate.

## 9. Passo successivo e modello consigliato

1. **Nessuna conferma di S3 con un CFD al dettaglio**: il disegno mostra che il netto per operazione è zero entro
   ±2 pb e che servirebbe un costo per giro ≤ 0,8 pb per avere una conferma con potenza. La finestra 2016–2026 resta
   intatta.
2. Se l'utente vuole comunque sapere se il "momentum di fine giornata" esiste ancora nel 2016–2026 (domanda di
   esistenza, non di eseguibilità): una sessione **Opus** breve che pre-registri un C1 sul **lordo** della regola del
   segno su tutte le sedute (nessuna selezione: $K=1$; MDE previsto ≈ 1,2–1,7 pb con ~2500 sedute), sapendo in anticipo
   che anche un esito positivo non porta all'obiettivo (§6.3). Il lavoro meccanico può andare a Sonnet.
3. Per S3 come strategia servirebbe un veicolo da ≤ 1 pb per giro (future micro) e un capitale che lo dimensioni
   (≥ 10–30 mila €): fuori dal perimetro di 1000 €.
4. Il secondo scenario scelto in SCENARIOS_PROBABILITY (S8, opzioni sugli utili) resta vincolato a una fonte di catene
   d'opzioni storiche: una sessione **Sonnet** di ricerca della fonte prima di tutto.

## Appendice — riprodurre

```bash
cd backend
```

```bash
python -m research.registry verify ../docs/research/index_close/registry.jsonl
```

```bash
python -m pytest tests/test_index_close.py -q
```

```bash
python -m research.index_close power
```

(`prereg`, `design` e `descriptive` rifiutano di riscrivere il registro: per rifare i conti copiare il registro e
passare il percorso; i dati sono in `quantdesk-data/index_close_v1/`, ramo `research/index-close`.)

| Riga | Studio | Che cosa |
|---|---|---|
| 1 | `index_close.s3.prereg` | pre-registrazione (`rules.py`, sha256 dei 23 file, potenza a priori), prima di leggere un prezzo |
| 2 | `index_close.s3.design` | 8 varianti, selezione, G0 fallito |
| 3 | `index_close.s3.amendment` | audit a codice fermo e correzioni F1, F3, F4, F5 (nessuna regola cambiata; disegno rifatto identico) |
| 4 | `index_close.s3.design.descriptive` | descrittivi e conto sul disegno |
| 5 | `index_close.s3.stop` | arresto a G0; C1 non eseguito; prezzi della conferma esaminati: 0 |
