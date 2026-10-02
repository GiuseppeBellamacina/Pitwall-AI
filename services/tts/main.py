"""TTS: dà la voce alla telecronaca. f1.commentary -> sintesi -> wav -> f1.audio.

Due motori intercambiabili (pattern Strategy, env TTS_ENGINE):
- piper:      CPU, leggero; voce italiana + voce inglese per i messaggi rimasti in inglese
- chatterbox: GPU, Chatterbox Multilingual (voce naturale, "exaggeration" per il tono da telecronaca)
Mai in ritardo: se arrivano più frasi mentre sintetizza, legge solo la più recente (latest-wins).
"""
import json, os, re, sys, threading, uuid, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KAFKA = os.getenv("KAFKA", "kafka:9092")
SESSION = int(os.getenv("SESSION_KEY", "9590"))
ENGINE = os.getenv("TTS_ENGINE", "piper")
VOICES = Path(os.getenv("VOICES_DIR", "/voices"))
OUT = Path(os.getenv("AUDIO_DIR", "/audio"))
KEEP = 60  # file audio conservati

# parole tipiche dei messaggi della direzione gara rimasti in inglese
EN_WORDS = {"PENALTY", "CAR", "CARS", "TRACK", "LIMITS", "DELETED", "FLAG", "STEWARDS", "INCIDENT", "INVOLVING", "TURN",
            "LAP", "TIME", "NOTED", "UNDER", "INVESTIGATION", "PIT", "EXIT", "OPEN", "CLOSED", "SAFETY", "VIRTUAL", "BLUE",
            "WAVED", "DRIVER", "RACE", "CONTROL", "SESSION", "NO", "FURTHER", "ACTION", "THE", "FOR", "AND", "OF"}


def lang_of(segment: str) -> str:
    """"en" per i testi della direzione gara in inglese (tutto maiuscolo + parole inglesi), altrimenti "it"."""
    words = re.findall(r"[A-Za-z]{2,}", segment)
    if not words:
        return "it"
    upper = sum(w.isupper() for w in words) / len(words)
    english = sum(w.upper() in EN_WORDS for w in words)
    return "en" if upper > 0.6 and english >= 2 else "it"


def segments(text: str):
    """Spezza su ';' e ':' e unisce i pezzi consecutivi della stessa lingua: [(lingua, testo), ...]."""
    out = []
    for part in filter(None, (p.strip() for p in re.split(r"[;:]\s+", text))):
        lang = lang_of(part)
        if out and out[-1][0] == lang:
            out[-1] = (lang, f"{out[-1][1]}, {part}")
        else:
            out.append((lang, part))
    return out


def latest(values: list[dict]) -> tuple[dict | None, int]:
    """Latest-wins: tiene solo l'ultima frase valida, restituisce anche quante ne salta."""
    ok = [v for v in values if v.get("session_key") == SESSION and v.get("text")]
    return (ok[-1] if ok else None), max(0, len(ok) - 1)


class Piper:
    def __init__(self):
        from piper import PiperVoice
        self.voices = {"it": PiperVoice.load(str(VOICES / "it_IT-paola-medium.onnx")),
                       "en": PiperVoice.load(str(VOICES / "en_US-lessac-medium.onnx"))}

    def pcm(self, text, lang):
        chunks = list(self.voices[lang].synthesize(text))
        return b"".join(c.audio_int16_bytes for c in chunks), chunks[0].sample_rate


class Chatterbox:
    def __init__(self):
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        self.model = ChatterboxMultilingualTTS.from_pretrained(device="cuda" if torch.cuda.is_available() else "cpu")
        ref = VOICES / "telecronista.wav"  # facoltativa: 10 s di una voce (anche la propria) da imitare
        self.ref = str(ref) if ref.exists() else None
        self.exaggeration = float(os.getenv("TTS_EXAGGERATION", "0.6"))

    def pcm(self, text, lang):
        import numpy as np
        wav = self.model.generate(text, language_id=lang, audio_prompt_path=self.ref, exaggeration=self.exaggeration)
        return (np.clip(wav.squeeze().cpu().numpy(), -1, 1) * 32767).astype("<i2").tobytes(), self.model.sr


def synth(engine, text: str, path: Path):
    parts = [engine.pcm(t, lang) for lang, t in segments(text)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(parts[0][1])
        for audio, _ in parts:
            wf.writeframes(audio)


def prune(folder: Path, keep: int):
    for f in sorted(folder.glob("*.wav"), key=lambda f: f.stat().st_mtime)[:-keep]:
        f.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, b"ok", "text/plain")
        f = OUT / Path(self.path).name  # solo il nome: niente path traversal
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
    c = Consumer({"bootstrap.servers": KAFKA, "group.id": "tts", "auto.offset.reset": "latest"})
    c.subscribe(["f1.commentary"])
    p = Producer({"bootstrap.servers": KAFKA})
    print(f"tts pronto, motore {ENGINE}", flush=True)
    while True:
        msgs = [m for m in c.consume(50, timeout=1.0) if not m.error()]
        if not msgs:
            continue
        try:
            v, skipped = latest([json.loads(m.value()) for m in msgs])
            if not v:
                continue
            if skipped:
                print(f"saltate {skipped} frasi vecchie (la voce resta al passo)", flush=True)
            name = f"{uuid.uuid4().hex[:12]}.wav"
            synth(engine, v["text"], OUT / name)
            prune(OUT, KEEP)
            p.produce("f1.audio", value=json.dumps({"session_key": SESSION, "date": v.get("date"), "text": v["text"], "url": f"/api/audio/{name}"}))
            p.poll(0)
        except Exception as e:  # una frase che non si sintetizza non ferma il servizio
            p.produce("f1.dlq", value=json.dumps({"source": "tts", "error": repr(e), "value": msgs[-1].value().decode(errors="replace")}))


def selftest():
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
    if ENGINE == "piper" and (VOICES / "it_IT-paola-medium.onnx").exists():  # nel container: sintesi vera, it + en
        synth(Piper(), "Direzione gara: BLUE FLAG FOR CAR 24; Leclerc vince a Monza!", d / "t.wav")
        assert (d / "t.wav").read_bytes()[:4] == b"RIFF"
    if ENGINE == "chatterbox":  # build GPU: verifica almeno che il motore sia importabile
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS  # noqa: F401
    print("selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else main()
