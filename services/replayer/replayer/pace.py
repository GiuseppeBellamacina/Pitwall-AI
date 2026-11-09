"""Replay pacing: maps race time to wall-clock time at a speed that can change while the race runs."""

import time
from collections.abc import Callable

from replayer.clock import nap

MIN_SPEED, MAX_SPEED = 1.0, 5.0
SLICE = 0.5  # longest sleep between two checks for a new speed
POLL_EVERY = 0.2  # seconds between two reads of the control topic


def clamp_speed(v) -> float | None:
    """A usable speed from a control message, or None."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return min(MAX_SPEED, max(MIN_SPEED, v)) if v == v else None  # v == v: not NaN


class Pace:
    """`wait(elapsed)` sleeps until race time `elapsed` (seconds) is due. A new speed re-anchors the clock, so the race never jumps."""

    def __init__(self, speed: float, poll: Callable[[], float | None]):
        self.speed = speed
        self.poll = poll  # returns the latest requested speed, or None
        self.t0 = time.monotonic()
        self.base = 0.0  # race time at the anchor
        self.cur = 0.0  # race time released so far
        self.polled = 0.0
        self.changed: Callable[[float], None] = lambda s: None

    def start(self):
        self.t0, self.base, self.cur = time.monotonic(), 0.0, 0.0

    def update(self):
        now = time.monotonic()
        if now - self.polled < POLL_EVERY:
            return
        self.polled = now
        s = self.poll()
        if s is not None and s != self.speed:
            self.t0, self.base, self.speed = time.monotonic(), self.cur, s
            self.changed(s)

    def sleep(self, seconds: float):
        """A plain pause (countdown, intermission) that still hears speed requests."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.update()
            nap(min(left, SLICE))

    def wait(self, elapsed: float):
        while True:
            self.update()
            left = self.t0 + (elapsed - self.base) / self.speed - time.monotonic()
            if left <= 0:
                break
            nap(min(left, SLICE))
        self.cur = max(self.cur, elapsed)
