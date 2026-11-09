"""Settings of the streaming job."""

import os
from pathlib import Path

KAFKA = os.getenv("KAFKA", "kafka:9092")
CHECKPOINTS = Path("/checkpoints")
HEARTBEAT = Path("/tmp/alive")  # touched by the control loop: the container healthcheck checks it is fresh
MAX_CRASHES = 5  # consecutive query crashes tolerated within one session
RECONCILE_EVERY = 10  # seconds between two checks that no announced session was missed
