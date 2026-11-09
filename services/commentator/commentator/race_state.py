"""Materialized view of the race, rebuilt from the Kafka log (event sourcing): drivers, cars, events, weather, card, phase.

`apply` folds f1.drivers, f1.insights, f1.events, f1.weather and f1.race_control messages into STATE; `track_phase` folds f1.session."""

from collections import deque


def _fresh() -> dict:
    return {
        "drivers": {},
        "cars": {},
        "race_control": deque(maxlen=8),
        "best": None,
        "events": deque(maxlen=30),  # latest overtakes, pit stops, battles...
        "weather": None,
        "card": {},  # race card from session_start: circuit, laps, date
        "phase": None,  # prestart | racing | finished
        "results": None,  # final classification and fastest lap, after session_end
    }


STATE = _fresh()


def reset():
    STATE.clear()
    STATE.update(_fresh())


def track_phase(v: dict, current: int | None):
    """Fold an f1.session event into STATE: the card, the phase and the final results."""
    kind = v.get("type")
    if kind == "session_start":
        STATE.update(card=v.get("card") or {}, phase="prestart", results=None)
    elif v.get("session_key") == current:
        if kind == "race_start":
            STATE["phase"] = "racing"
        elif kind == "session_end":
            STATE.update(phase="finished", results={"classification": v.get("classification") or [], "fastest_lap": v.get("fastest_lap")})


def apply(topic: str, v: dict) -> list[dict]:
    """Fold one Kafka message into STATE; returns the events worth narrating."""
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
        STATE["events"].append(v)
        return [v]
    elif topic == "f1.weather":
        STATE["weather"] = v
    elif topic == "f1.race_control":
        STATE["race_control"].append(v["message"])
        m = v["message"]
        if v.get("category") in ("SafetyCar", "SessionStatus") or v.get("flag") in ("RED", "CHEQUERED") or "PENALTY" in m:
            return [{"type": "race_control", "message": m, "date": v["date"]}]
    return []


def name(n) -> str:
    d = STATE["drivers"].get(n)
    return d["name_acronym"] if d else f"#{n}"


def surname(n) -> str:
    d = STATE["drivers"].get(n)
    return d["last_name"] if d and d.get("last_name") else name(n)


def resolve(driver: str):
    q = str(driver).strip().lower().lstrip("#")
    for n, d in STATE["drivers"].items():
        if q in (str(n), d["name_acronym"].lower()) or q in d["full_name"].lower():
            return n
    return None


def driver_row(n):
    c = STATE["cars"].get(n, {})
    return {
        "pos": c.get("pos"),
        "driver": name(n),
        "surname": surname(n),
        "full_name": STATE["drivers"].get(n, {}).get("full_name"),
        "number": n,
        "team": STATE["drivers"].get(n, {}).get("team_name"),
        "gap_to_leader": c.get("gap"),
        "interval_ahead": c.get("interval"),
        "compound": c.get("compound"),
        "tyre_age": c.get("tyre_age"),
        "pit_stops": c.get("pits", 0),
        "last_lap": c.get("last"),
        "best_lap": c.get("best"),
        "pace_5_laps": c.get("pace"),
        "degradation_s_per_lap": c.get("deg"),
        "pit_probability": c.get("pit_prob"),
        "undercut_window": c.get("undercut"),
    }


def standings_rows():
    return sorted((driver_row(n) for n in STATE["cars"]), key=lambda r: r["pos"] or 99)
