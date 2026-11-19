# Corto dopo gli annunci di ritiro di Binance: conferma a colpo unico (C-DL) e trasferimento

Sessione del 2026-11-19, ramo `research/delist-short` (da `main` @ `88685d0`). Scenario I di
`docs/research/SCENARIOS_INFORMATION.md` (§5.I, bozza §7.1, QC1 §8). Solo misura: dati pubblici, GET / HEAD, nessun
ordine, nessuna chiave, nessun endpoint di conto. Codice `backend/crypto/delistreact/`, test
`backend/tests/test_crypto_delistreact.py`, registro `docs/crypto/delist/registry.jsonl` (catena di hash, formato di
`backend/research/registry.py`), risultati in `docs/crypto/delist/results/`. Nessun dato datato dal 2026-08-01 è stato
richiesto o letto. `CLAUDE.md` non è stato modificato.

<!-- ESITO -->

## 1. Regola, eventi, finestre (pre-registrati prima di ogni prezzo della conferma)

La pre-registrazione è `backend/crypto/delistreact/rules.py::PREREG`, scritta come **riga 1 del registro** (hash
`17c02180…`) e spinta nel commit `b438869` **prima** di scaricare un solo prezzo della finestra di conferma. Fino a quel
momento erano stati letti solo: titoli e orari del catalogo 161 (già nel repo), nomi di file dell'archivio Binance
(richieste HEAD), orari dei record di Kraken Futures e Hyperliquid (metodo di QC1, nessun prezzo). Una ricerca in tutti
i registri e i file di risultati del repo non trova nessuno dei dodici istanti $t_0$ della conferma: quei prezzi non
erano mai stati calcolati.

- **Istante.** $t_0$ = `releaseDate` (ms) dell'annuncio; $s_0=\lfloor t_0/1000\rfloor\cdot1000$.
- **Eventi.** Famiglia `DELIST_SPOT` di `classify_delisting`, ticker da `tickers_delisting` (copiate alla lettera da
  `docs/research/direction_3/announcements.py`; un test controlla che coincidano su tutti i 419 titoli del catalogo);
  **evento = primo annuncio `DELIST_SPOT` del ticker nell'intero catalogo**. Finestra di conferma
  $2022\text{-}02\text{-}17\le t_0<2024\text{-}01\text{-}01$: 42 ticker in **12 giorni d'annuncio** (tabella
  `docs/crypto/delist/events_confirm.csv`, sha256 `48f22569…5b45`, fissato nella riga 1).
- **Coppia.** La prima fra `<T>USDT`, `<T>BUSD`, `<T>BTC` con un file di klines da 1 minuto nel giorno UTC precedente
  (HEAD sul nome del file). 40 eventi su 42 hanno una coppia (USDT 15, BUSD 9, BTC 16); NCASH e SPARTA no (contati).
- **Barre.** Klines spot `1s` dell'archivio Binance (etichetta = apertura, solo barre con volume), finestra
  $[t_0-180\text{ s},\,t_0+3700\text{ s})$ tagliata sull'etichetta del secondo, `.CHECKSUM` verificato; se un file `1s`
  manca, barre dalle `aggTrades` spot (costruttore di annreact, validato da E0b). Nessun file `1s` mancava.
- **Regola $R_{\rm DL}$ (cella primaria).** Vendita al **minimo** della prima barra con apertura in
  $[s_0+30,\,s_0+35)$ s; riacquisto al **massimo** della prima barra in $[s_0+300,\,s_0+305)$ s;
  $G=\ln(\text{entrata}/\text{uscita})$, lordo, nella valuta di quotazione. Nessuna barra ⇒ evento senza esito, contato.
- **Lato delle stampe.** Il minimo di un secondo è ≤ di ogni stampa di taker venditore di quel secondo e il massimo ≥ di
  ogni stampa di taker compratore: la regola a barre è almeno pessimistica quanto una regola "solo stampe dal lato
  giusto" (test `test_bar_rule_is_at_least_as_pessimistic_as_right_side_prints`).
- **Unità d'inferenza.** Il **giorno d'annuncio**: media equipesata degli eventi del giorno con esito; statistica = media
  delle medie giornaliere; bootstrap dei giorni (2000 estrazioni, seme 20261119); limite inferiore unilaterale al 95 % =
  quantile 5 %; ES = deviazione standard delle medie bootstrap; MDE $=2{,}486\cdot$ES.
- **Cancello C-DL** (colpo unico). Passa se e solo se valgono tutte e quattro: (1) media $\ge+1{,}0\,\%$; (2) limite
  inferiore $>+0{,}3\,\%$; (3) media $>0$ nel 2022 e nel 2023 presi separatamente (un anno senza giorni fallisce);
  (4) media $>0$ senza i 2 giorni migliori. Se fallisce la direzione è chiusa; con stima positiva e MDE $>1\,\%$
  l'etichetta è "non confermato (potenza)", ma resta chiusa.
- **Celle secondarie, solo riportate.** Entrata 3/10/30/60 s × uscita 300/900/3600 s; media per evento (bootstrap a
  grappoli sul giorno, come annreact); variante **W** "peggiore della finestra": vendita al minimo dei minimi in
  $[s_0+30,\,s_0+90)$, riacquisto al massimo dei massimi in $[s_0+300,\,s_0+360)$ (la stessa forma di G-DL1 su Kraken);
  per anno; per valuta di quotazione.
- **Periodo riservato.** Nessun file del 2026-08-01 o successivo è richiesto (controllo sul giorno prima di ogni
  richiesta); `parse_klines_zip(check_holdout=True)` e `assert_times_clean` sulle righe lette; `HoldoutViolation` mai
  catturata (test a riga sentinella).

### 1.1 Differenze dalla bozza §7.1, tutte decise sui soli metadati

| Differenza | Motivo |
|---|---|
| 12 giorni d'annuncio, non 14 | due titoli `DELIST_SPOT` del 2022 ("Multiple / All American-Style Daily Options") non hanno ticker |
| Catena di quotazione USDT → BUSD → BTC | nel 2022–2023 solo 15 ticker su 42 avevano una coppia USDT; con la sola USDT resterebbero 8 giorni su 12 e nessuno dei tre annunci 2022-03-01, 2022-07-01, 2022-08-04. $G$ è un rendimento logaritmico nella valuta di quotazione; il movimento di BTC/USDT in 270 s è rumore dell'ordine dello 0,2 % |
| Evento = primo annuncio per ticker | richiesto dall'utente; nel 2022–2023 nessun ticker si ripete |
| Celle secondarie estese, variante W | la bozza elencava entrata 60 s, uscita 3600 s e la media per moneta; W rende confrontabili Binance e la regola di G-DL1 |
| G-DL1 solo sugli eventi 2024–2026 | con il metodo di QC1 (soli orari dei record) nessuno dei 42 ticker 2022–2023 aveva un perpetual `PF_` su Kraken nelle 48 h prima di $t_0$ (controllo positivo: `PF_ETHUSD` il 2022-10-11, 48 candele) né un record su Hyperliquid (500 per tutti; prima del 2023-03 la venue non quotava monete simili). La conferma non può quindi essere replicata su una venue dell'utente |
| Prezzi di G-DL1 | esecuzioni pubbliche Kraken in $[t_0,\,t_0+3600\text{ s})$; le candele da 1 minuto solo se la storia delle esecuzioni è vuota mentre le candele mostrano volume |
| Uscita di G-DL1 con ripiego | nessuna stampa di taker compratore in $[t_0+300,\,t_0+360]$ ⇒ la più alta in $(t_0+360,\,t_0+3600]$, poi la più alta di qualunque lato in $[t_0+300,\,t_0+3600]$; nessuna ⇒ senza esito, contato |
| Funding di G-DL1 | costante pessimistica 0,25 %/h pagata dal corto (la storia pubblica del funding di Kraken inizia il 2025-11-11) |
| Potenza ricalcolata | la bozza usava una deviazione per giorno del 6,7 %, ricavata dall'ES per evento; la deviazione delle medie giornaliere 2024–2026 è 15,5 % (5,6 % senza il giorno UTK, $-62{,}7\,\%$) |
| Due monete ancorate tenute (SUSD/USDT, RENBTC/BTC) | nessun filtro discrezionale; diluiscono verso zero e non possono creare un falso positivo |

### 1.2 Potenza e MDE (riga 1 del registro, `config.power`)

Con 12 giorni e la deviazione delle medie giornaliere del 2024–2026:

| effetto vero (media per giorno) | 1 % | 2 % | 3,25 % | 4 % | 6,5 % | MDE |
|---|---|---|---|---|---|---|
| potenza della condizione 2, ds 15,5 % (con il giorno UTK) | 0,07 | 0,10 | 0,16 | 0,21 | 0,40 | 11,1 % |
| potenza della condizione 2, ds 5,6 % (senza) | 0,11 | 0,28 | 0,58 | 0,75 | 0,99 | 4,0 % |

Lettura: se nella conferma capita un giorno di *squeeze* come UTK, il cancello non può passare nemmeno con un effetto
vero del 6 %; senza, decide bene sopra il 4 %. È il prezzo di dodici giorni indipendenti, dichiarato prima.

## 2. Cancello E0: equivalenza del codice

Il codice nuovo (scaricamento con finestra più lunga, regola corta di `delistreact`, tabella per evento) sui 94 eventi
DL 2024–2026 di annreact riproduce `ANNOUNCEMENTS.md` §4 **a tutte le cifre**: 0 differenze su 6 celle × 94 eventi
(tolleranza $10^{-12}$); $G(30,300)$: 81 eventi, 23 giorni, media $0{,}065642550469955$, IC 90 %
$[0{,}04054;\,0{,}08636]$; $G(3,300)$: 78 eventi, 22 giorni, media $0{,}0976710421948461$, IC 90 % $[0{,}06983;\,0{,}12212]$.
**E0 passa** (registro riga 2; `results/e0.json`, `results/e0_events.csv`).

**Descrittivo, non decide nulla (eventi già guardati).** Con la statistica pre-registrata per giorno, sugli stessi eventi
2024–2026: $G(30,300)$ media delle medie giornaliere $+3{,}64\,\%$, IC 90 % $[-2{,}45;\,+7{,}77]$, 20 giorni positivi su
23; il giorno peggiore (UTK, 2026-04-14, un solo evento) vale $-62{,}7\,\%$. La variante W dà $-3{,}03\,\%$
$[-9{,}73;\,+1{,}71]$, mediana dei giorni $+0{,}76\,\%$. Sugli eventi già visti, quindi, la stessa regola giudicata per
giorno **non** passerebbe la condizione 2: la media per evento ($+6{,}56\,\%$) era sostenuta dai giorni con molti
eventi, e la forma "peggiore della finestra" toglie quasi tutto.

<!-- AUDIT, C1, G1, G2, NON VERIFICATO, PASSO SUCCESSIVO, RIPRODURRE -->
