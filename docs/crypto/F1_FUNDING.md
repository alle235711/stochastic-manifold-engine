# F1 — Funding estremo negativo: da studio per evento a strategia di portafoglio

Stato: **esplorativo, solo finestra di sviluppo** (dati precedenti al 2026-08-01). L'holdout non viene mai letto
(`crypto.holdout`, nessun percorso confirmatory nel codice). Nessun ordine, nessuna chiave, dati pubblici
(`data.binance.vision`). Codice: `backend/crypto/f1/`, test `backend/tests/test_crypto_f1_*.py`; pre-registrazione in
bozza: `docs/crypto/F1_PROTOCOL.draft.json`.

## 0. Correzione del "giorno parziale" nel replay (`crypto/mm`)

Sintomo (SKLUSDT 2023-09-07..09, bulk): il 2023-09-09 era escluso come *partial* perché l'ultimo evento era alle
23:59:58 UTC (regola precedente: ultimo evento > 1 s prima della mezzanotte). Su un simbolo illiquido ciò scarta giorni
completi. Nuova regola, scelta da `--source` (`SimConfig.day_completeness`):

| sorgente | giorno completo se | giorno parziale se |
|---|---|---|
| `bulk` | il file giornaliero dell'archivio esiste ed è stato letto per intero (un file mancante fa fallire il run con `SourceError`; il download verifica il checksum SHA-256 dell'archivio: non esiste un "mezzo giorno" silenzioso) | mai |
| `rec` | — | c'è un **gap registrato** nei primi/ultimi N minuti del giorno, oppure un **silenzio > N minuti** a inizio/fine giorno (primo evento dopo 00:00+N o ultimo prima di 24:00−N). N = `--partial-silence-min`, default 15 |
| (default di `SimConfig`) | regola storica `tail_1s` (solo l'ultimo giorno), conservata perché i test sintetici esistenti la usano | |

La tabella *Days* del report mostra per **ogni** giorno (usato o escluso) il motivo, con l'ora del primo/ultimo evento.
Un gap *registrato nel mezzo* della giornata non rende parziale il giorno (resta contabilizzato in `gap_s`, e il
simulatore cancella già gli ordini durante il gap). `fv-replay` (C2) non è stato toccato: usa ancora la regola storica.
Test: `tests/test_crypto_mm_day_completeness.py` (14) + estensione di `test_cli_bulk_end_to_end`.

## 1. Verifiche sul codice esistente (tutte con test)

| Verifica | Esito | Test |
|---|---|---|
| Il carry somma le liquidazioni **realmente avvenute** in (ingresso, uscita], segno giusto (long paga se funding > 0, riceve se < 0; il fade `lo` è long, `hi` è short) | OK | `test_window_is_open_at_the_entry_and_closed_at_the_exit`, `test_sign_a_long_pays…` |
| Intervalli misti 8 h → 4 h → 1 h nello stesso simbolo | OK (ogni riga è una liquidazione; nessuna assunzione sull'intervallo) | `test_mixed_intervals_…` (modulo e builder) |
| **Bug trovato e corretto**: i `calc_time` dell'archivio possono avere pochi ms di jitter; con `searchsorted` sui ms grezzi la liquidazione esattamente all'ingresso era contata o no a seconda del *segno* del jitter, e con jitter negativo l'ingresso poteva coincidere con l'ora della liquidazione (look-ahead di una barra). Ora i tempi sono normalizzati al secondo più vicino (`crypto.f1.carry.normalize_settlement_ms`) in `carry_long` e in `funding_symbol_events` | corretto | `test_sub_second_jitter_…`, `test_entry_is_after_the_settlement_even_with_negative_jitter` |
| Convenzione di confine (un ordine inviato in T agisce *dopo* lo snapshot di T): liquidazione all'ingresso esclusa, all'uscita inclusa | fissata e testata | idem |
| Buchi nella serie dei funding (riga mancante ⇒ pagamento perso in silenzio) | **nuovo controllo**: `cgap_<H>h` = coppia di liquidazioni nella finestra con distanza > 1,5 × intervallo dichiarato; la finestra è esclusa dalle medie (default) e contata, mai riparata | `test_holes_in_the_series_…`, `test_a_missing_settlement_inside_the_window_is_flagged` |
| Soglia expanding senza look-ahead (il flag in *k* non cambia se cambia il futuro; l'osservazione non è nella propria soglia) | OK | `test_expanding_flags_at_k_…`, `test_the_observation_itself_…` |
| Spread / volume / regime BTC dell'evento usano solo barre chiuse **prima** dell'ingresso | OK | `test_trailing_estimates_use_only_bars_before_the_entry`, `test_trailing_quote_volume_…`, `test_btc_regime_…` |
| Sopravvivenza | vedi §6: misurata a ogni `build`, **non verificabile senza l'archivio** | `test_build_all_survivorship_…` |

Limite noto, non corretto perché cambierebbe la definizione dello studio già riportato: la soglia *expanding* è sul
tasso grezzo per liquidazione, quindi un simbolo a 1 h e uno a 8 h non sono sulla stessa scala per ora (`min_history`
= 270 liquidazioni sono 11 giorni a 1 h ma 90 a 8 h). La fetta "per intervallo" del report serve a vederlo.

## 2. Pipeline e comandi

```bash
cd backend
../venv/bin/python -m crypto.f1 all            # build + report + portfolio con i default
# oppure a stadi (riusano la cache bulk del funding già scaricata):
../venv/bin/python -m crypto.f1 build --out ../data_f1   # tabella eventi + store orario + sopravvivenza
../venv/bin/python -m crypto.f1 report --in DIR          # §3 robustezza, §4 spread, §5 delta-neutral
../venv/bin/python -m crypto.f1 portfolio --in DIR       # §6 portafoglio (tutte le configurazioni vengono loggate)
```

Uscite in `DIR` (default `backend/data/crypto/f1/<timestamp>`, git-ignored): `f1_events.csv` (una riga per
evento×pct×tail, tutte le colonne dello studio), `f1_store.npz` (Open orari perp/spot + funding), `f1_symbols.csv`,
`meta.json` (+ sopravvivenza), `report.md`, `summary_report.json`, `portfolio_report.md`, `portfolio_nav.csv`,
`portfolio_summary.json`. Ogni stadio aggiunge al registro `research/registry_data/trials.jsonl` (label
`exploratory`; **una riga per ogni configurazione di portafoglio**, così il numero di prove dietro a ogni cifra è noto).

## 3. Robustezza (report, celle `p1_lo` e `p5_lo` a 8/24/72 h)

Netto del fade = price leg + carry ricevuto − 2 × taker (0,05 % per lato da `fees.json`). Intervalli: bootstrap per
cluster (giorno UTC), solo media, B = 2000, seed fisso. Fette: **anno**, **decile del volume 24 h del simbolo
all'ingresso** (decili degli eventi della cella, somma delle 24 barre da 1 h precedenti), **intervallo di funding**
dell'evento, **regime BTC** (rendimento a 7 giorni all'ingresso: down ≤ −5 %, up ≥ +5 %, flat), **esclusi i 5 giorni con più
eventi**, e la **concentrazione**: quota della somma del netto dovuta al top 1 % / 5 % degli eventi e media senza di essi
(`share_of_sum` è `n/a` se il totale non è positivo, non un numero inventato). Ogni fetta è un'ulteriore *lettura* degli
stessi eventi: descrittiva, non un test indipendente.

## 4. Costo di spread/slippage (proxy da OHLC, causale)

Per ogni evento, dalle 24 barre da 1 h chiuse prima dell'ingresso (23 coppie, almeno 12 valide):

- Corwin–Schultz (2012): `S = 2(e^α−1)/(1+e^α)`, `α = (√(2β)−√β)/(3−2√2) − √(γ/(3−2√2))`, valori negativi a 0;
- Abdi–Ranaldo (2017): `S = √max(0, mean 4(c_t−η_t)(c_t−η_{t+1}))`, `c = ln close`, `η = ln((H+L)/2)`;
- proxy usato = media dei due (se entrambi finiti).

Il netto è ricalcolato sottraendo `1×` e `2×` il proxy (un intero spread per round trip; `2×` è uno stress che copre
anche impatto/slippage). Gli eventi senza proxy (listing recenti) sono **esclusi dalle righe `net-1S/2S` e contati**,
non riempiti. **Limiti dichiarati**: sono stime da OHLC a 1 h, non spread osservati; misurano il rimbalzo dei prezzi
scambiati, non la profondità spazzata da un ordine della tua taglia; Corwin–Schultz con il pavimento a zero legge
*alto* quando lo spread è piccolo rispetto alla volatilità oraria (test: uno spread vero 0 legge ≈ 7 bp con vol 0,2 %/h),
quindi per i simboli liquidi è un proxy prudente; Abdi–Ranaldo è quasi non distorto sul rimbalzo simulato.
**Non implementato**: il `bookTicker` bulk (fino al 2024-03) richiederebbe un download giornaliero per ogni evento
(file da centinaia di MB): resta una sostituzione possibile del proxy, non fatta qui.

## 5. Variante delta-neutrale (long perp + short spot, solo coda `lo`)

Spot dello stesso asset: `<SYM>` se esiste nell'archivio spot, altrimenti per `1000XUSDT` il simbolo `XUSDT`; accettato
solo se la correlazione dei rendimenti orari perp/spot sulla sovrapposizione è ≥ 0,9 (≥ 200 osservazioni): un ticker
rinominato o un altro asset sotto lo stesso nome diventa `spot_mismatch`, non viene accoppiato. Gamba di prezzo = variazione
della base (`r_perp − r_spot`); carry = stesso funding ricevuto dalla gamba perp. Costi per coppia (frazione del nozionale
per gamba, capitale per coppia = N: i proventi dello short sono collaterale): commissioni perp `2×taker`, commissioni
spot `2×taker_spot` da `FeeBook` — **oggi `null` ⇒ "unknown": si mostra solo il lordo**, più il *break-even* della
commissione spot (limite superiore, non un netto) —, proxy di spread di entrambe le gambe, **costo di prestito dello short
come parametro annuo** (nessun valore assunto: tabella per 0, 10, 20, 30, 40, 50 %). Confronto con la sola gamba perp
**sugli stessi eventi** (media e deviazione standard per evento, rapporto di deviazioni standard, tasso di prestito di
pareggio sul lordo).

## 6. Portafoglio giornaliero (la metrica: % al giorno sul capitale)

Regola fissata a priori (una coda `lo`, un pct, un H per run; tutto in `PortfolioParams`):

- capitale 1000 USDT, leva 1; entra in **ogni** evento della cella all'Open della barra di ingresso e tiene H ore
  (uscita all'Open della barra H ore dopo); delisting prima dell'uscita ⇒ chiusura all'ultimo Close della serie;
- peso: a ogni ora di ingresso `w = NAV / max(n_posizioni_dopo_l'ingresso, K)`, K = 10; le posizioni esistenti sopra `w`
  vengono **ridotte** a `w` (operazione addebitata), le nuove ricevono `w` limitato da (i) partecipazione:
  `nozionale ≤ 1 % × volume_24h_all'ingresso / 24` (volume orario causale), (ii) cassa disponibile. Sotto K posizioni il
  libro è in parte liquido; una posizione per simbolo (evento su un simbolo già detenuto: saltato e contato);
- nessun evento viene aperto se l'uscita cadrebbe oltre la finestra di sviluppo (mai marcato con un prezzo di holdout);
- contabilità oraria (UTC): funding accreditato per le liquidazioni in `(t−1h, t]` di posizioni detenute da prima di `t`
  (nozionale marcato all'Open dell'ora); prestito per ora sul nozionale short; costi per operazione di nozionale X:
  `X × taker + X × mult × S/2` per gamba;
- NAV letto alla mezzanotte UTC; `r_d = NAV_d/NAV_{d−1} − 1`; i giorni senza posizioni sono giorni di cassa (rendimento 0,
  nessun interesse); media aritmetica, **SE Newey–West** (lag ⌊4(T/100)^{2/9}⌋), **MDE** = (z.975 + z.80)·SE, drawdown
  massimo sul NAV, frazione di giorni investiti, esposizione media, confronto con buy-and-hold BTCUSDT perp e con la cassa.

Per ogni `pct ∈ {1, 5}` e `H ∈ {8, 24, 72}`: `perp_gross`, `perp_net` (commissione perp nota), `dn_gross` per ogni tasso di
prestito (e `dn_net` solo se la commissione spot è in `fees.json`). Tutto è ESPLORATIVO su una sola storia.

## 7. Cosa NON è verificato

- Nessun dato reale in questa sessione (nessun accesso a Binance): numeri solo su archivio sintetico; **i test verificano
  la contabilità e le convenzioni, non l'edge**.
- L'archivio mantiene i perp delistati? Il codice lo misura (`n_ended_before_window_end` nel report); 0 significherebbe che
  mancano. Gli eventi la cui finestra supera la fine della serie sono esclusi dalle medie (`series_end`), quindi le perdite
  da delisting sono visibili solo nel portafoglio (chiusura all'ultimo Close, prezzo reale di chiusura non noto).
- Le colonne di `fundingRate` (`calc_time, funding_interval_hours, last_funding_rate`) non sono nel README ufficiale
  dell'archivio (già dichiarato in `crypto/bulk.py`); l'interpretazione di `funding_interval_hours` come intervallo che
  *termina* a quella liquidazione è un'ipotesi (determina solo il flag `cgap`, non la somma).
- Il carry degli eventi è frazione del nozionale d'**ingresso**; nel portafoglio è calcolato sul nozionale marcato a ogni
  liquidazione (differenza trascurabile salvo movimenti di prezzo estremi, non quantificata).
- Spread/slippage = proxy OHLC (§4); nessun costo di impatto per ordini oltre la partecipazione 1 %, nessun ritardo di
  esecuzione, nessuna liquidazione forzata, commissioni con sconti BNB/VIP non modellate, funding marcato all'Open orario.
- Niente costi di prestito reali: parametro. Niente interesse sulla liquidità.
- Il pavimento a zero di Corwin–Schultz e la media dei due proxy sono scelte non calibrate.

## 8. Domande aperte per l'utente

1. Quale configurazione (pct, H) congelare come primaria prima dell'holdout? (La bozza propone `p1_lo`, H = 24, K = 10,
   solo perp; è una *proposta*, non un risultato.)
2. Commissione spot taker (e sconto BNB) per `fees.json` ⇒ sblocca il netto delta-neutrale.
3. Tasso di prestito reale dello short spot (margin Binance) per gli asset coinvolti.
4. Un percorso confirmatory (`crypto.f1 confirm`) va aggiunto con una modifica di codice deliberata e rivista; oggi non esiste.
