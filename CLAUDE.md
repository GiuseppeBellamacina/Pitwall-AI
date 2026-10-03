# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

PitWall AI: an endless-loop replay of real F1 races (OpenF1 data) through a Docker microservice pipeline on Kafka, with Spark strategy computation, LLM commentary/race-engineer, TTS voice and a React + three.js UI. Docs: [README.md](README.md) (architecture, config, demo), [SERVICES.md](SERVICES.md) (per-service rationale), [HANDOFF.md](HANDOFF.md) (status/decisions), `docs/docs.tex` (Italian technical doc). User-facing UI/commentary/voice are **intentionally Italian**; developer-facing text (code, comments, docs) is English.

## Commands

Run the stack (Docker Desktop required; `.sh` twins exist for every `.ps1`):
```powershell
.\start.ps1            # everything, no LLM (-Lite: UI services only, -GPU: Ollama + Chatterbox voice)
.\replay.ps1           # restart playlist, wipes Kafka/checkpoints/ES (-Speed, -StartAt, -Session "k1,k2", -List)
.\stop.ps1             # stop + reset race state (keeps ./data cache and the Ollama model)
```
Config is `.env` (copy from `.env.example`; `RACES`, `SPEED`, `PRE_START`, `INTERMISSION`, `MODEL`, `BASIC_AUTH`, ...). UI at http://localhost:3000, Kafka UI :8080, Kibana :5601.

Tests (no Docker needed). Python services use pytest via the uv `test` group (`tests/` in each service):
```bash
cd services/replayer && uv run --group test pytest
cd services/commentator && uv run --group test pytest
cd services/spark-stream && uv run --group test pytest
cd services/geo && uv run --group test pytest
cd services/tts && uv run --group test pytest
cd services/web          && bun test            # strategy, sun, race card; single file: bun test src/sun.test.ts
cd services/gateway      && bun test            # ghost lap
cd services/web && bun install && bun run dev   # UI hot reload against the gateway in Docker
```
Git Bash on Windows: prefix `docker compose exec` commands that use absolute paths with `MSYS_NO_PATHCONV=1`.

## Architecture (the non-obvious parts)

- **No service calls another directly; everything goes through Kafka** (`f1.*` topics, created explicitly in `services/setup/topics.sh`). The only HTTP paths are browser → `gateway` (BFF, also proxies `geo` and `tts`) and `/api/ask` (request-reply over `f1.questions`/`f1.answers` with a correlation id).
- **Race lifecycle on `f1.session`** (single partition = total order): `session_start` → `processor_ready` (Spark handshake; replayer waits up to 150 s) → `race_start` → `session_end`. Services are never restarted between races; each resets its in-memory view on `session_start`. Spark restarts its queries with a fresh checkpoint per session. Consumers drop messages older than the latest `session_start` of the same session (stale previous loop). Any new consumer must follow this protocol.
- **State is rebuilt by re-reading topics** (event sourcing): `commentator`/`engineer` (`tools.STATE`) and `gateway` (`view`) are in-memory materialized views; historical queries go to Elasticsearch via Logstash (`services/logstash/pipeline/kafka-to-es.conf`).
- **Adapter/ACL in `services/replayer/main.py` `timing_events()`**: OpenF1 `date` is remapped to when data is *known* (lap end); `"+1 LAP"` → `null`. The replayer k-way merges all sources (`heapq.merge`) and caches downloads in `./data/<session>/` (jsonl.gz).
- **Spark logic split**: `services/spark-stream/job.py` = streaming queries; `strategy.py` = pure, testable logic (gaps, degradation, undercut, pit %, battles). The UI mirrors some of it in `services/web/src/strategy.ts`.
- **commentator image has two roles** (`ROLE=engineer` for tool-calling Q&A, default for commentary). Commentary is template-based unless `COMMENTARY_LLM=true`; a circuit breaker falls back to templates when Ollama is down, so the pipeline must work with no LLM.
- **`geo`** georeferences each circuit to the map (FFT + ICP) and builds the 3D scene (satellite, terrain, `buildings.glb`, trees, corner names), cached per session. Heavy geometry is server-side; the client only uploads it (`web/src/scene3d.ts`, `Track3D.tsx`). The UI has Alta/Leggera graphics presets.
- **Gateway** conflates telemetry (latest position per driver, every 200 ms), computes ghost lap/delta (`ghost.ts`), supports `BASIC_AUTH` on HTTP and WebSocket. Its Dockerfile is multi-stage and builds the `web` UI.
- Compose: `docker-compose.yml` runs anywhere; `docker-compose.gpu.yml` is an override containing only the GPU delta (Ollama, model pull, Chatterbox).
