"""replayer.pace: a speed change re-anchors the clock instead of making the race jump."""

from replayer import pace as pace_mod
from replayer.pace import Pace, clamp_speed


def test_clamp_speed():
    assert clamp_speed(3) == 3
    assert clamp_speed(9) == 5 and clamp_speed(0.1) == 1
    assert clamp_speed("x") is None and clamp_speed(None) is None and clamp_speed(float("nan")) is None


def test_speed_change_keeps_the_race_continuous(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(pace_mod.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(pace_mod, "nap", lambda s: now.__setitem__(0, now[0] + s))
    asked = [None]
    p = Pace(1, lambda: asked[0])
    seen = []
    p.changed = seen.append
    p.start()
    p.wait(10)  # 10 s of race at x1 = 10 s of wall clock
    assert round(now[0] - 100) == 10
    asked[0] = 5
    now[0] += 1  # let the poll interval pass
    p.wait(20)  # the next 10 s of race at x5 = 2 s of wall clock, not an instant jump
    assert seen == [5] and 1.9 < now[0] - 111 < 2.2
