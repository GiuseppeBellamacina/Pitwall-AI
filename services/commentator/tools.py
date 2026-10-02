"""Materialized view of the race (rebuilt from the Kafka log) and the tools the LLM can call.

`apply` folds f1.drivers, f1.insights, f1.events and f1.race_control messages into STATE.
The public tool functions (TOOLS) are passed to ollama, which builds each tool's JSON schema
from its signature and Google-style docstring, so those docstrings are LLM-facing.
"""
from collections import deque

STATE = {"drivers": {}, "cars": {}, "race_control": deque(maxlen=8), "best": None}


def reset():
    """Empty the materialized view: a new session (race) is starting."""
    STATE.update(drivers={}, cars={}, race_control=deque(maxlen=8), best=None)


def apply(topic: str, v: dict) -> list[dict]:
    """Fold one Kafka message into STATE.

    Args:
        topic: Source topic of the message.
        v: Decoded message payload.

    Returns:
        The events worth narrating: Spark's f1.events as-is, plus derived global events
        (`fastest_lap`, and `race_control` for safety car, session status, red/chequered
        flags and penalties).
    """
    if topic == "f1.drivers":
        STATE["drivers"][v["driver_number"]] = v
    elif topic == "f1.insights":
        STATE["cars"][v["driver_number"]] = v
        best = STATE["best"]
        if v.get("best") and (v.get("lap") or 0) >= 2 and (best is None or v["best"] < best[1]):
            STATE["best"] = (v["driver_number"], v["best"])
            if best:  # the first recorded lap time is not news
                return [{"type": "fastest_lap", "driver_number": v["driver_number"], "time": v["best"], "date": v["date"]}]
    elif topic == "f1.events":
        return [v]
    elif topic == "f1.race_control":
        STATE["race_control"].append(v["message"])
        m = v["message"]
        if v.get("category") in ("SafetyCar", "SessionStatus") or v.get("flag") in ("RED", "CHEQUERED") or "PENALTY" in m:
            return [{"type": "race_control", "message": m, "date": v["date"]}]
    return []


def name(n) -> str:
    """Return a driver's three-letter acronym.

    Args:
        n: Driver number.

    Returns:
        The acronym (e.g. "LEC"), or "#<n>" if the driver is unknown.
    """
    d = STATE["drivers"].get(n)
    return d["name_acronym"] if d else f"#{n}"


def surname(n) -> str:
    """Return a driver's surname, falling back to the acronym.

    Args:
        n: Driver number.

    Returns:
        The surname (e.g. "Leclerc"), or the result of `name(n)`.
    """
    d = STATE["drivers"].get(n)
    return d["last_name"] if d and d.get("last_name") else name(n)


def resolve(driver: str):
    """Resolve a free-form driver reference to a driver number.

    Args:
        driver: Number (optionally "#"-prefixed), acronym or part of the full name.

    Returns:
        The driver number, or None if no driver matches.
    """
    q = str(driver).strip().lower().lstrip("#")
    for n, d in STATE["drivers"].items():
        if q in (str(n), d["name_acronym"].lower()) or q in d["full_name"].lower():
            return n
    return None


def _row(n):
    """Build the flat, LLM-friendly summary of one driver.

    Args:
        n: Driver number.

    Returns:
        A dict with position, gaps, tyres, lap times, pace, degradation and strategy flags.
    """
    c = STATE["cars"].get(n, {})
    return {"pos": c.get("pos"), "driver": name(n), "surname": surname(n), "team": STATE["drivers"].get(n, {}).get("team_name"),
            "gap_to_leader": c.get("gap"), "interval_ahead": c.get("interval"), "compound": c.get("compound"),
            "tyre_age": c.get("tyre_age"), "pit_stops": c.get("pits", 0), "last_lap": c.get("last"),
            "best_lap": c.get("best"), "pace_5_laps": c.get("pace"), "degradation_s_per_lap": c.get("deg"),
            "pit_probability": c.get("pit_prob"), "undercut_window": c.get("undercut")}


def standings_rows():
    """Return all drivers with insights, ordered by position.

    Returns:
        A list of `_row` dicts; drivers without a position go last.
    """
    return sorted((_row(n) for n in STATE["cars"]), key=lambda r: r["pos"] or 99)


def get_standings() -> dict:
    """Get the full current standings with gaps, tyres and the latest race control messages.

    Returns:
        The current lap, the ordered standings and the last race control messages.
    """
    lap = max((c.get("lap") or 0 for c in STATE["cars"].values()), default=0)
    return {"lap": lap, "standings": standings_rows(), "race_control": list(STATE["race_control"])}


def get_driver(driver: str) -> dict:
    """Get detailed data for one driver: position, gaps, tyres, pace, degradation and pit probability.

    Args:
        driver: driver number, three-letter code (e.g. LEC) or surname

    Returns:
        The driver's row, or an error if the driver is not found.
    """
    n = resolve(driver)
    return _row(n) if n is not None else {"error": f"pilota '{driver}' non trovato"}


def compare_drivers(driver_a: str, driver_b: str) -> dict:
    """Compare two drivers: gap between them, pace difference and tyres.

    Args:
        driver_a: first driver (number, three-letter code or surname)
        driver_b: second driver (number, three-letter code or surname)

    Returns:
        Both driver rows plus gap and pace differences (b minus a, in seconds).
    """
    a, b = get_driver(driver_a), get_driver(driver_b)
    if "error" in a or "error" in b:
        return {"a": a, "b": b}
    gap = None if None in (a["gap_to_leader"], b["gap_to_leader"]) else round(b["gap_to_leader"] - a["gap_to_leader"], 3)
    pace = None if None in (a["pace_5_laps"], b["pace_5_laps"]) else round(b["pace_5_laps"] - a["pace_5_laps"], 3)
    return {"a": a, "b": b, "gap_b_minus_a_s": gap, "pace_b_minus_a_s": pace}


def strategy_alerts() -> dict:
    """List drivers with an open undercut window, dropping tyres or a high pit stop probability.

    Returns:
        Three lists of driver rows: undercut, tyres_dropping, likely_to_pit.
    """
    rows = standings_rows()
    return {"undercut": [r for r in rows if r["undercut_window"]],
            "tyres_dropping": [r for r in rows if (r["degradation_s_per_lap"] or 0) > 0.1],
            "likely_to_pit": [r for r in rows if (r["pit_probability"] or 0) > 0.5]}


TOOLS = [get_standings, get_driver, compare_drivers, strategy_alerts]
