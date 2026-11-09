"""Settings of the commentator image (environment, see .env.example). One image, two roles: commentary and engineer."""

import os
from pathlib import Path

ROLE = os.getenv("ROLE", "commentary")
KAFKA = os.getenv("KAFKA", "kafka:9092")
MODEL = os.getenv("MODEL", "qwen3:4b-instruct")
EVERY = float(os.getenv("COMMENTARY_EVERY", "8"))  # min seconds between two commentary lines
COMMENTARY_LLM = os.getenv("COMMENTARY_LLM", "false").lower() == "true"  # default: template commentary, LLM only for the engineer
BATCH = int(os.getenv("COMMENTARY_BATCH", "4"))  # LLM mode: events summarized per line, out of those accumulated while speaking
PAUSE = float(os.getenv("COMMENTARY_PAUSE", "3"))  # LLM mode: seconds of silence left between two lines
IDLE = float(os.getenv("COMMENTARY_IDLE", "20"))  # seconds without news before a neutral recap fills the silence
VOICE_RATE = float(os.getenv("VOICE_RATE", "1.15"))  # keep equal to VOICE_RATE in web/src/hooks/useVoice.ts (playback speed)
STATE_TOPICS = ["f1.drivers", "f1.insights", "f1.events", "f1.race_control", "f1.weather", "f1.session"]
HEARTBEAT = Path("/tmp/alive")  # touched every loop: the container healthcheck checks it is fresh
