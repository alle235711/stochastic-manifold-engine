# Intraday Sniper — replay dei segnali simulati (Fase 6)

**Stato: non eseguito in questa sessione.** Il proxy di rete dell'ambiente
blocca Yahoo Finance (risposta 403 al CONNECT verso `query1/query2
.finance.yahoo.com`, verificata con `yf.download("AAPL", period="5d",
interval="5m")`), quindi non ci sono barre reali da rigiocare. Nessun numero
è stato stimato o inventato: qui sotto c'è il comando esatto da lanciare in
locale e come leggere l'output.

## 1. Comando

Da `backend/`, con la rete verso Yahoo disponibile:

```bash
# books BH/S0 + segnali a 5m su tutto lo storico Yahoo (60 sedute):
# 10 sedute di riscaldamento, 15 di taratura, il resto valutazione
../venv/bin/python -m agent.sniper.replay --ticker AAPL \
    --from 2026-07-01 --to 2026-10-09 --backend none --signals 5m
```

- `--from` va messo circa 100 giorni di calendario prima di `--to`, così
  l'intervallo contiene tutte le 60 sedute che Yahoo restituisce con
  `period="60d"`; `--to` è l'ultima seduta chiusa.
- Output: il JSON del replay (chiave `signals`) e il report markdown
  `data/sniper_replay/AAPL_<from>_<to>_none_signals.md`, accanto al
  database del replay (entrambi ignorati da git).
- La stessa split dello Sniper esistente: lo spread dei segnali è tarato
  sulle 15 sedute di taratura e congelato; i segnali nascono solo nelle
  sedute di valutazione, con profilo e Σ̂ stimati sulle sedute precedenti
  (20 per il profilo, fino a 40 per la EWMA).

**Altre regole o intervalli, sulle stesse barre** (`--offline` riusa le
barre del database indicato e ricalcola tutto il resto; il database viene
riscritto, quindi conviene copiarlo):

```bash
cp data/sniper_replay/AAPL_2026-07-01_2026-10-09_none.db /tmp/aapl_rev.db
sed 's/"breakout_z"/"reversion_z"/' agent/sniper_signals_config.json > /tmp/sig_rev.json
../venv/bin/python -m agent.sniper.replay --ticker AAPL \
    --from 2026-07-01 --to 2026-10-09 --signals 5m --offline \
    --db /tmp/aapl_rev.db --signal-config /tmp/sig_rev.json
# a 15m: --signals 15m (le barre da 15m sono già nel database del replay)
```

## 2. Che cosa riporta

Il report contiene le statistiche della specifica (§3.6), solo sui segnali
risolti della regola e dell'intervallo:

| Sezione | Contenuto |
|---|---|
| Riepilogo | n segnali, risolti, nulli; esiti TP / SL / scadenza; ambigui (contati SL); R medio; valore atteso medio sotto H₀ (= −costi, in bps); hash del contenuto |
| Frequenza di TP contro il nullo | ΣTP contro Σp_i (p_i = Pᵀ_TP di ogni segnale), frequenza contro p̄, Z, p-value esatto Poisson-binomiale P(X ≥ x) per n ≤ 500 |
| Rendimento netto medio | media di ρ in bps, SE HAC di Newey–West (lag ⌊4(T/100)^{2/9}⌋), t, p unilaterale (H1: E[ρ] > 0) |

Con meno di 30 segnali risolti il report scrive «campione insufficiente» e
nessuna statistica inferenziale.

## 3. Come leggerlo

- **Sotto H₀ il risultato atteso è negativo.** Il valore atteso netto di
  ogni segnale è −(spread + 2·commissione/nozionale): con lo spread
  Corwin–Schultz di AAPL (circa 5 bps a 15m nel replay dello Sniper) e la
  commissione di 3,35 USD su 10.000, circa −12 bps per segnale. Un
  rendimento medio vicino a quel valore è esattamente ciò che il nullo
  prevede.
- **Il test di TP è quello informativo sulla regola.** Sotto H₀ la
  frequenza di TP è p̄ (circa 4,5% con k_tp = 2, k_sl = 1 e T = S²); più TP
  del nullo con p piccolo indica una deviazione dalla martingala nella
  direzione della regola, al lordo dei costi.
- **Potenza.** Su 35 sedute di valutazione il numero di segnali dipende
  dalla regola e da z*; il replay è descrittivo, come quello dei book
  (`REPORT_REPLAY.md` §4). Il test vero è il forward live, che accumula
  segnali con lo stesso hash di configurazione.
- **Ottimismo noto.** Il fill a O_{k+1} assume latenza nulla (vedi
  `SIGNALS.md` §7); nel replay mancano le barre 1m oltre 7 giorni, quindi
  i casi ambigui si risolvono a 5m (come SL).

## 4. Verifica della pipeline senza rete

Il comando sopra è coperto da un test offline su dati sintetici
(`tests/test_sniper_signals.py::test_replay_cli_with_signals_writes_the_statistics_report`),
che esegue `agent.sniper.replay.main` con `--offline --signals 5m
--signal-config` e controlla che il report contenga le due tabelle
inferenziali. La neutralità dei book con i segnali accesi è verificata da
`tests/test_sniper_neutrality.py::test_books_identical_with_signals_on_or_off`.
