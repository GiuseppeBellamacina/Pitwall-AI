"""replayer.adapter: OpenF1 rows -> timing events."""

from replayer.adapter import timing_events


def test_timing_events_remap_dates_to_when_the_data_is_known():
    laps = [{"driver_number": 1, "lap_number": 1, "date_start": "2024-01-01T13:00:00+00:00", "lap_duration": 90.0}]
    stints = [{"driver_number": 1, "lap_start": 1, "lap_end": 20, "compound": "SOFT", "tyre_age_at_start": 0}]
    iv = [{"driver_number": 1, "date": "2024-01-01T13:00:30+00:00", "interval": "+1 LAP", "gap_to_leader": 3.2}]
    ev = timing_events(laps, stints, [], iv, [])
    assert [e["type"] for e in ev] == ["stint", "interval", "lap"], ev
    assert ev[1]["interval"] is None and ev[1]["gap_to_leader"] == 3.2  # "+1 LAP" is not a gap
    assert ev[2]["date"].startswith("2024-01-01T13:01:30")  # a lap is known at its end


def test_lapped_cars_keep_how_many_laps_they_are_down():
    iv = [
        {"driver_number": 1, "date": "2024-01-01T13:00:30+00:00", "interval": "+1 LAP", "gap_to_leader": "+2 LAPS"},
        {"driver_number": 2, "date": "2024-01-01T13:00:31+00:00", "interval": 1.2, "gap_to_leader": 5.5},
    ]
    a, b = timing_events([], [], [], iv, [])
    assert (a["gap_to_leader"], a["gap_laps"]) == (None, 2)
    assert (b["gap_to_leader"], b["gap_laps"]) == (5.5, None)
