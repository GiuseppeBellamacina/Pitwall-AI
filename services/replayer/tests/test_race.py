"""replayer.race: race window, red-flag cuts, weather and final results."""

from replayer.clock import ts
from replayer.race import final_results, race_elapsed, race_window, suspensions, weather_at


def test_lights_out_at_session_started_and_stop_two_minutes_after_the_chequered_flag():
    rc = [
        {"date": "2024-01-01T13:03:34+00:00", "message": "SESSION STARTED"},
        {"date": "2024-01-01T14:30:00+00:00", "message": "CHEQUERED FLAG"},
    ]
    start, stop = race_window({"date_start": "2024-01-01T13:00:00+00:00"}, rc)
    assert start.minute == 3 and stop == ts("2024-01-01T14:32:00+00:00")


def test_red_flag_is_skipped_keeping_30_seconds_at_both_ends():
    rc = [
        {"date": "2024-01-01T13:10:00+00:00", "flag": "RED", "message": "RED FLAG"},
        {"date": "2024-01-01T13:50:00+00:00", "message": "SESSION STARTED"},
    ]
    cuts = suspensions(rc)
    assert cuts == [(ts("2024-01-01T13:10:30+00:00"), ts("2024-01-01T13:49:30+00:00"))], cuts
    d0 = ts("2024-01-01T13:00:00+00:00")
    assert race_elapsed(ts("2024-01-01T13:30:00+00:00"), d0, cuts) == race_elapsed(ts("2024-01-01T13:40:00+00:00"), d0, cuts) == 630
    assert race_elapsed(ts("2024-01-01T13:51:00+00:00"), d0, cuts) == 51 * 60 - 39 * 60


def test_weather_at_picks_the_latest_reading_not_after_the_moment():
    w = [{"date": "2024-01-01T12:00:00+00:00", "air_temperature": 20}, {"date": "2024-01-01T13:00:00+00:00", "air_temperature": 22}]
    assert weather_at(w, ts("2024-01-01T13:03:00+00:00"))["air_temperature"] == 22
    assert weather_at(w, ts("2024-01-01T11:00:00+00:00"))["air_temperature"] == 20  # before the first reading: the first one


def test_final_results_orders_by_position_and_finds_the_fastest_lap():
    drivers = [
        {
            "driver_number": 16,
            "full_name": "Charles LECLERC",
            "last_name": "Leclerc",
            "name_acronym": "LEC",
            "team_name": "Ferrari",
            "team_colour": "E80020",
        },
        {"driver_number": 81, "name_acronym": "PIA"},
    ]
    res = final_results({81: 2, 16: 1}, drivers, {16: 84.1, 81: 83.9})
    assert [r["acronym"] for r in res["classification"]] == ["LEC", "PIA"] and res["fastest_lap"]["acronym"] == "PIA"
