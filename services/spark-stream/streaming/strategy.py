"""Strategy logic for ONE driver: pure step(state, rows) -> (state, outputs), run inside applyInPandasWithState.
No Spark dependency, so it is testable on its own. Outputs are (topic, key, value_json) tuples: one f1.insights
snapshot per batch plus edge-triggered f1.events.
"""

import json
import math
import statistics

TYRE_LIFE = {"SOFT": 20, "MEDIUM": 30, "HARD": 42, "INTERMEDIATE": 30, "WET": 40}
UNDERCUT_GAP = 2.0  # s to the car ahead
DEG_ALERT = 0.10  # s/lap
DRS_GAP = 1.0  # s: DRS range, i.e. a "battle"


def pit_prob(compound, age, deg):
    """Logistic heuristic on tyre age vs compound life and degradation (placeholder for the MLlib model)."""
    z = (age - TYRE_LIFE.get(compound, 30)) / 4 + max(deg or 0, 0) * 8
    return round(1 / (1 + math.exp(-z)), 2)


def degradation(laps):
    """Slope of lap time over tyre age; laps >7% slower than the best (safety car, traffic) are dropped."""
    if len(laps) < 4:
        return None
    best = min(d for _, d in laps)
    clean = [(a, d) for a, d in laps if d < best * 1.07]
    if len(clean) < 4 or len({a for a, _ in clean}) < 2:  # constant tyre age (e.g. data gaps): no slope
        return None
    return round(statistics.linear_regression([a for a, _ in clean], [d for _, d in clean]).slope, 3)


def step(s: dict, rows: list[dict]):
    """Events are edge-triggered: undercut, battle and tyre alerts fire only on the false -> true switch."""
    out = []
    n = None
    for r in sorted(rows, key=lambda r: r["date"]):
        n = r["driver_number"]
        t = r["type"]
        ev = lambda kind, n=n, r=r, **kw: out.append(
            (
                "f1.events",
                str(n),
                json.dumps(
                    {"type": kind, "session_key": r.get("session_key"), "driver_number": n, "date": r["date"], "lap": s.get("lap", 0), **kw}
                ),
            )
        )
        if t == "position":
            old = s.get("pos")
            if old and r["position"] < old and s.get("lap", 0) >= 1:
                ev("overtake", from_pos=old, to_pos=r["position"])
            s["pos"] = r["position"]
        elif t == "interval":
            s["interval"], s["gap"], s["gap_laps"] = r.get("interval"), r.get("gap_to_leader"), r.get("gap_laps")
        elif t == "stint":
            s.update(compound=r["compound"], stint_start=r["lap_start"], age0=r.get("tyre_age_at_start") or 0, stint_laps=[])
            if r.get("stint_number", 1) > 1:
                ev("new_tyres", compound=r["compound"])
        elif t == "pit":
            s["pits"] = s.get("pits", 0) + 1
            ev("pit", lane_duration=r.get("lane_duration"), stop_duration=r.get("stop_duration"))
        elif t == "lap":
            s["lap"] = r["lap_number"]
            d = r.get("lap_duration")
            if d:
                s["last"] = d
                if d < s.get("best", 1e9):
                    s["best"] = d
                if not r.get("is_pit_out_lap") and r["lap_number"] > 1:  # lap 1 (standing start) would skew degradation
                    s.setdefault("stint_laps", []).append((tyre_age(s), d))
        age = tyre_age(s)
        laps = s.get("stint_laps", [])
        s["deg"] = degradation(laps)
        s["pace"] = round(statistics.fmean(d for _, d in laps[-5:]), 3) if laps else None
        s["pit_prob"] = pit_prob(s.get("compound"), age, s["deg"])
        # undercut window: close to the car ahead and tyres past half their life
        undercut = bool(
            s.get("interval") is not None
            and s["interval"] < UNDERCUT_GAP
            and s.get("pos", 1) > 1
            and age >= TYRE_LIFE.get(s.get("compound"), 30) / 2
        )
        if undercut and not s.get("undercut"):
            ev("undercut_window", interval=s["interval"], tyre_age=age)
        battle = bool(s.get("interval") is not None and 0 < s["interval"] < DRS_GAP and s.get("pos", 1) > 1 and s.get("lap", 0) >= 1)
        if battle and not s.get("battle"):
            ev("battle", interval=s["interval"], pos=s.get("pos"))
        s["battle"] = battle
        if (s["deg"] or 0) > DEG_ALERT and not s.get("deg_alert"):
            ev("tyres_dropping", deg=s["deg"], tyre_age=age)
        s["undercut"], s["deg_alert"] = undercut, (s["deg"] or 0) > DEG_ALERT
    if n is not None:
        insight = {
            "pits": 0,
            **{
                k: s.get(k)
                for k in (
                    "pos",
                    "gap",
                    "gap_laps",
                    "interval",
                    "lap",
                    "compound",
                    "deg",
                    "pace",
                    "pit_prob",
                    "undercut",
                    "last",
                    "best",
                    "pits",
                )
                if k in s
            },
        }
        out.append(
            (
                "f1.insights",
                str(n),
                json.dumps(
                    {
                        "session_key": rows[0].get("session_key"),
                        "driver_number": n,
                        "date": max(r["date"] for r in rows),
                        "tyre_age": tyre_age(s),
                        **insight,
                    }
                ),
            )
        )
    return s, out


def tyre_age(s):
    return s.get("age0", 0) + max(0, s.get("lap", 0) - s.get("stint_start", 1) + 1) if "compound" in s else 0
