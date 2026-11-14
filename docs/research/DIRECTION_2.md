# Seconda direzione di ricerca: dare immediatezza al flusso forzato, non al flusso informato

Data: 2026-11-14. Ramo `research/direction-2`. Sessione di sola scelta: nessun ordine, nessuna chiave, nessuna
modifica a `backend/agent/`, a `backend/crypto/thinbook/`, ai protocolli congelati o a `quantdesk-data`. Ogni numero di
mercato viene da dati reali precedenti al 2026-08-01; script, uscite e registro sono in `docs/research/direction_2/`.

> **Stato: v0, completamento in corso nella stessa sessione** (§4 verifica V1 in esecuzione).

## 0. Decisione in breve

*(riscritta a fine sessione con i numeri della verifica V1)*

## 1. Che cosa insegnano le tre direzioni chiuse, e che cosa cercare

### 1.1 La lezione

| Direzione | Reddito lordo trovato | Che cosa lo ha annullato | Fonte |
|---|---|---|---|
| C1 — market making passivo su SKLUSDT | mezza forchetta | selezione avversa (markout $-3{,}5$/$-5$ bp contro una forchetta pari alla commissione) | `C1_THEORY.md`, `CRYPTO_PLAN.md` §8 |
| F1 — long sul perpetual dopo funding estremo negativo | carry $+0{,}49$…$+2{,}80\,\%$ in 24 h | il prezzo scende quasi uno a uno con il carry (pendenza $\approx-1$): carry **prezzato** | `DIRECTION.md` §2.3 |
| Libri sottili di Kraken, funding incassato quotando e coprendo | funding $+0{,}59\,\%$ per giro | selezione avversa $-0{,}50\,\%$ + copertura $-0{,}19\,\%$: netto $+0{,}03\,\%$ $[-0{,}07;+0{,}15]$ negli stati ordinari | `THINBOOK.md` §5.4 |

In tutti e tre i casi il reddito era **il prezzo di un servizio** (immediatezza, assicurazione contro una discesa
attesa) che la strategia vendeva in un mercato dove altri lo vendono già: in equilibrio competitivo il prezzo del
servizio eguaglia il suo costo atteso, e il netto è zero. `CEILING_THEORY.md` lo dice in forma generale (senza
informazione, $g=g_0-cT$); `THINBOOK.md` §8.4 lo dice in una riga: per superare lo zero servono un vantaggio di costo,
un vantaggio d'informazione, o un'anomalia di regole.

Un quarto caso è aperto e non è una delle tre vie: **la controparte non informata per costruzione**. La selezione
avversa esiste perché chi colpisce una quotazione sa qualcosa; il carry di F1 era prezzato perché i corti pagavano per
una discesa che si realizzava. Se invece chi vende lo fa **perché deve** (liquidazione, richiamo di margine, chiusura
forzata), il suo ordine non porta informazione sul valore, e la parte del movimento di prezzo che produce è un
**impatto transitorio**, non una revisione del valore. Fornire immediatezza a quel flusso è remunerato come
assunzione di rischio d'inventario (Grossman–Miller), non come compenso di una perdita informativa. Il premio sale
proprio quando i fornitori d'immediatezza scarseggiano: nelle spirali di margine (Brunnermeier–Pedersen) gli stessi
market maker sono vincolati.

### 1.2 Criteri di scelta (fissati prima di valutare le direzioni)

| # | Criterio | Perché |
|---|---|---|
| K-a | lordo per evento **molto** maggiore del costo di un giro da taker (0,1–0,3 %) | in C1 e THINBOOK lordo e costi erano dello stesso ordine: ogni errore di modello decideva il segno |
| K-b | controparte non informata per costruzione, riconoscibile con un dato **pubblico e causale** | è l'unica via d'uscita dalla lezione del §1.1 che non richiede un vantaggio che 1000 USDT non hanno |
| K-c | frequenza × capacità compatibili con 10 USD al giorno su 1000 USDT (§3) | il bersaglio in dollari è piccolo: conta il rendimento per dollaro, non la scala |
| K-d | misurabile su dati reali precedenti al 2026-08-01, con **anni** di storia | potenza statistica; il periodo riservato resta intatto |
| K-e | eseguibile da un residente italiano su una venue regolamentata (Kraken Futures), con l'eventuale copertura su Hyperliquid | vincolo dell'utente |
| K-f | non è una variante diretta della direzione chiusa (liquidità sui perpetual sottili di Kraken, funding) | vincolo dell'utente |
| K-g | si può chiudere presto con un cancello semplice | le sessioni costano; THINBOOK ha richiesto 5 ore per un "no" |

## 2. Accessi e dati (verificati oggi)

### 2.1 Accessi

Restano validi i fatti di `DIRECTION.md` §2.1 (fonti secondarie, da confermare sul conto): Binance non è una venue
operativa per un residente italiano; Kraken offre perpetual regolamentati MiFID ai clienti al dettaglio SEE (maker
0,02 %, taker 0,05 %, leva fino a 10x, rischio ESMA 2:1 aperto); Hyperliquid è accettata come venue di copertura.
Fatto nuovo di questa sessione:

| Fatto | Fonte | Grado |
|---|---|---|
| **Polymarket e Kalshi sono nella lista nera ADM** dei siti di gioco non autorizzati (provvedimento n. 427985 del 10 luglio 2026, oscuramento dal 27 luglio 2026); il TAR del Lazio ha respinto la sospensiva; un primo oscuramento risaliva a fine 2025 | [Il Sole 24 Ore](https://en.ilsole24ore.com/art/online-game-from-27-july-polymarket-will-no-longer-be-accessible-in-italia-AJdNZLT), [Punto Informatico](https://www.punto-informatico.it/italia-blocca-kalshi-polymarket/), [Milano Finanza](https://www.milanofinanza.it/news/polymarket-il-tar-del-lazio-respinge-il-ricorso-d-urgenza-il-sito-resta-oscurato-in-italia-202608051324451066), [SBC News](https://sbcnews.co.uk/sportsbook/2026/07/10/polymarket-blocked-in-italy/) | più testate concordi; provvedimento non letto |

I mercati di previsione, che per struttura (controparti al dettaglio, vincoli logici fra contratti, convergenza
certa alla risoluzione, commissioni nulle) sarebbero stati il candidato più naturale dopo THINBOOK, sono quindi
**esclusi per accesso**, non per merito.

### 2.2 Sorgenti raggiungibili dal sandbox (provate oggi)

| Sorgente | Che cosa dà | Storia | Limite |
|---|---|---|---|
| `data.binance.vision`, `futures/um/daily/metrics/<S>/` | **open interest a 5 minuti** (in monete e in USD), rapporti long/short, rapporto di volume taker | almeno dal 2021-06 | Binance è solo una sorgente di misura, non una venue operativa |
| `data.binance.vision`, klines 1 m / 5 m, `aggTrades` | prezzi e stampe aggregate al millisecondo | 2020 → 2026-07 | idem |
| Kraken Futures, `GET /api/charts/v1/analytics/<S>/{open-interest, liquidation-volume, aggressor-differential, long-short-ratio}?since=&to=&interval=300` | **open interest a 5 minuti (apertura, massimo, minimo, chiusura) e volume delle liquidazioni a 5 minuti della venue di esecuzione** | righe presenti già nel 2022 (PF_XBTUSD, PF_SOLUSD); il filtro `to` è rispettato | unità del volume di liquidazione e convenzione dell'orario del secchiello **non verificate** |
| Kraken Futures, `GET /api/charts/v1/{trade,mark,spot}/<S>/1m` | candele a 1 minuto di scambi, mark e indice | presenti nel 2022 per PF_SOLUSD | 2000 candele per chiamata |
| Kraken Futures, `GET /api/history/v3/market/<S>/executions` | ogni stampa pubblica, con tipo d'ordine del taker (`Liquidation` compreso) | stampe presenti nel 2023 e nel 2024 per PF_SOLUSD | paginazione; volumi grandi sui simboli liquidi |
| Binance, `bapi/composite/v1/public/cms/article/list/query` | annunci con orario al millisecondo: 2294 di quotazione, 446 di ritiro | dal 2017 | nessun filtro di data: tagliare alla lettura |
| Coinbase Exchange, OKX, Bitvavo, Deribit, Upbit (`market/all`) | API pubbliche | — | non esplorate oltre la raggiungibilità |
| Yahoo Finance (429), Stooq (irraggiungibile), avvisi Upbit (403), Hyperliquid oltre 5000 barre | — | — | Hyperliquid: la microstruttura della finestra pre-agosto non è più recuperabile |

## 3. Aritmetica del bersaglio per una strategia a eventi

L'obiettivo è $+1\,\%$ al giorno composto ($g^\dagger=\ln1{,}01=0{,}00995$ nat), cioè **10 USD al giorno** sul capitale
iniziale. Per una strategia che apre una posizione solo in occasione di eventi rari, con nozionale $L_e W$ per evento
($L_e$ = leva per evento), rendimento netto atteso $e$ per evento (frazione del nozionale) e $N$ eventi al giorno
utilizzabili,
$$\mathbb E[\text{rendimento giornaliero}]\;=\;N\,L_e\,e ,\qquad N\,L_e\,e\;\ge\;1\,\% .$$

| netto per evento $e$ | eventi utili al giorno $N$ | leva per evento $L_e$ necessaria |
|---|---|---|
| 0,50 % | 2 | 1,0 |
| 0,30 % | 2 | 1,7 |
| 0,30 % | 1 | 3,3 |
| 0,10 % | 3 | 3,3 |
| 0,10 % | 1 | 10 (oltre la leva retail prudente) |

Tre osservazioni.

1. **I segnali concentrati sono l'unico caso in cui il tetto con costi non chiude la porta.** `CEILING_THEORY.md`
   Cor. 5.5: se l'informazione è concentrata in eventi di frequenza $q$ per periodo, la crescita è limitata da
   $n_hI_h(1-c\sqrt{q/(2v_hI_h)})^+$: a parità d'informazione, più gli eventi sono rari e grandi, meno il costo morde.
   Le strategie previsionali continue su barre orarie hanno Sharpe 1–2 (`DIRECTION.md` §1) e sono escluse per
   aritmetica; una strategia a eventi con lordo di diversi decimi di punto per evento non lo è.
2. **La capacità non è il problema.** Su un perpetual liquido di Kraken un ordine taker da 1000–3000 USD non sposta il
   prezzo di più di qualche punto base in condizioni normali; in una cascata di liquidazioni il costo d'esecuzione
   sale, ed è esattamente ciò che la sessione successiva deve misurare sulle stampe reali.
3. **Il rischio è nella coda sinistra.** Comprare durante una cascata che non si arresta (LUNA, FTX) costa più di
   molti eventi buoni. L'aritmetica sopra vale solo con una regola d'uscita e un tetto di esposizione per evento e
   per giorno dichiarati prima.

## 4. La direzione scelta: ipotesi, identificazione, verifica rapida

### 4.1 Modello minimo

Su un intervallo di 5 minuti indicizzato da $t$, sia $x_t=u_t+f_t$ il flusso taker netto (acquisti meno vendite), con
$u_t$ flusso **informato o speculativo** e $f_t$ flusso **forzato** (liquidazioni, stop, richiami di margine). Il
prezzo è $p_t=v_t+s_t$, con $v$ valore efficiente (martingala) e $s$ componente transitoria (pressione d'inventario):
$$\Delta v_t=\lambda_u u_t+\varepsilon_t,\qquad s_t=\rho\,s_{t-1}+\lambda_f f_t,\qquad \rho=e^{-\kappa\cdot5\,\mathrm{min}}\in(0,1).$$
Per un'entrata da taker $d$ barre dopo l'evento e un'uscita $h$ barre dopo l'entrata, con $s_{t-1}\approx0$,
$$\mathbb E\big[-\operatorname{sign}(r_t)\,(p_{t+d+h}-p_{t+d})\,\big|\,\mathcal F_t\big]\;=\;\rho^{d}(1-\rho^{h})\,\operatorname{sign}(r_t)\,\lambda_f f_t ,$$
che vale $\rho^{d}(1-\rho^{h})\lambda_f\lvert f_t\rvert>0$ quando il flusso forzato spinge nel verso del movimento,
mentre la componente informata non rientra. Il reddito atteso di chi compra (vende) dopo un crollo (un'impennata) è
quindi la **parte transitoria ancora presente al momento dell'entrata** che si dissolve entro l'uscita, meno il costo.
Il modello è la versione a due tipi di flusso di Grossman–Miller; Campbell–Grossman–Wang (1993) e
Llorente–Michaely–Saar–Wang (2002) ne hanno misurato la firma sulle azioni (i movimenti accompagnati da volume non
informativo rientrano, quelli speculativi proseguono) usando il **volume** come proxy, che però non distingue chi apre
da chi chiude.

### 4.2 Perché l'open interest identifica (in parte) il tipo di flusso

Su un perpetual ogni contratto scambiato fra un compratore e un venditore cambia l'open interest di $+q$ se entrambi
aprono, di $-q$ se entrambi chiudono, di $0$ se uno apre e l'altro chiude. Una liquidazione **chiude** sempre la
posizione del liquidato. Dunque, in un intervallo dominato da vendite aggressive:

- $\Delta OI\ll0$ richiede che i venditori aggressivi stiano **chiudendo** posizioni lunghe (e che una parte della
  controparte passiva stia chiudendo posizioni corte): è la firma del deleveraging forzato;
- $\Delta OI\gg0$ richiede che i venditori aggressivi stiano **aprendo** posizioni corte: è la firma di una
  scommessa nuova, più probabilmente informata.

L'identificazione è parziale (un venditore che chiude contro un compratore che apre lascia $\Delta OI=0$), ma la
direzione dell'errore è nota: la classe "forzata" ($\Delta OI\ll0$) è contaminata da chiusure volontarie, la classe
"speculativa" ($\Delta OI\gg0$) lo è poco. **Previsione falsificabile:** a parità di ampiezza del movimento,
$\mathbb E[R\mid\Delta OI\ll0]>\mathbb E[R\mid\Delta OI\gg0]$, con $R$ il rendimento di rientro. Se la differenza è
nulla, il meccanismo non è sostenuto dai dati e la direzione non ha un motivo per battere la lezione del §1.1.

**Verificato oggi su Kraken** (`direction_2/outputs/kraken_liq_units_PF_SOLUSD_2026-07-01.txt`, nessun rendimento
letto): il campo `liquidation-volume` delle `analytics` di Kraken a 5 minuti è **esattamente** la somma delle
quantità (in monete) delle stampe con taker `Liquidation` o `PartialLiquidation`, con il secchiello etichettato dalla
sua **apertura** (289 secchielli su 289 coincidono, 41 su 41 fra i non nulli; con l'etichetta alla chiusura 0 su 41).
Quindi il valore con orario $T$ si conosce solo in $T+5$ minuti. Lo stesso giorno, su PF_SOLUSD, le liquidazioni
valgono 83 mila USD contro 75,6 milioni scambiati (0,11 %): **il flusso forzato di Kraken è piccolo**; le cascate che
muovono il prezzo globale avvengono soprattutto altrove, e Kraken le riceve attraverso l'indice. Per la decisione in
tempo reale l'identificatore naturale è quindi l'open interest delle venue dove il flusso forzato nasce (Binance,
Bybit, Hyperliquid: dati pubblici in tempo reale), e Kraken è la venue d'esecuzione.

### 4.3 Verifica rapida V1 (Binance USDⓈ-M, 2022–2024)

*(risultati in arrivo)*

## 5. Direzioni considerate

Giudicate con i criteri K-a…K-g del §1.2. "Lezione §1.1" vuol dire: il reddito lordo è, per costruzione, il prezzo di
un servizio venduto in un mercato competitivo.

| # | Direzione | Esito | Motivo principale |
|---|---|---|---|
| **A** | **Flusso forzato: entrare contro un grande movimento di prezzo quando l'open interest crolla (posizioni chiuse), non quando cresce (posizioni aperte); perpetual liquidi, da taker, su Kraken** | **scelta** (§4, §6) | K-a, K-b, K-d, K-e soddisfatti sulla carta; K-g: un cancello semplice (la divisione per $\Delta OI$ discrimina o no) |
| B | Annunci di quotazione e ritiro (Binance, Upbit, Coinbase): attenzione e flussi lenti dopo l'annuncio | seconda scelta, rinviata | dati raggiungibili (2294 + 446 annunci con orario al ms); ma i primi secondi sono una gara di velocità persa in partenza, la versione "contro il rialzo" passa per perpetual il cui funding prezza la discesa (lezione F1), e il token spesso non è quotato sulla venue operativa. I ritiri sono un caso particolare di A (vendite forzate) e vi rientrano |
| C | Mercati di previsione (Polymarket, Kalshi): favoriti sottoprezzati, vincoli logici fra contratti, premi di liquidità | **esclusa per accesso** | oscurati dall'ADM dal 2026-07-27 (§2.1) |
| D | Perpetual su azioni fuori orario (xStocks di Kraken, X-Perps di OKX): convergenza alla riapertura del mercato di riferimento | rinviata | meccanismo pulito (convergenza certa), ma storia corta: su Kraken 3 strumenti dal 2025-12-17 e 7 dal 2026-02-06, su OKX dal 2026-03-30, cioè 20–30 fine settimana prima del 2026-08-01; frequenza al più giornaliera. Buon candidato per i registratori dell'utente (§8) |
| E | Ordini passivi profondi sui perpetual **sottili** di Kraken durante le liquidazioni, coperti su Hyperliquid | esclusa (K-f) | stessa venue, stessi libri, stessa copertura e stessa uscita della direzione chiusa: variante diretta |
| F | Stati "degeneri" del funding di Kraken (`THINBOOK.md` §8.2) | esclusa (K-f) | variante diretta; capacità minuscola per costruzione |
| G | Prendere le quotazioni ferme dei perpetual sottili di Kraken quando l'indice si muove (l'altra metà della selezione avversa di THINBOOK) | esclusa (K-f) | stessi strumenti e stessa base fra venue; gara di latenza |
| H | Premio di volatilità sulle opzioni (Deribit, CME via IBKR) | scartata | Sharpe annuo 1–2: escluso dall'aritmetica di `DIRECTION.md` §1 a qualunque leva sostenibile; Deribit probabilmente non autorizzata in UE (non verificato) |
| I | Corto sulle nuove quotazioni di perpetual (offerta futura, sblocchi) | scartata | il funding molto negativo delle nuove quotazioni prezza la discesa (lezione F1, pendenza $\approx-1$) |
| J | Sblocchi di token (corto prima dei grandi sblocchi) | scartata | deriva lenta (decimi di punto al giorno), Sharpe da fattore; calendari affidabili solo a pagamento |
| K | Previsione continua a orizzonte orario o giornaliero (fattori, mappa del tetto sui dati reali) | scartata per aritmetica | Sharpe 1–2 (`DIRECTION.md` §3, F); la mappa misura l'informazione media, non quella concentrata negli eventi |
| L | Notizie sulle small cap USA, intraday, via IBKR (estensione del Reader) | terza scelta, non ora | grandi movimenti per evento e capacità sufficiente, ma la storia richiede una chiave Alpaca, la gara con i lettori automatici di notizie è persa nei primi secondi, forchette e sospensioni (LULD) sono costose; regola PDT da chiarire |
| M | Fornitura di liquidità su DEX (Uniswap v3) coperta | scartata | lezione §1.1 in forma esatta: LP = commissioni − LVR (Milionis et al.); venue primaria non regolamentata |
| N | Airdrop e punti dei DEX di perpetual | scartata | rendimento non misurabile prima, non sistematico |
| O | Apertura delle nuove coppie spot di Kraken (libro vuoto) | scartata | commissioni retail spot 0,25/0,40 %, capacità di pochi dollari per evento, liquidità coperta (variante concettuale della direzione chiusa) |
| P | Scommesse sportive, exchange di scommesse | fuori perimetro | non sono attività finanziarie; i conti vincenti vengono limitati |
| Q | Ritorno alla parità degli stablecoin dopo un *depeg* | scartata | pochi eventi l'anno; quelli che non rientrano (UST) dominano |

## 6. Piano per la sessione successiva

*(in completamento)*

## 7. Prompt per la sessione successiva

*(in completamento)*

## 8. Che cosa non è verificato, e contatti con il periodo riservato

- **Allineamento temporale dell'open interest.** Che la riga `metrics` di Binance con `create_time` $=T$ sia l'open
  interest *a* $T$ (e non la fine del secchiello $[T,T+5\,\mathrm{min})$) non è documentato in ciò che ho letto: V1 usa
  il ritardo $d=1$ come difesa e riporta un controllo di correlazione ai ritardi $-1,0,+1$ (§4). Per Kraken
  (`analytics`) la convenzione dell'orario del secchiello e l'unità del volume di liquidazione **non sono verificate**:
  è il cancello G0 della sessione successiva.
- **Trasferimento Binance → Kraken.** V1 misura su Binance, che non è una venue operativa. Che lo stesso effetto
  esista sui prezzi di Kraken (con l'open interest di Kraken o di Binance come identificatore) è da misurare (G1).
- **Esecuzione.** V1 entra ed esce alle chiusure delle barre a 5 minuti, senza forchetta né scivolamento: i costi sono
  parametri. Nelle cascate la forchetta si allarga; la sessione successiva deve usare le stampe reali di Kraken.
- **Sopravvivenza.** L'universo è scelto con l'elenco strumenti di Kraken di oggi e la liquidità mediana dell'intera
  finestra; i perpetual ritirati mancano.
- **Accessi** (Kraken per residenti italiani, ESMA 2:1, Hyperliquid, oscuramento di Polymarket): fonti secondarie,
  come in `DIRECTION.md` §7.
- **Letteratura** (Grossman–Miller 1988; Campbell–Grossman–Wang 1993; Llorente–Michaely–Saar–Wang 2002;
  Brunnermeier–Pedersen 2009; Nagel 2012; Coval–Stafford 2007; Milionis et al. sul LVR): citata a memoria, non riletta
  in questa sessione.

**Contatti con dati dal 2026-08-01**, tutti di soli metadati e nessuno usato in un calcolo: (a) la prima pagina degli
annunci Binance (prova di raggiungibilità) ha mostrato titoli e date di annunci di settembre–novembre 2026; (b)
l'elenco strumenti di Kraken di oggi contiene le date di apertura di tre perpetual su azioni aperti il 2026-08-05; (c)
nessuna candela, stampa, funding o open interest successivo al 2026-07-31 è stato richiesto: tutte le richieste di
`analytics`, candele e stampe di Kraken avevano `to`/`before` $\le$ 2026-07-02, e quelle di Binance si fermano al
2024-12-31.
