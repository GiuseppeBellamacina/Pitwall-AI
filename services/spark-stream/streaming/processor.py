"""Follows f1.session: restarts the two queries on every new session and announces `processor_ready`."""

import json
import shutil
import time
import uuid

from confluent_kafka import OFFSET_BEGINNING, OFFSET_END, Consumer, KafkaError, Producer, TopicPartition

from streaming.config import CHECKPOINTS, HEARTBEAT, KAFKA, MAX_CRASHES, RECONCILE_EVERY
from streaming.queries.insights import strategy
from streaming.queries.telemetry import telemetry


def read_latest_start():
    """Last `session_start` on f1.session as (session_key, kafka timestamp ms), or None.
    Reads the topic from the start with a throwaway consumer, so it never depends on the state of the long-lived one."""
    c = Consumer(
        {
            "bootstrap.servers": KAFKA,
            "group.id": f"spark-reconcile-{uuid.uuid4()}",
            "enable.auto.commit": False,
            "enable.partition.eof": True,
        }
    )
    c.assign([TopicPartition("f1.session", 0, OFFSET_BEGINNING)])
    last = None
    try:
        while True:
            m = c.poll(2.0)
            if m is None or (m.error() and m.error().code() == KafkaError._PARTITION_EOF):
                return last
            if not m.error():
                v = json.loads(m.value())
                if v.get("type") == "session_start":
                    last = (v["session_key"], m.timestamp()[1])
    finally:
        c.close()


class Processor:
    """Owns the two streaming queries and restarts them whenever a new session is announced."""

    def __init__(self, spark):
        self.spark, self.queries, self.session = spark, [], None
        self.producer = Producer({"bootstrap.servers": KAFKA})
        self.control = Consumer(
            {"bootstrap.servers": KAFKA, "group.id": "spark-control", "enable.auto.commit": False, "enable.partition.eof": True}
        )
        self.control.assign(
            [TopicPartition("f1.session", 0, OFFSET_END)]
        )  # only what is announced from now on; `reconcile` catches the rest

    def wait_warm(self, timeout: float = 60.0):
        """Wait for the first rows: the Python workers' cold start (~25 s) would otherwise land after lights out."""
        q, deadline = self.queries[1], time.time() + timeout
        while time.time() < deadline and q.isActive and not any(p["numInputRows"] > 0 for p in q.recentProgress):
            HEARTBEAT.touch()
            time.sleep(0.5)

    def switch(self, session: int, since_ms: int, announce: bool = True):
        """Restart both queries on a fresh checkpoint; announce=False when only recovering a crashed query."""
        for q in self.queries:
            q.stop()
        for old in CHECKPOINTS.glob("*"):  # previous sessions' state is no longer needed
            shutil.rmtree(old, ignore_errors=True)
        ckpt = CHECKPOINTS / f"{session}-{int(time.time())}"
        self.queries = [telemetry(self.spark, session, since_ms, ckpt), strategy(self.spark, session, since_ms, ckpt)]
        self.session = (session, since_ms)
        if announce:
            self.wait_warm()
            self.producer.produce("f1.session", key="race", value=json.dumps({"type": "processor_ready", "session_key": session}))
            self.producer.flush()
        print(f"queries running for session {session}", flush=True)

    def reconcile(self):
        """Level-triggered safety net: if a newer session was announced than the one being processed (the event was missed
        while Kafka or the network was down), switch to it. The event-driven path in `run` stays the fast one."""
        try:
            latest = read_latest_start()
        except Exception as e:  # Kafka unreachable right now: try again at the next check
            print(f"reconcile: {e!r}", flush=True)
            return
        if latest and (self.session is None or latest[1] > self.session[1]):
            print(f"reconcile: session {latest[0]} was announced and missed, switching", flush=True)
            self.switch(*latest)

    def run(self):
        """Follow f1.session forever: switch on every new session, restart crashed queries."""
        current = read_latest_start()
        if current:
            self.switch(*current)
        crashes = 0
        checked = time.time()
        while True:
            HEARTBEAT.touch()
            if time.time() - checked > RECONCILE_EVERY:
                checked = time.time()
                self.reconcile()
            m = self.control.poll(1.0)
            if m is not None and not m.error():
                v = json.loads(m.value())
                if v.get("type") == "session_start":
                    crashes = 0
                    self.switch(v["session_key"], m.timestamp()[1])
            if self.session and any(not q.isActive for q in self.queries):
                crashes += 1
                if crashes > MAX_CRASHES:  # permanent fault: let Docker restart the container
                    raise SystemExit("streaming queries keep stopping")
                print(f"a query stopped unexpectedly: restarting it ({crashes}/{MAX_CRASHES})", flush=True)
                for _ in range(5 * crashes):  # backoff, keeping the heartbeat alive
                    HEARTBEAT.touch()
                    time.sleep(1)
                self.switch(*self.session, announce=False)
