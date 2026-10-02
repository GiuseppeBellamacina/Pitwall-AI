"""Commentator / Race engineer. Stessa immagine, due ruoli (env ROLE):

- commentary: eventi -> throttle + priorità -> LLM -> f1.commentary
- engineer:   f1.questions -> agent con tool-calling sullo stato live -> f1.answers (request-reply, correlation id)

Entrambi ricostruiscono lo stato rileggendo il log Kafka dall'inizio (event sourcing -> materialized view).
"""
import json, os, re, sys, time, uuid

from confluent_kafka import Consumer, Producer
from ollama import Client

import prompts, tools

ROLE = os.getenv("ROLE", "commentary")
KAFKA = os.getenv("KAFKA", "kafka:9092")
SESSION = int(os.getenv("SESSION_KEY", "9590"))
MODEL = os.getenv("MODEL", "qwen3:4b-instruct")
EVERY = float(os.getenv("COMMENTARY_EVERY", "8"))  # s tra due telecronache (throttling verso l'LLM)
COMMENTARY_LLM = os.getenv("COMMENTARY_LLM", "false").lower() == "true"  # default: telecronaca a template, LLM solo per l'engineer
STATE_TOPICS = ["f1.drivers", "f1.insights", "f1.events", "f1.race_control"]


class Breaker:
    """Circuit breaker: dopo `fails` errori consecutivi usa il fallback per `cooldown` s, poi riprova (half-open)."""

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


llm = Client(host=os.getenv("OLLAMA_HOST", "http://ollama:11434"), timeout=float(os.getenv("LLM_TIMEOUT", "60")))
breaker = Breaker()
producer = Producer({"bootstrap.servers": KAFKA})


def clean(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def send(topic, key, value):
    producer.produce(topic, key=key, value=json.dumps({"session_key": SESSION, **value}))
    producer.poll(0)


def narrate(pending):
    events = sorted(pending, key=lambda e: (prompts.PRIORITY.get(e["type"], 9), e.get("to_pos", 20)))[:3]

    def ask():
        msgs = [{"role": "system", "content": prompts.COMMENTARY},
                {"role": "user", "content": prompts.commentary_prompt(events, tools.standings_rows())}]
        return clean(llm.chat(model=MODEL, messages=msgs, think=False, options={"temperature": 0.7, "num_predict": 90}).message.content), "llm"

    fallback = lambda: (prompts.template(events), "template")
    text, source = breaker.call(ask, fallback) if COMMENTARY_LLM else fallback()
    print(f"[{source}] {text}", flush=True)
    send("f1.commentary", "", {"date": max(e["date"] for e in events), "text": text, "source": source, "events": events})


def answer(question: str) -> tuple[str, str]:
    fns = {f.__name__: f for f in tools.TOOLS}

    def agent():
        msgs = [{"role": "system", "content": prompts.ENGINEER}, {"role": "user", "content": question}]
        for _ in range(5):  # loop agentico: il modello chiama tool finché non ha i dati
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


def main():
    conf = {"bootstrap.servers": KAFKA, "enable.auto.commit": False}
    state = Consumer({**conf, "group.id": f"{ROLE}-{uuid.uuid4()}", "auto.offset.reset": "earliest"})
    state.subscribe(STATE_TOPICS)
    questions = None
    if ROLE == "engineer":  # group condiviso: più istanze = competing consumers
        questions = Consumer({**conf, "group.id": "engineer", "auto.offset.reset": "latest", "enable.auto.commit": True})
        questions.subscribe(["f1.questions"])
    started_ms, pending, last = time.time() * 1000, [], time.time()
    print(f"{ROLE} up, model {MODEL}", flush=True)

    while True:
        for m in state.consume(1000, timeout=0.2):
            if m.error():
                continue
            try:
                v = json.loads(m.value())
                if v.get("session_key") != SESSION:
                    continue
                events = tools.apply(m.topic(), v)
            except Exception as e:  # messaggio velenoso: non blocca la pipeline
                send("f1.dlq", "", {"source": ROLE, "topic": m.topic(), "error": repr(e), "value": m.value().decode(errors="replace")})
                continue
            if ROLE == "commentary" and m.timestamp()[1] > started_ms - 5000:  # rilettura storica: stato sì, telecronaca no
                pending += events
        if ROLE == "commentary" and pending and time.time() - last > EVERY:
            narrate(pending)
            pending, last = [], time.time()
        if questions:
            for m in questions.consume(10, timeout=0.05):
                if m.error():
                    continue
                q = json.loads(m.value())
                text, source = answer(q["question"])
                print(f"Q: {q['question']}\nA[{source}]: {text}", flush=True)
                send("f1.answers", q["id"], {"id": q["id"], "question": q["question"], "answer": text, "source": source})


def selftest():
    b = Breaker(fails=2, cooldown=60)
    boom = lambda: 1 / 0
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is None
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is not None
    assert b.call(lambda: "ok", lambda: "fb") == "fb"  # aperto: non chiama nemmeno l'LLM
    b.opened -= 61
    assert b.call(lambda: "ok", lambda: "fb") == "ok" and b.opened is None  # half-open -> chiuso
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
    rc = prompts.race_control_it
    assert rc("FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 3 (RIC) - FORCING ANOTHER DRIVER OFF") == "5 secondi di penalità a Ricciardo"
    assert rc("CAR 3 (RIC) TIME 1:26.111 DELETED - TRACK LIMITS AT TURN 2 LAP 10 15:18:09") == "tempo cancellato a Ricciardo per track limits alla curva 2"
    assert rc("FIA STEWARDS: TURN 8 INCIDENT INVOLVING CARS 3 (RIC) AND 16 (LEC) UNDER INVESTIGATION") == "incidente tra Ricciardo e Leclerc sotto investigazione"
    assert rc("CHEQUERED FLAG") == "bandiera a scacchi" and rc("SOMETHING NEW") == "SOMETHING NEW"
    assert clean("<think>\nhm</think>\nVai!") == "Vai!"
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
