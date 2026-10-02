#!/usr/bin/env bash
# Replays the race playlist from the start on a Linux (or macOS) server. Same options as replay.ps1.
#   ./replay.sh                       playlist from the start (RACES in .env), speed from .env
#   ./replay.sh --speed 2             slower (1 = real time)
#   ./replay.sh --start-at 20         skip the first 20 race minutes
#   ./replay.sh --session 9515        only Imola 2024, in a loop
#   ./replay.sh --session 9523,9590,9515   back to the default playlist (Monaco, Monza, Imola)
#   ./replay.sh --gpu --lite          same flags as start.sh
#   ./replay.sh --list [YEAR]         list available races (default 2024) and which are cached
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] || cp .env.example .env

# Set KEY=VALUE in .env (added if missing), keeping LF line endings.
set_env() {
  if grep -q "^$1=" .env; then sed -i.bak "s|^$1=.*|$1=$2|" .env && rm -f .env.bak; else echo "$1=$2" >> .env; fi
}

start_flags=()
while [ $# -gt 0 ]; do
  case "$1" in
    --speed) set_env SPEED "$2"; shift ;;
    --start-at) set_env START_AT_MIN "$2"; shift ;;
    --session) set_env RACES "$2"; shift ;;
    --gpu|--lite) start_flags+=("$1") ;;
    --list)
      year=${2:-2024}
      for py in python3 python; do "$py" -c "" 2>/dev/null && break; done  # python3 on Linux, python elsewhere
      RACES=$(curl -s "https://api.openf1.org/v1/sessions?year=$year&session_name=Race") "$py" - <<'PY'
import json, os
for r in sorted(json.loads(os.environ["RACES"]), key=lambda r: r["date_start"]):
    key = r["session_key"]
    cached = "cached" if os.path.exists("data/%s/session.json" % key) else ""
    print("%6s  %-16s %-22s %s  %s" % (key, r["circuit_short_name"], r["country_name"], r["date_start"][:10], cached))
PY
      echo "Start a race with: ./replay.sh --session <session_key>"
      exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

echo "Stopping services and resetting race state..."
./stop.sh
./start.sh ${start_flags[@]+"${start_flags[@]}"}
