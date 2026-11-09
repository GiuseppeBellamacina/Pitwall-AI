"""Prompts and rule-based Italian text for the commentator and the engineer: system prompts,
event priority, template commentary (LLM off or breaker open), race-control translations, offline answers."""

import re

from tools import STATE, get_driver, get_race_info, standings_rows, strategy_alerts
from tools import surname as name

COMMENTARY = """Sei il telecronista italiano di Formula 1 di PitWall AI: energico, competente, mai banale.
Ti passo la classifica, gli eventi accumulati MENTRE stavi parlando e le tue ultime frasi.
Scegli solo i fatti più importanti e raccontali in 1-2 frasi brevi (massimo 18 parole), continuando il discorso.
Non ripetere MAI ciò che hai già detto nelle tue ultime frasi (né le stesse parole): la classifica serve solo come contesto, non recitarla.
Non inventare dettagli che non sono negli eventi (frenate, accelerazioni, nazionalità, sensazioni).
È una gara (mai "partita"). Chiama i piloti per cognome. Scrivi le posizioni come P7, P10. Usa solo i fatti forniti, non inventare numeri.
Niente elenchi, niente emoji, niente premesse."""

ENGINEER = """Sei il race engineer di PitWall AI. Rispondi in italiano, conciso (max 80 parole), come via radio al box.
Qui sotto hai il CONTESTO GARA con i dati live: usalo per rispondere subito, senza inventare nulla che non c'è.
Per il dettaglio di un pilota o un confronto puoi chiamare i tool (mai scrivere il nome di un tool nel testo della risposta).
Se la domanda usa "lui", "e di Verstappen?", "di che squadra è?", ricava il pilota dalla conversazione precedente.
Per "chi farà pit stop" usa la riga PROSSIMI AL PIT (probabilità più alta), non il leader. Rispondi solo a ciò che è stato chiesto, senza aggiungere altri dati. Distacchi in secondi, gomme come mescola + età in giri. Se un dato non c'è, dillo in una frase.
Non rispondere a domande che non riguardano la gara: rifiuta in una frase e proponi un dato di gara."""

PRIORITY = {
    "race_control": 0,
    "overtake": 1,
    "battle": 2,
    "pit": 3,
    "fastest_lap": 4,
    "new_tyres": 5,
    "undercut_window": 6,
    "tyres_dropping": 7,
}


def ahead_of(pos):
    return next((n for n, c in STATE["cars"].items() if c.get("pos") == (pos or 0) - 1), None)


def lap_time(t):
    return f"{int(t // 60)}:{t % 60:06.3f}" if t else "-"


def pit_lane(seconds) -> str:
    """Pit lane time as a phrase: seconds for a normal stop, minutes for a long one (red flag: cars wait in the pit lane)."""
    if not seconds:
        return ""
    return f", {seconds:.1f}s in pit lane" if seconds < 120 else f", fermo in pit lane da {round(seconds / 60)} minuti"


def describe(e: dict) -> str:
    n = name(e.get("driver_number"))
    return {
        "overtake": lambda: f"{n} sale in P{e['to_pos']}",
        "pit": lambda: f"{n} ai box al giro {e['lap']}" + pit_lane(e.get("lane_duration")),
        "new_tyres": lambda: f"{n} riparte con gomme {e['compound']}",
        "undercut_window": lambda: f"{n} a {e['interval']:.1f}s dall'auto davanti con gomme di {e['tyre_age']} giri: finestra di undercut",
        "tyres_dropping": lambda: f"gomme di {n} in calo, +{e['deg']:.2f}s al giro dopo {e['tyre_age']} giri",
        "fastest_lap": lambda: f"giro più veloce per {n}: {lap_time(e['time'])}",
        "battle": lambda: (
            f"{n} a {e['interval']:.1f}s da {name(ahead_of(e.get('pos')))}: duello in zona DRS per la P{(e.get('pos') or 2) - 1}"
        ),
        "race_control": lambda: f"direzione gara: {race_control_it(e['message'])}",
        "recap": lambda: e["text"],
    }.get(e["type"], lambda: e["type"])()


def _who(acr: str) -> str:
    d = next((d for d in STATE["drivers"].values() if d["name_acronym"] == acr), None)
    return d.get("last_name", acr) if d else acr


# Most frequent race control messages (English in F1 data) -> Italian; first match wins, others stay unchanged.
RC_IT = [
    (r"(\d+) SECOND TIME PENALTY FOR CAR \d+ \((\w+)\)", lambda m: f"{m[1]} secondi di penalità a {_who(m[2])}"),
    (r"DRIVE THROUGH PENALTY FOR CAR \d+ \((\w+)\)", lambda m: f"drive through per {_who(m[1])}"),
    (r"STOP AND GO PENALTY FOR CAR \d+ \((\w+)\)", lambda m: f"stop and go per {_who(m[1])}"),
    (
        r"CAR \d+ \((\w+)\) (?:TIME [\d:.]+|LAP) DELETED - TRACK LIMITS AT TURN (\d+)",
        lambda m: f"tempo cancellato a {_who(m[1])} per track limits alla curva {m[2]}",
    ),
    (
        r"INCIDENT INVOLVING CARS? (\d+) \((\w+)\)(?: AND \d+ \((\w+)\))?.*UNDER INVESTIGATION",
        lambda m: f"incidente {'tra ' + _who(m[2]) + ' e ' + _who(m[3]) if m[3] else 'di ' + _who(m[2])} sotto investigazione",
    ),
    (
        r"INCIDENT INVOLVING CARS? (\d+) \((\w+)\)(?: AND \d+ \((\w+)\))?.*NOTED",
        lambda m: f"incidente {'tra ' + _who(m[2]) + ' e ' + _who(m[3]) if m[3] else 'di ' + _who(m[2])} segnalato ai commissari",
    ),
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
    for pattern, fmt in RC_IT:
        if m := re.search(pattern, message):
            return fmt(m)
    return message


def start_line(card: dict) -> str:
    return f"Semaforo verde a {card.get('location') or card.get('circuit')}, si parte!"


def end_line(classification: list[dict]) -> str:
    names = [r.get("last_name") or r.get("acronym") or f"#{r['driver_number']}" for r in classification[:3]]
    if not names:
        return "Bandiera a scacchi: la gara è finita."
    podium = f" davanti a {names[1]} e {names[2]}" if len(names) == 3 else ""
    return f"Bandiera a scacchi! Vince {names[0]}{podium}."


_recap_turn = 0


def recap_event() -> dict | None:
    """A neutral fact about the race (leader, closest fight, oldest tyres), to fill a quiet stretch with something true.
    Rotates through the facts so the same one is not told twice in a row; None before the race has data."""
    global _recap_turn
    cars = sorted((c for c in STATE["cars"].values() if c.get("pos")), key=lambda c: c["pos"])
    if not cars or (cars[0].get("lap") or 0) < 2:
        return None
    n = lambda c: name(c["driver_number"])
    facts = []
    if len(cars) > 1 and cars[1].get("gap") is not None:
        facts.append(f"{n(cars[0])} comanda con {cars[1]['gap']:.1f}s su {n(cars[1])}")
    close = [c for c in cars[1:] if c.get("interval") is not None]
    if close:
        c = min(close, key=lambda c: c["interval"])
        facts.append(f"{n(c)} è a {c['interval']:.1f}s da {name(ahead_of(c['pos']))}")
    old = [c for c in cars if c.get("compound") and c.get("tyre_age")]
    if old:
        c = max(old, key=lambda c: c["tyre_age"])
        facts.append(f"{n(c)} ha gomme {c['compound']} con {c['tyre_age']} giri")
    if not facts:
        return None
    _recap_turn += 1
    return {"type": "recap", "text": facts[_recap_turn % len(facts)], "date": f"recap{_recap_turn}"}


def digest(pending: list[dict], n: int) -> list[dict]:
    """Keep the `n` most important events, only the latest per (type, driver)."""
    latest = {(e["type"], e.get("driver_number")): e for e in pending}
    return sorted(latest.values(), key=lambda e: (PRIORITY.get(e["type"], 9), e.get("to_pos", 20)))[:n]


def too_similar(text: str, recent: list[str], threshold=0.75) -> bool:
    """True if `text` nearly repeats a recent line (the small LLM often says the same thing twice)."""
    from difflib import SequenceMatcher

    norm = lambda t: re.sub(r"\W+", " ", t.lower()).strip()
    return any(SequenceMatcher(None, norm(text), norm(r)).ratio() >= threshold for r in recent)


def template(events: list[dict]) -> str:
    text = "; ".join(describe(e) for e in events)
    return text[0].upper() + text[1:] + "."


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
    found = [
        n
        for n, d in STATE["drivers"].items()
        if words & {str(n), d["name_acronym"].lower(), d.get("last_name", "").lower(), d.get("first_name", "").lower()}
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
