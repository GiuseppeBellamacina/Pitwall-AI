"""commentator.prompts.context: what the engineer is given and its offline answers."""

from factories import driver, insight, start_race

from commentator import prompts, race_state


def test_engineer_context_answers_the_questions_that_had_no_data():
    driver(44, "HAM", "Lewis HAMILTON", "Hamilton", "Mercedes")
    insight(44, 1, lap=12, pit_prob=0.7, compound="HARD", tyre_age=11, gap=None)
    start_race(circuit="Monza", meeting_name="Italian GP", laps=53)
    race_state.apply("f1.events", {"type": "pit", "driver_number": 44, "lap": 12, "date": "c"})
    ctx = prompts.engineer_context()
    assert "Monza" in ctx and "giro 12/53" in ctx  # "dove siamo?"
    assert "P1 Hamilton (Mercedes, #44)" in ctx and "HARD 11 giri" in ctx and "prob. pit 70%" in ctx  # team, tyres, next pit
    assert "giro 12: Hamilton ai box al giro 12" in ctx  # recent events
    race_state.track_phase(
        {"type": "session_end", "session_key": 1, "classification": [{"position": 1, "last_name": "Hamilton", "team": "Mercedes"}]}, 1
    )
    assert "Vincitore: Hamilton" in prompts.engineer_context()  # "chi ha vinto?"


def test_pit_context_lists_the_next_to_pit_first():
    for n, acr, p in [(1, "VER", 0.0), (18, "STR", 0.8)]:
        driver(n, acr, acr, acr.title())
        insight(n, n, pit_prob=p)
    assert "PROSSIMI AL PIT (probabilità più alta): Str 80%, Ver 0%" in prompts.engineer_context()


def test_offline_answers_name_the_driver_or_list_the_standings():
    driver(16, "LEC", "Charles LECLERC", "Leclerc", "Ferrari")
    insight(16, 1, lap=3, best=82.1, gap=None)
    assert prompts.offline_answer("come va Leclerc?").startswith("LEC P1")
    assert prompts.offline_answer("ciao").startswith("Classifica: P1 LEC")


def test_offline_answer_does_not_take_the_italian_word_per_for_perez():
    driver(16, "LEC", "Charles LECLERC", "Leclerc", "Ferrari")
    driver(11, "PER", "Sergio PEREZ", "Perez", "Red Bull")
    insight(16, 1, lap=3, best=82.1, gap=None)
    insight(11, 19, lap=3, best=84.0, gap=7.3)
    answer = prompts.offline_answer("per chi corre Leclerc?")
    assert answer.startswith("LEC P1") and "PER" not in answer
    assert "PER P19" in prompts.offline_answer("come va PER?") and "PER P19" in prompts.offline_answer("e Perez?")
