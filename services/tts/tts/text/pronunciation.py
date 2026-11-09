"""Makes Italian text speakable: acronyms and English terms respelled, numbers spelled out in Italian."""

import re

# Italian TTS mispronounces acronyms and English terms: respelled phonetically. Order matters (longer phrases first).
PRONUNCIATION = [
    (r"\bvirtual safety car\b", "vertual sèifti car"),
    (r"\bsafety car\b", "sèifti car"),
    (r"\bVSC\b", "viesseci"),
    (r"\bDRS\b", "dierresse"),
    (r"\bKERS\b", "kèrs"),
    (r"\bundercut\b", "àndercat"),
    (r"\bovercut\b", "òvercat"),
    (r"\bpit stop\b", "pit stòp"),
    (r"\bbox\b", "bòks"),
    (r"\bgap\b", "distacco"),
    (r"\bleader\b", "lìder"),
    (r"\bP(\d+)\b", r"pi \1"),
    (r"(\d)\s*km/h", r"\1 chilometri orari"),
    (r"(\d)\s*s\b", r"\1 secondi"),
]


def words(n: int) -> str:
    """Italian cardinal ("2377" -> "duemilatrecentosettantasette")."""
    from num2words import num2words

    return num2words(n, lang="it")


def number_words(text: str) -> str:
    """Spell numbers out in Italian (lap times as minutes + seconds): the TTS reads digit strings unpredictably."""
    frac = lambda f: words(int(f)) if len(f) <= 2 and not f.startswith("0") else " ".join(words(int(d)) for d in f)
    text = re.sub(
        r"(\d+):(\d{2})[.,](\d+)",
        lambda m: f"{'un minuto' if m[1] == '1' else words(int(m[1])) + ' minuti'} e {words(int(m[2]))} virgola {frac(m[3])}",
        text,
    )
    text = re.sub(r"(\d+)[.,](\d+)", lambda m: f"{words(int(m[1]))} virgola {frac(m[2])}", text)
    return re.sub(r"\d+", lambda m: words(int(m[0])), text)


def speakable(text: str) -> str:
    """Respell acronyms, English terms and numbers for the Italian voice (the on-screen text is unchanged)."""
    for pattern, repl in PRONUNCIATION:
        text = re.sub(pattern, repl, text, flags=re.I)
    return number_words(text)
