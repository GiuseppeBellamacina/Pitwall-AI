"""Race control messages (English in the F1 data) -> Italian."""

import re

from commentator.race_state import STATE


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
