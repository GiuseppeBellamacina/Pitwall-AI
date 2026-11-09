# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

PitWall AI: an endless-loop replay of real F1 races (OpenF1 data) through a Docker microservice pipeline on Kafka, with Spark strategy computation, LLM commentary/race-engineer, TTS voice and a React + three.js UI. Docs: [README.md](README.md) (architecture, config, demo), [SERVICES.md](SERVICES.md) (per-service rationale), [HANDOFF.md](HANDOFF.md) (status/decisions), `docs/docs.tex` (Italian technical doc). User-facing UI/commentary/voice are **intentionally Italian**; developer-facing text (code, comments, docs) is English.

## Commands

Run the stack (Docker Desktop required; scripts are PowerShell, on Linux use `docker compose` directly):
```powershell
.\start.ps1            # everything, no LLM (-Lite: UI services only, -GPU: Ollama + Chatterbox voice)
.\replay.ps1           # restart playlist, wipes Kafka/checkpoints/ES (-Speed, -StartAt, -Session "k1,k2", -List)
.\stop.ps1             # stop + reset race state (keeps ./data cache and the Ollama model)
```
`start.ps1` returns only when everything is up (containers healthy, `tts ready`, 3D scenes built) and then opens the browser; the replayer holds the race until a UI is connected (`WAIT_UI`). Config is `.env` (copy from `.env.example`, which lists every variable with its default). UI at http://localhost:3000, Kafka UI :8080, Kibana :5601 (opens on the dashboard "PitWall AI: live"). To wipe everything: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml down -v --remove-orphans`, `docker rmi` the images, `docker builder prune -a`.

Tests (no Docker needed). Python services use pytest via the uv `test` group (`tests/` in each service):
```bash
cd services/replayer && uv run --group test pytest
cd services/commentator && uv run --group test pytest
cd services/spark-stream && uv run --group test pytest
cd services/geo && uv run --group test pytest
cd services/tts && uv run --group test pytest
cd services/web          && bun test            # strategy, sun, race card, ground, car tilt; single file: bun test src/lib/sun.test.ts
cd services/gateway      && bun test            # ghost lap
cd services/web && bun install && bun run dev   # UI hot reload against the gateway in Docker
```
Lint/format (ruff for Python via the uv `dev` group, config in `ruff.toml`; Biome + `tsc` for TypeScript, config in `services/biome.json`):
```powershell
.\lint.ps1             # fix and report;  .\lint.ps1 -Check  # check only
```
Git Bash on Windows: prefix `docker compose exec` commands that use absolute paths with `MSYS_NO_PATHCONV=1`.

## Code layout

Every service has the same shape: a thin entry point (`main.py` for Python, `src/index.ts` for the gateway) and a package folder named after the service, one module per responsibility.
- **Python** (`replayer/replayer/`, `spark-stream/streaming/`, `commentator/commentator/`, `geo/geo/`, `tts/tts/`): `config.py` holds every environment variable; sub-packages group modules of one kind (`sources/`, `engines/`, `text/`, `prompts/`, `queries/`). Tests live in `tests/` and mirror the modules (`tests/test_<module>.py`). Imports are absolute (`from replayer.race import Race`); `ruff.toml` lists the packages as first-party. A Dockerfile copies `main.py` plus the package folder.
- **Gateway** (`gateway/src/`): `state/` (pure in-memory views, no I/O: tested in `tests/`), `http/` (routes and helpers), `kafka/` (client, preload, consumer), `ws.ts`, `publishers.ts`, `server.ts` (listens on import, so `/health` answers while Kafka connects).
- **Web** (`web/src/`): `components/` (React views), `hooks/` (state and effects), `lib/` (pure logic and its tests, next to the code), `types/`, `scene/` (three.js builders, no React), `track3d/` (render loop split into `fleet`, `director`, `sky`, `environment`, `picking`), `styles/` (one css per area, imported in cascade order by `styles/index.css`).

## Architecture (the non-obvious parts)

- **No service calls another directly; everything goes through Kafka** (`f1.*` topics, created explicitly in `services/setup/topics.sh`). The only HTTP paths are browser → `gateway` (BFF, also proxies `geo` and `tts`) and `/api/ask` (request-reply over `f1.questions`/`f1.answers` with a correlation id).
- **Race lifecycle on `f1.session`** (single partition = total order): `session_start` (no start time: UI says "preparing") → `processor_ready` (Spark handshake; replayer waits up to 150 s) → grid positions → `countdown` (`start_in` = `PRE_START`) → `race_start` → `session_end`. Everything slow happens before `countdown`; before each `session_start` the replayer waits for a UI (`GET /ui` on the gateway). Services are never restarted between races; each resets its in-memory view on `session_start`. Spark restarts its queries with a fresh checkpoint per session. Consumers drop messages older than the latest `session_start` of the same session (stale previous loop). Any new consumer must follow this protocol.
- **State is rebuilt by re-reading topics** (event sourcing): `commentator`/`engineer` (`tools.STATE`) and `gateway` (`view`) are in-memory materialized views; historical queries go to Elasticsearch via Logstash (`services/logstash/pipeline/kafka-to-es.conf`).
- **Adapter/ACL in `services/replayer/replayer/adapter.py` `timing_events()`**: OpenF1 `date` is remapped to when data is *known* (lap end); `"+1 LAP"` → `null`. The replayer k-way merges all sources (`heapq.merge`) and caches downloads in `./data/<session>/` (jsonl.gz).
- **Spark logic split**: `services/spark-stream/streaming/` = streaming queries (`queries/`) and the session switch (`processor.py`); `strategy.py` = pure, testable logic (gaps, degradation, undercut, pit %, battles). The UI mirrors some of it in `services/web/src/strategy.ts`.
- **commentator image has two roles** (`ROLE=engineer` for tool-calling Q&A, default for commentary). Commentary is template-based unless `COMMENTARY_LLM=true`; a circuit breaker falls back to templates when Ollama is down, so the pipeline must work with no LLM. In LLM mode the `Speaker` class paces lines by the voice: the tts publishes each audio on `f1.audio` with its `duration`, events pile up while it speaks and the LLM summarizes them (repeats are dropped). `MODEL` is `gemma4:e4b` (benchmarked, see README).
- **`tts`** respells acronyms/English terms and spells numbers out in Italian before synthesis (`speakable`, `PRONUNCIATION`), clones any `.wav` in `voices/` (hot-reloaded). `VOICE_RATE` must match between `web/src/hooks/useVoice.ts` and `.env`.
- **`geo`** georeferences each circuit to the map (FFT + ICP) and builds the 3D scene (satellite, terrain, `buildings.glb`, trees, corner names), cached per session. Heavy geometry is server-side; the client only uploads it (`web/src/scene/`, `web/src/track3d/Track3D.tsx`). The UI has Alta/Leggera graphics presets. Ground height is interpolated on the rendered triangles (client `ground()` = `geo.height_at`); `ground()` also levels the road across and shapes the terrain around it, so anything placed on the ground must use `g.height`/`at()`, never raw terrain heights. Per-race UI state (cars, selection, lap chart) must be reset on `session` change.
- **Gateway** batches every 200 ms: telemetry conflated (latest per driver) but positions sent in full (up to 8 per driver, ~4 at 5x), because the UI interpolates between them (`web/src/lib/motion.ts`: cars are drawn ~350 ms in the past along the recorded samples), computes ghost lap/delta (`gateway/src/state/ghost.ts`), supports `BASIC_AUTH` on HTTP and WebSocket. Its Dockerfile is multi-stage and builds the `web` UI (build context `services/`).
- **Healthchecks:** HTTP services expose `/health`; Kafka workers have no port, so their healthcheck is a fresh `/tmp/alive` (`HEARTBEAT.touch()` in each main loop; replayer uses `nap()`); any new worker must touch it. Images are pinned to versions.
- Compose: `docker-compose.yml` runs anywhere; `docker-compose.gpu.yml` is an override containing only the GPU delta (Ollama, model pull, Chatterbox).
