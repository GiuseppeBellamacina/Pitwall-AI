#!/usr/bin/env bash
# Starts PitWall AI on a Linux (or macOS) server. Same behavior as start.ps1.
#   ./start.sh           everything, no LLM
#   ./start.sh --gpu     NVIDIA GPU server: Ollama (LLM) + Chatterbox voice on GPU
#   ./start.sh --lite    only the services the UI needs (no Kibana, Kafka UI, engineer)
set -euo pipefail
cd "$(dirname "$0")"

files=() services=() label=""
for arg in "$@"; do
  case "$arg" in
    --gpu) files=(-f docker-compose.yml -f docker-compose.gpu.yml); label+=" with GPU (LLM + Chatterbox voice)" ;;
    --lite) services=(kafka kafka-init replayer spark-stream commentator tts geo gateway elasticsearch es-setup logstash); label+=" (lite)" ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

[ -f .env ] || cp .env.example .env
port=$(sed -n 's/^UI_PORT=\([0-9]*\).*/\1/p' .env | head -1)
port=${port:-3000}

echo "Starting PitWall${label}..."
docker compose ${files[@]+"${files[@]}"} up -d --build ${services[@]+"${services[@]}"}

printf "Waiting for the gateway"
for _ in $(seq 120); do
  curl -sf "http://localhost:$port/health" >/dev/null && break
  printf "."; sleep 2
done
echo
docker compose ${files[@]+"${files[@]}"} ps --format "table {{.Service}}\t{{.Status}}"

echo
echo "PitWall          http://localhost:$port"
echo "From another PC: http://$(hostname):$port (LAN or Tailscale; see README, 'Remote server')"
[ ${#services[@]} -eq 0 ] && echo "Kafka UI / Kibana on the server only: ssh -L 8080:localhost:8080 -L 5601:localhost:5601 <server>"
echo "If the race has already finished, replay it with ./replay.sh"
