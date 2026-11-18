# Ricerca esplorativa ×2 all'anno: il corto sui perpetual appena quotati

Data: 2026-11-18. Ramo `research/explore-x2` (da `main`). Nessun ordine, nessuna chiave; nessun dato dal 2026-08-01.
Registro dello studio: `docs/research/explore_x2/registry_explore_x2.jsonl` (riga 1 = pre-registrazione, spinta prima
di leggere un prezzo). Codice: `backend/research/listing_age/`.

## Scelta (scritta prima di leggere i dati)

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

*(Il resto del rapporto è scritto dopo i risultati.)*
