# HANDOFF — PitWall AI

Status as of **2026-10-02**. For architecture, startup and demo see [README.md](README.md); for each service's role see [SERVICES.md](SERVICES.md). This file only covers status, decisions and remaining work.

The end-user UI, live commentary, voice and race-engineer answers are intentionally in Italian; developer-facing text is in English. The full Italian technical documentation is in `docs/docs.tex` (compiled: `docs/docs.pdf`; rebuild with `pdflatex docs.tex` twice, for the table of contents).

## Status: iteration 4 done, everything working and verified end-to-end (no LLM on this PC)

| Component | Status | How it was verified |
|---|---|---|
| replayer | ✅ | Playlist `RACES=9590,9515,9523` (Monza, Imola, Monaco 2024) cached in `data/`, looped with the `f1.session` lifecycle. Selftest ok. |
| Kafka, kafka-init, kafka-ui | ✅ | 15 topics (including `f1.audio` and the control topic `f1.session`, 1 partition). `f1.drivers` is compacted. Retention configs applied (1 h on location/telemetry/agg, 1 day on the rest). |
| spark-stream | ✅ | Insights and events, including `battle` (DRS range). Queries restarted per session with a fresh checkpoint and `processor_ready` handshake. `strategy.py` selftest ok (now also constant tyre age). |
| geo | ✅ | Monaco 1.4 m (fallback on public roads), Monza 2.1 m, Imola 1.9 m. Monza: scale 0.0998 m per unit, 11 OSM-named corners, 3379 buildings, 45 woods. Laps from the data (Monaco 78, Monza 53, Imola 63). ICP selftest ok. |
| commentator and engineer | ✅ | Template mode, Ollama off. Follow the session switch on the loop. Selftest ok (including the lights-out and podium lines). |
| tts | ✅ | A 612 KB wav generated from real commentary and served by `/api/audio`. Selftest with real synthesis in the build. |
| gateway | ✅ | Per-session views and lifecycle, ghost and delta (`bun test` ok), conflated telemetry, proxy to geo and tts. |
| UI | ✅ | Screenshots checked: desktop 1440×900, mobile 412 px, follow, onboard, helicopter, 3D with satellite. Plus `bun test` (8 tests: strategy, sun, race card). |
| Logstash → ES → Kibana | ✅ (partial) | Daily indices with the `f1-retention` ILM policy attached, data views `f1-<topic>-*` created. **Kibana dashboards are missing.** |

## Iteration 2
- **Layout:** full-height standings on the left (20 rows, no scroll), large map on the right, deck at the bottom. The timeline was removed on request (not useful).
- **Visual identity:** color carries information. Pit-board yellow is the only interaction color; purple and green keep their timing meaning. Barlow and Barlow Condensed fonts bundled locally.
- **Follow:** click the row or the 3D car; click again or `Esc` to exit.
- **Camera director:** chase → trackside → onboard → helicopter → trackside → tracking shot, with hard cuts. A shot can also be pinned. The camera never goes below the terrain; in onboard the followed car is hidden.
- **Real 3D scene** from the `geo` service, plus code-generated grandstands, pit boxes, gantry, kerbs and corner signs.
- **Features:** "Box now?", battle radar, onboard HUD, ghost and delta, predicted finish, real sun, rain, voice.

## Iteration 3 (2026-10-02)

- **Grandstands:** they were rotated by 90° (`rotation.y = yaw - π/2`). Now parallel to the track, with tiers facing outward. `clearOfTrack()` discards grandstands and boxes too close to the track, on any circuit.
- **Cars:** code-generated F1 car in `makeCar` (scene3d.ts): nose, sidepods, engine cover with airbox and fin, halo, wings with endplates, race number. Tyre sidewalls show the live compound color. Geometries shared between cars. Onboard uses a T-cam above the airbox.
- **Voice:**
  - `tts` has two engines (`TTS_ENGINE`): Piper (CPU, Italian and English voices) and Chatterbox Multilingual (GPU, via `docker-compose.gpu.yml`);
  - text is split by language (`lang_of`, `segments`);
  - latest-wins: only the most recent sentence is read;
  - the UI interrupts old audio and the lower third shows the text on air.

  Verified on Piper: 36 commentary lines and 36 audio clips, no lag.
- **Commentator:** template commentary by default (`COMMENTARY_LLM=false`), no more "(era P..)", Italian translation of race-control messages (`race_control_it`, tested).
- **Track change:** automatic. Imola (9515) verified: 1.9 m error, 63 laps, named corners. `replay.ps1 -List` lists races.
- **Scripts:** the `-GPU` flag (Ollama plus Chatterbox) replaces `-AI`.

### To try on the home PC (RTX 4070 Super)
1. Install Docker Desktop (with WSL2 GPU support), clone the repo and copy the `data/` folder from the laptop, saving downloads and avoiding the OpenF1 block during live sessions.
2. `.\start.ps1 -GPU`. The first time Chatterbox downloads its weights (~2 GB) into the `hf-cache` volume, and Ollama pulls `MODEL` (set `qwen3:8b` in `.env`).
3. Listen to the voice. For a different timbre, add `voices/telecronista.wav` (10 seconds). If it is too emphatic or too flat, set `TTS_EXAGGERATION` in `.env` (0.3–0.9).
4. Check that `qwen3:8b` honors `think=false`: the engineer should answer in a few seconds. If it thinks too long, go back to `qwen3:4b-instruct`.
5. Access from the laptop: Tailscale on both PCs, then `http://<home-pc>:3000` (see README).

## Remote server setup (2026-10-02)

Goal: backend on a server/PC, UI from any other PC, with no heavy work on the client (TTS included, which always ran on the server: the browser only plays WAVs).
- **Measured client load:** with the 3D view, the browser was blocked for ~2 s at load. A CPU profile showed per-frame object overhead (each car had ~35 meshes) plus one-off shader compilation and texture upload; the 2D view costs ~0.2 s.
- **Moved to the server:** `geo` now produces `buildings.glb` (buildings extruded with `trimesh`) and the sampled tree list. The client only uploads geometry and fills an InstancedMesh. `geo` also sends `elev`, so client and server share one terrain exaggeration.
- **Lighter rendering:** car parts merged per material, from ~35 to 6 draw calls per car, with geometry shared by all cars. Battle lines reuse one preallocated buffer instead of being rebuilt every frame. Per-frame CPU in the profile dropped about 3x.
- **Graphics preset:** *Alta / Leggera*, automatic on clients with ≤ 4 cores or ≤ 4 GB of memory. Leggera has no shadows, renders at 1x and uses the 2048 px satellite and 2500 trees.
- **Network:**
  - Kafka UI, Kibana and Elasticsearch bind to `127.0.0.1` (`ADMIN_BIND`); only port 3000 (`UI_PORT`) is public.
  - `BASIC_AUTH` is optional, for public exposure; verified 401/200 on HTTP and on the WebSocket.
  - WebSocket compression is on; versioned assets are served as immutable.
- **Linux scripts:** `start.sh`, `replay.sh`, `stop.sh` mirror the PowerShell ones. They are executable in git and were tested from Git Bash.
- **Remaining startup cost on the client** is shader compilation plus texture upload. In headless tests it is inflated by software rendering (~1.8 s high, ~1.0 s low); on a real GPU it is much lower. Option if ever needed: KTX2/Basis textures and Draco for the GLB.

## UI states and favicon (2026-10-02)

- **Favicon:** `services/web/public/favicon.svg` (yellow pit board, "P", chequered strip), plus PNG 32 px and a 180 px apple-touch icon rendered from it.
- **Inline splash** in `index.html`: logo and the five start lights, painted before the JS bundle arrives.
- **`Screens.tsx`:** `StartLights`, `FullScreen`, `ErrorBoundary`, `useCountdown`, `hasWebGL`.
- **States:**

  | State | What the UI shows |
  |---|---|
  | Connecting | Full-screen start lights. |
  | Server unreachable | After 3 failed attempts: red-flag screen with checks, a countdown and "Riprova ora". Reconnection uses exponential backoff, 1 s to 15 s. |
  | Connection lost after start | Non-blocking banner; the last data stays visible. |
  | No race data yet | Tower skeleton and "In attesa del via" on the map. |
  | Before the start | Race card with countdown, then the start lights (iteration 4). |
  | Race over | Waving chequered flag, then the winner screen with the next race (iteration 4). |
  | 3D scene still building / unavailable | Note on the map. |
  | No WebGL | 2D only. |
  | 3D crash | Fallback offering 2D or the light preset. |
  | App crash | Reload screen. |

- **Bug fixed along the way:** race-control messages were keyed by driver number, so they spread over three partitions and were read back out of order. That gave the wrong "latest message" and could give the wrong SC/VSC state. Race-wide topics (`f1.race_control`, `f1.weather`) now use one constant key (`partition_key()` in the replayer, with a selftest).

## Iteration 4: race playlist in a loop (2026-10-02)

Goal: a TV-style endless broadcast. Races play one after the other with race card, start lights, chequered flag and winner screen, and **no service is restarted between races**.

- **Config:** `RACES=9590,9515,9523` (Monza, Imola, Monaco 2024), `PRE_START=30`, `INTERMISSION=45`. `SESSION_KEY` is gone. `replay.ps1 -Session` / `replay.sh --session` now write `RACES` (one key or a comma list). The replayer downloads all races at startup (plus `meeting.json` for the GP name).
- **Control topic `f1.session`** (1 partition, 1 day), event choreography:

  | Event | From | Content |
  |---|---|---|
  | `session_start` | replayer | Session key, race card (meeting and official name, circuit, place, country, lights-out UTC, GMT offset, laps, year, weather at the start), `start_in`. |
  | `processor_ready` | spark-stream | Queries restarted for the session and the grid computed. The replayer waits up to 150 s (cold Spark: about 100 s). |
  | `race_start` | replayer | Lights out. |
  | `session_end` | replayer | Final classification (from the last positions), fastest lap, next race card, `next_in`. |

  Replayer per race: `session_start` → drivers → wait `processor_ready` → fast-forward of the pre-start state (no location/telemetry) so the tower shows the grid → `race_start` at the deadline → paced replay at `SPEED` (red-flag suspensions fast-forwarded, 30 s kept at both ends: Monaco 2024 stood still for 39 minutes and the UI looked frozen) → stop at chequered flag + 2 min of race time → `session_end` → sleep `INTERMISSION` → next race.
- **spark-stream:** `Processor` in `job.py` follows `f1.session` (new `confluent-kafka` dependency). On each `session_start` it stops both queries, deletes old checkpoints, restarts them with `/checkpoints/<session>-<ts>`, `startingTimestamp` = announcement time (`startingOffsetsByTimestampStrategy=latest`, `failOnDataLoss=false`) and a `session_key` filter, then publishes `processor_ready`. The JVM stays up; crashed queries are restarted without re-announcing. Fixed: `strategy.degradation()` crashed on constant tyre age (`statistics.linear_regression`: "x is constant").
- **gateway:** per-session views (last 3); messages older than the latest `session_start` of the same session are dropped (previous lap of the playlist); lifecycle preloaded from `f1.session` before the main consumer; the snapshot carries `lifecycle` (session, phase `idle|prestart|racing|finished`, card, `startAt`, results, next, `nextAt`, `serverNow`); a new snapshot is broadcast on `session_start`, a `lifecycle` message on the others; `/api/scene?session=K`; history on `f1-timing-*` filtered by session.
- **geo:** builds every race in `RACES` (waits for the replayer's `session.json`), serves `/scene.json?session=K` and per-session assets. Monaco: OSM tags only part of the street circuit as raceway (31.6 m error), so there is a fallback alignment on public roads (Overpass `highway` within 1800 m), accepted only if an independent raceway check gives a median ≤ 15 m: 1.4 m. Race laps from the data (Monaco 78 instead of 94 from the 305 km rule). Errors: Monaco 1.4 m, Monza 2.1 m, Imola 1.9 m.
- **commentator/engineer:** follow `f1.session` (preload to the end), keep only the current session, reset the view at every `session_start`, tag outputs with the session. Commentary says `Semaforo verde a <place>, si parte!` at `race_start` and "Bandiera a scacchi! Vince X davanti a Y e Z." at `session_end`. **tts** no longer filters by session (latest-wins on whatever the commentator says).
- **UI:** new `RaceScreens.tsx`: race card (GP and year, circuit and country, local date and time from `gmt_offset`, weather: air, track, humidity, wind, rain; laps) with countdown during prestart; big F1 start lights (one per second in the last 5 s, all out at `race_start` with "Via!"); waving chequered flag (5 s); then the winner screen replaces the map (winner, team, P2/P3, fastest lap, next race card, "Si parte tra N s"). The header shows place, local date and time and a weather chip. `useScene` refetches on session change. Timers use `serverNow` against clock skew; the first snapshot after opening the page does not replay the start/finish animations.
- **Retention for the endless loop:** Kafka 1 h (10-minute segments) on `f1.location`, `f1.telemetry`, `f1.telemetry.agg`, 1 day on the others, `f1.drivers` compacted. Elasticsearch: daily indices `f1-<topic>-YYYY.MM.dd` (Logstash, `@timestamp` = ingestion time), ILM policy `f1-retention` deleting after 2 days (`es-setup`), Kibana data views `f1-<topic>-*`. Verified: retention configs applied, daily indices with the ILM policy attached.

### Two reported bugs: root causes
1. **2D map showed dots on empty space after switching from 3D.** The 2D map drew the gateway's accumulated trace, which was only sent in the initial snapshot: a client that connected early got a partial trace forever. Fix: `TrackMap` uses geo's `scene.circuit.outline` (always complete), falling back to the trace, and the gateway now streams the trace (topic `track`, every 2 s while it grows).
2. **Tower empty for a long time.** Measured 132 s between the first replayer message and Spark's first insight: JVM start plus a first batch with the whole telemetry backlog. Fix: the `processor_ready` handshake plus reading from the session timestamp. Measured now: cold Spark start, first insight 24 s after lights out (Monaco); warm, first insight 12 s **before** lights out (grid from the fast-forward, Monza).

### Verification
End to end at `SPEED=40`, `PRE_START=15`, `INTERMISSION=20`: Monaco → Monza → Imola → Monaco cycle. Winners correct: Monaco 2024 Leclerc (Piastri, Sainz), Monza 2024 Leclerc (Piastri, Norris), Imola 2024 Verstappen (Norris, Leclerc). Selftests: replayer, commentator, tts, spark strategy; `bun test` in web (8 tests) and gateway.

### Open points
- **Cold-start Spark:** on the very first race after `start.ps1` the first batch still lands ~24 s after lights out (JVM warm-up); later races are ready before the start.
- **Cool-down commentary:** the replay stops 2 minutes of race time after the flag, so the commentary may narrate a few post-flag position changes during that window.

## Decisions (and why)
- **Replay instead of live:** OpenF1 live is paid. Hooking it up only needs another adapter writing to the same topics.
- **`qwen3:4b-instruct` model** on a 4 GB GPU. `qwen3:4b` became a *thinking* model and generates thousands of tokens; `llama3.2:3b` makes up facts. With more VRAM: `qwen3:8b`.
- **Kafka 3.9, not 4.x**, for kafkajs compatibility.
- **Two-stage georeferencing.**
  - A global search with FFT correlation over every rotation avoids local minima: OSM raceways also include ovals and other layouts.
  - Then a trimmed ICP: first rigid (scale fixed at 0.1, since F1 units are decimeters), then with scale limited to ±10%. Unbounded, ICP shrinks the track to fit it inside the oval.
- **Race laps:** from the replayed lap data when cached (Monaco runs 78 laps, ~260 km); fallback `ceil(305 km / length - 0.1)`, since the MultiViewer outline is about 1% shorter than the real track.
- **Lifecycle as choreography, not orchestration:** the replayer only announces phases on `f1.session`; each service reacts on its own. The only reply is Spark's `processor_ready`, because starting the race before the queries read it left the tower empty. Queries are restarted inside the running JVM, since the JVM start is the slow part.
- **Fresh Spark checkpoint per race:** races loop and their dates go backwards; an old watermark would drop them as late data.
- **Esri World Imagery for satellite.** Chosen by the user; attribution is shown in the UI. Licensing for the offline cache is a gray area: review it for public use.
- **Heuristics marked `ponytail:`:** pit probability, undercut, predicted finish (linear model, degradation capped at 3 s).

## No-LLM mode (currently active)
`docker compose up -d` uses only the base file, without Ollama. Commentary is template-based (and the voice still reads it); the engineer answers with `prompts.offline_answer()`. On the GPU PC: `.\start.ps1 -GPU`, which adds `docker-compose.gpu.yml` (Ollama, `ollama-pull` and the Chatterbox voice). To make it that machine's default, add to its `.env`: `COMPOSE_FILE=docker-compose.yml;docker-compose.gpu.yml`.

## Known issues / caveats
1. **OpenF1 during live sessions** blocks all unauthenticated requests, history included. Sessions already in `data/` work; a new session must be downloaded outside race hours.
2. **Overpass servers** often return 504. `geo` tries 3 mirrors for 3 rounds and caches every response (`data/<session>/osm_*.json`, `tiles/`).
3. **RAM:** Docker has ~7.4 GB. For development start only the services you need.
4. **Volume reset only to start over:** the playlist loop needs no reset (fresh checkpoint per race, stale messages dropped, bounded retention). Changing `RACES` or starting from the first race goes through `replay.ps1`, which, like `stop.ps1`, wipes `kafka`, `spark-checkpoints` and `es`.
5. **Line endings:** scripts edited by Python on Windows became CRLF and `sh` in the container failed (kafka-init blocked every dependent service). `.gitattributes` now enforces `eol=lf`.
6. **Git Bash:** `docker compose exec ... /opt/...` needs `MSYS_NO_PATHCONV=1`.
7. **Automated screenshots:** with Bun, headless Edge startup times out; with Node it works (`playwright-core`, `channel: "msedge"`).

## TODO (by priority)
1. **Test everything with the LLM on the powerful PC** (`.\start.ps1 -GPU`), especially the camera director with voice and the engineer's answers.
2. **Kibana dashboards:** create them from the data views, export to `services/kibana/dashboards.ndjson` and import them in `services/setup/kibana.sh`.
3. **Optional:**
   - Telegram bot (`/follow`, `/ask` on the same request-reply);
   - team-radio transcription with faster-whisper on CPU;
   - MLlib model for pit probability;
   - session selector in the UI (the gateway already keeps the last 3 sessions);
   - warm up Spark at startup to remove the cold-start delay on the first race.

## Key files
- `services/replayer/main.py`: `Conductor.run()` (race lifecycle), `race_window()`, `race_card()`, `final_results()`.
- `services/spark-stream/job.py`: `Processor` (session switch, handshake).
- `services/gateway/index.ts`: `lifecycle()`, `snapshot()`, `preloadLifecycle()`, per-session views.
- `services/web/src/RaceScreens.tsx`: race card, start lights, chequered flag, winner screen.
- `services/geo/main.py`: `coarse()` (FFT), `icp()` + `umeyama()`, `georef()` (with the public-road fallback), `race_laps()`, `sample_tiles()`.
- `services/web/src/scene3d.ts`: scene builders (terrain, track, kerbs, gantry, grandstands, buildings, trees).
- `services/web/src/Track3D.tsx`: render loop, camera director, sun, ghost, battles.
- `services/web/src/strategy.ts`: `pitSim`, `battles`, `predictedOrder`, `neutralization`.
- `services/gateway/ghost.ts`: ghost lap and delta.
- `services/tts/main.py`, `services/spark-stream/strategy.py`, `services/commentator/{main,tools,prompts}.py`.
