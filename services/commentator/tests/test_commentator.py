"""Logic checks for commentator (moved from the old `--selftest`). Run: uv run --group test pytest"""
from main import *


def test_logic():
    b = Breaker(fails=2, cooldown=60)
    boom = lambda: 1 / 0
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is None
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is not None
    assert b.call(lambda: "ok", lambda: "fb") == "fb"  # open: the LLM is not called at all
    b.opened -= 61
    assert b.call(lambda: "ok", lambda: "fb") == "ok" and b.opened is None  # half-open -> closed
    tools.apply("f1.drivers", {"driver_number": 16, "name_acronym": "LEC", "full_name": "Charles LECLERC", "last_name": "Leclerc", "team_name": "Ferrari"})
    tools.apply("f1.insights", {"driver_number": 16, "pos": 1, "lap": 3, "best": 82.1, "date": "x", "gap": None})
    assert tools.resolve("leclerc") == 16 and tools.get_driver("LEC")["pos"] == 1
    ev = tools.apply("f1.events", {"type": "overtake", "driver_number": 16, "from_pos": 2, "to_pos": 1, "date": "y"})
    assert prompts.template(ev) == "Leclerc sale in P1."
    assert prompts.offline_answer("come va Leclerc?").startswith("LEC P1")
    assert prompts.offline_answer("ciao").startswith("Classifica: P1 LEC")
    tools.apply("f1.drivers", {"driver_number": 1, "name_acronym": "VER", "full_name": "Max VERSTAPPEN", "last_name": "Verstappen", "team_name": "Red Bull"})
    tools.apply("f1.insights", {"driver_number": 1, "pos": 2, "lap": 3, "date": "z", "gap": 0.5})
    assert prompts.describe({"type": "battle", "driver_number": 1, "interval": 0.5, "pos": 2}) == "Verstappen a 0.5s da Leclerc: duello in zona DRS per la P1"
    tools.apply("f1.drivers", {"driver_number": 3, "name_acronym": "RIC", "full_name": "Daniel RICCIARDO", "last_name": "Ricciardo", "team_name": "RB"})
    assert prompts.end_line([{"last_name": "Leclerc", "driver_number": 16}, {"acronym": "PIA", "driver_number": 81}, {"driver_number": 4}]) == "Bandiera a scacchi! Vince Leclerc davanti a PIA e #4."
    assert "Monaco" in prompts.start_line({"location": "Monaco", "meeting_name": "Monaco Grand Prix"})
    rc = prompts.race_control_it
    assert rc("FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 3 (RIC) - FORCING ANOTHER DRIVER OFF") == "5 secondi di penalità a Ricciardo"
    assert rc("CAR 3 (RIC) TIME 1:26.111 DELETED - TRACK LIMITS AT TURN 2 LAP 10 15:18:09") == "tempo cancellato a Ricciardo per track limits alla curva 2"
    assert rc("FIA STEWARDS: TURN 8 INCIDENT INVOLVING CARS 3 (RIC) AND 16 (LEC) UNDER INVESTIGATION") == "incidente tra Ricciardo e Leclerc sotto investigazione"
    assert rc("CHEQUERED FLAG") == "bandiera a scacchi" and rc("SOMETHING NEW") == "SOMETHING NEW"
    assert clean("<think>\nhm</think>\nVai!") == "Vai!"


def test_pit_lane_long_stop_is_in_minutes():
    assert prompts.pit_lane(22.4) == ", 22.4s in pit lane"
    assert prompts.pit_lane(2377.5) == ", fermo in pit lane da 40 minuti"
    assert prompts.pit_lane(None) == ""
