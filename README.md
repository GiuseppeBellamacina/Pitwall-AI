# PitWall AI

An **AI Formula 1 race engineer**, real-time and fully local.

![PitWall AI](assets/screenshot.png)

It replays a playlist of real Grands Prix (OpenF1 data) in an endless loop through a Docker microservice pipeline:
- each race has a pre-race card with start lights, then a winner screen and the next race, with no service restarted in between;
- the race runs **in the real place**, rebuilt in 3D from satellite imagery, terrain and real buildings, with a TV-style camera director;
- Spark computes strategy: gaps, tyre degradation, undercut, pit probability, DRS-range battles;
- a local LLM (Ollama, `gemma4:e4b`) **commentates the race**, with a cloned or default voice, and **answers questions** using tools that read live data;
- the system starts **only when everything is ready and a browser is on the UI**: nobody joins a race already in progress.

The end-user UI, live commentary, voice and race-engineer answers are intentionally in Italian. The full Italian technical documentation is in `docs/docs.tex`.

What each service does and why: **[SERVICES.md](SERVICES.md)**.

Project for *Technologies for Advanced Programming* (UNICT, DMI).

## Architecture

```text
              ┌──────────── OpenF1 (history 2023+, free) ─────────────┐
              ▼                                                        │
         [replayer] ── adapter: normalize + replay RACES in a loop at SPEED
              │
              ▼
   ┌─────────────────────── Kafka (KRaft) ───────────────────────┐
   │ f1.location  f1.telemetry  f1.timing  f1.race_control  ...  │
   │ f1.session (race lifecycle: every service follows it)       │
   └──┬───────────────┬──────────────────┬───────────────┬───────┘
      │               ▼                  │               │
      │        [spark-stream]            │               │
      │   • 10 s telemetry windows       │               │
      │   • per-driver state (tyres,     │               │
      │     degradation, undercut, pit %)│               │
      │        │ f1.insights f1.events   │               │
      │        ▼                         ▼               ▼
      │   [commentator] ◄──► [ollama]  [logstash] ──► [elasticsearch] ──► [kibana]
      │   [engineer]    ◄──►  (GPU)                          ▲
      │        │ f1.commentary / f1.answers                  │ /api/history
      ▼        ▼                                             │
   [gateway Bun] ── WebSocket + REST ──► [UI React + three.js] ─┘
        ▲      ▲
      [geo]  [tts] ◄── f1.commentary ──► f1.audio (url + duration) ──► [commentator] paces the next line
   (OSM, satellite,   (Piper / Chatterbox)
    terrain, corners)
```

| Service | Technology | What it does |
|---|---|---|
| `replayer` | Python + uv | Downloads every race in `RACES` from OpenF1 and caches it in `./data`. K-way merges (`heapq.merge`) all sources and republishes them to Kafka at `SPEED`, one race after the other in a loop. Conducts the race lifecycle on `f1.session` (see below). |
| `kafka` + `kafka-init` | Apache Kafka 3.9 (KRaft) | Event backbone. Topics are created explicitly; `f1.drivers` is *compacted*, `f1.session` has one partition (total order). Retention is bounded for the endless loop: 1 h on `f1.location`, `f1.telemetry`, `f1.telemetry.agg`, 1 day on the rest. |
| `kafka-ui` | kafbat | Browse topics, messages and consumer lag. |
| `geo` | Python + uv, numpy, Pillow | Aligns each F1 track to the real map (FFT + ICP/Umeyama, ~2 m error; street circuits also on public roads). Builds one scene per race from Esri satellite, Terrarium terrain, OSM buildings and woods, and corner names. |
| `spark-stream` | PySpark 4 Structured Streaming | Event-time windowing with watermark, plus per-driver `applyInPandasWithState`. Emits events, including DRS-range battles. Restarts its queries with a fresh checkpoint at every new race and replies `processor_ready`. |
| `ollama` + `ollama-pull` | Ollama, `gemma4:e4b` (`MODEL`) | Local LLM on the NVIDIA GPU (see "Model choice"). |
| `commentator` | Python + uv | Commentary. Template mode: events → priority → fixed rhythm (`COMMENTARY_EVERY`). LLM mode (`COMMENTARY_LLM=true`): events pile up while the voice speaks, then the LLM summarizes the important ones in 1-2 sentences, paced by the voice (`Speaker`: it knows from `f1.audio` when the audio ends, and prepares the next line just before). Repeats are dropped (event memory + similarity against the last lines). Announces lights out and the chequered flag with the podium. |
| `engineer` | Python + uv (same image, `ROLE=engineer`) | Tool-calling agent: answers questions from `f1.questions`. |
| `tts` | Python + uv, Piper (CPU) or Chatterbox Multilingual (GPU) | Italian commentary voice: `f1.commentary` → wav → `f1.audio` (url and duration). Respells acronyms and English terms (`PRONUNCIATION`: DRS → "dierresse", P7 → "pi sette") and spells numbers out in Italian (`num2words`). Clones `voices/*.wav` if present (picked up while running). Warms the model up at start. |
| `logstash` | Logstash 8 | Declarative Kafka → ES sink, one daily index per topic (`f1-<topic>-YYYY.MM.dd`). |
| `elasticsearch` + `kibana` | 8.17 | History and dashboards. `es-setup` adds the ILM policy `f1-retention` (delete after 2 days); `kibana-setup` creates the data views `f1-<topic>-*` (time field `@timestamp`, the arrival time) and the dashboard **PitWall AI: live**. |
| `gateway` | Bun + kafkajs | BFF: per-session views (the snapshot for a client that joins includes the last position of every driver), race lifecycle, WebSocket stream, ghost lap and delta, proxy to `geo` and `tts`, `/api/ask`, `/api/history`, `/ui` (number of connected UIs: the replayer's start gate). Serves the UI. |
| UI | React + three.js (built with Bun) | See "Features" below. |

### Race lifecycle (`f1.session`)

The playlist runs forever and no service is restarted between races: every service follows the control topic `f1.session` (event choreography, one partition, so a total order).

| Event | From | Content / effect |
|---|---|---|
| `session_start` | replayer | Session key, race card (GP name, circuit, place, lights-out time, GMT offset, laps, year, weather at the start) The UI shows "preparing" (no start time yet). Spark restarts its queries, the commentator and the gateway reset their views, the UI shows the race card. |
| `processor_ready` | spark-stream | Handshake: queries restarted for that session and the pre-start state (grid) computed. The replayer waits for it up to 150 s (a cold Spark takes about 100 s the first time). |
| `countdown` | replayer | Sent once `processor_ready` has arrived and the grid positions are published: carries `start_in` (= `PRE_START`), so the countdown and start lights only begin when everything is warm. |
| `race_start` | replayer | Lights out: start lights go out in the UI, "Semaforo verde" in the commentary. |
| `session_end` | replayer | Final classification, fastest lap, next race card and `next_in` seconds: chequered flag, then the winner screen. |

Before each `session_start` the replayer waits until the gateway reports at least one connected UI (`WAIT_UI`, `GET /ui`), so the preparation and the countdown are seen by someone.

Per race the replayer does: `session_start` → drivers → wait for `processor_ready` → fast-forward of the pre-start state (no location/telemetry), so the standings show the grid → grid positions → `countdown` → `race_start` after `PRE_START` seconds (held if no UI is connected) → paced replay at `SPEED` (red-flag suspensions are fast-forwarded) → stop at chequered flag + 2 minutes of race time → `session_end` → `INTERMISSION` seconds → next race.

## Features

| Feature | Where |
|---|---|
| Race playlist in a loop (Monza, Imola, Monaco 2024 by default) with race card (GP, circuit, local date and time, weather, laps) and countdown, F1 start lights, waving chequered flag, winner screen (podium, fastest lap, next race) | `replayer`, `web/src/RaceScreens.tsx` |
| Real 3D world (satellite, terrain, buildings, woods, named corners) plus generated grandstands, pit boxes, gantry and kerbs. The road is level across and the terrain around it is shaped to it (no road sinking into a hillside); buildings sit on the lowest ground of their footprint and overlapping footprints are merged | `geo`, `web/src/scene/` |
| Graphics presets. *Alta*: shadows, 384² terrain mesh, asphalt texture, guard rails, light poles that glow at dusk, mixed conifers/broadleaves with trunks. *Leggera* (automatic on weak clients): no shadows, 192² mesh, small textures, 2500 cone trees | `web/src/track3d/`, `web/src/scene/` |
| Cars follow the terrain: pitch on climbs and descents, roll on cross slopes, never below the asphalt | `web/src/scene/ground.ts` (`tilt`), `web/src/track3d/Track3D.tsx` |
| Automatic camera director: chase, onboard, trackside, helicopter, tracking shot | `web/src/track3d/` |
| Click a driver (in the standings or on the 3D car) to follow; click again or `Esc` to return to the free camera | `web/src/hooks/useVoice.ts` |
| Onboard HUD: speed, gear, pedals, DRS, delta to best lap | `web/src/components/Hud.tsx`, `gateway/src/state/ghost.ts` |
| Best-lap ghost car | `gateway/src/state/ghost.ts` |
| Sound effects (switch "Suoni", off by default): engine, gear changes, tyre squeal and wind of the followed driver from their telemetry; the engines of the cars near the free camera (distance, stereo, Doppler); start lights, lights out, chequered flag. All synthesized with Web Audio, no sample files: the engine is a physical model (firing pulses through exhaust pipes, in `web/public/engine-worklet.js`); the "Volumi" panel sets general, engines, effects, signals and commentary volumes (saved in the browser) | `web/src/audio/` |
| Battle radar: gaps under 1 s highlighted in the standings and in 3D, and narrated in the commentary | `web/src/lib/strategy.ts`, `spark-stream/streaming/strategy.py` |
| "Box now?": where the driver rejoins if they pit now (real pit loss, with safety car and virtual safety car values) | `web/src/PitSim.tsx` |
| Predicted finish (projection from pace, degradation and remaining stops) | `web/src/lib/strategy.ts` |
| Real astronomical sun for the race location and time, rain from weather data | `web/src/sun.ts` |
| Commentary overlay and Italian voice: lines queue behind the one being spoken (one waiting at most), playback at `VOICE_RATE` | `tts`, `web/src/hooks/useVoice.ts` |
| Everything of a race (cars, teams, selection, lap chart) is dropped at the next race | `web/src/track3d/`, `App.tsx`, `LapChart.tsx` |

## Design patterns (where to find them)

| Pattern | Where |
|---|---|
| **Event-driven / Pub-Sub** | No service calls another directly: everything goes through Kafka. |
| **Choreography + handshake** | The race lifecycle on `f1.session`: each service reacts to `session_start` / `race_start` / `session_end` on its own; Spark replies `processor_ready` before the replayer starts the race. |
| **Event Sourcing / Replay** | The race is a log. `commentator`, `engineer` and `gateway` rebuild their state by re-reading topics from the beginning. |
| **Adapter / Anti-Corruption Layer** | `replayer/replayer/adapter.py` → `timing_events()`:<br>• `date` becomes the moment the data is known (a lap, at lap end);<br>• `"+1 LAP"` becomes `null`. |
| **CQRS + Materialized View** | Writes go to Kafka. Live reads come from in-memory views (`tools.STATE`, `view` in the gateway), historical reads from ES. |
| **Pipes & Filters** | replayer → spark → commentator → gateway: each stage does one thing. |
| **Request-Reply over messaging** | `/api/ask` → `f1.questions` → `f1.answers`, with a correlation id (`gateway/src/http/ask.ts`). |
| **Competing Consumers** | `engineer` uses a shared consumer group: `docker compose up -d --scale engineer=2`. |
| **Circuit Breaker + Fallback** | `commentator/commentator/llm.py` → `Breaker`: after 3 errors it switches to template commentary and retries after 30 s. |
| **Throttling / Conflation** | Template commentary is emitted at most every `COMMENTARY_EVERY` seconds, covering only the 3 most important events. The gateway sends only the latest position per driver, every 200 ms. |
| **Backpressure / pacing** | LLM commentary is paced by the voice: `Speaker` (`commentator/commentator/speaker.py`) learns from `f1.audio` when the audio ends and releases the next batch just before, so lines never pile up and the LLM + TTS latency is hidden. |
| **Gate** | The replayer holds each race until a UI is connected (`/ui`) and counts down only after Spark is warm (`countdown` event). |
| **Dead Letter Queue** | Spark and the commentator send invalid messages to `f1.dlq`, which is also indexed in ES. |
| **API Gateway / BFF** | `gateway` is the browser's only entry point, including to `geo` and `tts` (proxy). |
| **Cache-Aside** | `geo` builds the scene once and serves it from the cache in `data/<session>/`; the replayer also works from the cache. |
| **Health check** | `healthcheck` plus `depends_on: condition: service_healthy / completed_successfully`. HTTP services expose `/health`; Kafka workers touch `/tmp/alive` from their main loop and the check is that it is fresh (detects a hung process, not just a dead one). |

## Getting started

Requirements:
- Docker Desktop with NVIDIA GPU support (WSL2);
- ~8 GB of RAM assigned to Docker (12 GB VRAM covers `gemma4:e4b` + Chatterbox: about 10 GB in use);
- `uv` and `bun` only for local development and tests (everything else is installed inside the containers).

On Windows there are three PowerShell scripts in the project folder:

```powershell
.\start.ps1                  # start everything (no LLM); -Lite = only the UI services
.\start.ps1 -GPU             # NVIDIA GPU PC: Ollama (LLM) + Chatterbox voice on GPU
.\replay.ps1                 # replay the playlist from the start; options: -Speed 2, -StartAt 20, -Session 9515, -GPU, -Lite
.\replay.ps1 -Session "9590,9515,9523"   # -Session writes RACES: one race or a comma list (this is the default playlist)
.\replay.ps1 -List           # list available races (-Year 2023) and which are already cached
.\stop.ps1                   # stop everything and reset race state (cache and model are kept)
```

`start.ps1` returns only when **everything is operational**: containers healthy, init jobs done, gateway, voice engine loaded (`tts ready`) and the 3D scene of every race built. Then it opens the browser. The replayer keeps the first race on hold until a browser is connected; from `session_start` the UI shows "preparing" until Spark is warm, then the 30 s countdown, then the lights.

To remove everything (containers, volumes with the models, images, build cache) and start again from scratch: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml down -v --remove-orphans`, then `docker rmi` of the images and `docker builder prune -a`; the next `start.ps1` downloads and builds it all again.

```text
```

**Changing races.** `.\replay.ps1 -Session <key>` (or a comma list) is enough: the replayer downloads every race at startup and `geo` automatically builds the 3D scene of each circuit (about 6 minutes the first time; meanwhile the UI uses the simplified map). Tested on Monaco (1.4 m error, aligned on public roads too), Monza (2.1 m) and Imola (1.9 m, 63 laps, corners Tamburello, Villeneuve, Tosa, Piratella, Acque Minerali, Rivazza).

**Voice.** On the laptop the voice is Piper (CPU), with an English voice for race-control messages left in English. With `-GPU` it uses Chatterbox Multilingual: a more natural voice with adjustable tone (`TTS_EXAGGERATION`, default 0.7). Any `.wav` in `voices/` (about 10 s of clean Italian speech; `telecronista.wav` first) is cloned, at start and also while running; see `voices/README.txt`. Text is prepared for speech: acronyms respelled (DRS → "dierresse"), positions as "pi sette", every number spelled out in Italian.

**Commentary.** `COMMENTARY_LLM=false` (default in `.env.example`): templates, the LLM only serves the race engineer. `COMMENTARY_LLM=true`: the LLM summarizes what happened while the previous line was spoken, paced by the voice (see the `commentator` row and "Backpressure"). For a demo with voice use `SPEED=2`: at x5 events arrive faster than any voice can read them.

**Model choice.** `MODEL=gemma4:e4b` was picked after a benchmark on this project's prompts (RTX 4070 SUPER, no other GPU load, Oct 2026):

| Model | Time per line | Observed quality |
|---|---|---|
| `qwen3:4b-instruct` | 0.31 s | Short, sometimes sloppy; fastest |
| `qwen3.5:4b` | 0.52 s | Fluent but verbose, invents facts, ignores the length limit; invented tyre data in the tool test |
| `qwen3.5:9b` | 0.94 s | Verbose, invents facts; missed an open undercut window in the tool test |
| `gemma4:e4b` | 0.49 s | Best Italian, follows the 1-2 sentence format and the data, grounded tool answers |

Small samples, qualitative judgement; to go back set `MODEL=qwen3:4b-instruct`.

### Remote server: backend on one machine, UI from another

Everything heavy runs on the server: replay, Spark, LLM, **speech synthesis** (the browser only plays the WAV files it receives), ghost lap, strategy and all 3D geometry (`geo` triangulates the buildings into `buildings.glb` and samples the trees). The client only needs a browser: it downloads ~2 MB once (scene, buildings, satellite; cached) and renders.

**On the server** (Linux with Docker, or Windows with Docker Desktop):

```bash
git clone <repo> pitwall && cd pitwall
cp -r <laptop>/data ./data          # optional: reuse the cached races (avoids the OpenF1 live-session lockout)
cp -n .env.example .env                                                       # Linux/macOS (start.ps1 does this on Windows)
docker compose up -d --build                                                  # Linux/macOS
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build  # + NVIDIA GPU
.\start.ps1           # Windows       (-GPU, -Lite)
```

The helper scripts (`start.ps1`, `replay.ps1`, `stop.ps1`) are PowerShell only; on Linux/macOS use `docker compose` directly (config is `.env`, see `replay.ps1` for what a replay restart does).

**Ports.** Browsers need only **port 3000** (`UI_PORT`). Kafka UI, Kibana and Elasticsearch listen on `127.0.0.1` of the server by default (`ADMIN_BIND`), so they are never exposed by accident; reach them with an SSH tunnel (`ssh -L 5601:localhost:5601 -L 8080:localhost:8080 <server>`) or set `ADMIN_BIND=0.0.0.0` on a trusted LAN.

**Reaching the UI from another PC:**
- **Same LAN:** `http://<server-name-or-ip>:3000`.
- **[Tailscale](https://tailscale.com)** (recommended, free for personal use): install it on the server and the client with the same account, then open `http://<server-name>:3000`. Private VPN, nothing exposed to the internet, works from any network.
- **Cloudflare quick tunnel**, to show the demo to someone: on the server `cloudflared tunnel --url http://localhost:3000` gives a temporary public `https://….trycloudflare.com` URL (WebSocket included). When the UI is public, set `BASIC_AUTH=user:password` in `.env`: the gateway then asks for a password on every request, WebSocket included.
- VS Code port forwarding works too, but is tied to the editor session.

**Weak clients.** The 3D view has a *Grafica: Alta / Leggera* switch. *Leggera* (chosen automatically on clients with ≤ 4 cores or ≤ 4 GB of memory) turns off shadows, renders at 1x, uses the 2048 px satellite image and fewer trees. Live data over WebSocket is batched every 200 ms and compressed (permessage-deflate).

Or manually:

```bash
cp .env.example .env
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build   # with GPU: LLM + Chatterbox voice
docker compose up -d --build                # no LLM: commentary and race engineer in template mode
```

`docker-compose.yml` runs on any PC. `docker-compose.gpu.yml` is an override containing only the GPU delta: Ollama, the model download and the Chatterbox voice. Without the override the circuit breaker stays open:
- commentary is generated from templates;
- the race engineer still answers from data, recognizing named drivers and words like "undercut", "gomme", "pit".

The first start is slow because:
- `ollama-pull` downloads the model (~2.5 GB);
- the replayer downloads every race in `RACES` (~2 minutes each, respecting the OpenF1 rate limit), then caches it in `./data`;
- `geo` builds the scene of each circuit: about 6 minutes the first time (satellite tiles and Overpass), then instant from the cache;
- the Spark and `tts` images download the Kafka connector and the Piper voice at build time.

> ⚠️ During a live F1 session, OpenF1 blocks **all** unauthenticated requests, historical ones included. Races already in `./data` always work.

| URL | What |
|---|---|
| <http://localhost:3000> | PitWall UI |
| <http://localhost:8080> | Kafka UI (topics, messages, lag) |
| <http://localhost:5601> | Kibana (`f1-<topic>-*` data views already created) |
| <http://localhost:9200> | Elasticsearch |

### Configuration (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `RACES` | `9590,9515,9523` | Playlist replayed in a loop, in this order: Monza, Imola, Monaco 2024. Other sessions at `https://api.openf1.org/v1/sessions?year=2024&session_name=Race` (or `replay.ps1 -List`). |
| `SPEED` | `5` | Replay speed (1 = real time). |
| `START_AT_MIN` | `0` | Race minutes to skip: state is still built in fast-forward. |
| `WAIT_UI` | `true` | Hold every race until a browser is connected to the UI. |
| `PRE_START` | `30` | Seconds of countdown and start lights, counted from the moment everything is ready (Spark warm-up happens before, while the UI says "preparing"). |
| `INTERMISSION` | `45` | Seconds of winner screen between two races. |
| `MODEL` | `gemma4:e4b` | Ollama model, 6.6 GB (see "Model choice"). `qwen3:4b-instruct` is faster but sloppier. |
| `COMMENTARY_EVERY` | `8` | Minimum seconds between two commentary lines. |
| `COMMENTARY_LLM` | `false` | `true`: the LLM summarizes the events that piled up while the previous line was spoken, paced by the voice (requires `-GPU`). |
| `LLM_TIMEOUT` | `60` | Seconds before an LLM call is abandoned (the circuit breaker then falls back to templates). |
| `COMMENTARY_BATCH` | `6` | LLM mode: max events summarized per line. |
| `VOICE_RATE` | `1.15` | Playback speed of the voice in the UI (`VOICE_RATE` in `web/src/hooks/useVoice.ts`), used to time the next line. |
| `TTS_EXAGGERATION` | `0.7` | Chatterbox voice tone (`-GPU` only): 0.3 flat, 0.9 emphatic. |
| `UI_BIND` / `UI_PORT` | `0.0.0.0` / `3000` | Where the UI listens: the only port clients need. |
| `ADMIN_BIND` | `127.0.0.1` | Kafka UI, Kibana, Elasticsearch: server-only by default; `0.0.0.0` on a trusted LAN. |
| `BASIC_AUTH` | (unset) | `user:password` to protect the UI (HTTP and WebSocket) when it is reachable from the internet. |

### Starting over / changing races

The playlist never needs a reset while it runs: at every `session_start` Spark restarts its queries with a fresh checkpoint (`/checkpoints/<session>-<ts>`, old ones deleted) reading only from the announcement time, and the gateway and commentator drop messages older than the latest `session_start` of the same session (a previous lap of the playlist). Kafka and Elasticsearch retention bound the disk.

To change `RACES` or start the playlist over, `.\replay.ps1` restarts the stack; like `.\stop.ps1` it also wipes Kafka, checkpoints and Elasticsearch for a clean start. Manually:

```bash
docker compose down
docker volume rm pitwall_kafka pitwall_spark-checkpoints pitwall_es   # the ollama volume (model) is kept
docker compose up -d
```

## Exam demo (script)

1. **Data flowing.** Kafka UI shows the `f1.*` topics and consumer group lag.
2. **Live UI.** "Preparing" while Spark warms up, then race card, 30 s countdown and start lights (the race waits for the browser), then cars move on the map, the timing tower updates (tyres, gaps, pit %) and the AI commentary scrolls. At the flag: winner screen and the next race.
3. **Ask the pit wall.** "Chi rischia l'undercut?" ("Who is at risk of the undercut?"). The `engineer` logs show the tools called by the agent.
4. **Kibana.** Opens on the dashboard **PitWall AI: live** (last 15 minutes, refresh 5 s): commentary, events, race control, Spark strategy per driver, DLQ. The data views use `@timestamp` (arrival time); `date` inside each row is the 2024 race time, so a time range of "now" shows live data. Below the streams: tyre degradation and pit probability per driver, and events per type (Lens). For more charts use Lens on the `f1-*` data views.
5. **Resilience.** With `docker compose stop ollama` the commentary and the engineer switch to `template` and the pipeline keeps going. With `docker compose start ollama` the LLM comes back.
6. **Scalability.** `docker compose up -d --scale engineer=2` adds a consumer to the group, which rebalances (competing consumers).
7. **DLQ.** A corrupt message in `f1.timing` ends up in `f1.dlq` instead of blocking Spark (use the `session_key` of the race on air; Spark ignores other sessions):
   ```bash
   echo '{"session_key":9590,"type":"lap"}' | docker compose exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic f1.timing
   ```

## Development

```bash
# logic tests (no Docker; pytest lives in the uv "test" group)
cd services/replayer && uv run --group test pytest
cd services/commentator && uv run --group test pytest
cd services/spark-stream && uv run --group test pytest
cd services/geo && uv run --group test pytest   # ICP on a synthetic track, terrain triangles
cd services/tts && uv run --group test pytest   # pronunciation, numbers, reference voice
cd services/web         && bun test                           # strategy, sun, race card, ground/road, car tilt
cd services/gateway     && bun test                           # ghost lap

# lint + format: ruff (Python), Biome + tsc (TypeScript); -Check changes nothing
.\lint.ps1 -Check

# UI with hot reload against the gateway in Docker
cd services/web && bun install && bun run dev
```

In Git Bash (Windows), prefix `docker compose exec` commands that use absolute paths with `MSYS_NO_PATHCONV=1`.

## Structure

```text
docker-compose.yml  docker-compose.gpu.yml  .env.example
start.ps1  replay.ps1  stop.ps1
data/                      OpenF1 cache (jsonl.gz, one folder per session), created at the first start
docs/                      Italian technical documentation (docs.tex)
voices/                    any .wav here is cloned by Chatterbox (see voices/README.txt)
services/
  replayer/                main.py (entry) + replayer/: config, clock, openf1 (download + cache), adapter (ACL), race, conductor (lifecycle)
  spark-stream/            main.py + streaming/: kafka_io, queries/ (telemetry, insights), processor (session switch), strategy (pure logic)
  commentator/             main.py (loop of both roles) + commentator/: config, llm (breaker, warm-up), speaker, session, commentary, engineer,
                           race_state (event-sourced view), tools (LLM tools), prompts/ (system, events, race_control, context)
  geo/                     main.py + geo/: config, geometry, registration (FFT + ICP), sources/ (web, tiles, cache), terrain, buildings, trees, scene, server
  tts/                     main.py + tts/: config, text/ (pronunciation, language), engines/ (piper, chatterbox, audio), synth, server
  gateway/                 src/: config, state/ (store, lifecycle, apply, ghost), http/ (routes, ask, auth, proxy, validate), kafka/ (client, preload, consumer),
                           ws, publishers, server, index + multi-stage Dockerfile that builds the UI
  web/                     src/: App, components/ (Tower, Hud, Toolbar, MapView, ...), hooks/ (useLive, useVoice...), lib/, types/, scene/ (three.js builders),
                           track3d/ (render loop: fleet, director, sky, environment), styles/ (one css per area)
                           every Python service: tests/ mirror the modules; every service keeps a thin `main.py` entry point
  logstash/pipeline/       kafka-to-es.conf
  setup/                   topics.sh (topics, retention), es.sh (index template, ILM), kibana.sh + kibana-objects.ndjson (data views, dashboard)
```
