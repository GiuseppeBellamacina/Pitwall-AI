"""tts.engines: reference voice lookup and the end-of-line trimming."""

from tts.engines import chatterbox_tts
from tts.engines.audio import trim_tail


def test_reference_voice(tmp_path, monkeypatch):
    monkeypatch.setattr(chatterbox_tts, "VOICES", tmp_path)
    assert chatterbox_tts.reference_voice() is None
    (tmp_path / "me.wav").write_bytes(b"x")
    assert chatterbox_tts.reference_voice().endswith("me.wav")  # any wav is picked up
    (tmp_path / "telecronista.wav").write_bytes(b"x")
    assert chatterbox_tts.reference_voice().endswith("telecronista.wav")  # the named one wins


def test_trim_tail_cuts_the_junk_of_a_force_stopped_line_and_fades_out():
    import numpy as np

    sr = 1000
    line = np.ones(2 * sr)
    forced = trim_tail(line, sr, True, trim_ms=300, fade_ms=80)
    assert len(forced) == 1700 and forced[-1] == 0.0 and forced[0] == 1.0  # 300 ms cut, faded to silence
    natural = trim_tail(line, sr, False, trim_ms=300, fade_ms=80)
    assert len(natural) == 2000 and natural[-1] == 0.0  # no cut, still no abrupt end
    short = trim_tail(np.ones(500), sr, True, trim_ms=300, fade_ms=80)
    assert len(short) == 500  # a very short line is never eaten
    assert line[-1] == 1.0  # the input is untouched
