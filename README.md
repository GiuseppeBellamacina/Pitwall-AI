# PitWall AI

Un **race engineer di Formula 1 con AI**, in tempo reale e interamente in locale.
Rigioca un Gran Premio vero (dati OpenF1) dentro una pipeline a microservizi su Docker. Spark calcola la strategia: distacchi, degrado gomme, finestra di undercut e probabilità di pit. Un LLM locale (Ollama su GPU) **commenta la gara in italiano** e **risponde alle domande** usando tool che leggono i dati live.

Progetto per *Technologies for Advanced Programming* (UNICT, DMI).

## Architettura

```text
              ┌──────────── OpenF1 (storico 2023+, gratis) ────────────┐
              ▼                                                        │
         [replayer] ── adapter: normalizza + rigioca a velocità SPEED ─┘
              │
              ▼
   ┌─────────────────────── Kafka (KRaft) ───────────────────────┐
   │ f1.location  f1.telemetry  f1.timing  f1.race_control  ...  │
   └──┬───────────────┬──────────────────┬───────────────┬───────┘
      │               ▼                  │               │
      │        [spark-stream]            │               │
      │   • finestre 10s telemetria      │               │
      │   • stato per pilota (gomme,     │               │
      │     degrado, undercut, pit %)    │               │
      │        │ f1.insights f1.events   │               │
      │        ▼                         ▼               ▼
      │   [commentator] ◄──► [ollama]  [logstash] ──► [elasticsearch] ──► [kibana]
      │   [engineer]    ◄──►  (GPU)                          ▲
      │        │ f1.commentary / f1.answers                  │ /api/history
      ▼        ▼                                             │
   [gateway Bun] ── WebSocket + REST ──► [UI React] ─────────┘
```

| Servizio | Tecnologia | Cosa fa |
|---|---|---|
| `replayer` | Python + uv | Scarica la sessione da OpenF1 e la tiene in cache su `./data`. Fa un merge k-way (`heapq.merge`) di tutte le sorgenti e le ripubblica su Kafka a velocità `SPEED`. |
| `kafka` + `kafka-init` | Apache Kafka 3.9 (KRaft) | Backbone degli eventi. I topic sono creati in modo esplicito; `f1.drivers` è *compacted*. |
| `kafka-ui` | kafbat | Permette di vedere topic, messaggi e consumer lag. |
| `spark-stream` | PySpark 4 Structured Streaming | Windowing in event time con watermark, più `applyInPandasWithState` per pilota. |
| `ollama` + `ollama-pull` | Ollama, `qwen3:4b-instruct` | LLM locale sulla GPU NVIDIA. |
| `commentator` | Python + uv | Telecronaca: eventi → throttle e priorità → LLM → `f1.commentary`. |
| `engineer` | Python + uv (stessa immagine, `ROLE=engineer`) | Agent con tool-calling: risponde alle domande su `f1.questions`. |
| `logstash` | Logstash 8 | Sink dichiarativo da Kafka a ES, con un indice per topic. |
| `elasticsearch` + `kibana` | 8.17 | Storico e dashboard. I data view sono creati da `kibana-setup`. |
| `gateway` | Bun + kafkajs | BFF: snapshot e stream via WebSocket, `/api/ask`, `/api/history`, e serve la UI. |
| UI | React + Vite (build con Bun) | Mappa del circuito live, timing tower, telecronaca, grafico dei giri, chat con il box. |

## Design pattern (dove trovarli nel codice)

| Pattern | Dove |
|---|---|
| **Event-driven / Pub-Sub** | Nessun servizio chiama un altro direttamente: tutto passa da Kafka. |
| **Event Sourcing / Replay** | La gara è un log. `commentator`, `engineer` e `gateway` ricostruiscono lo stato rileggendo i topic dall'inizio. |
| **Adapter / Anti-Corruption Layer** | `replayer/main.py` → `timing_events()`:<br>• `date` diventa l'istante in cui il dato è noto (un giro, a fine giro);<br>• `"+1 LAP"` diventa `null`. |
| **CQRS + Materialized View** | Scrittura su Kafka. Lettura live dalle viste in memoria (`tools.STATE`, `view` nel gateway) e storica da ES. |
| **Pipes & Filters** | replayer → spark → commentator → gateway: ogni stadio fa una cosa sola. |
| **Request-Reply su messaging** | `/api/ask` → `f1.questions` → `f1.answers`, con correlation id (`gateway/index.ts`). |
| **Competing Consumers** | `engineer` usa un consumer group condiviso: `docker compose up -d --scale engineer=2`. |
| **Circuit Breaker + Fallback** | `commentator/main.py` → `Breaker`: dopo 3 errori passa a una telecronaca a template e riprova dopo 30 s. |
| **Throttling / Conflation** | La telecronaca esce al massimo ogni `COMMENTARY_EVERY` secondi, raccontando solo i 3 eventi più importanti. Il gateway invia solo l'ultima posizione per pilota, ogni 200 ms. |
| **Dead Letter Queue** | Spark e il commentator mandano i messaggi non validi su `f1.dlq`, che è indicizzato anche in ES. |
| **API Gateway / BFF** | `gateway` è l'unico ingresso del browser. |
| **Health check** | `healthcheck` più `depends_on: condition: service_healthy / completed_successfully`. |

## Avvio

Requisiti:
- Docker Desktop con supporto GPU NVIDIA (WSL2);
- ~8 GB di RAM assegnati a Docker;
- `uv` e `bun` solo per lo sviluppo locale.

```bash
cp .env.example .env
docker compose --profile ai up -d --build   # con LLM (serve GPU NVIDIA)
docker compose up -d --build                # senza LLM: telecronaca e race engineer in modalità template
```

Ollama e il download del modello stanno nel profilo compose `ai`. Senza quel profilo il circuit breaker resta aperto:
- la telecronaca viene generata da template;
- il race engineer risponde comunque coi dati, riconoscendo i piloti nominati e parole come "undercut", "gomme", "pit".

Il primo avvio è lento per tre motivi:
- `ollama-pull` scarica il modello (~2,5 GB);
- il replayer scarica la gara (~2 minuti, rispettando il rate limit di OpenF1), poi la tiene in cache in `./data`;
- l'immagine Spark scarica il connettore Kafka durante la build.

| URL | Cosa |
|---|---|
| <http://localhost:3000> | UI PitWall |
| <http://localhost:8080> | Kafka UI (topic, messaggi, lag) |
| <http://localhost:5601> | Kibana (data view `f1-*` già creati) |
| <http://localhost:9200> | Elasticsearch |

### Configurazione (`.env`)

| Variabile | Default | Note |
|---|---|---|
| `SESSION_KEY` | `9590` | Monza 2024. Imola 2024 è `9515`; altre sessioni si trovano su `https://api.openf1.org/v1/sessions?year=2024&session_name=Race`. |
| `SPEED` | `5` | Velocità del replay (1 = tempo reale). |
| `START_AT_MIN` | `0` | Minuti di gara da saltare: lo stato si costruisce comunque in fast-forward. |
| `MODEL` | `qwen3:4b-instruct` | Con 4 GB di VRAM. Con più VRAM conviene `qwen3:8b`. Evita i modelli "thinking". |
| `COMMENTARY_EVERY` | `8` | Secondi minimi tra due telecronache. |

### Ripartire da zero / cambiare gara

Spark salva i checkpoint in `/checkpoints/<SESSION_KEY>`. Se il replay riparte, il tempo degli eventi torna indietro e watermark e stato si corrompono, quindi bisogna azzerare lo stato:

```bash
docker compose down
docker volume rm pitwall_kafka pitwall_spark-checkpoints pitwall_es   # il volume ollama (modello) resta
docker compose up -d
```

## Demo all'esame (scaletta)

1. **Dati che scorrono.** Kafka UI mostra i topic `f1.*` e il lag dei consumer group.
2. **UI live.** Le auto si muovono sulla mappa, la timing tower si aggiorna (gomme, distacchi, pit %) e la telecronaca AI scorre.
3. **Domanda al box.** "Chi rischia l'undercut?". Nei log di `engineer` si vedono i tool chiamati dall'agent.
4. **Kibana.** Gli indici `f1-*` crescono in tempo reale: lap time, stint, telemetria aggregata.
5. **Resilienza.** Con `docker compose stop ollama` la telecronaca passa a `template` e la pipeline non si ferma. Con `docker compose start ollama` l'LLM torna in funzione.
6. **Scalabilità.** `docker compose up -d --scale engineer=2` aggiunge un consumer al gruppo, che si ribilancia (competing consumers).
7. **DLQ.** Un messaggio corrotto in `f1.timing` finisce in `f1.dlq` invece di bloccare Spark:
   ```bash
   echo '{"session_key":9590,"type":"lap"}' | docker compose exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic f1.timing
   ```

## Sviluppo

```bash
# self-check della logica (senza Docker)
cd services/replayer    && uv run python main.py --selftest
cd services/commentator && uv run python main.py --selftest
cd services/spark-stream && uv run python strategy.py

# UI in hot reload contro il gateway in Docker
cd services/web && bun install && bun run dev
```

Su Git Bash (Windows), quando si usa `docker compose exec` con path assoluti, va anteposto `MSYS_NO_PATHCONV=1`.

## Struttura

```text
docker-compose.yml  .env.example
data/                      cache OpenF1 (jsonl.gz, una cartella per sessione)
services/
  replayer/                download + adapter + replay
  spark-stream/            job.py (query Spark) + strategy.py (logica pura, testabile)
  commentator/             main.py (ruoli commentary/engineer, breaker) + tools.py + prompts.py
  gateway/                 index.ts (Bun) + Dockerfile multi-stage che compila la UI
  web/                     React: TrackMap, Leaderboard, LapChart, Chat
  logstash/pipeline/       kafka-to-es.conf
  setup/                   topics.sh, es.sh (index template), kibana.sh (data view)
```
