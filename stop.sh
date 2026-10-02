#!/usr/bin/env bash
# Stops PitWall AI and resets the race state (Kafka, Spark checkpoints, Elasticsearch). Same as stop.ps1.
# The state is always reset because the replay restarts from the beginning: with old state, event
# time would go backwards. The race cache (./data) and the Ollama model are kept.
set -euo pipefail
cd "$(dirname "$0")"

docker compose down --remove-orphans  # also removes GPU-mode containers (ollama)
docker volume rm pitwall_kafka pitwall_spark-checkpoints pitwall_es >/dev/null 2>&1 || true
echo "PitWall stopped (./data cache and Ollama model kept)."
