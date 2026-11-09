"""replayer.openf1: the cache covers the whole race, even when the session metadata ends early."""

import gzip
import json
from datetime import UTC, timedelta

from replayer import openf1
from replayer.clock import ts


def _write(path, rows):
    with gzip.open(path, "wt") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_a_cache_that_stops_at_the_session_end_is_completed_up_to_the_chequered_flag(tmp_path, monkeypatch):
    cache = tmp_path / "1"
    cache.mkdir()
    for ep in openf1.SMALL:
        _write(cache / f"{ep}.jsonl.gz", [])
    _write(cache / "race_control.jsonl.gz", [{"date": "2024-05-26T15:26:26+00:00", "message": "CHEQUERED FLAG"}])
    (cache / "session.json").write_text(
        json.dumps({"date_start": "2024-05-26T13:00:00+00:00", "date_end": "2024-05-26T15:00:00+00:00", "meeting_key": 7})
    )
    (cache / "meeting.json").write_text("{}")
    for ep in openf1.BIG:
        _write(
            cache / f"{ep}.jsonl.gz", [{"date": "2024-05-26T14:59:58+00:00", "driver_number": 1, "x": 0, "y": 0}]
        )  # stops with the session
    asked = []

    def fake_get(endpoint, query):
        asked.append(query)
        start = ts(query.split("date>")[1].split("&")[0]).replace(tzinfo=UTC)  # the query has no time zone, the rows have one
        return [{"date": (start + timedelta(minutes=1)).isoformat(), "driver_number": 1, "x": 5, "y": 5}]

    monkeypatch.setattr(openf1, "DATA", tmp_path)
    monkeypatch.setattr(openf1, "get", fake_get)
    openf1.download(1)
    rows = list(openf1.read(1, "location"))
    assert rows[0]["date"].startswith("2024-05-26T14:59:58") and ts(rows[-1]["date"]) > ts("2024-05-26T15:20:00+00:00")
    assert [r["date"] for r in rows] == sorted(r["date"] for r in rows)  # still in time order
    n = len(asked)
    openf1.download(1)  # now complete: nothing more to ask for
    assert len(asked) == n


def test_the_data_must_reach_the_chequered_flag_and_a_race_without_one_ends_with_the_session(tmp_path, monkeypatch):
    for session, rows in ((2, [{"date": "2024-09-01T14:30:00+00:00", "message": "CHEQUERED FLAG"}]), (3, [])):
        (tmp_path / str(session)).mkdir()
        _write(tmp_path / str(session) / "race_control.jsonl.gz", rows)
    monkeypatch.setattr(openf1, "DATA", tmp_path)
    meta = {"date_end": "2024-09-01T15:00:00+00:00"}
    assert openf1.race_end(2, meta) == ts("2024-09-01T14:32:00+00:00")  # a race that finished early is not chased to the session end
    assert openf1.race_end(3, meta) == ts("2024-09-01T15:00:00+00:00")
