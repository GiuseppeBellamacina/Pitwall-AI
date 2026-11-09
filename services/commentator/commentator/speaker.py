"""Voice pacing: knows when the voice will be free, so the next line is prepared while the previous one is spoken."""

from commentator.config import VOICE_RATE


class Speaker:
    """Tracks when the voice will be free, so the next line is prepared while the previous one is still spoken."""

    def __init__(self, rate=1.15, lead=5.0, timeout=25.0):
        self.rate, self.lead, self.timeout = rate, lead, timeout
        self.awaiting = None  # (text, published at)
        self.until = 0.0  # when the audio already announced ends

    def said(self, text, now):
        self.awaiting = (text, now)

    def audio(self, text, duration, now):
        if self.awaiting and self.awaiting[0] == text:
            self.lead = min(15.0, max(2.0, 0.7 * self.lead + 0.3 * (now - self.awaiting[1])))
            self.awaiting = None
            self.until = max(self.until, now) + duration / self.rate

    def free(self, now, margin=3.0):
        if self.awaiting:
            return now - self.awaiting[1] > self.timeout
        return now >= self.until - self.lead - margin


speaker = Speaker(VOICE_RATE)
