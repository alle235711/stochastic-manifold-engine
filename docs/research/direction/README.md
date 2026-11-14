# Verifiche rapide dietro `docs/research/DIRECTION.md` (2026-11-13)

Dati reali, tutti precedenti al 2026-08-01 (gli endpoint senza filtro di data sono tagliati alla lettura).
Nessun ordine, nessuna chiave. Le cartelle di lavoro con i dati grezzi non sono nel repository.

| File | Che cosa è |
|---|---|
| `quickcheck_f1_binance.py`, `.json` | Q1: F1 su `explore_v1`, periodo discovery, 9 celle dichiarate prima (carry, prezzo, copertura BTC, gemello spot, libro giornaliero) |
| `quickcheck_funding_diff.py`, `.json`, `outputs/funding_diff_table.txt` | Q3: differenziale di funding Kraken − Hyperliquid, una regola dichiarata prima, 32 monete, solo funding |
| `registry_direction.jsonl` | registro delle prove di Q1 e Q3 (catena di hash propria; `python -m research.registry verify <file>`) |
| `scripts/fetch_kraken_fr.py`, `kraken_stats.py`, `kraken_liq_all.py`, `kraken_persist.py` | Q2: funding orario Kraken, livelli per fascia di liquidità, persistenza → `outputs/kraken_funding_*.txt` |
| `scripts/fetch_hl_fr.py` | scarico del funding Hyperliquid per le monete in comune |
| `scripts/kraken_prints.py`, `kraken_prints2.py` | Q4: stampe pubbliche Kraken, 1–14 luglio 2026 → `outputs/kraken_prints_{cost,flow}.txt` |
| `scripts/kraken_formula_check.py` | controllo della formula del funding (premio dell'ora precedente diviso 8) → `outputs/kraken_formula_check.txt` |
| `scripts/export_seed.py` | congela il funding scaricato nel dataset `thinbook_seed_v0/` (repo `quantdesk-data`) |
| `outputs/kraken_instruments_meta.json` | metadati degli strumenti Kraken vivi il 2026-11-13 (nessun prezzo) |
