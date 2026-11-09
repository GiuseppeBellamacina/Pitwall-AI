"""tts.watchdog: the service restarts itself when its loop is frozen."""

from tts.watchdog import Watchdog


def test_expires_only_after_the_limit_without_a_kick():
    dog = Watchdog(limit=90)
    start = dog.last
    assert not dog.expired(now=start + 89)
    assert dog.expired(now=start + 91)
    dog.last = start + 100  # the loop came back
    assert not dog.expired(now=start + 150)
