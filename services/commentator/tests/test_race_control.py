"""commentator.prompts.race_control: English race control messages -> Italian."""

from factories import driver

from commentator import prompts

rc = prompts.race_control_it


def test_messages_are_translated_with_surnames():
    driver(3, "RIC", "Daniel RICCIARDO", "Ricciardo", "RB")
    driver(16, "LEC", "Charles LECLERC", "Leclerc", "Ferrari")
    assert rc("FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 3 (RIC) - FORCING ANOTHER DRIVER OFF") == "5 secondi di penalità a Ricciardo"
    assert (
        rc("CAR 3 (RIC) TIME 1:26.111 DELETED - TRACK LIMITS AT TURN 2 LAP 10 15:18:09")
        == "tempo cancellato a Ricciardo per track limits alla curva 2"
    )
    assert (
        rc("FIA STEWARDS: TURN 8 INCIDENT INVOLVING CARS 3 (RIC) AND 16 (LEC) UNDER INVESTIGATION")
        == "incidente tra Ricciardo e Leclerc sotto investigazione"
    )


def test_chequered_flag_is_not_mistaken_for_a_red_flag_and_unknown_messages_stay_unchanged():
    assert rc("CHEQUERED FLAG") == "bandiera a scacchi" and rc("SOMETHING NEW") == "SOMETHING NEW"
    assert rc("RED FLAG") == "bandiera rossa, gara sospesa"
