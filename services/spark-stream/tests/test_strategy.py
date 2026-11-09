"""Logic checks for strategy.py. Run: uv run --group test pytest"""

import json

from streaming.strategy import degradation, step, tyre_age


def test_step():
    s = {}
    rows = [
        {
            "type": "stint",
            "driver_number": 16,
            "date": "t00",
            "compound": "MEDIUM",
            "lap_start": 1,
            "stint_number": 1,
            "tyre_age_at_start": 0,
        },
        {"type": "position", "driver_number": 16, "date": "t01", "position": 4},
    ]
    rows += [
        {"type": "lap", "driver_number": 16, "date": f"t{i + 10}", "lap_number": i, "lap_duration": 82 + 0.2 * i} for i in range(1, 16)
    ]
    rows += [
        {"type": "position", "driver_number": 16, "date": "t30", "position": 3},
        {"type": "interval", "driver_number": 16, "date": "t31", "interval": 1.5, "gap_to_leader": 4.0},
    ]
    s, out = step(s, rows)
    kinds = [json.loads(v)["type"] for t, _, v in out if t == "f1.events"]
    assert kinds == ["tyres_dropping", "overtake", "undercut_window"], kinds
    assert s["deg"] == 0.2 and tyre_age(s) == 15 and s["pos"] == 3, s
    ins = json.loads(out[-1][2])
    assert ins["pit_prob"] < 0.2 and ins["undercut"] is True, ins
    s, out = step(s, [{"type": "interval", "driver_number": 16, "date": "t40", "interval": 1.2, "gap_to_leader": 3.0}])
    assert [t for t, _, _ in out] == ["f1.insights"], out  # no duplicate events
    s, out = step(s, [{"type": "interval", "driver_number": 16, "date": "t50", "interval": 0.8, "gap_to_leader": 2.6}])
    assert [json.loads(v)["type"] for t, _, v in out if t == "f1.events"] == ["battle"], out
    s, out = step(s, [{"type": "interval", "driver_number": 16, "date": "t51", "interval": 0.7, "gap_to_leader": 2.5}])
    assert [t for t, _, _ in out] == ["f1.insights"], out  # ongoing battle: no new event
    assert degradation([(5, 80.0), (5, 80.2), (5, 80.1), (5, 80.3)]) is None  # constant tyre age: no slope, no crash


def _kinds(out):
    return [json.loads(v)["type"] for t, _, v in out if t == "f1.events"]


def test_no_overtake_before_first_lap_and_after_it():
    pos = lambda d, p: {"type": "position", "driver_number": 1, "date": d, "position": p}
    s, out = step({}, [pos("t1", 5), pos("t2", 4)])
    assert _kinds(out) == [], out  # lap 0: grid shuffle is not an overtake
    s, out = step(s, [{"type": "lap", "driver_number": 1, "date": "t3", "lap_number": 2, "lap_duration": 80.0}, pos("t4", 3)])
    assert _kinds(out) == ["overtake"], out


def test_state_survives_json_round_trip():
    """Spark stores the state as JSON between batches: tuples become lists and must still work."""
    lap = lambda n: {"type": "lap", "driver_number": 7, "date": f"t{n:02d}", "lap_number": n, "lap_duration": 80 + 0.2 * n}
    stint = {"type": "stint", "driver_number": 7, "date": "t00", "compound": "SOFT", "lap_start": 1, "stint_number": 1}
    s, _ = step({}, [stint, *[lap(n) for n in range(2, 8)]])
    s2, _ = step(json.loads(json.dumps(s)), [lap(8)])
    s3, _ = step(s, [lap(8)])
    assert s2["deg"] == s3["deg"] and s2["pace"] == s3["pace"], (s2, s3)


def test_a_lapped_car_reports_its_laps_down_until_a_real_gap_arrives():
    s, out = step({}, [{"type": "interval", "driver_number": 5, "date": "t1", "interval": None, "gap_to_leader": None, "gap_laps": 1}])
    assert json.loads(out[-1][2])["gap_laps"] == 1
    s, out = step(s, [{"type": "interval", "driver_number": 5, "date": "t2", "interval": 2.0, "gap_to_leader": 9.0, "gap_laps": None}])
    assert json.loads(out[-1][2])["gap_laps"] is None
