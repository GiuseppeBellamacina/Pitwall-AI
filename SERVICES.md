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
5. Plays the races (`RACES`, default Monza, Imola, Monaco 2024) one after the other in an endless loop and conducts their lifecycle on `f1.session`. Before each race it waits until the gateway reports a connected UI (`WAIT_UI`, `GET /ui`). Per race: `session_start` (race card: GP, circuit, place, date, weather; no start time yet, the UI says "preparing") → drivers → the pre-start state (grid, tyres) is fast-forwarded without location/telemetry → wait for `processor_ready` from Spark → the last pre-start position of every car is published (the grid is on screen) → `countdown` (`PRE_START` seconds of countdown and start lights, started only now) → `race_start` (held if the UI went away) → paced replay at `SPEED`, red-flag suspensions fast-forwarded → chequered flag + 2 minutes → `session_end` (classification, fastest lap, next race) → `INTERMISSION` seconds.

**Why.**
- **OpenF1 live data is paid, history is free**: replay makes the demo always available.
- The cache is also needed because **during a live F1 session OpenF1 blocks all unauthenticated requests, historical ones included**.
- It normalizes data into an internal schema:
  - a lap becomes known *at lap end*, not when it starts;
  - `"+1 LAP"` becomes `null`.

  This way the rest of the system does not depend on the source's quirks.
- The handshake with Spark avoids starting a race while the stream processor is not yet reading it (cold JVM, previous race's queries). Everything that needs warming up happens during "preparing", never after the countdown.
- The UI gate (`WAIT_UI`) guarantees that nobody opens the page on a race already in progress.

**Patterns:** Adapter / Anti-Corruption Layer, Producer, Choreography (conductor of the lifecycle), Gate.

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
7. Terrain height is interpolated on the same triangles the browser renders (`height_at`), so server geometry matches the client mesh on slopes. Buildings are placed on the lowest ground under their footprint (buried 2 m, the client reshapes the terrain near roads) and overlapping footprints are merged (a footprint more than 60 % covered by a taller one is dropped).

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
**What.** Ollama runs the LLM on the GPU (`MODEL`, default `gemma4:e4b`, 6.6 GB); `ollama-pull` downloads the model on first start. Together with Chatterbox the stack uses about 10 GB of a 12 GB GPU.

**Why.** The requirement was a fully local AI. They live in `docker-compose.gpu.yml`, the override that holds everything using the GPU (including the Chatterbox voice): the base file runs on any PC, and without the override the circuit breaker stays open (templates). `gemma4:e4b` was chosen with a benchmark on this project's prompts against `qwen3:4b-instruct`, `qwen3.5:4b` and `qwen3.5:9b` (README, "Model choice"): the best Italian and the most faithful to the data at about 0.5 s per line.

## commentator
**What.**
1. Listens to events and insights and keeps a materialized view of the current race. It reads `f1.session` to its end first, keeps only the current session (dropping messages older than its latest `session_start`) and narrates only new events.
2. Picks the most important events (race control > overtake > battle > pit stop…), dropping repeats of the same type and driver.
3. Composes the Italian commentary and publishes it on `f1.commentary`:
   - **Template mode** (default): sentences from templates, joined, at a fixed rhythm (`COMMENTARY_EVERY`); common race-control messages are translated (penalties, track limits, safety car…). A stop longer than 2 minutes (red flag) is told in minutes, not seconds.
   - **LLM mode** (`COMMENTARY_LLM=true`): events pile up while the previous line is being spoken; the `Speaker` learns from `f1.audio` (the tts publishes each audio with its duration) when the voice will be free and, shortly before, the LLM summarizes up to `COMMENTARY_BATCH` distinct events in 1-2 short sentences. The LLM also sees the last four lines (to continue them, not repeat them), the standings are only context, positions are written as P7. The line is then synthesized while the previous one is still being said, so the voice never waits and never lags.
   - An event is narrated once; a line nearly equal to a recent one (difflib ratio ≥ 0.75) is dropped, because the small model tends to answer the same thing twice.
4. Announces lights out (e.g. "Semaforo verde a Monaco, si parte!") at `race_start` and the podium ("Bandiera a scacchi! Vince X davanti a Y e Z.") at `session_end`.

**Why.**
- **Pacing:** at 5x more events arrive than any voice can read; instead of dropping lines it summarizes what piled up, which also makes the commentary less mechanical.
- **Circuit breaker:** if Ollama does not respond, it switches to template sentences and retries after 30 s.
- It rebuilds state by re-reading Kafka from the beginning, but narrates only new events.
- LLM replies are cleaned of reasoning blocks and markdown (gemma likes `**bold**`).

**Patterns:** Circuit Breaker + Fallback, Backpressure / pacing, Throttling, Materialized View, Event Sourcing.

## engineer
**What.** Same image as the commentator, with `ROLE=engineer` and the same session handling. It answers questions arriving on `f1.questions` with a **tool-calling agent**: the LLM calls functions such as `get_driver`, `compare_drivers` and `strategy_alerts`, which read the live state. The answer goes to `f1.answers` with the same `correlation_id`. Without the LLM it still answers, recognizing drivers and keywords such as "undercut" or "gomme" in the question.

**Why.**
- Answers are grounded in real data, not hallucinations.
- The shared consumer group makes it scalable (`--scale engineer=2`).

**Patterns:** Request-Reply over messaging, Competing Consumers, Tool-using agent.

## tts
**What.** Listens to `f1.commentary` (no session filter: the commentator already speaks only about the current race), synthesizes the sentence into a wav, serves it over HTTP and publishes it on `f1.audio` with the URL, the text and the **duration** (used by the commentator to pace the next line). Two interchangeable engines:
- **Piper** (CPU, default): Italian voice plus an English voice;
- **Chatterbox Multilingual** (GPU, with `-GPU`): natural voice, tone set by `TTS_EXAGGERATION` (0.7), cloning of a reference voice: `voices/telecronista.wav` or any other `.wav` in `voices/`, looked up on every line so a new file is used without restarting. The reference is embedded once, not on every line; a warm-up sentence is synthesized at start (before `tts ready`) so the first real line is not slow.

Text is split into Italian/English segments (race-control messages left in English are read with English pronunciation) and the Italian is prepared for speech (`speakable`):
- acronyms and English terms are respelled (`PRONUNCIATION`: DRS → "dierresse", VSC → "viesseci", undercut, safety car…); positions P7 → "pi sette";
- every number is spelled out in Italian (`num2words`): "2377.5s" → "duemilatrecentosettantasette virgola cinque secondi", lap times as minutes and seconds. The on-screen text is unchanged.

**Why.**
- It gives the commentary a voice even without GPU and without LLM.
- **Latest-wins:** if several sentences arrive while it is synthesizing, it reads only the most recent, so the voice never lags behind the race (with LLM commentary at most one is in flight).
- It is a consumer added without modifying any other service: concrete proof of Kafka's decoupling.
- Chatterbox needs `setuptools<81` (its watermarker imports `pkg_resources`) and downloads a tokenizer model from GitHub at start, cached in the `pkuseg` volume.

**Patterns:** Strategy (TTS engine), Independent consumer, Latest-wins (load shedding), Dead Letter Queue.

## logstash
**What.** Declarative pipeline that copies Kafka topics (including `f1.session`) into daily Elasticsearch indices (`f1.timing` → `f1-timing-YYYY.MM.dd`). `@timestamp` is the ingestion time, so daily indices and their retention follow the wall clock; the race time stays in `date`.

**Why.** It is the course's ingestion tool. Moving data between systems is configuration, not application code. Daily indices turn retention into deleting whole indices.

## elasticsearch / es-setup
**What.** Elasticsearch is the queryable history store. `es-setup` creates an index template that maps all numbers as `double`, so a first integer value does not truncate later decimals, and the ILM policy `f1-retention` (attached by the template) that deletes indices after 2 days, since the playlist loops forever.

**Why.** It is the read side of CQRS for history: for example the lap-time chart of the selected driver. Kafka remains the write side.

**Patterns:** CQRS (read model).

## kibana / kibana-setup
**What.** Kibana (port 5601) for exploring data; `kibana-setup` creates one data view per topic over its daily indices (`f1-<topic>-*`) with **`@timestamp` (arrival time)** as time field, imports `kibana-objects.ndjson` (saved searches and the dashboard **PitWall AI: live**: commentary, events, race control, Spark strategy per driver, DLQ, plus a legend, and three Lens charts: tyre degradation per driver, pit probability per driver, events per type) and makes Kibana open on it with "Last 15 minutes" and a 5 s refresh. `date` inside each row is the race time (2024): used as time field, a range of "now" would show nothing.

**Why.** It enables ad hoc analysis (stints, aggregated telemetry, penalties) without writing code. Rebuild the setup with `docker compose run --rm kibana-setup`.

## gateway + UI
**What.** A **Bun** server that:
- consumes Kafka and keeps one in-memory view per session (the last 3), sent as a snapshot to every new browser. It reads `f1.session` to its end before the main consumer starts, and drops messages older than the latest `session_start` of the same session (a previous lap of the playlist);
- exposes `GET /ui` (number of connected browsers, never behind auth): the replayer's start gate;
- tracks the race lifecycle (`session_start`, `countdown`, `race_start`, `session_end`): the snapshot, which also carries the last known position of every driver, includes `lifecycle` (session, phase `idle`/`prestart`/`racing`/`finished`, race card, start time, results, next race and its time, `serverNow` for clock-skew correction). A new snapshot is broadcast at `session_start`, a `lifecycle` message on the other events;
- streams the fallback circuit trace (topic `track`, every 2 s while it grows), not only in the initial snapshot;
- streams updates over WebSocket. For positions, telemetry and ghost it sends only the latest value per driver, every 200 ms (conflation);
- computes the **ghost lap and live delta** (`gateway/src/state/ghost.ts`);
- exposes `/api/ask` (request-reply over Kafka), `/api/history` (Elasticsearch `f1-timing-*`, filtered by session), `/api/scene?session=K`, `/api/buildings.glb`, `/api/satellite*.jpg` (to `geo`) and `/api/audio` (to `tts`); versioned assets are served as immutable, so a remote client downloads them once;
- compresses WebSocket messages (permessage-deflate) and the scene/GLB (gzip), for UIs opened over the internet;
- optionally asks for a password (`BASIC_AUTH`) on every request, WebSocket included;
- serves the built React UI.

The UI (React + three.js) offers:
- the race lifecycle screens (`components/race/`): "preparing" until the countdown is announced, then race card (GP and year, circuit and country, local date and time, weather, laps) with countdown; big F1 start lights (one per second in the last 5 s, all out with "Via!"); a waving chequered flag; then the winner screen in place of the map (winner, team, P2/P3, fastest lap, next race card, "Si parte tra N s"). The header shows place, local date and time and a weather chip. Timers use the gateway's `serverNow`; a page opened mid-race does not replay the start or finish animations;
- pit-wall style standings, with the "predicted finish" view;
- the georeferenced 3D map or a 2D map (drawn from geo's circuit outline, with the gateway trace as fallback); the scene is refetched when the session changes;
- an automatic camera director (chase, onboard, trackside, helicopter, tracking shot); cars follow the slope (pitch on climbs, roll on cross slopes) and rest on the asphalt;
- a 3D world whose road is level across and whose terrain is shaped around it (no road tilted into a hillside), with two graphics presets: *Alta* (shadows, 384² terrain, asphalt texture, guard rails, light poles that glow at dusk, mixed trees with trunks) and *Leggera* (automatic on weak clients);
- everything of a race (cars, teams, selected driver, lap chart) is dropped when the next race starts;
- the onboard HUD, the best-lap ghost, battle lines and the "Box now?" simulator;
- the real sun position, rain, the commentary overlay with voice (lines queue behind the one being spoken, played at `VOICE_RATE` 1.15) and the chat with the pit wall.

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
- **Italian commentary and race engineer** with local AI, a cloneable voice, LLM commentary paced by the voice, and a fallback that works even without a GPU.
- **Nobody joins a race in progress:** the system prepares everything first and starts the race when a browser is on the UI.
