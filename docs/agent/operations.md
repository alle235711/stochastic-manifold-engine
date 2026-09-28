# Execution Agent "Elfo" — operatività

Il daemon è un **processo separato** (`python -m agent.daemon`), non un quarto scheduler di `server.py`: il backend espone soltanto il router `/api/agent`. Gestisce **solo portafogli simulati** e non si connette a IBKR.

## Comandi

```bash
cd backend
../venv/bin/python -m agent.daemon                      # scheduler: lun–ven 17:30 America/New_York
../venv/bin/python -m agent.daemon --once --as-of 2026-09-25   # un solo ciclo
../venv/bin/python -m agent.daemon --rearm B            # riarma un book (solo da CLI)
../venv/bin/python -m agent.daemon --repin-model        # fissa il fingerprint del modello (nuova epoca)
../venv/bin/python -m agent.llm.setup --create --pin    # crea elfo-qwen2.5-14b dal Modelfile e fissa il fingerprint
```

Con `"enabled": false` in `backend/agent/agent_config.json` il daemon registra il motivo nel log ed esce con codice 0.

Halt di un book dall'API: `POST /api/agent/halt` con body `{"book": "B", "confirm": "HALT"}`. Il riarmo è possibile solo da CLI.

## Avvio insieme all'app

```bash
./start_app.sh --with-agent     # senza il flag il comportamento non cambia
```

## Servizio systemd (unit utente, da installare a mano)

```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/quantdesk-agent.service ~/.config/systemd/user/
# se il repository non è in ~/quantitative_research, correggere WorkingDirectory ed ExecStart
systemctl --user daemon-reload
systemctl --user enable --now quantdesk-agent
loginctl enable-linger "$USER"          # macchina headless: il servizio gira senza sessione aperta
journalctl --user -u quantdesk-agent -f
```

`Restart=on-failure`; `SIGTERM` (stop del servizio) lascia completare il passo in corso del ciclo, che è atomico e idempotente.

## Variabili d'ambiente

| Variabile | Default | Uso |
|---|---|---|
| `AGENT_LEDGER_DB` | `backend/data/agent_ledger.db` | ledger dei book (separato da `paper_broker.db`, che viene rifiutato) |
| `AGENT_FEATURES_DB` | `backend/data/agent_features.db` | feature store (solo feature compilate) |
| `LOCAL_LLM_BASE_URL` | `http://127.0.0.1:11434/v1` | endpoint OpenAI-compatibile di Ollama (solo loopback) |
| `LOCAL_LLM_NATIVE_URL` | `http://127.0.0.1:11434` | endpoint nativo (digest, versione, preload) |
| `LOCAL_LLM_MODEL` | `elfo-qwen2.5-14b` | modello derivato |
| `RUN_OLLAMA` | — | `1` abilita i test marcati `ollama` |
