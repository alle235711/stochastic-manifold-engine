# Ricerca esplorativa ×2 all'anno: il corto sui perpetual appena quotati

Data: 2026-11-18. Ramo `research/explore-x2` (da `main`). Nessun ordine, nessuna chiave, nessun endpoint di conto;
nessun dato dal 2026-08-01 letto in alcuna forma; nessuna modifica a `backend/agent/`, ai pacchetti esistenti, ai
protocolli congelati, a `CLAUDE.md` o a `quantdesk-data`. Non ho letto il ramo `research/premia-x2` né `PREMIA_X2.md`.

Materiali. Codice `backend/research/listing_age/` (puro: `rules.py` = la pre-registrazione, `panel.py`, `book.py`,
`stats.py`; I/O: `data.py`, solo tramite `research.datakit.loader`; cancelli: `study.py`; CLI `__main__.py`). Test
`backend/tests/test_research_listing_age.py` (33, sintetici). Registro con catena di hash propria
`docs/research/explore_x2/registry_explore_x2.jsonl` (24 righe), risultati `docs/research/explore_x2/results/`,
diagnosi `docs/research/explore_x2/diagnostics_e1.py`, `diagnostic_listing_weighted.py`.

Etichette, come in `CEILING_THEORY.md` e `ADVANTAGES.md`: **DIMOSTRATO**, **DERIVATO FORMALMENTE**, **MISURATO** (numero
di questo studio, con il file), **POST HOC** (misura decisa dopo aver visto E1, dichiarata e registrata prima di
eseguirla, che non decide nulla), **CONGETTURA**.

## 0. Esito in breve

| Voce | Esito |
|---|---|
| Direzione | libro neutrale in dollari, **corto sui perpetual quotati da 1–90 giorni, lungo sui 50 affermati più liquidi**, ribilanciato ogni giorno, al netto del funding e dei costi da taker (`DIRECTION_2.md` §5, riga I: scartata per analogia, mai misurata) |
| Pre-registrazione | riga 1 del registro, commit `d1db34f` spinto **prima** di leggere un solo prezzo o funding |
| **E1, discovery 2020–2024** (cancello per leggere la validazione) | **fallisce**: netto $+0{,}020\,\%$ al giorno, errore standard NW $0{,}060\,\%$, $t=0{,}33$ (soglia $2{,}0$); IC bootstrap al 90 % $[-0{,}083;+0{,}120]\,\%$; Sharpe annuo $0{,}16$; drawdown massimo 71 % |
| Validazione 2025-01 → 2026-07 | **non letta** (regola dichiarata: E1 fallito ⇒ direzione chiusa) |
| ×2 all'anno ($0{,}19\,\%$ al giorno composto) | **non raggiunto in nessuna lettura**: crescita a leva 1 $-0{,}010\,\%$ al giorno; la leva di Kelly dal discovery è $0{,}25$ e dà $+0{,}003\,\%$; il buy-and-hold di BTC nello stesso periodo fa $+0{,}140\,\%$ |
| Audit | replica indipendente (codice separato, Sonnet): **identica alla 17ª cifra**; nessun bug che tocchi i numeri |
| Che cosa resta (POST HOC, non confermato) | l'eccesso medio **per quotazione** è $+12{,}5\,\%$ in ~3 mesi (mediana $+20{,}6\,\%$, 68 % positive, $t=2{,}4$ con grappoli per mese), ma ha code di squeeze fino a $-277\,\%$, si concentra nelle ondate di quotazioni e non diventa crescita: il libro pesato per quotazione fa $+0{,}034\,\%$ al giorno a leva 1 in campione |
| Premessa corretta | il funding **non** prezza la discesa: dopo la prima settimana paga i corti ($+0{,}046$…$+0{,}058\,\%$ al giorno in media; i corti pagano solo nel 13–15 % dei giorni) |
| Verdetto | **direzione chiusa**, sia come strada verso ×2 sia come edge confermabile con la regola dichiarata |

## 1. Scelta (scritta prima di leggere i dati, riportata com'era)

1. **Bersaglio.** ×2 all'anno è $\ln2/365=0{,}19\,\%$ al giorno composto: a Kelly pieno basta uno Sharpe annuo di
   $1{,}18$, con un'oscillazione giornaliera del 2–4 % uno Sharpe di 1,3–2. È cinque volte sotto l'1 % delle sessioni
   precedenti: la riga "fattori, Sharpe 1–2: scartati per aritmetica" (`DIRECTION.md` §3 F, `DIRECTION_2.md` §5 K) non
   vale più.
2. **Direzione.** Libro neutrale in dollari: **corto sui perpetual quotati da 1–90 giorni, lungo sui 50 perpetual
   affermati più liquidi**, ribilanciato ogni giorno, **al netto del funding pagato dai corti** e dei costi da taker.
3. **Perché questa.** `DIRECTION_2.md` §5 (riga I) l'ha scartata *per analogia* con F1 ("il funding molto negativo prezza
   la discesa"), senza misurarla. È una domanda precisa con un esito che decide in entrambi i versi: o il funding è il
   prezzo della discesa (lezione F1, netto zero), o la sovrapprezzatura alla quotazione supera il costo del corto.
4. **Meccanismo a priori.** Miller (1977): con vendita allo scoperto costosa il prezzo riflette i più ottimisti;
   alla quotazione domanda di lotteria, flottante basso, poi offerta (sblocchi, airdrop, inventario dei market maker).
5. **Non è una gara né un servizio venduto**: orizzonte di settimane, nessuna quotazione passiva, nessuna latenza;
   capacità piccola, adatta a 1000 USDT. Eseguibile su Hyperliquid (accettata) e, in parte, su Kraken Futures.
6. **Misurabile adesso** con `explore_v1` (651 perpetual, delistati compresi, funding incluso): esplorazione sul
   discovery 2020–2024, **una conferma** sulla validazione 2025-01 → 2026-01 tramite una prova congelata del registro.
7. **Rischi noti in partenza**: code (squeeze dei corti), funding dei corti, sopravvivenza (`explore_v1` scarta i
   perpetual vissuti meno di 6 mesi: prudenziale per l'ipotesi), e la mia conoscenza del 2025–26 dall'addestramento
   (la copertura toglie la direzione del mercato, non tutto).
8. **Indipendenza.** Non ho letto il ramo `research/premia-x2` né `PREMIA_X2.md`.

Perché non un premio canonico (trend, carry trasversale, momentum): `ADVANTAGES.md` §7 li classifica come premi
accessibili a tutti, e il nome della sessione parallela fa pensare che li stia misurando lei; una direzione diversa
aggiunge più informazione all'utente di una replica.

## 2. Che cosa c'era già, letto dalle fonti

| Fonte | Che cosa conta qui |
|---|---|
| `DIRECTION.md` §1, §2.3 | F1: il carry estremo è prezzato (pendenza $\approx-1$ fra funding e prezzo a 24 h); l'aritmetica dell'1 % esclude i fattori con Sharpe 1–2 |
| `DIRECTION_2.md` §5 | riga I, "corto sulle nuove quotazioni": scartata con l'argomento di F1, **senza misura** |
| `DIRECTION_3.md` §2 | sette verifiche nulle; KQ7: dopo il lancio di un nuovo perpetual (monete già con spot, 2020–23) $-0{,}32\,\%$ a 4 h e $-1{,}58\,\%$ a 24 h, non distinguibili da zero |
| `ADVANTAGES.md` §2, §7 | Prop. 1 (rendita = distanza dal concorrente marginale); unico rendimento costruibile: il carry su BTC/ETH, $\approx0{,}03\,\%$ al giorno a 2:1; orizzonte lungo "non misurato qui" |
| `DISCOVERY_FRONTIER.md` §6.1, §6.3–6.5 | potenza della validazione (577 giorni): 35 % a Sharpe vero 1, 60 % a 1,5, 81 % a 2; effetto di disegno degli eventi raggruppati; filtro adattato per effetti che vivono in parte del tempo |
| `FORCED_FLOW.md` §8, `ANNOUNCEMENTS.md` §7 | le diagnosi post hoc che isolano una coda valgono poco; circa venti decisioni a cancello nel programma prima di questa |
| `THINBOOK.md` §5.4 | il funding come prezzo di un costo (selezione avversa) |

Che cosa cambia ×2 rispetto all'1 %: la soglia di Sharpe scende da 2,7 a 1,18 a Kelly pieno (DERIVATO FORMALMENTE: $g^*=\tfrac12SR_d^2$,
$SR_d\ge\sqrt{2\ln2/365}=0{,}0616$). Fra i numeri del progetto nessuno arriva a 0,19 % netto: il carry è
$0{,}03\,\%$; gli annunci $0{,}25\,\%$ solo ai prezzi di Binance con entrata a 2–3 s, circa zero con la regola severa;
KQ5 ha Sharpe 1,6 solo a costo zero. Il buy-and-hold di BTC del discovery fa $0{,}14\,\%$ al giorno (×1,67 l'anno).

## 3. La regola pre-registrata

Tutta in `backend/research/listing_age/rules.py`; la sua configurazione ha l'hash della riga 1 del registro, e un
test (`test_research_listing_age.py`) fallisce se il file si allontana dalla riga 1.

| Voce | Regola |
|---|---|
| Dati | `explore_v1` (sha256 del MANIFEST `4acd0214…`, di `universe.csv` `27c415a4…`), solo tramite il caricatore; validazione solo con l'`entry_hash` di una riga congelata del registro, e ogni accesso annotato nello stesso registro |
| Quotazione $L_i$ | `first_ts` della serie oraria del perpetual in `universe.csv`; `first_ts` = 2020-01-01 00:00 ⇒ già esistente (BTC, ETH, BCH: mai "nuovi") |
| Decisione | ogni giorno alle 00:00 UTC ($t_d$); esecuzione al VWAP (`quote_volume / volume`) della barra oraria che apre a $t_d$; simbolo negoziabile solo se quella barra ha volume |
| Insieme corto | negoziabile, non già esistente, età $1\le(t_d-L_i)/\text{giorno}<90$ |
| Copertura | i 50 affermati (età $\ge180$ giorni o già esistenti) con il maggior controvalore nei 30 giorni prima di $t_d$, pesi uguali |
| Pesi | $S=\min(1,n_{\rm corti}/10)$ del NAV; ogni corto $-S/n_{\rm corti}$, ogni lungo $+S/n_{\rm cop}$; piatto se un insieme è vuoto |
| Funding | regolamenti in $(t_d,t_{d+1}]$ al prezzo di chiusura dell'ora (convenzione F1: escluso quello all'entrata, incluso quello all'uscita) |
| Costi | per lato: commissione 0,05 % (Kraken Futures taker; Hyperliquid 0,045 %) + mezza forchetta Abdi–Ranaldo dalle 24 barre precedenti, fra 2 bp e 2 %, 0,5 % se manca la stima; sul turnover effettivo (pesi trascinati → pesi obiettivo) |
| Uscita senza barra | al VWAP dell'ultima barra con volume del giorno (delisting), con costo |
| Finestre | E1: giorni dal 2020-01-02 al 2024-12-30 (1825); C1: dal 2025-01-01 al 2026-01-31 (396, insieme corto completo); coda 2026-02 → 07 solo descrittiva |
| Cancelli | **E1**: media $>0$ e $t_{\rm NW}\ge2{,}0$, altrimenti direzione chiusa e validazione mai letta; **C1** (un colpo): media $>0$ e $t_{\rm NW}\ge1{,}645$; **T1**: crescita a $\lambda^*=\mathrm{clip}(\tfrac12\mu/\sigma^2,0{,}25,3)$ fissata sul discovery $\ge\ln2/365$ |
| Secondarie (riportate, mai cancello) | età 1–30, 1–180, 7–90; copertura solo BTC, tutti gli affermati, nessuna; mezza forchetta fissa 5 bp |
| Potenza a priori di C1 | 27 % / 47 % / 67 % / 93 % per Sharpe veri 1 / 1,5 / 2 / 3 |
| Distorsioni dichiarate prima | sopravvivenza di `explore_v1` (≥ 4320 barre: esclusi 181 perpetual vissuti meno di 6 mesi), mia conoscenza del 2025–26, prezzi Binance al posto di Hyperliquid/Kraken, costi approssimati |

## 4. Sequenza nel registro

| Righe | Studio | Che cosa |
|---|---|---|
| 1 | `…prereg` | pre-registrazione; commit `d1db34f` spinto prima di ogni lettura |
| 2–9 | `…E1`, `…E1.secondary.*` | **prima esecuzione nulla**: un bug di unità (pandas 3 legge gli orari di `universe.csv` in microsecondi, il codice divideva come se fossero nanosecondi) ha selezionato 0 simboli e letto **0 righe** di prezzi e funding; numeri tutti zero |
| 10 | `…amendment.1` | annulla le righe 2–9, descrive il bug e la correzione; regola invariata |
| 11–18 | `…E1`, `…E1.secondary.*` | E1 valido, 391 simboli, 6 924 437 barre orarie e 990 080 regolamenti di funding |
| 19–24 | `…diagnostics.plan*`, `…diagnostics*` | tre piani di diagnosi post hoc, ciascuno scritto prima della sua esecuzione, e i risultati |

Il registro non contiene righe `C1.start` né accessi alla validazione: la finestra 2025-01 → 2026-07 resta intatta
per questo studio. Verifica: `python -m research.registry verify ../docs/research/explore_x2/registry_explore_x2.jsonl`.

## 5. E1: il risultato (MISURATO, `results/e1.json`)

**Libro primario, netto, per unità di NAV** (1825 giorni, 13 piatti):

| | valore |
|---|---|
| media giornaliera | $+0{,}0196\,\%$ (ES Newey–West $0{,}060\,\%$, $t=0{,}33$; MDE $0{,}15\,\%$) |
| IC bootstrap a blocchi al 90 % | $[-0{,}083;\,+0{,}120]\,\%$; quota di medie $\le0$: 37 % |
| Sharpe annuo | $0{,}16$ netto, $0{,}42$ lordo ($t$ lordo $0{,}88$) |
| deviazione giornaliera | $2{,}41\,\%$; giorno peggiore $-16{,}7\,\%$, migliore $+11{,}7\,\%$ |
| 5 giorni migliori | il 137 % del totale (senza di essi la media è $-0{,}007\,\%$) |
| crescita $E\ln(1+\lambda r)$ | $\lambda=0{,}25$ (la $\lambda^*$ di Kelly/2): $+0{,}003\,\%$ al giorno; $\lambda=1$: $-0{,}010\,\%$ (drawdown 71 %); $\lambda=2$: $-0{,}080\,\%$; $\lambda=3$: $-0{,}216\,\%$ |
| prova di stress (corti al massimo del giorno, lunghi al minimo) | giorno peggiore $-61\,\%$ del NAV, 1° percentile $-31\,\%$ |
| esposizione | in media 17,2 corti e 42,0 lunghi; turnover 15 % del NAV al giorno |

**Scomposizione per gamba** (media al giorno, percento del NAV): prezzo dei corti $-0{,}109$, funding incassato dai
corti $+0{,}033$, prezzo della copertura $+0{,}160$, funding pagato dalla copertura $-0{,}031$, costi $-0{,}033$. I
nuovi perpetual **salivano** in media, solo meno degli affermati: l'eccesso lordo di prezzo è $+0{,}05\,\%$ al giorno.

**Per anno** (netto, media al giorno): 2020 $+0{,}053\,\%$; 2021 $-0{,}034\,\%$; 2022 $-0{,}041\,\%$; 2023 $+0{,}062\,\%$;
2024 $+0{,}057\,\%$; nessun anno con $|t|>0{,}6$.

**Rispetto alla cassa e al buy-and-hold** (stessi giorni): cassa $0$; buy-and-hold equipesato della copertura: media
$+0{,}210\,\%$, crescita $+0{,}088\,\%$ al giorno; BTC: media $+0{,}202\,\%$, crescita $+0{,}140\,\%$; le stesse monete
che il libro vende, comprate: crescita $-0{,}039\,\%$. Regressione del libro sul buy-and-hold della copertura: $\beta=-0{,}03$,
$\alpha=+0{,}025\,\%$ al giorno ($t=0{,}42$). Il libro è neutrale, e neutrale è anche il risultato.

**Secondarie** (riportate; nessuna decide; netto):

| variante | media %/giorno | $t_{\rm NW}$ | Sharpe | crescita a $\lambda=1$ | drawdown |
|---|---|---|---|---|---|
| età 1–30 giorni | $+0{,}087$ | $1{,}55$ | $0{,}69$ | $+0{,}057$ | 40 % |
| età 1–180 (affermati ≥ 365) | $-0{,}020$ | $-0{,}32$ | $-0{,}16$ | $-0{,}046$ | 80 % |
| età 7–90 | $+0{,}001$ | $0{,}02$ | $0{,}01$ | $-0{,}025$ | 75 % |
| copertura solo BTC | $+0{,}031$ | $0{,}38$ | $0{,}16$ | $-0{,}035$ | 89 % |
| copertura con tutti gli affermati | $+0{,}037$ | $0{,}61$ | $0{,}29$ | $+0{,}008$ | 70 % |
| corto senza copertura | $-0{,}100$ | $-0{,}87$ | $-0{,}37$ | $-0{,}233$ | 99 % |
| mezza forchetta fissa 5 bp | $+0{,}037$ | $0{,}62$ | $0{,}30$ | $+0{,}008$ | 70 % |

La migliore (1–30 giorni, $t=1{,}55$) è una fra otto celle e nessuna regge una correzione; i costi non sono la causa
(con 5 bp fissi il netto sale a $+0{,}037\,\%$, sempre $t=0{,}6$).

**Cancello E1: fallisce** ($t=0{,}33<2{,}0$). Per la regola dichiarata la direzione è chiusa, C1 e T1 non sono
valutati e la validazione non è stata letta.

## 6. Audit e test

- **Replica indipendente** (Sonnet, codice proprio scritto dal testo di `rules.py`, senza importare il pacchetto; solo
  periodo discovery): media netta, media lorda, ogni gamba, numero medio di corti e di coperture **identici** a
  quelli registrati, fino all'ultima cifra stampata.
- **Lista di controllo** (stesso audit): nessun uso di barre successive a $t_d$ per decidere (l'unica è la barra
  d'esecuzione, per costruzione); unità degli orari corrette dopo l'emendamento 1; segno e calendario del funding
  corretti; età e delisting corretti (11 chiusure forzate su 31 363 giorni-posizione corti); nessun doppio conteggio.
  Due approssimazioni senza effetto: una posizione chiusa per mancanza di barra matura ancora il funding del giorno
  (57 giorni-posizione); il trascinamento dei pesi divide per $1+$lordo invece che per $1+$netto (≈ 3 bp/giorno di
  differenza sul peso, non sul rendimento). Due punti deboli di `study.run_c1` (catena del registro non verificata, un
  E1 annullato non escluso) sono **corretti** in questo ramo e coperti da due test.
- **Test**: 33 in `tests/test_research_listing_age.py` (fra cui: riga sentinella dal 2026-08-01 che fa sollevare
  `HoldoutViolation` attraverso il caricatore vero, mai catturata; invarianza al troncamento; convenzione del funding
  con orari sporchi al millisecondo; gambe che sommano al netto a $10^{-12}$; il pacchetto non apre parquet e non
  importa `agent`, `services`, `execution`, `reader`, `models` né librerie di rete; il pin della riga 1). Tutti
  passano. `tests/test_crypto_no_orders.py` passa. In `tests/test_datakit.py` fallisce, **già su `main`**,
  `test_loader_is_the_only_reader_of_the_dataset_in_the_backend` per `crypto/forcedflow` e `crypto/annreact` (non per
  questo pacchetto): lo segnalo, non lo correggo (pacchetti esistenti).

## 7. Diagnosi post hoc (dichiarate, registrate prima, nessuna decide)

Tre piani (righe 19, 21, 23) scritti prima di eseguire ciascuna misura; solo discovery.

**D1 — dove sta l'eccesso.** Sia $x_{d,i}=-R_{i,d}+f_{i,d}+R^{\rm cop}_d$ il rendimento di un corto unitario su $i$
coperto da un lungo unitario sul paniere (senza il funding della copertura). Media per giorno-quotazione $+0{,}154\,\%$
(31 363 giorni-quotazione), media dei giorni $+0{,}099\,\%$. Per terzile del numero di corti aperti:

| giorni con | giorni | corti in media | media del giorno di $x$ |
|---|---|---|---|
| ≤ 10 corti | 667 | 6,6 | $+0{,}040\,\%$ |
| 11–21 | 574 | 15,7 | $-0{,}037\,\%$ |
| > 21 | 571 | 31,4 | $+0{,}306\,\%$ |

L'eccesso vive nelle **ondate di quotazioni** (molte monete quotate insieme; i giorni con più di 21 corti aperti
sono, contati dai soli metadati di quotazione, 110 nel 2020, 73 nel 2021, 0 nel 2022, 151 nel 2023, 247 nel 2024). Per anno, giorno-quotazione: 2020 $+0{,}23$, 2021 $+0{,}28$, 2022 $-0{,}04$, 2023 $+0{,}10$, 2024 $+0{,}13\,\%$.

**D2 — il funding dei nuovi perpetual** (ricevuto da un corto, al giorno):

| età | giorni-quotazione | media | i corti pagano | 1° / 50° / 99° percentile | prezzo (gamba corta) |
|---|---|---|---|---|---|
| 1–7 giorni | 2 315 | $-0{,}043\,\%$ | 20 % | $-2{,}52$ / $+0{,}030$ / $+0{,}75\,\%$ | $+0{,}254\,\%$ |
| 7–30 | 8 518 | $+0{,}058\,\%$ | 13 % | $-0{,}74$ / $+0{,}030$ / $+0{,}73\,\%$ | $-0{,}089\,\%$ |
| 30–90 | 20 530 | $+0{,}046\,\%$ | 15 % | $-0{,}49$ / $+0{,}030$ / $+0{,}63\,\%$ | $-0{,}196\,\%$ |

La premessa di `DIRECTION_2.md` §5 riga I ("il funding molto negativo delle nuove quotazioni prezza la discesa") è
**falsa in media** sul discovery: il funding mediano è $+0{,}03\,\%$ al giorno a favore dei corti a ogni età; è
negativo con code pesanti solo nella prima settimana. Ciò che annulla il corto non è il funding: è che i nuovi perpetual
**salgono** (meno degli affermati), più le code.

**D3–D4 — la forma per quotazione.** Somma dei $x_{d,i}$ sui giorni in cui $i$ è nel libro (386 quotazioni): media
$+12{,}5\,\%$, mediana $+20{,}6\,\%$, deviazione $62\,\%$, asimmetria $-1{,}23$; percentili 1 / 5 / 25 / 75 / 95 / 99:
$-205$ / $-98$ / $-17$ / $+51$ / $+90$ / $+149\,\%$; minimo $-277\,\%$ (PNUT), poi CHZ $-266$, WIF $-223$, GALA $-216$,
GMT $-203\,\%$ (quotate nel 2024, 2021, 2024, 2021, 2022). Con le quotazioni raggruppate per mese (56 grappoli) l'errore standard è $5{,}2\,\%$ ($t=2{,}43$,
effetto di disegno $2{,}66$); senza i 5 mesi più affollati $+11{,}9\,\%$, $t=2{,}04$.

**D5 — correlazione dentro il giorno.** Fra i corti aperti lo stesso giorno la correlazione media implicita di $x$ è
$\hat\rho=0{,}108$, con deviazione giornaliera per posizione $6{,}56\,\%$.

**D6 — libro pesato per quotazione** (ogni corto $=$ NAV/20, senza tetto; una sola occhiata): media $+0{,}068\,\%$ al
giorno, $t=1{,}05$, Sharpe $0{,}50$, crescita $+0{,}034\,\%$ a $\lambda=1$ (drawdown 69 %) e $+0{,}025\,\%$ a
$\lambda=0{,}5$; esposizione corta media 0,86, massima 2,85 volte il NAV. **In campione**, cioè nel caso più
favorevole, è un sesto del bersaglio.

## 8. Perché una mediana di +20 % non diventa crescita

**Proposizione (DERIVATO FORMALMENTE; varianza di una media di variabili equicorrelate).** Un libro tiene $n$ posizioni
di pari nozionale, ciascuna con rendimento giornaliero di media $m$, deviazione $s$ e correlazione media a coppie
$\rho$. Allora
$$SR_d=\frac{m}{s\sqrt{\rho+(1-\rho)/n}}\ \xrightarrow[n\to\infty]{}\ \frac{m}{s\sqrt\rho},$$
e la crescita massima (Kelly, regime quadratico) è $\tfrac12SR_d^2$. *Dim.* $\mathrm{Var}(\bar x)=s^2[\rho+(1-\rho)/n]$. $\square$

Con i numeri misurati ($m=0{,}154\,\%$, $s=6{,}56\,\%$, $\rho=0{,}108$): a $n=17{,}7$ (la media osservata)
$SR_d=0{,}059$, annuo $1{,}13$; **con infinite quotazioni** $0{,}072$, annuo $1{,}37$. Sono valori **lordi del
funding della copertura e dei costi**, e presuppongono $m$ costante nel tempo. Tre fatti li abbassano, tutti misurati:

1. funding della copertura e costi tolgono $\approx0{,}064\,\%$ al giorno per unità (§5), cioè il 40 % di $m$;
2. $m$ non è costante: è $+0{,}31\,\%$ nelle ondate e circa zero altrove (D1). Con pesi uguali per giorno la media
   portata è quella dei giorni ($0{,}099\,\%$), non quella dei giorni-quotazione; è la Prop. 6.4 di
   `DISCOVERY_FRONTIER.md` (un effetto che vive in una frazione del tempo porta solo quella frazione d'informazione a un
   peso non adattato), e pesare per quotazione (D6) recupera poco perché raddoppia l'esposizione proprio nelle ondate,
   dove anche le code si raggruppano;
3. le code sono a sinistra e raggruppate (asimmetria $-1{,}2$; cinque perdite oltre il 200 % del nozionale, di
   quotazioni del 2021, del 2022 e del 2024): la crescita $E\ln(1+\lambda r)$ sta sotto l'approssimazione quadratica.

Il bersaglio chiede $SR_d\ge0{,}0616$ **netto**. Anche il limite ideale lordo ($0{,}072$) diventa, tolto il 40 % di
funding della copertura e costi, circa $0{,}043$: sotto la soglia prima ancora di contare la variazione nel tempo.
**×2 è escluso per questa famiglia in campione, a qualunque numero di quotazioni**, non solo per il libro pre-registrato.
(È un argomento sui momenti misurati, non un teorema sulle varianti: una regola che escludesse le ondate o tagliasse le
code cambierebbe $m$, $s$ e $\rho$, e sarebbe una prova nuova.)

Lettura con la Prop. 1 di `ADVANTAGES.md`: l'eccesso per quotazione esiste ed è pagato dai corti che sopportano gli
squeeze. È un premio per un rischio di coda raggruppato ("vendere lotterie"), non una rendita: chi lo incassa paga la
varianza, e la varianza mangia la crescita.

## 9. Molteplicità e difetti di misura

Non c'è un risultato positivo confermato da correggere. L'unico numero con $|t|>2$ è POST HOC (l'eccesso per
quotazione, $t=2{,}43$ con grappoli per mese, unilaterale $p\approx0{,}008$). In questo studio le occhiate sui
rendimenti sono 14 (E1 primaria, 7 secondarie, D1–D6): con Bonferroni su 14, $p\approx0{,}11$; aggiungendo le circa
venti decisioni a cancello del programma precedente (`ANNOUNCEMENTS.md` §7), $p\approx0{,}26$. **Non regge la
correzione**, e in ogni caso non è un libro eseguibile (D6).

Difetti che potrebbero aver **spostato** il risultato, con il verso atteso:

| difetto | verso |
|---|---|
| sopravvivenza: `explore_v1` esclude 181 perpetual vissuti meno di 6 mesi (molti probabilmente crollati e delistati) | contro l'ipotesi: il vero eccesso dei corti può essere più alto. Non basta però a cambiare l'aritmetica del §8 senza cambiare le code |
| esecuzione al VWAP orario + mezza forchetta Abdi–Ranaldo (pessimistica, `DIRECTION.md` §2.3 punto 5) | contro: con 5 bp fissi il netto sale a $+0{,}037\,\%$, $t=0{,}6$ |
| prezzi e funding di Binance al posto di Hyperliquid o Kraken | ignoto; su Hyperliquid molte nuove quotazioni arrivano prima (pre-mercato) |
| età dalla prima barra dell'archivio, non dall'annuncio | trascurabile (le barre partono alla quotazione) |
| nessuna liquidazione simulata | a favore: con la leva della venue gli squeeze del giorno peggiore ($-61\,\%$ allo stress) avrebbero chiuso le posizioni |

## 10. Che cosa non è verificato

- **La finestra di validazione non è stata letta**: tutti i numeri sono del discovery 2020–2024. Il segno nel 2025–26
  è ignoto a questo studio (la mia conoscenza generica del 2025 non è una misura).
- **Le 181 serie scartate da `explore_v1`** (vita < 6 mesi) non sono state scaricate: l'effetto della sopravvivenza
  è stimato a parole, non misurato.
- **Venue**: commissioni, liste e funding di Hyperliquid e Kraken per i nuovi perpetual non sono stati confrontati con
  Binance; la leva disponibile a un cliente SEE (2:1 secondo l'ESMA, `ADVANTAGES.md` §3.2) renderebbe il libro
  primario a leva 1 già al limite del margine.
- **Imposte** (26 % sui derivati) non sottratte.
- La Proposizione del §8 è una formula di varianza con $\rho$ medio stimato con un estimatore dei momenti; non
  modella la dipendenza delle code.
- L'audit è di un secondo modello sullo stesso codice e sulla stessa specifica: verifica l'aritmetica, non la scelta
  della domanda.

## 11. Passo successivo e modello consigliato

1. **Non** confermare una variante di questa famiglia (pesata per quotazione, solo 1–30 giorni, filtri sulle ondate,
   tagli delle code): anche nel campione che l'ha generata la migliore forma vista sta a un sesto del bersaglio (§7 D6,
   §8), e ogni variante sarebbe una prova nuova da pagare con la validazione.
2. **Correggere la premessa nei documenti** quando si riprende `DIRECTION_2.md`: il funding dei nuovi perpetual paga
   i corti dopo la prima settimana (D2); la riga I è chiusa per un'altra ragione (code raggruppate, §8).
3. **Per ×2** l'unica famiglia che l'aritmetica non esclude ancora è quella dei premi diversificati con Sharpe netto
   $\ge1{,}2$–$1{,}5$ e leva moderata; è il campo della sessione parallela, che non ho letto. Se quella sessione trova un
   libro di premi con Sharpe netto vicino alla soglia, questo libro non lo aiuta come diversificatore (Sharpe $0{,}16$,
   $\beta\approx0$, code a sinistra).
4. **Modello.** Per riprendere o rieseguire quanto c'è (verifica del registro, test, scarico delle 181 serie mancanti
   in una cartella nuova di `quantdesk-data` per misurare la sopravvivenza) basta **Sonnet**. **Opus** solo se si
   decide di scrivere una nuova pre-registrazione; per questa famiglia non la consiglio.

## Appendice — riprodurre

```bash
cd backend
```

```bash
python -m research.registry verify ../docs/research/explore_x2/registry_explore_x2.jsonl
```

```bash
python -m pytest tests/test_research_listing_age.py -q
```

```bash
DATAKIT_ROOT=/percorso/quantdesk-data/explore_v1 python ../docs/research/explore_x2/diagnostics_e1.py
```

`python -m research.listing_age e1` rifiuta di girare una seconda volta sullo stesso registro (serve un emendamento che
annulli la riga E1); per rifare i conti senza toccarlo, copiare la cartella del registro e puntare lì il percorso.
Tempi: E1 circa 50 s, ogni diagnosi 20–50 s, memoria di picco circa 3 GB.
