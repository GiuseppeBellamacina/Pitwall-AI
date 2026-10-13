"""TTS: f1.commentary -> speech synthesis -> wav -> f1.audio (URL), wavs served over HTTP (/<name>.wav, /health).
Two engines (env TTS_ENGINE): piper (CPU, Italian + English voice) and chatterbox (GPU, voice cloning).
Latest-wins: if lines pile up while synthesizing, only the last one is read."""

import json
import os
import re
import threading
import time
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KAFKA = os.getenv("KAFKA", "kafka:9092")
ENGINE = os.getenv("TTS_ENGINE", "piper")
READY = threading.Event()  # set once the voice engine is loaded and warm (/health answers 200 only then)
VOICES = Path(os.getenv("VOICES_DIR", "/voices"))
OUT = Path(os.getenv("AUDIO_DIR", "/audio"))
KEEP = 60  # audio files kept on disk

# words typical of race control messages left in English
EN_WORDS = {
    "PENALTY",
    "CAR",
    "CARS",
    "TRACK",
    "LIMITS",
    "DELETED",
    "FLAG",
    "STEWARDS",
    "INCIDENT",
    "INVOLVING",
    "TURN",
    "LAP",
    "TIME",
    "NOTED",
    "UNDER",
    "INVESTIGATION",
    "PIT",
    "EXIT",
    "OPEN",
    "CLOSED",
    "SAFETY",
    "VIRTUAL",
    "BLUE",
    "WAVED",
    "DRIVER",
    "RACE",
    "CONTROL",
    "SESSION",
    "NO",
    "FURTHER",
    "ACTION",
    "THE",
    "FOR",
    "AND",
    "OF",
}


# Italian TTS mispronounces acronyms and English terms: respelled phonetically. Order matters (longer phrases first).
PRONUNCIATION = [
    (r"\bvirtual safety car\b", "vertual sèifti car"),
    (r"\bsafety car\b", "sèifti car"),
    (r"\bVSC\b", "viesseci"),
    (r"\bDRS\b", "dierresse"),
    (r"\bKERS\b", "kèrs"),
    (r"\bundercut\b", "àndercat"),
    (r"\bovercut\b", "òvercat"),
    (r"\bpit stop\b", "pit stòp"),
    (r"\bbox\b", "bòks"),
    (r"\bgap\b", "distacco"),
    (r"\bleader\b", "lìder"),
    (r"\bP(\d+)\b", r"pi \1"),
    (r"(\d)\s*km/h", r"\1 chilometri orari"),
    (r"(\d)\s*s\b", r"\1 secondi"),
]


def words(n: int) -> str:
    """Italian cardinal ("2377" -> "duemilatrecentosettantasette")."""
    from num2words import num2words

    return num2words(n, lang="it")


def number_words(text: str) -> str:
    """Spell numbers out in Italian (lap times as minutes + seconds): the TTS reads digit strings unpredictably."""
    frac = lambda f: words(int(f)) if len(f) <= 2 and not f.startswith("0") else " ".join(words(int(d)) for d in f)
    text = re.sub(
        r"(\d+):(\d{2})[.,](\d+)",
        lambda m: f"{'un minuto' if m[1] == '1' else words(int(m[1])) + ' minuti'} e {words(int(m[2]))} virgola {frac(m[3])}",
        text,
    )
    text = re.sub(r"(\d+)[.,](\d+)", lambda m: f"{words(int(m[1]))} virgola {frac(m[2])}", text)
    return re.sub(r"\d+", lambda m: words(int(m[0])), text)


def speakable(text: str) -> str:
    """Respell acronyms, English terms and numbers for the Italian voice (the on-screen text is unchanged)."""
    for pattern, repl in PRONUNCIATION:
        text = re.sub(pattern, repl, text, flags=re.I)
    return number_words(text)


def lang_of(segment: str) -> str:
    """English when mostly upper case with at least two race control words, else Italian."""
    words = re.findall(r"[A-Za-z]{2,}", segment)
    if not words:
        return "it"
    upper = sum(w.isupper() for w in words) / len(words)
    english = sum(w.upper() in EN_WORDS for w in words)
    return "en" if upper > 0.6 and english >= 2 else "it"


def segments(text: str):
    """Split on ';' and ':' into (lang, text), merging neighbours of the same language."""
    out = []
    for part in filter(None, (p.strip() for p in re.split(r"[;:]\s+", text))):
        lang = lang_of(part)
        if out and out[-1][0] == lang:
            out[-1] = (lang, f"{out[-1][1]}, {part}")
        else:
            out.append((lang, part))
    return out


def latest(values: list[dict]) -> tuple[dict | None, int]:
    """Latest-wins: the last message with text, and how many valid ones were skipped."""
    ok = [v for v in values if v.get("text")]
    return (ok[-1] if ok else None), max(0, len(ok) - 1)


class Piper:
    """Piper engine (CPU): one Italian and one English voice."""

    def __init__(self):
        from piper import PiperVoice

        self.voices = {
            "it": PiperVoice.load(str(VOICES / "it_IT-paola-medium.onnx")),
            "en": PiperVoice.load(str(VOICES / "en_US-lessac-medium.onnx")),
        }

    def pcm(self, text, lang):
        chunks = list(self.voices[lang].synthesize(text))
        return b"".join(c.audio_int16_bytes for c in chunks), chunks[0].sample_rate


def reference_voice(current: str | None = None) -> str | None:
    """Voice to clone: telecronista.wav, else the first .wav in VOICES, else None (re-checked per call: hot reload)."""
    wavs = [VOICES / "telecronista.wav", *sorted(VOICES.glob("*.wav"))]
    ref = next((str(w) for w in wavs if w.exists()), None)
    if ref != current:
        print(f"reference voice: {ref or 'none (built-in voice)'}", flush=True)
    return ref


class Chatterbox:
    """Chatterbox Multilingual engine (GPU if available), optionally cloning a reference voice."""

    def __init__(self):
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        self.model = ChatterboxMultilingualTTS.from_pretrained(device="cuda" if torch.cuda.is_available() else "cpu")
        self.ref, self.ref_key = None, None
        self.exaggeration = float(os.getenv("TTS_EXAGGERATION", "0.7"))

    def pcm(self, text, lang):
        import numpy as np

        ref = reference_voice(self.ref)
        key = (ref, os.path.getmtime(ref) if ref else None)
        if key != self.ref_key:  # embed the reference voice once, not on every line (it is the slow part of generate())
            if ref:
                self.model.prepare_conditionals(ref, exaggeration=self.exaggeration)
            self.ref, self.ref_key = ref, key
        wav = self.model.generate(text, language_id=lang, exaggeration=self.exaggeration)
        return (np.clip(wav.squeeze().cpu().numpy(), -1, 1) * 32767).astype("<i2").tobytes(), self.model.sr


def synth(engine, text: str, path: Path):
    """Synthesize a line segment by segment into a mono 16-bit wav; returns the duration in seconds."""
    parts = [engine.pcm(speakable(t) if lang == "it" else t, lang) for lang, t in segments(text)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(parts[0][1])
        for audio, _ in parts:
            wf.writeframes(audio)
    return sum(len(a) / 2 / sr for a, sr in parts)


def prune(folder: Path, keep: int):
    for f in sorted(folder.glob("*.wav"), key=lambda f: f.stat().st_mtime)[:-keep]:
        f.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    """HTTP handler serving the generated wav files and the health check."""

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200 if READY.is_set() else 503, b"ok", "text/plain")
        f = OUT / Path(self.path).name  # file name only: prevents path traversal
        if f.suffix == ".wav" and f.exists():
            return self.reply(200, f.read_bytes(), "audio/wav")
        self.reply(404, b"not found", "text/plain")

    def reply(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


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
    print(f"tts ready, engine {ENGINE}", flush=True)
    while True:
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
