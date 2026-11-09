"""Events -> Italian text: priority, template commentary (LLM off or breaker open), digest, repeat detection, recaps, start/end lines."""

import re

from commentator.prompts.race_control import race_control_it
from commentator.race_state import STATE
from commentator.race_state import surname as name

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


def digest(pending: list[dict], n: int) -> list[dict]:
    """Keep the `n` most important events, only the latest per (type, driver)."""
    latest = {(e["type"], e.get("driver_number")): e for e in pending}
    return sorted(latest.values(), key=lambda e: (PRIORITY.get(e["type"], 9), e.get("to_pos", 20)))[:n]


def template(events: list[dict]) -> str:
    text = "; ".join(describe(e) for e in events)
    return text[0].upper() + text[1:] + "."


def too_similar(text: str, recent: list[str], threshold=0.75) -> bool:
    """True if `text` nearly repeats a recent line (the small LLM often says the same thing twice)."""
    from difflib import SequenceMatcher

    norm = lambda t: re.sub(r"\W+", " ", t.lower()).strip()
    return any(SequenceMatcher(None, norm(text), norm(r)).ratio() >= threshold for r in recent)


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


def start_line(card: dict) -> str:
    return f"Semaforo verde a {card.get('location') or card.get('circuit')}, si parte!"


def end_line(classification: list[dict]) -> str:
    names = [r.get("last_name") or r.get("acronym") or f"#{r['driver_number']}" for r in classification[:3]]
    if not names:
        return "Bandiera a scacchi: la gara è finita."
    podium = f" davanti a {names[1]} e {names[2]}" if len(names) == 3 else ""
    return f"Bandiera a scacchi! Vince {names[0]}{podium}."
