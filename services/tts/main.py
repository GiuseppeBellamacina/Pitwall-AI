"""TTS: f1.commentary -> speech synthesis -> wav -> f1.audio (URL), wavs served over HTTP (/<name>.wav, /health).
Two engines (env TTS_ENGINE): piper (CPU, Italian + English voice) and chatterbox (GPU, voice cloning).
Latest-wins: if lines pile up while synthesizing, only the last one is read.
"""

import json
import threading
import time
import uuid
from http.server import ThreadingHTTPServer

from tts.config import ENGINE, KAFKA, KEEP, OUT, READY, WATCHDOG_S
from tts.engines.chatterbox_tts import Chatterbox
from tts.engines.piper_tts import Piper
from tts.server import Handler
from tts.synth import latest, prune, synth
from tts.watchdog import Watchdog


def main():
    from confluent_kafka import Consumer, Producer

    OUT.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=ThreadingHTTPServer(("", 8000), Handler).serve_forever, daemon=True).start()
    engine = {"piper": Piper, "chatterbox": Chatterbox}[ENGINE]()
    engine.pcm("Pronti.", "it")  # warm-up: the first generation compiles CUDA kernels (~10 s), keep it off the first line
    c = Consumer({"bootstrap.servers": KAFKA, "group.id": "tts", "auto.offset.reset": "latest"})
    c.subscribe(["f1.commentary"])
    p = Producer({"bootstrap.servers": KAFKA})
    READY.set()
    dog = Watchdog(WATCHDOG_S)
    dog.start()
    print(f"tts ready, engine {ENGINE}", flush=True)
    while True:
        dog.kick()
        msgs = [m for m in c.consume(50, timeout=1.0) if not m.error()]
        if not msgs:
            continue
        try:
            v, skipped = latest([json.loads(m.value()) for m in msgs])
            if not v:
                continue
            if skipped:
                print(f"skipped {skipped} stale lines (keeping the voice in sync)", flush=True)
            name = f"{uuid.uuid4().hex[:12]}.wav"
            t0 = time.time()
            seconds = synth(engine, v["text"], OUT / name)
            print(f"synth {time.time() - t0:.1f}s -> {seconds:.1f}s audio: {v['text'][:70]}", flush=True)
            prune(OUT, KEEP)
            p.produce(
                "f1.audio",
                value=json.dumps(
                    {
                        "session_key": v.get("session_key"),
                        "date": v.get("date"),
                        "text": v["text"],
                        "duration": round(seconds, 2),
                        "url": f"/api/audio/{name}",
                    }
                ),
            )
            p.poll(0)
        except Exception as e:  # a line that fails to synthesize must not stop the service
            p.produce("f1.dlq", value=json.dumps({"source": "tts", "error": repr(e), "value": msgs[-1].value().decode(errors="replace")}))


if __name__ == "__main__":
    main()
