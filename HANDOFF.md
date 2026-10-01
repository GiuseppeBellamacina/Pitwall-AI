# HANDOFF — PitWall AI

Stato al **2026-10-01**. Per architettura, avvio e demo vedi [README.md](README.md). Qui ci sono solo lo stato, le decisioni prese e il lavoro che resta.

## Stato: il core è funzionante e verificato end-to-end

| Pezzo | Stato | Come è stato verificato |
|---|---|---|
| replayer (download, cache, adapter, replay) | ✅ | Cache Monza 2024 in `data/9590`. 735k righe tra location e telemetria e 22k di timing, in ordine globale per `date`. Selftest ok. |
| Kafka + kafka-init + kafka-ui | ✅ | 13 topic creati; `f1.drivers` è compacted. |
| spark-stream (finestre + stato per pilota) | ✅ | `f1.insights`, `f1.events` e `f1.telemetry.agg` sono popolati. La classifica finale (Leclerc P1, 1 sosta) è corretta. Selftest `strategy.py` ok. |
| DLQ | ✅ | Un messaggio senza `driver_number` finisce in `f1.dlq` con `KeyError`. |
| commentator (telecronaca LLM) | ✅ | Produce testo in italiano coerente coi dati, in ~4 s a chiamata. |
| engineer (agent con tool-calling) | ✅ | "Chi rischia l'undercut?" ottiene una risposta corretta dai tool. Ci mette 6-14 s. |
| circuit breaker | ✅ | Con `stop ollama` si passa a `[template]`; con `start` si torna a `[llm]`. |
| gateway Bun (WS, `/api/ask`, `/api/history`) | ✅ | Lo snapshot ha 20 piloti e la traccia da 1500 punti, e lo stream live funziona. `/api/ask` e `/api/history` (da ES) rispondono. |
| Logstash → ES | ✅ | Tutti gli indici `f1-*` vengono popolati. |
| Kibana + data view | ✅ (parziale) | Il servizio è healthy e i data view vengono creati. **Mancano le dashboard.** |
| UI React | ⚠️ | Typecheck e build ok, e i dati arrivano via WS. **Non l'ho mai vista in un browser**: su questa macchina Playwright non trova Chrome. |

## Decisioni prese (e perché)

- **Replay invece del live.** Il live di OpenF1 richiede l'abbonamento sponsor, lo storico invece è gratis. Per collegare il live basta un altro adapter che scriva sugli stessi topic, e il resto non cambia.
- **Modello `qwen3:4b-instruct`.** La GPU è una RTX 3050 da 4 GB.
  - `qwen3:4b` oggi punta alla variante *thinking*, che ignora `think=false` e genera migliaia di token.
  - `llama3.2:3b` è più veloce (38 tok/s) ma si inventa i fatti.
  - `qwen3:4b-instruct` gira ~73% su GPU, a ~11 tok/s, e rispetta i dati. È il compromesso giusto.
- **`num_predict` impostato** (90 per la telecronaca, 250 per l'agent): senza limite una generazione fuori controllo bloccava Ollama per minuti.
- **Kafka 3.9 e non 4.x.** Kafka 4 ha rimosso vecchie versioni di protocollo, e kafkajs (non più mantenuto) rischia di non funzionare. Con la 3.9 kafkajs sotto Bun funziona e non è servito ripiegare su npm.
- **Spark: PySpark da PyPI dentro un'immagine uv.** L'immagine bitnami è stata deprecata; installare PySpark con uv è coerente con gli altri servizi Python. Il connettore Kafka viene scaricato in fase di build.
- **Stato per pilota in Spark.** La chiave è `driver_number`. Le metriche globali (giro più veloce assoluto) le calcola il commentator, che ha la vista globale.
- **Euristiche documentate con `ponytail:`.** La probabilità di pit è una logistica su età gomma e degrado. L'undercut scatta con meno di 2 s dall'auto davanti e la gomma oltre metà vita. Le soglie sono in `services/spark-stream/strategy.py`.

## Modalità senza LLM (attiva ora)

Ollama sta nel profilo compose `ai`, quindi `docker compose up -d` lo esclude. In questa modalità:
- la telecronaca è a template;
- `engineer` risponde con `prompts.offline_answer()`: piloti nominati → dati del pilota; "undercut/gomme/pit" → `strategy_alerts`; altrimenti → classifica.

Sul PC più potente:
```bash
docker compose --profile ai up -d
```
e in `.env` `MODEL=qwen3:8b` se c'è VRAM.

## Problemi noti / attenzione

1. **RAM.** Docker ha ~7,4 GB, e con tutto acceso si arriva a ~6 GB. Per sviluppare conviene accendere solo i servizi che servono, per esempio `docker compose up -d kafka kafka-init replayer spark-stream gateway`.
2. **Riavviare il replay richiede un reset dei volumi** (`kafka`, `spark-checkpoints`, `es`; vedi README). Altrimenti:
   - Spark ha il checkpoint già avanti;
   - ES accumula duplicati della stessa sessione.
3. **Latenza dell'engineer di 6-14 s** per via del loop dei tool e della GPU piccola. L'engineer e la telecronaca condividono Ollama: le richieste vengono servite una alla volta.
4. **Git Bash su Windows:** per `docker compose exec ... /opt/...` serve `MSYS_NO_PATHCONV=1`.
5. **Priorità della direzione gara.** Le penalità hanno priorità massima, quindi a volte la telecronaca a template è solo testo della direzione gara in inglese. Con l'LLM vengono riformulate.

## Da fare (in ordine di priorità)

1. **Aprire <http://localhost:3000> e controllare la UI a occhio**: mappa, tower, chat, grafico dei giri. È il primo test da fare, perché la UI non è mai stata vista renderizzata.
2. **Dashboard Kibana.** Vanno create a mano dai data view, per esempio lap time per pilota, stint e gomme, velocità media dalla telemetria aggregata ed eventi nel tempo. Poi si esportano in `services/kibana/dashboards.ndjson` (Stack Management → Saved Objects → Export). Infine si aggiunge l'import a `services/setup/kibana.sh` (`POST /api/saved_objects/_import`).
3. **Fase 2 del piano**, nessuno di questi è ancora iniziato:
   - `telegram-bot`: `/follow <pilota>`, `/ask` (stesso request-reply), alert sugli eventi;
   - `tts` (Piper, voce `it_IT`) per la telecronaca parlata;
   - `radio-whisper`: `faster-whisper` sui `team_radio`. Va eseguito **su CPU**, perché la VRAM è già occupata dall'LLM;
   - modello MLlib per il pit stop (`train.py`): `GBTClassifier` su gare 2023-2024 in cache, con label "pit entro 2 giri", per sostituire `pit_prob()` in `strategy.py`.
4. **Facoltativo:** un selector per cambiare sessione dalla UI; oggi si cambia `SESSION_KEY` in `.env` e si fa reset.

## File chiave

- `services/replayer/main.py`: `download()`, `timing_events()` (adapter), `stream()` (merge k-way), `main()` (replay).
- `services/spark-stream/strategy.py`: `step()`, che è la logica pura di strategia; `job.py` per le due query Spark.
- `services/commentator/main.py`: `Breaker`, `narrate()`, `answer()` (loop agentico); `tools.py` contiene vista e tool; `prompts.py` i prompt.
- `services/gateway/index.ts`: vista, WS, request-reply, history.
- `services/web/src/`: `live.ts` (reducer e WS), `TrackMap`, `Leaderboard`, `LapChart`, `Chat`.
