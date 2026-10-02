"""TTS: gives a voice to the commentary. f1.commentary -> speech synthesis -> wav -> f1.audio.

Role in the architecture: consumes f1.commentary (consumer group "tts", latest offset), writes
wav files to AUDIO_DIR, serves them over HTTP (GET /<name>.wav, /health) and publishes their
URL on f1.audio. Failures go to f1.dlq.

Two interchangeable engines (Strategy pattern, env TTS_ENGINE):
- piper: CPU, lightweight; Italian voice plus an English voice for race control messages
  left in English.
- chatterbox: GPU, Chatterbox Multilingual (natural voice, "exaggeration" for a commentator tone).
Never lagging behind: if several lines arrive while synthesizing, only the latest is read (latest-wins).
"""
import json, os, re, sys, threading, uuid, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KAFKA = os.getenv("KAFKA", "kafka:9092")
SESSION = int(os.getenv("SESSION_KEY", "9590"))
ENGINE = os.getenv("TTS_ENGINE", "piper")
VOICES = Path(os.getenv("VOICES_DIR", "/voices"))
OUT = Path(os.getenv("AUDIO_DIR", "/audio"))
KEEP = 60  # audio files kept on disk

# words typical of race control messages left in English
EN_WORDS = {"PENALTY", "CAR", "CARS", "TRACK", "LIMITS", "DELETED", "FLAG", "STEWARDS", "INCIDENT", "INVOLVING", "TURN",
            "LAP", "TIME", "NOTED", "UNDER", "INVESTIGATION", "PIT", "EXIT", "OPEN", "CLOSED", "SAFETY", "VIRTUAL", "BLUE",
            "WAVED", "DRIVER", "RACE", "CONTROL", "SESSION", "NO", "FURTHER", "ACTION", "THE", "FOR", "AND", "OF"}


def lang_of(segment: str) -> str:
    """Detect the language of a text segment.

    A segment is English when it is mostly upper case and contains at least two typical
    race control words (untranslated race control messages); otherwise Italian.

    Args:
        segment: Text to classify.

    Returns:
        "en" or "it".
    """
    words = re.findall(r"[A-Za-z]{2,}", segment)
    if not words:
        return "it"
    upper = sum(w.isupper() for w in words) / len(words)
    english = sum(w.upper() in EN_WORDS for w in words)
    return "en" if upper > 0.6 and english >= 2 else "it"


def segments(text: str):
    """Split a commentary line into language segments.

    Splits on ';' and ':' and merges consecutive pieces of the same language.

    Args:
        text: Commentary line.

    Returns:
        A list of (lang, text) tuples.
    """
    out = []
    for part in filter(None, (p.strip() for p in re.split(r"[;:]\s+", text))):
        lang = lang_of(part)
        if out and out[-1][0] == lang:
            out[-1] = (lang, f"{out[-1][1]}, {part}")
        else:
            out.append((lang, part))
    return out


def latest(values: list[dict]) -> tuple[dict | None, int]:
    """Latest-wins: keep only the last valid line of a batch.

    A line is valid if it belongs to the current session and has text.

    Args:
        values: Decoded f1.commentary messages, oldest first.

    Returns:
        A tuple (latest valid message or None, number of valid messages skipped).
    """
    ok = [v for v in values if v.get("session_key") == SESSION and v.get("text")]
    return (ok[-1] if ok else None), max(0, len(ok) - 1)


class Piper:
    """Piper engine (CPU): one Italian and one English voice."""

    def __init__(self):
        """Load the Italian and English Piper voices from VOICES."""
        from piper import PiperVoice
        self.voices = {"it": PiperVoice.load(str(VOICES / "it_IT-paola-medium.onnx")),
                       "en": PiperVoice.load(str(VOICES / "en_US-lessac-medium.onnx"))}

    def pcm(self, text, lang):
        """Synthesize text to 16-bit PCM.

        Args:
            text: Text to speak.
            lang: "it" or "en".

        Returns:
            A tuple (pcm bytes, sample rate).
        """
        chunks = list(self.voices[lang].synthesize(text))
        return b"".join(c.audio_int16_bytes for c in chunks), chunks[0].sample_rate


class Chatterbox:
    """Chatterbox Multilingual engine (GPU if available), optionally cloning a reference voice."""

    def __init__(self):
        """Load the model; use VOICES/telecronista.wav as reference voice if present."""
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        self.model = ChatterboxMultilingualTTS.from_pretrained(device="cuda" if torch.cuda.is_available() else "cpu")
        ref = VOICES / "telecronista.wav"  # optional: ~10 s of a voice to imitate
        self.ref = str(ref) if ref.exists() else None
        self.exaggeration = float(os.getenv("TTS_EXAGGERATION", "0.6"))

    def pcm(self, text, lang):
        """Synthesize text to 16-bit PCM.

        Args:
            text: Text to speak.
            lang: Language id ("it" or "en").

        Returns:
            A tuple (pcm bytes, sample rate).
        """
        import numpy as np
        wav = self.model.generate(text, language_id=lang, audio_prompt_path=self.ref, exaggeration=self.exaggeration)
        return (np.clip(wav.squeeze().cpu().numpy(), -1, 1) * 32767).astype("<i2").tobytes(), self.model.sr


def synth(engine, text: str, path: Path):
    """Synthesize a commentary line, segment by segment, into a mono 16-bit wav file.

    Args:
        engine: Engine instance exposing `pcm(text, lang)`.
        text: Commentary line.
        path: Output wav path.
    """
    parts = [engine.pcm(t, lang) for lang, t in segments(text)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(parts[0][1])
        for audio, _ in parts:
            wf.writeframes(audio)


def prune(folder: Path, keep: int):
    """Delete the oldest wav files, keeping the `keep` most recent.

    Args:
        folder: Audio directory.
        keep: Number of files to keep.
    """
    for f in sorted(folder.glob("*.wav"), key=lambda f: f.stat().st_mtime)[:-keep]:
        f.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    """HTTP handler serving the generated wav files and the health check."""

    def do_GET(self):
        """Serve /health and /<name>.wav from OUT."""
        if self.path == "/health":
            return self.reply(200, b"ok", "text/plain")
        f = OUT / Path(self.path).name  # file name only: prevents path traversal
        if f.suffix == ".wav" and f.exists():
            return self.reply(200, f.read_bytes(), "audio/wav")
        self.reply(404, b"not found", "text/plain")

    def reply(self, code, body, ctype):
        """Send a complete response.

        Args:
            code: HTTP status code.
            body: Response body bytes.
            ctype: Content-Type header value.
        """
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        """Silence the default per-request logging."""
        pass


def main():
    """Start the HTTP server and the consume -> synthesize -> publish loop."""
    from confluent_kafka import Consumer, Producer

    OUT.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=ThreadingHTTPServer(("", 8000), Handler).serve_forever, daemon=True).start()
    engine = {"piper": Piper, "chatterbox": Chatterbox}[ENGINE]()
    c = Consumer({"bootstrap.servers": KAFKA, "group.id": "tts", "auto.offset.reset": "latest"})
    c.subscribe(["f1.commentary"])
    p = Producer({"bootstrap.servers": KAFKA})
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
            synth(engine, v["text"], OUT / name)
            prune(OUT, KEEP)
            p.produce("f1.audio", value=json.dumps({"session_key": SESSION, "date": v.get("date"), "text": v["text"], "url": f"/api/audio/{name}"}))
            p.poll(0)
        except Exception as e:  # a line that fails to synthesize must not stop the service
            p.produce("f1.dlq", value=json.dumps({"source": "tts", "error": repr(e), "value": msgs[-1].value().decode(errors="replace")}))


def selftest():
    """Check language detection, segmentation, latest-wins, pruning and (in the container) synthesis.

    Raises:
        AssertionError: If a check fails.
    """
    import tempfile, time
    assert lang_of("Leclerc sale in P2") == "it"
    assert lang_of("CAR 22 (TSU) TIME 1:32.241 DELETED - TRACK LIMITS AT TURN 2") == "en"
    assert lang_of("DRS abilitato") == "it"
    assert segments("Direzione gara: BLUE FLAG FOR CAR 24; Leclerc sale in P2") == [("it", "Direzione gara"), ("en", "BLUE FLAG FOR CAR 24"), ("it", "Leclerc sale in P2")]
    assert segments("Piastri sale in P1; Norris ai box") == [("it", "Piastri sale in P1, Norris ai box")]
    v, skipped = latest([{"session_key": SESSION, "text": "a"}, {"session_key": 1, "text": "x"}, {"session_key": SESSION, "text": "b"}])
    assert v["text"] == "b" and skipped == 1
    d = Path(tempfile.mkdtemp())
    for i in range(5):
        (d / f"{i}.wav").write_bytes(b"x")
        os.utime(d / f"{i}.wav", (time.time() + i, time.time() + i))
    prune(d, 2)
    assert sorted(f.name for f in d.glob("*.wav")) == ["3.wav", "4.wav"]
    if ENGINE == "piper" and (VOICES / "it_IT-paola-medium.onnx").exists():  # in the container: real it + en synthesis
        synth(Piper(), "Direzione gara: BLUE FLAG FOR CAR 24; Leclerc vince a Monza!", d / "t.wav")
        assert (d / "t.wav").read_bytes()[:4] == b"RIFF"
    if ENGINE == "chatterbox":  # GPU build: at least check the engine is importable
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS  # noqa: F401
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
