"""Post-processing of the synthesized audio."""

from tts.config import TAIL_FADE_MS, TAIL_TRIM_MS


def trim_tail(audio, sr: int, forced: bool, trim_ms: float = TAIL_TRIM_MS, fade_ms: float = TAIL_FADE_MS):
    """Drop the junk tail of a force-stopped line and fade the end out. Very short lines are never trimmed."""
    import numpy as np

    cut = int(sr * trim_ms / 1000) if forced else 0
    if cut and len(audio) > cut * 4:
        audio = audio[:-cut]
    audio = audio.copy()
    n = min(len(audio), int(sr * fade_ms / 1000))
    if n:
        audio[-n:] *= np.linspace(1.0, 0.0, n)
    return audio
