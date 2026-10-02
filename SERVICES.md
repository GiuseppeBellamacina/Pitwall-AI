# PitWall AI services: what they do and why

PitWall consists of **14 services** and **4 init jobs**, all in Docker. Services communicate almost exclusively through Kafka: none calls another directly, except the gateway, which proxies to `geo`, `tts` and Elasticsearch.

The end-user UI, live commentary, voice and race-engineer answers are intentionally in Italian. The full Italian technical documentation is in `docs/docs.tex`.

```text
OpenF1 ─► replayer ─► Kafka ─► spark-stream ─► Kafka ─► commentator / engineer ◄─► ollama
                        │                         │            │
                        │                         │            └─► f1.commentary ─► tts
                        ▼                         ▼
                    logstash ─► elasticsearch ─► kibana
MultiViewer + OSM + Esri ─► geo ──┐
                                  ▼
                 gateway (Bun) ◄── Kafka, ES, geo, tts ──► browser (React + three.js)
```

## Index

| Service | One-line role |
|---|---|
| [kafka](#kafka) | Event backbone |
| [kafka-init](#kafka-init) | Creates topics explicitly |
| [kafka-ui](#kafka-ui) | Window on topics, messages and consumer lag |
| [replayer](#replayer) | Brings the race (OpenF1 data) into Kafka in real time |
| [geo](#geo) | Rebuilds the real world around the circuit |
| [spark-stream](#spark-stream) | Computes strategy in streaming |
| [ollama](#ollama--ollama-pull) | Local LLM on GPU |
| [commentator](#commentator) | Live commentary |
| [engineer](#engineer) | Race engineer you can talk to |
| [tts](#tts) | Commentary voice |
| [logstash](#logstash) | Copies events from Kafka to Elasticsearch |
| [elasticsearch](#elasticsearch--es-setup) | Queryable history store |
| [kibana](#kibana--kibana-setup) | Analysis dashboards |
| [gateway](#gateway--ui) | The browser's only entry point, also serving the UI |

---

## kafka
**What.** Apache Kafka 3.9 broker in KRaft mode (no ZooKeeper). All race events go through it, in 3-partition `f1.*` topics.

**Why.**
- It decouples producers from consumers: the replayer does not know Spark, the commentary or the UI exist. A consumer (e.g. `tts`) can be added without touching anything else.
- The log is persistent and replayable: services rebuild their state by re-reading it from the beginning (event sourcing).
- 3.9 rather than 4.x because Kafka 4 dropped old protocol versions, and the gateway's JavaScript client (kafkajs) may not work with it.

**Patterns:** Event-Driven, Publish/Subscribe, Event Sourcing.

## kafka-init
**What.** One-off job that creates all topics with explicit partitions and policies. `f1.drivers` is *compacted*: it keeps only the latest value per driver.

**Why.** The topic topology is part of the design and must be declared, not left to auto-creation.

## kafka-ui
**What.** Web interface (port 8080) to browse topics, messages and consumer group lag.

**Why.** At the exam it shows concretely that data is flowing and consumers are keeping up.

## replayer
**What.**
1. Downloads a historical session from OpenF1: positions and telemetry at 3.7 Hz, laps, gaps, tyres, pit stops, race control, weather.
2. Caches it in `./data`.
3. Republishes it to Kafka at `SPEED`, preserving the real timing between events.
4. Merges all sources with a k-way merge (`heapq.merge`), so memory stays constant even with over 700k rows.

**Why.**
- **OpenF1 live data is paid, history is free**: replay makes the demo always available.
- The cache is also needed because **during a live F1 session OpenF1 blocks all unauthenticated requests, historical ones included**.
- It normalizes data into an internal schema:
  - a lap becomes known *at lap end*, not when it starts;
  - `"+1 LAP"` becomes `null`.

  This way the rest of the system does not depend on the source's quirks.

**Patterns:** Adapter / Anti-Corruption Layer, Producer.

## geo
**What.** Builds the georeferenced 3D scene of the circuit and serves it over HTTP.
1. From **MultiViewer** it takes the clean track outline, numbered corners and the **real pit-lane time loss** (Monza: 25.4 s; 16.1 s under safety car; 18.4 s under virtual safety car). It is in the same coordinate system as the F1 telemetry.
2. It **georeferences** the track onto the real OpenStreetMap map:
   - an FFT correlation finds the global rotation and translation;
   - then ICP with Umeyama refines scale, rotation and translation.

   On Monza the median error is 2.1 m.
3. It downloads from OSM buildings with height, woods and water, and the real corner names ("Variante del Rettifilo", "Lesmo 1", "Curva Alboreto"…).
4. It downloads terrain from Terrarium tiles and satellite imagery from Esri tiles.
5. It converts everything into the F1 coordinate system and computes the north/east directions needed for the sun.
6. It does the heavy geometry for the browser: it extrudes and triangulates all buildings into one `buildings.glb` (already in world coordinates, ~0.5 MB gzipped), samples the tree positions, and makes a 2048 px satellite copy for weak clients. The browser only uploads ready-made geometry to the GPU.

**Why.** This is what makes the 3D view different from the usual maps: the race runs in the real place. It is built once and then read from the cache (Cache-Aside); the often overloaded Overpass servers are handled with multiple mirrors and retries.

**Patterns:** Cache-Aside, Retry with backoff, data-enrichment service.

## spark-stream
**What.** A Spark Structured Streaming job with two queries:
1. **10 s telemetry windows** per driver, in event time with watermark: average and max speed, throttle, brake, DRS. Output on `f1.telemetry.agg`.
2. **Per-driver state** with `applyInPandasWithState`:
   - pace over the last 5 laps;
   - tyre degradation (linear regression of lap time vs tyre age);
   - pit probability;
   - undercut window.

   It also emits events: overtake, pit stop, new tyres, DRS-range battle, tyres dropping off. Output on `f1.insights` and `f1.events`; malformed messages go to `f1.dlq`.

**Why.** It is the analytical core and the course's central technology. The logic lives in a pure Python function (`strategy.py`), testable without Spark; Spark provides distributed state, checkpoints and fault tolerance. The checkpoint is tied to the session: a new replay needs a new checkpoint.

**Patterns:** Stream Processing, Stateful Processing, Dead Letter Queue, Pipes & Filters.

## ollama / ollama-pull
**What.** Ollama runs the LLM on the GPU (default `qwen3:4b-instruct`); `ollama-pull` downloads the model on first start.

**Why.** The requirement was a fully local AI. They live in `docker-compose.gpu.yml`, the override that holds everything using the GPU (including the Chatterbox voice): the base file runs on any PC, and without the LLM the system still works in template mode.

## commentator
**What.**
1. Listens to events and insights and keeps a materialized view of the race.
2. Every few seconds picks the most important events (race control > overtake > battle > pit stop…).
3. Composes the Italian commentary and publishes it on `f1.commentary`. By default it uses template sentences, also translating the most common race-control messages (penalties, track limits, safety car…). With `COMMENTARY_LLM=true` the LLM rephrases it.

**Why.**
- **Throttling:** at 5x more events arrive than the LLM can narrate.
- **Circuit breaker:** if Ollama does not respond, it switches to template sentences and retries after 30 s.
- It rebuilds state by re-reading Kafka from the beginning, but narrates only new events.

**Patterns:** Circuit Breaker + Fallback, Throttling, Materialized View, Event Sourcing.

## engineer
**What.** Same image as the commentator, with `ROLE=engineer`. It answers questions arriving on `f1.questions` with a **tool-calling agent**: the LLM calls functions such as `get_driver`, `compare_drivers` and `strategy_alerts`, which read the live state. The answer goes to `f1.answers` with the same `correlation_id`. Without the LLM it still answers, recognizing drivers and keywords such as "undercut" or "gomme" in the question.

**Why.**
- Answers are grounded in real data, not hallucinations.
- The shared consumer group makes it scalable (`--scale engineer=2`).

**Patterns:** Request-Reply over messaging, Competing Consumers, Tool-using agent.

## tts
**What.** Listens to `f1.commentary`, synthesizes the sentence into a wav, serves it over HTTP and publishes the URL on `f1.audio`. The UI plays it if the user enables the voice, overlaying exactly the text being spoken. It has two interchangeable engines:
- **Piper** (CPU, default): Italian voice plus an English voice;
- **Chatterbox Multilingual** (GPU, with `-GPU`): natural voice, adjustable commentator tone, optional cloning of a reference voice.

Text is split into Italian/English segments: race-control messages left in English are read with English pronunciation.

**Why.**
- It gives the commentary a voice even without GPU and without LLM.
- **Latest-wins:** if several sentences arrive while it is synthesizing, it reads only the most recent, so the voice never lags behind the race.
- It is a consumer added without modifying any other service: concrete proof of Kafka's decoupling.

**Patterns:** Strategy (TTS engine), Independent consumer, Latest-wins (load shedding), Dead Letter Queue.

## logstash
**What.** Declarative pipeline that copies Kafka topics into Elasticsearch indices of the same name (`f1.timing` → `f1-timing`), using the event time as timestamp.

**Why.** It is the course's ingestion tool. Moving data between systems is configuration, not application code.

## elasticsearch / es-setup
**What.** Elasticsearch is the queryable history store. `es-setup` creates an index template that maps all numbers as `double`, so a first integer value does not truncate later decimals.

**Why.** It is the read side of CQRS for history: for example the lap-time chart of the selected driver. Kafka remains the write side.

**Patterns:** CQRS (read model).

## kibana / kibana-setup
**What.** Kibana (port 5601) for exploring data; `kibana-setup` creates the `f1-*` data views.

**Why.** It enables ad hoc analysis (stints, aggregated telemetry, penalties) without writing code.

## gateway + UI
**What.** A **Bun** server that:
- consumes Kafka and keeps an in-memory view, sent as a snapshot to every new browser;
- streams updates over WebSocket. For positions, telemetry and ghost it sends only the latest value per driver, every 200 ms (conflation);
- computes the **ghost lap and live delta** (`ghost.ts`);
- exposes `/api/ask` (request-reply over Kafka), `/api/history` (Elasticsearch), `/api/scene`, `/api/buildings.glb`, `/api/satellite*.jpg` (to `geo`) and `/api/audio` (to `tts`); versioned assets are served as immutable, so a remote client downloads them once;
- compresses WebSocket messages (permessage-deflate) and the scene/GLB (gzip), for UIs opened over the internet;
- optionally asks for a password (`BASIC_AUTH`) on every request, WebSocket included;
- serves the built React UI.

The UI (React + three.js) offers:
- pit-wall style standings, with the "predicted finish" view;
- the georeferenced 3D map or a 2D map;
- an automatic camera director (chase, onboard, trackside, helicopter, tracking shot);
- the onboard HUD, the best-lap ghost, battle lines and the "Box now?" simulator;
- the real sun position, rain, the commentary overlay with voice and the chat with the pit wall.

**Why.**
- The browser has a single counterpart and never sees Kafka or internal services.
- Conflation avoids flooding the browser with about 370 messages per second.

**Patterns:** API Gateway / Backend-for-Frontend, Materialized View, Conflation.

---

## What makes PitWall different from other F1 projects

- **The race runs in the real place:** real satellite, terrain, buildings and woods, aligned to the telemetry within a few meters, and corners with their names.
- **Automatic TV direction** cutting between chase, onboard, trackside cameras and helicopter.
- **"Box now?"**: where you would rejoin by pitting now, with the circuit's real pit-lane loss and different values under safety car.
- **Best-lap ghost and live delta** computed in streaming.
- **Real astronomical sun** for the race location and time.
- **Italian commentary and race engineer** with local AI, a voice, and a fallback that works even without a GPU.
