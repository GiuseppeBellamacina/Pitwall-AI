"""tts.text: language segments and speakable Italian."""

from tts.text.language import lang_of, segments
from tts.text.pronunciation import speakable


def test_language_of_a_segment():
    assert lang_of("Leclerc sale in P2") == "it"
    assert lang_of("CAR 22 (TSU) TIME 1:32.241 DELETED - TRACK LIMITS AT TURN 2") == "en"
    assert lang_of("DRS abilitato") == "it"


def test_segments_split_on_punctuation_and_merge_same_language_neighbours():
    assert segments("Direzione gara: BLUE FLAG FOR CAR 24; Leclerc sale in P2") == [
        ("it", "Direzione gara"),
        ("en", "BLUE FLAG FOR CAR 24"),
        ("it", "Leclerc sale in P2"),
    ]
    assert segments("Piastri sale in P1; Norris ai box") == [("it", "Piastri sale in P1, Norris ai box")]


def test_acronyms_and_english_terms_are_respelled():
    assert (
        speakable("duello in zona DRS per la P2, gap 1.4s")
        == "duello in zona dierresse per la pi due, distacco uno virgola quattro secondi"
    )
    assert speakable("finestra di undercut") == "finestra di àndercat"


def test_numbers_are_spelled_out():
    assert (
        speakable("ai box al giro 1, 2377.5s in pit lane")
        == "ai bòks al giro uno, duemilatrecentosettantasette virgola cinque secondi in pit lane"
    )
    assert speakable("giro 1:32.241") == "giro un minuto e trentadue virgola due quattro uno"
