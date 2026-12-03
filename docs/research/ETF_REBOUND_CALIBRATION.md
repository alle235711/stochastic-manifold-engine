# Rimbalzo degli ETF dopo un calo brusco: calibrazione giornaliera pre-registrata (Step 1)

Data: 2026-12-02. Ramo `claude/etf-scanner-multi-venue-ngux49` (da `main` @ `b4d56b7`) in
`stochastic-manifold-engine` e in `quantdesk-data`. Nessun ordine, nessuna chiave, nessun endpoint di conto.
I file congelati restano **intatti**: `services/dislocation_hunter.py`, `automation/*`, `agent/universe_v2.csv`,
`models/holomorphic.py`, `services/support_matrix.py`, e anche `services/intraday_bars.py`, `agent/sniper/data.py`
e `requirements.txt`. Il nuovo pacchetto `backend/etf_scanner/` li importa in sola lettura.

`screener/basket.py` **non** è usato, quindi `allow_fallback` non entra mai in gioco. Nessun dato datato dal
2026-08-01 è entrato in una tabella:
- ogni finestra di richiesta e l'ultima data d'uscita passano da `research.holdout_guard.assert_development_only`
  con finestre esplicite (sviluppo fino al 2026-07-31, holdout dal 2026-08-01);
- ogni riga letta è ricontrollata e `crypto.holdout.HoldoutViolation` non è mai catturata;
- l'unica eccezione dichiarata è il controllo di connettività del §7.

Materiali:

- `docs/research/etf_rebound/registry.jsonl`: registro dello studio (`research/registry.py`, catena di hash,
  5 righe):
  1. pre-registrazione, *confirmatory*: regole di `backend/etf_scanner/study_rules.py` e sha256 di codice e catalogo,
     scritta al commit `d00205a` (albero pulito) **prima** di scaricare qualunque prezzo dello studio; copia in
     `quantdesk-data` `etf_rebound_v1/PREREG.json`, commit `1145a22` del 2026-12-02 alle 22:10:31 UTC;
  2. congelamento dei pannelli (sha256 del MANIFEST; universo; soli conteggi di eventi, nessun rendimento);
  3. calibrazione (colpo unico sui pannelli congelati);
  4. decisione (regola meccanica di selezione);
  5. diagnosi **POST HOC** delle barre degeneri.
- Codice `backend/etf_scanner/`:
  - `venues.py`, `bars.py`, `universe.py` con `data/etf_catalogue.csv`, `signals.py`;
  - `study_rules.py`, `study_daily.py` (`prereg | amend | freeze | run`);
  - test `backend/tests/test_etf_scanner_{venues,bars,universe,signals,study}.py` (80 test, dati sintetici).
  - Dipendenza `exchange_calendars==4.13.4` in `backend/requirements-etf.txt`.
- Risultati in `docs/research/etf_rebound/results/`: `tables.md` (tutte le 72 celle, le 15 celle secondarie e la
  sensibilità), `calibration.json`, `events.csv` (un evento per riga, con gli esiti), `frequency.csv` (eventi per anno),
  `posthoc_range_valid.{md,json}`.
- Dati: `quantdesk-data/etf_rebound_v1/` (ramo `claude/etf-scanner-multi-venue-ngux49`) con i pannelli Yahoo grezzi
  e aggiustati, l'universo, i report di normalizzazione e `MANIFEST.json`.

Etichette: **MISURATO** è un numero di questo studio, con il file; **DERIVATO** è aritmetica dichiarata; **POST HOC** è
qualcosa guardato dopo i numeri, che non può cambiare un verdetto.

## 0. Esito in breve

| Domanda | Risposta |
|---|---|
| Universo | **45** listing: **35 UCITS** (MSCI World, FTSE All-World, S&P 500, NASDAQ 100, EM IMI, DAX, MSCI Europe/EMU, EURO STOXX 50, FTSE 100, CAC 40, FTSE MIB, 10 settori MSCI World, 4 settori S&P 500, 6 settori STOXX 600, 2 semiconduttori, 1 obbligazionario euro) e **10 benchmark USA** senza sovrapposizioni (IWM, MDY, EFA, SOXX, XLI, XLB, XLU, VNQ, TLT, GLD). Il catalogo ha 66 listing: 3 a leva o inversi esclusi, 17 doppioni di ISIN, 1 doppione d'esposizione |
| Frequenza (regola primaria `pct_3`: chiusura ≥ 4 % sotto il massimo dividend-corretto delle 3 sedute precedenti della propria borsa) | UCITS: **2102 eventi** in 18,6 anni, **113 all'anno** sull'universo, **4,5 per listing-anno**. USA: 978 eventi, 53 all'anno, 5,3 per listing-anno. Molto raggruppati: 302 nel 2020 e 311 nel 2022 contro 15 nel 2017 (UCITS) |
| **Rimbalzo eseguibile** (acquisto all'apertura di t+1, vendita alla chiusura di t+h, lordo, [IC 90 %]) | Primaria UCITS `pct_3`, h=1: **−0,09 %** [−0,23; +0,04]; contrasto con la baseline **−0,08 %** [−0,21; +0,06]; netto −0,19 % (10 pb) e −0,59 % (50 pb). h=2: −0,03 %. h=3: +0,27 % [−0,07; +0,59], contrasto +0,20 % [−0,12; +0,52] |
| Le altre 17 celle eseguibili UCITS | Nessuna ha il contrasto con estremo inferiore > 0. Le regole normalizzate per σ (`sig_k`) a h=1 sono **negative**: `sig_2` −0,20 % [−0,36; −0,03], una debole prosecuzione del calo, non un rimbalzo |
| Superamento di +0,5 % (chiusura) | UCITS `pct_3` h=1: **33,1 %** [29,1; 37,1] contro il 21,4 % della baseline. *Ma* (POST HOC) anche le chiusure ≤ −0,5 % salgono allo stesso modo: **32,9 %** contro 21,2 %. È volatilità, non deriva: la deviazione standard raddoppia (1,76 % contro 0,89 % sulle barre valide) |
| +0,5 % toccato dal massimo (descrittivo) | 57,7 % contro 35,7 % della baseline (h=1). Il lato opposto (−0,5 % toccato dal minimo) non è stato pre-registrato né misurato |
| Ingresso al minimo di t+1 (limite superiore, **non eseguibile**) | +1,06 % [+0,93; +1,19] a h=1. Ma la baseline vale +0,53 % per costruzione (chiusura ≥ minimo): il contrasto di +0,53 % misura l'escursione del giorno, che si allarga dopo un calo, non un rimbalzo realizzabile |
| Regola di selezione pre-registrata | **Nessuna configurazione proposta** (riga 4): nessuna delle 18 celle eseguibili UCITS ha n ≥ 30 e contrasto con estremo inferiore > 0. Esito: **rimbalzo = 0 ± 0,15 %** a una seduta |
| USA (solo riferimento) | `pct_3` h=1 +0,17 % [−0,02; +0,34], quasi tutto da 2008–2009 (+0,61 % e +0,53 %); `pct_5` h=3 +0,33 % [+0,03; +0,63], contrasto +0,26 % [−0,03; +0,56]. Con 87 prove il livello di Bonferroni è 0,00115: nessuna cella si avvicina |
| Trend regolare a 12 mesi (split secondario) | Nessuna differenza: trend regolare −0,08 % [−0,30; +0,14] (n=630), non regolare −0,13 % [−0,29; +0,03] (n=1205), h=1 |
| Settore contro indice ampio | Ampio −0,04 % [−0,20; +0,12], settoriale −0,12 % [−0,27; +0,02], h=1 |
| Qualità dei dati | Conferma con i gemelli (stesso ISIN e stessa valuta): 3 eventi `pct_3` su 2102 non confermati. **POST HOC**: molte barre Yahoo europee dei primi anni sono degeneri (O=H=L=C; §5). Rifatto il calcolo sulle sole barre valide, la primaria resta **−0,10 %** [−0,25; +0,05] |

**In una frase.** Su ETF liquidi UCITS e USA, dal 2008 a luglio 2026, un calo del 4 % in 2–5 sedute capita spesso:
circa 4–6 volte per listing all'anno, 110–160 volte all'anno sull'universo. Non è seguito da un rimbalzo misurabile
comprando all'apertura del giorno dopo: la media è zero entro ±0,15–0,3 % lordo. La quota di uscite sopra +0,5 % sale
dal 21 % al 33 %, ma solo perché sale nella stessa misura la quota sotto −0,5 %.

## 1. Domanda e regola (pre-registrate)

La domanda è dell'utente e va misurata, non difesa: dopo un calo brusco di un ETF liquido, quanto spesso capita e
quanto rende una posizione lunga aperta la seduta dopo e chiusa 1, 2 o 3 sedute dopo? Quanto spesso supera +0,5 %?

Tutto è in `study_rules.py`, hashato nella riga 1.

- **Evento (visto alla chiusura di t, causale).**
  - Riferimento: $\mathrm{ref}_k(t)=\max_{s\in[t-k,t-1]}\bigl(C_s - D(s,t]\bigr)$, con $C$ la chiusura grezza (aggiustata
    solo per gli split) e $D$ i dividendi in contanti con ex-data in $(s,t]$. Un dividendo da solo non è un calo
    (test `test_dividend_alone_is_not_a_drop_on_raw_prices`).
  - `pct_k`: $1-C_t/\mathrm{ref}_k(t)\ge 4\,\%$ con $k\in\{2,3,5\}$.
  - `sig_k`: $\ln(C_t/\mathrm{ref}_k)/\sqrt{k\hat\sigma^2}\le-2{,}5$, con $\hat\sigma^2$ l'EWMA (λ 0,94, 20 valori
    d'innesco) dei rendimenti logaritmici con dividendo, nota a $t-k$. È la funzione `agent.sniper.levels.ewma_forecast`:
    il programma ricalcola σ̂ con quella funzione a ogni evento e si ferma se differisce (`study_daily.scan`).
  - Le sedute sono quelle della borsa del listing (exchange_calendars); tutte le $k$ chiusure devono essere valide.
- **Declustering.** Per listing e definizione, le 5 sedute dopo un evento non possono portarne un altro.
- **Finestra dei segnali.** Dal 2008-01-02 all'ultima seduta $t$ con $t+3\le$ 2026-07-31 sulla propria borsa
  (2026-07-28 per XETRA e NYSE). Tutto il periodo prima del taglio è in-sample, su istruzione dell'utente.
- **Esito.**
  - Formula: $R_h=(C_{t+h}+D(t+1,t+h])/E-1$. Un dividendo con ex-data in $t+1$ non spetta a chi compra in $t+1$.
  - $E$ è l'**apertura** di $t+1$ (`oc`, eseguibile: ordine al meglio deciso dopo la chiusura di $t$) oppure il
    **minimo** di $t+1$ (`lc`, non eseguibile: limite superiore).
  - L'esito vale solo se l'apertura è in $[L,H]$, il minimo è > 0 e $C_{t+h}$ è valida. Un prezzo mancante o raffermo
    rende l'esito non valutabile (contato, mai sostituito).
- **Baseline.** Lo stesso $R_h$ su ogni seduta valutabile della stessa popolazione e finestra in cui la definizione non
  scatta. Contrasto = media eventi − media baseline.
- **Statistica.**
  - Bootstrap a grappoli per settimana ISO (eventi di ETF diversi nella stessa settimana formano un grappolo),
    B = 4000, seme 20261202, IC 90 %; codice `research.bad_news.stats` riusato invariato.
  - 72 celle (2 popolazioni × 6 definizioni × 2 ingressi × 3 orizzonti) più 15 celle secondarie: K = 87, livello di
    Bonferroni 0,10/87.
- **Primaria.** UCITS, `pct_3`, `oc`, h=1, contrasto.
- **Selezione.** Tra le 18 celle UCITS `oc` con n ≥ 30 e contrasto con estremo inferiore > 0, quella con l'estremo
  inferiore più alto di (media − 10 pb). Se nessuna si qualifica, il risultato è nullo. Il superamento di +0,5 % non
  seleziona mai: è solo riportato.

## 2. Universo e dati

- **Catalogo** (`etf_catalogue.csv`, 66 listing).
  - ISIN con cifra di controllo verificata (Luhn).
  - Nomi verificati su due fonti: ISIN→nome con OpenFIGI e meta-dati del grafico Yahoo.
  - Errori trovati e corretti prima della riga 1:
    - XLI aveva la cifra di controllo errata;
    - DBPK.DE è l'S&P 500 2x inverso;
    - C40.PA ora è il CAC 40 ESG, quindi si usa CAC.PA;
    - VVSM.DE, SMH.L e VWCE.MI non esistono su Yahoo.
- **Filtri, in ordine.**
  1. Esclusione di leva e inversi: LQQ.PA, XS2L.MI, XSD2.L.
  2. Tipo di quotazione ETF e valuta coerente con il catalogo (GBX = GBp).
     - Fonte: `services.ticker_lookup.validate_ticker`, che stavolta ha risposto per tutti; il fallback sui meta-dati
       del grafico non è servito.
     - Cache locale di 30 giorni in `backend/data/etf_scanner/quote_type_cache.json`.
  3. Doppioni di ISIN.
     - Priorità ai listing in EUR; tra questi vince il più liquido per mediana di chiusura × volume sulle ultime 250
       sedute prima del taglio.
     - Hanno vinto sempre gli XETRA, tranne SEME.MI su SEME.PA.
  4. Doppioni d'esposizione (un fondo per indice): VUSA.DE cede a SXR8.DE (S&P 500).
- **Fonte.** Yahoo, barre giornaliere grezze (`auto_adjust=False` con dividendi) per eventi ed esiti; aggiustate solo per
  lo split di trend. Il prelievo usa `MultiVenueYahooSource` (`fetch_with_retry` di `agent.data.market_cache`, suffisso
  conservato, nessun passaggio per `yahoo_symbol`).
- **Normalizzazione** sul calendario della borsa del listing:
  - 111 righe fuori seduta scartate;
  - 569 sedute mancanti lasciate vuote;
  - 2077 righe raffermo (volume 0 con O=H=L=C uguali alla chiusura precedente) messe a NaN;
  - 2 riparazioni di glitch ×100.
- **Copertura.** Molti UCITS iniziano tardi: settori Xtrackers 2016–2017, settori S&P 500 iShares 2015, VWCE 2019,
  SMH.MI 2020, SEME.MI 2021. Il listing-anno è quindi la misura giusta della frequenza.
- **Esposizione.** UCITS 117 531 sedute-listing (466 listing-anni) per `pct_3`; USA 46 710 (185 listing-anni).

## 3. Frequenza (MISURATO, `frequency.csv`)

Eventi per anno, regola primaria `pct_3`:

| | 2008 | 09 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 | 21 | 22 | 23 | 24 | 25 | 26 (gen–lug) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| UCITS | 140 | 96 | 74 | 120 | 61 | 27 | 45 | 103 | 140 | 15 | 149 | 59 | 302 | 83 | 311 | 69 | 88 | 126 | 94 |
| USA | 155 | 136 | 68 | 94 | 32 | 21 | 17 | 27 | 33 | 4 | 46 | 13 | 93 | 27 | 96 | 27 | 30 | 30 | 29 |

Per definizione (eventi; all'anno sull'universo; per listing-anno):

| | pct_2 | pct_3 | pct_5 | sig_2 | sig_3 | sig_5 |
|---|---|---|---|---|---|---|
| UCITS | 1496; 81; 3,2 | 2102; 113; 4,5 | 2898; 156; 6,3 | 1584; 85; 3,4 | 1342; 72; 2,9 | 1072; 58; 2,3 |
| USA | 686; 37; 3,7 | 978; 53; 5,3 | 1332; 72; 7,2 | 554; 30; 3,0 | 484; 26; 2,6 | 398; 21; 2,1 |

Gli eventi `pct` si concentrano nelle crisi (2008, 2011, 2020, 2022). Gli eventi `sig` sono più uniformi negli anni,
perché la soglia si adatta alla volatilità.

## 4. Rendimenti (MISURATO, `tables.md`)

Ingresso eseguibile (`oc`), UCITS, lordo, % [IC 90 %]. Il contrasto è rispetto alla baseline.

| def | h | n | media | IC 90 | mediana | p05..p95 | min..max | ≥ +0,5 % (base) | contrasto | IC 90 |
|---|---|---|---|---|---|---|---|---|---|---|
| **pct_3** | **1** | 2084 | **−0,09** | [−0,23; +0,04] | 0,00 | −2,76..+2,23 | −17,0..+10,7 | 33,1 (21,4) | **−0,08** | [−0,21; +0,06] |
| pct_3 | 2 | 2077 | −0,03 | [−0,29; +0,21] | +0,10 | −4,29..+3,98 | −19,4..+15,3 | 42,3 (34,1) | −0,06 | [−0,30; +0,18] |
| pct_3 | 3 | 2071 | +0,27 | [−0,07; +0,59] | +0,42 | −5,57..+5,42 | −19,2..+18,3 | 49,0 (39,2) | +0,20 | [−0,12; +0,52] |
| pct_2 | 3 | 1473 | +0,33 | [−0,11; +0,76] | +0,37 | −5,95..+6,58 | −19,2..+22,8 | 49,3 (39,4) | +0,26 | [−0,16; +0,69] |
| pct_5 | 1 | 2874 | −0,12 | [−0,25; −0,00] | 0,00 | −2,71..+2,00 | −11,3..+10,7 | 30,6 (21,0) | −0,11 | [−0,24; +0,01] |
| sig_2 | 1 | 1581 | −0,20 | [−0,36; −0,03] | −0,04 | −2,55..+1,97 | −17,0..+20,5 | 26,2 (21,8) | −0,19 | [−0,34; −0,02] |
| sig_3 | 1 | 1336 | −0,16 | [−0,34; +0,01] | −0,04 | −2,58..+1,94 | −14,1..+9,7 | 26,6 (21,8) | −0,16 | [−0,33; +0,01] |
| sig_5 | 1 | 1071 | −0,20 | [−0,40; +0,01] | 0,00 | −2,96..+2,02 | −9,8..+4,9 | 27,7 (21,8) | −0,19 | [−0,39; +0,01] |

Netto: con 10 pb andata e ritorno la primaria vale −0,19 %; con 50 pb (biglietto retail da 1000 €) −0,59 %. La cella
migliore, `pct_2` h=3, vale +0,23 % e −0,17 %. Tutte le 36 celle per popolazione sono in `tables.md`.

Media per anno della primaria: va da −0,62 % (2016) a +0,50 % (2014) senza uno schema. Il 2020 vale −0,45 % su
302 eventi.

**Superamento di +0,5 %.** Dopo un evento la quota di chiusure sopra +0,5 % sale di 10–12 punti a ogni orizzonte. Il
POST HOC del §5 mostra che sale allo stesso modo la quota sotto −0,5 %: UCITS `pct_3` h=1 33,1 % contro 32,9 %, baseline
21,4 % contro 21,2 %; USA 40,3 % contro 35,6 %, baseline 25,8 % contro 23,7 %.

**Ingresso al minimo (`lc`).** +1,06 % [+0,93; +1,19] a h=1 (UCITS `pct_3`), +1,68 % negli USA. Non è eseguibile: il
minimo di t+1 si conosce solo alla chiusura. La baseline vale già +0,53 % e +0,73 %, perché la chiusura sta sempre
sopra il minimo del giorno. È il valore di un'informazione che nessuno ha.

## 5. Qualità dei dati

- **Conferma con i gemelli (pre-registrata, sensibilità).**
  - Regola: un evento su EUNL.DE è confermato se SWDA.MI o IWDA.AS (stesso ISIN, stessa valuta) mostrano almeno metà
    del calo nella stessa data.
  - Esito, `pct_3`: 371 confermati, **3 non confermati**, 1728 senza gemello (i fondi settoriali hanno un solo listing
    in EUR).
  - Senza i non confermati, le celle cambiano di meno di 0,01 punti.
- **Barre degeneri (POST HOC, riga 5, `posthoc_range_valid.py`).**
  - Dopo il calcolo è emerso che la primaria ha mediana esattamente 0,00 perché 192 eventi hanno $R_1 = 0$ esatto,
    di cui 140 nel 2008.
  - Causa: in quei giorni la barra Yahoo è degenere (apertura = massimo = minimo = chiusura). Succede per:
    - tutto il 2008 dei listing iShares DE (EX\*.DE), CAC.PA e IMIB.MI;
    - il 50–90 % dei primi anni di quasi tutti i listing XETRA;
    - circa lo 0 % dal 2017;
    - mai sui listing USA.
  - In quei giorni l'apertura e il minimo non sono prezzi reali.
  - Calcolo rifatto tenendo solo eventi e sedute di baseline con barre $H>L$ in t+1..t+h:
    - primaria **−0,10 %** [−0,25; +0,05] (n=1902), contrasto −0,09 % [−0,24; +0,06];
    - h=3 +0,29 % [−0,06; +0,62], contrasto +0,21 % [−0,14; +0,55];
    - deviazione standard dell'esito a h=1: 1,76 % contro 0,89 % della baseline.
  - Il verdetto non cambia.
  - Conseguenza pratica per lo Step 2: le aperture Yahoo dei listing europei prima del 2017 non vanno usate come
    prezzi di esecuzione. Il codice va aggiornato perché `open_ok` escluda le barre con $H = L$; oggi le accetta.

## 6. Cosa significa per lo scanner (DERIVATO)

- **Nessun vantaggio in media dal "comprare il calo".** Comprare all'apertura dopo un calo del 4 % in 3 sedute non ha
  un vantaggio medio distinguibile da zero a 1–3 sedute. L'estremo superiore dell'IC a una seduta è +0,04 %, sotto
  qualunque costo realistico.
- **Il tasso di superamento di +0,5 % non va usato per valutare l'idea.** Sale perché sale la volatilità, in modo
  simmetrico. Una regola di presa di profitto a +0,5 % senza un margine medio positivo sposta il profilo dei rendimenti,
  non il loro valore atteso.
- **Il filtro del trend regolare non cambia niente.**
- **Le regole σ-normalizzate puntano dalla parte opposta.** A una seduta sono leggermente negative (prosecuzione),
  ma non sopravvivono a Bonferroni (t ≈ −2, contro il 3,05 richiesto).
- **Holdout.** La regola di selezione non propone nulla, quindi non c'è una configurazione da confermare sul holdout
  (dal 2026-08-01). Il holdout resta intatto per un'eventuale domanda diversa, pre-registrata di nuovo.
- **Il codice resta utile per lo Step 2.** Venue, calendari, barre multi-borsa, `minutes_to_close`,
  `provisional_drawdown` per il calo intraday e la cache del tipo di quotazione servono a uno scanner live anche se
  questa ipotesi di rimbalzo è nulla.

## 7. Dichiarazioni

- **Sguardi precedenti** (elencati in `PRIOR_LOOKS`, hashati nella riga 1):
  - QC-D1: azioni S&P 500, +15,6 pb;
  - `BAD_NEWS_REBOUND`: SPDR settoriali, 13 eventi;
  - il binario chiuso della governance Track B "rimbalzo dopo cattive notizie". Questo studio **non** lo riapre: non
    condiziona sulle notizie, usa solo ETF diversificati, è etichettato come calibrazione ed è fuori dalle venue di
    Track B;
  - un controllo di connettività eseguito prima della riga 1 ha scaricato le ultime 10 barre giornaliere
    (2026-11-18..12-02, dopo il taglio) di SWDA.MI, SXR8.DE e SPY e ne ha stampato le ultime due righe. Le richieste
    di meta-dati hanno letto 4–5 barre di gennaio 2020 (e gennaio 2023 per dieci ticker). Nessun rendimento, calo o
    evento è stato calcolato da quelle barre.
- **Calendari.** La premessa "24 dicembre mezza giornata su XETRA/MIL" è **falsa** in exchange_calendars 4.13.4:
  - XETRA e Borsa Italiana sono **chiuse** il 24 e il 31 dicembre;
  - Borsa Italiana è chiusa anche a Ferragosto;
  - le mezze giornate sono LSE (chiusura 12:30) ed Euronext (14:05) il 24 e il 31 dicembre, e NYSE (13:00) il
    24 dicembre e il venerdì dopo il Ringraziamento.
  - I test fissano questi fatti (`test_etf_scanner_venues.py`).
- **Sopravvivenza.** Il catalogo è una lista di ETF vivi il 2026-12-02: chiusi e fusi mancano. Per gli ETF di grandi
  emittenti l'effetto è piccolo, ma il bias va a favore dei sopravvissuti.
- **Yahoo.** I prezzi europei non sono stampe di borsa verificate (§5). I massimi usati per il "toccato" sono
  descrittivi.
- **quoteSummary.** In una sessione precedente `Ticker.info` e `validate_ticker` erano limitati per frequenza
  (`YFRateLimitError`). `universe.lookup_chart_meta` (meta-dati del grafico) è il fallback; in questo congelamento non
  è servito.
- **Dove sta il codice.** Il push sul repository del codice non è stato autorizzato da questa sessione. I commit di
  `stochastic-manifold-engine` sono locali e consegnati come patch. L'ancora temporale esterna della pre-registrazione
  è il commit `1145a22` di `quantdesk-data`, spinto prima di qualunque prezzo dello studio.
- **Secondo modello.** Il controllo da parte di un secondo modello, in un'altra sessione, previsto dal protocollo prima
  di promuovere un risultato, **non** è stato fatto. Il risultato è nullo e non viene promosso.

## 8. Riprodurre

Da `backend/`, con `pip install -r requirements-etf.txt`:

```bash
../venv/bin/pytest tests/test_etf_scanner_*.py tests/test_sniper_neutrality.py -q
# i pannelli congelati: quantdesk-data etf_rebound_v1/ -> backend/data/etf_scanner/etf_rebound_v1/ (o ETF_REBOUND_DATA)
../venv/bin/python -c "from etf_scanner import study_daily as SD; SD.load_frozen()"   # verifica gli sha256
../venv/bin/python -m research.registry verify   # registro generale; quello dello studio:
../venv/bin/python -c "from research import registry; print(registry.verify('../docs/research/etf_rebound/registry.jsonl'))"
```

`run` è a colpo unico: si rifiuta se la riga di calibrazione esiste già. Per riprodurre i numeri su una copia, usare
un registro temporaneo con le stesse righe 1–2 (`SD.run(path=..., root=..., results=...)`).
