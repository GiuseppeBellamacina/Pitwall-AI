"""Settings of the tts service (environment) and the readiness flag served on /health."""

import os
import threading
from pathlib import Path

KAFKA = os.getenv("KAFKA", "kafka:9092")
ENGINE = os.getenv("TTS_ENGINE", "piper")
READY = threading.Event()  # set once the voice engine is loaded and warm (/health answers 200 only then)
VOICES = Path(os.getenv("VOICES_DIR", "/voices"))
OUT = Path(os.getenv("AUDIO_DIR", "/audio"))
KEEP = 60  # audio files kept on disk
TAIL_TRIM_MS = float(os.getenv("TTS_TAIL_TRIM_MS", "300"))  # cut from a line that was stopped by force
TAIL_FADE_MS = 80  # every line ends with a short fade-out, so no click or abrupt noise is left
WATCHDOG_S = float(os.getenv("TTS_WATCHDOG_S", "90"))  # seconds without a finished loop iteration before the service restarts itself
