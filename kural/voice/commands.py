"""Local voice commands, handled without the planner or a run (and without the LLM):
repeat, slower, faster, spell out, stop. Matching is deterministic and whole-utterance,
so "stop" inside a longer request ("don't stop the connection") is not a command.
"""

from __future__ import annotations

from typing import Literal

from kural.voice.normalise import normalise

Command = Literal["repeat", "slower", "faster", "spell_out", "stop"]

_FILLER = {
    "please", "pls", "kindly", "it", "that", "again", "can", "you", "the", "a",
    "கொஞ்சம்", "konjam", "சொல்லு", "சொல்லுங்கள்", "சொல்லுங்க", "sollu", "sollunga",
    "தயவுசெய்து", "pesu", "பேசு", "பேசுங்கள்", "பேசுங்க",
}  # fmt: skip

_PHRASES: dict[Command, list[tuple[str, ...]]] = {
    "repeat": [
        ("repeat",), ("say",), ("what",), ("pardon",), ("once", "more"), ("come",),
        ("மீண்டும்",), ("திரும்ப",), ("மறுபடியும்",), ("திருப்பி",),
        ("thirumba",), ("marupadiyum",), ("innoru", "thadava"), ("enna",), ("என்ன",),
    ],
    "slower": [
        ("slower",), ("slow",), ("slow", "down"), ("slowly",), ("more", "slowly"),
        ("மெதுவா",), ("மெதுவாக",), ("methuva",), ("medhuva",), ("methuvaa",),
    ],
    "faster": [
        ("faster",), ("fast",), ("speed", "up"), ("quicker",),
        ("வேகமா",), ("வேகமாக",), ("vegama",), ("seekiram",), ("சீக்கிரம்",),
    ],
    "spell_out": [
        ("spell",), ("spell", "out"), ("digit", "by", "digit"), ("one", "by", "one"),
        ("ஒவ்வொன்றாக",), ("ஒவ்வொன்றா",), ("ஒவ்வொரு", "எண்ணா"), ("onnu", "onna"),
        ("ottu", "ottaa"),
    ],
    "stop": [
        ("stop",), ("cancel",), ("நிறுத்து",), ("நிறுத்துங்கள்",), ("நிறுத்துங்க",),
        ("niruthu",), ("nirutthu",), ("niruthunga",),
    ],
}  # fmt: skip

_LOOKUP = {phrase: cmd for cmd, phrases in _PHRASES.items() for phrase in phrases}


def detect(utterance: str) -> Command | None:
    words = [w for w in normalise(utterance).split() if w.isalnum() or not w.isascii()]
    core = tuple(w for w in words if w not in _FILLER)
    if not core and "again" in words:
        return "repeat"  # "again" / "please again"
    if not core or len(core) > 3:
        return None
    if core in _LOOKUP:
        return _LOOKUP[core]
    return None


def apply_rate(command: Command, rate: float) -> float:
    """Speech rate after slower/faster; bounded so speech stays intelligible."""
    if command == "slower":
        return round(max(0.6, rate - 0.15), 2)
    if command == "faster":
        return round(min(1.4, rate + 0.15), 2)
    return rate
