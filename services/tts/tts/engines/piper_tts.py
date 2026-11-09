"""Piper engine (CPU): one Italian and one English voice."""

from tts.config import VOICES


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
