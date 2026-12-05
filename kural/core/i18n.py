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
    "confirm.ask_yes_no": Bilingual(
        ta="ஆம் அல்லது இல்லை என்று மட்டும் சொல்லுங்கள்.", en="Please say only yes or no."
    ),
    "confirm.silence": Bilingual(
        ta="எனக்கு எதுவும் கேட்கவில்லை. ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        en="I didn't hear anything. Please say yes or no.",
    ),
    "confirm.gave_up": Bilingual(
        ta="உறுதி கிடைக்கவில்லை, அதனால் எதையும் சமர்ப்பிக்கவில்லை.",
        en="I didn't get a clear yes, so I have not submitted anything.",
    ),
    "site.busy": Bilingual(
        ta="அந்த இணையதளம் இப்போது பிஸியாக உள்ளது. சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கலாம்.",
        en="That website is busy right now. Let's try again in a little while.",
    ),
    "error.generic": Bilingual(ta="மன்னிக்கவும், ஏதோ தவறு நடந்தது.", en="Sorry, something went wrong."),
}


def t(key: str) -> Bilingual:
    return MESSAGES[key]


def pick(msg: Bilingual, lang: Lang) -> str:
    return msg.ta if lang == "ta" else msg.en
