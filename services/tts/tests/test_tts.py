"""Logic checks for tts. Run: uv run --group test pytest"""

import os
from pathlib import Path

from main import ENGINE, VOICES, Piper, lang_of, latest, prune, segments, speakable, synth


def test_logic():
    import tempfile
    import time

    assert lang_of("Leclerc sale in P2") == "it"
    assert lang_of("CAR 22 (TSU) TIME 1:32.241 DELETED - TRACK LIMITS AT TURN 2") == "en"
    assert lang_of("DRS abilitato") == "it"
    assert segments("Direzione gara: BLUE FLAG FOR CAR 24; Leclerc sale in P2") == [
        ("it", "Direzione gara"),
        ("en", "BLUE FLAG FOR CAR 24"),
        ("it", "Leclerc sale in P2"),
    ]
    assert (
        speakable("duello in zona DRS per la P2, gap 1.4s")
        == "duello in zona dierresse per la pi due, distacco uno virgola quattro secondi"
    )
    assert speakable("finestra di undercut") == "finestra di àndercat"
    assert segments("Piastri sale in P1; Norris ai box") == [("it", "Piastri sale in P1, Norris ai box")]
    v, skipped = latest([{"text": "a"}, {"text": ""}, {"text": "b"}])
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


def test_reference_voice(tmp_path, monkeypatch):
    import main

    monkeypatch.setattr(main, "VOICES", tmp_path)
    assert main.reference_voice() is None
    (tmp_path / "me.wav").write_bytes(b"x")
    assert main.reference_voice().endswith("me.wav")  # any wav is picked up
    (tmp_path / "telecronista.wav").write_bytes(b"x")
    assert main.reference_voice().endswith("telecronista.wav")  # the named one wins


def test_numbers_are_spelled_out():
    assert (
        speakable("ai box al giro 1, 2377.5s in pit lane")
        == "ai bòks al giro uno, duemilatrecentosettantasette virgola cinque secondi in pit lane"
    )
    assert speakable("giro 1:32.241") == "giro un minuto e trentadue virgola due quattro uno"
