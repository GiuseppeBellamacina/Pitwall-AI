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
import json, os, re, sys, time, uuid

from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaError, Producer, TopicPartition
from ollama import Client

import prompts, tools

ROLE = os.getenv("ROLE", "commentary")
KAFKA = os.getenv("KAFKA", "kafka:9092")
MODEL = os.getenv("MODEL", "qwen3:4b-instruct")
EVERY = float(os.getenv("COMMENTARY_EVERY", "8"))  # min seconds between two commentary lines
COMMENTARY_LLM = os.getenv("COMMENTARY_LLM", "false").lower() == "true"  # default: template commentary, LLM only for the engineer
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


llm = Client(host=os.getenv("OLLAMA_HOST", "http://ollama:11434"), timeout=float(os.getenv("LLM_TIMEOUT", "60")))
breaker = Breaker()
producer = Producer({"bootstrap.servers": KAFKA})


def clean(text: str) -> str:
    """Strip `<think>...</think>` reasoning blocks from an LLM reply.

    Args:
        text: Raw model output.

    Returns:
        The visible text, stripped of surrounding whitespace.
    """
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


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

    Keeps the 3 most important events (by PRIORITY, then by position gained) and uses the
    LLM only if COMMENTARY_LLM is enabled, otherwise the Italian template.

    Args:
        pending: Events accumulated since the last commentary line (non-empty).
    """
    events = sorted(pending, key=lambda e: (prompts.PRIORITY.get(e["type"], 9), e.get("to_pos", 20)))[:3]

    def ask():
        """Ask the LLM for a commentary line.

        Returns:
            A tuple (text, "llm").
        """
        msgs = [{"role": "system", "content": prompts.COMMENTARY},
                {"role": "user", "content": prompts.commentary_prompt(events, tools.standings_rows())}]
        return clean(llm.chat(model=MODEL, messages=msgs, think=False, options={"temperature": 0.7, "num_predict": 90}).message.content), "llm"

    fallback = lambda: (prompts.template(events), "template")
    text, source = breaker.call(ask, fallback) if COMMENTARY_LLM else fallback()
    print(f"[{source}] {text}", flush=True)
    send("f1.commentary", "", {"date": max(e["date"] for e in events), "text": text, "source": source, "events": events})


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
    state.subscribe(STATE_TOPICS)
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
                    continue
                s = v.get("session_key")
                if s != SESSION["current"] or ts < SESSION["started"].get(s, 0):
                    continue  # another session, or a previous lap of the playlist
                events = tools.apply(m.topic(), v)
            except Exception as e:  # poison message: route to the DLQ, do not block the pipeline
                send("f1.dlq", "", {"source": ROLE, "topic": m.topic(), "error": repr(e), "value": m.value().decode(errors="replace")})
                continue
            if ROLE == "commentary" and ts > started_ms - 5000:  # history replay: rebuild state, do not narrate
                pending += events
        if ROLE == "commentary" and pending and time.time() - last > EVERY:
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


def selftest():
    """Check the circuit breaker, the materialized view, templates and race-control translation.

    Raises:
        AssertionError: If a check fails.
    """
    b = Breaker(fails=2, cooldown=60)
    boom = lambda: 1 / 0
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is None
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is not None
    assert b.call(lambda: "ok", lambda: "fb") == "fb"  # open: the LLM is not called at all
    b.opened -= 61
    assert b.call(lambda: "ok", lambda: "fb") == "ok" and b.opened is None  # half-open -> closed
    tools.apply("f1.drivers", {"driver_number": 16, "name_acronym": "LEC", "full_name": "Charles LECLERC", "last_name": "Leclerc", "team_name": "Ferrari"})
    tools.apply("f1.insights", {"driver_number": 16, "pos": 1, "lap": 3, "best": 82.1, "date": "x", "gap": None})
    assert tools.resolve("leclerc") == 16 and tools.get_driver("LEC")["pos"] == 1
    ev = tools.apply("f1.events", {"type": "overtake", "driver_number": 16, "from_pos": 2, "to_pos": 1, "date": "y"})
    assert prompts.template(ev) == "Leclerc sale in P1."
    assert prompts.offline_answer("come va Leclerc?").startswith("LEC P1")
    assert prompts.offline_answer("ciao").startswith("Classifica: P1 LEC")
    tools.apply("f1.drivers", {"driver_number": 1, "name_acronym": "VER", "full_name": "Max VERSTAPPEN", "last_name": "Verstappen", "team_name": "Red Bull"})
    tools.apply("f1.insights", {"driver_number": 1, "pos": 2, "lap": 3, "date": "z", "gap": 0.5})
    assert prompts.describe({"type": "battle", "driver_number": 1, "interval": 0.5, "pos": 2}) == "Verstappen a 0.5s da Leclerc: duello in zona DRS per la P1"
    tools.apply("f1.drivers", {"driver_number": 3, "name_acronym": "RIC", "full_name": "Daniel RICCIARDO", "last_name": "Ricciardo", "team_name": "RB"})
    assert prompts.end_line([{"last_name": "Leclerc", "driver_number": 16}, {"acronym": "PIA", "driver_number": 81}, {"driver_number": 4}]) == "Bandiera a scacchi! Vince Leclerc davanti a PIA e #4."
    assert "Monaco" in prompts.start_line({"location": "Monaco", "meeting_name": "Monaco Grand Prix"})
    rc = prompts.race_control_it
    assert rc("FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 3 (RIC) - FORCING ANOTHER DRIVER OFF") == "5 secondi di penalità a Ricciardo"
    assert rc("CAR 3 (RIC) TIME 1:26.111 DELETED - TRACK LIMITS AT TURN 2 LAP 10 15:18:09") == "tempo cancellato a Ricciardo per track limits alla curva 2"
    assert rc("FIA STEWARDS: TURN 8 INCIDENT INVOLVING CARS 3 (RIC) AND 16 (LEC) UNDER INVESTIGATION") == "incidente tra Ricciardo e Leclerc sotto investigazione"
    assert rc("CHEQUERED FLAG") == "bandiera a scacchi" and rc("SOMETHING NEW") == "SOMETHING NEW"
    assert clean("<think>\nhm</think>\nVai!") == "Vai!"
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
