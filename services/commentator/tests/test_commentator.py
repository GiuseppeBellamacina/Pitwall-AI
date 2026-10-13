"""Logic checks for commentator. Run: uv run --group test pytest"""

import prompts
import tools
from main import Breaker, Speaker, clean


def test_logic():
    b = Breaker(fails=2, cooldown=60)
    boom = lambda: 1 / 0
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is None
    assert b.call(boom, lambda: "fb") == "fb" and b.opened is not None
    assert b.call(lambda: "ok", lambda: "fb") == "fb"  # open: the LLM is not called at all
    b.opened -= 61
    assert b.call(lambda: "ok", lambda: "fb") == "ok" and b.opened is None  # half-open -> closed
    tools.apply(
        "f1.drivers",
        {"driver_number": 16, "name_acronym": "LEC", "full_name": "Charles LECLERC", "last_name": "Leclerc", "team_name": "Ferrari"},
    )
    tools.apply("f1.insights", {"driver_number": 16, "pos": 1, "lap": 3, "best": 82.1, "date": "x", "gap": None})
    assert tools.resolve("leclerc") == 16 and tools.get_driver("LEC")["pos"] == 1
    ev = tools.apply("f1.events", {"type": "overtake", "driver_number": 16, "from_pos": 2, "to_pos": 1, "date": "y"})
    assert prompts.template(ev) == "Leclerc sale in P1."
    assert prompts.offline_answer("come va Leclerc?").startswith("LEC P1")
    assert prompts.offline_answer("ciao").startswith("Classifica: P1 LEC")
    tools.apply(
        "f1.drivers",
        {"driver_number": 1, "name_acronym": "VER", "full_name": "Max VERSTAPPEN", "last_name": "Verstappen", "team_name": "Red Bull"},
    )
    tools.apply("f1.insights", {"driver_number": 1, "pos": 2, "lap": 3, "date": "z", "gap": 0.5})
    assert (
        prompts.describe({"type": "battle", "driver_number": 1, "interval": 0.5, "pos": 2})
        == "Verstappen a 0.5s da Leclerc: duello in zona DRS per la P1"
    )
    tools.apply(
        "f1.drivers",
        {"driver_number": 3, "name_acronym": "RIC", "full_name": "Daniel RICCIARDO", "last_name": "Ricciardo", "team_name": "RB"},
    )
    assert (
        prompts.end_line([{"last_name": "Leclerc", "driver_number": 16}, {"acronym": "PIA", "driver_number": 81}, {"driver_number": 4}])
        == "Bandiera a scacchi! Vince Leclerc davanti a PIA e #4."
    )
    assert "Monaco" in prompts.start_line({"location": "Monaco", "meeting_name": "Monaco Grand Prix"})
    rc = prompts.race_control_it
    assert rc("FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 3 (RIC) - FORCING ANOTHER DRIVER OFF") == "5 secondi di penalità a Ricciardo"
    assert (
        rc("CAR 3 (RIC) TIME 1:26.111 DELETED - TRACK LIMITS AT TURN 2 LAP 10 15:18:09")
        == "tempo cancellato a Ricciardo per track limits alla curva 2"
    )
    assert (
        rc("FIA STEWARDS: TURN 8 INCIDENT INVOLVING CARS 3 (RIC) AND 16 (LEC) UNDER INVESTIGATION")
        == "incidente tra Ricciardo e Leclerc sotto investigazione"
    )
    assert rc("CHEQUERED FLAG") == "bandiera a scacchi" and rc("SOMETHING NEW") == "SOMETHING NEW"
    assert clean("<think>\nhm</think>\nVai!") == "Vai!"


def test_pit_lane_long_stop_is_in_minutes():
    assert prompts.pit_lane(22.4) == ", 22.4s in pit lane"
    assert prompts.pit_lane(2377.5) == ", fermo in pit lane da 40 minuti"
    assert prompts.pit_lane(None) == ""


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


def test_digest_keeps_the_latest_of_each_kind_and_the_most_important():
    ev = [
        {"type": "battle", "driver_number": 1, "interval": 1.0},
        {"type": "battle", "driver_number": 1, "interval": 0.5},
        {"type": "overtake", "driver_number": 2, "to_pos": 3},
        {"type": "pit", "driver_number": 5, "lap": 9},
    ]
    out = prompts.digest(ev, 2)
    assert [e["type"] for e in out] == ["overtake", "battle"] and out[1]["interval"] == 0.5
    assert "- Via!" in prompts.commentary_prompt(out, [], ["Via!"])


def test_repeats_are_recognized():
    said = ["Sainz supera Verstappen, salta a P3. Perez si porta a P4, Hamilton in rialzo con gomme in calo."]
    assert prompts.too_similar("Sainz supera Verstappen, salta a P3. Perez si porta a P4, Hamilton in rialzo con gomme in calo.", said)
    assert prompts.too_similar("Sainz supera Verstappen: salta a P3, Perez si porta a P4, Hamilton in rialzo.", said)
    assert not prompts.too_similar("Leclerc rientra ai box, cambio gomme per Norris.", said)


def test_clean_strips_markdown():
    assert clean("**Radio:** Leclerc è `in testa`") == "Radio: Leclerc è in testa"
