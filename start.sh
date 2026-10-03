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

# Everything must be operational BEFORE the UI is opened. The replayer itself holds each race until a UI connects (WAIT_UI).
wait_until() { # wait_until "<what>" <timeout minutes> <command...>
  local what=$1 minutes=$2; shift 2
  printf "Waiting for %s" "$what"
  for _ in $(seq $((minutes * 12))); do
    if "$@"; then echo " ok"; return 0; fi
    printf "."; sleep 5
  done
  echo; echo "Timeout waiting for $what" >&2; exit 1
}
containers_ok() { # healthy / running services, init jobs exited with 0
  ! docker compose ${files[@]+"${files[@]}"} ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}' | awk -F'|' '
    $1 ~ /-(init|setup|pull)$/ { if ($2 != "exited" || $4 != 0) bad = 1; next }
    { if ($2 != "running" || ($3 != "" && $3 != "healthy")) bad = 1 }
    END { exit !bad }'
}
tts_ready() { docker compose ${files[@]+"${files[@]}"} logs tts 2>/dev/null | grep -q "tts ready"; }
scene_ready() { curl -sf "http://localhost:$port/api/scene?session=$1" >/dev/null; }

wait_until "containers (healthy / init jobs completed)" 30 containers_ok
wait_until "gateway" 5 curl -sf "http://localhost:$port/health" -o /dev/null
wait_until "voice engine (tts)" 30 tts_ready
races=$(sed -n 's/^RACES=\(.*\)/\1/p' .env | head -1 | tr -d '\r')
for r in ${races//,/ }; do wait_until "3D scene of race $r" 30 scene_ready "$r"; done
if [ ${#files[@]} -gt 0 ]; then
  wav=$(ls voices/telecronista.wav voices/*.wav 2>/dev/null | head -1 || true)
  if [ -n "$wav" ]; then echo "Voice: cloning $(basename "$wav")"; else echo "Voice: built-in (put a .wav in voices/ to clone yours)"; fi
fi
docker compose ${files[@]+"${files[@]}"} ps --format "table {{.Service}}\t{{.Status}}"

echo "PitWall          http://localhost:$port"
echo "From another PC: http://$(hostname):$port (LAN or Tailscale; see README, 'Remote server')"
[ ${#services[@]} -eq 0 ] && echo "Kafka UI / Kibana on the server only: ssh -L 8080:localhost:8080 -L 5601:localhost:5601 <server>"
echo "ALL SYSTEMS READY. The race starts only once a browser is on the UI (WAIT_UI)."
(command -v xdg-open >/dev/null && xdg-open "http://localhost:$port") || (command -v open >/dev/null && open "http://localhost:$port") || true
