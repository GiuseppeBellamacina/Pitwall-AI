"""What the LLM is given: the commentary prompt, the engineer's live race context, and the rule-based offline answer."""

import re

from commentator.prompts.events import PRIORITY, describe, lap_time
from commentator.race_state import STATE, standings_rows
from commentator.tools import get_driver, get_race_info, strategy_alerts


def commentary_prompt(events: list[dict], standings: list[dict], previous: list[str] | None = None) -> str:
    top = "\n".join(
        f"P{r['pos']} {r['surname']} gap {r['gap_to_leader']} gomme {r['compound']} ({r['tyre_age']} giri)" for r in standings[:5]
    )
    ev = "\n".join(f"- {describe(e)}" for e in events)
    last = "\n\nTUE ULTIME FRASI (non ripeterle):\n" + "\n".join(f"- {t}" for t in previous) if previous else ""
    return f"CLASSIFICA:\n{top}\n\nEVENTI:\n{ev}{last}"


def engineer_context() -> str:
    """Live snapshot for the engineer's system prompt: race card, standings with team and tyres, latest events, final result."""
    info = get_race_info()
    w = info["weather"] or {}
    best = info["fastest_lap"]
    head = (
        f"Gara: {info['race'] or '-'} ({info['circuit'] or '-'}, {info['country'] or '-'}), giro {info['current_lap']}/{info['total_laps'] or '?'}, "
        f"fase: {info['phase']}. Meteo: aria {w.get('air_temperature', '-')}°C, pista {w.get('track_temperature', '-')}°C, pioggia {'sì' if w.get('rainfall') else 'no'}. "
        f"Giro veloce: {best['driver'] + ' ' + lap_time(best['time_s']) if best else 'nessuno'}."
    )
    cell = lambda v, unit="": "-" if v is None else f"{v}{unit}"
    rows = [
        f"P{r['pos']} {r['surname']} ({r['team']}, #{r['number']}): gap {cell(r['gap_to_leader'], 's')}, davanti {cell(r['interval_ahead'], 's')}, "
        f"gomme {cell(r['compound'])} {cell(r['tyre_age'])} giri, {r['pit_stops']} pit, ultimo giro {lap_time(r['last_lap'])}, "
        f"degrado {cell(r['degradation_s_per_lap'], ' s/giro')}, prob. pit {round((r['pit_probability'] or 0) * 100)}%"
        for r in standings_rows()
    ]
    events = [f"- giro {e['lap']}: {describe(e)}" for e in STATE["events"] if e.get("type") in PRIORITY][-8:]
    out = [head, "CLASSIFICA:", *rows]
    out.append(
        "PROSSIMI AL PIT (probabilità più alta): "
        + ", ".join(f"{r['surname']} {round((r['pit_probability'] or 0) * 100)}%" for r in strategy_alerts()["next_to_pit"])
    )
    if events:
        out += ["ULTIMI EVENTI:", *events]
    if info["race_control"]:
        out += ["DIREZIONE GARA:", *[f"- {m}" for m in info["race_control"][-4:]]]
    if info.get("winner"):
        out += [
            "RISULTATO FINALE: "
            + ", ".join(f"P{r['pos']} {r['driver']} ({r['team']})" for r in info["classification"][:10])
            + f". Vincitore: {info['winner']}."
        ]
    return "CONTESTO GARA (live):\n" + "\n".join(out)


def offline_answer(question: str) -> str:
    """Rule-based engineer answer: drivers named in the question, else strategy keywords, else top 10."""
    words = set(re.findall(r"\w+", question.lower()))
    shouted = set(re.findall(r"\b[A-Z]{3}\b", question))  # an acronym counts only when written as one: "per" is a word, not PER
    found = [
        n
        for n, d in STATE["drivers"].items()
        if words & {str(n), d.get("last_name", "").lower(), d.get("first_name", "").lower()} or d["name_acronym"] in shouted
    ]
    line = lambda r: (
        f"{r['driver']} P{r['pos']}, gap {r['gap_to_leader'] if r['gap_to_leader'] is not None else '-'}s, "
        f"gomme {r['compound']} da {r['tyre_age']} giri, degrado {r['degradation_s_per_lap'] if r['degradation_s_per_lap'] is not None else '-'} s/giro, "
        f"pit {round((r['pit_probability'] or 0) * 100)}%"
    )
    if found:
        return " · ".join(line(get_driver(str(n))) for n in found[:3])
    if words & {"undercut", "strategia", "pit", "box", "gomme", "degrado"}:
        a = strategy_alerts()
        names = lambda rows: ", ".join(r["driver"] for r in rows) or "nessuno"
        return f"Undercut aperto: {names(a['undercut'])}. Gomme in calo: {names(a['tyres_dropping'])}. Probabile pit: {names(a['likely_to_pit'])}."
    return "Classifica: " + ", ".join(f"P{r['pos']} {r['driver']}" for r in standings_rows()[:10]) + "."
