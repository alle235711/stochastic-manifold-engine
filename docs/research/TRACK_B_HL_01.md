# Track B — Hyperliquid, esplorazione 01 (dati anteriori al 2026-08-01)

Data: 2026-11-28. Ramo `research/track-b-hl-01` (da `main` @ `d5b90c4`), stesso ramo in `quantdesk-data`. Nessun
ordine, nessuna chiave, nessun endpoint di conto; nessuna modifica a `CLAUDE.md`, a `backend/agent/`, ai pacchetti
esistenti (tranne nessuno: il codice nuovo è tutto in `backend/crypto/hlb/`), ai protocolli congelati o ai registri
di altri studi. Nulla con timestamp ≥ 2026-08-01T00:00:00Z è stato richiesto, letto o usato (§2.3).

> **ERRATA (post-audit, 2026-12-02).** Questo documento è stato sottoposto all'audit di un secondo modello:
> `docs/research/track_b_hl_01/AUDIT.md` (PR #53, unita a `main`). Il corpo qui sotto non è stato riscritto; le
> correzioni sono nell'audit (tabella dei verdetti e §0–§6).
>
> - **Track A.** §1 (iii) e la prima riga del registro dello studio (`scope.track_a`; è la «riga 0» nell'audit, la «riga 1»
>   in questo documento) leggono Track A come il protocollo in avanti di `X2_2027`: è un **errore di lettura**. Track A è il
>   **carry del funding coperto su BTC/ETH** (sezione «Governance della ricerca: due binari» di `CLAUDE.md`), non `X2_2027`.
>   Nessun effetto sul lavoro (`AUDIT.md` §0.1), ma la riga del registro è immutabile e riporta la lettura sbagliata: va
>   citata come errata.

Materiali:

- registro con catena di hash `docs/research/track_b_hl_01/registry.jsonl` (formato e strumento
  `backend/research/registry.py`; `python -m research.registry verify <file>`);
- pre-registrazioni `prereg_phase0.py` (riga 1), `prereg_phase1.py` (riga 2) e le successive (§4);
- codice `backend/crypto/hlb/` (scaricatore, archivio, caricatore con il taglio, motore puro, studio), test
  `backend/tests/test_hlb_{cutoff,engine,tardis}.py`;
- fonti con URL, citazione e stato **VERIFICATO / NON VERIFICATO / NON TROVATO**: `track_b_hl_01/sources/hyperliquid.md`
  (documentazione della venue), `track_b_hl_01/sources/data_sources.md` (inventario delle fonti storiche);
- risultati `track_b_hl_01/results/*.json`; derivati compatti in `quantdesk-data/track_b_hl_01_v1/` con lo script che li
  rigenera (`export_derivatives.py`).


## 0. Esito in breve

**Nessuna inefficienza promossa.** 127 prove registrate prima di essere valutate (più 18 valutazioni di sensibilità
non usate per scegliere), in sei famiglie; nessuna supera la regola di promozione fissata nella riga 2 del registro,
quindi **la convalida (2026-01-01 → 2026-07-31) non è stata eseguita e resta intatta**, e non c'è nessuna bozza di
pre-registrazione per il test sui dati dal 2026-08-01. Una pista concreta resta aperta (H5, sotto), da sottoporre
all'audit di un secondo modello prima di qualunque uso della convalida.

| Famiglia (registro) | Celle | Esito sulla scoperta | Termine che la chiude |
|---|---|---|---|
| H1 — ordini passivi profondi (k σ sotto/sopra la chiusura), barre a 4h (riga 2) | 54 | lordo mai reale: t massimo 2,44 (soglia 3,0); lato lungo positivo in 26/27 celle, corto negativo in 24/27; netto massimo t = 1,85 (Sharpe 1,50, DSR 0,03) | **segnale lordo**: è in parte beta di mercato (correlazione giornaliera col BTC 0,03–0,41 nelle 18 celle lunghe dei terzili medio e grande) e viene da pochi giorni (i 5 migliori fanno dal 37 % al 131 % del lordo; senza di essi t ≤ 1,72; `results/audit_support.json`); nel terzile **piccolo** la selezione avversa e lo slittamento (−7 pb/giorno) lo annullano |
| H1-T — stesso shock, entrata taker alla chiusura (riga 2, controllo) | 6 | lordo ≈ 0 (t tra −0,6 e +0,6) | **segnale**: a 4h non c'è inversione chiusura-chiusura; il lordo di H1 viene dal prezzo d'ingresso del fill passivo (markout fill → chiusura della barra) |
| H2 — ritardo dei perp piccoli dopo un grande movimento del BTC (riga 2) | 8 | lordo t ≤ 1,29; a z₀ = 3 negativo | **segnale** assente; nel terzile piccolo lo slittamento (−8 pb/giorno) supera il lordo |
| H3 — H1 su entrambi i lati, coperta in beta col BTC, detenzione 12–24 h (riga 4, post hoc) | 24 | lordo t ≤ 2,21; senza i 5 giorni migliori t ≤ 0,72 (`results/h3_round1_gross.json`) | **segnale** concentrato in pochi giorni; la copertura toglie la deriva e costa |
| H4 — H1 tenuta solo se il premio orario (libro contro oracolo) mostra una dislocazione propria della venue (riga 6, post hoc) | 16 | lordo t ≤ 2,68; netto t ≤ 1,82 | **segnale** non abbastanza forte; la diagnostica del meccanismo va nel verso atteso (§6.4) |
| **H5 — H1 su barre giornaliere** (storia intera dal 2023; riga 11, post hoc) + 2 varianti deep-through (riga 13) + 5 varianti di ottimizzazione (riga 15) | 19 | **lordo reale** nel lato lungo del terzile grande (t = 3,45 e 3,46); **netto t = 3,34 / 3,40, Sharpe 1,94 / 1,87** (IC bootstrap [1,25; 2,88]), positivo in entrambe le metà e senza i 5 giorni migliori; **DSR 0,000** con la varianza fra prove registrata (0,86 / 0,72 con 1/T; la variante "ampiezza" del giro di ottimizzazione arriva a 0,975 con 1/T, sopra la soglia, ma la regola registrata usa l'altra varianza) | **deflazione per prove multiple** (non i costi: 0,7 pb/giorno su 15 di lordo) e **coda**: il 2025-10-10 il segno peggiore intragiornaliero a esposizione unitaria è −66 %, che limita la leva di Kelly a ~1,4 e porta P(×2 in 12 mesi) a 0,03 con il modello di liquidazione registrato |

**Rispetto all'obiettivo di Track B** (×2/anno con Kelly frazionario): nessuna candidata. La cella migliore (H5,
lungo, terzili medio + grande, h = 0; variante di ottimizzazione) ha in campione Sharpe netto 2,28 e P(×2) a
f = 0,5 di 0,16 con la liquidazione registrata, 0,88 con la liquidazione valutata sulle sole chiusure (limite
ottimista, 0,47 al limite inferiore dell'IC). La differenza fra i due numeri viene da **una sola giornata**: togliendo il 2025-10-10 dalla serie, anche con la
liquidazione registrata P(×2) a f = 0,5 sale a 0,85 (0,42 al limite inferiore; `results/audit_support.json`). Quanto
quel giorno pesi davvero dipende da quanto il prezzo mark di Hyperliquid abbia seguito i minimi dell'ultimo scambio: è la prima cosa da
misurare (§9), con i dati `asset_ctxs` a pagamento.

**Che cosa è stato possibile vedere e che cosa no.** Con dati gratuiti la storia di Hyperliquid prima del taglio è a
4 ore dal 2024-08-17 (limite di 5000 candele) e giornaliera dal 2023; niente sotto l'ora nella scoperta. La
microstruttura per cui la venue è peculiare (priorità di cancellazioni e ALO dentro il blocco, oracolo e mark che non
seguono i minimi del libro, code sottili) **non è osservabile** a 4 ore: le ipotesi qui misurano solo i suoi effetti
aggregati. "Nessuna inefficienza trovata" vale per queste risoluzioni e queste famiglie.

## 1. Perimetro e governance (che cosa è stato letto e che cosa no)

- **La sezione "Governance della ricerca: due binari" citata nel compito non esiste** in `CLAUDE.md` su `main`
  (`d5b90c4`) né su alcun ramo del repository (ricerca su tutti i rami e nei messaggi di commit). Ne seguono tre
  scelte, dichiarate nella riga 1 del registro: (i) i filoni chiusi sono presi da `CLAUDE.md` e dalla tabella di
  chiusura di `DIRECTION_NEXT_2.md` §1 più i rapporti successivi (`BAD_NEWS_REBOUND`, `X2_2027`, `X2_2027_GRID`);
  (ii) i "due filoni riapribili" non sono identificabili, quindi **nessun filone è stato usato come riapertura**;
  (iii) Track A è letto come il protocollo in avanti di `X2_2027` (indice a leva + carry come rendimento della
  liquidità): non è stato toccato, e il suo registro (`x2_2027/registry.jsonl`, il più recente del repository) non è
  stato usato; questo studio ha una catena propria con lo stesso strumento, come ogni studio del progetto.
- Il dataset `quantdesk-data/direction_next_hl_v1` non è stato aperto: la sua parte B è sigillata per la conferma di
  un altro studio. I dati di questo studio sono stati riscaricati dall'API pubblica.
- Il pacchetto nuovo `backend/crypto/hlb/` rispetta i confini di `tests/test_crypto_no_orders.py` (nessun ordine,
  nessuna chiave, nessun host di trading): l'unica POST è `crypto.thinbook.net.hyperliquid_info`, con la lista
  bianca di sola lettura `meta`, `fundingHistory`, `candleSnapshot`.

## 2. Inventario delle fonti storiche (Fase 0, prima di scegliere le ipotesi)

Dettaglio con citazioni in `track_b_hl_01/sources/data_sources.md`; qui la sintesi per la finestra utile
(≤ 2026-07-31).

| Fonte | Profondità prima del taglio | Granularità | Buchi noti | Costo | Credenziali | Licenza |
|---|---|---|---|---|---|---|
| API `info` Hyperliquid, `candleSnapshot` | **solo le ultime 5000 candele per intervallo** (VERIFICATO): 4h dal 2024-08-17T08:00 per le monete attive (misurato su BTC: 4282 barre fino al 2026-07-31T20:00); 1h solo dal 2026-05-04; ≤ 15m nulla; 1d storia intera. Le monete la cui vita intera sta in 5000 barre (quasi tutte ritirate) arrivano fino al 2022-11-30 | o, h, l, c, v (base), n (scambi) | barre senza scambi omesse | gratis | nessuna | API pubblica; Termini d'uso riferiti all'interfaccia web (NON VERIFICATO per l'uso via API) |
| API `info`, `fundingHistory` | storia intera, oraria | `fundingRate`, `premium`, `time` | — | gratis; 500 righe per risposta (misurato), peso 20 + 1 ogni 20 righe | nessuna | come sopra |
| API `info`, `meta` | **corrente** (metadati) | `szDecimals`, `maxLeverage`, `marginTables`, `isDelisted` | perp rimossi dall'universo invisibili (nessuno noto: l'indice dell'attivo è stabile) | gratis | nessuna | come sopra |
| S3 `hyperliquid-archive` (ufficiale) | `l2Book` dal 2023 a ~2025-04-13 (fonte secondaria), `asset_ctxs` giornaliero | 2 istantanee/s (secondaria) | "data may be missing" (VERIFICATO) | *requester pays*, us-east-1, 0,09 $/GB oltre 100 GB/mese gratuiti: `asset_ctxs` 2024-08 → 2026-07 ≈ 0–4 $; `l2Book` di 50 monete ≈ 65 $ verso internet, 0 $ dentro AWS (stime su dimensioni ipotizzate) | **AWS** | non letta |
| S3 `hl-mainnet-node-data` (ufficiale) | fill dal 2025-03-22 circa (fonte secondaria) | per fill | — | ap-northeast-1, 0,114 $/GB: ≈ 23–30 $ verso internet | **AWS** | non letta |
| Tardis.dev | dal **2024-10-29**; trades, quotes, book 5/25 livelli, L2 incrementale, derivative ticker; nessuna liquidazione | tick | — | gratis **solo il primo giorno di ogni mese** (VERIFICATO); piani 350–3000 $/mese | nessuna per i campioni | uso interno/ricerca, niente ridistribuzione (VERIFICATO) |
| Coinalyze | intraday 1500–2000 punti, giornaliero lungo | 1m–1d | copertura HL NON VERIFICATA | gratis | chiave gratuita | citazione |
| Dune, Allium, Kaiko/Amberdata, CoinGlass | varie | — | — | a pagamento o accesso enterprise | account | — |

Conseguenze, scritte prima delle ipotesi:

1. **L'unica griglia intraday gratuita che copre la scoperta è quella a 4 ore** (2024-08-17 → 2026-07-31). L'1h cade
   tutta nella convalida, e ≤ 15m non esiste prima del taglio: la microstruttura sotto l'ora (code, cancellazioni,
   priorità dentro il blocco) **non è osservabile** con dati gratuiti.
2. **Tardis**: i campioni gratuiti esistono, ma dall'IP di questo sandbox ogni download risponde HTTP 429 codice 277
   ("This account has reached its data transfer limit", nuovo tentativo fra ~27 giorni). Nessuna calibrazione
   tick-a-tick di spread, latenza e nozionale oltre il livello è stata possibile; i parametri di slittamento sono
   quelli dichiarati nella riga 1 (§3). Le stime OHLC dello spread (Abdi–Ranaldo) su barre a 4 ore sono
   inservibili (metà dei mesi-moneta a zero, p75 = 60 pb anche nel terzile liquido) e non sono state usate.
3. **S3 ufficiale**: chiede credenziali AWS. Secondo la regola del compito mi sono fermato su questa fonte: stima e
   domanda all'utente nel §9; tutto il resto usa solo fonti gratuite.

**Bias di sopravvivenza dei metadati correnti** (dichiarato): `meta` di oggi contiene 235 perp, 56 ritirati, tutti con
candele a 4h; `maxLeverage` e le tabelle di margine sono quelli **di oggi**, non quelli del tempo dello scambio (la leva
massima di una moneta cambia nel tempo: il limite di leva del §7 può essere sbagliato in entrambe le direzioni). Un perp
ritirato prima del 2024-08 e rimosso dall'universo non sarebbe visibile; l'indice stabile degli attivi lo rende
improbabile ma NON VERIFICATO.

## 3. Costi ed esecuzione del conto vero (Fase 0, riga 1)

Fonti: `track_b_hl_01/sources/hyperliquid.md` (lette oggi, 2026-11-28).

| Voce | Valore usato | Stato |
|---|---|---|
| Commissioni perp, tier 0 (volume a 14 giorni ≈ 0) | **maker 0,015 %, taker 0,045 %** per lato | VERIFICATO oggi (uguale alla riga 1: nessun emendamento) |
| Sconti (solo sensibilità etichettata) | referral −4 % sui primi 25 M$; staking da −5 % (>10 HYPE) a −40 % (>500k HYPE) | VERIFICATO |
| Slittamento taker | mezzo spread + movimento nella latenza, per terzile di liquidità: **piccolo 30 pb, medio 15 pb, grande 5 pb**; sensibilità ×0,5 e ×2 | parametro dichiarato (nessun dato tick) |
| Funding | tasso orario reale di ogni ora di detenzione, lungo paga se positivo; dentro la barra di riempimento di un ingresso maker solo se è un costo | formula VERIFICATA; tetto 0,5 %/h |
| Margine | margine incrociato; margine iniziale = nozionale / leva; mantenimento = metà del margine iniziale alla leva massima (tiered) | VERIFICATO |
| Liquidazione | quando il segno peggiore della giornata (tutte le posizioni al loro estremo contemporaneamente, prezzi dell'ultimo scambio, più severi del prezzo mark) scende sotto il mantenimento, il capitale va a **zero** (backstop: il mantenimento non viene restituito; nessuna commissione di liquidazione) | VERIFICATO (regola), modello pessimista |
| Ordine minimo, passi | 10 $; prezzo a 5 cifre significative e ≤ 6 − `szDecimals` decimali (interi sempre ammessi); quantità a `szDecimals` | VERIFICATO |
| Limiti per indirizzo | 1 richiesta per USDC scambiato + 10 000 iniziali; cancellazioni min(limite + 100 000, 2 × limite); un lotto di n ordini conta n | VERIFICATO; per le regole a 4 ore (≤ ~100 ordini e cancellazioni ogni 4 ore) non vincola |
| Latenza | casa (Italia → Tokyo, RTT ~220 ms, fonte secondaria) ≈ 0,5–0,6 s dall'invio al libro; VPS a Tokyo (Lightsail 0,5–1 GB: 5–7 $/mese, VERIFICATO) ≈ 0,2–0,4 s (mediana co-locata 0,2 s, p99 0,9 s; ALO/cancellazione ~380 ms: VERIFICATO) | server in AWS ap-northeast-1 da fonte terza; la documentazione dice solo che il nodo della Foundation è in apne1-az1 |

**Ordine dentro il blocco** (VERIFICATO, `hypercore/order-book`): "1. Actions that do not send GTC or IOC orders to any
book 2. Cancels 3. Actions that send at least one GTC or IOC". Un ALO (*post-only*) e una cancellazione inviati
all'istante *t* vengono eseguiti prima di un IOC/GTC inviato allo stesso istante, su più blocchi. Uso nel modello di
fill: un ordine passivo piazzato all'apertura della barra entra nel libro **prima** di un ordine aggressivo arrivato nel
suo stesso blocco; si perdono solo gli attraversamenti avvenuti nei blocchi precedenti al suo arrivo (≤ 0,6 s su
14 400 s di barra: distorsione non misurabile con candele a 4 ore, dichiarata). La priorità delle cancellazioni non è
usata: nessuna regola registrata cancella dentro la barra.

**Regola di fill maker** (riga 1): un ALO a prezzo *L* è eseguito solo se la barra stampa **strettamente oltre** *L* di
almeno un tick (mai al tocco); l'ALO è rifiutato se il primo scambio della barra è già oltre il limite (VERIFICATO: un
ALO che incrocerebbe viene cancellato, `BadAloPx`). In priorità prezzo-tempo (VERIFICATO) una stampa sotto *L* consuma
tutte le offerte ≥ *L*, quindi l'ordine è eseguito **qualunque sia la sua posizione in coda** (coda conservativa = in
fondo). Il limite di questa regola con le candele: se il nozionale scambiato oltre il livello è minore dell'ordine, il
riempimento reale è parziale; senza dati tick lo si controlla con la variante "deep-through" (la barra deve andare
oltre il limite di 0,5σ), richiesta a ogni candidata (riga 2).

**Selezione avversa**: misurata con i markout condizionati al riempimento, orizzonti fissati nella riga 1: dal fill alla
chiusura della barra di fill (mk0), poi +1, +3, +6 barre (4, 12, 24 ore).

## 4. Metodo

- **Divisione** (riga 1): scoperta = barre chiuse prima del 2026-01-01; convalida = 2026-01-01 → 2026-07-31 (7 mesi,
  la parte finale), letta una volta sola per le candidate congelate. Il caricatore restituisce la convalida solo con
  l'hash di una riga del registro marcata `frozen: true`.
- **Finestra effettiva di scoperta**: il pannello parte per tutte le monete dal 2024-08-17T08:00 (prima di quell'istante
  ci sarebbero solo le monete la cui vita sta in 5000 barre, cioè quasi solo monete poi ritirate: un universo a
  sopravvivenza rovesciata). Con 30 giorni di riscaldamento delle feature, la serie giornaliera va dal **2024-09-17 al
  2025-12-31: 471 giorni**; 218 perp con candele, 204 idonei almeno una volta, mediana 125 idonei per barra (min 82,
  max 151).
- **Unità statistica**: rendimento giornaliero (UTC) netto di un libro a esposizione unitaria (K = 20 posizioni da 1/20
  del capitale, esposizione lorda ≤ 1, una posizione per moneta, ammissione casuale con seme quando in una barra
  arrivano più riempimenti dello spazio rimasto: la venue rifiuterebbe quelli senza margine), con tutti i giorni di
  calendario.
- **Test** (fissati prima): lordo "statisticamente reale" se t HAC unilaterale ≥ 3,0; netto promosso se t HAC ≥ 2,0
  **e** Sharpe deflazionato ≥ 0,95 con N = prove registrate fino a quel punto; per ogni candidata anche: variante
  deep-through con netto > 0, netto > 0 in ciascuna metà della scoperta, netto > 0 senza i 5 giorni migliori.
  Errori standard Newey–West (lag ⌊4(T/100)^{2/9}⌋); bootstrap a blocchi circolari (blocco 10 giorni, seme 20261128,
  10 000 repliche); MDE = (z₀,₉₅ + z₀,₈₀)·SE.
- **Codice e test**: contabilità di un giro costruito a mano al centesimo (lungo maker e corto taker, con funding di
  entrambi i segni dentro e dopo la barra di fill), regola di fill (tocco ≠ fill, ALO rifiutato), ammissione e tetto
  lordo, invarianza al troncamento (feature e scambi prima di B identici troncando il pannello o moltiplicando per 10 i
  prezzi dopo B), nullo martingala (lordo entro 3 SE da zero), segnale piantato (t > 3) che cade con il segnale ritardato
  o permutato, taglio alla data (richiesta, parser, caricatore), guardie del colpo unico della convalida, gamba di
  copertura, barre senza scambi, limite del segno peggiore. 60 test, tutti superati (`tests/test_hlb_*.py` più
  `tests/test_crypto_no_orders.py`).

## 5. Le prove: elenco e conteggio

Registro `track_b_hl_01/registry.jsonl`, 17 righe, catena intatta (`python -m research.registry verify`). Ogni
famiglia è registrata con le sue celle **prima** della valutazione; le righe di risultato seguono.

| Riga | Contenuto | Prove aggiunte | N cumulato |
|---|---|---|---|
| 1 | Fase 0: inventario, divisione, costi, regola di fill (prima di qualunque dato) | — | 0 |
| 2 | Fase 1: H1 (54), H1-T (6), H2 (8) | 68 | 68 |
| 3 | risultato, stadio lordo della riga 2 (indipendente dal funding) | — | 68 |
| 4 | H3 (post hoc, dopo la riga 3) | 24 | 92 |
| 5 | risultato, stadio lordo H3 | — | 92 |
| 6 | H4 (post hoc, prima di caricare i premi) | 16 | 108 |
| 7–10 | risultati: netto riga 2, netto H3, lordo e netto H4 | — | 108 |
| 11 | H5, barre giornaliere (prima di scaricarle) | 12 | 120 |
| 12 | risultato, stadio lordo H5: 2 celle con lordo reale | — | 120 |
| 13 | netto delle 2 celle + 2 varianti deep-through richieste | 2 | 122 |
| 14 | risultato, netto H5: non promosse (DSR) | — | 122 |
| 15 | giro di ottimizzazione 1 (ampiezza, uscita maker, filtro di funding, copertura) | 5 | 127 |
| 16 | risultato del giro 1: nessuna promossa | — | 127 |
| 17 | sensibilità di costo e di liquidazione (non usate per scegliere) + correzione di un errore (§10) | — | 127 |

**Totale: 127 prove** (tutte valutate, nessuna abbandonata a metà), più 18 valutazioni di sensibilità (5 varianti di
costo × 3 celle e la liquidazione sulle chiusure × 3 celle), che non cambiano regole né celle. Per il progetto nel suo
insieme `X2_2027.md` contava 188 prove fino a quel rapporto; con queste sono almeno 315.

## 6. Risultati della scoperta

Tabelle complete (ogni cella: scambi, lordo e netto in pb del capitale al giorno con t HAC, Sharpe netto annuo, DSR,
commissioni, slittamento, funding, markout mk0/mk1/mk3/mk6 per scambio) in `track_b_hl_01/results/TABLES.md`; dati
grezzi dei risultati in `results/*.json`. Unità: rendimento giornaliero del libro a esposizione unitaria (K = 20, 1/20
del capitale per posizione), quindi i pb al giorno sono già al netto del fatto che il libro è quasi sempre poco
esposto (esposizione media 0,04–0,3).

### 6.1 H1 a 4 ore: scomposizione media per lato e terzile (9 celle ciascuno, pb/giorno)

| Lato | Terzile | Lordo | di cui fill → chiusura della barra | Commissioni | Slittamento | Funding | Netto | t lordo max | t netto max |
|---|---|---|---|---|---|---|---|---|---|
| lungo | piccolo | +5,2 | +3,0 | −1,4 | −7,1 | +0,1 | −3,2 | 1,38 | 0,30 |
| lungo | medio | +11,7 | +7,4 | −1,4 | −3,5 | 0,0 | +6,8 | 2,28 | 1,78 |
| lungo | grande | +11,1 | +6,2 | −1,4 | −1,2 | −0,2 | +8,3 | 2,44 | 1,85 |
| corto | piccolo | −5,9 | −2,1 | −1,5 | −7,7 | −1,4 | −16,5 | −0,16 | −1,48 |
| corto | medio | −3,4 | +0,4 | −1,6 | −3,9 | −0,5 | −9,4 | 0,85 | 0,35 |
| corto | grande | −2,0 | +0,7 | −1,5 | −1,2 | +0,1 | −4,7 | 0,58 | 0,35 |

Letture. (i) **La tesi della capacità non regge nei dati**: il terzile piccolo, dove un conto da 1000 € non ha
concorrenti istituzionali, è il peggiore in ogni famiglia; il fill profondo nei libri più sottili è selezione avversa
(il markout dopo la barra di fill è vicino a zero o negativo) e lo slittamento d'uscita da solo (30 pb dichiarati)
supera il lordo. (ii) Il lordo del lato lungo nei terzili medio e grande viene per più della metà (56–63 %) dal tratto fill →
chiusura della barra (il rimbalzo dentro la barra dello stoppino) e per il resto dalla deriva successiva, correlata
col BTC; il lato corto perde in un periodo rialzista. (iii) H1-T (entrare dopo lo shock, a mercato) non ha lordo:
quel che c'è di H1 è il **prezzo d'ingresso** che solo un ordine passivo ottiene. (iv) Con 68 prove il massimo t = 2,44 è dell'ordine del massimo atteso sotto il nullo per 68 prove
indipendenti (≈ 2,4); le celle sono correlate (il massimo atteso è quindi più basso) ma il lato lungo contiene la
deriva di mercato, che sposta tutte le sue celle verso l'alto.

### 6.2 H2 (ritardo dopo il BTC)

Lordo positivo solo a z₀ = 2 (t ≤ 1,29) e negativo a z₀ = 3: dopo un grande movimento del BTC i perp piccoli che non
l'hanno seguito **non** lo seguono dopo (markout a 24 h fino a −190 pb). Chiusa al segnale; lo slittamento del
terzile piccolo (−7 / −8 pb/giorno) da solo basterebbe.

### 6.3 H3 (entrambi i lati, coperta)

Coprire in beta col BTC il tratto dopo la barra di fill alza il t lordo in alcune celle del terzile medio (2,21
contro 1,58 della stessa cella scoperta: toglie la varianza del mercato) ma abbassa il netto (1,08 contro 1,17) per i
costi taker della gamba di copertura; senza i 5 giorni migliori il t lordo della cella migliore è 0,72. Il markout a +6 barre positivo su entrambi i lati, che aveva motivato H3, viene da pochi eventi.

### 6.4 H4 (dislocazione contro l'oracolo) e la diagnostica del meccanismo

Lordo t ≤ 2,68, netto t ≤ 1,82: nessuna cella passa. La diagnostica dichiarata nella riga 6 (k = 3, entrambi i lati,
terzili medio e grande; rientro dopo la barra di fill = mk3 − mk0 per scambio):

| | fill con premio nel verso del fill ≤ −0,1 % | gli altri |
|---|---|---|
| quota dei fill | 9,7 % (752) | 90,3 % (6983) |
| rientro dopo la barra di fill | **+94 pb** | +18 pb |
| differenza (z per scambio, **senza** raggruppamento per giorno: sovrastimato) | +76 pb (z = 2,27) | |

Va nel verso del meccanismo (lo stoppino rientra quando il libro si è staccato dall'oracolo), ma è una statistica per
scambio con scambi raggruppati negli stessi giorni, ed è stata guardata dopo i risultati lordi: è una pista, non una
prova. Il test giusto richiede l'oracolo dentro la barra (§9).

### 6.5 H5: lo stesso meccanismo su barre giornaliere

Barre giornaliere da `candleSnapshot` (non troncate: storia intera), 227 perp, scoperta dal **2023-03-14** al
2025-12-31 (**1024 giorni**), mediana 101 idonei al giorno. Le candele dei giorni prima del lancio di ogni perp (e in
generale ogni barra senza scambi) hanno un intervallo sintetico (h > l con v = n = 0): la regola registrata ("la
barra stampa oltre il limite") le esclude, e il codice ora lo impone (§10).

| Cella (k = 2,5, lungo, terzile grande) | Scambi | Lordo pb/g (t) | Netto pb/g (t) | Sharpe netto [IC 95 %] | DSR registrato / con 1/T | Metà 1 / 2 (pb/g) | Senza i 5 giorni migliori | Deep-through: netto (t) |
|---|---|---|---|---|---|---|---|---|
| h = 0 (esce alla chiusura del giorno di fill) | 799 | 15,1 (3,45) | **14,4 (3,34)** | **1,94 [1,25; 2,88]** | 0,000 / 0,856 | 17,2 / 11,5 | 7,1 | 5,2 (1,39) |
| h = 2 (due giorni in più) | 687 | 14,8 (3,46) | **14,0 (3,40)** | **1,87 [0,94; 2,81]** | 0,001 / 0,722 | 20,1 / 8,0 | 8,5 | 7,2 (1,93) |

Per scambio (h = 0): lordo +3,86 %, di cui **+3,29 % dal fill alla chiusura dello stesso giorno**; commissioni
0,015 % + 0,047 %, slittamento 0,052 %, funding −0,069 %; netto medio +3,68 %, mediano +2,09 %, 70 % positivi; 96 monete;
tasso di fill 3,0 % degli ordini posti; quota maker 50 % delle esecuzioni (entrata passiva, uscita taker); turnover
0,078 del capitale al giorno a esposizione unitaria; markout +3,29 / +3,32 / +4,19 / +4,01 % a 0 / 1 / 3 / 6 giorni.
Drawdown massimo del libro unitario 5 %. Sensibilità (riga 17): commissioni ×1,5 → 14,2 pb/g; staking −40 % → 14,5;
referral −4 % → 14,4; slittamento ×0,5 → 14,5, ×2 → 14,2. La latenza non conta a questa risoluzione (ordini fermi per
un giorno). Nessuna liquidazione nel libro unitario.

**Perché non è promossa.** La regola della riga 2 chiede DSR ≥ 0,95 con N = prove registrate e varianza dello
Sharpe *fra le prove valutate*. Quella varianza (0,0054 al giorno, dalle 68 celle a 4h) è dominata da differenze vere
fra celle (il lato corto ha Sharpe fino a −6), non dal rumore di stima: il massimo atteso sotto il nullo diventa uno
Sharpe annuo di 3,64, irraggiungibile per qualunque cella sotto 3,6. Con la varianza nulla 1/T (prove indipendenti)
il massimo atteso è ~1,55 e la DSR di h = 0 è 0,86. **Non ho cambiato la regola dopo aver visto i numeri**: la
scelta della varianza è una domanda per l'audit (§8).

**Giro di ottimizzazione 1** (riga 15; la causa del mancato passaggio non sono i costi, quindi le leve sono ampiezza,
esecuzione e regime; la venue non è una leva per questo conto):

| Variante | Netto pb/g (t) | Sharpe | DSR registrato / 1/T |
|---|---|---|---|
| ampiezza: h = 0, terzili medio + grande | **18,4 (3,77)** | **2,28** | 0,000 / **0,975** |
| uscita maker (ALO alla chiusura, taker il giorno dopo se non eseguito) | 12,2 (3,54) | 2,07 | 0,000 / 0,875 |
| filtro: funding medio delle 24 h precedenti > 0 (lunghi affollati), h = 0 | 14,0 (3,09) | 1,84 | 0,000 / 0,781 |
| h = 2 con copertura BTC | 11,6 (3,07) | 1,91 | 0,001 / 0,743 |
| h = 2 con il filtro di funding | 13,7 (3,34) | 1,90 | 0,001 / 0,728 |

Il funding storico prima del 2024-08 è stato scaricato solo per le 57 monete che le celle del terzile grande
riempiono prima del 2024-08-31; nella variante "ampiezza" il terzile medio ha 2184 ore di funding mancante (contate
come zero: con un funding medio di −0,07 % per scambio l'effetto è ≲ 1 pb/giorno).

## 7. Metriche di crescita per le celle H5 (non candidate: descrittive, in campione)

Kelly sulla serie giornaliera netta; leva di Kelly *m\** = argmax della crescita logaritmica media empirica con
liquidazione; f ∈ {0,25; 0,5}; 10 000 cammini di 365 giorni, bootstrap a blocchi circolari di 10 giorni, seme
20261128; tetto di leva dal margine iniziale con la `maxLeverage` di oggi (4,96–6,84). "Liquidazione registrata":
capitale a zero se il segno peggiore della giornata (ogni posizione al minimo dell'ultimo scambio,
contemporaneamente) scende sotto il mantenimento. "Sulle chiusure": la stessa regola con il solo netto di fine
giornata (limite ottimista: è ciò che varrebbe se il prezzo mark non seguisse mai gli stoppini).
`results/h5_kelly_sensitivity.json`.

| Cella | Modello di liquidazione | *m\** | P(×2) f = 0,25 / 0,5 | mediana log W₃₆₅ (f = 0,5) | drawdown mediano (f = 0,5) | con la media al limite inferiore: P(×2) f = 0,25 / 0,5 |
|---|---|---|---|---|---|---|
| h = 0, grande | registrata | 1,36 | 0,000 / 0,033 | 0,32 | 3 % | 0,000 / 0,005 |
| h = 0, grande | sulle chiusure | 5,24 | 0,39 / 0,79 | 1,13 | 11 % | 0,11 / 0,34 |
| h = 2, grande | registrata | 1,35 | 0,000 / 0,036 | 0,31 | 8 % | 0,000 / 0,009 |
| h = 2, grande | sulle chiusure | 5,27 | 0,36 / 0,72 | 1,04 | 32 % | 0,04 / 0,23 |
| ampiezza (medio + grande, h = 0) | registrata | 1,50 | 0,001 / 0,159 | 0,46 | 3 % | 0,000 / 0,040 |
| ampiezza | sulle chiusure | 4,81 | 0,53 / 0,88 | 1,36 | 10 % | 0,18 / 0,47 |

Rendimento netto a esposizione unitaria: h = 0 grande **0,144 %/giorno** [IC bootstrap 0,069; 0,234], cioè
52 %/anno semplice; ampiezza 0,184 %/giorno [0,096; 0,288]. Quasi tutto il divario fra le due righe di ogni cella è il
**2025-10-10** (senza quel giorno, con la liquidazione registrata, *m\** = 4,6 e P(×2) a f = 0,5 = 0,84 per h = 0;
0,50 per h = 2; 0,85 per "ampiezza"; `results/audit_support.json`): quel giorno, a esposizione unitaria, il libro ha −12 % alla chiusura ma −66 % al punto peggiore
pessimista (gli ordini a −2,5σ si riempiono all'inizio del crollo e i minimi arrivano molto più in basso). Con margine
incrociato e leva > ~1,4 quel giorno il conto viene liquidato. La strategia è, in sostanza, **corta della coda di
continuazione dei crolli lampo**: vince quasi sempre poco, e il suo rischio sta tutto nei giorni come quello.

## 8. Convalida: non eseguita

Nessuna cella ha soddisfatto la regola di promozione registrata, quindi nessuna riga `frozen` è stata scritta e il
caricatore non ha mai restituito una riga del 2026 (le candele e il funding del 2026 sono nella cache locale, mai
caricati: `crypto/hlb/loader.py` li rifiuta senza il token di una riga congelata). Il segmento di convalida resta
utilizzabile **una volta** da una sessione successiva.

Proposta per quella sessione, **dopo** l'audit di un secondo modello (non una pre-registrazione, non congelata):
1. l'audit decide se la varianza fra prove della DSR registrata era la scelta giusta o un errore di disegno
   (nel secondo caso va dichiarato come tale, non come nuova regola favorevole);
2. se la pista sopravvive, si congela **una sola** cella (H5 lungo, k = 2,5, h = 0, terzile grande — quella
   pre-registrata nella riga 11 — oppure la variante "ampiezza", trovata nel giro di ottimizzazione) con la soglia di
   successo della riga 1 (t HAC unilaterale ≥ 1,645 sul netto della convalida);
3. potenza attesa: 212 giorni di convalida, Sharpe vero 1,9 → t atteso ≈ 1,9 · √(212/365) = 1,45, potenza ≈ 0,42;
   con Sharpe 2,3 → ≈ 0,55. Un esito negativo sarebbe poco informativo; un esito positivo giustificherebbe la bozza del
   test sui dati dal 2026-08-01 (al 2026-11-28 sono 119 giorni: potenza ≈ 0,3; per 0,8 servono ~1,7 anni a Sharpe 1,9).
4. prima ancora: misurare il prezzo mark del 2025-10-10 (§9), da cui dipende se la pista è compatibile con Track B.

## 9. Che cosa non è verificato, e che cosa servirebbe

- **Prezzo mark e oracolo dentro la giornata** (decide la leva possibile di H5 e il test diretto del meccanismo di
  H1/H4): non esiste una fonte gratuita prima del taglio. `s3://hyperliquid-archive/asset_ctxs/` (mark, oracolo,
  mid, prezzi d'impatto, funding, OI) è *requester pays*: stimato 0–4 $ una tantum per 2023-02 → 2026-07 (dimensioni
  dei file non note, NON VERIFICATO), serve un **account AWS dell'utente**. Gli istantanei `l2Book` (fino a ~2025-04,
  fonte secondaria) costerebbero ~65 $ verso internet (intervallo 21–176 $, su dimensioni dei file **ipotizzate**: NON VERIFICATO) ma
  **0 $ di trasferimento se letti da una macchina EC2 in us-east-1** (gratuità nella stessa regione VERIFICATA sulla
  pagina dei prezzi AWS; resta il costo della macchina e delle richieste, non stimato con precisione): probabilmente
  dentro il budget, da confermare listando il bucket. **Domanda all'utente**: vuoi fornire credenziali AWS (o lanciare tu lo scaricatore su una
  tua macchina) per questi due archivi?
- **Tardis, campioni gratuiti del primo del mese** (trades, quote, book, `derivative_ticker` con mark e oracolo, dal
  2024-10-29): esistono ma da questo sandbox la quota anonima è esaurita (HTTP 429). Lanciati da un IP dell'utente
  (19 giorni di scoperta, pochi GB) calibrerebbero spread, movimento nella latenza, nozionale oltre il livello e la
  distanza mark–ultimo scambio negli stoppini. Licenza: uso interno/ricerca, niente ridistribuzione (VERIFICATO).
- Slittamento taker per terzile (30/15/5 pb): **parametro dichiarato**, non misurato; per H5 conta poco (≤ 0,3
  pb/giorno fra ×0,5 e ×2 nelle due celle pre-registrate, 0,9 nella variante "ampiezza"), per H1/H2 nel terzile piccolo è il termine che li chiude.
- Riempimenti parziali: la regola "oltre il livello" garantisce il riempimento completo solo se il nozionale scambiato
  oltre il limite supera l'ordine; senza tick non è misurato. Per H5 la variante deep-through (−64 % del netto per h = 0, −49 % per h = 2; t 1,4–1,9)
  ne dà la scala.
- Bias di sopravvivenza dei metadati (`maxLeverage` di oggi) e Termini d'uso per l'Italia: §2, §3.
- Il funding è pagato su `size × oracle`; nel libro su `size × prezzo d'ingresso` (errore del secondo ordine).

## 10. Deviazioni e correzioni, tutte dichiarate

1. **Governance**: la sezione indicata dal compito non esiste (§1); filoni chiusi presi dai rapporti; nessuna
   riapertura usata.
2. **Inizio del pannello a 4h** fissato al 2024-08-17T08:00 per tutte le monete (coerente con la finestra della
   riga 2), per non avere prima di quella data un universo di sole monete ritirate.
3. **Stadio lordo prima del netto** (righe 3, 5, 9): la parte indipendente dal funding è stata valutata mentre il
   funding si scaricava; le regole non sono cambiate fra i due stadi.
4. **H3, H4, H5 e il giro di ottimizzazione sono post hoc**, disegnati dopo aver visto gli stadi precedenti, registrati
   prima di essere valutati e contati in N.
5. **Passo di prezzo** sopra 10 000 $ (intero, non 10) corretto dopo la riga 2, prima di ogni valutazione.
6. **Barre senza scambi**: il codice ora impone n > 0 nella barra di fill (la regola registrata lo implicava); a 4h
   nessun fill era interessato (verificato rivalutando tutte le 68 celle: variazione massima del netto medio = 0).
7. **Segno peggiore intragiornaliero**: per la barra di fill usavo l'escursione logaritmica, che sotto −63 % supera una
   perdita del 100 %; sostituita con il rendimento semplice (test aggiunto). Tocca solo il modello di liquidazione e
   Kelly; i numeri Kelly dentro `h5_candidates.json` e `h5_opt_round1.json` sono superati da
   `h5_kelly_sensitivity.json`.
8. **Download del funding in parallelo** (due processi, uno in avanti e uno all'indietro) per rientrare nel tempo; con
   tre processi l'API ha rifiutato alcune richieste, riprese poi senza perdite.
9. **Controllo indipendente dei numeri** (subagente Sonnet in sola lettura, contro `results/*.json` e il registro):
   5 discrepanze e 5 affermazioni troppo forti, tutte corrette in questa versione; tre diagnostiche citate che erano
   state solo stampate sono ora salvate in `results/audit_support.json`.

## Appendice — riprodurre

```bash
cd backend
python -m crypto.hlb fetch --what meta
python -m crypto.hlb fetch --what candles --intervals 4h 1d
python -m crypto.hlb fetch --what funding
python -m crypto.hlb build
python -m crypto.hlb.study discovery-gross
python -m crypto.hlb.study discovery
python -m crypto.hlb.study cells --spec ../docs/research/track_b_hl_01/specs/h3_round1.json
python -m crypto.hlb.study cells --spec ../docs/research/track_b_hl_01/specs/h4_round1.json
python -m crypto.hlb.study cells --spec ../docs/research/track_b_hl_01/specs/h5_daily_round1.json --gross-only
python -m crypto.hlb.study cells --spec ../docs/research/track_b_hl_01/specs/h5_candidates.json
python -m crypto.hlb.study cells --spec ../docs/research/track_b_hl_01/specs/h5_opt_round1.json
python -m pytest -q tests/test_hlb_cutoff.py tests/test_hlb_engine.py tests/test_hlb_study_guards.py tests/test_hlb_tardis.py tests/test_crypto_no_orders.py
```

Il funding prima del 2024-08 per le 57 monete di H5 è il tipo grezzo `funding_e` (2023-02-01 → 2024-07-31); la lista
delle monete è ricavabile dalle celle di `specs/h5_candidates.json`. Ogni comando `cells` aggiunge una riga al
registro: rilanciarli su una copia del registro, non su quello dello studio.
