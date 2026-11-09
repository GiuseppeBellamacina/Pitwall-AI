"""The Ollama client behind a circuit breaker, its warm-up and the cleaning of the model's text."""

import os
import re
import time

import httpx
from ollama import Client

from commentator.config import MODEL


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


llm = Client(host=os.getenv("OLLAMA_HOST", "http://ollama:11434"), timeout=float(os.getenv("LLM_TIMEOUT", "60")))


breaker = Breaker()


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
