"""Which race is current and when it was announced (older messages belong to a previous playlist lap)."""

import json
import uuid

from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaError, TopicPartition

from commentator import prompts, race_state
from commentator.config import KAFKA, ROLE

# current session + Kafka timestamp of each session's latest announcement (older messages = previous playlist lap)
SESSION = {"current": None, "started": {}}


def preload_sessions() -> int:
    """Read f1.session to its end, so state topics can be filtered by session and playlist lap from the first message."""
    c = Consumer(
        {"bootstrap.servers": KAFKA, "group.id": f"{ROLE}-boot-{uuid.uuid4()}", "enable.auto.commit": False, "enable.partition.eof": True}
    )
    c.assign([TopicPartition("f1.session", 0, OFFSET_BEGINNING)])
    until = -1
    while True:
        m = c.poll(2.0)
        if m is None or (m.error() and m.error().code() == KafkaError._PARTITION_EOF):
            break
        if m.error():
            continue
        v, until = json.loads(m.value()), m.timestamp()[1]
        if v.get("type") == "session_start":
            SESSION.update(current=v["session_key"], card=v.get("card") or {})
            SESSION["started"][v["session_key"]] = until
        race_state.track_phase(v, SESSION["current"])
    c.close()
    return until


def lifecycle(v: dict, ts: int) -> str | None:
    """Handle a live lifecycle event; returns a line to publish immediately (lights out, chequered flag), if any."""
    kind = v.get("type")
    if kind == "session_start":
        SESSION.update(current=v["session_key"], card=v.get("card") or {})
        SESSION["started"][v["session_key"]] = ts
        race_state.reset()
    elif v.get("session_key") != SESSION["current"]:
        return None
    race_state.track_phase(v, SESSION["current"])
    if kind == "race_start":
        return prompts.start_line(SESSION.get("card") or {})
    if kind == "session_end":
        return prompts.end_line(v.get("classification") or [])
    return None
