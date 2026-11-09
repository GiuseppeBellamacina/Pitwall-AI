"""Adapter / anti-corruption layer: OpenF1 rows -> the events published to Kafka, merged in time order."""

import heapq
import re
from datetime import timedelta

from replayer.clock import ts
from replayer.config import BIG
from replayer.openf1 import read


def laps_down(v):
    """Laps behind the leader from OpenF1's "+1 LAP" / "+2 LAPS" (a lapped car has no gap in seconds), else None."""
    m = re.fullmatch(r"\+(\d+) LAPS?", v.strip().upper()) if isinstance(v, str) else None
    return int(m.group(1)) if m else None


def num(v):
    return v if isinstance(v, (int, float)) else None


def clean(r: dict, **extra) -> dict:
    r = {k: v for k, v in r.items() if k not in ("meeting_key",)}
    return {**r, **extra}


def timing_events(laps, stints, pits, intervals, positions):
    """`date` is when the data becomes known: a lap at its end, a stint at the start of its first lap."""
    lap_start = {(lp["driver_number"], lp["lap_number"]): lp["date_start"] for lp in laps if lp.get("date_start")}
    out = []
    for lp in laps:
        if not lp.get("date_start"):
            continue
        end = ts(lp["date_start"]) + timedelta(seconds=lp.get("lap_duration") or 0)
        out.append(clean(lp, type="lap", date=end.isoformat()))
    for s in stints:
        d = lap_start.get((s["driver_number"], s["lap_start"]))
        if d:
            out.append(clean(s, type="stint", date=d))
    out += [clean(p, type="pit") for p in pits]
    out += [
        clean(
            i, type="interval", interval=num(i["interval"]), gap_to_leader=num(i["gap_to_leader"]), gap_laps=laps_down(i["gap_to_leader"])
        )
        for i in intervals
    ]
    out += [clean(p, type="position") for p in positions]
    return sorted(out, key=lambda e: e["date"])


def tagged(topic, rows):
    """Bind `topic` per call (a generator expression in a loop would late-bind it)."""
    return ((topic, clean(e)) for e in rows)


def stream(session: int, small: dict):
    """k-way merge of already sorted sources: constant memory even with millions of telemetry rows."""
    timing = timing_events(small["laps"], small["stints"], small["pit"], small["intervals"], small["position"])
    sources = [
        tagged("f1.timing", timing),
        tagged("f1.race_control", small["race_control"]),
        tagged("f1.weather", small["weather"]),
        *[tagged(topic, read(session, ep)) for ep, topic in BIG.items()],
    ]
    return heapq.merge(*sources, key=lambda te: te[1]["date"])
