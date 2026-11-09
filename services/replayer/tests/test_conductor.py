"""replayer.conductor: partition keys and the gate that holds a race until a UI is connected."""

from replayer import conductor
from replayer.conductor import Conductor, partition_key


def test_race_wide_topics_share_one_key_and_driver_topics_keep_theirs():
    assert partition_key("f1.race_control", {"driver_number": 18}) == partition_key("f1.session", {}) == "race"
    assert partition_key("f1.timing", {"driver_number": 16}) == "16"


class _Reply:
    def __init__(self, v):
        self.v = v

    def json(self):
        return self.v


def test_wait_ui_blocks_until_a_client_connects(monkeypatch):
    replies = iter([{"clients": 0}, ConnectionError(), {"clients": 0}, {"clients": 2}])

    def fake_get(*a, **k):
        v = next(replies)
        if isinstance(v, Exception):
            raise v
        return _Reply(v)

    sleeps = []
    monkeypatch.setattr(conductor.httpx, "get", fake_get)
    monkeypatch.setattr(conductor, "nap", sleeps.append)  # nap = sleep + heartbeat touch
    Conductor.wait_ui(object.__new__(Conductor))
    assert len(sleeps) == 3  # held for three polls, released on the fourth


def test_wait_ui_sends_the_gateway_credentials(monkeypatch):
    seen = []
    monkeypatch.setattr(conductor, "GATEWAY_AUTH", ("pitwall", "se:cret"))
    monkeypatch.setattr(conductor.httpx, "get", lambda *a, **k: seen.append(k.get("auth")) or _Reply({"clients": 1}))
    Conductor.wait_ui(object.__new__(Conductor))
    assert seen == [("pitwall", "se:cret")]  # the gateway protects /ui with BASIC_AUTH
