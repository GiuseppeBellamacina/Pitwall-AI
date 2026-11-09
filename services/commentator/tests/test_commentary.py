"""commentator.commentary: what is narrated, and when it is narrated again."""

from factories import driver

from commentator import commentary
from commentator.session import SESSION


def test_a_replayed_race_is_narrated_again_but_the_same_lap_is_not_told_twice(monkeypatch):
    sent = []
    monkeypatch.setattr(commentary, "send", lambda topic, key, value: sent.append(value["text"]))
    monkeypatch.setattr(commentary, "COMMENTARY_LLM", False)
    commentary.narrated.clear()
    driver(16, "LEC", "Charles LECLERC", "Leclerc", "Ferrari")
    event = [{"type": "overtake", "driver_number": 16, "to_pos": 1, "date": "2024-05-19T13:27:04+00:00"}]  # same dates in every loop

    SESSION.update(current=9515, started={9515: 1000})
    commentary.narrate(event)
    commentary.narrate(event)  # the same loop: already told
    assert len(sent) == 1

    SESSION["started"][9515] = 2000  # the playlist came round: the race is announced again
    commentary.narrate(event)
    assert len(sent) == 2 and sent[0] == sent[1]
    commentary.narrated.clear()
