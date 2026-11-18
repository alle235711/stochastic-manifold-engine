# Premi noti con la leva consentita: si arriva a ×2 all'anno in modo dimostrabile?

Data: 2026-11-18. Ramo `research/premia-x2` (da `main`). Nessun ordine, nessuna chiave, nessun endpoint di conto;
nessuna modifica a `backend/agent/`, ai pacchetti `crypto`, ai protocolli congelati o a `CLAUDE.md`. Nulla dal
2026-08-01 è stato usato (§7: la riga del 2026-09-30 di ciascuno dei tre file Ken French è comparsa a schermo ed è
stata scartata). Materiali in `docs/research/premia_x2/`:

- `prereg.py`: la pre-registrazione, riga 1 del registro `registry_premia_x2.jsonl`. La riga porta il commit base
  `2169196` con file non ancora committati; poi è stata committata in `c9a9daf` (11:07:56 UTC) e spinta. I file
  Ken French e AQR sono stati scaricati alle 11:08:08–10 UTC (`MANIFEST.json`). L'ordine fra push e download è
  attestato dalla sessione; nel repository restano gli orari del commit e del manifest;
- `premia_x2.py`: le misure;
- `results/*.json`: i risultati;
- `sources/`: le fonti, una nota sui premi in letteratura e una su venue, leva, costi e imposte. Ogni fatto ha URL,
  citazione e stato VERIFICATO / NON VERIFICATO.

La matematica pura sta in `backend/models/premia/` (`growth.py`, `crypto.py`), i test in
`backend/tests/test_premia_x2.py` (16, solo dati sintetici). Dati nuovi: `quantdesk-data/premia_x2_v1/`, cioè i file
Ken French e AQR così come scaricati, con lo sha256.

Etichette delle affermazioni, come in `CEILING_THEORY.md` e `ADVANTAGES.md`:

- **DIMOSTRATO**;
- **DERIVATO FORMALMENTE**: c'è un passaggio non rigoroso, dichiarato;
- **MISURATO**: numero di questo studio, con la riga del registro;
- **LETTERATURA**: numero di un articolo, con lo stato della lettura;
- **CONGETTURA**.

## 0. Esito in breve

**×2 all'anno non è raggiungibile in modo dimostrabile con nessuna combinazione di premi accessibile, né con 1000 né
con 10 000.** Non è nemmeno compatibile con le stime puntuali: nessun premio accessibile, da solo o combinato, ha uno
Sharpe netto stimato sopra quello richiesto. Il termine che decide è lo Sharpe; la dimostrabilità lo aggrava. La leva
decide solo per i premi a basso rischio (carry), il capitale solo per i future TradFi.

| | Che cosa serve per ×2 | Il meglio accessibile misurato | Distanza |
|---|---|---|---|
| Sharpe netto annuo, Kelly pieno (P(dimezzare prima o poi) = 50 %) | $\ge1{,}18$ (collaterale a 0) | trend BTC/ETH $0{,}79\pm0{,}46$ (2020–24); future TradFi diversificati $0{,}99\pm0{,}16$ (1986–2026, ampiezza istituzionale), $0{,}57\pm0{,}22$ negli ultimi 20 anni | $\times1{,}2$–$2$ sullo Sharpe, $\times1{,}7$–$4$ sulla crescita |
| idem, mezzo Kelly (P = 12,5 %) | $\ge1{,}36$ | come sopra | |
| idem dopo il 26 % d'imposta | $1{,}31$ (Kelly), $1{,}51$ (mezzo) | come sopra | |
| anni di dati per dimostrare $S\ge1{,}15$ se lo Sharpe vero è $1{,}5$ | $\approx51$ | 4,75 anni (cripto), 41 (TSMOM) | |

(I $0{,}57\pm0{,}22$ degli ultimi 20 anni sono una fetta descrittiva, `combine.json` → `last20y`.)

**Le cinque risposte.**

1. **No.** Nessun premio accessibile supera la soglia, nemmeno nella stima puntuale (§3). L'unica riga costruibile
   sopra 1 è il compra e tieni di BTC (1,08: un riferimento, non un premio), comunque sotto la soglia.
   - **Il limite inferiore di Bonferroni più alto.** Lo ha il **carry coperto su BTC/ETH**, che è fra i candidati
     pre-dichiarati: LB tra 2,5 e 3,4 nelle sei varianti. Con la variante principale ($L=2$, spot Kraken): Sharpe
     $5{,}1\pm0{,}8$, crescita $0{,}091$ l'anno (×1,095), drawdown massimo 2,1 %, nessun dimezzamento nel bootstrap.
   - **Il carry non porta a ×2.** È vincolato dal capitale, non si può levare e vale al più il 16 % di ln 2. La
     clausola che lo esclude da ×2 per questo vincolo è stata implementata dopo aver visto i dati (§7). La crescita stimata più alta fra le
   strategie accessibili è il **trend su BTC/ETH** a Kelly pieno, $0{,}40$ l'anno (×1,49, 2020-04…2024-12, in campione)
   con il 73–80 % di drawdown massimo. Il suo limite inferiore corretto è $-0{,}60$ di Sharpe: la stima non distingue
   quel trend dal rumore.
2. **Massimo raggiungibile.** Il rendimento positivo meglio misurato, **non dimostrato in avanti**, è circa **+9–11 %
   l'anno lordo**: il carry, cioè il finanziamento della leva altrui. È una sola finestra in campione (2020–24), il
   funding nel 2022 era quasi zero, e la verifica in avanti è il §8. Stimato ma non dimostrato: circa ×1,3–1,5 l'anno
   lordo a mezzo Kelly o Kelly pieno, con drawdown del 50–80 %. Sono il trend cripto (5 anni di storia) o un portafoglio
   diversificato di future TradFi, che con 10 000 non si costruisce.
3. **Il termine che decide è lo Sharpe** (Prop. 1): ×2 chiede $S\ge\sqrt{2\ln2}=1{,}18$ anche a Kelly pieno.
   - I premi accessibili, misurati su campioni lunghi e al netto, stanno fra $0{,}3$ e $1{,}0$, in calo negli ultimi
     vent'anni.
   - Le uniche serie sopra la soglia sono lorde e istituzionali: il composto di AQR "Century" ($1{,}40$) e la
     combinazione lorda ($1{,}53$). Includono lungo-corto su migliaia di azioni.
   - Anche quelle, a Kelly scelto in campione, crescono $0{,}60$–$0{,}66<\ln2$, perché il mese peggiore limita la leva
     prima della formula gaussiana (Oss. 1.4).
4. **La dimostrabilità lo aggrava** (Prop. 3). Dimostrare $S\ge1{,}15$ richiede circa 51 anni di dati se lo Sharpe vero
   è $1{,}5$, e 8,6 se è $2$. Le cripto hanno 4,75 anni (errore $0{,}46$): non possono dimostrare nemmeno $S>0$ al
   livello corretto per le 37 prove. Il periodo di validazione (577 giorni) non è stato usato: con potenza $<0{,}45$
   per $S>0$ e $\approx0{,}05$ per $S\ge S^\ast$ non avrebbe deciso nulla (§2.4).
5. **Passo successivo** (§8): nessuna nuova ricerca di premi. Se vuoi un rendimento positivo dimostrabile, il carry su
   BTC/ETH va verificato in avanti con un protocollo scritto prima, su carta e senza ordini. Basta **Sonnet**:
   l'aritmetica è fatta, resta lavoro meccanico (verificare leva e commissioni sul tuo conto, scrivere un monitor).
   **Opus** solo se cambia un'ipotesi del §1, per esempio uno Sharpe netto $\ge1{,}2$ documentato fuori campione.

## 1. L'aritmetica di ×2

### 1.1 Crescita, Kelly e Sharpe richiesto

Un conto con rendimento del collaterale $r_c$ (annuo) detiene $k$ unità di un flusso d'eccesso con media $\mu$,
volatilità $\sigma$ e Sharpe $S=\mu/\sigma$, ribilanciato con continuità. La ricchezza è un moto browniano geometrico e

$$g(k)=r_c+k\mu-\tfrac12k^2\sigma^2,\qquad k^\ast=\frac{\mu}{\sigma^2},\qquad g(k^\ast)=r_c+\tfrac12S^2 .$$

**Proposizione 1 (Sharpe richiesto; DIMOSTRATO).** Alla frazione $f$ di Kelly ($k=fk^\ast$) la crescita è
$g=r_c+S^2(f-f^2/2)$ e la volatilità del log-capitale è $fS$; quindi un obiettivo $g_T$ è raggiungibile a quella
frazione se e solo se
$$S\ \ge\ S^\ast(f)=\sqrt{\frac{g_T-r_c}{f-f^2/2}} .$$
Il minimo su $f$ è a $f=1$. Per $g_T=\ln2$ e $r_c=0$: $S^\ast(1)=\sqrt{2\ln2}=1{,}177$, **indipendentemente da
volatilità e leva**. *Dim.* Sostituzione; $f-f^2/2$ è massimo in $f=1$. $\square$

La leva non compare nella soglia: entra solo come vincolo, nel §1.4. Questa è la ragione strutturale per cui "più
leva" non risolve: la leva moltiplica media e varianza, e oltre Kelly la crescita scende.

| | $f=1$ | $f=0{,}75$ | $f=0{,}5$ | $f=0{,}25$ |
|---|---|---|---|---|
| $S^\ast$, $r_c=0$ (collaterale su venue cripto o CFD) | 1,18 | 1,22 | 1,36 | 1,78 |
| $S^\ast$, $r_c=3\,\%$ (T-bill come margine dei future) | 1,15 | 1,19 | 1,33 | 1,74 |
| $S^\ast$ dopo il 26 % d'imposta ($g_T=\ln2{,}351$), $r_c=0$ | 1,31 | 1,35 | 1,51 | 1,98 |
| P(il capitale scende prima o poi a metà) | 50 % | 31,5 % | 12,5 % | 0,8 % |
| P(dimezzare entro 1 anno / 5 anni), alla crescita $\ln2$ esatta | 37 % / 48 % | | 8,3 % / 12,4 % | |
| volatilità del capitale alla crescita $\ln2$ | 118 %/anno | 91 % | 68 % | 45 % |

(`results/summary.json`, chiavi `required_sharpe`, `halving_at_target`.)

### 1.2 Probabilità di dimezzamento

**Proposizione 2 (DIMOSTRATO, moto browniano con deriva).** Se $\log W_t$ ha deriva $g>0$ e volatilità $s$:

- $P(\min_t W_t\le xW_0)=x^{2g/s^2}$;
- alla frazione $f$ di Kelly, con $r_c=0$, l'esponente vale $2/f-1$, quindi $P(\text{dimezzare})=2^{1-2/f}$;
- sull'orizzonte $T$ vale la formula di riflessione
  $\Phi\big(\tfrac{-a-gT}{s\sqrt T}\big)+e^{-2ga/s^2}\Phi\big(\tfrac{-a+gT}{s\sqrt T}\big)$, con $a=\ln2$.

*Dim.* $e^{-(2g/s^2)\log W}$ è una martingala; arresto opzionale al primo passaggio. Per l'orizzonte finito si usa il
principio di riflessione con il cambio di misura di Girsanov. $\square$
(`growth.p_ever_below`, `p_below_within`; il test confronta l'orizzonte finito con 4000 cammini simulati.)

**Oss. 1.3 (le code e il passo discreto riducono il Kelly realizzato).** Sui rendimenti mensili reali la leva che
massimizza la crescita realizzata è limitata dal mese peggiore: $1+k\,x_{\min}>0$ impone $k<1/|x_{\min}|$. Esempi
(MISURATO, `tradfi.json`):

- composto AQR "Century" (tutti gli stili, tutte le classi, lordo): Sharpe $1{,}40$, che per la Prop. 1 darebbe
  $g\approx1{,}0$. La leva di rovina è 24,4 e il massimo realizzato è $g=0{,}60$ a $k=24$.
- combinazione lorda 1986–2026 (mercato + TSMOM + Century): $S=1{,}53$, crescita massima realizzata $0{,}66$ con il
  96 % di drawdown.

Uno Sharpe sopra $S^\ast$ è quindi **necessario, non sufficiente**.

### 1.3 Dimostrabilità

**Proposizione 3 (DERIVATO FORMALMENTE: errore dello Sharpe al primo ordine, rendimenti indipendenti).** Con $Y$ anni
di dati lo Sharpe annuo stimato ha errore
$\mathrm{SE}\approx\sqrt{(1+S_p^2/2)/Y}\approx1/\sqrt Y$, dove $S_p$ è lo Sharpe per periodo (Lo 2002, LETTERATURA
VERIFICATA nella nota delle fonti). Un test unilaterale al 5 % con potenza 80 % di $S\le S_0$ contro uno Sharpe vero
$S>S_0$ richiede
$$Y\approx\Big(\frac{z_{0{,}95}+z_{0{,}80}}{S-S_0}\Big)^2=\frac{6{,}18}{(S-S_0)^2}.$$

| Sharpe vero | anni per dimostrare $S>0$ | anni per dimostrare $S\ge1{,}15$ |
|---|---|---|
| 0,5 | 25 | mai |
| 1,0 | 6,2 | mai |
| 1,5 | 2,8 | **51** |
| 2,0 | 1,6 | 8,6 |
| 3,0 | 0,7 | 1,8 |

(La tabella è `growth.years_to_show`, che moltiplica la formula per $1+S^2/(2\cdot252)$: il termine di Lo con
rendimenti giornalieri. Alle cifre mostrate non cambia nulla.)

Con $K$ prove la soglia sale da $z_{0{,}95}=1{,}645$ a $z_{1-0{,}05/K}$ (Bonferroni). Qui $K=37$, quindi $z=3{,}00$.
È la stessa moneta di `DISCOVERY_FRONTIER.md` §6.1: lì lo Sharpe minimo dimostrabile sul periodo discovery è 1,11 per
una sola prova e 1,85 fra 100.

**Conseguenza.** Un ×2 dimostrabile *prima* di investire richiede uno Sharpe vero $\gtrsim2$ e almeno un decennio di
dati, oppure $\gtrsim3$ e due anni. Nessuno degli articoli letti riporta un premio noto con Sharpe netto $\ge2$ su un
campione lungo (§6). Non è una ricerca esaustiva: alcune voci sono NON TROVATE.

### 1.4 Quando la leva è il vincolo

Leva massima per un cliente al dettaglio italiano, da `sources/venues_leverage_costs.md`:

- **CFD:** 30:1 sui cambi principali, 20:1 sugli indici principali e sull'oro, 10:1 sulle altre materie prime, 5:1
  sulle azioni e sugli "altri" sottostanti (incluse, nella mia lettura, le obbligazioni), 2:1 sulle cripto.
  Chiusura forzata al 50 % del margine; protezione dal saldo negativo. Fonte: decisione ESMA 2019/155, VERIFICATO.
  La decisione è scaduta e sostituita da misure nazionali che la rispecchiano (nota ESMA, VERIFICATO). La delibera
  CONSOB 20976/2019 non è stata letta (NON VERIFICATO). Il 5:1 per le obbligazioni è una mia lettura di "altri
  sottostanti".
- **Future quotati:** fuori dalle misure sui CFD. È un'inferenza dalla definizione di CFD della decisione; nessuna
  Q&A ESMA trovata.
- **Hyperliquid:** BTC 40×, ETH 25×, altcoin 10× (VERIFICATO). Non autorizzata MiFID/MiCA secondo le note di
  `ADVANTAGES.md`; il controllo di un oscuramento CONSOB è parziale (NON VERIFICATO in modo esaustivo).
- **Kraken SEE:** perpetual di classe A a 10×. La pagina è VERIFICATA; non è VERIFICATO che un cliente al dettaglio
  non abbia 2:1 dopo la dichiarazione ESMA del 24 febbraio 2026.
- **ETP con leva su Borsa Italiana:** fino a 5×. Leverage Shares 5x e 3x Long S&P 500 sono ETP con ISIN XS
  (VERIFICATO). WisdomTree 3x S&P 500 è un ETN (NON VERIFICATO). Nessun ETF UCITS 2× trovato.

**Proposizione 4 (DIMOSTRATO, contabilità).** Per un premio direzionale con nozionale lordo $G$ per unità di strategia
e una leva massima $L_{\max}$ del nozionale sul capitale, il vincolo lega se e solo se $k^\ast G>L_{\max}$. Per un
premio **a capitale vincolato** (gamba spot pagata per intero, margine $N/L$ sul perpetual) il nozionale per unità di
capitale è al più $L/(L+1)$. Quindi
$$g_{\rm carry}\le\frac{L}{L+1}\,\bar f-\text{costi},$$
con $\bar f$ il funding medio annuo, **qualunque sia lo Sharpe**. *Dim.* Il capitale è spot più margine,
$N(1+1/L)$. $\square$

I numeri misurati:

- **Trend BTC/ETH:** $k^\ast G\approx1{,}36$. Supera 2 solo nel 20 % dei giorni, quindi la leva ESMA 2:1 quasi non
  lega.
- **TSMOM sui future:** non lega (margini di borsa).
- **TSMOM via CFD:** lega, con il tetto 5:1 sulle obbligazioni. Soprattutto paga il finanziamento sul nozionale lordo
  (§3).
- **Carry:** $\bar f=15{,}9\,\%$ l'anno sul nozionale BTC/ETH nel 2020–24 (MISURATO). Ne seguono $\le10{,}6\,\%$ a
  $L=2$ e $\le13{,}2\,\%$ a $L=5$, lordi: il 15–19 % di ln 2.

## 2. Che cosa ho misurato

### 2.1 Regole

Tutte fissate in `prereg.py`, riga 1 del registro (hash `8c53d662…`), spinta prima di leggere i dati. Il registro ha
38 righe, catena verificata.

- **Sharpe:** annualizzato. Errore con il metodo delta, Newey–West sulla media e termine di Lo per la deviazione
  standard. Bootstrap stazionario a blocchi (21 giorni o 6 mesi, seme 20261118).
- **Verdetto:**
  - DIMOSTRATO se il limite inferiore unilaterale al 95 % corretto con Bonferroni su $K$ è $\ge S^\ast(1)$ e la leva
    necessaria è consentita;
  - COMPATIBILE se lo è la stima puntuale;
  - ESCLUSO se il limite superiore (non corretto) è $<S^\ast(1)$.
- **Crescita, drawdown, dimezzamento:** sul cammino realizzato, alla leva di Kelly scelta in campione (quindi un limite
  superiore) e a metà. Per il dimezzamento: bootstrap a blocchi e formula gaussiana.

### 2.2 Dati

| | Fonte | Finestra | Lordo/netto |
|---|---|---|---|
| Mercato USA, SMB, HML, RMW, CMA, MOM, T-bill | Ken French, giornalieri (CRSP 202609) | 1926-07 (1963-07 per RMW/CMA) … 2026-07-31; 42 righe di ago–set 2026 scartate al parsing | lordi |
| TSMOM e le quattro classi | AQR, mensili (Moskowitz–Ooi–Pedersen) | 1985-01 … 2026-05 | trattati come lordi (il file non lo dice) |
| "Century of Factor Premia" | AQR, mensili (Ilmanen et al. 2021) | 1926-07 … 2026-02 | "gross of trading costs and fees" (foglio Definition) |
| Perpetual Binance, spot, funding | `explore_v1` (`research.datakit.loader`) | **solo discovery**, 2020-01-01 … 2024-12-31 | netti dei costi del §2.3 |

### 2.3 Costi (pre-registrati, pessimistici)

| Scenario | Costo | Collaterale |
|---|---|---|
| Future (mercato) | −0,5 %/anno per unità di nozionale (finanziamento implicito e roll; uno snippet CME dà 81 pb sopra SOFR in un roll del 2026, NON VERIFICATO) | rende il T-bill |
| Future (TSMOM, Century) | −1 %/anno per unità di fattore | T-bill |
| CFD | −2,5 %/anno per unità di nozionale lordo (−1,5 % come sensibilità: IBKR "BM ± 1,5 %", NON VERIFICATO). Nozionale 1 per il mercato, **4 ipotizzato** per TSMOM e Century (i file non danno le posizioni) | 0 |
| ETP UCITS sul mercato | TER 0,75 %/anno × (leva − 1) | implicito |
| Perpetual cripto | 0,05 % per lato (taker Kraken, NON VERIFICATO; Hyperliquid 0,045 % VERIFICATO) + mezza forchetta (0,01 % BTC/ETH, 0,05 % altre); funding effettivo pagato e ricevuto | 0 |
| Spot (carry) | 0,40 % per lato (maker Kraken alla fascia base, VERIFICATO in `ADVANTAGES.md` da un nodo non italiano); 0,07 % (Hyperliquid) come sensibilità. Il prodotto "Perps" dell'app Kraken costa 0,25 % per lato (VERIFICATO, area geografica ignota) e non è usato qui | — |

Orologio cripto, senza look-ahead (test di troncamento): decisione alle 00:00 UTC con le barre chiuse; esecuzione
all'apertura della barra delle 01:00; funding regolati in (01:00, 01:00 del giorno dopo].

### 2.4 Molteplicità e finestre

- **$K=37$ stime di Sharpe contate**, cioè ogni premio × universo × scenario di costo calcolato, incluse le
  combinazioni: 22 TradFi, 10 cripto, 5 combinazioni. Bonferroni unilaterale: $z=3{,}00$.
- Le fette "ultimi 20 anni" sono descrittive, riportate per ogni serie e mai selezionate.
- **Il periodo di validazione cripto (2025-01 … 2026-07) non è stato aperto.** Con la Prop. 3 e $Y=1{,}58$ la potenza
  per rifiutare $S=0$ con uno Sharpe vero di $1{,}14$ è circa il 41 % senza correzione (circa il 6 % con Bonferroni
  su $K$), quella per dimostrare $S\ge1{,}15$ circa il 5 %.
  Spenderlo non avrebbe deciso la domanda; resta intatto.
- Esposizione preventiva dichiarata: l'andamento generale di BTC/ETH e dei fattori 2020–2026 mi è noto dai dati
  d'addestramento. Le righe cripto sono in campione rispetto a quella conoscenza. Per questo il verdetto "no" non si
  appoggia su di esse: le regge già il campione lungo TradFi, e le righe cripto lo confermano.

## 3. La tabella: premio × venue × leva × Sharpe netto × contributo a ×2

"Contributo" = crescita realizzata a Kelly (con il tetto di leva) divisa per $\ln2$. $S^\ast(1)=1{,}15$ con il T-bill
come collaterale, $1{,}18$ con collaterale a zero. LB$_K$ = limite inferiore unilaterale al 95 % corretto per $K=37$.
MISURATI (`results/tradfi.json`, `crypto.json`, `summary.json`), con due eccezioni: le righe CFD di TSMOM e Century
dipendono dal nozionale 4, che è ipotizzato; le crescite a Kelly sono limiti superiori in campione.

| Premio | Venue per te | Leva consentita | Finestra | Sharpe netto (SE) | LB$_K$ | ultimi 20 anni | crescita a Kelly (leva) | contributo a ×2 | verdetto |
|---|---|---|---|---|---|---|---|---|---|
| Mercato azionario USA | future (IBKR) | margine di borsa, nessun tetto ESMA | 1926–2026 | **0,43** (0,10) | 0,12 | 0,54 | 0,121 ($k=2{,}5$) | 17 % | ESCLUSO |
| | CFD | 20:1 | | 0,31 (0,10); 0,37 a 1,5 % | 0,01 | 0,44 | 0,048 | 7 % | ESCLUSO |
| | ETP con leva su Borsa Italiana (3×, 5×; nessun 2× trovato) | 3, 5 (fissa, solo lunga) | | come il mercato | — | — | $k=3$: 0,116 (DD 99,9 %); $k=5$: 0,010; per confronto $k=2$: 0,120 (DD 98 %) | ≤ 17 % | ESCLUSO |
| Trend TSMOM, 58 future (AQR) | future, **solo con ampiezza istituzionale** | margine di borsa | 1985–2026 | **0,90** (0,16); lordo 0,98 | 0,43 | 0,37 (lordo 0,44) | 0,418 ($k=6{,}5$); mezzo 0,31 | 60 % | sotto $S^\ast$, non escluso al 95 % |
| | CFD | 20:1 indici, 30:1 cambi, 10:1 materie prime, 5:1 obbligazioni | | 0,18 (0,15); 0,50 a 1,5 % | −0,28 | −0,32 | 0,016 | 2 % | ESCLUSO |
| TSMOM per classe (mat. prime, azioni, obbligazioni, cambi), lordi | future | — | 1985–2026 | 0,65 / 0,55 / 0,61 / 0,55 | 0,02–0,20 | 0,17–0,44 | 0,17–0,23 | 25–34 % | ESCLUSO |
| Value, momentum, carry, defensive su future (AQR Century, media di 21 colonne) | future | margine di borsa | 1926–2026 | **0,79** (0,11); lordo 1,11 | 0,46 | 0,24 | 0,307 ($k=20$) | 44 % | ESCLUSO |
| | CFD | come sopra | | −2,05 (−0,79 a 1,5 %) | — | — | 0 | 0 | ESCLUSO (il finanziamento sul nozionale supera il premio) |
| Century, composto di tutte le classi, inclusa la selezione di azioni lungo-corto | **non accessibile** (istituzionale, lordo) | — | 1926–2026 | 1,40 (0,12) lordo | 1,04 | 0,97 | 0,602 ($k=24$, al limite di rovina) | 87 % | sopra $S^\ast$ solo lordo; la regola chiede una serie netta e accessibile, quindi non si applica |
| SMB, HML, MOM, RMW, CMA (Ken French) | non accessibili (lungo-corto su migliaia di azioni) | — | 1926/1963–2026 | 0,10 / 0,38 / 0,51 / 0,48 / 0,49 lordi | ≤ 0,16 | −0,04 / −0,07 / 0,13 / 0,36 / 0,03 | 0,04–0,15 | ≤ 22 % | ESCLUSO |
| **Trend BTC/ETH** | perpetual Kraken (2:1?) o Hyperliquid (25–40×) | non lega ($k^\ast G=1{,}36$) | 2020-04 … 2024-12 | **0,79** (0,46) | −0,60 | — | 0,399 (tetto 2); mezzo 0,296 | 58 % | sotto $S^\ast$, non escluso al 95 % |
| Trend sui 10 perpetual più scambiati | Hyperliquid (10× sulle altcoin) | non lega | idem | 0,34 (0,46) | −1,05 | — | 0,111 | 16 % | ESCLUSO |
| Lungo equipesato sugli stessi 10 (riferimento) | perpetual | — | idem | 0,53 (0,44) | −0,79 | — | 0,156 ($k=0{,}64$); a $k=1$ DD 95 % | 23 % | sotto $S^\ast$ |
| BTC spot, compra e tieni (riferimento) | Kraken spot | 1 | 2020-01 … 2024-12 | 1,08 (0,43) | −0,22 | — | Kelly 0,586 ($k=1{,}5$, DD 91 %); a $k=1$: 0,513 (×1,67), DD 77 % | 85 % (74 % a $k=1$) | sotto $S^\ast$ |
| **Carry coperto BTC/ETH** (corto perpetual + lungo spot) | Kraken perpetual + spot | $L$ = 2 / 3 / 5 sul perpetual; **capitale ≤ nozionale** | 2020-01 … 2024-12 | **5,06** (0,84) a $L=2$; 4,1–6,0 nelle sei varianti | 2,54 | — | $k=1$ fisso: **0,091**; 0,10–0,11 con spot a 0,07 % | 13–16 % | ESCLUSO dal vincolo di capitale (Prop. 4) |

Che cosa dicono le righe:

- **Sharpe.** Fra i premi che puoi davvero costruire, nessuno ha una stima puntuale sopra 1. Fa eccezione solo il
  compra e tieni di BTC (1,08), che è un riferimento, non un premio, ed è sotto $S^\ast$. Le uniche serie che superano
  $S^\ast$ sono lorde e istituzionali.
- **Calo nel tempo.** Gli ultimi vent'anni sono peggiori ovunque, salvo il mercato: TSMOM netto da 0,90 a 0,37,
  Century futures da 0,79 a 0,24. È coerente con la letteratura (§6).
- **CFD.** Il finanziamento sul nozionale lordo distrugge i premi diversificati a bassa volatilità. È la riga più
  sensibile a un'ipotesi non misurata: il nozionale 4.
- **Cripto.** L'errore 0,46 rende ogni riga indistinguibile sia da 0 sia da 1,2 dopo la correzione. Il trend di
  BTC/ETH ha incassato in lordo il 31,7 % l'anno per unità e ne ha perso 2,75 in costi e 5,3 in funding pagato. Il
  funding pagato da chi è lungo è il carry visto dall'altra parte.

## 4. Il portafoglio migliore

### 4.1 Le combinazioni pre-registrate (finestra comune 2021-04 … 2024-12, 45 mesi)

| Combinazione (pari rischio, volatilità a 12 mesi causale) | Sharpe (SE) | Kelly del libro | crescita con il carry sul capitale libero |
|---|---|---|---|
| 1000: trend U1 + trend U2 + lungo U2 + mercato/TSMOM/Century via CFD | −1,24 (0,44) | 0 | 0,057 (solo carry) |
| 10 000: idem con i future TradFi | 0,18 (0,42) | 6,3 | 0,057 (solo carry) |
| solo cripto | 0,21 (0,46) | 1,6 | 0,102 (tetto 2, $k=1{,}37$, DD 36 %); 0,114 (tetto 10) |

Tre avvertenze:

- **45 mesi sono pochi:** TSMOM netto, in quella finestra, ha Sharpe −0,09.
- **Il pari rischio dà peso inverso alla volatilità.** Per questo la combinazione da 1000 è dominata dal fattore Century
  via CFD, a bassa volatilità e costo negativo. È la regola pre-registrata, applicata così com'è.
- **Il carry non si leva** (Prop. 4). Nella versione eseguibile entra solo sul capitale non usato come margine. È una
  correzione di fattibilità introdotta dopo aver visto i dati (§7); la versione pre-registrata, che lo leverebbe, è
  nel file come limite non eseguibile.

La tangente in campione (4,34 per la combinazione da 1000) non è un limite superiore valido quando un membro ha media
negativa per i costi: la tangente lo vende allo scoperto e incassa il costo come reddito. Non l'ho usata per alcun
verdetto.

### 4.2 Il campione lungo TradFi (aggiunta non pre-registrata, contata in $K$)

| 1986-01 … 2026-02 | Sharpe (SE) | Kelly | crescita Kelly / mezzo | DD Kelly / mezzo | P(dimezzare 1 a / 5 a), bootstrap, Kelly / mezzo | dopo il 26 % (mezzo Kelly) |
|---|---|---|---|---|---|---|
| future netti: mercato + TSMOM + Century futures | **0,99** (0,16) | 13,5 | 0,391 / 0,264 | 92 % / 50 % | 8 % / 17 %; 0,4 % / 1,1 % | 0,202 |
| idem, ultimi 20 anni (descrittivo, `last20y`) | 0,57 (0,22) | 13,3 | 0,170 / 0,130 | | | |
| lordi istituzionali: mercato + TSMOM + Century tutto | 1,53 (0,17) | 19,3 | 0,664 / 0,409 | 96 % / 48 % | 5 % / 11 %; 0,1 % / 0,2 % | 0,317 |
| idem, ultimi 20 anni (descrittivo, `last20y`) | 1,13 (0,25) | 31,3 | 0,559 / 0,396 | | | |

Il bootstrap dà probabilità di dimezzamento più basse della formula gaussiana: al Kelly di uno Sharpe di 0,99 la
formula dà 32 % a 1 anno e 47 % a 5. Le ragioni sono due:

- ricampiona un cammino la cui leva è stata scelta perché ottimale *su quel cammino*;
- il passo mensile non vede gli attraversamenti dentro il mese.

Per decidere, la colonna giusta è quella gaussiana.

### 4.3 La risposta per capitale

| | 1000 | 10 000 |
|---|---|---|
| Migliore secondo la regola pre-registrata (LB$_K$ più alto fra i candidati) | carry BTC/ETH: **+9,1 %/anno lordo** (stima in campione, non dimostrata in avanti), 5° percentile della crescita a 5 anni nel bootstrap +6,3 %/anno, DD 2 %, P(dimezzare) ≈ 0. ×2 escluso dalla Prop. 4; la clausola è applicata dopo i dati (§7) | idem; a $L=3$ con spot a 0,07 % (Hyperliquid) +11 % |
| Crescita stimata più alta, non dimostrata | trend BTC/ETH a Kelly ($k=3{,}4$, nozionale ≈ 1,4× il capitale): $g=0{,}40$ (×1,49), DD 73–80 %, P(dimezzare) 24 % in 1 anno e 45 % in 5 (bootstrap); a mezzo Kelly $0{,}30$, DD 51 %, 2 % / 10 %. Più il carry sul capitale libero: ≈ +0,03 (DERIVATO, non misurato insieme) | idem; i future TradFi diversificati non sono costruibili: un MES vale 5 USD per punto, cioè decine di migliaia di USD (moltiplicatore e margini NON VERIFICATI), quindi ogni posizione vale da 1 a 4 volte il capitale |
| Dopo il 26 % | carry ≈ +6,7 %/anno; trend a mezzo Kelly ≈ ×1,25 l'anno (stima in campione) | idem |
| Rispetto alla liquidità | T-bill USA 4,26 % (16 nov. 2026), €STR 2,44 % (17 nov. 2026, VERIFICATO): il carry ne è circa 2–4 volte, con un rischio di coda (2022: funding ≈ 0) | |
| Rispetto al compra e tieni degli stessi asset | BTC spot 2020–24: $g=0{,}51$ (×1,67), DD 77 %. Più del trend a Kelly, nella finestra più rialzista della sua storia; il trend ha avuto un DD simile con esposizione media inferiore | |

## 5. Il termine che decide

| Termine | Lega? | Perché (con la riga che lo mostra) |
|---|---|---|
| **Sharpe** | **sì, sempre** | $S^\ast(1)=1{,}18$ (Prop. 1); nessuna riga accessibile ha una stima sopra 1; le righe sopra $S^\ast$ sono lorde e istituzionali, e anche lì la crescita realizzata resta sotto $\ln2$ (Oss. 1.3) |
| **Dimostrabilità** | sì | per $S\ge1{,}15$ servono decenni di dati salvo Sharpe veri $\ge2$ (Prop. 3); cripto: SE 0,46 su 4,75 anni; $K=37$ ⇒ $z=3$ |
| Leva | solo per il carry e per i CFD | i premi direzionali raggiungono Kelly dentro i tetti (trend cripto: nozionale 1,36 < 2; future: margini di borsa); il carry è limitato dal capitale a ≈ $\bar f\,L/(L+1)$; i CFD pagano il finanziamento sul nozionale |
| Costi | sì per i CFD; poco per il resto | trend cripto: −2,75 % costi e −5,3 % funding su un lordo di 31,7 %; future: −1 %; CFD: −4…−10 %/anno su TSMOM e Century |
| Capitale | sì per i future TradFi | granularità: con 1000 nessun future, con 10 000 pochi contratti di nozionale pari a 1–4 volte il capitale; la diversificazione su 58 mercati che dà a TSMOM lo Sharpe 0,9 non è riproducibile |
| Imposte | aggravano | 26 % ⇒ $S^\ast$ sale da 1,18 a 1,31. Per gli ETF UCITS (redditi di capitale) le perdite non compensano i guadagni; gli ETP ed ETN con leva trovati non sono ETF UCITS e darebbero redditi diversi, compensabili. Entrambe le cose vengono solo da fonti di settore (NON VERIFICATO) |

## 6. Confronto con la letteratura

Da `sources/literature_sharpe.md`. Ogni numero ha il suo stato.

| Premio | Sharpe in letteratura | Lordo/netto | Stato | Questo studio |
|---|---|---|---|---|
| Trend, 67 mercati, 1880–2016 (Hurst–Ooi–Pedersen 2017) | 0,76 al netto di costi e commissioni 2/20 (≈ 1,13 al netto dei soli costi; ≈ 1,9 lordo, divisioni mie); per decennio netto **2000–09: 0,61; 2010–16: 0,41**; gli autori assumono 0,4 come ipotesi prudente per il futuro | netto | VERIFICATO | TSMOM netto 0,90 (1985–2026), 0,37 negli ultimi 20 anni |
| TSMOM, 58 future (Moskowitz–Ooi–Pedersen 2012) | "greater than one", 1985–2009 | lordo | VERIFICATO (cifra esatta non estratta) | lordo 0,98 fino al 2026 |
| Indice SG Trend, realizzato dic. 2000 – dic. 2025 | 0,31 | netto delle commissioni | NON VERIFICATO (fonte secondaria) | — |
| Indice SG CTA, dal 2000 (blog di CFM) | 0,56 | base delle commissioni non dichiarata | citazione VERIFICATA, numero NON VERIFICATO sulla fonte SG | — |
| Valore e momentum ovunque (Asness–Moskowitz–Pedersen 2013) | 1,45 combinato globale, 1972–2011 | lordo | VERIFICATO | Century tutto 1,40 lordo |
| Carry globale (Koijen et al. 2018) | 1,20 diversificato, circa 0,8 per classe | lordo | VERIFICATO | Century futures (incluso il carry) 1,11 lordo, 0,79 netto |
| Betting against beta (Frazzini–Pedersen 2014) | 0,78 azioni USA, 0,40 tutti i future | lordo | VERIFICATO | non misurato |
| Calo dopo la pubblicazione (McLean–Pontiff 2016) | −26 % fuori campione, −58 % dopo la pubblicazione | — | VERIFICATO | coerente con gli ultimi 20 anni |
| Soglia per la molteplicità (Harvey–Liu–Zhu 2016) | $t>3$ | — | VERIFICATO | qui $z=3{,}00$ con $K=37$ |
| Kelly, blackjack (MacLean–Thorp–Ziemba 2010) | P(raddoppiare prima di dimezzare): 0,67 a Kelly pieno, 0,89 a mezzo | — | VERIFICATO | Prop. 2: P(dimezzare prima o poi) 50 % / 12,5 % |
| Carry cripto (Schmeling–Schrimpf–Todorov, BIS) | carry medio sopra il 10 % annuo, fino al 60 %; carry alto predice crolli | — | VERIFICATO sull'abstract | 15,9 % annuo sul nozionale BTC/ETH |

**Lettura.** Lo Sharpe netto realistico di un programma di trend diversificato oggi è 0,4–0,6:

- Hurst–Ooi–Pedersen dopo il 2000, 0,41–0,61 (VERIFICATO);
- l'ipotesi prudente degli stessi autori per il futuro, 0,4 (VERIFICATA come ipotesi, non come risultato);
- gli indici SG realizzati, 0,31–0,56, vanno nella stessa direzione ma sono NON VERIFICATI.

È da un terzo alla metà di ciò che ×2 richiede. Nessun articolo letto riporta un premio noto con Sharpe netto
$\ge1{,}2$ su un campione lungo e fuori campione.

## 7. Che cosa non è verificato, e le deviazioni

**Fonti.**

- **IBKR:** tutte le pagine rispondono 403 al sandbox. Margini, commissioni sui micro future, tassi di margine (EUR
  BM + 1,5 % = 3,95 % da un introducer, NON VERIFICATO), finanziamento dei CFD e minimi di conto sono NON VERIFICATI.
- **CME:** i moltiplicatori dei micro, pagine in errore 503, sono NON VERIFICATI.
- **Kraken:** la leva effettiva di un cliente al dettaglio sui perpetual dopo la dichiarazione ESMA è NON VERIFICATA;
  la pagina dice "Max Pro Leverage 10x".
- **ESMA:** che i future quotati siano fuori dai tetti dei CFD è un'inferenza dalla definizione di CFD.
- **Imposte:** il trattamento degli ETF (redditi di capitale) rispetto agli ETC/ETN (redditi diversi) viene solo da
  fonti di settore.
- **Lettura delle pagine:** passa da un modello che riassume; i numeri vanno ricontrollati prima di agire.

**Dati.**

- Le serie TradFi sono pubblicate, lorde, e non hanno le posizioni. Il nozionale 4 dei CFD su TSMOM e Century è
  un'ipotesi; la riga CFD di Century dipende da essa.
- TSMOM di AQR non dichiara nel file se è lordo; l'ho trattato come lordo.
- La regola letterale di "Century futures" include le colonne "Market" e "Multi-style" delle quattro classi (21
  colonne).
- Le cripto sono di Binance (non di Kraken o Hyperliquid), sul periodo discovery, in campione rispetto a ciò che
  conosco.
- Il T-bill per le cripto è quello mensile di Ken French distribuito sui giorni di calendario.

**Deviazioni dalla pre-registrazione, tutte dichiarate.**

1. Ispezionando la struttura dei file Ken French ho stampato le ultime righe di ciascuno dei tre file. Ne è comparsa,
   per ciascun file, la riga del 2026-09-30, oltre il taglio. Nessun calcolo la usa; il parser scarta tutte le 42 righe
   da agosto 2026 di ogni file.
2. La ricerca della leva di Kelly aveva un errore (si fermava al bordo dove la crescita è −∞). Corretto dopo la prima
   esecuzione con il limite di rovina; nessun parametro cambiato.
3. Il carry non si leva: la combinazione eseguibile lo mette sul capitale libero, e il verdetto applica la clausola
   "leva necessaria ≤ leva consentita" come vincolo di capitale. Entrambe le cose sono implementate dopo aver visto
   lo Sharpe di 5. Le combinazioni pari-rischio pre-registrate restano nel file.
4. Le combinazioni TradFi a campione lungo (§4.2) non erano pre-registrate; sono contate in $K$.
5. Il verdetto ESCLUSO "sulla tangente" non è applicabile quando un membro ha media negativa per i costi (§4.1); non
   l'ho usato.
6. Le fette "ultimi 20 anni" delle combinazioni a campione lungo (§4.2) sono state aggiunte al file `combine.json`
   dopo il controllo di sola lettura, con lo stesso codice. Le altre cifre del file sono rimaste identiche, verificate
   al bit.

**Modello.**

- Le Prop. 1–2 assumono un moto browniano geometrico; l'Oss. 1.3 mostra che le code reali abbassano la crescita.
- La Prop. 3 è al primo ordine, per rendimenti indipendenti.
- Kelly è scelto in campione: le crescite a Kelly sono limiti superiori.
- Lo Sharpe in avanti, con un'attesa prudente di dimezzamento dopo la pubblicazione (McLean–Pontiff), è più basso di
  ogni numero qui.

**Controllo.** Un secondo modello (Sonnet), in sola lettura, ha confrontato ogni cifra delle tabelle con i file dei
risultati e delle fonti. Non ha trovato cifre sbagliate. Ha segnalato:

- due numeri non salvati in un file;
- una cella con una definizione incoerente;
- alcuni stati promossi oltre quello delle note di fonte;
- alcune frasi troppo forti (per esempio "dimostrabile" detto del carry, "la letteratura dice").

Sono tutti corretti in questa versione. Non è un controllo del ragionamento delle proposizioni.

## 8. Passo successivo e modello consigliato

1. **Tu, a mano:**
   - su Kraken Pro, la leva massima che ti viene offerta su PF_XBTUSD e la commissione dei perpetual;
   - su IBKR, se il conto ha i permessi per i future CME ed Eurex, il margine e la commissione di MES e del Micro-DAX.
   
   Bastano a chiudere i NON VERIFICATO del §7. Non cambiano il verdetto: la soglia è sullo Sharpe, non sulla leva.
2. **Una sessione Sonnet**, solo se vuoi un rendimento positivo dimostrabile, non ×2: un protocollo in avanti, su
   carta, del carry BTC/ETH. Regole del §2.3, $L=2$, spot su Kraken, funding letto ogni 8 ore, nessun ordine. Va scritto
   e spinto prima della prima lettura. Domanda: il funding netto realizzato resta sopra il T-bill? È lavoro meccanico:
   i calcoli sono in `models/premia/crypto.py::carry_account`.
3. **Opus solo se** compare un'evidenza che contraddice la Prop. 1 nei numeri: un premio accessibile con Sharpe netto
   $\ge1{,}2$ documentato fuori campione su almeno un decennio, oppure una venue che renda costruibile la
   diversificazione TradFi con 10 000 senza il finanziamento dei CFD. Allora va scritta una pre-registrazione nuova.
4. **Che cosa non farei.** Non spenderei il periodo di validazione cripto per il trend: la potenza non decide la
   domanda (§2.4). Non cercherei un sesto premio: negli articoli letti i premi noti, al netto e dopo il 2000, stanno
   fra un terzo e la metà della soglia (§6).

## Appendice — riprodurre

```bash
cd backend
```

```bash
python ../docs/research/premia_x2/premia_x2.py tradfi --raw /percorso/quantdesk-data/premia_x2_v1
```

```bash
DATAKIT_ROOT=/percorso/quantdesk-data/explore_v1 python ../docs/research/premia_x2/premia_x2.py crypto --raw /percorso/quantdesk-data/premia_x2_v1 --cache /tmp/panel.npz
```

```bash
python ../docs/research/premia_x2/premia_x2.py combine && python ../docs/research/premia_x2/premia_x2.py summary
```

```bash
python -m research.registry verify ../docs/research/premia_x2/registry_premia_x2.jsonl
```

```bash
python -m pytest tests/test_premia_x2.py -q
```

(`register` rifiuta di girare una seconda volta: il registro ha già le 37 righe dei risultati.) Dipendenze in più:
`openpyxl` per i file AQR, `pyarrow` per `explore_v1`.

| Righe del registro | Studio | Che cosa |
|---|---|---|
| 1 | `premia_x2.prereg` | regole, costi, verdetto, molteplicità; spinta prima dei dati |
| 2–38 | `premia_x2.<riga>` | una riga per stima contata, con Sharpe, SE, limiti, Kelly, $K=37$ |
