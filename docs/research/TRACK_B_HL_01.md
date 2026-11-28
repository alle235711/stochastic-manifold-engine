# Track B — Hyperliquid, esplorazione 01 (dati anteriori al 2026-08-01)

Data: 2026-11-28. Ramo `research/track-b-hl-01` (da `main` @ `d5b90c4`), stesso ramo in `quantdesk-data`. Nessun
ordine, nessuna chiave, nessun endpoint di conto; nessuna modifica a `CLAUDE.md`, a `backend/agent/`, ai pacchetti
esistenti (tranne nessuno: il codice nuovo è tutto in `backend/crypto/hlb/`), ai protocolli congelati o ai registri
di altri studi. Nulla con timestamp ≥ 2026-08-01T00:00:00Z è stato richiesto, letto o usato (§2.3).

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
  o permutato, taglio alla data (richiesta, parser, caricatore). 53 test, tutti superati.

RESULTS_PLACEHOLDER
