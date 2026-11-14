# Direzione di ricerca: fornitura di liquidità coperta sui perpetual sottili di una venue regolamentata, con il funding come reddito

Data: 2026-11-13. Ramo `research/direction`. Sessione di sola scelta: nessun ordine, nessuna chiave, nessuna
modifica a `backend/agent/` o ai protocolli congelati. Tutti i numeri di mercato qui sotto vengono da dati reali
precedenti al 2026-08-01; gli script e le uscite sono in `docs/research/direction/`.

## 0. Decisione in breve

1. **Scartata come strada verso l'obiettivo: F1 (long sul perpetual dopo un funding estremo negativo).** Verificata
   su `explore_v1`, periodo discovery: il carry è **prezzato**. Più il funding è negativo, più il prezzo scende nelle
   24 ore successive, quasi uno a uno (§2.3). Il lordo coperto vale $+0{,}57\,\%$ per evento ($t=2{,}3$, tutto nel
   2022 per la parte di prezzo) solo nella definizione "quantile proprio", cioè su eventi dal funding mediano di
   $-0{,}08\,\%$; a costi nulli e leva di Kelly il libro giornaliero cresce al più dello $0{,}14\,\%$ al giorno.
2. **Fatto nuovo sugli accessi (fonti secondarie, da confermare sul tuo conto):** Binance ha sospeso i servizi nello
   Spazio economico europeo dal 2026-07-01, Italia compresa: la premessa "Binance spot sì" risulta superata. In
   compenso esistono perpetual **regolamentati MiFID** offerti ai clienti al dettaglio dello SEE (Kraken, OKX, Coinbase).
   La premessa della frontiera ("i derivati non sono accessibili, serve il trasferimento sullo spot") cade (§2.1).
3. **Scelta: il funding dei perpetual sottili di Kraken Futures, incassato da chi fornisce liquidità e copre la stessa
   moneta su una venue liquida.** Su Kraken il funding orario è il premio medio diviso 8: un premio di qualche
   decimo di punto, che in un libro sottile sta dentro la forchetta denaro–lettera, diventa un funding dell'ordine
   dell'$1\,\%$ al giorno. Misurato (§2.4–2.6): mediana $0{,}62\,\%$ al giorno in valore assoluto sui perpetual da
   $10^3$–$10^4$ USD scambiati al giorno; persistente (autocorrelazione giornaliera $0{,}4$–$0{,}55$); specifico della
   venue (correlazione mediana $0{,}2$ con il funding della stessa moneta su Hyperliquid). Una regola fissata prima
   di guardare incassa in media $+0{,}66\,\%$ di differenziale per operazione di tre giorni su 32 monete, fino a
   $+1{,}2\,\%$ sulle più sottili (§2.5).
4. **L'incognita che decide è l'esecuzione.** Chi attraversa la forchetta paga $0{,}13$–$0{,}53\,\%$ per lato sui
   perpetual sottili (stampe reali di luglio 2026), cioè un giro costa quanto il differenziale: eseguito da *taker*
   l'effetto è un miraggio. Resta in piedi solo
   se le posizioni si aprono e si chiudono **passivamente**. La sessione successiva lo misura con la regola di fill
   del progetto (un ordine passivo è eseguito solo se una stampa reale passa strettamente oltre il suo prezzo) sulle
   stampe storiche pubbliche di Kraken, con copertura immediata e funding di entrambe le gambe.
5. **Onestà sul bersaglio.** Con i numeri misurati e leva prudente l'ordine di grandezza atteso, *se* l'esecuzione
   passiva regge, è $0{,}3$–$0{,}6\,\%$ al giorno; l'$1\,\%$ richiede che tutto vada bene insieme (§4.3). Stimo a
   occhio il $5$–$10\,\%$ di probabilità di arrivare all'$1\,\%$ netto nel caso pessimistico e il $25$–$35\,\%$ di
   trovare un netto positivo misurabile ($\ge0{,}1\,\%$ al giorno). Sono stime soggettive, non misure. Ho scelto
   questa direzione perché è l'unica, fra quelle esaminate, in cui i dati reali mostrano un reddito lordo dell'ordine
   giusto, la capacità minuscola è un vantaggio per chi ha 1000 USDT, e la domanda decisiva si chiude con dati
   pubblici in una sessione.

## 1. Che cosa chiede davvero "+1 % al giorno"

Richiamo da `CEILING_THEORY.md` §5 e `DISCOVERY_FRONTIER.md` §6.1, con due conti in più che orientano la scelta.

**Crescita e Sharpe.** $g^\dagger=\ln1{,}01=0{,}00995$ nat al giorno. Una strategia con rendimento giornaliero di
media $\mu$ e deviazione standard $\sigma$ per unità di leva, tenuta a leva $\lambda$, cresce di
$g(\lambda)\approx\lambda\mu-\tfrac12\lambda^2\sigma^2$, massima in $\lambda^*=\mu/\sigma^2$ dove vale
$g^*=\tfrac12 SR_d^2$ ($SR_d=\mu/\sigma$). Quindi $g^\dagger$ richiede $SR_d\ge\sqrt{2g^\dagger}=0{,}141$ ($2{,}70$
annuo), e a quella leva il portafoglio oscilla del $14\,\%$ al giorno. Se si fissa un bilancio di volatilità
$\sigma_P$ (la deviazione giornaliera che si è disposti a sopportare), da $SR_d\,\sigma_P-\tfrac12\sigma_P^2=g^\dagger$:

| volatilità giornaliera tollerata $\sigma_P$ | 14 % (Kelly pieno) | 4 % | 2 % | 1 % |
|---|---|---|---|---|
| Sharpe annuo necessario | 2,7 | 5,1 | 9,7 | 19,1 |

**Conseguenza.** Le strategie *previsionali* su barre orarie o giornaliere (momentum, reversal, fattori, i modelli
SDE/TDA già provati) vivono a Sharpe $1$–$2$ lordi: non arrivano al bersaglio nemmeno a costo zero. Sharpe di $5$–$10$
esistono solo dove il rischio di prezzo è quasi tolto: carry coperto, arbitraggi lenti, fornitura di liquidità
coperta. Lì il limite non è l'informazione ma **leva, costi e capacità**. Con capitale $W$ diviso fra due venue e
leva $\ell$ per gamba, il nozionale coperto è $N=\ell W/2$; se il reddito netto è $c$ al giorno per unità di
nozionale e il rumore residuo $\sigma_r$,
$$g\approx G\,c-\tfrac12G^2\sigma_r^2,\qquad G:=N/W=\ell/2 .$$
Con $\sigma_r$ di pochi decimi di punto il secondo termine è trascurabile: **serve $G\,c\approx1\,\%$**, cioè
$c\ge0{,}4\,\%$ al giorno con $\ell=5$, $c\ge0{,}2\,\%$ con $\ell=10$. E 1000 USDT sono un vantaggio: redditi di
capacità $10^3$–$10^5$ USD, che nessun operatore grande può sfruttare, sono della taglia giusta.

**Che cosa vuol dire "rispetto al buy-and-hold" per una posizione coperta.** Il riferimento resta il buy-and-hold
equipesato delle stesse monete negli stessi periodi (più la cassa), come nella scomposizione S-TIMING del
protocollo v4. Per una coppia coperta l'esposizione è nulla per costruzione: il confronto dice soltanto che il
risultato non è beta mascherato, e va riportato accanto al netto giornaliero.

## 2. Fatti verificati in questa sessione

### 2.1 Accessi per un residente italiano (stato a novembre 2026)

Tutto da **fonti secondarie** lette oggi, salvo dove indicato. Nessuna è una conferma sul tuo conto: la prima riga
va verificata da te prima di qualunque altra cosa.

| Fatto | Fonte | Grado |
|---|---|---|
| Binance ha sospeso i servizi regolamentati in Italia e nello SEE dal 2026-07-01 (niente depositi né acquisti; solo chiusura posizioni e prelievi); domanda MiCA ritirata in Grecia, ritorno senza data | [QuiFinanza](https://quifinanza.it/economia/finanza/binance-stop-operativita/1005361/), [Finanza Digitale](https://www.finanzadigitale.com/news/binance-lascia-italia/), [Milano Finanza](https://www.milanofinanza.it/news/cripto-binance-accusa-l-ue-con-il-mica-ottiene-l-effetto-opposto-gli-utenti-si-spostano-verso-canali-202607091655278352), [CheckSig](https://clear.checksig.com/2026-06-25-binance-stop-europe/) (concorrente) | tre testate concordi; nessun comunicato Binance letto |
| I derivati Binance erano già chiusi per l'Italia dal 2021 | [The Block](https://www.theblock.co/post/113068/binance-crypto-derivatives-trading-europe-shut-down) | noto |
| Perpetual regolamentati MiFID per clienti al dettaglio SEE: Kraken (CySEC, Payward Europe Digital Solutions CY; 209 perpetual sull'API globale; leva pubblicizzata fino a 10x), OKX "X-Perps" (MFSA; 260 strumenti `xperp` sull'API oggi, secondo CoinPerps 167 cripto, 88 azioni/ETF/pre-IPO e 4 materie prime; tutti i 30 paesi SEE), Coinbase (CySEC, 26 paesi), Robinhood su Bitstamp MTF, One Trading (solo DE/NL/AT per il dettaglio) | [CoinPerps, 9 nov 2026](https://www.coinperps.com/learn/best-crypto-futures-platforms-in-europe), [Kraken support](https://support.kraken.com/it/articles/derivatives-offerings-for-eea-clients), [Cointelegraph](https://cointelegraph.com/news/kraken-launches-regulated-crypto-derivatives-europe) | l'Italia non è nominata da Kraken; richiede questionario di appropriatezza e codice fiscale |
| Commissioni derivati Kraken per clienti SEE, fascia base: maker 0,02 %, taker 0,05 % | [Kraken support](https://support.kraken.com/articles/fees-for-derivatives-trading-eea) | pagina ufficiale (riassunto del motore di ricerca) |
| ESMA, 2026-02-24: i perpetual sono con ogni probabilità CFD; per i CFD su cripto la leva al dettaglio è 2:1. Al 9 novembre nessuna venue regolamentata l'aveva ridotta | [Finance Magnates](https://www.financemagnates.com/forex/regulation/esma-tells-firms-perpetual-futures-fall-under-eu-cfd-rules/), [PwC Legal](https://legal.pwc.de/en/news/articles/esma-reminds-firms-of-cfd-product-intervention-obligations) | testo ESMA non letto; **rischio regolamentare aperto** |
| Hyperliquid: nessuna autorizzazione UE, nessun KYC; i termini (2026-06-15) escludono USA, Ontario e paesi sanzionati e non nominano paesi UE; 235 perpetual sull'API (56 ritirati); commissioni 0,015 % / 0,045 % | CoinPerps (sopra), [FinTelegram](https://fintelegram.com/perps-at-the-eu-perimeter-when-permissionless-meets-mifid-ii/) | fonte secondaria; nessuna tutela MiFID; la responsabilità della conformità è dell'utente |
| Interactive Brokers Ireland: spot su 11 cripto per clienti SEE dal 2026-03-31; futures CME su cripto elencati, disponibilità per clienti irlandesi/italiani non confermata | [Cointelegraph](https://cointelegraph.com/news/interactive-brokers-expands-crypto-trading-to-retail-investors-in-europe) | parziale |
| Bybit EU: solo spot e margine; Bitget, MEXC, KuCoin, HTX: restrizioni UE; Gemini ha chiuso i conti UE | CoinPerps (sopra) | fonte secondaria |

Dall'elenco strumenti pubblico di Kraken Futures (letto oggi, solo metadati): 202 perpetual su 209 hanno `mtf: true`
ed `europa` fra le `platformsPermitted`; il margine iniziale del primo scaglione dei `retailMarginLevels` è il 2 %, il
5 % o il 10 % per 188 dei 209 (estremi 1 % e 20 %). Che `europa` indichi l'entità cipriota è una **mia lettura**, non
verificata. Il campo `tradfi` è vero solo per 3 strumenti: i perpetual su azioni tokenizzate (simboli che finiscono
in `X`) non sono marcati e vanno esclusi con una regola esplicita.

Non verificato e fuori dal mio perimetro: trattamento fiscale (una fonte riporta il 33 % sulle plusvalenze cripto
dal 2026 e nessun chiarimento sui derivati), idoneità del tuo profilo al questionario di appropriatezza.

### 2.2 Dati leggibili dal sandbox cloud (provati oggi)

| Sorgente | Che cosa dà | Limite |
|---|---|---|
| `explore_v1` (repo `quantdesk-data`) | klines 1 h perpetual/spot e funding Binance, 651 simboli | solo via `research.datakit.loader`; 2025+ richiede una prova congelata. Solo 26 simboli risultano delistati e 181 sono scartati per storia < 6 mesi: la sopravvivenza resta un limite |
| `data.binance.vision` | archivio pubblico Binance (klines 1 m, aggTrades, funding) | raggiungibile; `api.binance.com` risponde 451 |
| Kraken Futures, `GET /derivatives/api/v3/instruments` | metadati: tick, margini, `maxRelativeFundingRate`, `fundingRateCoefficient`, `impactMidSize`, data di apertura | solo strumenti vivi |
| Kraken Futures, `GET /derivatives/api/v4/historicalfundingrates?symbol=` | funding orario assoluto e relativo | **solo le ultime ~8800 ore** (oggi: dal 2025-11-11); nessun filtro di data: le righe dal 2026-08-01 vanno scartate alla lettura |
| Kraken Futures, `GET /api/charts/v1/{trade,mark,spot}/{symbol}/{1m,1h,1d}?from=&to=` | candele di scambi, prezzo mark e indice (`spot`) | 2000 candele per chiamata (`more_candles`); 1 m disponibile anche per il 2025-11; 1 h fino alla quotazione |
| Kraken Futures, `GET /api/history/v3/market/{symbol}/executions?since=&before=&sort=asc` | **ogni stampa pubblica**: prezzo, quantità, `markPrice`, `usdValue`, e per l'ordine maker e taker direzione, quantità, prezzo limite, tipo e istante d'inserimento | paginazione con `continuation_token` |
| Hyperliquid, `POST /info` `fundingHistory`, `candleSnapshot`, `meta` | funding orario e premio dalla quotazione; candele | 500 righe per chiamata, circa 25 chiamate al minuto; candele: solo le ultime 5000 per intervallo (1 h: dal 2026-04-19 a oggi, e il margine si accorcia di un'ora ogni ora) |
| OKX, `GET /api/v5/public/instruments?instType=FUTURES` | 260 strumenti `ruleType = xperp` (scadenza 2031); il primo quotato il 2026-03-30, 100 quotati prima del 2026-08-01 | `funding-rate-history` non restituisce righe precedenti al 2026-08-01 (provato su BTC: zero righe): il funding andrebbe ricostruito dalle candele di mark e indice |
| Bybit API | — | 403 dal sandbox |

I registratori sul portatile non sono raggiungibili, e tutto ciò che registrano è successivo al 2026-08-01.

### 2.3 Verifica Q1 — F1 su Binance, periodo discovery: il carry è prezzato

Script `direction/quickcheck_f1_binance.py`, uscita `quickcheck_f1_binance.json`. Un solo passaggio, celle
dichiarate nell'intestazione prima dell'esecuzione, nessun parametro ritoccato. 391 simboli, $2020$-$01$-$01\le
t<2025$-$01$-$01$, lettura solo dal caricatore. Posizione: long sul perpetual, nozionale 1, ingresso all'Open
dell'ora successiva alla liquidazione, uscita dopo 24 ore; copertura con il perpetual BTCUSDT e $\hat\beta$ sulle
720 barre precedenti; errore standard dal bootstrap a blocchi di 7 giorni. Valori in percento del nozionale.

*Famiglia A — definizione F1 (sotto il quantile proprio "expanding", almeno 270 liquidazioni precedenti).*

| cella | eventi | funding mediano | carry | prezzo | prezzo coperto | lordo | lordo coperto | spot coperto |
|---|---|---|---|---|---|---|---|---|
| `p1_lo`, 24 h | 4626 | −0,081 | +0,335 ± 0,032 | +0,360 ± 0,337 | +0,232 ± 0,246 | **+0,695 ± 0,336** | **+0,567 ± 0,249** | +0,134 ± 0,269 |
| `p5_lo`, 24 h | 21 148 | −0,027 | +0,119 ± 0,009 | +0,394 ± 0,216 | +0,149 ± 0,147 | +0,513 ± 0,218 | +0,269 ± 0,144 | +0,120 ± 0,150 |
| `p1_hi`, 24 h (short) | 4771 | +0,064 | +0,221 ± 0,035 | −0,292 ± 0,349 | +0,107 ± 0,336 | −0,071 ± 0,326 | +0,328 ± 0,316 | +0,046 ± 0,366 |
| `p1_lo`, 8 h | 4634 | −0,081 | +0,132 ± 0,012 | −0,028 ± 0,444 | +0,104 ± 0,167 | +0,104 ± 0,429 | +0,237 ± 0,173 | +0,052 ± 0,181 |
| `p1_lo`, 72 h | 4610 | −0,081 | +0,658 ± 0,073 | +0,818 ± 0,605 | +0,500 ± 0,523 | +1,477 ± 0,639 | +1,158 ± 0,528 | +0,331 ± 0,555 |

*Famiglia B — soglia assoluta sul funding riportato a 8 ore (la domanda "quanto carry c'è?").*

| funding ≤ | eventi | carry 24 h | prezzo | prezzo coperto | lordo coperto | spot coperto |
|---|---|---|---|---|---|---|
| −0,10 % | 5916 | +0,485 ± 0,030 | +0,262 ± 0,276 | −0,072 ± 0,207 | +0,374 ± 0,211 | −0,148 ± 0,221 |
| −0,25 % | 2275 | +0,936 ± 0,074 | −0,245 ± 0,417 | −0,446 ± 0,374 | +0,436 ± 0,397 | −0,633 ± 0,375 |
| −0,50 % | 1109 | +1,453 ± 0,149 | **−1,454 ± 0,603** | **−1,653 ± 0,532** | −0,276 ± 0,617 | **−2,118 ± 0,566** |
| −1,00 % | 367 | +2,797 ± 0,172 | **−2,334 ± 0,913** | **−2,449 ± 0,949** | +0,305 ± 1,051 | **−3,600 ± 0,989** |

**Lettura.**

1. *Risposta alla dose rovesciata.* Passando da $-0{,}1\,\%$ a $-1\,\%$ il carry incassato sale da $0{,}49$ a
   $2{,}80\,\%$ e la gamba di prezzo coperta scende da $-0{,}07$ a $-2{,}45\,\%$: pendenza $\approx-1$. Il funding
   negativo non è un regalo, è il prezzo di una discesa attesa. Il lordo non cresce con la dose.
2. *L'effetto riferito ($+0{,}48\,\%$ netto) si ritrova* ($0{,}695-0{,}10$ di commissioni $=+0{,}60\,\%$ sul
   discovery), ma con $t\approx2$ prima di ogni correzione per le celle provate; la parte di prezzo coperta è
   $+0{,}97\,\%$ nel 2022 e $-0{,}27\,\%$, $0{,}00\,\%$ nel 2023 e nel 2024.
3. *Tetto del libro.* Libro giornaliero a 10 caselle da un decimo del capitale, `p1_lo`, lordo coperto, **costi
   zero**: media $+0{,}093\,\%$ al giorno, deviazione $1{,}74\,\%$, Sharpe annuo $1{,}02$; crescita a leva di Kelly
   $\tfrac12SR_d^2=0{,}14\,\%$ al giorno, in campione. Sette volte sotto il bersaglio prima di pagare alcunché.
4. *Le previsioni della frontiera.* P1a confermata (la base rientra: $+0{,}154\pm0{,}020\,\%$, $t=7{,}8$); la parte
   non trasferibile $k+\Delta b=+0{,}492\,\%$ è il $71\,\%$ del lordo; lo spot coperto non ha media positiva oltre i
   costi (P1c non rifiutata) e nella coda profonda è **negativo** con $t\approx-3{,}7$. Quest'ultimo è un segnale di
   prezzo vero, ma inutilizzabile: vendere allo scoperto lo spot è impossibile proprio in quegli stati (è il motivo
   per cui il perpetual sta a sconto), e venderlo come perpetual costa il carry che lo compensa.
5. *Avvertenza sul proxy di spread.* Il proxy Corwin–Schultz/Abdi–Ranaldo vale in mediana lo $0{,}35\,\%$ su questi
   eventi e legge alto anche su BTC: i "netti" del file JSON calcolati con il proxy sono pessimistici oltre il
   ragionevole e non li uso per concludere. La conclusione (carry prezzato, tetto $0{,}14\,\%$) non dipende dai costi.

Questa non è l'esecuzione formale di S1–S5 (rendimenti semplici anziché logaritmici, copertura anche del perpetual),
ma ne anticipa l'esito sostanziale: per chi cerca $+1\,\%$ al giorno F1 è chiusa.

### 2.4 Verifica Q2 — il funding di Kraken per fascia di liquidità

Script in `direction/scripts/`, uscite in `direction/outputs/`. Funding orario relativo di 181 perpetual Kraken con
almeno 30 giorni di dati, $2025$-$11$-$11\le t<2026$-$08$-$01$ ($1{,}10$ milioni di ore-simbolo), espresso per giorno
(tasso orario $\times24$). Liquidità: mediana del controvalore giornaliero dalle candele giornaliere degli scambi.

| controvalore mediano al giorno (USD) | simboli | $\lvert$funding$\rvert$ medio al giorno (mediana fra simboli) | ore con $\lvert f\rvert>0{,}3\,\%$/giorno |
|---|---|---|---|
| $\ge10^7$ | 5 | 0,021 % | 0,5 % |
| $10^6$–$10^7$ | 22 | 0,038 % | 1,4 % |
| $10^5$–$10^6$ | 42 | 0,066 % | 3,4 % |
| $10^4$–$10^5$ | 46 | 0,159 % | 16,9 % |
| $10^3$–$10^4$ | 50 | **0,624 %** | 38,2 % |
| $<10^3$ | 16 | 0,367 % | 31,3 % |

Sull'insieme: $\lvert f\rvert$ medio $0{,}34\,\%$ al giorno; il $5{,}3\,\%$ delle ore-simbolo sopra l'$1\,\%$ al giorno;
i quantili estremi coincidono con i tetti ($\pm0{,}25\,\%$ e $\pm0{,}5\,\%$ l'ora, cioè $\pm6$ e $\pm12\,\%$ al giorno).
Su Binance il funding tipico è $0{,}03\,\%$ al giorno: qui è di uno o due ordini di grandezza più grande, e cresce
**al diminuire** della liquidità.

*Persistenza* (media giornaliera del funding, mediana fra simboli): autocorrelazione a 1, 3, 7 giorni
$0{,}42$–$0{,}56$, $0{,}15$–$0{,}25$, $0{,}08$–$0{,}17$. Nei giorni in cui $\lvert f\rvert>0{,}3\,\%$ (l'8 %, 9 %, 20 %, 40 %
dei giorni nelle fasce $\ge10^6$, $10^5$–$10^6$, $10^4$–$10^5$, $10^3$–$10^4$), il funding dei tre giorni successivi,
nel verso del segnale, vale in media $0{,}40$, $0{,}23$, $0{,}26$, $0{,}40\,\%$ al giorno.

### 2.5 Verifica Q3 — quanto di quel funding resta dopo la copertura sulla stessa moneta

Script `direction/quickcheck_funding_diff.py`, uscita `quickcheck_funding_diff.json`. **Solo funding, nessun
prezzo.** Universo dichiarato prima: perpetual Kraken non TradFi con controvalore mediano fra $10^4$ e $10^6$ USD al
giorno, quotati anche su Hyperliquid (68), i primi 32 per $\lvert$funding$\rvert$ medio. Regola dichiarata prima: a ogni
mezzanotte UTC, se il differenziale $d=f_{\rm Kraken}-f_{\rm HL}$ del giorno precedente supera in modulo lo
$0{,}3\,\%$, si apre nel verso che lo incassa e si tiene tre giorni esatti. I costi sono **parametri**, non misure.

| monete | operazioni | differenziale incassato per operazione: media (mediana) | operazioni con differenziale negativo | giorni in posizione, media per moneta |
|---|---|---|---|---|
| 32 | 528 | **+0,66 % (+0,53 %)** | 28 % | 19 % |

| costo di giro ipotizzato (quattro gambe) | 0,15 % (tutto passivo su Kraken) | 0,2 % | 0,4 % | 0,8 % |
|---|---|---|---|---|
| netto per giorno in posizione, per unità di nozionale | +0,17 % | +0,15 % | +0,09 % | −0,05 % |

Per moneta (tabella completa in `outputs/funding_diff_table.txt`): il differenziale per operazione va da
$+1{,}0$/$+1{,}2\,\%$ sulle più sottili (BRETT, BOME, MON: 36–63 operazioni ciascuna) a $+0{,}5$/$+0{,}6\,\%$ (MELANIA,
GOAT, MEW, ZK) fino a $+0{,}1$/$+0{,}4\,\%$ sulle più liquide della fascia. Il funding medio di Hyperliquid sulle stesse
monete è $0{,}02$–$0{,}14\,\%$ al giorno contro $0{,}07$–$0{,}77\,\%$ di Kraken; la correlazione giornaliera fra i due è
$0{,}20$ in mediana ed è alta ($\ge0{,}6$) per 7 monete su 32.

Dove la correlazione è bassa la gamba Hyperliquid contribuisce quasi nulla: il funding grande è di Kraken, non
della moneta. Dove è alta l'evento è di mercato: la copertura paga o incassa un funding simile e il segnale nasce
dalla differenza fra le due formule (tetti, coefficienti), non dal libro sottile. Con un costo di giro da taker
($0{,}4\,\%$ e oltre, §2.6) questa regola ingenua rende meno di $0{,}1\,\%$ al giorno o perde: il differenziale
esiste, ma paga solo chi entra ed esce senza attraversare la forchetta. Manca la gamba di prezzo (la variazione
della base fra le due venue nel periodo di detenzione): è parte del lavoro della sessione successiva.

### 2.6 Verifica Q4 — quanto costa attraversare la forchetta, e che cosa guadagna chi fa il prezzo

Uscite `outputs/kraken_prints_cost.txt` e `kraken_prints_flow.txt`: tutte le stampe pubbliche di 8 perpetual sottili
dal 2026-07-01 al 2026-07-14. Ogni stampa porta il prezzo mark: la distanza con segno fra prezzo eseguito e mark è
ciò che il taker ha pagato rispetto al centro.

| perpetual | stampe | USD al giorno | ordini taker distinti al giorno | distanza taker–mark: mediana (q75) | margine del maker al fill | mark dopo 1 h, contro il maker |
|---|---|---|---|---|---|---|
| BRETT | 1428 | 32 800 | 97 | 0,13 % (0,33) | +0,08 % | −0,23 % |
| MELANIA | 1529 | 32 700 | 105 | 0,53 % (0,77) | +0,46 % | −0,15 % |
| GOAT | 2306 | 54 000 | 152 | 0,32 % (0,60) | +0,32 % | −0,34 % |
| BOME | 1856 | 23 600 | 125 | 0,22 % (0,34) | +0,22 % | −0,16 % |
| MEW | 3098 | 39 400 | 183 | 0,13 % (0,24) | +0,10 % | −0,10 % |
| MON | 1894 | 44 500 | 116 | 0,26 % (0,40) | +0,21 % | −0,08 % |
| ZK | 1487 | 26 900 | 88 | 0,23 % (0,47) | +0,22 % | −0,11 % |
| WIF (liquido, confronto) | 17 276 | 375 000 | 1044 | 0,06 % (0,09) | +0,06 % | −0,09 % |

Tre letture. (i) Un giro completo da taker sulla gamba Kraken costa $2\times(0{,}13$–$0{,}53)+0{,}10\,\%$: dello stesso
ordine dei $0{,}5$–$0{,}7\,\%$ di differenziale per operazione. **Da taker non c'è nulla**: il funding è, in media, il
compenso della forchetta. (ii) Il flusso c'è: $90$–$180$ ordini taker al giorno per simbolo, per $23$–$54$ mila USD;
un ordine passivo da 100–250 USD non è fuori scala. (iii) Chi oggi fa il prezzo incassa mezza forchetta e ne
restituisce una parte perché il mark si muove contro di lui nell'ora successiva: netto fra $-0{,}15$ e $+0{,}31\,\%$,
vicino a zero, come ci si aspetta in equilibrio. Ma il mark di un libro sottile si sposta anche per il solo impatto
locale dello scambio: per chi si copre altrove conta lo scarto dal **prezzo esterno** al momento del fill, che qui
non è misurato. È esattamente la misura che manca.

### 2.7 Registro delle occhiate e contatti con il periodo riservato

Occhiate ai rendimenti o ai redditi in questa sessione (da contare come prove già spese):

| # | Che cosa | Celle | Dove |
|---|---|---|---|
| Q1 | F1 su Binance discovery, 9 celle × 12 gambe | 9 | `registry_direction.jsonl`, studio `direction.quickcheck_f1_binance` |
| Q3 | differenziale di funding Kraken–Hyperliquid, una regola | 1 | idem, studio `direction.quickcheck_funding_diff` |
| Q2, Q4 | grandezze ancillari (livelli e persistenza del funding, volumi, distanza delle stampe dal mark, markout a 1 h dei maker esistenti) | descrittive | `direction/outputs/` |

Il registro è un file a sé (`docs/research/direction/registry_direction.jsonl`, catena di hash propria, scritto con
`research.registry.append_trial`) per non entrare in conflitto con il tuo `registry_data/trials.jsonl` locale, che
non è nel repository.

Q2 e Q3 hanno usato l'intera finestra Kraken disponibile prima del 2026-08-01 (Q4 quattordici giorni di luglio):
per questa direzione non esiste più un sottoperiodo "mai guardato" dentro quella finestra, e la sola verifica
confermativa possibile è quella finale sui dati dal 2026-08-01, come da tua regola.

Contatti con dati dal 2026-08-01, tutti involontari e nessuno usato: (a) nel provare l'endpoint del funding Kraken ho
stampato l'ultima riga restituita (un valore di funding del 2026-11-13 per XBT, TRB, LUNA2); (b) una richiesta di
candele Hyperliquid con estremo incluso ha restituito anche la barra che apre il 2026-08-01 00:00, di cui ho stampato
solo l'orario; (c) gli elenchi strumenti di Kraken, OKX e Hyperliquid sono fotografie di oggi, ma contengono solo
metadati. Tutti gli script tagliano a $t<2026$-$08$-$01$ **alla lettura**, prima di qualunque calcolo; non ho
guardato libri ordini né ticker correnti.

## 3. Direzioni considerate

| # | Direzione | Può arrivare a +1 %/giorno? | Eseguibile da te | Misurabile dal cloud in 5 ore | Esito |
|---|---|---|---|---|---|
| A | F1: long perpetual dopo funding estremo negativo, anche coperto | no: carry prezzato, tetto 0,14 %/giorno a costo zero (§2.3) | sì, su perpetual regolamentati | sì (fatto) | **scartata** |
| B | Funding dei perpetual sottili di Kraken, posizione passiva coperta sulla stessa moneta | al limite: 0,3–0,6 % attesi a leva prudente se l'esecuzione regge (§4.3) | Kraken sì (da confermare); copertura su Hyperliquid o OKX | sì: funding, indice, mark e stampe storiche pubblici | **scelta** |
| B′ | Come B ma da taker, anche sulle fasce liquide | no: la forchetta mangia il carry (§2.6) | sì | sì | sotto-caso di B, atteso negativo |
| C | Market making passivo senza valore equo esterno (C1) | negativo su SKLUSDT con fill pessimistico | Binance non più accessibile | no (dati di libro solo sul portatile) | scartata |
| D | C2: perpetual su azioni attorno al valore equo della borsa USA | non misurato | i perpetual su azioni ora esistono su OKX e Kraken regolamentati; quelli Binance, per cui il codice è scritto e i registratori registrano, no | no: servono libro e quotazioni USA registrati | **rinviata**, con un'azione per te (§8) |
| E | Segnali a brevissimo orizzonte su venue a commissione zero | il tetto non la esclude (a $c\to0$ basta $\rho\approx0{,}004$ al minuto), ma è la gara degli operatori veloci | solo DEX non regolamentati | solo per procura sui dati Binance | scartata per ora |
| F | Fattori trasversali su perpetual (momentum, reversal, carry in classifica), orari o giornalieri | no: Sharpe 1–2 (§1) | sì | sì | scartata per aritmetica |
| G | Arbitraggio di funding fra venue sulle monete liquide | no: il funding stesso è 0,02–0,04 %/giorno nella fascia $\ge10^6$ USD, i differenziali ancora meno | sì | sì | scartata: è B senza il motivo per cui B rende |
| H | Vendere allo scoperto lo spot quando il perpetual è a forte sconto (segnale del §2.3) | il segnale c'è ($-2$/$-3{,}6\,\%$ in 24 h), l'esecuzione no | prestito indisponibile in quegli stati | — | scartata |
| I | TradFi via Interactive Brokers (azioni, opzioni, futures) | nessun vantaggio identificato; undici backtest negativi | sì | parziale | scartata |
| J | Reader (notizie → rendimenti), Elfo | fuori scala rispetto al bersaglio; Elfo non va toccato | — | — | fuori perimetro |

## 4. La direzione scelta

### 4.1 Il meccanismo

Sui perpetual di Kraken (documentazione letta in riassunto: [specifiche MTF](https://support.mtf.kraken.com/hc/en-us/articles/25499987607837),
campi dell'elenco strumenti) il funding dell'ora è
$$f_h=\operatorname{clip}\Big(\frac{\bar p_h}{n},\ \pm f_{\max}\Big),\qquad n=8,\quad f_{\max}\in\{0{,}25\,\%,\,0{,}5\,\%\}\ \text{l'ora},$$
con $\bar p_h$ media pesata nel tempo, su 60 osservazioni al minuto, del premio fra l'*impact mid* del libro e
l'indice. In unità giornaliere: **funding al giorno $=3\times$ premio medio**. Controllo sui dati
(`outputs/kraken_formula_check.txt`: candele a 1 minuto di mark e indice, 1–14 giugno 2026, BOME, MON, GOAT): il
tasso con orario $T$ è spiegato dal premio medio dell'ora **precedente** $[T-1\,\mathrm h,T)$ con correlazione
$0{,}83$–$0{,}93$ e pendenza $0{,}105$–$0{,}125$ (attesa $1/8=0{,}125$); con l'ora stessa o con quella prima ancora la
correlazione scende a $0{,}4$–$0{,}57$. Il funding è quindi noto un'ora prima di essere pagato. Su Binance il premio di un perpetual
liquido è di pochi punti base; in un libro in cui la forchetta è larga $0{,}3$–$1\,\%$ il centro del libro può stare
a qualche decimo di punto dall'indice per giorni senza che nessuno abbia interesse a correggerlo, e la formula lo
moltiplica per tre ogni giorno. È quanto si vede nel §2.4: $\lvert f\rvert$ medio $0{,}6\,\%$ al giorno dove la
semi-forchetta misurata è $0{,}13$–$0{,}53\,\%$ (§2.6).

Chi paga: chi tiene la posizione dal lato "affollato" di quel contratto e non la chiude. Chi incassa: chi sta
dall'altro lato, cioè oggi soprattutto chi fa il prezzo. Un arbitraggista grande non entra: la capacità per simbolo è
di qualche migliaio di dollari. Per un conto da 1000 USDT è la taglia giusta.

### 4.2 Identità del risultato di un giro coperto

Posizione corta su Kraken quando il premio è positivo (speculare nell'altro verso), coperta lunga sulla stessa
moneta su una venue liquida $H$. Sia $F$ il prezzo esterno (indice), $q_{\rm in},q_{\rm out}$ i prezzi d'ingresso e
uscita su Kraken, $\phi_K,\phi_H$ i funding incassati e pagati, $\kappa$ commissioni e mezza forchetta della
copertura. Per unità di nozionale:
$$\Pi=\underbrace{\frac{q_{\rm in}-F_{\rm in}}{F_{\rm in}}}_{\text{margine all'ingresso}}
+\underbrace{\frac{F_{\rm out}-q_{\rm out}}{F_{\rm out}}}_{\text{margine all'uscita}}
+\underbrace{\textstyle\sum\phi_K-\sum\phi_H}_{\text{differenziale di funding}}-\kappa\;+\;\text{(errore di copertura)} .$$
Da *taker* i due margini sono negativi e valgono circa una forchetta intera: è il caso del §2.6. Da *maker* sono
positivi al fill, e ciò che decide è la **selezione avversa misurata contro $F$**: quanto $F$ si è già mosso, o si
muove subito dopo, nel verso che danneggia chi è stato eseguito. È la stessa grandezza che ha chiuso C1 (markout di
$-3{,}5$/$-5$ punti base contro una forchetta che valeva quanto la commissione); la differenza è che qui la forchetta
è 10–50 volte la commissione e il funding si aggiunge al margine. Lo schema è quello di C2 (quotare attorno a un
valore equo esterno), con la venue liquida della stessa moneta al posto della borsa USA.

### 4.3 Aritmetica verso l'1 % (ipotesi, non risultati)

Per un giro di $\tau$ giorni: reddito al giorno per unità di nozionale $c=(e+\bar d\,\tau-\kappa)/\tau$, con $e$ =
margine netto di selezione avversa sui due lati, $\bar d$ = differenziale medio, $\kappa$ = commissioni e copertura.
Con i valori misurati ($\bar d\,\tau\approx0{,}5$–$0{,}9\,\%$ su $\tau=3$: dalla mediana dell'insieme alle monete
più sottili) e $\kappa\approx0{,}15\,\%$ ($2\times0{,}02$ maker Kraken, $2\times0{,}045$ taker Hyperliquid, qualche punto
base di forchetta):

| margine netto $e$ | $c$ al giorno | $G$ per l'1 % | leva per gamba $\ell=2G$ | a $\ell=5$ ($G=2{,}5$) |
|---|---|---|---|---|
| 0 (il maker pareggia, resta il funding) | 0,12–0,25 % | 4–8,6 | 8–17 | 0,3–0,6 % |
| +0,2 % | 0,18–0,32 % | 3,2–5,5 | 6–11 | 0,5–0,8 % |
| −0,3 % (selezione avversa forte) | 0,02–0,15 % | > 6,7 | > 13 | 0,0–0,4 % |
| −0,75 % (come il taker) | ≤ 0 | — | — | ≤ 0 |

Con la leva al dettaglio di oggi ($\ell\le10$ sugli alt, margine iniziale 10 %) l'1 % è aritmeticamente
raggiungibile solo nel caso favorevole e con una leva a cui un movimento avverso del 9 % su una gamba, senza
ribilanciamento fra venue, porta alla liquidazione. A $\ell=5$ l'ordine di grandezza è mezzo punto. Se ESMA
impone il 2:1 ($G=1$) il tetto scende a $c$ stesso.

### 4.4 Perché potrebbe essere un miraggio

1. **Selezione avversa e arbitraggio sulle quotazioni ferme.** I taker di un libro sottile sono in parte
   arbitraggisti che colpiscono le quotazioni rimaste indietro quando il prezzo globale si muove. Quotando più
   stretto del market maker esistente si diventa il primo bersaglio, anche per movimenti che contro la sua forchetta
   larga non convenivano e che quindi **nelle stampe storiche non ci sono**. Il replay deve aggiungerli (§5, regola
   dell'arbitraggista fantasma).
2. **Il nostro ordine sposta il premio.** L'*impact mid* si calcola sul libro: un ordine passivo dentro la forchetta
   riduce il premio che si vuole incassare finché resta esposto.
3. **Uscita.** Il funding cambia segno (il 28 % delle operazioni del §2.5 incassa un differenziale negativo); uscire passivamente
   richiede tempo, uscire da taker costa una forchetta.
4. **Due venue.** Margini separati, trasferimenti lenti, liquidazione di una gamba mentre l'altra guadagna.
5. **Regole.** Kraken può cambiare coefficiente, tetti o market maker; ESMA può imporre il 2:1; Hyperliquid non è
   regolamentata e la copertura lì è una tua decisione, non una mia raccomandazione. Alternativa regolamentata: gli
   X-Perps di OKX (storia da aprile 2026, liquidità non misurata).
6. **Storia corta.** 262 giorni, una sola fase di mercato; l'endpoint del funding conserva circa un anno.

## 5. Piano per la sessione successiva

**Domanda.** Un operatore che quota passivamente sui perpetual sottili di Kraken dal lato che incassa il funding e si
copre sulla stessa moneta, nel caso pessimistico, quanto guadagna al giorno sul capitale?

**Dati** (tutti pubblici, tutti con taglio $t<2026$-$08$-$01$ applicato alla lettura; finestra $2025$-$11$-$11\to
2026$-$07$-$31$): elenco strumenti, funding orario, candele 1 m di indice (`spot`) e mark, candele 1 h e 1 d degli
scambi, stampe (`executions`) di Kraken Futures per l'universo candidato; funding orario e premio di Hyperliquid per
le stesse monete; facoltativo, candele di mark e indice degli X-Perps di OKX da aprile 2026. Poiché Kraken conserva
solo un anno di funding, i dati grezzi vanno congelati in un dataset `thinbook_v1/` (stesso schema di `explore_v1`:
parquet, `MANIFEST.json` con sha256, mai sovrascritto) nel repository `quantdesk-data`. Un seme è già congelato da
questa sessione: `thinbook_seed_v0/` (funding orario Kraken di 183 perpetual e funding Hyperliquid di 32 monete,
$t<2026$-$08$-$01$, 21 MB, con manifest), sul ramo `claude/research-direction-choice-tjyiy3` di `quantdesk-data`.

**Ordine del lavoro e cancelli.**

| Fase | Tempo | Che cosa | Cancello (abbandono se fallisce) |
|---|---|---|---|
| 0 | 0:00–0:20 | Ambiente, lettura di questo documento, pre-registrazione: universo, regole, parametri e cancelli scritti nel registro **prima** di scaricare le stampe | — |
| 1 | 0:20–1:30 | Strato dati (delegato): scaricatori Kraken e Hyperliquid, taglio alla lettura, cache, manifest; intanto Fable scrive la matematica pura (identità del §4.2, regola di fill, margini) | integrità: nessuna riga $\ge$ 2026-08-01 negli array (test) |
| 2 | 1:30–2:15 | Mappa del carry su tutto l'universo: differenziale, persistenza, gamba di prezzo fra venue (mark Kraken contro indice più premio Hyperliquid), regola d'ingresso e d'uscita | **G1**: differenziale per giorno in posizione, al netto del solo costo di giro passivo ($0{,}15\,\%$), $<0{,}10\,\%$ sull'intero universo (oggi, su 32 monete: $0{,}17\,\%$; a costo $0{,}4\,\%$ sarebbe $0{,}09\,\%$, ed è il motivo per cui la versione taker è già esclusa), oppure meno di 10 monete con almeno 20 segnali |
| 3 | 2:15–3:30 | Replay dell'esecuzione sulle stampe reali: quotazioni passive ancorate all'indice del minuto precedente; fill solo per il volume stampato **strettamente oltre** il nostro prezzo; arbitraggista fantasma; copertura al prezzo peggiore del minuto più commissione e mezza forchetta; funding di entrambe le gambe; uscita passiva con ripiego da taker a scadenza | **G2**: netto medio per giro $\le0$, o limite inferiore al 90 % (bootstrap a blocchi di 7 giorni) $\le0$, o probabilità di fill entro 12 ore $<50\,\%$ per ordini da 100–250 USD |
| 4 | 3:30–4:15 | Portafoglio: NAV giornaliero su 1000 USDT, due conti, leva per gamba $\ell\in\{2,3,5\}$, margini e liquidazioni simulati, trasferimenti fra venue con ritardo di 24 ore; confronto con buy-and-hold equipesato delle stesse monete e con la cassa; errore standard di Newey–West, MDE, drawdown | **G3**: netto $<0{,}10\,\%$ al giorno a $\ell=5$, o una liquidazione simulata a $\ell\le3$ |
| 5 | 4:15–4:45 | Audit indipendente (Opus) e correzioni; sensibilità: latenza raddoppiata, soglia dell'arbitraggista dimezzata, forchetta della copertura raddoppiata, solo simboli con `europa` | il risultato deve reggere il segno in tutte le sensibilità |
| 6 | 4:45–5:00 | Rapporto, PR in bozza; se G1–G3 passano, **bozza** di protocollo per la verifica finale sui dati dal 2026-08-01 (un solo colpo, registrato, mai eseguita in quella sessione) | — |

**Esiti dichiarati in anticipo.** Netto $\ge1\,\%$ al giorno a $\ell\le5$ senza liquidazioni: bersaglio raggiunto in
esplorazione, si congela il protocollo. Fra $0{,}1$ e $1\,\%$: risultato parziale, riportato come tale ("edge $=X\pm$
errore"), con la leva che servirebbe e il suo rischio. Sotto $0{,}1\,\%$ o un cancello fallito: direzione chiusa, e
il rapporto dice quale termine dell'identità del §4.2 l'ha chiusa. Nessuna soglia viene spostata dopo aver visto i
numeri; ogni configurazione valutata è una riga del registro.

**Deleghe.** *Sonnet* (lavoro meccanico, in parallelo dall'inizio): i due scaricatori con paginazione, ripresa e
taglio alla lettura; i parser delle stampe; i test di contabilità e di assenza di look-ahead; l'esportazione di
`thinbook_v1`. *Opus* (una volta, alla fase 5): audit avversario di tre cose soltanto, cioè look-ahead (ogni
decisione usa solo dati con orario precedente), contabilità (l'identità del §4.2 torna al centesimo su un giro
costruito a mano) e pessimismo (dove il replay è più generoso della realtà). *Fable*: pre-registrazione, matematica,
regole del replay, lettura dei risultati, rapporto.

## 6. Prompt per la sessione successiva

```text
Modello: Fable 5.2, effort Extra. Sessione su `alle235711/stochastic-manifold-engine`, con anche
`alle235711/quantdesk-data`. Ramo `research/thinbook` da `main` (se la PR "direction" non è ancora
unita, parti da `research/direction`). Limite: circa 5 ore. Sonnet e Opus disponibili come subagenti.

# Funding da libro sottile: misura nel caso pessimistico

## Obiettivo generale (invariato)
+1 % al giorno netto su 1000 USDT, nel caso pessimistico (costi reali, nessun look-ahead), rispetto
al buy-and-hold delle stesse monete nello stesso periodo. Non esiste una soglia di successo da
raggiungere a ogni costo: "edge = X ± errore" e "direzione chiusa" sono risultati validi.

## Leggi prima (fonti, non riassunti)
1. docs/research/DIRECTION.md, tutto: perché questa direzione, i numeri già misurati (§2.3–2.6),
   l'identità del §4.2, i motivi per cui può essere un miraggio (§4.4), il piano e i cancelli (§5).
2. docs/research/direction/: script, uscite e registro delle verifiche rapide.
3. docs/crypto/CRYPTO_PLAN.md §3 (regola di fill NON negoziabile) e §9; docs/crypto/C1_THEORY.md
   e C2_THEORY.md per identità del P&L, markout e valore equo esterno; CLAUDE.md per i confini
   dei pacchetti.

## Domanda
Un operatore che quota passivamente sui perpetual sottili di Kraken Futures dal lato che incassa
il funding, e si copre sulla stessa moneta su una venue liquida, quanto guadagna al giorno sul
capitale, al netto di tutto, nel caso pessimistico?

## Ipotesi da mettere alla prova (ognuna può chiudere la direzione)
H1. Il differenziale di funding Kraken − venue liquida è grande, persistente e specifico di Kraken
    su tutto l'universo, non solo sulle 32 monete già guardate.
H2. La gamba di prezzo fra le due venue (variazione della base nel periodo di detenzione) non
    compensa il differenziale.
H3. Un ordine passivo da 100–250 USD dentro la forchetta viene eseguito in tempi utili da stampe
    reali, e il suo margine contro il prezzo esterno, al netto della selezione avversa, non è
    abbastanza negativo da mangiare il funding.
H4. A leva per gamba <= 5 il portafoglio non subisce liquidazioni simulate.

## Dati (tutti pubblici; nessuna chiave; nessun ordine)
Finestra di esplorazione: 2025-11-11 <= t < 2026-08-01. I dati dal 2026-08-01 sono riservati alla
verifica finale: MAI letti. Attenzione: gli endpoint qui sotto non hanno un filtro di data
affidabile e restituiscono anche righe recenti. Il taglio va applicato ALLA LETTURA, nel parser,
prima che una riga entri in un array, con un test che lo dimostra; non stampare mai righe grezze.
Riusa crypto/holdout.py (HoldoutViolation non va mai catturata).
- Kraken Futures (host futures.kraken.com, solo GET):
  /derivatives/api/v3/instruments (metadati; solo strumenti vivi);
  /derivatives/api/v4/historicalfundingrates?symbol=PF_XXXUSD (circa le ultime 8800 ore, orario);
  /api/charts/v1/{trade|mark|spot}/{symbol}/{1m|1h|1d}?from=<s>&to=<s> (2000 candele per chiamata,
  campo more_candles; `spot` è l'indice);
  /api/history/v3/market/{symbol}/executions?since=<ms>&before=<ms>&sort=asc (+ continuation_token):
  ogni stampa con price, quantity, markPrice, usdValue, e per makerOrder/takerOrder direction,
  quantity, limitPrice, orderType, timestamp.
- Hyperliquid (host api.hyperliquid.xyz, endpoint /info, che è in sola lettura ma usa POST):
  {"type":"fundingHistory","coin","startTime","endTime"} (500 righe per chiamata, circa 25 chiamate
  al minuto; ogni riga porta fundingRate e premium), {"type":"meta"}. Le candele (candleSnapshot)
  coprono solo le ultime 5000 barre per intervallo: non contarci per la finestra.
- Facoltativo: OKX /api/v5/public/instruments?instType=FUTURES (ruleType xperp) e le candele
  storiche di mark e indice, da aprile 2026, come copertura regolamentata alternativa.
- Non usare libri ordini o ticker correnti (sono dati del periodo riservato).
- explore_v1 si legge solo con research.datakit.loader e qui non serve.
Congela i dati grezzi in un dataset `thinbook_v1/` nel repo quantdesk-data (parquet zstd,
MANIFEST.json con sha256, righe, primo e ultimo timestamp; mai sovrascrivere; file < 90 MB): Kraken
conserva solo un anno di funding e tra poco la finestra non sarà più scaricabile. Un seme esiste
già: `thinbook_seed_v0/` sul ramo `claude/research-direction-choice-tjyiy3` di quantdesk-data
(funding orario Kraken di 183 perpetual dal 2025-11-11 e funding Hyperliquid di 32 monete): usalo
per le ore che l'endpoint Kraken non restituisce più, verificando gli sha256 del manifest.
Fatti già misurati che puoi usare senza rifarli (DIRECTION.md §4.1): il tasso Kraken con orario T
è il premio medio dell'ora [T-1h, T) diviso 8; il campo `tradfi` non marca i perpetual su azioni
tokenizzate (simboli che finiscono in X), che vanno esclusi a mano.

## Codice
Pacchetto backend/crypto/thinbook/ con gli stessi confini di crypto/f1 (dati pubblici, nessun
import da agent/, services/, execution/, reader/, models/ salvo models.market_making; moduli puri
separati dall'I/O; CLI `python -m crypto.thinbook fetch|map|replay|portfolio|all`). Il test
tests/test_crypto_no_orders.py vieta i verbi HTTP di scrittura: l'unica eccezione ammessa è una
funzione che fa POST a https://api.hyperliquid.xyz/info con `type` in una lista bianca di sola
lettura, fissata nel test come l'eccezione Alpaca. Nessuna stringa di ordine, conto o chiave.
Ogni stadio aggiunge una riga a research/registry.py (label exploratory).

## Regole del replay (pessimistiche; scrivile nel registro PRIMA di scaricare le stampe)
- Universo: perpetual Kraken su cripto (esclusi azioni tokenizzate, indici, materie prime, valute e
  stablecoin), con `europa` fra platformsPermitted, controvalore mediano fra 1e4 e 1e6 USD al giorno
  nella finestra, quotati anche sulla venue di copertura.
- Decisioni causali: a ogni minuto si usano solo candele chiuse; il tasso con orario T si conosce
  in T. Che sia addebitato sull'ora che comincia in T (assunzione di DIRECTION.md) o su quella che
  finisce in T non è verificato: cercalo nella documentazione e riporta la sensibilità a uno
  spostamento di un'ora.
- Quotazione: un solo ordine passivo per simbolo, dal lato che incassa il funding atteso, a
  indice(minuto precedente) × (1 ± delta); delta da una griglia corta dichiarata prima (per esempio
  0,05 %, 0,10 %, 0,20 %); taglia 100 o 250 USD.
- Fill (regola del progetto, variante volume): l'ordine è eseguito solo per il volume delle stampe
  reali con prezzo STRETTAMENTE oltre il nostro (taker buy a prezzo > nostra lettera; taker sell a
  prezzo < nostro denaro), dopo che l'ordine è attivo da almeno L secondi (L = 5, sensibilità 30).
  Mai al tocco. Variante "ordine intero" solo come sensibilità etichettata.
- Arbitraggista fantasma: se in un minuto l'estremo dell'indice supera la nostra quotazione di più
  della commissione taker (0,05 %) + 0,05 %, siamo eseguiti per intero al nostro prezzo fermo, anche
  senza stampa. Sensibilità: soglia dimezzata.
- Copertura: al fill, sulla venue liquida, al prezzo PEGGIORE dell'indice in quel minuto corretto
  per il premio orario della venue, più commissione taker 0,045 % e mezza forchetta 0,05 %
  (sensibilità 0,10 %).
- Funding: tasso orario relativo di Kraken sul nozionale Kraken, tasso orario Hyperliquid sul
  nozionale di copertura, con i segni giusti (funding positivo: i long pagano).
- Commissioni Kraken: maker 0,02 %, taker 0,05 %.
- Uscita: quando il funding medio delle ultime 24 ore nel nostro verso scende sotto una soglia
  dichiarata prima, o dopo una durata massima; uscita passiva con la stessa regola di fill; se non
  eseguita entro 12 ore, uscita da taker al prezzo dell'ultima stampa dal lato opposto peggiorato
  del quantile 75 % della distanza taker–mark del simbolo.
- Portafoglio: 1000 USDT, metà per venue, leva per gamba 2, 3, 5; margini iniziale e di mantenimento
  dall'elenco strumenti (retailMarginLevels); liquidazione simulata se il margine non basta;
  trasferimenti fra venue con ritardo di 24 ore; NAV a mezzanotte UTC.
- Metriche: netto % al giorno sul capitale, errore standard di Newey–West, MDE, drawdown massimo,
  quota di giorni investiti, scomposizione nei termini dell'identità del §4.2 (margine all'ingresso,
  margine all'uscita, differenziale di funding, costi, errore di copertura), confronto con il
  buy-and-hold equipesato delle stesse monete e con la cassa. Intervalli: bootstrap a blocchi di
  7 giorni, seme fisso.

## Ordine e cancelli (dal §5 di DIRECTION.md; non spostarli dopo aver visto i numeri)
Fase 0 pre-registrazione; fase 1 dati; fase 2 mappa del carry (G1); fase 3 replay dell'esecuzione
(G2); fase 4 portafoglio (G3); fase 5 audit e sensibilità; fase 6 rapporto. Se un cancello fallisce,
fermati lì: scrivi quale termine dell'identità ha chiuso la direzione e consegna. Non cercare
varianti per salvarla; una variante nuova è una prova nuova e va dichiarata come tale.

## Deleghe
- Sonnet, dall'inizio e in parallelo: scaricatori Kraken e Hyperliquid (paginazione, ripresa,
  taglio alla lettura, cache), parser delle stampe, export `thinbook_v1`, test di contabilità e di
  assenza di look-ahead (dati sintetici con verità nota: un giro costruito a mano deve tornare al
  centesimo).
- Opus, una volta, a codice fermo: audit avversario di look-ahead, contabilità e pessimismo (dove
  il replay è più generoso della realtà). Correggi ciò che trova prima di leggere i risultati finali.
- Tu: pre-registrazione, matematica, regole, lettura dei risultati, rapporto.

## Vincoli
Nessun ordine reale, nessuna chiave, nessun endpoint di conto. Non toccare backend/agent/ né i
protocolli congelati. Dati reali per ogni evidenza di mercato; i dati sintetici servono solo a
verificare il codice. Nessuna lettura dal 2026-08-01. La verifica finale su quei dati NON si fa in
questa sessione: al più se ne scrive la bozza di protocollo.

## Consegna
docs/crypto/THINBOOK.md (metodo, regole, risultati con intervalli, scomposizione, sensibilità,
cosa non è verificato, esito di ogni cancello), codice e test, dataset `thinbook_v1` su
quantdesk-data, aggiornamento di CLAUDE.md, commit, push, PR in bozza. Report finale breve in
italiano: il numero (netto % al giorno, con errore), quale cancello ha deciso, e che cosa faresti
dopo.
```

## 7. Che cosa non è verificato

- Gli accessi del §2.1 vengono da fonti secondarie; nessuna è stata verificata sul tuo conto né sui testi ufficiali
  (ESMA, termini di Kraken, OKX, Hyperliquid). La legalità e la fiscalità dell'uso di ciascuna venue non sono state
  valutate.
- La formula del funding di Kraken è letta in riassunto dalla documentazione MTF e dai campi dell'elenco strumenti;
  la relazione "funding al giorno $=3\times$ premio" è ricontrollata sui dati solo per 3 simboli e 14 giorni (§4.1).
  Il tasso con orario $T$ nasce dal premio dell'ora precedente; che sia *addebitato* sull'ora che comincia in $T$
  (come ho assunto) e non su quella che finisce in $T$ non è verificato.
- Q3 non contiene prezzi: la variazione della base fra venue nel periodo di detenzione non è misurata. I costi sono
  parametri.
- Q4 misura la distanza dal **mark**, non dall'indice, su 8 simboli e 14 giorni; il markout a un'ora dei maker
  esistenti mescola informazione e impatto locale.
- Le fasce di liquidità usano il volume delle candele giornaliere moltiplicato per la chiusura; il confronto con il
  controvalore delle stampe mostra differenze fino a un fattore 2–3 (mediana contro media, finestre diverse).
- L'elenco strumenti contiene solo i perpetual vivi oggi: quelli ritirati da Kraken nella finestra mancano
  (sopravvivenza).
- Le probabilità del §0 sono giudizi soggettivi.
- Q1 non è l'esecuzione formale di S1–S5 della frontiera; le previsioni P2–P5 restano non verificate.

## 8. Azioni per te, fuori dalle sessioni

1. **Verifica gli accessi sul tuo conto**: stato di Binance; idoneità ai derivati su Kraken Pro (questionario,
   elenco dei contratti visibili, leva offerta); eventualmente OKX SEE.
2. **I registratori sul portatile registrano venue su cui, a quanto risulta, non puoi più operare.** Se la notizia su
   Binance è confermata, conviene ripuntarli: funding e ticker di Kraken Futures (l'API conserva un anno) e libri
   ordini dei perpetual sottili; e, per C2, i perpetual su azioni di OKX e Kraken insieme alle quotazioni Alpaca.
   Tutto ciò che si registra ora appartiene comunque al periodo riservato alla verifica finale.
3. Decidi tu se la copertura su una venue non regolamentata è accettabile; in caso contrario la sessione successiva
   valuta soltanto la copertura su X-Perps OKX, con quattro mesi di storia.

## Appendice — riprodurre le verifiche

```bash
cd backend
DATAKIT_ROOT=/percorso/quantdesk-data/explore_v1 ../venv/bin/python ../docs/research/direction/quickcheck_f1_binance.py
```

Gli script di `docs/research/direction/scripts/` scaricano funding, candele giornaliere e stampe di Kraken e il
funding di Hyperliquid in una cartella di lavoro e stampano le tabelle di `outputs/`; `quickcheck_funding_diff.py`
legge quelle cartelle. Ambiente usato: Python 3.13, numpy 2.4.4, pandas 3.0.3, pyarrow 26.0.1, scipy, httpx 0.28.1.
