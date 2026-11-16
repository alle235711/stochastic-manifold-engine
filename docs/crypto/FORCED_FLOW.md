# Crolli da liquidazione: conferma su dati nuovi ed esecuzione pessimistica su Kraken

Data: 2026-11-14. Ramo `research/forced-flow`. Studio di sola simulazione e misura su dati pubblici: nessun ordine,
nessuna chiave, nessun endpoint di conto. Codice `backend/crypto/forcedflow/`, regole congelate
`backend/crypto/forcedflow/rules.py`, registro `docs/crypto/forcedflow/registry_forcedflow.jsonl` (catena di hash),
uscite `docs/crypto/forcedflow/results/`. Viene da `docs/research/DIRECTION_2.md` §4.4 e §6.

## 0. Esito in breve

1. **C1 non conferma.** Sui dati di conferma mai guardati (Binance 2021-06 → 2021-12 e 2025-01 → 2026-07, universo
   primario, entrata 5 minuti dopo, uscita a 4 ore) il rientro medio per barra-evento è $-0{,}04\,\%$ (87 barre-evento
   in 76 giorni; errore standard $0{,}51\,\%$; intervallo bootstrap al 90 % $[-0{,}92;+0{,}79]\,\%$; $t=-0{,}09$),
   contro $+0{,}90\,\%$ in campione. **Falliscono tutte e quattro le condizioni del cancello** (media unita, limite
   inferiore al 95 %, finestra 2025–26 da sola, media senza i 5 giorni migliori: $-0{,}69\,\%$).
2. **Etichetta pre-registrata: "non confermato (potenza)"** perché l'MDE è $1{,}28\,\%$, più grande della stima in
   campione. Ma il dato dice di più di una semplice mancanza di potenza: la stima puntuale è zero e il valore in campione
   ($+0{,}90\,\%$) sta **sopra** il limite superiore unilaterale al 95 % ($+0{,}79\,\%$). La diagnosi *post hoc* di
   DIRECTION_2 §4.4 era, come temuto, il vincitore di una selezione.
3. **La direzione è chiusa al primo cancello** (regola dichiarata: nessuna variante). G1, G2, G3 **non sono stati
   valutati**; il codice c'è, è testato ed è passato per l'audit, e il 2025-10-10 da solo (una barra-evento:
   $-13\,\%$) non cambia il quadro (senza quel giorno $+0{,}11\,\%$, limite inferiore $-0{,}72\,\%$).
4. **Anche al limite superiore dell'intervallo la strada verso l'1 % al giorno è chiusa per aritmetica**: con
   $m=+0{,}79\,\%$, costo di giro $0{,}10\,\%$, $\sigma=4{,}7\,\%$ per barra e $\nu=0{,}13$ barre-evento al giorno (la
   frequenza osservata nel 2025–26, metà di quella in campione), la crescita a Kelly pieno è $0{,}14\,\%$ al giorno.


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
quattro fasi scritto e congelato; audit avversario; emendamento 1 (riga 2, commit `026c91c`); C1 una sola volta
(righe 3–4, alle 19:09 e 19:15 UTC).

## 3. Dati

| Sorgente | Che cosa | Note |
|---|---|---|
| data.binance.vision `futures/um/daily/metrics` | open interest a 5 minuti (`sum_open_interest`, monete) | ogni zip verificato con il suo `.CHECKSUM`; taglio alla lettura nel parser con test a riga sentinella |
| data.binance.vision `futures/um/monthly/klines/<S>/5m` | prezzi | orari solo via `crypto.bulk.normalize_epoch_ms` |
| Kraken `charts/v1/{trade,mark}/<S>/1m` | candele 1 minuto (orario = apertura) attorno agli eventi, $[T-10\,\mathrm{min},T+278\,\mathrm{min})$ (255 prima dell'emendamento 1) | congelate in `quantdesk-data/ffkraken_v1` (finestre originali) e `ffkraken_v2` (con l'emendamento) |
| Kraken `history/v3/market/<S>/executions` | ogni stampa pubblica, solo in $[T-10,T+15]$, $[T+50,T+98]$, $[T+230,T+278]$ minuti (80 e 255 prima dell'emendamento 1) | per il ripiego d'uscita di 30 minuti |
| Kraken `charts/v1/trade/<S>/1d` | candele giornaliere per il buy-and-hold | |
| Kraken `derivatives/api/v4/historicalfundingrates` | funding orario | **la storia pubblica comincia il 2025-11-11 23:00 UTC**: prima di quella data le ore valgono 0 per regola e sono contate (§7) |
| Kraken `derivatives/api/v3/instruments` | `retailMarginLevels`, date di apertura (metadati del 2026-11-14) | |

Controllo dell'etichetta di `liquidation-volume` su 5 giorni a caso (seme 20261114, simbolo estratto PF_ALGOUSD):
1440 secchielli su 1440 coincidono con l'etichetta all'**apertura**, 12 su 12 fra i non nulli; con l'etichetta alla
chiusura 0 su 12. La convenzione di DIRECTION_2 §4.2 è confermata.


## 4. Audit avversario ed emendamento 1 (prima di leggere C1)

Audit (Opus) a codice fermo, su dati sintetici e sulla sola parte dei dati reali **precedente** agli eventi; nessun
rendimento letto. Corretto tutto prima di C1 e registrato come riga 2 del registro (`crypto.forcedflow.amendment1`,
blocco `AMENDMENT_1` in `rules.py`; le regole della riga 1 sono invariate).

| # | Rilievo | Gravità | Correzione |
|---|---|---|---|
| 1 | Il "prezzo peggiore della finestra" considerava eseguibile un ingresso con **una sola stampa** di qualunque taglia e lato: su 35 delle 74 barre-evento del 2025–26 (solo monete sottili; TRB da sola 19 eventi) il 43 % delle finestre da 60 s non ha stampe e, fra le altre, il 36 % non ha acquisti taker: il "massimo" era un prezzo in denaro che un ordine a mercato non avrebbe ottenuto. È la stessa famiglia di errore dell'arbitraggista fantasma di THINBOOK §5.4 | bloccante per G2/G3 | ingresso eseguibile solo con **almeno N USD di acquisti taker** nella finestra (N = 333 nel cancello G2, 1000/2000/3000 riportati, G3 a $f$ usa N = $f\times1000$); uscita simmetrica con le vendite taker |
| 2 | Funding di Kraken pubblico solo dal 2025-11-11: 118 eventi su 206 avrebbero maturato 0 | da correggere | G2 riportato anche sui soli eventi dal 2025-11-12, e con il funding medio imputato agli altri se positivo |
| 3 | Le candele a 1 minuto di Kraken contengono segnaposto a volume zero piatti sulla chiusura precedente: il tetto di staleness di G1 non scattava mai, i marchi di G3 erano vecchi | da correggere | candele a volume zero scartate; `listed` dalla data d'apertura dello strumento |
| 4 | La regola d'uscita prevede un ripiego di 30 minuti, ma stampe e candele erano scaricate solo fino a $T+255$ min | da correggere | finestre estese a $T+278$ min (e $[T+50,T+98]$); `ffkraken_v2` |
| 5 | Ripiego "non eseguibile" non limitato nel tempo | nota | limitato a $[T_{dec},T_x+30\,\mathrm{min}]$ |
| 6 | C1 non era a prova di ripetizione (scrittura dei risultati prima della riga di registro; file degli eventi non fissato) | da correggere | sha256 di `events_primary.parquet` nella riga 2; riga `C1.start` scritta **prima** di calcolare un solo rendimento; `confirm` rifiuta altrimenti |
| 7 | La regola d'arresto valeva solo nel comando `all` | da correggere | `transfer`, `replay`, `portfolio` rifiutano se il cancello precedente non è passato |
| 8 | Mancavano l'etichetta "non confermato (potenza)" e il conteggio degli esiti NaN | da correggere | aggiunti |
| 9–12 | Sopravvivenza dell'universo (classifica 2022–2024 e lista Kraken di oggi: guarda avanti per il 2021); $d=0$ presume che l'OI di $T$ sia noto a $T+2$ s; G3 contabilizza il funding alla chiusura; margini del 2026 applicati al 2025 | note | dichiarate qui |

Verificati e trovati corretti dall'audit: riga 1 del registro identica a `preregistration()`; porto di R★ identico alla
V1 sul mese 2022-06 reale e su 40 semi sintetici con OI e prezzi mancanti (0 differenze); causalità dell'evento
($\sigma$ e deviazione dell'OI sulle barre prima di $T$, `create_time` esattamente sulla griglia a 5 minuti); taglio
nel parser (659 561 righe del mese di riscaldamento scartate, nulla dal 2026-08-01); paginazione delle stampe completa
(per minuto, quantità stampate = volume della candela su tutte le 39 monete); contabilità di G2 e G3 rifatta a mano
(un giro con funding notturno, una liquidazione a due monete con penale) identica al codice; statistica (bootstrap a
rapporto, quantili, MDE $=2{,}486\cdot$SE, giorni migliori per somma, Newey–West).

Il ricalcolo degli eventi dopo l'arrivo degli ultimi 2 file `metrics` ha dato lo stesso insieme (247 eventi-simbolo,
87 barre-evento): è quello fissato dall'emendamento.

## 5. C1 — conferma su Binance (un colpo, riga `crypto.forcedflow.C1`, label confirmatory)

*Eventi.* 247 eventi-simbolo, 87 barre-evento (2,84 monete per barra), nessun esito mancante. Finestra 2021: 13
barre-evento (24 dei 41 eventi-simbolo il 2021-12-04), **sotto la soglia di 30**: entra solo nel test unito. Finestra
2025–26: 74 barre-evento in 67 giorni, cioè **0,13 al giorno** contro 0,27 in campione. Candidati scartati per OI
mancante: 5046 (quasi tutti nel 2021 prima del 2021-12-01, come previsto dai nomi dei file).

*Cella primaria ($d=1$, $h=48$), percento del nozionale per barra-evento:*

| | barre | media | SE | IC 90 % (q05; q95) | senza i 5 giorni migliori |
|---|---|---|---|---|---|
| **unite** | 87 | **−0,04** | 0,51 | [−0,92; +0,79] | −0,69 |
| 2021 (non valutabile da sola) | 13 | −0,17 | — | [−1,85; +2,03] | — |
| 2025–26 | 74 | −0,02 | 0,57 | [−1,02; +0,89] | — |
| per anno: 2021 / 2025 / 2026 | 13 / 51 / 23 | −0,17 / −0,33 / +0,65 | | | |
| solo il 2025-10-10 | 1 | −12,98 | | | |
| senza il 2025-10-10 | 86 | +0,11 | | [−0,72; …] | |

MDE (unilaterale 5 %, potenza 80 %) $=1{,}28\,\%$; deviazione standard per barra $4{,}7\,\%$ (come in campione: la
dispersione è la stessa, la media no).

*Celle secondarie e universo largo (riportati, non decidono):*

| cella | media | IC 90 % |
|---|---|---|
| $d=0$, $h=48$ | +0,20 | [−0,65; +1,00] |
| $d=1$, $h=12$ | +0,07 | [−0,80; +0,85] |
| $d=0$, $h=12$ | +0,30 | [−0,50; +1,04] |
| universo largo, 2025–26, $d=1$, $h=48$ (114 simboli, 578 barre-evento in 319 giorni) | +0,21 | [−0,29; +0,68] |
| primario + largo, 2025–26 | +0,22 | [−0,24; +0,63] |

Nessuna cella esclude lo zero. L'universo largo, con sette volte più barre-evento, ha un IC stretto attorno a $+0{,}2\,\%$
**lordo**: è l'ordine di grandezza del costo di un giro da taker, ed è la stessa conclusione della V1 (K1) estesa ai
crolli grandi.

**Esito di C1: fallisce** (media $\le0$; limite inferiore al 95 % $\le0$; finestra 2025–26 $\le0$; senza i 5 giorni
migliori $\le0$). Etichetta pre-registrata: **non confermato (potenza)**, MDE $1{,}28\,\%$ > $0{,}90\,\%$. Lettura
onesta: la potenza era bassa (lo sapevamo: DIRECTION_2 §4.4 punto 3), ma l'effetto stimato in campione è comunque
fuori dall'intervallo di conferma.

## 6. Esito dei cancelli

| Cancello | Esito | Termine che decide |
|---|---|---|
| **C1** — conferma su Binance | **fallisce** | il rientro: media $-0{,}04\,\%$ per barra-evento, $[-0{,}92;+0{,}79]$ |
| G1 — trasferimento a Kraken | non valutato (regola d'arresto) | — |
| G2 — esecuzione sulle stampe | non valutato | — |
| G3 — portafoglio su 1000 USDT | non valutato | — |

**La direzione A′ è chiusa.** Il termine che la chiude è il primo dell'identità: il **rientro lordo dopo i crolli da
liquidazione non esiste in misura utilizzabile fuori dal campione che lo ha suggerito**. Le parti successive (costo
d'esecuzione nelle cascate, coda sinistra) non sono state misurate, e non serve: anche concedendo il limite superiore
dell'intervallo ($+0{,}79\,\%$) e un costo di giro di $0{,}10\,\%$, la crescita a Kelly pieno con $\nu=0{,}13$ al giorno
e $\sigma=4{,}7\,\%$ è $\nu(m-c)^2/(2\sigma^2)\approx0{,}14\,\%$ al giorno, con oscillazioni del capitale del 15 % per
cascata a $f^*\approx3$. Il numero netto **% al giorno su 1000 USDT** non è stato calcolato (G3 non raggiunto); la
miglior stima che i dati consentono è **zero**, con un tetto ottimistico di circa $0{,}1\,\%$ al giorno.

Nessuna bozza di protocollo per la verifica finale sui dati dal 2026-08-01: non c'è un risultato da confermare.

## 7. Che cosa non è verificato

- **Allineamento dell'OI di Binance a livello di secondi** (che la riga `create_time` $=T$ sia nota a $T$): non
  documentato; irrilevante per l'esito (anche $d=0$ non esclude lo zero).
- **Sopravvivenza e selezione dell'universo**: classifica sul volume 2022–2024 e lista Kraken di oggi; per il 2021 è
  informazione futura. Andrebbe nella direzione di gonfiare il risultato, che invece è nullo.
- **Finestra 2021 corta**: i `metrics` a 5 minuti esistono dal 2021-12-01 per 39 simboli su 40 (verificato dai nomi
  dei file prima di scaricare); la finestra contribuisce 13 barre-evento.
- **Funding di Kraken prima del 2025-11-11**: non pubblico; non usato (G2 non raggiunto).
- **Codice di G1–G3**: testato su dati sintetici e rivisto dall'audit, mai eseguito su dati reali; i suoi numeri non
  esistono.
- La letteratura citata in DIRECTION_2 (Grossman–Miller, Brunnermeier–Pedersen, …) non è stata riletta.

## 8. Che cosa farei dopo

1. **Non** cercare varianti di A′ (soglie, orizzonti, universo largo, entrata alla barra): l'universo largo dice già che
   il lordo medio è dell'ordine del costo, e ogni variante sarebbe una prova nuova con lo stesso problema di potenza.
2. La lezione si aggiunge a quella del §1.1 di DIRECTION_2: le diagnosi *post hoc* che isolano una coda (qui i crolli
   $\ge4\,\%$, il 42 % del totale da 5 giorni) vanno trattate come generatori d'ipotesi a valore atteso quasi nullo; la
   prossima direzione dovrebbe avere un meccanismo con lordo **atteso a priori** molto sopra i costi, misurabile con
   centinaia di eventi indipendenti nella finestra di conferma, non decine.
3. Fra le candidate già elencate in DIRECTION_2 §5, la D (perpetual su azioni fuori orario, convergenza certa alla
   riapertura) è l'unica con un meccanismo di prezzo non statistico; la sua storia è corta e va raccolta con i
   registratori dell'utente. La B (annunci di quotazione) ha dati abbondanti ma una gara di velocità persa in partenza.

## Appendice — riprodurre

```bash
cd backend
python -m crypto.forcedflow.binance download --universe primary     # ~25 mila zip, verificati con .CHECKSUM
python -m crypto.forcedflow.binance download --universe broad       # ~67 mila zip (solo 2025–26)
python -m crypto.forcedflow events --universe primary               # R★, nessun prezzo dopo T
python -m crypto.forcedflow events --universe broad
python -m crypto.forcedflow.kraken meta
python -m crypto.forcedflow.kraken events --events-csv data/crypto/forcedflow/events_2025.csv
python -m crypto.forcedflow.kraken labelcheck
python -m crypto.forcedflow confirm                                  # C1: un colpo; rifiuta se già nel registro
python -m research.registry verify ../docs/crypto/forcedflow/registry_forcedflow.jsonl
```

`transfer`, `replay [--sensitivities]`, `portfolio` rifiutano finché il cancello precedente non è passato nel registro.
Test: `python -m pytest tests/test_crypto_forcedflow_*.py tests/test_crypto_no_orders.py` (74, nessuna rete).

| Riga del registro | Studio | Che cosa |
|---|---|---|
| 1 | `crypto.forcedflow.preregistration` | R★, finestre, regola di copertura, cancelli, esecuzione, portafoglio (prima di ogni scarico) |
| 2 | `crypto.forcedflow.amendment1` | correzioni dell'audit e sha256 dell'insieme di eventi (prima di C1) |
| 3 | `crypto.forcedflow.C1.start` | inizio di C1, prima di calcolare un rendimento (confirmatory) |
| 4 | `crypto.forcedflow.C1` | risultato di C1 (confirmatory): fallisce |

