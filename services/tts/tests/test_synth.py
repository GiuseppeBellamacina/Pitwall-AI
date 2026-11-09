"""tts.synth: latest-wins, pruning and (inside the container) a real synthesis."""

import os
import time

from tts.config import ENGINE, VOICES
from tts.engines.piper_tts import Piper
from tts.synth import latest, prune, synth


def test_latest_keeps_the_last_line_with_text_and_counts_the_skipped_ones():
    v, skipped = latest([{"text": "a"}, {"text": ""}, {"text": "b"}])
    assert v["text"] == "b" and skipped == 1


def test_prune_keeps_the_newest_files(tmp_path):
    for i in range(5):
        (tmp_path / f"{i}.wav").write_bytes(b"x")
        os.utime(tmp_path / f"{i}.wav", (time.time() + i, time.time() + i))
    prune(tmp_path, 2)
    assert sorted(f.name for f in tmp_path.glob("*.wav")) == ["3.wav", "4.wav"]


def test_real_synthesis_in_the_container(tmp_path):
    if ENGINE == "piper" and (VOICES / "it_IT-paola-medium.onnx").exists():  # in the container: real it + en synthesis
        synth(Piper(), "Direzione gara: BLUE FLAG FOR CAR 24; Leclerc vince a Monza!", tmp_path / "t.wav")
        assert (tmp_path / "t.wav").read_bytes()[:4] == b"RIFF"
    if ENGINE == "chatterbox":  # GPU build: at least check the engine is importable
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS  # noqa: F401
