"""Splits a line into Italian and English segments (race control messages stay in English)."""

import re

# words typical of race control messages left in English
EN_WORDS = {
    "PENALTY",
    "CAR",
    "CARS",
    "TRACK",
    "LIMITS",
    "DELETED",
    "FLAG",
    "STEWARDS",
    "INCIDENT",
    "INVOLVING",
    "TURN",
    "LAP",
    "TIME",
    "NOTED",
    "UNDER",
    "INVESTIGATION",
    "PIT",
    "EXIT",
    "OPEN",
    "CLOSED",
    "SAFETY",
    "VIRTUAL",
    "BLUE",
    "WAVED",
    "DRIVER",
    "RACE",
    "CONTROL",
    "SESSION",
    "NO",
    "FURTHER",
    "ACTION",
    "THE",
    "FOR",
    "AND",
    "OF",
}


def lang_of(segment: str) -> str:
    """English when mostly upper case with at least two race control words, else Italian."""
    words = re.findall(r"[A-Za-z]{2,}", segment)
    if not words:
        return "it"
    upper = sum(w.isupper() for w in words) / len(words)
    english = sum(w.upper() in EN_WORDS for w in words)
    return "en" if upper > 0.6 and english >= 2 else "it"


def segments(text: str):
    """Split on ';' and ':' into (lang, text), merging neighbours of the same language."""
    out = []
    for part in filter(None, (p.strip() for p in re.split(r"[;:]\s+", text))):
        lang = lang_of(part)
        if out and out[-1][0] == lang:
            out[-1] = (lang, f"{out[-1][1]}, {part}")
        else:
            out.append((lang, part))
    return out
