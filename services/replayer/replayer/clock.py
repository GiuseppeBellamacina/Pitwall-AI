"""Time helpers: ISO parsing and the sleep that keeps the container healthcheck alive."""

import time
from datetime import datetime
from pathlib import Path

HEARTBEAT = Path("/tmp/alive")  # touched by nap(): the container healthcheck checks it is fresh


def nap(seconds: float):
    """Sleep in 1 s slices touching the heartbeat, so the healthcheck sees a live process."""
    end = time.monotonic() + seconds
    HEARTBEAT.touch()
    while (left := end - time.monotonic()) > 0:
        time.sleep(min(1.0, left))
        HEARTBEAT.touch()


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s)
