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
**What.** Apache Kafka 3.9 broker in KRaft mode (no ZooKeeper). All race events go through it, in 3-partition `f1.*` topics, plus the single-partition control topic `f1.session` that carries the race lifecycle (`session_start`, `processor_ready`, `race_start`, `session_end`).

**Why.**
- It decouples producers from consumers: the replayer does not know Spark, the commentary or the UI exist. A consumer (e.g. `tts`) can be added without touching anything else.
- The log is persistent and replayable: services rebuild their state by re-reading it from the beginning (event sourcing).
- The race lifecycle is itself an event stream: services follow `f1.session` on their own, so no service is restarted between races (choreography).
- 3.9 rather than 4.x because Kafka 4 dropped old protocol versions, and the gateway's JavaScript client (kafkajs) may not work with it.

**Patterns:** Event-Driven, Publish/Subscribe, Event Sourcing, Choreography.

## kafka-init
**What.** One-off job that creates all topics with explicit partitions and policies. `f1.drivers` is *compacted*: it keeps only the latest value per driver. `f1.session` has one partition, so lifecycle events have a total order. Retention: 1 h (10-minute segments) on `f1.location`, `f1.telemetry` and `f1.telemetry.agg`, 1 day on the others.

**Why.** The topic topology is part of the design and must be declared, not left to auto-creation. The playlist loops forever, so retention bounds the disk; short segments let Kafka actually delete old data.

## kafka-ui
**What.** Web interface (port 8080) to browse topics, messages and consumer group lag.

**Why.** At the exam it shows concretely that data is flowing and consumers are keeping up.

## replayer
**What.**
1. At startup downloads every race in `RACES` from OpenF1: positions and telemetry at 3.7 Hz, laps, gaps, tyres, pit stops, race control, weather, plus `meeting.json` for the GP name.
2. Caches it in `./data`.
3. Republishes it to Kafka at `SPEED`, preserving the real timing between events.
4. Merges all sources with a k-way merge (`heapq.merge`), so memory stays constant even with over 700k rows.
5. Plays the races (`RACES`, default Monza, Imola, Monaco 2024) one after the other in an endless loop and conducts their lifecycle on `f1.session`. Per race: `session_start` (race card: GP, circuit, place, lights-out time, GMT offset, laps, weather at the start) → drivers → waits up to 150 s for Spark's `processor_ready` (sent once the pre-start state is computed) → fast-forwards the pre-start state (skipping location and telemetry) so the standings show the grid → `race_start` after `PRE_START` seconds → paced replay (red-flag suspensions fast-forwarded, keeping 30 s at both ends) → stops 2 minutes of race time after the chequered flag → `session_end` (final classification from the last positions, fastest lap, next race card) → waits `INTERMISSION` seconds.

**Why.**
- **OpenF1 live data is paid, history is free**: replay makes the demo always available.
- The cache is also needed because **during a live F1 session OpenF1 blocks all unauthenticated requests, historical ones included**.
- It normalizes data into an internal schema:
  - a lap becomes known *at lap end*, not when it starts;
  - `"+1 LAP"` becomes `null`.

  This way the rest of the system does not depend on the source's quirks.
- The handshake with Spark avoids starting a race while the stream processor is not yet reading it (cold JVM, previous race's queries).

**Patterns:** Adapter / Anti-Corruption Layer, Producer, Choreography (conductor of the lifecycle).

## geo
**What.** Builds the georeferenced 3D scene of every circuit in `RACES` (waiting for the replayer's `session.json`) and serves it over HTTP (`/scene.json?session=K` and per-session assets).
1. From **MultiViewer** it takes the clean track outline, numbered corners and the **real pit-lane time loss** (Monza: 25.4 s; 16.1 s under safety car; 18.4 s under virtual safety car). It is in the same coordinate system as the F1 telemetry.
2. It **georeferences** the track onto the real OpenStreetMap map:
   - an FFT correlation finds the global rotation and translation;
   - then ICP with Umeyama refines scale, rotation and translation.

   Median error: Monza 2.1 m, Imola 1.9 m. Street circuits are only partly tagged as raceway in OSM (Monaco: 31.6 m), so above 15 m the alignment is redone on raceways plus public roads (Overpass `highway` query within 1800 m) and accepted only if the raceway segments independently land on the aligned track (median ≤ 15 m): Monaco 1.4 m.
3. It downloads from OSM buildings with height, woods and water, and the real corner names ("Variante del Rettifilo", "Lesmo 1", "Curva Alboreto"…).
4. It downloads terrain from Terrarium tiles and satellite imagery from Esri tiles.
5. It converts everything into the F1 coordinate system and computes the north/east directions needed for the sun. Race laps come from the replayed data (Monaco 78), with the 305 km rule only as fallback.
6. It does the heavy geometry for the browser: it extrudes and triangulates all buildings into one `buildings.glb` (already in world coordinates, ~0.5 MB gzipped), samples the tree positions, and makes a 2048 px satellite copy for weak clients. The browser only uploads ready-made geometry to the GPU.

**Why.** This is what makes the 3D view different from the usual maps: the race runs in the real place. It is built once and then read from the cache (Cache-Aside); the often overloaded Overpass servers are handled with multiple mirrors and retries.

**Patterns:** Cache-Aside, Retry with backoff, data-enrichment service.

## spark-stream
**What.** A Spark Structured Streaming job with two queries, owned by a `Processor` that follows `f1.session`. On every `session_start` it stops both queries, deletes the old checkpoints and restarts them with a fresh checkpoint `/checkpoints/<session>-<ts>`, reading from the announcement time (`startingTimestamp`) and only that session's rows, then publishes `processor_ready`. The JVM stays up; a crashed query is restarted without re-announcing. The two queries:
1. **10 s telemetry windows** per driver, in event time with watermark: average and max speed, throttle, brake, DRS. Output on `f1.telemetry.agg`.
2. **Per-driver state** with `applyInPandasWithState`:
   - pace over the last 5 laps;
   - tyre degradation (linear regression of lap time vs tyre age);
   - pit probability;
   - undercut window.

   It also emits events: overtake, pit stop, new tyres, DRS-range battle, tyres dropping off. Output on `f1.insights` and `f1.events`; malformed messages go to `f1.dlq`.

**Why.** It is the analytical core and the course's central technology. The logic lives in a pure Python function (`strategy.py`), testable without Spark; Spark provides distributed state, checkpoints and fault tolerance. The checkpoint is tied to the session: races loop and their dates go backwards, which an old watermark would treat as late data. Reading from the announcement time instead of `earliest` means the first batch no longer chews through the telemetry backlog of earlier races (before: 132 s from the first replayer message to the first insight).

**Patterns:** Stream Processing, Stateful Processing, Dead Letter Queue, Pipes & Filters, Handshake.

## ollama / ollama-pull
**What.** Ollama runs the LLM on the GPU (default `qwen3:4b-instruct`); `ollama-pull` downloads the model on first start.

**Why.** The requirement was a fully local AI. They live in `docker-compose.gpu.yml`, the override that holds everything using the GPU (including the Chatterbox voice): the base file runs on any PC, and without the LLM the system still works in template mode.

## commentator
**What.**
1. Listens to events and insights and keeps a materialized view of the current race. It reads `f1.session` to its end first, keeps only the current session (dropping messages older than its latest `session_start`), resets the view at every `session_start` and tags its outputs with the session.
2. Every few seconds picks the most important events (race control > overtake > battle > pit stop…).
3. Composes the Italian commentary and publishes it on `f1.commentary`. By default it uses template sentences, also translating the most common race-control messages (penalties, track limits, safety car…). With `COMMENTARY_LLM=true` the LLM rephrases it.
4. Announces lights out (e.g. "Semaforo verde a Monaco, si parte!") at `race_start` and the podium ("Bandiera a scacchi! Vince X davanti a Y e Z.") at `session_end`.

**Why.**
- **Throttling:** at 5x more events arrive than the LLM can narrate.
- **Circuit breaker:** if Ollama does not respond, it switches to template sentences and retries after 30 s.
- It rebuilds state by re-reading Kafka from the beginning, but narrates only new events.

**Patterns:** Circuit Breaker + Fallback, Throttling, Materialized View, Event Sourcing.

## engineer
**What.** Same image as the commentator, with `ROLE=engineer` and the same session handling. It answers questions arriving on `f1.questions` with a **tool-calling agent**: the LLM calls functions such as `get_driver`, `compare_drivers` and `strategy_alerts`, which read the live state. The answer goes to `f1.answers` with the same `correlation_id`. Without the LLM it still answers, recognizing drivers and keywords such as "undercut" or "gomme" in the question.

**Why.**
- Answers are grounded in real data, not hallucinations.
- The shared consumer group makes it scalable (`--scale engineer=2`).

**Patterns:** Request-Reply over messaging, Competing Consumers, Tool-using agent.

## tts
**What.** Listens to `f1.commentary` (no session filter: the commentator already speaks only about the current race), synthesizes the sentence into a wav, serves it over HTTP and publishes the URL on `f1.audio`. The UI plays it if the user enables the voice, overlaying exactly the text being spoken. It has two interchangeable engines:
- **Piper** (CPU, default): Italian voice plus an English voice;
- **Chatterbox Multilingual** (GPU, with `-GPU`): natural voice, adjustable commentator tone, optional cloning of a reference voice.

Text is split into Italian/English segments: race-control messages left in English are read with English pronunciation.

**Why.**
- It gives the commentary a voice even without GPU and without LLM.
- **Latest-wins:** if several sentences arrive while it is synthesizing, it reads only the most recent, so the voice never lags behind the race.
- It is a consumer added without modifying any other service: concrete proof of Kafka's decoupling.

**Patterns:** Strategy (TTS engine), Independent consumer, Latest-wins (load shedding), Dead Letter Queue.

## logstash
**What.** Declarative pipeline that copies Kafka topics (including `f1.session`) into daily Elasticsearch indices (`f1.timing` → `f1-timing-YYYY.MM.dd`). `@timestamp` is the ingestion time, so daily indices and their retention follow the wall clock; the race time stays in `date`.

**Why.** It is the course's ingestion tool. Moving data between systems is configuration, not application code. Daily indices turn retention into deleting whole indices.

## elasticsearch / es-setup
**What.** Elasticsearch is the queryable history store. `es-setup` creates an index template that maps all numbers as `double`, so a first integer value does not truncate later decimals, and the ILM policy `f1-retention` (attached by the template) that deletes indices after 2 days, since the playlist loops forever.

**Why.** It is the read side of CQRS for history: for example the lap-time chart of the selected driver. Kafka remains the write side.

**Patterns:** CQRS (read model).

## kibana / kibana-setup
**What.** Kibana (port 5601) for exploring data; `kibana-setup` creates one data view per topic over its daily indices (`f1-<topic>-*`), with the race time `date` as time field.

**Why.** It enables ad hoc analysis (stints, aggregated telemetry, penalties) without writing code.

## gateway + UI
**What.** A **Bun** server that:
- consumes Kafka and keeps one in-memory view per session (the last 3), sent as a snapshot to every new browser. It reads `f1.session` to its end before the main consumer starts, and drops messages older than the latest `session_start` of the same session (a previous lap of the playlist);
- tracks the race lifecycle: the snapshot includes `lifecycle` (session, phase `idle`/`prestart`/`racing`/`finished`, race card, start time, results, next race and its time, `serverNow` for clock-skew correction). A new snapshot is broadcast at `session_start`, a `lifecycle` message on the other events;
- streams the fallback circuit trace (topic `track`, every 2 s while it grows), not only in the initial snapshot;
- streams updates over WebSocket. For positions, telemetry and ghost it sends only the latest value per driver, every 200 ms (conflation);
- computes the **ghost lap and live delta** (`ghost.ts`);
- exposes `/api/ask` (request-reply over Kafka), `/api/history` (Elasticsearch `f1-timing-*`, filtered by session), `/api/scene?session=K`, `/api/buildings.glb`, `/api/satellite*.jpg` (to `geo`) and `/api/audio` (to `tts`); versioned assets are served as immutable, so a remote client downloads them once;
- compresses WebSocket messages (permessage-deflate) and the scene/GLB (gzip), for UIs opened over the internet;
- optionally asks for a password (`BASIC_AUTH`) on every request, WebSocket included;
- serves the built React UI.

The UI (React + three.js) offers:
- the race lifecycle screens (`RaceScreens.tsx`): race card (GP and year, circuit and country, local date and time, weather, laps) with countdown; big F1 start lights (one per second in the last 5 s, all out with "Via!"); a waving chequered flag; then the winner screen in place of the map (winner, team, P2/P3, fastest lap, next race card, "Si parte tra N s"). The header shows place, local date and time and a weather chip. Timers use the gateway's `serverNow`; a page opened mid-race does not replay the start or finish animations;
- pit-wall style standings, with the "predicted finish" view;
- the georeferenced 3D map or a 2D map (drawn from geo's circuit outline, with the gateway trace as fallback); the scene is refetched when the session changes;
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
- **An endless TV-style broadcast:** race card, start lights, chequered flag, winner screen and the next race, with no service restarted.
- **Italian commentary and race engineer** with local AI, a voice, and a fallback that works even without a GPU.
