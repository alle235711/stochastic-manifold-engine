# Terza direzione di ricerca (versione provvisoria, sessione in corso)

Data: 2026-11-16. Ramo `research/direction-3`. Sessione di sola scelta: nessun ordine, nessuna chiave, nessuna modifica a
`backend/agent/`, `backend/crypto/thinbook/`, `backend/crypto/forcedflow/`, ai protocolli congelati o alle cartelle
esistenti di `quantdesk-data`. Ogni numero di mercato viene da dati reali precedenti al 2026-08-01; script, uscite e
registro (catena di hash) sono in `docs/research/direction_3/`.

> **Stato: provvisorio.** Questo file è pubblicato presto per non perdere il lavoro se la sessione si blocca. Contiene
> le verifiche già fatte; la scelta finale, il piano e il prompt per la sessione successiva arrivano con i commit
> seguenti sullo stesso ramo.

## Verifiche rapide già eseguite (tutte pre-registrate prima di scaricare i dati; registro `direction_3/registry_direction3.jsonl`)

Oggetto: i perpetual su azioni ed ETF USA ("TradFi"), che dal 2026 esistono su Kraken Futures (regolamentata, 11
strumenti quotati prima del 2026-08-01), su Binance USDⓈ-M (solo sorgente di misura: l'archivio pubblico
`data.binance.vision` ha klines a 1 minuto, prezzo indice, premio, open interest e stampe da gennaio 2026), su
Hyperliquid (dex HIP-3 `xyz` e altri) e su OKX (X-Perps su azioni dal 2026-06-09). Nove sottostanti comuni a Kraken e
Binance: TSLA, NVDA, MSTR, HOOD, GOOGL, CRCL, AAPL, SPY, QQQ; finestra febbraio–luglio 2026.

| Verifica | Regola dichiarata prima | Esito |
|---|---|---|
| Convergenza fra venue (Kraken contro Binance, regola R0, da taker) | KQ1: ≥ 100 operazioni, lordo medio ≥ 0,40 %, limite inferiore > 0,20 % | **fallisce**: 875 operazioni in 132 giorni, lordo +0,085 % [+0,042; +0,133] contro 0,20 % di costo di giro |
| Il perpetual fuori orario prevede l'apertura senza distorsione? | KQ2: "fade" solo se pendenza < 0,8 con IC che esclude 1 | **efficiente**: pendenza 1,03 [0,92; 1,14] un'ora prima dell'apertura, R² 0,50 (854 aperture, 117 sedute) |
| Markout dei market maker di Kraken contro il prezzo esterno (92 867 stampe, 202 milioni di USD) | KQ4: candidato se ≥ +8 bp a 5 minuti; chiuso se ≤ +2 bp | **chiuso**: +0,0 bp [−1,9; +2,3] pesato per controvalore. Gli ordini a mercato pagano 21 bp, le liquidazioni 49 bp, ma gli ordini IoC (il doppio del controvalore) riprendono 8 bp |
| Prosecuzione nell'ultima mezz'ora dopo grandi movimenti intraday (flussi di ribilanciamento) | KQ3: candidato se ≥ 0,25 % con limite inferiore > 0,10 % | **nulla**: −0,02 % [−0,10; +0,07] su 467 eventi in 112 sedute |

Descrittivo: i perpetual TradFi di Kraken scambiano 55–390 mila USD al giorno ciascuno, con stampe nell'1–9 % dei
minuti; lo scarto dal prezzo Binance ha deviazione robusta di 5–13 punti base in orario normale e circa il doppio nel
fine settimana; il funding di Kraken su questi strumenti vale in media 0,09–0,33 % al giorno in valore assoluto
(Hyperliquid 0,02–0,06 %), ma il segno non è stabile nel tempo.
