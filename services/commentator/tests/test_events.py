"""commentator.prompts.events: events -> Italian text."""

from factories import driver, insight

from commentator import prompts


def test_template_and_battle_text_use_surnames():
    driver(16, "LEC", "Charles LECLERC", "Leclerc", "Ferrari")
    driver(1, "VER", "Max VERSTAPPEN", "Verstappen", "Red Bull")
    insight(16, 1, lap=3)
    insight(1, 2, lap=3, gap=0.5)
    assert prompts.template([{"type": "overtake", "driver_number": 16, "from_pos": 2, "to_pos": 1, "date": "y"}]) == "Leclerc sale in P1."
    assert (
        prompts.describe({"type": "battle", "driver_number": 1, "interval": 0.5, "pos": 2})
        == "Verstappen a 0.5s da Leclerc: duello in zona DRS per la P1"
    )


def test_pit_lane_long_stop_is_in_minutes():
    assert prompts.pit_lane(22.4) == ", 22.4s in pit lane"
    assert prompts.pit_lane(2377.5) == ", fermo in pit lane da 40 minuti"
    assert prompts.pit_lane(None) == ""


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


def test_start_and_end_lines():
    assert "Monaco" in prompts.start_line({"location": "Monaco", "meeting_name": "Monaco Grand Prix"})
    podium = [{"last_name": "Leclerc", "driver_number": 16}, {"acronym": "PIA", "driver_number": 81}, {"driver_number": 4}]
    assert prompts.end_line(podium) == "Bandiera a scacchi! Vince Leclerc davanti a PIA e #4."


def test_recap_fills_quiet_stretches_with_true_facts():
    assert prompts.recap_event() is None  # no data yet: stay quiet
    driver(1, "VER", "Max VERSTAPPEN", "Verstappen", "Red Bull")
    driver(4, "NOR", "Lando NORRIS", "Norris", "McLaren")
    insight(1, 1, gap=None, compound="HARD", tyre_age=9)
    insight(4, 2, gap=3.2, interval=3.2, compound="MEDIUM", tyre_age=4)
    told = {prompts.recap_event()["text"] for _ in range(3)}
    assert told == {"Verstappen comanda con 3.2s su Norris", "Norris è a 3.2s da Verstappen", "Verstappen ha gomme HARD con 9 giri"}
    assert prompts.describe(prompts.recap_event()).startswith(("Verstappen", "Norris"))
