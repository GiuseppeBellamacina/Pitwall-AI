"""Materialized view della gara (ricostruita dal log Kafka) + i tool che l'LLM può chiamare."""
from collections import deque

STATE = {"drivers": {}, "cars": {}, "race_control": deque(maxlen=8), "best": None}


def apply(topic: str, v: dict) -> list[dict]:
    """Aggiorna lo stato; restituisce gli eventi da raccontare (quelli di Spark + derivati globali)."""
    if topic == "f1.drivers":
        STATE["drivers"][v["driver_number"]] = v
    elif topic == "f1.insights":
        STATE["cars"][v["driver_number"]] = v
        best = STATE["best"]
        if v.get("best") and (v.get("lap") or 0) >= 2 and (best is None or v["best"] < best[1]):
            STATE["best"] = (v["driver_number"], v["best"])
            if best:  # il primo giro registrato non è una notizia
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


def _row(n):
    c = STATE["cars"].get(n, {})
    return {"pos": c.get("pos"), "driver": name(n), "surname": surname(n), "team": STATE["drivers"].get(n, {}).get("team_name"),
            "gap_to_leader": c.get("gap"), "interval_ahead": c.get("interval"), "compound": c.get("compound"),
            "tyre_age": c.get("tyre_age"), "pit_stops": c.get("pits", 0), "last_lap": c.get("last"),
            "best_lap": c.get("best"), "pace_5_laps": c.get("pace"), "degradation_s_per_lap": c.get("deg"),
            "pit_probability": c.get("pit_prob"), "undercut_window": c.get("undercut")}


def standings_rows():
    return sorted((_row(n) for n in STATE["cars"]), key=lambda r: r["pos"] or 99)


def get_standings() -> dict:
    """Classifica attuale completa con distacchi, gomme e ultimi messaggi della direzione gara."""
    lap = max((c.get("lap") or 0 for c in STATE["cars"].values()), default=0)
    return {"lap": lap, "standings": standings_rows(), "race_control": list(STATE["race_control"])}


def get_driver(driver: str) -> dict:
    """Dati dettagliati di un pilota: posizione, distacchi, gomme, passo, degrado, probabilità di pit.

    Args:
        driver: numero, sigla (es. LEC) o cognome del pilota
    """
    n = resolve(driver)
    return _row(n) if n is not None else {"error": f"pilota '{driver}' non trovato"}


def compare_drivers(driver_a: str, driver_b: str) -> dict:
    """Confronta due piloti: distacco tra loro, differenza di passo e di gomme.

    Args:
        driver_a: primo pilota (numero, sigla o cognome)
        driver_b: secondo pilota (numero, sigla o cognome)
    """
    a, b = get_driver(driver_a), get_driver(driver_b)
    if "error" in a or "error" in b:
        return {"a": a, "b": b}
    gap = None if None in (a["gap_to_leader"], b["gap_to_leader"]) else round(b["gap_to_leader"] - a["gap_to_leader"], 3)
    pace = None if None in (a["pace_5_laps"], b["pace_5_laps"]) else round(b["pace_5_laps"] - a["pace_5_laps"], 3)
    return {"a": a, "b": b, "gap_b_minus_a_s": gap, "pace_b_minus_a_s": pace}


def strategy_alerts() -> dict:
    """Piloti con finestra di undercut aperta, gomme in calo o alta probabilità di pit stop."""
    rows = standings_rows()
    return {"undercut": [r for r in rows if r["undercut_window"]],
            "tyres_dropping": [r for r in rows if (r["degradation_s_per_lap"] or 0) > 0.1],
            "likely_to_pit": [r for r in rows if (r["pit_probability"] or 0) > 0.5]}


TOOLS = [get_standings, get_driver, compare_drivers, strategy_alerts]
