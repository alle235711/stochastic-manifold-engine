# Corto dopo gli annunci di ritiro di Binance: conferma a colpo unico (C-DL) e trasferimento

Sessione del 2026-11-19, ramo `research/delist-short` (da `main` @ `88685d0`). Scenario I di
`docs/research/SCENARIOS_INFORMATION.md` (§5.I, bozza §7.1, QC1 §8). Solo misura: dati pubblici, GET / HEAD, nessun
ordine, nessuna chiave, nessun endpoint di conto. Codice `backend/crypto/delistreact/`, test
`backend/tests/test_crypto_delistreact.py`, registro `docs/crypto/delist/registry.jsonl` (catena di hash, formato di
`backend/research/registry.py`), risultati in `docs/crypto/delist/results/`. Nessun dato datato dal 2026-08-01 è stato
richiesto o letto. `CLAUDE.md` non è stato modificato.

## 0. Esito in breve

| Voce | Esito |
|---|---|
| Domanda | Un corto aperto 30 s dopo un annuncio di ritiro spot di Binance e chiuso a 300 s guadagna ancora sugli annunci 2022–2023 mai guardati? E quanto ne resta sui perpetual che l'utente può usare? |
| E0 (equivalenza) | **passa**: il codice nuovo ridà i numeri DL di `ANNOUNCEMENTS.md` §4 a tutte le cifre (0 differenze su 94 eventi × 6 celle, tolleranza $10^{-12}$) |
| Audit di un secondo modello | nessun look-ahead, nessun errore di unità, nessuna fuga nel periodo riservato; due correzioni procedurali prima di C1 (emendamento 1), E0 rifatto sul codice congelato |
| **C-DL, colpo unico, prezzi Binance** | **passa** sulle quattro condizioni: media delle medie giornaliere $+17{,}8\,\%$, limite inferiore unilaterale al 95 % $+7{,}2\,\%$ (IC 90 % $[+7{,}2;\,+28{,}8]$, ES $6{,}6\,\%$, MDE $16{,}3\,\%$); 2022 $+1{,}7\,\%$ (2 giorni), 2023 $+24{,}2\,\%$ (5 giorni); senza i 2 giorni migliori $+7{,}1\,\%$ |
| Ma | solo **10 eventi con esito su 40, in 7 giorni su 12**: 27 coppie (quasi tutte contro BTC/BUSD) non hanno scambi nei 5 secondi d'entrata. Due giorni fanno il 71 % della somma (QLC/BTC $+122\,\%$, TORN $+40\,\%$). La variante più severa W (peggiore della finestra di 60 s) vede 32 eventi in 12 giorni: $+3{,}3\,\%$ $[+1{,}6;\,+5{,}1]$ |
| **G-DL1, stampe Kraken Futures** (24 eventi 2024–2026 con perpetual a $t_0$) | **fallisce** tutte e tre le condizioni: netto per giorno $\mathbf{-9{,}8\,\%}$ $[-13{,}8;\,-6{,}0]$ (13 eventi con esito in 9 giorni, 23 % positivi); sugli stessi eventi lo spot Binance dà $-0{,}4\,\%$ $[-4{,}3;\,+3{,}3]$ |
| G2, portafoglio | **non eseguito** (regola d'arresto: G-DL1 fallito e determinabile) |
| Bozza del protocollo in avanti | **non scritta**: il trasferimento sulla venue dell'utente è misurato e negativo |
| **Lettura** | il fatto statistico esiste sui prezzi di Binance anche nel 2022–2023, ma vive su monete che l'utente non può vendere allo scoperto; dove può (Kraken), le stesse monete non scendono e i libri sono sottili: il netto eseguibile è negativo. **Direzione chiusa** |
| Rispetto a +0,5 % al giorno | nessuna lettura ci arriva; sulla venue dell'utente il segno è negativo (ordine di grandezza $-0{,}1\,\%$ al giorno, aritmetica, non G2) |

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
**E0 passa** (registro riga 2; rifatto identico sul codice congelato dopo l'emendamento 1, riga 5; `results/e0.json`,
`results/e0_events.csv`).

**Descrittivo, non decide nulla (eventi già guardati).** Con la statistica pre-registrata per giorno, sugli stessi eventi
2024–2026: $G(30,300)$ media delle medie giornaliere $+3{,}64\,\%$, IC 90 % $[-2{,}45;\,+7{,}77]$, 20 giorni positivi su
23; il giorno peggiore (UTK, 2026-04-14, un solo evento) vale $-62{,}7\,\%$. La variante W dà $-3{,}03\,\%$
$[-9{,}73;\,+1{,}71]$, mediana dei giorni $+0{,}76\,\%$. Sugli eventi già visti, quindi, la stessa regola giudicata per
giorno **non** passerebbe la condizione 2: la media per evento ($+6{,}56\,\%$) era sostenuta dai giorni con molti
eventi, e la forma "peggiore della finestra" toglie quasi tutto.

## 3. Audit a codice fermo ed emendamento 1

Un secondo modello (subagente Sonnet, sola lettura, nessun prezzo della conferma scaricato, nessuna scrittura nel
registro) ha controllato il codice congelato prima di C1 sui punti richiesti. Esito (riga 3 del registro):

| Punto | Verdetto |
|---|---|
| Unità degli orari (ms; microsecondi dello spot dal 2025 normalizzati da `crypto.bulk` prima di ogni confronto; finestre Kraken in ms) | OK |
| Nessun dato dopo l'istante di decisione (entrata dalla sola barra/finestra d'entrata; uscita dalla propria) | OK. Il ripiego sulle candele da 1 minuto copre minuti che sporgono dalle finestre: è pessimistico (minimo per la vendita, massimo per il riacquisto), non un'anticipazione |
| Evento = primo annuncio per moneta | OK (nessun ticker ripetuto nel catalogo 161) |
| Hash dell'elenco eventi, del catalogo, di QC1 | OK |
| C1 non ripetibile | OK, con due avvertenze (sotto) |
| Lato delle stampe (Binance: minimo/massimo del secondo; Kraken: taker `Sell` = colpire i bid, giusto per la nostra vendita; `Assignment`/`Unwind` esclusi) | OK |
| Statistica rispetto al testo pre-registrato | OK |
| Periodo riservato (`HoldoutViolation` rilanciata prima dell'unico `except` generico) | OK |
| Test | 67 passati |

**Da correggere prima di C1** (emendamento 1, riga 4, scritto prima di `C1.start`; nessun prezzo della conferma ancora
scaricato): (5b) `C1.start` veniva scritto prima di costruire la tabella, quindi uno scaricamento incompleto avrebbe
bruciato il colpo o calcolato C1 su un campione parziale: ora la tabella si costruisce e si controlla prima (ogni evento
con coppia scaricato con stato `ok` o `no_file`, ogni colonna presente), altrimenti `confirm` rifiuta senza scrivere;
(5c) E0 non era legato al codice congelato: ora `confirm` richiede che l'ultimo E0 superato abbia gli stessi hash del
codice, ed E0 è stato rifatto dopo l'emendamento (riga 5, identico). Note recepite: gli hash coprono anche i moduli
riusati (N1); una sensibilità riportata riacquista gli eventi senza barra d'uscita al massimo di tutte le barre
successive (N2); chiave duplicata in `PREREG` (N7). Note solo riportate: vendere allo scoperto una moneta in ritiro su
Binance spot o margine può essere impossibile (N3); per alcune monete un avviso di ritiro dal margine o dai futures ha
preceduto l'annuncio spot (N4: distorsione verso zero); le coppie BTC con tick di un satoshi aggiungono rumore (N5).

## 4. C-DL: il risultato (colpo unico; registro righe 6–7)

Tutti i 40 eventi con coppia scaricati con `.CHECKSUM` verificato, tutti da klines `1s`.

**Stati.** 10 con esito, **27 senza barra d'entrata** (nessuno scambio in $[s_0+30,\,s_0+35)$ s), 3 senza barra
d'uscita, 2 senza coppia: **7 giorni con esito su 12** (2022: 2, 2023: 5). Le coppie contro BTC e BUSD del 2022
erano quasi ferme: nella regola pre-registrata un evento senza scambi nei cinque secondi non entra.

| | eventi | giorni | media delle medie giornaliere | IC 90 % (bootstrap dei giorni) | ES | MDE |
|---|---|---|---|---|---|---|
| **Cella primaria $G(30,300)$** | 10 | 7 | $\mathbf{+17{,}8\,\%}$ | $[+7{,}2;\,+28{,}8]$ | $6{,}6\,\%$ | $16{,}3\,\%$ |
| 2022 | 2 | 2 | $+1{,}7\,\%$ | | | |
| 2023 | 8 | 5 | $+24{,}2\,\%$ | $[+11{,}9;\,+38{,}5]$ | | |
| senza il giorno migliore / i 2 / i 3 migliori | | 6 / 5 / 4 | $+12{,}6$ / $+7{,}1$ / $+4{,}8\,\%$ | | | |
| media per evento (bootstrap a grappoli) | 10 | 7 | $+23{,}9\,\%$ | $[+8{,}3;\,+36{,}1]$ | | |
| sensibilità: senza uscita ⇒ riacquisto al massimo successivo | 13 | 8 | $+14{,}2\,\%$ | $[+3{,}8;\,+26{,}1]$ | | |
| **W**: vendita al minimo di $[30,90)$ s, riacquisto al massimo di $[300,360)$ s | 32 | 12 | $\mathbf{+3{,}3\,\%}$ | $[+1{,}6;\,+5{,}1]$ | | $2{,}6\,\%$ |
| per valuta: USDT / BUSD / BTC | 4 / 3 / 3 | 3 / 3 / 3 | $+8{,}4$ / $+17{,}1$ / $+50{,}0\,\%$ | | | |

Condizioni del cancello: media $17{,}8\,\%\ge1{,}0\,\%$ ✓; limite inferiore $7{,}2\,\%>0{,}3\,\%$ ✓; 2022 e 2023 positivi
✓; senza i 2 giorni migliori $+7{,}1\,\%>0$ ✓. **C-DL passa, etichetta "confirmed".**

Medie giornaliere della cella primaria: 2022-07-01 $+1{,}5\,\%$ (NAS), 2022-12-15 $+2{,}0\,\%$ (MITH), 2023-02-20
$+5{,}4\,\%$ (MIR), 2023-03-17 $+16{,}3\,\%$ (HNT, WABI), **2023-04-11 $+49{,}0\,\%$** (AUTO, NEBL, QLC), 2023-08-15
$+10{,}4\,\%$ (YFII), **2023-11-27 $+40{,}1\,\%$** (TORN). Tutti e sette positivi; i due in grassetto fanno il 71 % della
somma.

Celle secondarie (media delle medie giornaliere, eventi/giorni): entrata 3 s $+14{,}0\,\%$ (8/4), 10 s $+12{,}8\,\%$
(7/4), 60 s $+11{,}3\,\%$ $[+5{,}5;\,+18{,}1]$ (15/8); uscita 900 s $+22{,}2\,\%$, 3600 s $+32{,}9\,\%$ con entrata a 30 s.
La discesa continua per un'ora.

**Verifica sui due eventi più grandi** (post hoc, solo lettura delle barre): QLC/BTC passa da 2,54 a circa 0,50 µBTC in
cinque minuti con volumi di centinaia di migliaia di QLC al secondo; TORN/BUSD da 4,06 a circa 2,66. Sono crolli veri,
non errori di dati. TORN nel novembre 2023 era il token di Tornado Cash, già sotto sanzioni: notizia idiosincratica.

**Lettura di C1.** Il fatto statistico "dopo un annuncio di ritiro spot il prezzo Binance scende fra 30 s e 300 s" è
confermato anche sul 2022–2023, mai guardato: segno positivo in tutti i 7 giorni misurabili e, con la regola W che
vede quasi tutti gli eventi, $+3{,}3\,\%$ con intervallo sopra zero. La grandezza della cella primaria ($+17{,}8\,\%$)
non va presa alla lettera: 10 eventi, due giorni che fanno il 71 %, MDE del 16 %, e una selezione forte (entrano solo
le coppie che scambiano proprio in quei cinque secondi). La stima più prudente fra quelle pre-registrate è W, una
cattura di qualche punto percentuale.

## 5. G-DL1: trasferimento sulle stampe di Kraken Futures (registro riga 8)

Eventi: i 24 eventi DL 2024–2026 con perpetual `PF_<T>USD` quotato a $t_0$ (QC1); nessun evento 2022–2023 aveva un
perpetual su Kraken o Hyperliquid (§1.1). Dati: esecuzioni pubbliche in $[t_0,\,t_0+3600\text{ s})$ e candele da
1 minuto; la storia delle esecuzioni **esiste anche per il 2024** ed è coerente con le candele (sull'ora, quantità delle
stampe ≈ volume delle candele). Esiti: 13 con esito, **11 senza una stampa di taker venditore** in
$[t_0+30,\,t_0+90]$ s (ALPHA, LEVER, BAKE, FLM, PERP, DF, HOOK, SXP, OXT, HIGH; LRC solo liquidazioni con maker
`Assignment`, escluse). Uscita nella finestra in 7 casi, col ripiego in 6 (nessun taker compratore in
$[t_0+300,\,t_0+360]$ s).

| | eventi | giorni | media per giorno | IC 90 % |
|---|---|---|---|---|
| **netto Kraken** (taker 0,05 % per lato, funding 0,25 %/h) | 12 | 9 | $\mathbf{-9{,}8\,\%}$ | $[-13{,}8;\,-6{,}0]$ |
| lordo Kraken | 13 | 9 | $-9{,}6\,\%$ | $[-13{,}6;\,-5{,}7]$ |
| spot Binance $G(30,300)$ sugli stessi eventi | 12 | 9 | $-0{,}4\,\%$ | $[-4{,}3;\,+3{,}3]$ |
| netto per evento | 13 | 9 | $-8{,}5\,\%$ (23 % positivi) | $[-12{,}9;\,-4{,}7]$ |

Condizioni: netto $>+0{,}5\,\%$ ✗; almeno metà dello spot ✗ (lo spot stesso è negativo); limite inferiore al 90 %
$>0$ ✗. **G-DL1 fallisce; per la regola d'arresto G2 non si esegue e la direzione è chiusa.**

Perché, in tre fatti misurati:

1. **Le monete con un perpetual Kraken non sono quelle che crollano.** Sugli stessi 12 eventi lo spot Binance a 30 s
   dà $-0{,}4\,\%$. Diagnosi post hoc dichiarata (riga 9, `posthoc_coverage.py`, solo dati già visti): sui 94 eventi
   2024–2026, $G(30,300)$ per giorno vale $+2{,}8\,\%$ $[-1{,}4;\,+6{,}9]$ per le monete con perpetual Kraken (24 eventi)
   e $+4{,}5\,\%$ $[-1{,}5;\,+9{,}0]$ per le altre (70). Con un'altra venue per vendere, chi tiene la moneta non è
   costretto a farlo su Binance nei minuti dopo l'annuncio: la pressione si scarica altrove o prima.
2. **I libri Kraken di queste monete sono sottili.** In 10 dei 13 eventi con entrata, da 1 a 9 stampe di taker
   venditore in 60 s (le eccezioni: XMR 103, WAVES 39, KEY 29); in 11 eventi su 24 nessuna. Il prezzo peggiore della finestra, che è ciò che un ordine a mercato
   dell'utente rischia, si allontana di parecchi punti (KEY: vendita a 0,00258, riacquisto a 0,00362; BLZ, LINA
   $-20\,\%$).
3. **La forma "peggiore della finestra" costa da sola diversi punti anche su Binance**: sugli eventi 2024–2026, $W$
   per giorno è $-3{,}0\,\%$ contro $+3{,}6\,\%$ della cella a barre (§2). Un esecutore che non sa in quale secondo
   entrerà paga quella differenza.

## 6. G2 e protocollo in avanti: non eseguiti

G2 era pre-registrato "solo se G-DL1 passa o non è determinabile"; G-DL1 è determinabile e fallisce. La bozza di
protocollo in avanti (fase 6) presupponeva una venue su cui la cattura sopravvive: la misura dice che su Kraken non
sopravvive, quindi non è stata scritta. Nessuna variante è stata provata per salvare un cancello.

Un'aritmetica, non un risultato: con il netto medio di G-DL1 ($-9{,}8\,\%$ per giorno coperto) e circa 9 giorni coperti
con esito in 943 giorni di calendario, un libro a $f=1$ perderebbe dell'ordine dello 0,1 % al giorno composto.

## 7. Che cosa non è verificato

- La commissione taker di Kraken Futures sul conto dell'utente (0,05 % per lato da `FORCED_FLOW.md`) e la leva concessa;
  il funding reale (costante pessimistica 0,25 %/h; su detenzioni di minuti pesa meno della commissione).
- Che la storia pubblica delle esecuzioni Kraken del 2024–2025 sia completa: coerente con le candele, non confrontata
  con una fonte indipendente.
- Hyperliquid: le stampe del 2024–2026 non sono recuperabili da endpoint pubblici (solo 4 eventi coperti in QC1;
  nessuno nel 2022–2023). Non determinabile dalla storia.
- La vendita allo scoperto sulle venue dove il fatto vive (Binance spot o margine, Bybit, OKX) per un cliente SEE: non
  verificata, e per le monete in ritiro probabilmente impossibile (il margine viene ritirato prima).
- `releaseDate` come istante di visibilità (dedotto dai prezzi in annreact, non documentato); la latenza reale
  dell'utente (`annwatch` non ancora fatto girare sul campo).
- Omonimi di ticker fra Binance e Kraken (confronto per sigla).
- Le cifre di C1 valgono per chi entra esattamente 30 s dopo: 27 eventi su 40 non avevano scambi in quei 5 secondi.

## 8. Passo successivo e modello consigliato

**Lo scenario I è chiuso**: il cancello che ha deciso è G-DL1 (trasferimento sulla venue dell'utente), non C-DL. Non
ci sono varianti oneste da provare sugli stessi dati: ogni evento 2022–2026 è ora stato guardato, e il meccanismo
misurato dice che l'effetto esiste solo dove manca uno strumento per vendere, cioè proprio dove l'utente non può
vendere.

Seguendo l'ordine di `SCENARIOS_INFORMATION.md` §6 il prossimo è **D, la corsa prima delle decisioni FDA** (§7.2): lo
stadio D0 (costruire con un LLM il calendario PDUFA da EDGAR e validarlo **senza guardare un rendimento**) è lavoro
meccanico adatto a **Sonnet**; il congelamento della regola e D1 a colpo unico a **Opus 5.5**. Prima, a costo zero,
le verifiche sul conto IBKR elencate in `SCENARIOS_INFORMATION.md` §10 (margine, CFD sulle small cap, opzioni), che
decidono lo strumento di D.

## 9. Riprodurre

Dalla cartella `backend/` (dipendenze: `pip install scipy httpx pyarrow pytest`):

```bash
python -m crypto.delistreact events          # tabella eventi dai soli metadati (rifiuta dopo la pre-registrazione)
```

```bash
python -m crypto.delistreact fetch e0 && python -m crypto.delistreact e0
```

```bash
python -m crypto.delistreact fetch confirm   # solo dopo E0 superato
```

```bash
python -m crypto.delistreact confirm         # C1: rifiuta, è a colpo unico (già nel registro)
```

```bash
python -m crypto.delistreact g1-fetch && python -m crypto.delistreact g1
```

```bash
python -m pytest tests/test_crypto_delistreact.py tests/test_crypto_no_orders.py tests/test_crypto_annreact.py -q
```

```bash
python -m research.registry verify ../docs/crypto/delist/registry.jsonl
```

Registro (`docs/crypto/delist/registry.jsonl`, 9 righe, catena integra): 1 pre-registrazione, 2 E0, 3 audit,
4 emendamento 1, 5 E0 sul codice congelato, 6–7 `C1.start` e `C1` (confermative), 8 G-DL1, 9 diagnosi post hoc della
copertura. Risultati: `results/e0.json`, `e0_events.csv`, `c1_confirm.json`, `c1_events.csv`, `g1_kraken.json`,
`g1_events.csv`, `posthoc_coverage.json`. Dati per evento (barre da 1 s Binance, stampe e candele Kraken) congelati in
`quantdesk-data/delist_v1/` (ramo `research/delist-short`, `MANIFEST.json` con sha256, 340 file, 8,8 MB); in locale
sotto `backend/data/crypto/delistreact/` (ignorata da git).
