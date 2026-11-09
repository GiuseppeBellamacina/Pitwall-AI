"""One race: its time window, red-flag cuts, race card and final results (pure functions plus the `Race` loader)."""

from datetime import datetime

from replayer.clock import ts
from replayer.config import AFTER_FLAG, RED_KEEP, SMALL
from replayer.openf1 import download, read


def race_window(meta: dict, race_control: list[dict]) -> tuple[datetime, datetime | None]:
    """Lights out is "SESSION STARTED" (the formation lap precedes it); stop AFTER_FLAG after the chequered flag."""
    started = next((ts(r["date"]) for r in race_control if r.get("message") == "SESSION STARTED"), ts(meta["date_start"]))
    flag = next((ts(r["date"]) for r in race_control if "CHEQUERED" in (r.get("message") or "")), None)
    return started, (flag + AFTER_FLAG) if flag else None


def suspensions(race_control: list[dict]) -> list[tuple[datetime, datetime]]:
    """Red-flag intervals to skip, keeping RED_KEEP at both ends (Monaco 2024 had a 40 min one)."""
    cuts, red = [], None
    for r in race_control:
        if red is None and r.get("flag") == "RED":
            red = ts(r["date"])
        elif red is not None and r.get("message") in ("SESSION STARTED", "SESSION RESUMED"):
            a, b = red + RED_KEEP, ts(r["date"]) - RED_KEEP
            if b > a:
                cuts.append((a, b))
            red = None
    return cuts


def race_elapsed(d: datetime, d0: datetime, cuts: list[tuple[datetime, datetime]]) -> float:
    """Race seconds to replay at pace; constant inside a cut, so its events go out without waiting."""
    skipped = sum(((min(d, b) - a).total_seconds() for a, b in cuts if d > a), 0.0)
    return (d - d0).total_seconds() - skipped


def weather_at(weather: list[dict], when: datetime) -> dict | None:
    if not weather:
        return None
    w = next((r for r in reversed(weather) if ts(r["date"]) <= when), weather[0])
    keys = ("air_temperature", "track_temperature", "humidity", "wind_speed", "wind_direction", "rainfall")
    return {k: w.get(k) for k in keys}


def race_card(session: int, meta: dict, small: dict) -> dict:
    lights_out, _ = race_window(meta, small["race_control"])
    return {
        "session_key": session,
        "meeting_name": meta.get("meeting_name"),
        "official_name": meta.get("meeting_official_name"),
        "circuit": meta.get("circuit_short_name"),
        "location": meta.get("location"),
        "country": meta.get("country_name"),
        "country_code": meta.get("country_code"),
        "date_start": lights_out.isoformat(),
        "gmt_offset": meta.get("gmt_offset"),
        "laps": max((lp["lap_number"] for lp in small["laps"]), default=None),
        "year": meta.get("year"),
        "weather": weather_at(small["weather"], lights_out),
    }


def final_results(positions: dict, drivers: list[dict], best_laps: dict) -> dict:
    info = {d["driver_number"]: d for d in drivers}
    row = lambda n, pos: {
        "position": pos,
        "driver_number": n,
        "name": info.get(n, {}).get("full_name"),
        "last_name": info.get(n, {}).get("last_name"),
        "acronym": info.get(n, {}).get("name_acronym"),
        "team": info.get(n, {}).get("team_name"),
        "colour": info.get(n, {}).get("team_colour"),
    }
    classification = [row(n, p) for n, p in sorted(positions.items(), key=lambda kv: kv[1])]
    fastest = min(best_laps.items(), key=lambda kv: kv[1], default=None)
    return {
        "classification": classification,
        "fastest_lap": {"driver_number": fastest[0], "acronym": info.get(fastest[0], {}).get("name_acronym"), "time": fastest[1]}
        if fastest
        else None,
    }


class Race:
    """Everything needed to replay one race: metadata, small endpoints, card and time window."""

    def __init__(self, session: int):
        self.session = session
        self.meta = download(session)
        self.small = {ep: list(read(session, ep)) for ep in SMALL}
        self.card = race_card(session, self.meta, self.small)
        self.lights_out, self.stop_at = race_window(self.meta, self.small["race_control"])
        self.cuts = suspensions(self.small["race_control"])
