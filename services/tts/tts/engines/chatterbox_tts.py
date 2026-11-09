"""Chatterbox Multilingual engine (GPU if available), optionally cloning a reference voice."""

import logging
import os

from tts.config import VOICES
from tts.engines.audio import trim_tail


def reference_voice(current: str | None = None) -> str | None:
    """Voice to clone: telecronista.wav, else the first .wav in VOICES, else None (re-checked per call: hot reload)."""
    wavs = [VOICES / "telecronista.wav", *sorted(VOICES.glob("*.wav"))]
    ref = next((str(w) for w in wavs if w.exists()), None)
    if ref != current:
        print(f"reference voice: {ref or 'none (built-in voice)'}", flush=True)
    return ref


class _ForcedStop(logging.Handler):
    """Chatterbox logs "forcing EOS" when the model keeps producing sound after the text is finished (the "lament" at the
    end of a line) and its alignment check has to stop it: remember that it happened during the current generation."""

    hit = False

    def emit(self, record):
        if "forcing EOS" in record.getMessage():
            self.hit = True


class Chatterbox:
    """Chatterbox Multilingual engine (GPU if available), optionally cloning a reference voice."""

    def __init__(self):
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS

        self.model = ChatterboxMultilingualTTS.from_pretrained(device="cuda" if torch.cuda.is_available() else "cpu")
        self.ref, self.ref_key = None, None
        self.exaggeration = float(os.getenv("TTS_EXAGGERATION", "0.7"))
        self.forced = _ForcedStop()
        logging.getLogger("chatterbox.models.t3.inference.alignment_stream_analyzer").addHandler(self.forced)

    def pcm(self, text, lang):
        import numpy as np

        ref = reference_voice(self.ref)
        key = (ref, os.path.getmtime(ref) if ref else None)
        if key != self.ref_key:  # embed the reference voice once, not on every line (it is the slow part of generate())
            if ref:
                self.model.prepare_conditionals(ref, exaggeration=self.exaggeration)
            self.ref, self.ref_key = ref, key
        self.forced.hit = False
        wav = self.model.generate(text, language_id=lang, exaggeration=self.exaggeration)
        audio = trim_tail(np.clip(wav.squeeze().cpu().numpy(), -1, 1), self.model.sr, self.forced.hit)
        return (audio * 32767).astype("<i2").tobytes(), self.model.sr
