"""Logic checks for the replayer."""

from main import final_results, partition_key, race_elapsed, race_window, suspensions, timing_events, ts, weather_at


def test_logic():
    laps = [{"driver_number": 1, "lap_number": 1, "date_start": "2024-01-01T13:00:00+00:00", "lap_duration": 90.0}]
    stints = [{"driver_number": 1, "lap_start": 1, "lap_end": 20, "compound": "SOFT", "tyre_age_at_start": 0}]
    iv = [{"driver_number": 1, "date": "2024-01-01T13:00:30+00:00", "interval": "+1 LAP", "gap_to_leader": 3.2}]
    ev = timing_events(laps, stints, [], iv, [])
    assert [e["type"] for e in ev] == ["stint", "interval", "lap"], ev
    assert ev[1]["interval"] is None and ev[1]["gap_to_leader"] == 3.2
    assert ev[2]["date"].startswith("2024-01-01T13:01:30")
    # race-wide topics share one key (one partition, total order); driver topics keep per-driver keys
    assert partition_key("f1.race_control", {"driver_number": 18}) == partition_key("f1.session", {}) == "race"
    assert partition_key("f1.timing", {"driver_number": 16}) == "16"
    # lifecycle: lights out at SESSION STARTED, stop two minutes after the chequered flag
    rc = [
        {"date": "2024-01-01T13:03:34+00:00", "message": "SESSION STARTED"},
        {"date": "2024-01-01T14:30:00+00:00", "message": "CHEQUERED FLAG"},
    ]
    start, stop = race_window({"date_start": "2024-01-01T13:00:00+00:00"}, rc)
    assert start.minute == 3 and stop == ts("2024-01-01T14:32:00+00:00")
    # red flag from 13:10 to the restart at 13:50: 39 minutes skipped (30 s kept at both ends)
    rc = [
        {"date": "2024-01-01T13:10:00+00:00", "flag": "RED", "message": "RED FLAG"},
        {"date": "2024-01-01T13:50:00+00:00", "message": "SESSION STARTED"},
    ]
    cuts = suspensions(rc)
    assert cuts == [(ts("2024-01-01T13:10:30+00:00"), ts("2024-01-01T13:49:30+00:00"))], cuts
    d0 = ts("2024-01-01T13:00:00+00:00")
    assert race_elapsed(ts("2024-01-01T13:30:00+00:00"), d0, cuts) == race_elapsed(ts("2024-01-01T13:40:00+00:00"), d0, cuts) == 630
    assert race_elapsed(ts("2024-01-01T13:51:00+00:00"), d0, cuts) == 51 * 60 - 39 * 60
    w = [{"date": "2024-01-01T12:00:00+00:00", "air_temperature": 20}, {"date": "2024-01-01T13:00:00+00:00", "air_temperature": 22}]
    assert weather_at(w, start)["air_temperature"] == 22 and weather_at(w, ts("2024-01-01T11:00:00+00:00"))["air_temperature"] == 20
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


def test_wait_ui_blocks_until_a_client_connects(monkeypatch):
    import main

    replies = iter([{"clients": 0}, ConnectionError(), {"clients": 0}, {"clients": 2}])

    class R:
        def __init__(self, v):
            self.v = v

        def json(self):
            return self.v

    def fake_get(*a, **k):
        v = next(replies)
        if isinstance(v, Exception):
            raise v
        return R(v)

    sleeps = []
    monkeypatch.setattr(main.httpx, "get", fake_get)
    monkeypatch.setattr(main, "nap", sleeps.append)  # nap = sleep + heartbeat touch
    main.Conductor.wait_ui(object.__new__(main.Conductor))
    assert len(sleeps) == 3  # held for three polls, released on the fourth


def test_wait_ui_sends_the_gateway_credentials(monkeypatch):
    import main

    seen = []

    class R:
        def json(self):
            return {"clients": 1}

    monkeypatch.setattr(main, "GATEWAY_AUTH", ("pitwall", "se:cret"))
    monkeypatch.setattr(main.httpx, "get", lambda *a, **k: seen.append(k.get("auth")) or R())
    main.Conductor.wait_ui(object.__new__(main.Conductor))
    assert seen == [("pitwall", "se:cret")]  # the gateway protects /ui with BASIC_AUTH
