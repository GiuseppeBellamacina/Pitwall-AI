"""Settings read from the environment (see .env.example) and fixed race-replay constants."""

import os
from datetime import timedelta
from pathlib import Path

API = "https://api.openf1.org/v1"
KAFKA = os.getenv("KAFKA", "kafka:9092")
RACES = [int(x) for x in os.getenv("RACES", "9590,9515,9523").split(",") if x.strip()]
SPEED = float(os.getenv("SPEED", "5"))
START_AT_MIN = float(os.getenv("START_AT_MIN", "0"))
PRE_START = float(os.getenv("PRE_START", "30"))  # seconds of countdown + start lights, counted once everything is ready
GATEWAY = os.getenv("GATEWAY", "http://gateway:3000")
BASIC_AUTH = os.getenv("BASIC_AUTH", "")  # same credentials as the gateway
if BASIC_AUTH and ":" not in BASIC_AUTH:
    raise SystemExit("BASIC_AUTH must be user:password")
GATEWAY_AUTH = tuple(BASIC_AUTH.split(":", 1)) if BASIC_AUTH else None
WAIT_UI = os.getenv("WAIT_UI", "true").lower() == "true"  # hold every race until a UI is connected
INTERMISSION = float(os.getenv("INTERMISSION", "45"))  # seconds between races (winner screen)
AFTER_FLAG = timedelta(minutes=2)  # race time kept after the chequered flag
RED_KEEP = timedelta(seconds=30)  # race time kept at both ends of a red-flag suspension
DATA = Path(os.getenv("CACHE_DIR", "/data"))
CHUNK = timedelta(minutes=5)
SMALL = ["drivers", "laps", "stints", "pit", "intervals", "position", "race_control", "weather"]
BIG = {"location": "f1.location", "car_data": "f1.telemetry"}  # downloaded in time chunks
