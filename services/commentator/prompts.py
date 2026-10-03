"""Prompts and rule-based Italian text for the commentator and the race engineer.

Holds the LLM system prompts, the event priority used to pick what to narrate, the
template commentary (used when the LLM is disabled or the circuit breaker is open), the
race-control English -> Italian translation table and the offline race-engineer answers.
All user-facing strings here are intentionally Italian.
"""
import re

from tools import STATE, get_driver, standings_rows, strategy_alerts, surname as name

COMMENTARY = """Sei il telecronista italiano di Formula 1 di PitWall AI: energico, competente, mai banale.
Ti passo la classifica, gli eventi accumulati MENTRE stavi parlando e le tue ultime frasi.
Scegli solo i fatti più importanti e raccontali in 1-2 frasi brevi (massimo 25 parole), continuando il discorso.
Non ripetere MAI ciò che hai già detto nelle tue ultime frasi (né le stesse parole): la classifica serve solo come contesto, non recitarla.
Non inventare dettagli che non sono negli eventi (frenate, accelerazioni, nazionalità, sensazioni).
È una gara (mai "partita"). Chiama i piloti per cognome. Scrivi le posizioni come P7, P10. Usa solo i fatti forniti, non inventare numeri.
Niente elenchi, niente emoji, niente premesse."""

ENGINEER = """Sei il race engineer di PitWall AI. Rispondi in italiano, conciso (max 80 parole), come via radio al box.
Usa SEMPRE i tool per leggere i dati live e basati solo su quelli. Distacchi in secondi, gomme come mescola + età in giri.
Se un dato non c'è, dillo chiaramente."""

PRIORITY = {"race_control": 0, "overtake": 1, "battle": 2, "pit": 3, "fastest_lap": 4, "new_tyres": 5, "undercut_window": 6, "tyres_dropping": 7}


def ahead_of(pos):
    """Find the driver directly ahead of a position.

    Args:
        pos: Position of the chasing driver (None is treated as 0).

    Returns:
        The driver number in position `pos - 1`, or None if unknown.
    """
    return next((n for n, c in STATE["cars"].items() if c.get("pos") == (pos or 0) - 1), None)


def lap_time(t):
    """Format a lap time as m:ss.sss.

    Args:
        t: Lap time in seconds, or None.

    Returns:
        The formatted time, or "-" if missing.
    """
    return f"{int(t // 60)}:{t % 60:06.3f}" if t else "-"


def pit_lane(seconds) -> str:
    """Pit lane time as a phrase: seconds for a normal stop, minutes for a long one (red flag: cars wait in the pit lane)."""
    if not seconds:
        return ""
    return f", {seconds:.1f}s in pit lane" if seconds < 120 else f", fermo in pit lane da {round(seconds / 60)} minuti"


def describe(e: dict) -> str:
    """Describe one race event as a short Italian sentence fragment.

    Args:
        e: Event dict with a `type` field (overtake, pit, new_tyres, undercut_window,
            tyres_dropping, fastest_lap, battle, race_control).

    Returns:
        The Italian description, or the raw type for unknown events.
    """
    n = name(e.get("driver_number"))
    return {
        "overtake": lambda: f"{n} sale in P{e['to_pos']}",
        "pit": lambda: f"{n} ai box al giro {e['lap']}" + pit_lane(e.get("lane_duration")),
        "new_tyres": lambda: f"{n} riparte con gomme {e['compound']}",
        "undercut_window": lambda: f"{n} a {e['interval']:.1f}s dall'auto davanti con gomme di {e['tyre_age']} giri: finestra di undercut",
        "tyres_dropping": lambda: f"gomme di {n} in calo, +{e['deg']:.2f}s al giro dopo {e['tyre_age']} giri",
        "fastest_lap": lambda: f"giro più veloce per {n}: {lap_time(e['time'])}",
        "battle": lambda: f"{n} a {e['interval']:.1f}s da {name(ahead_of(e.get('pos')))}: duello in zona DRS per la P{(e.get('pos') or 2) - 1}",
        "race_control": lambda: f"direzione gara: {race_control_it(e['message'])}",
    }.get(e["type"], lambda: e["type"])()


def _who(acr: str) -> str:
    """Map a three-letter acronym to the driver's surname.

    Args:
        acr: Driver acronym (e.g. "RIC").

    Returns:
        The surname, or the acronym itself if the driver is unknown.
    """
    d = next((d for d in STATE["drivers"].values() if d["name_acronym"] == acr), None)
    return d.get("last_name", acr) if d else acr


# Most frequent race control messages (English in F1 data) -> Italian; first match wins, others stay unchanged.
RC_IT = [
    (r"(\d+) SECOND TIME PENALTY FOR CAR \d+ \((\w+)\)", lambda m: f"{m[1]} secondi di penalità a {_who(m[2])}"),
    (r"DRIVE THROUGH PENALTY FOR CAR \d+ \((\w+)\)", lambda m: f"drive through per {_who(m[1])}"),
    (r"STOP AND GO PENALTY FOR CAR \d+ \((\w+)\)", lambda m: f"stop and go per {_who(m[1])}"),
    (r"CAR \d+ \((\w+)\) (?:TIME [\d:.]+|LAP) DELETED - TRACK LIMITS AT TURN (\d+)", lambda m: f"tempo cancellato a {_who(m[1])} per track limits alla curva {m[2]}"),
    (r"INCIDENT INVOLVING CARS? (\d+) \((\w+)\)(?: AND \d+ \((\w+)\))?.*UNDER INVESTIGATION", lambda m: f"incidente {'tra ' + _who(m[2]) + ' e ' + _who(m[3]) if m[3] else 'di ' + _who(m[2])} sotto investigazione"),
    (r"INCIDENT INVOLVING CARS? (\d+) \((\w+)\)(?: AND \d+ \((\w+)\))?.*NOTED", lambda m: f"incidente {'tra ' + _who(m[2]) + ' e ' + _who(m[3]) if m[3] else 'di ' + _who(m[2])} segnalato ai commissari"),
    (r"NO FURTHER (?:ACTION|INVESTIGATION)", lambda m: "nessun provvedimento"),
    (r"VIRTUAL SAFETY CAR DEPLOYED", lambda m: "virtual safety car"),
    (r"VIRTUAL SAFETY CAR ENDING", lambda m: "finisce la virtual safety car"),
    (r"SAFETY CAR DEPLOYED", lambda m: "entra la safety car"),
    (r"SAFETY CAR IN THIS LAP", lambda m: "la safety car rientra in questo giro"),
    (r"\bRED FLAG", lambda m: "bandiera rossa, gara sospesa"),  # \b: "CHEQUERED FLAG" contains "RED FLAG"
    (r"CHEQUERED FLAG", lambda m: "bandiera a scacchi"),
    (r"SESSION STARTED", lambda m: "semaforo verde, si parte"),
    (r"BLUE FLAG FOR CAR \d+ \((\w+)\)", lambda m: f"bandiera blu per {_who(m[1])}"),
    (r"DRS ENABLED", lambda m: "DRS abilitato"),
    (r"DRS DISABLED", lambda m: "DRS disabilitato"),
]


def race_control_it(message: str) -> str:
    """Translate a race control message to Italian using the RC_IT table.

    Args:
        message: Original (English) race control message.

    Returns:
        The Italian translation of the first matching pattern, or the original message.
    """
    for pattern, fmt in RC_IT:
        if m := re.search(pattern, message):
            return fmt(m)
    return message


def start_line(card: dict) -> str:
    """Commentary line for lights out.

    Args:
        card: Race card from the session_start event.

    Returns:
        The Italian line.
    """
    return f"Semaforo verde a {card.get('location') or card.get('circuit')}, si parte!"


def end_line(classification: list[dict]) -> str:
    """Commentary line for the chequered flag.

    Args:
        classification: Final classification from the session_end event.

    Returns:
        The Italian line naming the winner and the podium.
    """
    names = [r.get("last_name") or r.get("acronym") or f"#{r['driver_number']}" for r in classification[:3]]
    if not names:
        return "Bandiera a scacchi: la gara è finita."
    podium = f" davanti a {names[1]} e {names[2]}" if len(names) == 3 else ""
    return f"Bandiera a scacchi! Vince {names[0]}{podium}."


def digest(pending: list[dict], n: int) -> list[dict]:
    """Pick the events worth saying out of everything that piled up while the previous line was being spoken.

    Drops repeats (same type and driver: only the latest counts) and keeps the `n` most important.

    Args:
        pending: Accumulated events, oldest first.
        n: Maximum number of events.

    Returns:
        At most `n` events, most important first.
    """
    latest = {(e["type"], e.get("driver_number")): e for e in pending}
    return sorted(latest.values(), key=lambda e: (PRIORITY.get(e["type"], 9), e.get("to_pos", 20)))[:n]


def too_similar(text: str, recent: list[str], threshold=0.75) -> bool:
    """True if `text` is (nearly) a line already spoken recently: the small LLM often answers the same thing twice.

    Args:
        text: Candidate line.
        recent: Lines spoken recently.
        threshold: difflib similarity ratio (0..1) from which two lines count as the same.
    """
    from difflib import SequenceMatcher
    norm = lambda t: re.sub(r"\W+", " ", t.lower()).strip()
    return any(SequenceMatcher(None, norm(text), norm(r)).ratio() >= threshold for r in recent)


def template(events: list[dict]) -> str:
    """Build the commentary line without the LLM (default mode and circuit-breaker fallback).

    Args:
        events: Events to narrate (non-empty).

    Returns:
        The descriptions joined by "; ", capitalized and terminated by a period.
    """
    text = "; ".join(describe(e) for e in events)
    return text[0].upper() + text[1:] + "."


def commentary_prompt(events: list[dict], standings: list[dict], previous: list[str] | None = None) -> str:
    """Build the user prompt for the LLM commentator.

    Args:
        events: Events to narrate.
        standings: Ordered standings rows (only the top 5 are included, as context).
        previous: The last lines spoken (oldest first), so the next one continues them instead of repeating them.

    Returns:
        The prompt with the standings and the event list.
    """
    top = "\n".join(f"P{r['pos']} {r['surname']} gap {r['gap_to_leader']} gomme {r['compound']} ({r['tyre_age']} giri)" for r in standings[:5])
    ev = "\n".join(f"- {describe(e)}" for e in events)
    last = "\n\nTUE ULTIME FRASI (non ripeterle):\n" + "\n".join(f"- {t}" for t in previous) if previous else ""
    return f"CLASSIFICA:\n{top}\n\nEVENTI:\n{ev}{last}"


def offline_answer(question: str) -> str:
    """Answer a race-engineer question without the LLM (circuit-breaker fallback).

    Recognizes driver numbers, acronyms and names in the question (up to 3 drivers), then
    strategy keywords; otherwise returns the top 10 standings.

    Args:
        question: The user's question.

    Returns:
        An Italian answer built from the tool data.
    """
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
