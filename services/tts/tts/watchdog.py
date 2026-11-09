"""Self-healing: if the synthesis loop makes no progress for too long (a GPU stall can freeze one line for minutes, and the
consumer is thrown out of its group meanwhile), the process exits and Docker (`restart: unless-stopped`) starts a fresh one."""

import os
import threading
import time


class Watchdog:
    def __init__(self, limit: float):
        self.limit = limit
        self.last = time.monotonic()

    def kick(self):
        """The loop is alive: call it at the top of every iteration."""
        self.last = time.monotonic()

    def expired(self, now: float | None = None) -> bool:
        return (now if now is not None else time.monotonic()) - self.last > self.limit

    def start(self):
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while True:
            time.sleep(5)
            if self.expired():
                print(f"watchdog: no progress for {self.limit:.0f} s, exiting so Docker restarts the service", flush=True)
                os._exit(1)
