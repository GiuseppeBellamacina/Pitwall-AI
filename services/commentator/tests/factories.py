"""Builders for the race state used by the tests."""

from commentator import race_state


def driver(number: int, acronym: str, full_name: str, last_name: str, team: str = "Team"):
    race_state.apply(
        "f1.drivers",
        {"driver_number": number, "name_acronym": acronym, "full_name": full_name, "last_name": last_name, "team_name": team},
    )


def insight(number: int, pos: int, lap: int = 5, **fields):
    race_state.apply("f1.insights", {"driver_number": number, "pos": pos, "lap": lap, "date": "x", **fields})


def start_race(**card):
    race_state.track_phase({"type": "session_start", "session_key": 1, "card": card}, 1)
