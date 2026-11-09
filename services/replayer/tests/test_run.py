"""replayer.conductor.run: what is sent around the start of a race."""

from types import SimpleNamespace

from replayer import conductor
from replayer.clock import ts
from replayer.conductor import Conductor
from replayer.pace import Pace

LIGHTS_OUT = ts("2024-01-01T13:00:00+00:00")


def test_the_grid_order_is_sent_again_once_the_stream_processor_is_ready(monkeypatch):
    """A leader whose position never changes has only the pre-race row: it must reach Spark after the handshake."""
    log = []
    c = object.__new__(Conductor)
    c.p = SimpleNamespace(flush=lambda: None, poll=lambda n: None)
    c.send = lambda topic, e: log.append((topic, e.get("type"), e.get("position")))
    c.phase = lambda e: log.append(("phase", e["type"]))
    c.wait_ui = lambda: None
    c.pace = Pace(1000, lambda: None)  # fast: the test must not wait for the race clock
    c.pace.sleep = lambda s: None
    c.wait_ready = lambda s, **k: log.append(("ready",))
    monkeypatch.setattr(conductor, "nap", lambda s: None)
    monkeypatch.setattr("replayer.pace.nap", lambda s: None)
    early = {"driver_number": 16, "date": "2024-01-01T12:08:08+00:00", "type": "position", "position": 1}
    later = {"driver_number": 55, "date": "2024-01-01T13:00:05+00:00", "type": "position", "position": 4}
    monkeypatch.setattr(conductor, "stream", lambda s, small: iter([("f1.timing", early), ("f1.timing", later)]))
    race = SimpleNamespace(session=1, small={"drivers": []}, card={}, lights_out=LIGHTS_OUT, stop_at=None, cuts=[])
    c.run(race, race)
    kinds = [x for x in log if x[0] in ("f1.timing", "ready", "phase")]
    first_ready = kinds.index(("ready",))
    assert ("f1.timing", "position", 1) in kinds[:first_ready]  # sent right away, as before
    after = kinds[first_ready:]
    assert after.index(("f1.timing", "position", 1)) < after.index(("phase", "countdown"))  # and again before the race starts
    assert after.index(("phase", "race_start")) < after.index(("f1.timing", "position", 4))  # the real race data comes after
