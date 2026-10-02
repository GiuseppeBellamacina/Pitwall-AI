"""Strategy logic for ONE driver: the pure function step(state, rows) -> (state, outputs).

Spark calls it inside applyInPandasWithState (state keyed by driver_number). It has no Spark
dependency, so it can be tested on its own (`python strategy.py`). Outputs are
(topic, key, value_json) tuples ready for the Kafka sink: one f1.insights snapshot per batch
plus edge-triggered f1.events (overtake, new_tyres, pit, undercut_window, battle, tyres_dropping).
"""
import json, math, statistics

TYRE_LIFE = {"SOFT": 20, "MEDIUM": 30, "HARD": 42, "INTERMEDIATE": 30, "WET": 40}
UNDERCUT_GAP = 2.0   # s to the car ahead
DEG_ALERT = 0.10     # s/lap
DRS_GAP = 1.0        # s: DRS range, i.e. a "battle"


def pit_prob(compound, age, deg):
    """Estimate the probability that the driver pits soon.

    Heuristic: logistic on tyre age (relative to the compound's expected life) and
    degradation; replace with the MLlib model.

    Args:
        compound: Tyre compound (e.g. "MEDIUM"); unknown compounds assume a 30-lap life.
        age: Tyre age in laps.
        deg: Degradation in s/lap, or None.

    Returns:
        The probability in [0, 1], rounded to 2 decimals.
    """
    z = (age - TYRE_LIFE.get(compound, 30)) / 4 + max(deg or 0, 0) * 8
    return round(1 / (1 + math.exp(-z)), 2)


def degradation(laps):
    """Compute tyre degradation as the slope of lap time over tyre age.

    Laps slower than the best by more than 7% (safety car, traffic) are discarded as outliers.

    Args:
        laps: List of (tyre_age, lap_duration) pairs of the current stint.

    Returns:
        The linear-regression slope in s/lap (3 decimals), or None with fewer than 4 clean laps.
    """
    if len(laps) < 4:
        return None
    best = min(d for _, d in laps)
    clean = [(a, d) for a, d in laps if d < best * 1.07]
    if len(clean) < 4 or len({a for a, _ in clean}) < 2:  # constant tyre age (e.g. data gaps): no slope
        return None
    return round(statistics.linear_regression([a for a, _ in clean], [d for _, d in clean]).slope, 3)


def step(s: dict, rows: list[dict]):
    """Apply a batch of timing rows of one driver to its state.

    Rows are processed in `date` order. Events are edge-triggered: undercut, battle and
    tyre alerts are emitted only when the condition switches from false to true.

    Args:
        s: Driver state (mutated and returned); empty dict for a new driver.
        rows: f1.timing events of this driver (types position, interval, stint, pit, lap).

    Returns:
        A tuple (state, outputs) where outputs is a list of (topic, key, value_json) for
        f1.events plus one final f1.insights snapshot.
    """
    out = []
    n = None
    for r in sorted(rows, key=lambda r: r["date"]):
        n = r["driver_number"]
        t = r["type"]
        ev = lambda kind, **kw: out.append(("f1.events", str(n), json.dumps({"type": kind, "session_key": r.get("session_key"), "driver_number": n, "date": r["date"], "lap": s.get("lap", 0), **kw})))
        if t == "position":
            old = s.get("pos")
            if old and r["position"] < old and s.get("lap", 0) >= 1:
                ev("overtake", from_pos=old, to_pos=r["position"])
            s["pos"] = r["position"]
        elif t == "interval":
            s["interval"], s["gap"] = r.get("interval"), r.get("gap_to_leader")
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
        undercut = bool(s.get("interval") is not None and s["interval"] < UNDERCUT_GAP and s.get("pos", 1) > 1
                        and age >= TYRE_LIFE.get(s.get("compound"), 30) / 2)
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
        insight = {"pits": 0, **{k: s.get(k) for k in ("pos", "gap", "interval", "lap", "compound", "deg", "pace", "pit_prob", "undercut", "last", "best", "pits") if k in s}}
        out.append(("f1.insights", str(n), json.dumps({"session_key": rows[0].get("session_key"), "driver_number": n, "date": max(r["date"] for r in rows), "tyre_age": tyre_age(s), **insight})))
    return s, out


def tyre_age(s):
    """Compute the current tyre age in laps.

    Args:
        s: Driver state.

    Returns:
        Age at stint start plus laps completed in the stint, or 0 if no stint is known.
    """
    return s.get("age0", 0) + max(0, s.get("lap", 0) - s.get("stint_start", 1) + 1) if "compound" in s else 0


if __name__ == "__main__":
    s = {}
    rows = [{"type": "stint", "driver_number": 16, "date": "t00", "compound": "MEDIUM", "lap_start": 1, "stint_number": 1, "tyre_age_at_start": 0},
            {"type": "position", "driver_number": 16, "date": "t01", "position": 4}]
    rows += [{"type": "lap", "driver_number": 16, "date": f"t{i + 10}", "lap_number": i, "lap_duration": 82 + 0.2 * i} for i in range(1, 16)]
    rows += [{"type": "position", "driver_number": 16, "date": "t30", "position": 3},
             {"type": "interval", "driver_number": 16, "date": "t31", "interval": 1.5, "gap_to_leader": 4.0}]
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
    print("selftest ok")
