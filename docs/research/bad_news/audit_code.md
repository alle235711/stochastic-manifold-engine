# Audit di backend/research/bad_news (sola lettura) — 2026-11-24

Metodo: lettura di tutti i moduli, esecuzione di `tests/test_bad_news.py` (14 passed), ricalcolo indipendente su dati in cache (BAD_NEWS_DATA=/home/user/bnr_data/work). Nulla è stato modificato né scaricato; `quick_check.json` non è stato toccato.

## Esito sintetico
Nessun bug che gonfi o sgonfi in modo materiale le medie per classe. Il calcolo di eventi e rendimenti è corretto e causale. I limiti reali sono di disegno e di classificazione (sotto, punti 7.a-7.e), non di codice.

## 1. Look-ahead in events.detect — OK
- `events.py:36-37` beta/sigma: somme rolling con `.shift(1)`, finestra t-250..t-1 (verificato con OLS diretto su 8 eventi: beta e sigma coincidono a 4-5 cifre).
- `events.py:49-51` eligibilità: prezzo `shift(1)`, mediana dollar volume 60 gg `shift(1)`.
- Solo il rendimento e il close di t e i rendimenti dei pari-settore a t entrano nella decisione (voluto: segnale a fine seduta).
- Test di troncamento: ho ri-eseguito `detect` tagliando il pannello a t+2 per 6 date a caso: stessi eventi.
- `events.py:110` `entry_ok = adj_open.shift(-1).notna()` usa l'esistenza dell'open di t+1 (informazione futura). Gravità: basso. Ho rieseguito con `adj_open` riempito: 1616 eventi identici, perché il pannello è di sopravvissuti senza buchi (0 NaN interni). Oggi non ha effetto; con una fonte senza sopravvissuti escluderebbe le società sospese/acquisite il giorno dopo e sarebbe una distorsione al rialzo.
- Media di settore (`events.py:61-78`): esclude correttamente il titolo stesso (somma totale meno il proprio, conteggio meno uno). Ricalcolata a mano su 4 eventi: identica al 5° decimale.
- `events.py:107` e `:118`: se gli altri membri del settore sono meno di 5, `s := e`. La condizione `s <= -0.05` diventa quasi ridondante per i settori piccoli. Gravità: basso. Rende il filtro leggermente più permissivo (più eventi), non cambia le medie in modo sistematico.
- `events.py:121-130`: gli eventi iniziano il 2006-03-29 (servono 200 osservazioni dal 2005-06-01). `nsess` in `__main__.py` (cmd_quick) conta le sedute dal 2006-01-03, quindi nu (eventi/seduta) è sottostimato di circa 3% nell'aritmetica. Basso, sgonfia leggermente g.

## 2. Calendario — OK
- Date del pannello azionario: 2705, tutte presenti nelle sedute SPY (2705); 0 righe perse per il reindex (`study.py:46-48`), nessun duplicato, 0 NaN interni per ticker.
- `prices.py:57-58` adj_open = Open * AdjClose/Close della stessa riga, adj_close = Adj Close: coerente (stessa base dei dividendi del close a t+5). Open sempre dentro [Low, High].
- Il 8,2% di NaN è solo IPO tardive.
- Basso: i rendimenti dopo un giorno mancante sarebbero NaN e perderebbero l'evento; qui non succede.

## 3. study.trade_returns — OK (ricalcolo a mano su 3 eventi casuali di classified_primary.csv, pannello grezzo + etf_panel)
| evento | classe | R mano | R funzione | R_spy mano | R_spy funzione | X mano = funzione |
|---|---|---|---|---|---|---|
| LULU 2015-09-10 (entry 09-11, exit 09-17) | STRUCT | -0.014103 | -0.014103 | +0.022264 | +0.022264 | -0.036367 |
| COF 2012-01-20 (01-23 -> 01-27) | STRUCT | +0.003050 | +0.003050 | +0.002357 | +0.002357 | +0.000693 |
| HPQ 2012-08-23 (08-24 -> 08-30) | STRUCT | -0.049292 | -0.049292 | +0.001283 | +0.001283 | -0.050575 |
Anche il rendimento di crash r_t coincide (LULU -16,41%, COF -5,62%, HPQ -8,13%).
- Missing-exit (`study.py:162-165`): usa l'ultimo close valido; i flag sono tutti vuoti (nessun caso). `no_exit_session` non si verifica.
- `study.py:167`: se l'open di SPY fosse NaN, X diventa NaN e l'evento esce in silenzio da `m_`. Qui n=1539 per tutte le classi, quindi nessuna perdita.
- Gap di apertura a t+1 (open t+1 / close t - 1): media +0,25% (STRUCT +0,01%, NONE +0,78%): l'entry all'open di t+1 non dipende da lookahead.

## 4. classify.window — OK
- `classify.py:25-27` usa `zoneinfo` America/New_York: DST gestito (verificato 2012-03 e 2012-11: 16:00 EST = 21:00 UTC, 09:00 EDT = 13:00 UTC; 16:00 EDT = 20:00 UTC, 09:00 EST = 14:00 UTC). Intervallo (start, end] come da prereg.
- `filings.py:47-48` acceptanceDateTime "…Z" interpretato come UTC; V0 10/10 contro l'header SGML.
- Nessuna riga senza acceptanceDateTime scartata sui 369 CIK in cache (nessuna `filing:no_acceptance`), nessun file paginato mancante.
- Medio (classificazione, non codice): la finestra include i depositi dopo le 16:00 di t, già dopo il crash, quindi "causa" e "reazione" possono confondersi. Corretto per la causalità del trade (entry t+1 open), ma la classe non è la causa ex-ante del crash.

## 5. Dedup, decluster, UNMAPPED
- `events.py:123-137`: dedup per (CIK, t) con dv60 maggiore, poi decluster: nessun evento in t+1..t+20 dell'ultimo evento tenuto (condizione `t_idx > last + 20`). Corretto.
- Gravità bassa: gli eventi prima di `signal_first` non entrano nel decluster (nessun effetto reale: l'inizio effettivo è 2006-03).
- `__main__.py:46-57` `_mapped`: finestra [t-400d, t) su `filing_date`, stretta (causale). 77 eventi UNMAPPED su 1616: 61 non hanno alcun deposito (CIK successori: GOOG/GOOGL, MDT, CI, BKR, BLK, ICE, VTRS, MRVL…), 16 hanno depositi ma non negli ultimi 400 gg. Il database dei depositi parte dal 2005-12-01, quindi per t < 2007-01 la finestra è troncata, ma gli UNMAPPED prima di 2007-02 sono 8 e tutti CIK successori reali. Basso.
- Effetto: esclude per costruzione grandi nomi (GOOG, BLK, ICE...). Selezione indipendente dal rendimento successivo; non gonfia né sgonfia in modo prevedibile, ma riduce il campione.
- `study.py:95-101` `fetch_filings` inghiotte gli errori di rete per emittente: un CIK mancante diventerebbe UNMAPPED/NONE senza avviso nelle metriche (è nell'elenco `errors`). Nella cache tutti i 369 CIK ci sono. Basso.

## 6. stats
- `cluster_boot_mean`/`cluster_boot_diff`: confrontati con un ricampionamento ingenuo cluster per cluster (20000 repliche): estremi 90% uguali entro il rumore MC (0,0034/0,0133 vs 0,0034/0,0134; diff 0,0031/0,0180 vs 0,0030/0,0179). I pesi (somma/conteggio per cluster) sono corretti; la differenza ricampiona l'unione delle settimane.
- `week_key` usa l'anno ISO (2008-12-29 -> 200901): corretto.
- `cluster_boot_diff` scarta le repliche non finite (classe senza eventi nel ricampione): con NF n=4 il condizionamento esiste ma qui la classe è già "insufficient". Basso.
- Medio-basso: il cluster per settimana ISO non cattura la correlazione di regime (30% degli eventi sono 2008-09): gli intervalli sono troppo stretti, non le medie.
- `growth`/`gross_needed` corrispondono a `rules.ARITHMETIC` (f = min(max(e/s²,0), L/max(k,1)); g = nu(fe - f²s²/2) - d; d = 20/(21K); k = max(5nu,1)); verificato a mano (g=0,002 sia a mano sia dalla funzione). `gross_needed` bisect su `e_g - cost`, coerente. Per le classi con n piccolo (NF n=4, sd calcolata su 4 valori) il confine superiore è inaffidabile, ma l'esito è "insufficient".

## 7. Altro che può rendere sbagliate le medie per classe
a) (alto per l'interpretazione, non è un bug) Con A3 e le regole congelate, NF = 4 eventi e STRUCT = 1012 su 1539; 895 degli 1012 STRUCT sono l'item 2.02 (risultati trimestrali) e 185 hanno un 10-Q (anche non causale). Il test "NF vs STRUCT" è quindi di fatto un test sui crash da risultati contro il resto. Le conclusioni su "scandalo/immagine" non hanno potenza (4 eventi). Nessun effetto sul calcolo delle medie, ma il verdetto "insufficient" è corretto.
b) (medio) NONE (452 eventi) non vuol dire "senza notizie": per il 37% (167/452) esiste un 8-K/10-Q accettato dopo l'entry (t+1 09:00 .. t+5), tipicamente la comunicazione dei risultati depositata in ritardo; la riclassificazione "late" porta 58 NONE -> STRUCT e 9 -> GOV. La media NONE (X +35 bp, CI [-35, +107]) mescola cause strutturali. Non è lookahead ma la classe è contaminata. Può gonfiare o sgonfiare in modo non determinabile.
c) (medio) Sopravvivenza: il pannello è fatto di titoli presenti nell'S&P 500 del 2026 (dichiarato). Gli eventi con rimbalzo (es. 2008: BAC, PHM, RF, HIG, UAL con R_5 +30..53%) sono sovra-rappresentati e quelli finiti in fallimento/delisting (es. Lehman, WaMu) assenti: gonfia la media di tutte le classi, soprattutto 2008-09 (30% degli eventi). Il bound pessimistico è nel risultato.
d) (medio) X = R - R_SPY non è corretto per beta (come da prereg). Per eventi in rimbalzi di mercato i titoli ad alto beta ottengono X > 0, in ribassi X < 0: aggiunge rumore con segno dipendente dal regime, correlato con il 2008. Verificare con la media di X sui giorni 2008 se si vuole una conferma.
e) (basso) Costi 12 bp fissi su un entry open dopo un crash: le aperture dopo crash hanno spread maggiori; è già coperto dallo stress a 30 bp.
f) Test/regressioni: i 14 test passano; `test_trade_returns_entry_open_t1_exit_close_t5`, truncation invariance e window ET esistono. Non c'è un test del caso `ix >= n`/missing_exit su dati con NaN né di `_mapped` (in `__main__`, non coperto).

## Direzione degli effetti sulle medie riportate
Nessun difetto di codice da correggere. Le medie per classe sono calcolate correttamente sui dati dati; i possibili gonfiamenti sono di campione e di disegno (survivorship, X senza beta, concentrazione 2008), non di implementazione. Risultati: tutte le classi hanno IC al 90% che comprendono 0 (STRUCT +2,3 bp, ALL +14,7 bp); solo OTHER (n=53) ha un limite inferiore > 0 (+26,7 bp, media +133 bp, top5 = 93% del totale: dominato da 5 eventi).
