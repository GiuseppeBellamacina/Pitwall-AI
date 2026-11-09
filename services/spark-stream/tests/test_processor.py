"""streaming.processor: the safety net that catches a session announcement missed during an outage."""

from streaming import processor
from streaming.processor import Processor


def _processor(session):
    p = object.__new__(Processor)  # no Kafka/Spark: only the decision logic is under test
    p.session, p.calls = session, []
    p.switch = lambda *a, **k: p.calls.append(a)
    return p


def test_reconcile_switches_to_a_session_announced_while_we_were_not_looking(monkeypatch):
    p = _processor((9523, 100))
    monkeypatch.setattr(processor, "read_latest_start", lambda: (9590, 200))
    p.reconcile()
    assert p.calls == [(9590, 200)]


def test_reconcile_does_nothing_when_the_current_session_is_the_latest(monkeypatch):
    p = _processor((9590, 200))
    monkeypatch.setattr(processor, "read_latest_start", lambda: (9590, 200))
    p.reconcile()
    assert p.calls == []


def test_reconcile_survives_an_unreachable_kafka(monkeypatch):
    p = _processor((9590, 200))

    def boom():
        raise RuntimeError("broker down")

    monkeypatch.setattr(processor, "read_latest_start", boom)
    p.reconcile()  # must not raise: the control loop keeps running
    assert p.calls == []
