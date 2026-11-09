"""The tools the LLM can call (read-only views of the race state).

Ollama builds each tool's JSON schema from its signature and Google-style docstring, so those docstrings are LLM-facing."""

from commentator.race_state import STATE, driver_row, name, resolve, standings_rows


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
    return driver_row(n) if n is not None else {"error": f"pilota '{driver}' non trovato"}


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
    return {
        "undercut": [r for r in rows if r["undercut_window"]],
        "tyres_dropping": [r for r in rows if (r["degradation_s_per_lap"] or 0) > 0.1],
        "likely_to_pit": [r for r in rows if (r["pit_probability"] or 0) > 0.5],
        "next_to_pit": sorted(rows, key=lambda r: -(r["pit_probability"] or 0))[:3],
    }


def get_race_info() -> dict:
    """Get the race itself: circuit, country, laps, current lap, phase, weather, fastest lap and the final result if the race is over.

    Returns:
        Race card, current lap, phase (prestart, racing, finished), weather, fastest lap holder, last race control messages and, once finished, the classification.
    """
    card, res, best = STATE["card"], STATE["results"], STATE["best"]
    out = {
        "race": card.get("meeting_name"),
        "official_name": card.get("official_name"),
        "circuit": card.get("circuit"),
        "location": card.get("location"),
        "country": card.get("country"),
        "year": card.get("year"),
        "total_laps": card.get("laps"),
        "current_lap": max((c.get("lap") or 0 for c in STATE["cars"].values()), default=0),
        "phase": STATE["phase"] or "racing",
        "weather": STATE["weather"] or card.get("weather"),
        "fastest_lap": {"driver": name(best[0]), "time_s": best[1]} if best else None,
        "race_control": list(STATE["race_control"]),
    }
    if res:
        out["classification"] = [
            {"pos": r["position"], "driver": r.get("last_name") or r.get("acronym"), "team": r.get("team")}
            for r in res["classification"][:10]
        ]
        out["winner"] = out["classification"][0]["driver"] if out["classification"] else None
        out["race_fastest_lap"] = res["fastest_lap"]
    return out


_EVENT_SKIP = {"type", "driver_number", "lap", "session_key", "date"}


def get_recent_events() -> dict:
    """Get the latest race events: overtakes, pit stops (with pit lane time), new tyres, battles, undercut windows and tyre alerts.

    Returns:
        The most recent events, newest last, each with the driver, the lap and its details.
    """
    return {
        "events": [
            {
                "type": e["type"],
                "driver": name(e.get("driver_number")),
                "lap": e.get("lap"),
                **{k: v for k, v in e.items() if k not in _EVENT_SKIP},
            }
            for e in list(STATE["events"])[-15:]
        ]
    }


TOOLS = [get_standings, get_driver, compare_drivers, strategy_alerts, get_race_info, get_recent_events]
