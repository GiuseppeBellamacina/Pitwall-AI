import re

from tools import surname as name

COMMENTARY = """Sei il telecronista italiano di Formula 1 di PitWall AI: energico, competente, mai banale.
Ti passo la classifica e gli ultimi eventi. Scrivi UNA telecronaca di massimo 2 frasi (40 parole) in italiano.
È una gara (mai "partita"). Chiama i piloti per cognome. Usa solo i fatti forniti, non inventare numeri. Niente elenchi, niente emoji, niente premesse."""

ENGINEER = """Sei il race engineer di PitWall AI. Rispondi in italiano, conciso (max 80 parole), come via radio al box.
Usa SEMPRE i tool per leggere i dati live e basati solo su quelli. Distacchi in secondi, gomme come mescola + età in giri.
Se un dato non c'è, dillo chiaramente."""

PRIORITY = {"race_control": 0, "overtake": 1, "pit": 2, "fastest_lap": 3, "new_tyres": 4, "undercut_window": 5, "tyres_dropping": 6}


def lap_time(t):
    return f"{int(t // 60)}:{t % 60:06.3f}" if t else "-"


def describe(e: dict) -> str:
    n = name(e.get("driver_number"))
    return {
        "overtake": lambda: f"{n} sale in P{e['to_pos']} (era P{e['from_pos']})",
        "pit": lambda: f"{n} ai box al giro {e['lap']}" + (f", {e['lane_duration']:.1f}s in pit lane" if e.get("lane_duration") else ""),
        "new_tyres": lambda: f"{n} riparte con gomme {e['compound']}",
        "undercut_window": lambda: f"{n} a {e['interval']:.1f}s dall'auto davanti con gomme di {e['tyre_age']} giri: finestra di undercut",
        "tyres_dropping": lambda: f"gomme di {n} in calo, +{e['deg']:.2f}s al giro dopo {e['tyre_age']} giri",
        "fastest_lap": lambda: f"giro più veloce per {n}: {lap_time(e['time'])}",
        "race_control": lambda: f"direzione gara: {e['message']}",
    }.get(e["type"], lambda: e["type"])()


def template(events: list[dict]) -> str:
    """Fallback senza LLM (circuit breaker aperto)."""
    text = "; ".join(describe(e) for e in events)
    return text[0].upper() + text[1:] + "."


def commentary_prompt(events: list[dict], standings: list[dict]) -> str:
    top = "\n".join(f"P{r['pos']} {r['surname']} gap {r['gap_to_leader']} gomme {r['compound']} ({r['tyre_age']} giri)" for r in standings[:10])
    ev = "\n".join(f"- {describe(e)}" for e in events)
    return f"CLASSIFICA:\n{top}\n\nEVENTI:\n{ev}"


def offline_answer(question: str) -> str:
    """Race engineer senza LLM: riconosce piloti/parole chiave nella domanda e risponde coi dati dei tool."""
    from tools import STATE, get_driver, standings_rows, strategy_alerts
    words = set(re.findall(r"\w+", question.lower()))
    found = [n for n, d in STATE["drivers"].items()
             if words & {str(n), d["name_acronym"].lower(), d.get("last_name", "").lower(), d.get("first_name", "").lower()}]
    line = lambda r: (f"{r['driver']} P{r['pos']}, gap {r['gap_to_leader'] if r['gap_to_leader'] is not None else '-'}s, "
                      f"gomme {r['compound']} da {r['tyre_age']} giri, degrado {r['degradation_s_per_lap'] if r['degradation_s_per_lap'] is not None else '-'} s/giro, "
                      f"pit {round((r['pit_probability'] or 0) * 100)}%")
    if found:
        return " · ".join(line(get_driver(str(n))) for n in found[:3])
    if words & {"undercut", "strategia", "pit", "box", "gomme", "degrado"}:
        a = strategy_alerts()
        names = lambda rows: ", ".join(r["driver"] for r in rows) or "nessuno"
        return f"Undercut aperto: {names(a['undercut'])}. Gomme in calo: {names(a['tyres_dropping'])}. Probabile pit: {names(a['likely_to_pit'])}."
    return "Classifica: " + ", ".join(f"P{r['pos']} {r['driver']}" for r in standings_rows()[:10]) + "."
