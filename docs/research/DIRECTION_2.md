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

## 4. Verifica rapida V1 su dati reali: il calo dell'open interest distingue il flusso forzato?

*(risultati in arrivo)*

## 5. Direzioni considerate

*(tabella completa a fine sessione)*

## 6. Piano per la sessione successiva

*(in completamento)*

## 7. Prompt per la sessione successiva

*(in completamento)*

## 8. Che cosa non è verificato

*(in completamento)*
