"""Bilingual user-facing strings. Tamil first; every key has both languages."""

from __future__ import annotations

from typing import Literal

from kural.contracts.common import Bilingual

Lang = Literal["ta", "en"]

MESSAGES: dict[str, Bilingual] = {
    "consent.required": Bilingual(
        ta="தொடங்குவதற்கு முன் உங்கள் அனுமதி தேவை.",
        en="I need your permission before we start.",
    ),
    "run.cancelled": Bilingual(ta="சரி, நிறுத்திவிட்டேன்.", en="Okay, I have stopped."),
    "run.not_confirmed": Bilingual(
        ta="நீங்கள் உறுதிப்படுத்தவில்லை, அதனால் எதுவும் செய்யவில்லை.",
        en="You didn't confirm, so I did nothing.",
    ),
    "guardian.waiting": Bilingual(
        ta="உங்கள் உதவியாளரின் ஒப்புதலுக்காகக் காத்திருக்கிறேன்.",
        en="Waiting for your helper to approve.",
    ),
    "error.generic": Bilingual(ta="மன்னிக்கவும், ஏதோ தவறு நடந்தது.", en="Sorry, something went wrong."),
}


def t(key: str) -> Bilingual:
    return MESSAGES[key]


def pick(msg: Bilingual, lang: Lang) -> str:
    return msg.ta if lang == "ta" else msg.en
