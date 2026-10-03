"""Commentator / race engineer: one image, two roles selected by the ROLE env var.

- commentary: f1.events (+ derived events) -> throttling + priority -> template or LLM
  -> f1.commentary.
- engineer: f1.questions -> tool-calling agent over the live state -> f1.answers
  (request-reply with a correlation id; a shared consumer group makes replicas competing consumers).

Both roles rebuild the race state by re-reading f1.drivers, f1.insights, f1.events and
f1.race_control from the beginning (event sourcing -> materialized view in `tools.STATE`),
keeping only the current session announced on f1.session (the state is reset at every race).
The commentary role also announces lights out and the chequered flag.
LLM calls go through a circuit breaker with a template fallback; poison messages go to f1.dlq.
"""
import json, os, random, re, sys, time, uuid
from collections import deque

from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaError, Producer, TopicPartition
from ollama import Client

import prompts, tools

ROLE = os.getenv("ROLE", "commentary")
KAFKA = os.getenv("KAFKA", "kafka:9092")
MODEL = os.getenv("MODEL", "qwen3:4b-instruct")
EVERY = float(os.getenv("COMMENTARY_EVERY", "8"))  # min seconds between two commentary lines
COMMENTARY_LLM = os.getenv("COMMENTARY_LLM", "false").lower() == "true"  # default: template commentary, LLM only for the engineer
BATCH = int(os.getenv("COMMENTARY_BATCH", "6"))  # LLM mode: events summarized per line, out of those accumulated while speaking
VOICE_RATE = float(os.getenv("VOICE_RATE", "1.15"))  # keep equal to VOICE_RATE in web/src/App.tsx (playback speed)
STATE_TOPICS = ["f1.drivers", "f1.insights", "f1.events", "f1.race_control", "f1.session"]
# Current session and the Kafka timestamp of each session's latest announcement (messages older than
# it belong to a previous lap of the playlist). Driven by the race lifecycle on f1.session.
SESSION = {"current": None, "started": {}}


class Breaker:
    """Circuit breaker around the LLM.

    After `fails` consecutive errors the breaker opens and the fallback is used for
    `cooldown` seconds; then the next call is tried again (half-open) and a success closes it.

    Args:
        fails: Consecutive failures that open the breaker.
        cooldown: Seconds the breaker stays open.
    """

    def __init__(self, fails=3, cooldown=30):
        """Initialize a closed breaker.

        Args:
            fails: Consecutive failures that open the breaker.
            cooldown: Seconds the breaker stays open.
        """
        self.max, self.cooldown, self.fails, self.opened = fails, cooldown, 0, None

    def call(self, fn, fallback):
        """Call `fn`, or `fallback` if the breaker is open or `fn` raises.

        Args:
            fn: Zero-argument callable (the LLM call).
            fallback: Zero-argument callable returning a value of the same shape.

        Returns:
            The result of `fn` or of `fallback`.
        """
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
    """Knows when the voice will be free, so the next line is prepared while the previous one is still being spoken.

    A line is "awaiting" from publication until the tts announces its audio on f1.audio (with its duration);
    then the voice is busy until the audio ends. `lead` (moving average of the publish -> audio latency, i.e. the
    tts synthesis) lets the next line start early enough to arrive just as the previous one ends.
    """

    def __init__(self, rate=1.15, lead=5.0, timeout=40.0):
        """Create an idle speaker.

        Args:
            rate: Playback speed of the UI (audio plays `duration / rate` seconds).
            lead: Initial guess of the tts latency in seconds.
            timeout: Seconds after which a line the tts never announced (dropped, tts down) is forgotten.
        """
        self.rate, self.lead, self.timeout = rate, lead, timeout
        self.awaiting = None  # (text, published at)
        self.until = 0.0      # when the audio already announced ends

    def said(self, text, now):
        """Register a line just published to f1.commentary."""
        self.awaiting = (text, now)

    def audio(self, text, duration, now):
        """Register the tts announcement of a line's audio (f1.audio)."""
        if self.awaiting and self.awaiting[0] == text:
            self.lead = min(15.0, max(2.0, 0.7 * self.lead + 0.3 * (now - self.awaiting[1])))
            self.awaiting = None
            self.until = max(self.until, now) + duration / self.rate

    def free(self, now, margin=3.0):
        """True when a new line may be prepared: the voice ends within `lead` + `margin` seconds (LLM time)."""
        if self.awaiting:
            return now - self.awaiting[1] > self.timeout
        return now >= self.until - self.lead - margin


speaker = Speaker(VOICE_RATE)
recent = deque(maxlen=4)  # last spoken lines: given to the LLM for continuity and used to drop repeats
narrated = set()          # (type, driver, date) of events already talked about
llm = Client(host=os.getenv("OLLAMA_HOST", "http://ollama:11434"), timeout=float(os.getenv("LLM_TIMEOUT", "60")))
breaker = Breaker()
producer = Producer({"bootstrap.servers": KAFKA})


def clean(text: str) -> str:
    """Strip `<think>...</think>` reasoning blocks and markdown marks from an LLM reply.

    Args:
        text: Raw model output.

    Returns:
        The visible text, stripped of surrounding whitespace.
    """
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    return re.sub(r"[*_#`]+", "", text).strip()  # spoken and shown as plain text: no markdown (gemma likes **bold**)


def send(topic, key, value):
    """Publish a JSON message tagged with the current session.

    Args:
        topic: Kafka topic.
        key: Message key.
        value: Payload dict; `session_key` is added.
    """
    producer.produce(topic, key=key, value=json.dumps({"session_key": SESSION["current"], **value}))
    producer.poll(0)


def narrate(pending):
    """Turn the pending events into one commentary line and publish it to f1.commentary.

    Template mode: the 3 most important events, joined. LLM mode (COMMENTARY_LLM): up to BATCH distinct events
    accumulated while the previous line was being spoken are summarized by the LLM into a short, continuous
    line (it also sees the last ones); the circuit breaker falls back to the template. Events already narrated
    are ignored and a line nearly equal to a recent one is dropped, never spoken twice.

    Args:
        pending: Events accumulated since the last commentary line (non-empty).
    """
    key = lambda e: (e["type"], e.get("driver_number"), e.get("date"))
    fresh = [e for e in pending if key(e) not in narrated]
    if not fresh:
        return
    events = prompts.digest(fresh, BATCH if COMMENTARY_LLM else 3)
    narrated.update(key(e) for e in fresh)
    if len(narrated) > 5000:
        narrated.clear()

    def ask():
        """Ask the LLM for a commentary line.

        Returns:
            A tuple (text, "llm").
        """
        msgs = [{"role": "system", "content": prompts.COMMENTARY},
                {"role": "user", "content": prompts.commentary_prompt(events, tools.standings_rows(), list(recent))}]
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


def answer(question: str) -> tuple[str, str]:
    """Answer a race-engineer question.

    Runs a tool-calling agent loop on the LLM; when the breaker is open or the LLM fails,
    falls back to the rule-based `prompts.offline_answer`.

    Args:
        question: The user's question (Italian).

    Returns:
        A tuple (answer_text, source) where source is "llm" or "template".
    """
    fns = {f.__name__: f for f in tools.TOOLS}

    def agent():
        """Agent loop: let the model call tools until it answers (max 5 rounds).

        Returns:
            A tuple (answer_text, "llm").
        """
        msgs = [{"role": "system", "content": prompts.ENGINEER}, {"role": "user", "content": question}]
        for _ in range(5):
            msg = llm.chat(model=MODEL, messages=msgs, tools=tools.TOOLS, think=False, options={"temperature": 0.2, "num_predict": 250}).message
            if not msg.tool_calls:
                return clean(msg.content), "llm"
            msgs.append(msg)
            for call in msg.tool_calls:
                fn = fns.get(call.function.name)
                out = fn(**call.function.arguments) if fn else {"error": "tool sconosciuto"}
                msgs.append({"role": "tool", "content": json.dumps(out, ensure_ascii=False), "tool_name": call.function.name})
        return "Non sono riuscito a completare l'analisi.", "llm"

    return breaker.call(agent, lambda: (prompts.offline_answer(question), "template"))


def preload_sessions() -> int:
    """Read f1.session to its end: current session and announcement time of every session.

    Done before consuming the state topics from the beginning, so their messages can be
    filtered by session and playlist lap from the very first one.

    Returns:
        The Kafka timestamp of the last lifecycle event read (later ones are handled live).
    """
    c = Consumer({"bootstrap.servers": KAFKA, "group.id": f"{ROLE}-boot-{uuid.uuid4()}", "enable.auto.commit": False,
                  "enable.partition.eof": True})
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
    c.close()
    return until


def lifecycle(v: dict, ts: int) -> str | None:
    """React to a live race lifecycle event: switch session on session_start.

    Args:
        v: f1.session event.
        ts: Its Kafka timestamp.

    Returns:
        The commentary line to publish immediately (lights out, chequered flag), if any.
    """
    kind = v.get("type")
    if kind == "session_start":
        SESSION.update(current=v["session_key"], card=v.get("card") or {})
        SESSION["started"][v["session_key"]] = ts
        tools.reset()
    elif v.get("session_key") != SESSION["current"]:
        return None
    if kind == "race_start":
        return prompts.start_line(SESSION.get("card") or {})
    if kind == "session_end":
        return prompts.end_line(v.get("classification") or [])
    return None


def main():
    """Consume the state topics (and f1.questions for the engineer) forever.

    The state consumer uses a unique group id and reads from the earliest offset, so every
    instance rebuilds the full materialized view of the current session; it never commits offsets.
    """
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
        if ROLE == "commentary" and pending and (speaker.free(now) and now - last > 2 if COMMENTARY_LLM else now - last > EVERY):
            narrate(pending)
            pending, last = [], time.time()
        if questions:
            for m in questions.consume(10, timeout=0.05):
                if m.error():
                    continue
                if m.timestamp()[1] < time.time() * 1000 - 60_000:  # older than 60 s: the gateway already timed out
                    continue
                q = json.loads(m.value())
                text, source = answer(q["question"])
                print(f"Q: {q['question']}\nA[{source}]: {text}", flush=True)
                send("f1.answers", q["id"], {"id": q["id"], "question": q["question"], "answer": text, "source": source})


if __name__ == "__main__":
    main()
