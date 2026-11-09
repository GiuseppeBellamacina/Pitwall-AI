"""Commentator / race engineer: one image, two roles selected by the ROLE env var.

- commentary: f1.events -> template or LLM line -> f1.commentary.
- engineer: f1.questions -> tool-calling agent -> f1.answers (correlation id, competing consumers).
Both rebuild the race state by re-reading the state topics (event sourcing, `race_state.STATE`), reset on each session_start.
LLM calls go through a circuit breaker with template fallback; poison messages go to f1.dlq.
"""

import json
import time
import uuid

from confluent_kafka import Consumer

from commentator import prompts, race_state
from commentator.commentary import narrate
from commentator.config import COMMENTARY_LLM, EVERY, HEARTBEAT, IDLE, KAFKA, MODEL, PAUSE, ROLE, STATE_TOPICS
from commentator.engineer import answer
from commentator.kafka_io import send
from commentator.llm import warm_up
from commentator.session import SESSION, lifecycle, preload_sessions
from commentator.speaker import speaker


def main():
    if ROLE == "engineer" or COMMENTARY_LLM:  # the commentary role uses the LLM only in LLM mode
        warm_up()
    preloaded = preload_sessions()
    conf = {"bootstrap.servers": KAFKA, "enable.auto.commit": False}
    state = Consumer({**conf, "group.id": f"{ROLE}-{uuid.uuid4()}", "auto.offset.reset": "earliest"})
    state.subscribe(STATE_TOPICS + (["f1.audio"] if ROLE == "commentary" else []))
    questions = None
    if ROLE == "engineer":
        # earliest: a question sent while the engineer starts is not lost; stale ones are skipped below
        questions = Consumer({**conf, "group.id": "engineer", "auto.offset.reset": "earliest", "enable.auto.commit": True})
        questions.subscribe(["f1.questions"])
    started_ms, pending, last = time.time() * 1000, [], time.time()
    print(f"{ROLE} up, model {MODEL}", flush=True)

    while True:
        HEARTBEAT.touch()
        for m in state.consume(1000, timeout=0.2):
            if m.error():
                continue
            try:
                v, ts = json.loads(m.value()), m.timestamp()[1]
                if m.topic() == "f1.session":
                    if ts <= preloaded:  # already applied by preload_sessions
                        continue
                    if v.get("type") == "session_start":
                        pending = []
                    line = lifecycle(v, ts)
                    if line and ROLE == "commentary" and ts > time.time() * 1000 - 30_000:  # not an old event re-read after a Kafka outage
                        print(f"[lifecycle] {line}", flush=True)
                        send("f1.commentary", "", {"date": None, "text": line, "source": "template", "events": []})
                        speaker.said(line, time.time())
                    continue
                if m.topic() == "f1.audio":  # the tts announces a line's audio: the voice is busy until it ends
                    if ts > started_ms - 5000:
                        speaker.audio(v.get("text"), v.get("duration") or 0.0, time.time())
                    continue
                s = v.get("session_key")
                if s != SESSION["current"] or ts < SESSION["started"].get(s, 0):
                    continue  # another session, or a previous lap of the playlist
                events = race_state.apply(m.topic(), v)
            except Exception as e:  # poison message: route to the DLQ, do not block the pipeline
                send("f1.dlq", "", {"source": ROLE, "topic": m.topic(), "error": repr(e), "value": m.value().decode(errors="replace")})
                continue
            if ROLE == "commentary" and ts > started_ms - 5000:  # history replay: rebuild state, do not narrate
                pending = (pending + events)[-60:]
        now = time.time()
        # template mode: fixed rhythm; LLM mode: paced by the voice, so what piles up while it speaks is summarized in one go
        if ROLE == "commentary" and not pending and now - last > IDLE and race_state.STATE["phase"] == "racing":
            recap = prompts.recap_event()  # quiet stretch: tell a true fact instead of leaving the voice silent
            pending = [recap] if recap else []
        if ROLE == "commentary" and pending and (speaker.free(now, -PAUSE) and now - last > 2 if COMMENTARY_LLM else now - last > EVERY):
            narrate(pending)
            pending, last = [], time.time()
        if questions:
            for m in questions.consume(10, timeout=0.05):
                if m.error():
                    continue
                if m.timestamp()[1] < time.time() * 1000 - 60_000:  # older than 60 s: the gateway already timed out
                    continue
                try:
                    q = json.loads(m.value())
                    text, source = answer(q["question"], q.get("history"))
                    print(f"Q: {q['question']}\nA[{source}]: {text}", flush=True)
                    send("f1.answers", q["id"], {"id": q["id"], "question": q["question"], "answer": text, "source": source})
                except Exception as e:  # poison question: DLQ, keep serving
                    send(
                        "f1.dlq",
                        "",
                        {"source": ROLE, "topic": "f1.questions", "error": repr(e), "value": m.value().decode(errors="replace")},
                    )


if __name__ == "__main__":
    main()
