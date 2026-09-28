# Chiusura formale dell'epoca v1 (Fase 1.1)

Report in sola lettura: nessun record v1 è stato modificato.

## Artefatti congelati della v1

| Artefatto | Percorso | SHA-256 |
|---|---|---|
| config | `agent/agent_config.json` | `46a0651ac08f496ae75dacbb82e21842c47f36298b87fb58c67abc5174c13da2` |
| protocol | `agent/protocol/elfo_protocol_v1.json` | `51e32ab0cacbea5e461832543c6489beb8669731ee0051c37ec609be49b95023` |
| prompt | `agent/prompts/elfo_system_v1.md` | `ccc2d07ee19c9dd4b093a6983f26dc81f341221f55b2a88ad1730b6402d7ba72` |
| modelfile | `agent/llm/Modelfile.elfo` | `f66d5d04987103e95be8fb729221da5c102999085c6cf888b40093a73bd3c7a5` |

Hash canonico della config v1: `929563c0bb2f962a4592ce398560d90fd24879c2c5b07661d7dfbdc6914b5187`; fingerprint del modello: `None` (mai fissato).

## Archivi

| Ledger | Esiste | Sessioni | Epoche | SHA-256 |
|---|---|---|---|---|
| `/home/alle/quantitative_research/stochastic-manifold-engine/backend/data/agent_ledger.db` | no | — | — | — |
| feature store `/home/alle/quantitative_research/stochastic-manifold-engine/backend/data/agent_features.db` | no | — | — | — |

## Statistiche per book ed endpoint v1

Nessun ledger v1 esiste su questa macchina: la v1 non ha registrato alcun ciclo live (`"enabled": false`, fingerprint del modello mai fissato) e il replay completo non è mai stato lanciato. Lo smoke replay di CI scrive in directory temporanee dei test e usa dati sintetici con LLM mock, quindi non è un dato dell'epoca.

- Statistiche per book (C, A, B): **non disponibili** (0 sessioni).
- Endpoint primario v1 (media di r_B − r_A dopo il cutoff, HAC Newey–West, unilaterale al 5%): **non calcolabile** (T = 0).
- Epoca v1: chiusa senza dati. Le statistiche v1 e v2 non si aggregano mai; la v2 riparte da cassa.
