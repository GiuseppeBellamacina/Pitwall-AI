"""Commentator / race engineer: one image, two roles selected by the ROLE env var.

- commentary: f1.events -> template or LLM line -> f1.commentary.
- engineer: f1.questions -> tool-calling agent -> f1.answers (correlation id, competing consumers).
Both rebuild the race state by re-reading the state topics (event sourcing, `tools.STATE`), reset on each session_start.
LLM calls go through a circuit breaker with template fallback; poison messages go to f1.dlq."""

import json
import os
import random
import re
import time
import uuid
from collections import deque
from pathlib import Path

import httpx
import prompts
import tools
from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaError, Producer, TopicPartition
from ollama import Client

ROLE = os.getenv("ROLE", "commentary")
KAFKA = os.getenv("KAFKA", "kafka:9092")
MODEL = os.getenv("MODEL", "qwen3:4b-instruct")
EVERY = float(os.getenv("COMMENTARY_EVERY", "8"))  # min seconds between two commentary lines
COMMENTARY_LLM = os.getenv("COMMENTARY_LLM", "false").lower() == "true"  # default: template commentary, LLM only for the engineer
BATCH = int(os.getenv("COMMENTARY_BATCH", "4"))  # LLM mode: events summarized per line, out of those accumulated while speaking
PAUSE = float(os.getenv("COMMENTARY_PAUSE", "3"))  # LLM mode: seconds of silence left between two lines
IDLE = float(os.getenv("COMMENTARY_IDLE", "20"))  # seconds without news before a neutral recap fills the silence
VOICE_RATE = float(os.getenv("VOICE_RATE", "1.15"))  # keep equal to VOICE_RATE in web/src/App.tsx (playback speed)
STATE_TOPICS = ["f1.drivers", "f1.insights", "f1.events", "f1.race_control", "f1.weather", "f1.session"]
# current session + Kafka timestamp of each session's latest announcement (older messages = previous playlist lap)
SESSION = {"current": None, "started": {}}
HEARTBEAT = Path("/tmp/alive")  # touched every loop: the container healthcheck checks it is fresh


class Breaker:
    """Circuit breaker: opens after `fails` consecutive errors, retries after `cooldown` seconds."""

    def __init__(self, fails=3, cooldown=30):
        self.max, self.cooldown, self.fails, self.opened = fails, cooldown, 0, None

    def call(self, fn, fallback):
        if self.opened and time.time() - self.opened < self.cooldown:
            return fallback()
        try:
            r = fn()
            self.fails, self.opened = 0, None
            return r
        except Exception as e:
            self.fails += 1
            print(f"LLM error ({self.fails}): {e!r}", flush=True)
            if self.fails >= self.max:
                self.opened = time.time()
            return fallback()


class Speaker:
    """Tracks when the voice will be free, so the next line is prepared while the previous one is still spoken."""

    def __init__(self, rate=1.15, lead=5.0, timeout=25.0):
        self.rate, self.lead, self.timeout = rate, lead, timeout
        self.awaiting = None  # (text, published at)
        self.until = 0.0  # when the audio already announced ends

    def said(self, text, now):
        self.awaiting = (text, now)

    def audio(self, text, duration, now):
        if self.awaiting and self.awaiting[0] == text:
            self.lead = min(15.0, max(2.0, 0.7 * self.lead + 0.3 * (now - self.awaiting[1])))
            self.awaiting = None
            self.until = max(self.until, now) + duration / self.rate

    def free(self, now, margin=3.0):
        if self.awaiting:
            return now - self.awaiting[1] > self.timeout
        return now >= self.until - self.lead - margin


speaker = Speaker(VOICE_RATE)
recent = deque(maxlen=4)  # last spoken lines: given to the LLM for continuity and used to drop repeats
narrated = set()  # (type, driver, date) of events already talked about
llm = Client(host=os.getenv("OLLAMA_HOST", "http://ollama:11434"), timeout=float(os.getenv("LLM_TIMEOUT", "60")))
breaker = Breaker()
producer = Producer({"bootstrap.servers": KAFKA})


def warm_up(client=None, budget=300.0) -> bool:
    """Load the model into memory before the race: the first call takes up to a minute and would land on the first
    commentary line. main() touches no heartbeat until this returns, so the container is not healthy (and start.ps1
    does not open the UI) while the model loads. No LLM reachable (no GPU override): skip at once, templates are used."""
    client = client or llm
    deadline = time.time() + budget
    while time.time() < deadline:
        try:
            client.chat(model=MODEL, messages=[{"role": "user", "content": "ok"}], think=False, options={"num_predict": 1})
            print(f"model {MODEL} loaded", flush=True)
            return True
        except (ConnectionError, httpx.ConnectError):
            print("LLM not reachable: skipping warm-up", flush=True)
            return False
        except Exception as e:  # timeout while the model loads: try again
            print(f"warm-up: {e!r}, retrying", flush=True)
            time.sleep(2)
    print("warm-up gave up: the breaker will fall back to templates", flush=True)
    return False


def clean(text: str) -> str:
    """Strip <think> blocks and markdown marks from an LLM reply."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return re.sub(r"[*_#`]+", "", text).strip()  # spoken and shown as plain text: no markdown (gemma likes **bold**)


def send(topic, key, value):
    producer.produce(topic, key=key, value=json.dumps({"session_key": SESSION["current"], **value}))
    producer.poll(0)


def narrate(pending):
    """Publish one commentary line for the pending events (template, or LLM with breaker fallback)."""
    key = lambda e: (e["type"], e.get("driver_number"), e.get("date"))
    fresh = [e for e in pending if key(e) not in narrated]
    if not fresh:
        return
    events = prompts.digest(fresh, BATCH if COMMENTARY_LLM else 3)
    narrated.update(key(e) for e in fresh)
    if len(narrated) > 5000:
        narrated.clear()

    def ask():
        msgs = [
            {"role": "system", "content": prompts.COMMENTARY},
            {"role": "user", "content": prompts.commentary_prompt(events, tools.standings_rows(), list(recent))},
        ]
        opts = {"temperature": 0.7, "repeat_penalty": 1.15, "seed": random.randint(0, 2**31), "num_predict": 60}
        return clean(llm.chat(model=MODEL, messages=msgs, think=False, options=opts).message.content), "llm"

    fallback = lambda: (prompts.template(events[:3]), "template")
    text, source = breaker.call(ask, fallback) if COMMENTARY_LLM else fallback()
    if COMMENTARY_LLM and prompts.too_similar(text, list(recent)):
        print(f"[repeat dropped] {text}", flush=True)
        return
    print(f"[{source}] {text}", flush=True)
    send("f1.commentary", "", {"date": max(e["date"] for e in events), "text": text, "source": source, "events": events})
    recent.append(text)
    speaker.said(text, time.time())


def answer(question: str, history: list[dict] | None = None) -> tuple[str, str]:
    """Race-engineer answer: tool-calling LLM loop, offline fallback when the breaker is open."""
    fns = {f.__name__: f for f in tools.TOOLS}

    def agent():
        msgs = [
            {"role": "system", "content": f"{prompts.ENGINEER}\n\n{prompts.engineer_context()}"},
            *(history or []),
            {"role": "user", "content": question},
        ]
        deadline = time.time() + 90  # total budget: the loop also feeds the heartbeat and the state consumer
        for _ in range(5):
            HEARTBEAT.touch()
            if time.time() > deadline:
                break
            msg = llm.chat(
                model=MODEL, messages=msgs, tools=tools.TOOLS, think=False, options={"temperature": 0.2, "num_predict": 250}
            ).message
            if not msg.tool_calls:
                return clean(msg.content), "llm"
            msgs.append(msg)
            for call in msg.tool_calls:
                fn = fns.get(call.function.name)
                try:
                    out = fn(**call.function.arguments) if fn else {"error": "tool sconosciuto"}
                except Exception as e:  # bad arguments from the model: let it correct itself, do not open the breaker
                    out = {"error": repr(e)}
                msgs.append({"role": "tool", "content": json.dumps(out, ensure_ascii=False), "tool_name": call.function.name})
        return "Non sono riuscito a completare l'analisi.", "llm"

    return breaker.call(agent, lambda: (prompts.offline_answer(question), "template"))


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
        tools.track_phase(v, SESSION["current"])
    c.close()
    return until


def lifecycle(v: dict, ts: int) -> str | None:
    """Handle a live lifecycle event; returns a line to publish immediately (lights out, chequered flag), if any."""
    kind = v.get("type")
    if kind == "session_start":
        SESSION.update(current=v["session_key"], card=v.get("card") or {})
        SESSION["started"][v["session_key"]] = ts
        tools.reset()
    elif v.get("session_key") != SESSION["current"]:
        return None
    tools.track_phase(v, SESSION["current"])
    if kind == "race_start":
        return prompts.start_line(SESSION.get("card") or {})
    if kind == "session_end":
        return prompts.end_line(v.get("classification") or [])
    return None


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
                    if line and ROLE == "commentary":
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
                events = tools.apply(m.topic(), v)
            except Exception as e:  # poison message: route to the DLQ, do not block the pipeline
                send("f1.dlq", "", {"source": ROLE, "topic": m.topic(), "error": repr(e), "value": m.value().decode(errors="replace")})
                continue
            if ROLE == "commentary" and ts > started_ms - 5000:  # history replay: rebuild state, do not narrate
                pending = (pending + events)[-60:]
        now = time.time()
        # template mode: fixed rhythm; LLM mode: paced by the voice, so what piles up while it speaks is summarized in one go
        if ROLE == "commentary" and not pending and now - last > IDLE and tools.STATE["phase"] == "racing":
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
