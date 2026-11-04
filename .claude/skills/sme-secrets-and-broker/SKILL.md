---
name: sme-secrets-and-broker
description: Regole per segreti e broker in stochastic-manifold-engine. Mai leggere, stampare o committare backend/.env, i file *.env.bak, chiavi API (Gemini, Gmail, MongoDB, broker-keys) o credenziali IBKR/TWS. Nessun ordine reale; il paper trading resta paper. Usala quando il lavoro tocca configurazione o variabili d'ambiente, IBKR/ib_insync/TWS, PaperBroker o /api/execute, gli agenti Elfo/Sniper, gli alert email o le broker-keys, e prima di git add/commit/push o di condividere log e output.
---

# Segreti e broker

## Segreti: non leggere, non stampare, non committare
- **File protetti:**
  - `backend/.env`, `frontend/.env` e ogni file `.env*` o `*.env*`, compresi `backend.env.bak` e `frontend.env.bak`, che sono tracciati da git;
  - `memory/test_credentials.md`, `*token.json*`, `*credentials.json*`, `*.pem`, `*.key`;
  - la configurazione di TWS e IB Gateway.
- **Bash:** la deny in `.claude/settings.json` blocca il tool Read su questi file, ma non Bash. Quindi non usare su di essi `cat`, `grep`, `head`, `source`, `env`, `printenv` né script `python -c` che li leggano.
- **Variabili segrete** (tabella Environment in CLAUDE.md): `GEMINI_API_KEY`, `EMAIL_PASSWORD` e `MONGO_URL`, che può contenere credenziali. Sono segreti anche `api_key` e `api_secret` della collezione Mongo `broker_keys` (`routes/user.py`): l'API li restituisce solo mascherati e deve continuare così.
- **Verificare una configurazione:** chiedi all'utente se una variabile è impostata, invece di aprire il file.
- **Niente segreti in uscita:** nessun valore di env, header o chiave in `logger.*`, `print`, risposte API, report, fixture di test, messaggi di commit o PR.
- **Prima di ogni commit:**
  - controlla `git status` e `git diff --cached --name-only`;
  - mai `git add -A` o `git add .` alla cieca;
  - se compare un file di env o di credenziali, fermati;
  - mai `--no-verify`.
- **Segreto trovato in chiaro** (file tracciato, log, output): non ripeterlo. Indica all'utente percorso e tipo, e suggerisci di ruotarlo.
- **`start_app.sh`:** crea o completa `backend/.env` con valori di default (`ensure_env_key`). Eseguirlo va bene, leggere il risultato no.

## Broker: nessun ordine reale
- **IBKR solo per i dati:**
  - TWS su `127.0.0.1:7497`, che di default è la porta paper di TWS (dal codice non si può verificare come sia configurato davvero TWS);
  - non spostare host o porta verso una sessione live (TWS live 7496, IB Gateway live 4001) e non suggerirlo.
- **API d'ordine vietate:** non introdurre né chiamare le API d'ordine di `ib_insync` in nessun punto del repo (`placeOrder`, `cancelOrder`, `MarketOrder`, `LimitOrder`, `StopOrder`, `bracketOrder`, `reqGlobalCancel`, …). `tests/test_sniper_no_orders.py` lo verifica via AST per lo Sniper, ma la regola vale ovunque.
- **Connessioni nuove:**
  - usa `integrations/ibkr/connection.connect_ibkr(..., readonly=True)` (readonly è il default) con un clientId dedicato;
  - clientId già in uso: 17 l'app; 51 e 52 le integrazioni IBKR; 53 lo Sniper e anche `automation/outcome_tracker.py`;
  - la collisione sul 53 va segnalata, non corretta di tua iniziativa: è codice del protocollo congelato (vedi sme-frozen-protocol);
  - per un nuovo consumer proponi un id libero ≥ 54 e chiedi conferma.
- **Niente connessioni di prova:** non collegarti a TWS per provare e non avviare daemon (`agent.daemon`, `--v2`, `--sniper`) o job che aprono connessioni IBKR senza una richiesta esplicita.

## Il paper resta paper
- **PaperBroker:** `execution/PaperBroker.py` (SQLite `backend/data/paper_broker.db`) e `POST /api/execute` simulano i fill sul prezzo live. Non collegarli a un broker reale e non aggiungere modalità "REAL"/"live", né flag che le abilitino.
- **Agenti:** Elfo (v1/v2) e lo Sniper gestiscono solo portafogli simulati e non importano né PaperBroker né le API d'ordine di `ib_insync`. Questa separazione va mantenuta.
- **Disclaimer:** i disclaimer fissi (UI, payload `/api/sniper/*`, system prompt dell'Advisor) non si rimuovono e non si attenuano.
- **Output informativi:** alert email, risposte Gemini e segnali dello Sniper restano informativi e non diventano esecuzione automatica.
- **Soldi reali:** se una richiesta li coinvolge (ordini, account live, trasferimenti, credenziali di trading), fermati e chiedi. Non implementarla mai come effetto collaterale.
