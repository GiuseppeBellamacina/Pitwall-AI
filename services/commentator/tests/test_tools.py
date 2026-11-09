"""commentator.race_state and commentator.tools: the race view and what the LLM can read from it."""

from factories import driver, insight, start_race

from commentator import race_state, tools


def test_drivers_are_resolved_by_surname_acronym_or_number():
    driver(16, "LEC", "Charles LECLERC", "Leclerc", "Ferrari")
    insight(16, 1, lap=3, best=82.1, gap=None)
    assert race_state.resolve("leclerc") == 16 == race_state.resolve("#16") == race_state.resolve("LEC")
    assert tools.get_driver("LEC")["pos"] == 1
    assert "non trovato" in tools.get_driver("nobody")["error"]


def test_engineer_tools_have_the_race_context():
    driver(44, "HAM", "Lewis HAMILTON", "Hamilton", "Mercedes")
    driver(1, "VER", "Max VERSTAPPEN", "Verstappen", "Red Bull")
    insight(44, 2, lap=12, pit_prob=0.7, compound="HARD", tyre_age=11)
    insight(1, 1, lap=12, pit_prob=0.1)
    start_race(circuit="Monza", meeting_name="Italian GP", laps=53)
    race_state.apply("f1.weather", {"air_temperature": 24, "rainfall": 0})
    race_state.apply("f1.events", {"type": "pit", "driver_number": 44, "lap": 12, "lane_duration": 22.1, "date": "c"})
    assert tools.get_driver("hamilton")["team"] == "Mercedes"  # "di che squadra è Hamilton?"
    assert tools.strategy_alerts()["next_to_pit"][0]["driver"] == "HAM"  # "chi farà il prossimo pit stop?"
    info = tools.get_race_info()
    assert (
        info["circuit"] == "Monza" and info["current_lap"] == 12 and info["total_laps"] == 53 and info["weather"]["air_temperature"] == 24
    )
    assert tools.get_recent_events()["events"][-1] == {"type": "pit", "driver": "HAM", "lap": 12, "lane_duration": 22.1}


def test_final_result_and_reset_between_races():
    start_race(circuit="Monza")
    race_state.track_phase(
        {"type": "session_end", "session_key": 1, "classification": [{"position": 1, "last_name": "Verstappen", "team": "Red Bull"}]}, 1
    )
    done = tools.get_race_info()  # "chi ha vinto?"
    assert done["phase"] == "finished" and done["winner"] == "Verstappen"
    race_state.reset()
    assert tools.get_race_info()["circuit"] is None  # a new race starts clean
