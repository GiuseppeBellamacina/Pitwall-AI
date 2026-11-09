"""Publishes a race to Kafka and drives its lifecycle on f1.session."""

import json
import time
import uuid
from datetime import timedelta

import httpx
from confluent_kafka import OFFSET_END, Consumer, Producer, TopicPartition

from replayer.adapter import clean, stream
from replayer.clock import HEARTBEAT, nap, ts
from replayer.config import GATEWAY, GATEWAY_AUTH, INTERMISSION, KAFKA, PRE_START, SPEED, START_AT_MIN, WAIT_UI
from replayer.pace import Pace, clamp_speed
from replayer.race import Race, final_results, race_elapsed

GLOBAL_TOPICS = ("f1.race_control", "f1.weather", "f1.session")


def partition_key(topic: str, event: dict) -> str:
    """Race-wide topics share one key (one partition, total order); per-driver topics key by driver."""
    return "race" if topic in GLOBAL_TOPICS else str(event.get("driver_number") or "")


class Conductor:
    """Publishes race data and lifecycle events; waits for the stream processor's handshake."""

    def __init__(self):
        self.p = Producer({"bootstrap.servers": KAFKA, "linger.ms": 20})
        self.c = Consumer({"bootstrap.servers": KAFKA, "group.id": f"replayer-{uuid.uuid4()}", "enable.auto.commit": False})
        self.c.assign([TopicPartition("f1.session", 0, OFFSET_END)])  # only replies sent from now on
        self.control = Consumer({"bootstrap.servers": KAFKA, "group.id": f"replayer-ctl-{uuid.uuid4()}", "enable.auto.commit": False})
        self.control.assign([TopicPartition("f1.control", 0, OFFSET_END)])  # speed requests from the UI, through the gateway
        self.pace = Pace(SPEED, self.read_speed)
        self.pace.changed = self.speed_changed
        self.session = None

    def send(self, topic: str, event: dict):
        self.p.produce(topic, key=partition_key(topic, event), value=json.dumps(event))

    def phase(self, event: dict):
        """Publish a lifecycle event and flush at once (it drives the UI)."""
        self.send("f1.session", event)
        self.p.flush()
        print(f"session event: {event['type']} {event['session_key']}", flush=True)

    def read_speed(self) -> float | None:
        """The latest speed asked for on f1.control since the last call (messages arrive rarely: a 0-timeout poll is enough)."""
        speed = None
        while (m := self.control.poll(0)) is not None:
            if not m.error():
                try:
                    msg = json.loads(m.value())
                except ValueError:
                    continue
                if msg.get("type") == "speed" and (v := clamp_speed(msg.get("value"))) is not None:
                    speed = v
        return speed

    def speed_changed(self, speed: float):
        print(f"speed x{speed:g}", flush=True)
        if self.session is not None:
            self.phase({"type": "speed", "session_key": self.session, "speed": speed})

    def wait_ready(self, session: int, timeout: float = 150.0):
        """Wait for spark-stream's processor_ready for `session`; start anyway after `timeout`."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            HEARTBEAT.touch()
            m = self.c.poll(1.0)
            if m and not m.error():
                v = json.loads(m.value())
                if v.get("type") == "processor_ready" and v.get("session_key") == session:
                    print(f"processor ready for {session}", flush=True)
                    return
        print(f"processor not confirmed for {session} after {timeout:.0f} s: starting anyway", flush=True)

    def wait_ui(self):
        """Block until the gateway reports a connected UI, so nobody joins a race in progress."""
        shown = False
        while WAIT_UI:
            try:
                if httpx.get(f"{GATEWAY}/ui", timeout=3, auth=GATEWAY_AUTH).json()["clients"] > 0:
                    return
            except Exception:
                pass  # gateway not up yet
            if not shown:
                print("system ready: waiting for a UI to connect before starting the race", flush=True)
                shown = True
            nap(1)

    def run(self, race: Race, next_race: Race):
        """Pre-race state is sent right after session_start; the handshake means Spark computed it, so the tower is filled before lights out."""
        s = race.session
        self.session = None  # the new session is not announced yet: no speed event before session_start
        self.wait_ui()
        # no start time yet: the UI shows "preparing" until `countdown`
        self.session = s
        self.phase({"type": "session_start", "session_key": s, "card": race.card, "speed": self.pace.speed})
        # sent after session_start: consumers drop anything older than the announcement
        for d in race.small["drivers"]:
            self.send("f1.drivers", clean(d))
        self.p.flush()

        start = race.lights_out + timedelta(minutes=START_AT_MIN)
        positions, best, grid, pre_positions = {}, {}, {}, {}
        d0 = None
        started = False
        sent = 0
        for topic, e in stream(s, race.small):
            d = ts(e["date"])
            if race.stop_at and d > race.stop_at:
                break
            if d < start and e.get("type") == "interval":
                continue  # formation-lap gaps (up to a minute) would show on the grid before lights out
            # high-frequency data is skipped before lights out and inside red-flag cuts
            if (d < start or any(a < d < b for a, b in race.cuts)) and topic in ("f1.location", "f1.telemetry"):
                if topic == "f1.location" and d < start:
                    grid[e["driver_number"]] = e  # cars sit on the grid during the countdown
                continue
            if d >= start:
                if not started:
                    self.p.flush()
                    self.wait_ready(s)
                    for g in grid.values():
                        self.send("f1.location", g)
                    for p in (
                        pre_positions.values()
                    ):  # the grid order, known long before lights out: sent again now that Spark is surely reading
                        self.send("f1.timing", p)
                    self.p.flush()
                    self.phase({"type": "countdown", "session_key": s, "start_in": PRE_START, "speed": self.pace.speed})
                    self.pace.sleep(PRE_START)  # countdown and start lights
                    self.wait_ui()  # nobody watching (page reload): hold the start
                    self.phase({"type": "race_start", "session_key": s})
                    started, d0 = True, d
                    self.pace.start()
                self.pace.wait(race_elapsed(d, d0, race.cuts))
            if topic == "f1.timing" and e.get("type") == "position":
                positions[e["driver_number"]] = e["position"]
                if d < start:
                    pre_positions[e["driver_number"]] = e
            if topic == "f1.timing" and e.get("type") == "lap" and e.get("lap_duration"):
                n = e["driver_number"]
                best[n] = min(best.get(n, 1e9), e["lap_duration"])
            self.send(topic, e)
            sent += 1
            if sent % 5000 == 0:
                self.p.poll(0)
                print(f"[{s}] sent {sent} @ {e['date']}", flush=True)
        self.p.flush()
        results = final_results(positions, race.small["drivers"], best)
        self.phase({"type": "session_end", "session_key": s, "card": race.card, **results, "next": next_race.card, "next_in": INTERMISSION})
        self.pace.sleep(INTERMISSION)
