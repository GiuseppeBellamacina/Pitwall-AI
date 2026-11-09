"""Commentary role: pending events -> one line (template, or LLM with breaker fallback) -> f1.commentary."""

import random
import time
from collections import deque

from commentator import prompts, race_state
from commentator.config import BATCH, COMMENTARY_LLM, MODEL
from commentator.kafka_io import send
from commentator.llm import breaker, clean, llm
from commentator.session import SESSION
from commentator.speaker import speaker

recent = deque(maxlen=4)  # last spoken lines: given to the LLM for continuity and used to drop repeats


narrated = set()  # (playlist lap, type, driver, date) of events already talked about


def narrate(pending):
    """Publish one commentary line for the pending events (template, or LLM with breaker fallback)."""
    # the race is replayed in a loop and its events keep the same dates: the playlist lap (when the session was announced) is part of the key,
    # or every event of a second lap would look already narrated and the commentary would stay silent
    lap = SESSION["started"].get(SESSION["current"])
    key = lambda e: (lap, e["type"], e.get("driver_number"), e.get("date"))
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
            {"role": "user", "content": prompts.commentary_prompt(events, race_state.standings_rows(), list(recent))},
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
