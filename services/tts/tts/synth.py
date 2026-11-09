"""Synthesizes a line into a wav, keeps only the latest pending line and prunes old files."""

import wave
from pathlib import Path

from tts.text.language import segments
from tts.text.pronunciation import speakable


def latest(values: list[dict]) -> tuple[dict | None, int]:
    """Latest-wins: the last message with text, and how many valid ones were skipped."""
    ok = [v for v in values if v.get("text")]
    return (ok[-1] if ok else None), max(0, len(ok) - 1)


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
