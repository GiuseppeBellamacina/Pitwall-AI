"""commentator.speaker: the voice pacing."""

from commentator.speaker import Speaker


def test_speaker_prepares_the_next_line_while_the_voice_is_busy():
    sp = Speaker(rate=1.0, lead=4.0)
    assert sp.free(0)  # idle
    sp.said("uno", 0)
    assert not sp.free(5)  # published, tts has not announced the audio yet
    sp.audio("uno", 20.0, 6)  # tts took 6 s; the audio lasts 20 s -> busy until t=26
    assert not sp.free(10)
    assert sp.free(20)  # 26 - lead(~4.6) - margin(3) = ~18.4: start preparing the next line
    sp.said("due", 20)
    sp.audio("due", 10.0, 24)  # queued behind the first one: ends at 26 + 10
    assert sp.until == 36
    sp.said("tre", 30)
    assert sp.free(30 + 41)  # the tts never announced it: forgotten after the timeout
