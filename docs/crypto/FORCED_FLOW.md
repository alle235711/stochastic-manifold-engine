# Crolli da liquidazione: conferma su dati nuovi ed esecuzione pessimistica su Kraken

Data: 2026-11-14. Ramo `research/forced-flow`. Studio di sola simulazione e misura su dati pubblici: nessun ordine,
nessuna chiave, nessun endpoint di conto. Codice `backend/crypto/forcedflow/`, regole congelate
`backend/crypto/forcedflow/rules.py`, registro `docs/crypto/forcedflow/registry_forcedflow.jsonl` (catena di hash),
uscite `docs/crypto/forcedflow/results/`. Viene da `docs/research/DIRECTION_2.md` §4.4 e §6.

<!-- RESULTS_SUMMARY -->

## 1. Domanda e regola

**Domanda.** Dopo un crollo da liquidazione su un perpetual liquido, un taker che compra su Kraken Futures e rivende
dopo un orizzonte fisso guadagna, al netto di tutto e nel caso pessimistico? Quanto al giorno su 1000 USDT?

**Regola R★** (la cella del §4.4 di DIRECTION_2, nessun parametro nuovo). Barre di 5 minuti etichettate dalla
chiusura $T$; $C_T$ chiusura Binance USDⓈ-M; $\hat\sigma_T$ deviazione dei rendimenti logaritmici a 5 minuti sulle
288 barre **precedenti** ($\ge250$ valide). Evento al simbolo $s$ e all'istante $T$ se

$$r^{(15)}_T=\ln\frac{C_T}{C_{T-15\,\mathrm{min}}}\le-4\,\%,\qquad \frac{r^{(15)}_T}{\hat\sigma_T\sqrt3}\le-4,\qquad z^{(15)}_{OI,T}\le-2,$$

con $\Delta OI^{(15)}_T=OI_T/OI_{T-15\,\mathrm{min}}-1$ (open interest in monete, riga `metrics` con
`create_time` $=T$) standardizzato con la deviazione dei $\Delta OI$ a 5 minuti delle 288 barre precedenti per
$\sqrt3$. Declustering esattamente come `events_for_symbol` della V1 ($w=3$, $Z=4$): i candidati sono tutte le barre
con $\lvert z^{(15)}\rvert\ge4$ di entrambi i segni; un candidato a meno di 12 barre dal precedente candidato tenuto è
scartato; solo dopo si applicano segno, ampiezza e open interest. Una conseguenza da tenere a mente: in una cascata
che si sviluppa su più barre il candidato tenuto è la **prima** barra che supera $4\sigma$, e se quella non ha ancora
$r^{(15)}\le-4\,\%$ la cascata non è un evento (è la regola della V1, pre-registrata così).

**Cascata** = tutti i simboli che scattano allo stesso $T$, peso uguale; la statistica è la media per
**barra-evento**. Cella primaria: entrata $d=1$ barra dopo $T$, uscita dopo $h=48$ barre (4 ore); secondarie
$d=0$, $h=12$. Rendimento $R=C_{T+(d+h)}/C_{T+d}-1$ (lungo, lordo).

**Universo** primario: i 40 perpetual della V1 (`rules.PRIMARY_UNIVERSE`), tutti con un `PF_<BASE>USD` su Kraken
quotato prima del 2025-01-01. Secondario (riportato, mai nei cancelli): i perpetual USDT di `explore_v1/universe.csv`
con un perpetual cripto `PF_<BASE>USD` su Kraken, quotati da almeno 90 giorni, solo nella finestra 2025–26.

## 2. Finestre, copertura, pre-registrazione

| Uso | Binance (identificatore e prezzi) | Kraken (esecuzione) |
|---|---|---|
| ipotesi generata (mai prova qui) | 2022-01-01 → 2024-12-31 | — |
| **conferma** | 2021-06-01 → 2021-12-31 e 2025-01-01 → 2026-07-31 | 2025-01-01 → 2026-07-31 |
| verifica finale (mai letta) | dal 2026-08-01 | dal 2026-08-01 |

Il giorno che precede ogni finestra (2021-05-31, 2024-12-31) si legge solo come riscaldamento delle 288 barre; il
file mensile delle klines di dicembre 2024 è tagliato **nel parser** al solo 2024-12-31.

**Copertura, verificata prima di scaricare, solo dai nomi dei file dell'archivio.** I `metrics` a 5 minuti esistono dal
**2021-12-01** per 38 simboli su 40 (BTCUSDT dal 2020-09-01, ICPUSDT dal 2021-12-23); nessun giorno mancante nella
finestra 2025–26. La finestra 2021 è quindi, in pratica, BTC giugno–dicembre più 39 simboli nel solo dicembre 2021.
Regola scritta nella pre-registrazione **prima** di vedere un evento: nessun accorciamento o esclusione a mano; i
candidati senza $z_{OI}$ finito sono scartati e contati come nella V1; la sotto-condizione di C1 "media $\le0$ in una
finestra" vale solo per una finestra con almeno **30 barre-evento**, altrimenti la finestra entra solo nel test unito
ed è riportata da sola.

**Ordine temporale (dal registro e da git).** Riga 1 del registro (`crypto.forcedflow.preregistration`, hash
`974497a8…`) e commit `4ac0e2c` pubblicati **prima** di qualunque scarico delle finestre di conferma; codice delle
quattro fasi scritto e congelato, audit avversario, poi C1 una sola volta.

## 3. Dati

| Sorgente | Che cosa | Note |
|---|---|---|
| data.binance.vision `futures/um/daily/metrics` | open interest a 5 minuti (`sum_open_interest`, monete) | ogni zip verificato con il suo `.CHECKSUM`; taglio alla lettura nel parser con test a riga sentinella |
| data.binance.vision `futures/um/monthly/klines/<S>/5m` | prezzi | orari solo via `crypto.bulk.normalize_epoch_ms` |
| Kraken `charts/v1/{trade,mark}/<S>/1m` | candele 1 minuto (orario = apertura) attorno agli eventi, $[T-10\,\mathrm{min},T+255\,\mathrm{min})$ | |
| Kraken `history/v3/market/<S>/executions` | ogni stampa pubblica, solo in $[T-10,T+15]$, $[T+50,T+80]$, $[T+230,T+255]$ minuti | sottoinsiemi di $[T-10\,\mathrm{min},T+h+10\,\mathrm{min}]$ |
| Kraken `charts/v1/trade/<S>/1d` | candele giornaliere per il buy-and-hold | |
| Kraken `derivatives/api/v4/historicalfundingrates` | funding orario | **la storia pubblica comincia il 2025-11-11 23:00 UTC**: prima di quella data le ore valgono 0 per regola e sono contate (§7) |
| Kraken `derivatives/api/v3/instruments` | `retailMarginLevels`, date di apertura (metadati del 2026-11-14) | |

Controllo dell'etichetta di `liquidation-volume` su 5 giorni a caso (seme 20261114, simbolo estratto PF_ALGOUSD):
1440 secchielli su 1440 coincidono con l'etichetta all'**apertura**, 12 su 12 fra i non nulli; con l'etichetta alla
chiusura 0 su 12. La convenzione di DIRECTION_2 §4.2 è confermata.

<!-- RESULTS -->
